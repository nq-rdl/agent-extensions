"""The data-request raw-data guard fails closed (issue #626).

Claude Code lets a PreToolUse call through when a command hook times out or exits with a status other than 0 or 2,
unless the hook entry sets "onFailure": "block". These tests pin the layers that stop the guard from failing open:

* both PreToolUse entries carry "onFailure": "block" in every Claude Code copy of hooks.json;
* a watchdog denies the call before the 10 s hook timeout when a filesystem call (cd -P, [ -e ], readlink) or any
  other step hangs, and it never prints a second decision;
* an internal error (a killed check, a decision that could not be printed, an event that cannot be parsed) denies;
* link resolution checks the time budget at each link and resolves a chain fully, into the directories it reaches;
* a Grep or Glob rooted at or inside .git or node_modules is denied, because the walk skips those directories;
* the depth-7 backstop leaves no deeper path allowed without a read.

The stubs stand in for a hung network mount: a cd, [ or readlink that sleeps past the hook timeout. They work the
same way as root and as a non-root user. No model call is made. The values used are synthetic.
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BASH = shutil.which("bash") or "bash"
GUARD = REPO / "hooks" / "data-request-guard.sh"
HOOK_TIMEOUT = 10  # seconds, from hooks/data-request/hooks.json
NARROWER = "narrower path inside the project"


def run_guard(event, extra_env=None):
    """Runs the guard once. Returns (decision, reason, seconds). Fails when stdout is not empty or one JSON object."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("SQLREVIEW_") and k != "BASH_ENV"}
    env.update(extra_env or {})
    start = time.monotonic()
    r = subprocess.run([BASH, str(GUARD)], input=event if isinstance(event, str) else json.dumps(event), text=True,
                       capture_output=True, env=env, timeout=60)
    took = time.monotonic() - start
    out = r.stdout.strip()
    if not out:
        return "allow", "", took
    lines = out.splitlines()
    if len(lines) != 1:
        raise AssertionError(f"the guard printed {len(lines)} lines, not one decision: {out!r}")
    hso = json.loads(lines[0])["hookSpecificOutput"]
    return hso["permissionDecision"], hso["permissionDecisionReason"], took


