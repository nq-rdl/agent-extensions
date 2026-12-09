"""The data-request raw-data guard under Codex (issue #631).

Codex 0.173.0 (the codex-rs source at tag rust-v0.173.0) has no dedicated tool that reads, lists or searches files.
Reads go through the shell tools (exec_command, shell_command) or code mode. view_image reads a file by its `path`
argument, and every function tool sends PreToolUse with its own name and its JSON arguments as tool_input. Codex reads
"onFailure": "block" on a command hook from 0.173.0. Earlier versions ignore the key, because the handler config does
not deny unknown fields.

These tests pin:

* both Codex PreToolUse groups route to the adapter and set "onFailure": "block", in the canonical and the packaged copy;
* view_image under data/00_raw/ is denied through the adapter, and outside data/ it passes;
* an apply_patch that adds, updates, deletes or moves a file under data/00_raw/ is denied;
* the adapter denies an event that is empty, is not JSON or is not a JSON object, for both guard modes;
* the in-script fail-closed layers hold under the adapter: a hung step is denied by the watchdog, and an error in the
  guard or in the adapter itself is denied, never allowed by silence.

The events are synthetic Codex events. No model call is made. All values are synthetic.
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
PACKAGED = REPO / "dist" / "codex" / "plugins" / "data-request"
CODEX_COPIES = ("hooks/codex/data-request/hooks.json", "dist/codex/plugins/data-request/hooks/hooks.json")
GUARD_CMD = 'bash "${PLUGIN_ROOT}/hooks/adapter.sh" data-request-guard'
CODEX_TIMEOUT = 10


def run_adapter(stdin, mode="data-request-guard", plugin=PACKAGED, extra_env=None, cwd=None):
    """Runs the packaged adapter once, as Codex does. Returns (decision, reason, seconds, returncode)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("SQLREVIEW_") and k != "BASH_ENV"}
    env["PLUGIN_ROOT"] = str(plugin)
    env.update(extra_env or {})
    start = time.monotonic()
    r = subprocess.run([BASH, str(plugin / "hooks" / "adapter.sh"), mode], input=stdin, text=True,
                       capture_output=True, env=env, timeout=60, cwd=cwd)
    took = time.monotonic() - start
    out = r.stdout.strip()
    if not out:
        return "allow", "", took, r.returncode
    lines = out.splitlines()
    if len(lines) != 1:
        hso = json.loads(out)["hookSpecificOutput"]  # the adapter pretty-prints a passed-on decision
    else:
        hso = json.loads(lines[0])["hookSpecificOutput"]
    return hso["permissionDecision"], hso["permissionDecisionReason"], took, r.returncode


class Wiring(unittest.TestCase):
    def test_both_codex_groups_reach_the_adapter_and_block_on_failure(self):
        for rel in CODEX_COPIES:
            groups = json.loads((REPO / rel).read_text())["hooks"]["PreToolUse"]
            self.assertEqual(sorted(g["matcher"] for g in groups), ["^(apply_patch|Write|Edit)$", "^view_image$"])
            for group in groups:
                with self.subTest(file=rel, matcher=group["matcher"]):
                    self.assertEqual(len(group["hooks"]), 1)
                    hook = group["hooks"][0]
                    self.assertEqual(hook["command"], GUARD_CMD)
                    self.assertEqual(hook.get("onFailure"), "block")
                    self.assertEqual(hook.get("timeout"), CODEX_TIMEOUT)


class Tree:
    def __init__(self, case):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.root = self.top / "proj"
        for d in ("data/00_raw", "src", ".sqlreview/reviews/a"):
            (self.root / d).mkdir(parents=True)
        (self.root / "data" / "00_raw" / "scan.png").write_bytes(b"\x89PNG ZZTEST-001")
        (self.root / "src" / "chart.png").write_bytes(b"\x89PNG")

    def bash_env(self, body):
        path = self.top / "bash_env.sh"
        path.write_text(body)
        return str(path)

    def view_image(self, path):
        return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "view_image", "cwd": str(self.root),
                           "tool_input": {"path": str(path)}})

    def patch(self, rel):
        return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "cwd": str(self.root),
                           "tool_input": {"command": f"*** Begin Patch\n*** Update File: {rel}\n@@\n-a\n+b\n*** End Patch"}})

    def raw_patch(self, text, field="command"):
        return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "cwd": str(self.root),
                           "tool_input": {field: text}})