class Tree:
    """A synthetic project: proj/{src/pkg,skills,data/00_raw}, with a stub directory first on PATH."""

    def __init__(self, case):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.root = self.top / "proj"
        for d in ("data/00_raw", "src/pkg", "skills"):
            (self.root / d).mkdir(parents=True)
        (self.root / "data" / "00_raw" / "sample_cohort.csv").write_text("study_id\nZZTEST-001\n")
        (self.root / "src" / "pkg" / "a.py").write_text("x = 1\n")
        self.stubs = self.top / "stubs"
        self.stubs.mkdir()

    def other_raw(self, name="other"):
        """A second project, outside the cwd chain, that holds data/00_raw. Returns its data/00_raw."""
        raw = self.top / name / "proj" / "data" / "00_raw"
        raw.mkdir(parents=True)
        (raw / "sample_cohort.csv").write_text("study_id\nZZTEST-002\n")
        return raw

    def script(self, name, body):
        path = self.stubs / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def bash_env(self, body):
        """A BASH_ENV file: bash reads it at start, so a function in it can stand in for a builtin such as cd."""
        path = self.top / "bash_env.sh"
        path.write_text(body)
        return str(path)

    def env(self, **extra):
        env = {"PATH": f"{self.stubs}:{os.environ['PATH']}"}
        env.update(extra)
        return env

    def event(self, tool, path=None, flt=None):
        if tool in ("Read", "Write", "Edit"):
            tool_input = {"file_path": str(path)}
            if tool == "Write":
                tool_input["content"] = "x = 1\n"
            if tool == "Edit":
                tool_input.update(old_string="x", new_string="y")
        elif tool == "Glob":
            tool_input = {"path": path or "src", "pattern": flt or "*.py"}
        else:
            tool_input = {"path": path or "src", "pattern": "x"}
            if flt:
                tool_input["glob"] = flt
        return {"tool_name": tool, "cwd": str(self.root), "tool_input": tool_input}


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class Wiring(unittest.TestCase):
    """Item 1: Claude Code v2.1.295 and later block the call when the hook fails or times out."""

    def test_both_pretooluse_entries_block_on_failure_in_every_claude_copy(self):
        for rel in ("hooks/data-request/hooks.json", "plugins/data-request/hooks/hooks.json"):
            groups = json.loads((REPO / rel).read_text())["hooks"]["PreToolUse"]
            by_matcher = {g["matcher"]: g["hooks"] for g in groups}
            for matcher in ("Write|Edit|NotebookEdit", "Read|Grep|Glob"):
                with self.subTest(file=rel, matcher=matcher):
                    hooks = by_matcher[matcher]
                    self.assertEqual(len(hooks), 1)
                    self.assertEqual(hooks[0].get("onFailure"), "block")
                    self.assertEqual(hooks[0].get("timeout"), HOOK_TIMEOUT)

    def test_the_codex_groups_block_on_failure(self):
        # Issue 631: Codex 0.173.0 and later read onFailure. tests/test_data_request_codex_guard.py covers the rest.
        for rel in ("hooks/codex/data-request/hooks.json", "dist/codex/plugins/data-request/hooks/hooks.json"):
            with self.subTest(rel):
                groups = json.loads((REPO / rel).read_text())["hooks"]["PreToolUse"]
                self.assertEqual([g["matcher"] for g in groups], ["^(apply_patch|Write|Edit)$", "^view_image$"])
                self.assertTrue(all(h.get("onFailure") == "block" for g in groups for h in g["hooks"]))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class Watchdog(unittest.TestCase):
    """Items 2 and 4: a hung filesystem call in the main shell is outside the walk budget. The watchdog denies."""

    def setUp(self):
        self.t = Tree(self)

    def hung(self, name):
        # The function sleeps only when an argument names the test tree, so nothing else in the hook is slowed.
        return self.t.bash_env(
            f'{name}() {{ case "$*" in *"{self.t.top}"*) sleep 12 ;; esac; builtin {name} "$@"; }}\n')

    def assert_watchdog_deny(self, verdict, limit):
        decision, reason, took = verdict
        self.assertEqual(decision, "deny")
        self.assertIn("did not finish", reason)
        self.assertIn("src/, sql/ or skills/", reason)
        self.assertLess(took, limit)

    def test_a_hung_cd_is_denied_before_the_hook_timeout(self):
        env = self.t.env(BASH_ENV=self.hung("cd"))
        self.assert_watchdog_deny(run_guard(self.t.event("Grep"), env), HOOK_TIMEOUT - 0.5)

    def test_a_hung_cd_is_denied_for_every_file_tool(self):
        env = self.t.env(BASH_ENV=self.hung("cd"), SQLREVIEW_GUARD_DEADLINE="2")
        target = self.t.root / "src" / "pkg" / "a.py"
        sqlreview = self.t.root / ".sqlreview" / "reviews" / "a" / "review.json"
        sqlreview.parent.mkdir(parents=True)
        for tool, path in (("Read", target), ("Grep", "src"), ("Glob", "src"), ("Write", sqlreview),
                           ("Edit", sqlreview)):
            with self.subTest(tool=tool):
                self.assert_watchdog_deny(run_guard(self.t.event(tool, path), env), 4)

    def test_a_hung_file_test_is_denied(self):
        env = self.t.env(BASH_ENV=self.hung("["), SQLREVIEW_GUARD_DEADLINE="2")
        for tool in ("Read", "Grep", "Glob"):
            with self.subTest(tool=tool):
                path = self.t.root / "src" / "pkg" / "a.py" if tool == "Read" else "src"
                self.assert_watchdog_deny(run_guard(self.t.event(tool, path), env), 4)

    def test_a_hung_readlink_is_denied(self):
        (self.t.root / "src" / "link").symlink_to(self.t.root / "skills")
        real = shutil.which("readlink")
        self.t.script("readlink", f'sleep 12\nexec "{real}" "$@"\n')
        env = self.t.env(SQLREVIEW_GUARD_DEADLINE="2")
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_watchdog_deny(run_guard(self.t.event(tool), env), 4)

    def test_a_hung_readlink_on_a_read_target_is_denied(self):
        (self.t.root / "src" / "alias.py").symlink_to(self.t.root / "src" / "pkg" / "a.py")
        real = shutil.which("readlink")
        self.t.script("readlink", f'sleep 12\nexec "{real}" "$@"\n')
        verdict = run_guard(self.t.event("Read", self.t.root / "src" / "alias.py"),
                            self.t.env(SQLREVIEW_GUARD_DEADLINE="2"))
        self.assert_watchdog_deny(verdict, 4)

    def test_a_hung_find_that_ignores_its_timeout_is_denied_inside_the_budget(self):
        # find and timeout both sleep. The reader stops at the budget, so the walk budget denies before the watchdog.
        self.t.script("find", "sleep 30\n")
        self.t.script("timeout", 'if [ "$2" = true ]; then exit 0; fi\nsleep 30\n')
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                decision, reason, took = run_guard(self.t.event(tool), self.t.env(SQLREVIEW_GUARD_BUDGET="1"))
                self.assertEqual(decision, "deny")
                self.assertIn(NARROWER, reason)
                self.assertLess(took, 4)

    def test_a_decision_near_the_deadline_is_printed_once(self):
        # The check decides at about the same moment as the watchdog fires. The output is always one decision.
        (self.t.root / "src" / "link").symlink_to(self.t.root / "data" / "00_raw")
        real = shutil.which("readlink")
        self.t.script("readlink", f'sleep 0.95\nexec "{real}" "$@"\n')
        for i in range(4):
            with self.subTest(run=i):
                decision, reason, _ = run_guard(self.t.event("Grep"), self.t.env(SQLREVIEW_GUARD_DEADLINE="1"))
                self.assertEqual(decision, "deny")
                self.assertIn("data/00_raw", reason)

    def test_the_deadline_setting_only_lowers_the_watchdog(self):
        env = self.t.env(BASH_ENV=self.hung("cd"), SQLREVIEW_GUARD_DEADLINE="60")
        self.assert_watchdog_deny(run_guard(self.t.event("Grep"), env), HOOK_TIMEOUT - 0.5)

    def test_a_normal_check_is_not_slowed(self):
        for tool in ("Read", "Grep", "Glob"):
            with self.subTest(tool=tool):
                path = self.t.root / "src" / "pkg" / "a.py" if tool == "Read" else "src"
                decision, reason, took = run_guard(self.t.event(tool, path))
                self.assertEqual((decision, reason), ("allow", ""))
                self.assertLess(took, 2)


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class InternalErrors(unittest.TestCase):
    """Item 3: an unexpected internal error denies the call. It never ends in silence, which would allow it."""

    def setUp(self):
        self.t = Tree(self)
        self.raw_file = self.t.root / "data" / "00_raw" / "sample_cohort.csv"

    def assert_error_deny(self, verdict):
        decision, reason, _ = verdict
        self.assertEqual(decision, "deny")
        self.assertNotIn("ZZTEST", reason)

    def test_a_check_that_is_killed_is_denied(self):
        # awk runs in the main check. The function kills the check's own shell with no output.
        env = self.t.env(BASH_ENV=self.t.bash_env('awk() { kill -KILL $$; }\n'))
        for tool, path in (("Read", self.t.root / "src" / "pkg" / "a.py"), ("Grep", "src"), ("Glob", "src")):
            with self.subTest(tool=tool):
                verdict = run_guard(self.t.event(tool, path), env)
                self.assert_error_deny(verdict)
                self.assertIn("internal error", verdict[1])

    def test_a_check_that_exits_with_an_error_status_is_denied(self):
        # decide runs jq in the check's own shell, so this function ends the check with status 3 and no output.
        env = self.t.env(BASH_ENV=self.t.bash_env('jq() { exit 3; }\n'))
        for tool, path in (("Read", self.raw_file), ("Grep", "src")):
            with self.subTest(tool=tool):
                verdict = run_guard(self.t.event(tool, path), env)
                self.assert_error_deny(verdict)
                self.assertIn("internal error", verdict[1])

    def test_a_tool_that_fails_inside_a_path_step_is_denied(self):
        # awk fails inside a command substitution, which leaves an empty path. A check of an empty path would pass.
        env = self.t.env(BASH_ENV=self.t.bash_env('awk() { exit 3; }\n'))
        for tool, path in (("Read", self.raw_file), ("Grep", "data"), ("Glob", "src")):
            with self.subTest(tool=tool):
                verdict = run_guard(self.t.event(tool, path), env)
                self.assert_error_deny(verdict)
                if tool != "Glob":  # the Glob pattern check also runs awk, and its own deny comes first
                    self.assertIn("could not run one of its own steps", verdict[1])

    def test_a_deny_that_jq_cannot_print_is_still_a_deny(self):
        real = shutil.which("jq")
        self.t.script("jq", f'case "$1" in -nc) exit 1 ;; esac\nexec "{real}" "$@"\n')
        for tool, path in (("Read", self.raw_file), ("Grep", "data"), ("Glob", "data")):
            with self.subTest(tool=tool):
                self.assert_error_deny(run_guard(self.t.event(tool, path), self.t.env()))

    def test_an_event_the_parser_cannot_read_is_denied(self):
        self.t.script("jq", "exit 2\n")
        for tool, path in (("Read", self.raw_file), ("Grep", "data"), ("Glob", "src")):
            with self.subTest(tool=tool):
                self.assert_error_deny(run_guard(self.t.event(tool, path), self.t.env()))

    def test_an_event_that_is_not_a_json_object_is_denied(self):
        two = json.dumps({"tool_name": "Read", "tool_input": {"file_path": str(self.raw_file)}})
        for raw in ("not json", "", "[]", '"Read"', two + two):
            with self.subTest(event=raw):
                self.assert_error_deny(run_guard(raw))

    def test_a_tool_the_guard_does_not_check_still_passes(self):
        event = {"tool_name": "Bash", "cwd": str(self.t.root), "tool_input": {"command": "true"}}
        self.assertEqual(run_guard(event)[:2], ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class FieldReads(unittest.TestCase):
    """A field that cannot be read, or that has the wrong type, denies the call. It never turns into an empty value,
    because an empty tool or an empty path used to fall into an early allow."""

    def setUp(self):
        self.t = Tree(self)
        real = shutil.which("jq")
        # Runs the real jq, but exits 5 for the one field expression named in JQ_FAIL.
        self.t.script("jq", f'for a in "$@"; do case "$a" in "$JQ_FAIL "*) exit 5 ;; esac; done\nexec "{real}" "$@"\n')

    def assert_field_deny(self, verdict):
        decision, reason, _ = verdict
        self.assertEqual(decision, "deny")
        self.assertIn("could not read", reason)

    def test_a_failed_read_of_each_field_is_denied(self):
        cases = (
            (".tool_name", self.t.event("Read", self.t.root / "src" / "pkg" / "a.py")),
            (".tool_input.file_path", self.t.event("Read", self.t.root / "src" / "pkg" / "a.py")),
            (".tool_input.file_path", self.t.event("Write", self.t.root / "notes.txt")),
            (".tool_input.path", self.t.event("Grep", "src")),
            (".tool_input.path", self.t.event("Glob", "src")),
            (".tool_input.glob", self.t.event("Grep", "src", "*.py")),
            (".tool_input.pattern", self.t.event("Glob", "src", "*.py")),
        )
        for field, event in cases:
            with self.subTest(field=field, tool=event["tool_name"]):
                self.assert_field_deny(run_guard(event, self.t.env(JQ_FAIL=field)))

    def test_a_tool_input_that_is_not_an_object_is_denied(self):
        self.assert_field_deny(run_guard({"tool_name": "Read", "tool_input": "x"}, self.t.env()))

    def test_a_file_path_that_is_missing_empty_or_not_a_string_is_denied(self):
        for tool in ("Read", "Write", "Edit"):
            for tool_input in ({}, {"file_path": ""}, {"file_path": 5}, {"file_path": None}, {"file_path": ["a"]}):
                with self.subTest(tool=tool, tool_input=tool_input):
                    event = {"tool_name": tool, "cwd": str(self.t.root), "tool_input": tool_input}
                    self.assert_field_deny(run_guard(event, self.t.env()))

    def test_a_path_that_is_not_a_string_is_denied_for_grep_and_glob(self):
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                event = {"tool_name": tool, "cwd": str(self.t.root), "tool_input": {"path": 5, "pattern": "x"}}
                self.assert_field_deny(run_guard(event, self.t.env()))

    def test_a_tool_name_that_is_missing_or_not_a_string_is_denied(self):
        raw = str(self.t.root / "data" / "00_raw" / "sample_cohort.csv")
        for event in ({"tool_input": {"file_path": raw}}, {"tool_name": 5, "tool_input": {"file_path": raw}},
                      {"tool_name": "", "tool_input": {"file_path": raw}}):
            with self.subTest(event=event):
                self.assert_field_deny(run_guard(event, self.t.env()))

    def test_grep_and_glob_with_no_path_still_mean_the_cwd(self):
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                event = {"tool_name": tool, "cwd": str(self.t.root / "src"), "tool_input": {"pattern": "x"}}
                self.assertEqual(run_guard(event, self.t.env())[:2], ("allow", ""))

    def test_another_tool_is_not_affected(self):
        event = {"tool_name": "Bash", "tool_input": "x"}
        self.assertEqual(run_guard(event, self.t.env())[:2], ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class HomePaths(unittest.TestCase):
    """A path that starts with ~ would be checked as cwd/~/..., not as the home path the tool may open. It is denied."""

    def setUp(self):
        self.t = Tree(self)  # HOME is the tree's top, so ~/proj/data/00_raw is the project's raw data
        self.env = self.t.env(HOME=str(self.t.top))

    def assert_home_deny(self, event):
        decision, reason, _ = run_guard(event, self.env)
        self.assertEqual(decision, "deny", event["tool_input"])
        self.assertIn("absolute path", reason)

    def test_a_file_tool_path_that_starts_with_a_tilde_is_denied(self):
        for tool in ("Read", "Write", "Edit"):
            for path in ("~/proj/data/00_raw/sample_cohort.csv", "~/proj/src/pkg/a.py", "~", "~root/x"):
                with self.subTest(tool=tool, path=path):
                    self.assert_home_deny(self.t.event(tool, path))

    def test_a_grep_or_glob_root_that_starts_with_a_tilde_is_denied(self):
        for tool in ("Grep", "Glob"):
            for path in ("~/proj", "~/proj/data", "~/proj/data/00_raw", "~/proj/src"):
                with self.subTest(tool=tool, path=path):
                    self.assert_home_deny(self.t.event(tool, path))

    def test_a_tilde_inside_a_path_is_not_a_home_path(self):
        (self.t.root / "src" / "~backup").mkdir()
        self.assertEqual(run_guard(self.t.event("Grep", "src/~backup"), self.env)[:2], ("allow", ""))
        self.assertEqual(run_guard(self.t.event("Read", self.t.root / "src" / "pkg" / "a.py"), self.env)[:2],
                         ("allow", ""))


# The characters that JavaScript String.prototype.trim removes, apart from control characters (a separate deny).
TRIMMED = ("\u0020", "\u00a0", "\u1680", *(chr(c) for c in range(0x2000, 0x200B)), "\u2028", "\u2029", "\u202f",
           "\u205f", "\u3000", "\ufeff")


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class EdgeBlanks(unittest.TestCase):
    """The client trims a path (JavaScript trim) before it expands ~ and uses it, but the guard checks the raw string. A
    path with a blank at its start or end is denied, so the two cannot read it differently (#626)."""

    def setUp(self):
        self.t = Tree(self)  # HOME is the tree's top, so ~/proj/data/00_raw is the project's raw data
        self.env = self.t.env(HOME=str(self.t.top))
        (self.t.top / "lnk.csv").symlink_to(self.t.root / "data" / "00_raw" / "sample_cohort.csv")

    def assert_blank_deny(self, tool, path):
        decision, reason, _ = run_guard(self.t.event(tool, path), self.env)
        self.assertEqual(decision, "deny", (tool, path))
        self.assertIn("no leading or trailing blank", reason)

    def test_a_blank_at_the_start_of_a_home_path_is_denied(self):
        for tool, path in (("Grep", " ~"), ("Glob", " ~"), ("Grep", "\ufeff~/"), ("Glob", "\u00a0~/proj"),
                           ("Read", " ~/lnk.csv"), ("Read", "\u3000~/proj/data/00_raw/sample_cohort.csv")):
            with self.subTest(tool=tool, path=path):
                self.assert_blank_deny(tool, path)

    def test_a_blank_at_the_start_or_end_of_an_absolute_root_is_denied(self):
        root, raw = str(self.t.root), str(self.t.root / "data" / "00_raw")
        for tool in ("Grep", "Glob"):
            for path in (" " + root, raw + " ", root + "\u2003", "\u200a" + raw):
                with self.subTest(tool=tool, path=path):
                    self.assert_blank_deny(tool, path)
        for tool in ("Read", "Write", "Edit"):
            with self.subTest(tool=tool):
                self.assert_blank_deny(tool, " " + str(self.t.root / "src" / "pkg" / "a.py"))
                self.assert_blank_deny(tool, str(self.t.root / "src" / "pkg" / "a.py") + " ")

    def test_every_character_that_trim_removes_is_denied_at_either_end(self):
        for ch in TRIMMED:
            for path in (ch + "src", "src" + ch):
                with self.subTest(code=hex(ord(ch)), path=path):
                    self.assert_blank_deny("Grep", path)
                    self.assert_blank_deny("Read", str(self.t.root / "src" / "pkg" / "a.py") + ch)

    def test_a_blank_inside_a_path_still_passes(self):
        (self.t.root / "src" / "my dir").mkdir()
        (self.t.root / "src" / "my dir" / "b.py").write_text("y = 2\n")
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool, "src/my dir"), self.env)[:2], ("allow", ""))
        self.assertEqual(run_guard(self.t.event("Read", self.t.root / "src" / "my dir" / "b.py"), self.env)[:2],
                         ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class LinkResolution(unittest.TestCase):
    """Item 5: the budget is checked at each link, and a chain is resolved fully, into the directories it reaches."""

    def setUp(self):
        self.t = Tree(self)
        self.hop = self.t.top / "hop"
        self.hop.mkdir()

    def assert_raw_deny(self, tool="Grep", path="src", flt=None):
        decision, reason, _ = run_guard(self.t.event(tool, path, flt))
        self.assertEqual(decision, "deny")
        self.assertIn("data/00_raw", reason)

    def test_a_chain_of_several_links_that_ends_at_raw_data_is_denied(self):
        raw = self.t.other_raw()
        (self.hop / "l4").symlink_to(raw)
        (self.hop / "l3").symlink_to(self.hop / "l4")
        (self.hop / "l2").symlink_to("l3")
        (self.t.root / "src" / "l1").symlink_to(self.hop / "l2")
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_raw_deny(tool)

    def test_a_link_to_a_directory_that_holds_a_link_to_raw_data_is_denied(self):
        raw = self.t.other_raw()
        (self.hop / "dir").mkdir()
        (self.hop / "dir" / "inner").symlink_to(raw)
        (self.t.root / "src" / "l1").symlink_to(self.hop / "dir")
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_raw_deny(tool)

    def test_a_link_to_a_directory_with_raw_data_deeper_inside_is_denied(self):
        self.t.other_raw("deep/a/b")  # top/deep/a/b/proj/data/00_raw
        (self.t.root / "src" / "l1").symlink_to(self.t.top / "deep")
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_raw_deny(tool)

    def test_a_chain_through_two_linked_directories_is_denied(self):
        raw = self.t.other_raw()
        (self.hop / "d1").mkdir()
        (self.hop / "d2").mkdir()
        (self.hop / "d2" / "inner").symlink_to(raw)
        (self.hop / "d1" / "next").symlink_to(self.hop / "d2")
        (self.t.root / "src" / "l1").symlink_to(self.hop / "d1")
        self.assert_raw_deny("Glob")

    def test_links_that_loop_between_directories_end(self):
        (self.hop / "d1").mkdir()
        (self.hop / "d1" / "back").symlink_to(self.hop)
        (self.t.root / "src" / "l1").symlink_to(self.hop / "d1")
        (self.t.root / "src" / "up").symlink_to(self.t.root / "src")
        decision, reason, took = run_guard(self.t.event("Grep", "src"))
        self.assertEqual((decision, reason), ("allow", ""))
        self.assertLess(took, 3)

    def test_a_slow_chain_that_runs_past_the_budget_is_denied(self):
        for i in range(1, 5):
            (self.hop / f"l{i}").symlink_to(self.hop / f"l{i + 1}" if i < 4 else self.t.root / "skills")
        (self.t.root / "src" / "l0").symlink_to(self.hop / "l1")
        real = shutil.which("readlink")
        self.t.script("readlink", f'sleep 1\nexec "{real}" "$@"\n')
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                decision, reason, took = run_guard(self.t.event(tool), self.t.env(SQLREVIEW_GUARD_BUDGET="2"))
                self.assertEqual(decision, "deny")
                self.assertIn("time budget", reason)
                self.assertIn(NARROWER, reason)
                self.assertLess(took, 4.5)

    def test_a_link_to_a_clean_directory_still_passes(self):
        (self.hop / "dir" / "sub").mkdir(parents=True)
        (self.hop / "dir" / "sub" / "b.py").write_text("y = 2\n")
        (self.t.root / "src" / "l1").symlink_to(self.hop / "dir")
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool))[:2], ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class PrunedRoots(unittest.TestCase):
    """Item 6: the walk prunes .git and node_modules. A root at or inside one would prune its own start or hide every
    path from the depth-7 backstop, so it is denied with a message that names a narrower path."""

    def setUp(self):
        self.t = Tree(self)
        root = self.t.root
        (root / ".git" / "objects").mkdir(parents=True)
        (root / ".git" / "config").write_text("[core]\n")
        (root / "node_modules" / "pkg").mkdir(parents=True)
        (root / "node_modules" / "pkg" / "index.js").write_text("module.exports = 1\n")

    def assert_pruned_deny(self, tool, path, flt=None, link=False):
        decision, reason, _ = run_guard(self.t.event(tool, path, flt))
        self.assertEqual(decision, "deny", (tool, path))
        self.assertIn(".git or node_modules", reason)
        self.assertIn("src/, sql/ or skills/", reason)
        # A root at or inside such a directory and a link below the root that leads into one have different texts.
        self.assertEqual("A link below this" in reason, link, reason)
        self.assertEqual("rooted at or inside" in reason, not link, reason)

    def test_a_root_equal_to_dot_git_is_denied(self):
        for tool in ("Grep", "Glob"):
            for path in (".git", str(self.t.root / ".git"), ".git/", "src/../.git", ".GIT"):
                with self.subTest(tool=tool, path=path):
                    self.assert_pruned_deny(tool, path)

    def test_a_root_equal_to_node_modules_is_denied(self):
        for tool in ("Grep", "Glob"):
            for path in ("node_modules", str(self.t.root / "node_modules")):
                with self.subTest(tool=tool, path=path):
                    self.assert_pruned_deny(tool, path)

    def test_a_root_inside_node_modules_with_raw_data_nested_deep_is_denied(self):
        deep = self.t.root / "node_modules" / "pkg" / "a" / "b" / "c" / "d" / "e" / "f" / "data" / "00_raw"
        deep.mkdir(parents=True)
        (deep / "sample_cohort.csv").write_text("study_id\nZZTEST-003\n")
        for tool, flt in (("Grep", None), ("Grep", "**/*"), ("Glob", "**/*"), ("Glob", "*.csv")):
            with self.subTest(tool=tool, filter=flt):
                self.assert_pruned_deny(tool, "node_modules/pkg", flt)

    def test_a_root_inside_node_modules_with_raw_data_close_by_is_denied(self):
        raw = self.t.root / "node_modules" / "pkg" / "data" / "00_raw"
        raw.mkdir(parents=True)
        (raw / "sample_cohort.csv").write_text("study_id\nZZTEST-003\n")
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_pruned_deny(tool, "node_modules/pkg")

    def test_a_root_inside_dot_git_is_denied(self):
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_pruned_deny(tool, ".git/objects")

    def test_a_root_that_links_into_node_modules_is_denied(self):
        (self.t.root / "src" / "nm").symlink_to(self.t.root / "node_modules" / "pkg")
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_pruned_deny(tool, "src/nm")

    def test_a_link_in_the_walk_to_a_node_modules_directory_is_denied(self):
        (self.t.root / "src" / "nm").symlink_to(self.t.root / "node_modules")
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_pruned_deny(tool, "src", link=True)

    def test_a_clean_project_root_with_git_and_node_modules_still_passes(self):
        clean = self.t.top / "clean"
        for d in (".git/objects", "node_modules/pkg", "src/pkg", "skills"):
            (clean / d).mkdir(parents=True)
        (clean / "src" / "pkg" / "a.py").write_text("x = 1\n")
        for tool in ("Grep", "Glob"):
            for path in (str(clean), str(clean / "src")):
                with self.subTest(tool=tool, path=path):
                    self.assertEqual(run_guard(self.t.event(tool, path))[:2], ("allow", ""))

    def test_a_name_that_only_contains_git_or_node_modules_passes(self):
        for name in (".github", "my.git", "node_modules_old", "git"):
            (self.t.root / "src" / name).mkdir()
            with self.subTest(name=name):
                self.assertEqual(run_guard(self.t.event("Grep", f"src/{name}"))[:2], ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class WalkLinks(unittest.TestCase):
    """Links that the walk finds: a link named like a pruned directory, a link named data, and a link to a directory
    that lies below a directory the walk already covers."""

    def setUp(self):
        self.t = Tree(self)
        self.raw_project = self.t.other_raw("ws")  # top/ws/proj/data/00_raw
        self.project = self.raw_project.parent.parent

    def assert_raw_deny(self, tool, path):
        decision, reason, _ = run_guard(self.t.event(tool, str(path)))
        self.assertEqual(decision, "deny", (tool, path))
        self.assertIn("data/00_raw", reason)

    def test_a_link_named_node_modules_or_dot_git_is_followed(self):
        for name in ("node_modules", ".git"):
            root = self.t.top / f"ws2-{name.strip('.').lower()}"
            root.mkdir()
            (root / name).symlink_to(self.project)
            for tool in ("Grep", "Glob"):
                with self.subTest(name=name, tool=tool):
                    self.assert_raw_deny(tool, root)

    def test_a_real_node_modules_directory_is_still_pruned(self):
        root = self.t.top / "ws3"
        (root / "node_modules" / "pkg").mkdir(parents=True)
        (root / "src").mkdir()
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool, str(root)))[:2], ("allow", ""))

    def test_a_link_named_data_to_a_directory_that_holds_00_raw_is_denied(self):
        store = self.t.top / "store" / "foo"
        (store / "00_raw").mkdir(parents=True)
        (store / "00_raw" / "ids.csv").write_text("study_id\nZZTEST-005\n")
        proj = self.t.top / "ws5" / "proj"
        proj.mkdir(parents=True)
        for i, name in enumerate(("data", "DATA")):
            link = self.t.top / f"ws5{i}" / "proj" / name
            link.parent.mkdir(parents=True)
            link.symlink_to(store)
            for tool in ("Grep", "Glob"):
                with self.subTest(name=name, tool=tool):
                    self.assert_raw_deny(tool, self.t.top / f"ws5{i}")

    def test_a_link_named_data_to_a_clean_directory_passes(self):
        store = self.t.top / "store" / "bar"
        store.mkdir(parents=True)
        proj = self.t.top / "ws6" / "proj"
        proj.mkdir(parents=True)
        (proj / "data").symlink_to(store)
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool, str(self.t.top / "ws6")))[:2], ("allow", ""))

    def test_a_link_to_a_directory_below_the_walk_start_reaches_raw_data_beyond_the_walk_depth(self):
        # R/a/b/c/d/e/f/data/00_raw is 8 levels below R. The walk of R stops at 6. Below the link target d it is 4.
        root = self.t.top / "r"
        deep = root.joinpath("a", "b", "c", "d")
        raw = deep.joinpath("e", "f", "data", "00_raw")
        raw.mkdir(parents=True)
        (raw / "ids.csv").write_text("study_id\nZZTEST-006\n")
        (root / "lnk").symlink_to(deep)
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_raw_deny(tool, root)

    def test_many_links_to_distinct_clean_directories_inside_the_root_pass(self):
        # 25 links, each to its own directory below src/real/. Each target is walked once, so the walk count must
        # not stop a normal search before the link cap of 200 does.
        for i in range(25):
            (self.t.root / "src" / "real" / f"d{i}").mkdir(parents=True)
            (self.t.root / "src" / f"l{i}").symlink_to(self.t.root / "src" / "real" / f"d{i}")
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool, "src"))[:2], ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class LexicalRoots(unittest.TestCase):
    """The client resolves .. lexically (Node path.resolve), so W/lnk/.. means W even when lnk is a link to elsewhere. The
    walk must start at that lexical root too, not only at the physical one (#626)."""

    def setUp(self):
        self.t = Tree(self)
        self.cwd = self.t.top / "elsewhere"
        self.cwd.mkdir()

    def layout(self, name, with_raw):
        """top/<name>/{lnk -> ../E<name>/x}, with top/<name>/proj/data/00_raw when with_raw. Returns the root."""
        root = self.t.top / name
        (self.t.top / f"E{name}" / "x").mkdir(parents=True)
        root.mkdir()
        if with_raw:
            (root / "proj" / "data" / "00_raw").mkdir(parents=True)
            (root / "proj" / "data" / "00_raw" / "ids.csv").write_text("study_id\nZZTEST-007\n")
        (root / "lnk").symlink_to(f"../E{name}/x")
        return root

    def event(self, tool, path, flt=None):
        event = self.t.event(tool, str(path), flt)
        event["cwd"] = str(self.cwd)
        return event

    def test_a_lexical_root_above_raw_data_is_denied_when_its_physical_path_is_not(self):
        root = self.layout("w1", True)
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                decision, reason, _ = run_guard(self.event(tool, f"{root}/lnk/.."))
                self.assertEqual(decision, "deny")
                self.assertIn("data/00_raw", reason)

    def test_a_wildcard_only_filter_gets_the_depth_check_at_the_lexical_root(self):
        root = self.layout("w2", False)
        deep = root.joinpath(*[f"d{i}" for i in range(7)])
        deep.mkdir(parents=True)
        decision, reason, _ = run_guard(self.event("Glob", f"{root}/lnk/..", "**/*"))
        self.assertEqual(decision, "deny")
        self.assertIn("made only of wildcards", reason)

    def test_a_lexical_root_with_no_raw_data_still_passes(self):
        root = self.layout("w3", False)
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.event(tool, f"{root}/lnk/.."))[:2], ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class CombiningMarks(unittest.TestCase):
    """The client NFC-normalizes a path, so a decomposed name (e plus U+0301) opens the directory with the composed name
    (U+00E9). The guard compares bytes, so it denies a path with a combining mark and asks for the composed form
    (#626)."""

    def setUp(self):
        self.t = Tree(self)
        self.composed = self.t.top / "Caf\u00e9"
        (self.composed / "data" / "00_raw").mkdir(parents=True)
        (self.composed / "data" / "00_raw" / "ids.csv").write_text("study_id\nZZTEST-008\n")
        (self.composed / "ok" / "src").mkdir(parents=True)

    def assert_nfc_deny(self, tool, path):
        decision, reason, _ = run_guard(self.t.event(tool, path))
        self.assertEqual(decision, "deny", (tool, path))
        self.assertIn("composed (NFC) form", reason)

    def test_a_decomposed_root_that_reaches_raw_data_is_denied(self):
        decomposed = self.t.top / "Cafe\u0301"
        self.assertFalse(decomposed.exists())  # a byte-exact file system sees a different name
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_nfc_deny(tool, str(decomposed))
        self.assert_nfc_deny("Read", str(decomposed / "data" / "00_raw" / "ids.csv"))

    def test_a_combining_mark_that_composes_is_denied(self):
        # The guard now asks NFC itself, so a mark with no composed form (U+036F, U+1AB0 and the like) changes nothing.
        for mark in ("\u0300", "\u0301", "\u0302", "\u0308", "\u030c"):
            with self.subTest(code=hex(ord(mark))):
                self.assert_nfc_deny("Grep", "src/e" + mark + "x")
                self.assert_nfc_deny("Read", str(self.t.root / "src" / ("a" + mark + ".py")))

    def test_a_composed_root_with_no_raw_data_still_passes(self):
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool, str(self.composed / "ok" / "src")))[:2], ("allow", ""))

    def test_the_cwd_is_not_checked_for_combining_marks(self):
        event = self.t.event("Grep", "src")
        event["cwd"] = str(self.t.root)
        self.assertEqual(run_guard(event)[:2], ("allow", ""))
        decomposed = self.t.top / "Cafe\u0301-cwd" / "src"
        decomposed.mkdir(parents=True)
        event["cwd"] = str(decomposed.parent)
        self.assertEqual(run_guard(event)[:2], ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class NfcChanges(unittest.TestCase):
    """The client NFC-normalizes a path, and NFC changes more than a combining mark: Hangul jamo, singletons such as
    the Angstrom sign and CJK compatibility ideographs. The guard denies any path that NFC would change (#626)."""

    def setUp(self):
        self.t = Tree(self)

    def raw_dir(self, name):
        d = self.t.top / name
        (d / "data" / "00_raw").mkdir(parents=True)
        (d / "data" / "00_raw" / "ids.csv").write_text("study_id\nZZTEST-009\n")
        return d

    def assert_nfc_deny(self, tool, path, env=None):
        decision, reason, _ = run_guard(self.t.event(tool, path), env)
        self.assertEqual(decision, "deny", (tool, path))
        self.assertIn("composed (NFC) form", reason)

    def test_a_decomposed_hangul_root_is_denied(self):
        composed = self.raw_dir("\uac00")
        decomposed = self.t.top / "\u1100\u1161"
        self.assertFalse(decomposed.exists())
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_nfc_deny(tool, str(decomposed))
        self.assert_nfc_deny("Read", str(decomposed / "data" / "00_raw" / "ids.csv"))
        self.assertTrue(composed.exists())

    def test_a_singleton_that_nfc_changes_is_denied(self):
        self.raw_dir("\u00c5")
        for char in ("\u212b", "\u2126", "\u212a", "\uf900", "\ufa0d"):
            decomposed = self.t.top / char
            for tool in ("Grep", "Glob"):
                with self.subTest(code=hex(ord(char)), tool=tool):
                    self.assert_nfc_deny(tool, str(decomposed))
            with self.subTest(code=hex(ord(char)), tool="Read"):
                self.assert_nfc_deny("Read", str(decomposed / "data" / "00_raw" / "ids.csv"))

    def test_a_composed_non_ascii_root_still_passes(self):
        clean = self.t.top / "\u00c5\uac00-clean" / "src"
        clean.mkdir(parents=True)
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool, str(clean)))[:2], ("allow", ""))

    def no_python_path(self):
        """A PATH directory that links every tool on the real PATH except python, resolved as a shell does: the first
        executable file of each name in PATH order wins. A dangling link or a non-executable entry is skipped, so it
        cannot hide a later real tool. Any other error fails the test, because a PATH that silently lacks a tool would
        let a deny come from the missing tool rather than from the missing python3."""
        bin_dir = self.t.top / "nopy"
        bin_dir.mkdir()
        for d in os.environ["PATH"].split(os.pathsep):
            if not os.path.isdir(d):
                continue
            for name in sorted(os.listdir(d)):
                src = os.path.join(d, name)
                if name.startswith("python") or os.path.lexists(bin_dir / name):
                    continue
                if not (os.path.isfile(src) and os.access(src, os.X_OK)):
                    continue
                (bin_dir / name).symlink_to(src)
        path = str(bin_dir)
        needed = ("bash", "jq", "awk", "find", "readlink", "tr", "timeout", "grep", "sed", "dirname", "basename", "wc")
        for tool in needed:
            self.assertIsNotNone(shutil.which(tool, path=path), f"{tool} is missing from the python-free PATH")
        self.assertIsNone(shutil.which("python3", path=path))
        return {"PATH": path}

    def test_without_python3_any_non_ascii_path_is_denied(self):
        env = self.no_python_path()
        self.assertIsNone(shutil.which("python3", path=env["PATH"]))
        clean = self.t.top / "Caf\u00e9" / "src"
        clean.mkdir(parents=True)
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assert_nfc_deny(tool, str(clean), env)
        self.assert_nfc_deny("Read", str(clean / "a.py"), env)

    def test_without_python3_an_ascii_path_still_passes(self):
        env = self.no_python_path()
        for tool in ("Grep", "Glob"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool, "src"), env)[:2], ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class EscapedDots(unittest.TestCase):
    """A backslash can build .. in a glob (.\\. is .. to bash). The client glob engine is unknown, so the guard reads a
    filter with its backslashes removed as well (#626)."""

    def setUp(self):
        self.t = Tree(self)
        self.sub = self.t.root / "data" / "sub"
        self.sub.mkdir()

    def run_filter(self, tool, pattern):
        return run_guard(self.t.event(tool, str(self.sub), pattern))[:2]

    def test_an_escaped_dot_cannot_build_a_parent_segment(self):
        for pattern in (".\\./00_raw/*", ".{\\.,x}/00_raw/*", ".[\\.]/00_raw/*"):
            for tool in ("Glob", "Grep"):
                with self.subTest(tool=tool, pattern=pattern):
                    self.assertEqual(self.run_filter(tool, pattern)[0], "deny")

    def test_a_harmless_escape_still_passes(self):
        for tool in ("Glob", "Grep"):
            with self.subTest(tool=tool):
                self.assertEqual(self.run_filter(tool, "*\\.py"), ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class DepthBackstop(unittest.TestCase):
    """Item 7: the walk stops at depth 6. For a wildcard-only filter, which could reach any depth, the depth-7
    backstop denies when anything lies below the walk, so no deeper path is allowed without a read."""

    def setUp(self):
        self.t = Tree(self)

    def deep_raw(self, depth):
        """data/00_raw with 00_raw at the given depth below src/."""
        parts = [f"d{i}" for i in range(depth - 2)]
        raw = self.t.root.joinpath("src", *parts, "data", "00_raw")
        raw.mkdir(parents=True)
        (raw / "sample_cohort.csv").write_text("study_id\nZZTEST-004\n")

    def test_raw_data_at_or_below_the_backstop_is_denied_for_a_wildcard_only_filter(self):
        for depth in (7, 8, 9, 12):
            with self.subTest(depth=depth):
                self.deep_raw(depth)
                for tool, flt in (("Grep", "**/*"), ("Glob", "**/*"), ("Glob", "**")):
                    decision, reason, _ = run_guard(self.t.event(tool, "src", flt))
                    self.assertEqual(decision, "deny", (depth, tool, flt))
                    self.assertIn("made only of wildcards", reason)
                shutil.rmtree(self.t.root / "src" / ("d0" if depth > 2 else "data"))

    def test_raw_data_inside_the_walk_is_denied_for_any_filter(self):
        for depth in (2, 4, 6):
            with self.subTest(depth=depth):
                self.deep_raw(depth)
                for tool, flt in (("Grep", None), ("Grep", "*.csv"), ("Glob", "*.csv"), ("Glob", "**/*")):
                    decision, reason, _ = run_guard(self.t.event(tool, "src", flt))
                    self.assertEqual(decision, "deny", (depth, tool, flt))
                    self.assertIn("data/00_raw", reason)
                shutil.rmtree(self.t.root / "src" / ("d0" if depth > 2 else "data"))

    def test_a_link_at_depth_7_is_denied_for_a_wildcard_only_filter(self):
        deep = self.t.root.joinpath("src", *[f"d{i}" for i in range(6)])
        deep.mkdir(parents=True)
        (deep / "link").symlink_to(self.t.root / "skills")
        decision, reason, _ = run_guard(self.t.event("Glob", "src", "**/*"))
        self.assertEqual(decision, "deny")
        self.assertIn("made only of wildcards", reason)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class BraceDotDot(unittest.TestCase):
    """A brace in a Grep glob or Glob pattern can build a .. segment that the text check never sees, such as
    .{.,x}/00_raw/*. The guard expands braces and denies a segment that is exactly .. (#626)."""

    PATTERNS = (".{.,x}/00_raw/*", "{..,x}/00_raw/*", "{.,x}{.,y}/00_raw/*", "x/{../00_raw,y}/*",
                ".{.,{.,x}}/00_raw/*")

    def setUp(self):
        self.t = Tree(self)
        (self.t.root / "data" / "sub").mkdir()
        self.env = self.t.env()

    def test_a_brace_that_builds_a_dotdot_segment_is_denied(self):
        for tool in ("Glob", "Grep"):
            for pattern in self.PATTERNS:
                with self.subTest(tool=tool, pattern=pattern):
                    decision, reason, _ = run_guard(self.t.event(tool, "data/sub", pattern), self.env)
                    self.assertEqual(decision, "deny")
                    self.assertIn("with ..", reason)

    def test_the_literal_dotdot_is_still_denied(self):
        for tool in ("Glob", "Grep"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool, "data/sub", "../00_raw/*"), self.env)[0], "deny")

    def test_a_normal_brace_pattern_still_passes(self):
        for tool in ("Glob", "Grep"):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool, "src", "{pkg,skills}/*.py"), self.env)[:2],
                                 ("allow", ""))


@unittest.skipUnless(shutil.which("jq") and shutil.which("python3"), "the guard needs jq and python3")
class CheckErrors(unittest.TestCase):
    """A pre-check that cannot run is an error, not a clean result. The checks exit 0 for a problem and 1 for clean,
    so any other status (a crash, a broken interpreter, a parse failure) must deny, never allow (#626)."""

    def setUp(self):
        self.t = Tree(self)

    def assert_check_error(self, verdict):
        decision, reason, _ = verdict
        self.assertEqual(decision, "deny")
        self.assertIn("could not run its check", reason)

    def test_a_python3_that_crashes_denies_the_nfc_check(self):
        self.t.script("python3", "exit 3\n")
        for tool, path in (("Read", "/x/é.txt"), ("Grep", "/x/é")):
            with self.subTest(tool=tool):
                self.assert_check_error(run_guard(self.t.event(tool, path), self.t.env()))

    def test_a_broken_python_encoding_denies_the_nfc_check(self):
        env = self.t.env(PYTHONIOENCODING="bogus")
        for tool, path in (("Read", "/x/é.txt"), ("Grep", "/x/é")):
            with self.subTest(tool=tool):
                self.assert_check_error(run_guard(self.t.event(tool, path), env))

    def test_a_jq_that_fails_a_check_denies_the_call(self):
        real = shutil.which("jq")
        # Pass every call through, except one whose program holds "explode" (the control and blank checks).
        self.t.script("jq", f'case "$*" in *explode*) exit 3 ;; esac\nexec "{real}" "$@"\n')
        for tool, path in (("Read", self.t.root / "src" / "pkg" / "a.py"), ("Grep", "src"), ("Glob", "src")):
            with self.subTest(tool=tool):
                self.assert_check_error(run_guard(self.t.event(tool, path), self.t.env()))

    def test_a_clean_ascii_read_still_passes(self):
        event = self.t.event("Read", self.t.root / "src" / "pkg" / "a.py")
        self.assertEqual(run_guard(event, self.t.env())[:2], ("allow", ""))

    def test_a_composed_name_still_passes(self):
        for tool, path in (("Read", self.t.root / "src" / "Café.txt"), ("Grep", "src/Café")):
            with self.subTest(tool=tool):
                self.assertEqual(run_guard(self.t.event(tool, path), self.t.env())[:2], ("allow", ""))