@unittest.skipUnless(shutil.which("jq"), "the adapter and the guard need jq")
class ViewImage(unittest.TestCase):
    def setUp(self):
        self.t = Tree(self)

    def test_view_image_under_data_00_raw_is_denied(self):
        for path in (self.t.root / "data" / "00_raw" / "scan.png", "data/00_raw/scan.png",
                     self.t.root / "src" / ".." / "data" / "00_raw" / "scan.png"):
            with self.subTest(path=str(path)):
                decision, reason, _, rc = run_adapter(self.t.view_image(path))
                self.assertEqual((decision, rc), ("deny", 0))
                self.assertIn("data/00_raw", reason)
                self.assertNotIn("ZZTEST", reason)

    def test_view_image_outside_data_passes(self):
        self.assertEqual(run_adapter(self.t.view_image(self.t.root / "src" / "chart.png"))[:2], ("allow", ""))

    def test_view_image_with_no_usable_path_is_denied(self):
        for tool_input in ({}, {"path": ""}, {"path": 7}, {"path": "~/data/00_raw/scan.png"}):
            with self.subTest(tool_input=tool_input):
                event = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "view_image",
                                    "cwd": str(self.t.root), "tool_input": tool_input})
                self.assertEqual(run_adapter(event)[0], "deny")


@unittest.skipUnless(shutil.which("jq"), "the adapter needs jq")
class MalformedEvents(unittest.TestCase):
    BAD = ("", "   \n", "not json", "{", "[]", "null", "42", '"PreToolUse"', '[{"tool_name": "view_image"}]')

    def test_a_malformed_event_is_denied_by_each_guard_mode(self):
        plugins = {"data-request-guard": PACKAGED, "redhat-docs-guard": REPO / "dist" / "codex" / "plugins" / "redhat"}
        for mode, plugin in plugins.items():
            for stdin in self.BAD:
                with self.subTest(mode=mode, stdin=stdin):
                    decision, reason, _, rc = run_adapter(stdin, mode=mode, plugin=plugin)
                    self.assertEqual((decision, rc), ("deny", 0))
                    self.assertIn("not a JSON object", reason)

    def test_a_malformed_event_still_passes_an_advisory_mode(self):
        plugin = REPO / "dist" / "codex" / "plugins" / "tech-writing"
        for stdin in ("", "not json", "[]"):
            with self.subTest(stdin=stdin):
                self.assertEqual(run_adapter(stdin, mode="stylepedia-reminder", plugin=plugin)[:2], ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the adapter and the guard need jq")
class FailClosedUnderTheAdapter(unittest.TestCase):
    """Codex before 0.173.0 has no onFailure, so these layers are the only protection there."""

    def setUp(self):
        self.t = Tree(self)

    def hung(self, name):
        # The function sleeps only when an argument names the test tree, so the adapter itself is not slowed.
        return self.t.bash_env(f'{name}() {{ case "$*" in *"{self.t.top}"*) sleep 12 ;; esac; builtin {name} "$@"; }}\n')

    def test_a_hung_step_is_denied_by_the_watchdog_before_the_codex_timeout(self):
        env = {"BASH_ENV": self.hung("cd"), "SQLREVIEW_GUARD_DEADLINE": "2"}
        for stdin in (self.t.view_image(self.t.root / "src" / "chart.png"),
                      self.t.patch(".sqlreview/reviews/a/review.draft.json")):
            with self.subTest(stdin=stdin[:60]):
                decision, reason, took, rc = run_adapter(stdin, extra_env=env, cwd=self.t.root)
                self.assertEqual((decision, rc), ("deny", 0))
                self.assertIn("did not finish", reason)
                self.assertLess(took, CODEX_TIMEOUT - 2)

    def test_a_hung_adapter_step_is_denied_by_the_adapter_deadline(self):
        # The hang is in the adapter's own read of the event, outside the guard and its watchdog.
        env = {"BASH_ENV": self.t.bash_env('jq() { case "$*" in *hook_event_name*) sleep 20 ;; esac; command jq "$@"; }\n')}
        decision, reason, took, rc = run_adapter(self.t.view_image(self.t.root / "src" / "chart.png"), extra_env=env)
        self.assertEqual((decision, rc), ("deny", 0))
        self.assertIn("did not finish its checks within 9 seconds", reason)
        self.assertLess(took, CODEX_TIMEOUT)

    def test_an_error_inside_the_guard_is_denied(self):
        env = {"BASH_ENV": self.t.bash_env('awk() { kill -KILL $$; }\n')}
        decision, reason, _, rc = run_adapter(self.t.view_image(self.t.root / "src" / "chart.png"), extra_env=env)
        self.assertEqual((decision, rc), ("deny", 0))
        self.assertIn("internal error", reason)

    def test_an_error_in_the_adapter_itself_is_denied(self):
        # jq passes the object check, then fails: the worker stops under set -e with no output. The supervisor must
        # print its own fixed deny, with no jq.
        env = {"BASH_ENV": self.t.bash_env('jq() { case "$*" in *"type == \\"object\\""*) command jq "$@" ;; *) return 3 ;; esac; }\n')}
        for stdin in (self.t.view_image(self.t.root / "src" / "chart.png"),
                      self.t.patch(".sqlreview/reviews/a/review.draft.json")):
            with self.subTest(stdin=stdin[:60]):
                decision, reason, _, rc = run_adapter(stdin, extra_env=env)
                self.assertEqual((decision, rc), ("deny", 0))
                self.assertIn("adapter stopped with an internal error", reason)

    def test_a_decision_the_adapter_cannot_rewrite_is_still_a_deny(self):
        # The adapter rewrites a guard decision with jq walk. A jq that fails only there must not drop the deny.
        env = {"BASH_ENV": self.t.bash_env('jq() { case "$*" in *walk*) return 5 ;; esac; command jq "$@"; }\n')}
        decision, _, _, rc = run_adapter(self.t.view_image(self.t.root / "data" / "00_raw" / "scan.png"), extra_env=env)
        self.assertEqual((decision, rc), ("deny", 0))


@unittest.skipUnless(shutil.which("jq"), "the adapter and the guard need jq")
class ApplyPatchParsing(unittest.TestCase):
    """Codex trims every patch line with Rust str::trim before it matches a header, so an indented header is real."""

    PROTECTED = ".sqlreview/reviews/a/review.json"

    def setUp(self):
        self.t = Tree(self)

    def add(self, path, indent="", marker="Add File"):
        return f"*** Begin Patch\n{indent}*** {marker}: {path}\n+x\n*** End Patch"

    def test_the_column_zero_header_is_denied(self):
        decision, _, _, rc = run_adapter(self.t.raw_patch(self.add(self.PROTECTED)))
        self.assertEqual((decision, rc), ("deny", 0))

    def test_an_indented_header_is_denied_like_the_column_zero_form(self):
        for indent in (" ", "\t", "   ", "\u00a0", "\u3000", "\u2003", "\u0085", "\x0b", " \u00a0\t"):
            for marker in ("Add File", "Update File", "Delete File", "Move to"):
                with self.subTest(indent=indent, marker=marker):
                    decision, _, _, rc = run_adapter(self.t.raw_patch(self.add(self.PROTECTED, indent, marker)))
                    self.assertEqual((decision, rc), ("deny", 0))

    def test_a_header_with_trailing_white_space_is_denied(self):
        for tail in (" ", "\t", "\u00a0", "\u3000"):
            with self.subTest(tail=tail):
                decision, _, _, _ = run_adapter(self.t.raw_patch(self.add(self.PROTECTED) .replace("\n+x", tail + "\n+x")))
                self.assertEqual(decision, "deny")

    def test_an_indented_header_inside_an_update_hunk_is_denied(self):
        text = ("*** Begin Patch\n*** Update File: src/ok.py\n@@\n-a\n+b\n \u00a0*** Add File: " + self.PROTECTED +
                "\n+x\n*** End Patch")
        self.assertEqual(run_adapter(self.t.raw_patch(text))[0], "deny")

    def test_an_indented_header_to_an_ordinary_path_still_passes(self):
        for indent in ("", " ", "\t", "\u00a0", "\u3000"):
            with self.subTest(indent=indent):
                decision, _, _, rc = run_adapter(self.t.raw_patch(self.add("src/ok.py", indent)))
                self.assertEqual((decision, rc), ("allow", 0))

    def test_a_patch_field_is_read_when_there_is_no_command(self):
        self.assertEqual(run_adapter(self.t.raw_patch(self.add(self.PROTECTED, " "), field="patch"))[0], "deny")


@unittest.skipUnless(shutil.which("jq"), "the adapter and the guard need jq")
class ApplyPatchRawData(unittest.TestCase):
    """An apply_patch that writes under data/00_raw/ is denied (#647, #652), in each header form Codex applies."""

    def setUp(self):
        self.t = Tree(self)

    def assert_denied(self, text):
        decision, reason, _, rc = run_adapter(self.t.raw_patch(text))
        self.assertEqual((decision, rc), ("deny", 0))
        self.assertIn("data/00_raw", reason)
        self.assertNotIn("ZZTEST", reason)

    def test_each_header_kind_into_data_00_raw_is_denied(self):
        raw = "data/00_raw/extract.csv"
        patches = {
            "add": f"*** Begin Patch\n*** Add File: {raw}\n+ZZTEST-002\n*** End Patch",
            "update": f"*** Begin Patch\n*** Update File: {raw}\n@@\n-a\n+b\n*** End Patch",
            "delete": f"*** Begin Patch\n*** Delete File: {raw}\n*** End Patch",
            "move": f"*** Begin Patch\n*** Update File: src/ok.py\n*** Move to: {raw}\n@@\n-a\n+b\n*** End Patch",
        }
        for kind, text in patches.items():
            with self.subTest(kind=kind):
                self.assert_denied(text)

    def test_other_spellings_of_a_data_00_raw_path_are_denied(self):
        for path in (str(self.t.root / "data" / "00_raw" / "extract.csv"), "src/../data/00_raw/extract.csv",
                     "./data/00_raw/extract.csv"):
            for indent in ("", " ", "\u00a0"):
                with self.subTest(path=path, indent=indent):
                    self.assert_denied(f"*** Begin Patch\n{indent}*** Add File: {path}\n+x\n*** End Patch")

    def test_a_raw_data_file_among_ordinary_files_is_denied(self):
        self.assert_denied("*** Begin Patch\n*** Add File: src/ok.txt\n+x\n"
                           "*** Delete File: data/00_raw/scan.png\n*** End Patch")

    def test_a_patch_outside_data_00_raw_passes(self):
        for path in ("src/ok.txt", "data/01_interim/out.csv"):
            with self.subTest(path=path):
                text = f"*** Begin Patch\n*** Add File: {path}\n+x\n*** End Patch"
                self.assertEqual(run_adapter(self.t.raw_patch(text))[:2], ("allow", ""))


@unittest.skipUnless(shutil.which("jq"), "the adapter and the guard need jq")
class ApplyPatchShape(unittest.TestCase):
    def setUp(self):
        self.t = Tree(self)

    def event(self, tool_input):
        return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "cwd": str(self.t.root),
                           "tool_input": tool_input})

    def test_a_patch_that_is_not_a_string_is_denied(self):
        for tool_input in ({"command": 5}, {"command": ["x"]}, {"patch": {}}, {"command": {"a": 1}}, {"command": True},
                           {"command": 5, "patch": "*** Begin Patch\n*** End Patch"}, {}, {"command": None}):
            with self.subTest(tool_input=tool_input):
                decision, reason, _, rc = run_adapter(self.event(tool_input))
                self.assertEqual((decision, rc), ("deny", 0))
                self.assertIn("not a string", reason)

    def test_a_string_patch_still_passes(self):
        for tool_input in ({"command": "*** Begin Patch\n*** Add File: src/ok.py\n+x\n*** End Patch"},
                           {"patch": "*** Begin Patch\n*** Add File: src/ok.py\n+x\n*** End Patch"}):
            with self.subTest(tool_input=tool_input):
                self.assertEqual(run_adapter(self.event(tool_input))[0], "allow")


@unittest.skipUnless(shutil.which("jq"), "the adapter and the guard need jq")
class LargeAdd(unittest.TestCase):
    def setUp(self):
        self.t = Tree(self)
        self.body = "".join("+" + "x" * 99 + "\n" for _ in range(3000))  # 300 KB

    def test_a_large_add_to_an_ordinary_file_is_checked_and_passes(self):
        text = f"*** Begin Patch\n*** Add File: src/big.py\n{self.body}*** End Patch"
        decision, reason, _, rc = run_adapter(self.t.raw_patch(text))
        self.assertEqual((decision, rc), ("allow", 0), reason)

    def test_a_large_add_to_a_protected_file_is_denied_by_the_guard_rule(self):
        text = f"*** Begin Patch\n*** Add File: .sqlreview/reviews/a/review.json\n{self.body}*** End Patch"
        decision, reason, _, rc = run_adapter(self.t.raw_patch(text))
        self.assertEqual((decision, rc), ("deny", 0))
        self.assertIn("Authoritative SQL review files", reason)


@unittest.skipUnless(shutil.which("jq"), "the adapter and the guard need jq")
class ApplyPatchNeverAsks(unittest.TestCase):
    """Codex continues a call on `ask`, so an apply_patch must never end in one."""

    def test_an_edit_of_the_config_through_a_directory_symlink_is_denied_not_asked(self):
        t = Tree(self)
        (t.root / ".sqlreview" / "config.json").write_text('{"schemaVersion": 2}')
        (t.root / "src" / "sr").symlink_to("../.sqlreview")
        text = "*** Begin Patch\n*** Update File: src/sr/config.json\n@@\n-a\n+b\n*** End Patch"
        decision, _, _, rc = run_adapter(t.raw_patch(text))
        self.assertEqual((decision, rc), ("deny", 0))


@unittest.skipUnless(shutil.which("jq"), "the adapter and the guard need jq")
class LiftAttribution(unittest.TestCase):
    """Which lines are added follows the Codex 0.173.0 parser states. Every checked path gets all added lines."""

    EXEC = '    cur.execute(f"SELECT * FROM t WHERE a = {x}")'

    def setUp(self):
        self.t = Tree(self)
        (self.t.root / ".sqlreview" / "config.json").write_text(
            '{"schemaVersion": 2, "guard": {"require_lift_for_string_sql": true}}')

    def decide(self, body):
        return run_adapter(self.t.raw_patch("*** Begin Patch\n" + body + "\n*** End Patch"))[0]

    def test_the_baseline_is_denied_by_the_lift_rule(self):
        self.assertEqual(self.decide(f"*** Update File: src/x.py\n@@\n+{self.EXEC}"), "deny")

    def test_an_indented_header_inside_an_update_hunk_is_a_context_line(self):
        for indent in (" ", "\t", "\u3000", "\u00a0"):
            with self.subTest(indent=indent):
                body = f"*** Update File: src/x.py\n@@\n{indent}*** Update File: notes.txt\n+{self.EXEC}"
                self.assertEqual(self.decide(body), "deny")

    def test_an_indented_move_to_inside_an_update_hunk_is_a_context_line(self):
        body = f"*** Update File: src/x.py\n@@\n *** Move to: notes.txt\n+{self.EXEC}"
        self.assertEqual(self.decide(body), "deny")

    def test_an_indented_add_header_in_the_start_state_still_takes_the_added_lines(self):
        for indent in (" ", "\u3000"):
            with self.subTest(indent=indent):
                self.assertEqual(self.decide(f"{indent}*** Add File: src/x.py\n+{self.EXEC}"), "deny")

    def test_a_trailing_white_space_header_in_an_update_hunk_still_switches_file(self):
        body = f"*** Update File: notes.txt\n@@\n*** Update File: src/x.py \n+{self.EXEC}"
        self.assertEqual(self.decide(body), "deny")

    def test_an_added_file_with_a_backslash_in_its_path_is_checked(self):
        self.assertEqual(self.decide(f"*** Add File: src/a\\b.py\n+{self.EXEC}"), "deny")

    def test_lines_that_a_later_hunk_moves_into_a_python_file_are_checked(self):
        # Codex applies hunks in order, so lines added to t.txt end up in src/c.py after the move.
        for first in (f"*** Add File: t.txt\n+ctx\n+{self.EXEC}",
                      f"*** Update File: t.txt\n@@\n ctx\n+{self.EXEC}",
                      f"*** Add File: src/t.txt\n+ctx\n+{self.EXEC}"):
            with self.subTest(first=first[:24]):
                src = first.split("\n")[0].split(": ")[1]
                body = f"{first}\n*** Update File: {src}\n*** Move to: src/c.py\n@@\n ctx"
                self.assertEqual(self.decide(body), "deny")

    def test_every_checked_path_gets_every_added_line(self):
        # Chosen on purpose: a clean .py edit next to an added file with string-built SQL is denied.
        body = f"*** Update File: src/a.py\n@@\n-a\n+b\n*** Add File: docs/n.md\n+{self.EXEC}"
        self.assertEqual(self.decide(body), "deny")

    def test_added_lines_of_a_non_python_file_alone_still_pass(self):
        self.assertEqual(self.decide(f"*** Add File: notes.txt\n+{self.EXEC}"), "allow")


if __name__ == "__main__":
    unittest.main()
