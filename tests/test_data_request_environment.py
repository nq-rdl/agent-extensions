"""Execution-environment evidence after an operator run (#602).

`release.sh environment RUN HEAD` compares the commit of the operator run with the checked hand-off or
release head. It reports a change to runtime_ref or framework_ref (`.copier-answers.yml`), to their
effective dependency pins (`pyproject.toml` or `pixi.toml`) and to `pixi.lock`, and it holds (exit 12).
A docs-only change does not hold. Only a human acceptance in the ledger's `environment_acceptances`,
bound to the run commit and to the environment fingerprint at the head, lifts the hold. A CI waiver
does not. The triage hand-off and the release skill use the same command.

All fixtures are synthetic. The runner strips GIT_* and SQLREVIEW_* variables.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import gh_mock

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "skills" / "data-request-setup" / "scripts"
SQLREVIEW = SCRIPTS / "sqlreview.sh"
RELEASE = SCRIPTS / "release.sh"
TICKET = "example-org/service-desk#90210"
PR = "example-org/THHSRDLENQ-99186#4"
# The hand-off of the test entries. An acceptance source must be on the hand-off PR or the ticket of its entry.
HANDOFF = {"pr": PR, "head_sha": "c" * 40, "reviewer": "reviewer-handle", "board_state": "pending", "date": "2026-12-03"}


def clean_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SQLREVIEW_"))}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    return env


def run(script, args, cwd):
    return subprocess.run(["bash", str(script), *args], cwd=cwd, env=clean_env(), capture_output=True,
                          text=True, timeout=60)


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True,
                          env=clean_env()).stdout.strip()


ANSWERS = "_commit: v0.5.11\nruntime_ref: {runtime}\nframework_ref: {framework}\nproject_slug: sample_cohort\n"
PYPROJECT = """[project]
name = "sample-cohort"

[tool.pixi.pypi-dependencies]
query-builder = {{ git = "https://github.com/example-org/query-builder.git", rev = "{framework}", extras = ["harness"] }}

[tool.pixi.feature.extract.pypi-dependencies]
rdl-extract = {{ git = "https://github.com/example-org/scaffold.git", rev = "{runtime}", subdirectory = "packages/rdl-extract" }}
"""


def ledger(entries):
    return json.dumps({"schemaVersion": 1, "entries": entries}, indent=2)


def entry(**extra):
    base = {"ticket": TICKET, "enquiry": "THHSRDLENQ-99186", "stage": "handoff", "stages_done": [],
            "evidence_revision": {}, "stage_evidence": {}, "decisions": [], "blockers": [], "depends_on": [],
            "next_action": "engineer-handle: hand off",
            "verification": {"status": "unverified", "commands": [], "at": "2026-12-03"}}
    base.update(extra)
    return base


class Child:
    """A synthetic child with an initialised .sqlreview/, pinned runtime and framework, and a lock."""

    def __init__(self, tmp, pinned=True):
        self.root = Path(tmp)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "t@example.org")
        git(self.root, "config", "user.name", "t")
        r = run(SQLREVIEW, ["init"], self.root)
        assert r.returncode == 0, r.stderr
        self.write("README.md", "# sample cohort\n")
        if pinned:
            self.pin("v0.5.11", "v0.10.0")
            self.write("pixi.lock", "version: 6\npackages: [one]\n")
        self.commit("render")
        self.run_commit = self.head()

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def pin(self, runtime, framework, answers=True, pyproject=True):
        if answers:
            self.write(".copier-answers.yml", ANSWERS.format(runtime=runtime, framework=framework))
        if pyproject:
            self.write("pyproject.toml", PYPROJECT.format(runtime=runtime, framework=framework))

    def commit(self, msg):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", msg)

    def head(self):
        return git(self.root, "rev-parse", "HEAD")

    def environment(self, run_ref=None, head_ref="HEAD", ticket=None):
        opt = ["--ticket", ticket] if ticket else []
        return run(RELEASE, ["environment", *opt, run_ref or self.run_commit, head_ref], self.root)


def kinds(doc):
    return sorted(c["kind"] for c in doc["changes"])


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class Verdict(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.c = Child(self._tmp.name)

    def verdict(self, *args, code):
        r = self.c.environment(*args)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return json.loads(r.stdout), r.stderr

    def test_a_docs_only_change_after_the_run_does_not_hold(self):
        self.c.write("README.md", "# sample cohort\n\nRunbook moved.\n")
        self.c.write("docs/runbook.md", "Outputs\n")
        self.c.commit("docs")
        doc, err = self.verdict(code=0)
        self.assertEqual(doc["status"], "unchanged")
        self.assertEqual(doc["changes"], [])
        self.assertFalse(doc["hold"])
        self.assertEqual(doc["run"]["commit"], self.c.run_commit)
        self.assertEqual(doc["head"]["commit"], self.c.head())
        self.assertTrue(doc["run_in_head"])
        self.assertNotIn("environment hold", err)

    def test_a_runtime_change_holds_and_names_the_commits_and_dependencies(self):
        self.c.pin("v0.5.12", "v0.10.0")
        self.c.write("pixi.lock", "version: 6\npackages: [two]\n")
        self.c.commit("move the runtime")
        doc, err = self.verdict(code=12)
        self.assertEqual(doc["status"], "changed")
        self.assertTrue(doc["hold"])
        self.assertEqual(kinds(doc), ["lock", "runtime_pin", "runtime_ref"])
        ref = next(c for c in doc["changes"] if c["kind"] == "runtime_ref")
        self.assertEqual((ref["path"], ref["from"], ref["to"]), (".copier-answers.yml", "v0.5.11", "v0.5.12"))
        pin = next(c for c in doc["changes"] if c["kind"] == "runtime_pin")
        self.assertEqual(pin["path"], "pyproject.toml")
        self.assertIn("v0.5.11", pin["from"])
        self.assertIn("v0.5.12", pin["to"])
        self.assertIn("environment hold", err)
        self.assertIn(self.c.run_commit[:12], err)
        self.assertIn(self.c.head()[:12], err)
        for name in ("runtime_ref", "runtime_pin", "lock"):
            self.assertIn(name, err)
        self.assertIn("operator run", err)
        self.assertIn("environment_acceptances", err)

    def test_a_framework_change_holds(self):
        self.c.pin("v0.5.11", "v0.11.0")
        self.c.commit("move the framework")
        doc, _ = self.verdict(code=12)
        self.assertEqual(kinds(doc), ["framework_pin", "framework_ref"])

    def test_a_framework_pin_moved_without_the_answer_holds(self):
        self.c.pin("v0.5.11", "v0.11.0", answers=False)
        self.c.commit("hand-edit the pin")
        doc, _ = self.verdict(code=12)
        self.assertEqual(kinds(doc), ["framework_pin"])

    def test_a_lock_only_change_holds(self):
        self.c.write("pixi.lock", "version: 6\npackages: [three]\n")
        self.c.commit("relock")
        doc, _ = self.verdict(code=12)
        self.assertEqual(kinds(doc), ["lock"])

    def test_a_pin_in_pixi_toml_counts(self):
        self.c.write("pixi.toml", '[pypi-dependencies]\nrdl-extract = { git = "x", rev = "v0.5.11" }\n')
        self.c.commit("pixi.toml pin")
        self.c.run_commit = self.c.head()
        self.c.write("pixi.toml", '[pypi-dependencies]\nrdl-extract = { git = "x", rev = "v0.5.13" }\n')
        self.c.commit("move pixi.toml pin")
        doc, _ = self.verdict(code=12)
        self.assertEqual([(c["kind"], c["path"]) for c in doc["changes"]], [("runtime_pin", "pixi.toml")])

    def test_a_removed_lock_holds(self):
        (self.c.root / "pixi.lock").unlink()
        self.c.commit("drop lock")
        doc, _ = self.verdict(code=12)
        self.assertEqual(kinds(doc), ["lock"])
        self.assertIsNone(doc["changes"][0]["to"])

    def test_the_run_commit_as_head_does_not_hold(self):
        doc, _ = self.verdict(self.c.run_commit, self.c.run_commit, code=0)
        self.assertEqual(doc["status"], "unchanged")

    def test_a_change_that_is_reverted_before_the_head_does_not_hold(self):
        self.c.write("pixi.lock", "version: 6\npackages: [two]\n")
        self.c.commit("relock")
        self.c.write("pixi.lock", "version: 6\npackages: [one]\n")
        self.c.commit("revert relock")
        doc, _ = self.verdict(code=0)
        self.assertEqual(doc["status"], "unchanged")

    def test_a_head_that_does_not_contain_the_run_is_reported(self):
        base = self.c.run_commit
        self.c.write("README.md", "other\n")
        self.c.commit("after")
        head = self.c.head()
        git(self.c.root, "checkout", "-q", "-b", "side", base + "~0")
        self.c.write("notes.md", "side\n")
        self.c.commit("side")
        doc, _ = self.verdict(head, self.c.head(), code=0)
        self.assertFalse(doc["run_in_head"])

    def test_an_unknown_ref_is_an_error(self):
        r = self.c.environment("no-such-ref")
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_the_fingerprint_is_stable_across_docs_commits_and_moves_with_the_environment(self):
        first, _ = self.verdict(self.c.run_commit, self.c.run_commit, code=0)
        self.c.write("README.md", "docs\n")
        self.c.commit("docs")
        second, _ = self.verdict(code=0)
        self.assertEqual(first["environment_sha256"], second["environment_sha256"])
        self.assertRegex(second["environment_sha256"], "^[0-9a-f]{64}$")
        self.c.write("pixi.lock", "version: 6\npackages: [two]\n")
        self.c.commit("relock")
        third, _ = self.verdict(code=12)
        self.assertNotEqual(second["environment_sha256"], third["environment_sha256"])


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class Legacy(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_a_project_that_pins_nothing_reports_not_pinned_without_a_hold(self):
        c = Child(self._tmp.name, pinned=False)
        c.write("README.md", "docs\n")
        c.commit("docs")
        r = c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["status"], "not-pinned")
        self.assertEqual(doc["changes"], [])
        self.assertIn("no environment pin was found, so the environment is not compared", r.stderr)

    def test_pins_added_after_the_run_hold(self):
        c = Child(self._tmp.name, pinned=False)
        c.pin("v0.5.11", "v0.10.0")
        c.write("pixi.lock", "version: 6\n")
        c.commit("pin later")
        r = c.environment()
        self.assertEqual(r.returncode, 12, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(kinds(doc), ["framework_pin", "framework_ref", "lock", "runtime_pin", "runtime_ref"])
        self.assertTrue(all(ch["from"] is None for ch in doc["changes"]))


def acceptance(run_commit, env_sha, head, **over):
    a = {"run_commit": run_commit, "environment_sha256": env_sha, "head_sha": head, "by": "engineer-handle",
         "at": "2026-12-03", "source": "https://github.com/example-org/THHSRDLENQ-99186/pull/4#issuecomment-1001",
         "reason": "The relock changes only a test-only dependency"}
    a.update(over)
    return a


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class AcceptanceBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.c = Child(self._tmp.name)
        self.c.write("pixi.lock", "version: 6\npackages: [two]\n")
        self.c.commit("relock")
        r = self.c.environment()
        self.assertEqual(r.returncode, 12, r.stderr)
        self.held = json.loads(r.stdout)
        # The human rule (#570): an acceptance counts only when its source comment is verified. A mocked GitHub API
        # answers for the two source comments these tests use, by the login in by, naming and accepting the run.
        thread = "https://api.github.com/repos/example-org/THHSRDLENQ-99186/issues/4"
        body = f"I accept the changed environment for run {self.c.run_commit[:12]}."
        patcher = mock.patch.dict(os.environ, gh_mock.install(self._tmp.name, {
            f"repos/example-org/THHSRDLENQ-99186/issues/comments/{n}":
                gh_mock.comment("engineer-handle", body, issue_url=thread) for n in (1001, 1002)}))
        patcher.start()
        self.addCleanup(patcher.stop)

    def record(self, **extra):
        extra.setdefault("handoff", dict(HANDOFF))
        self.c.write(".sqlreview/ledger.json", ledger([entry(**extra)]))
        self.c.commit("ledger")


class Acceptance(AcceptanceBase):
    def test_a_matching_acceptance_at_the_head_lifts_the_hold_and_is_reported(self):
        self.record(environment_acceptances=[
            acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"])])
        r = self.c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["status"], "accepted")
        self.assertFalse(doc["hold"])
        self.assertEqual(kinds(doc), ["lock"])
        acc = doc["acceptance"]
        self.assertEqual((acc["by"], acc["ticket"]), ("engineer-handle", TICKET))
        self.assertIn("issuecomment-1001", acc["source"])
        self.assertNotIn("reason", acc)
        self.assertIn("environment accepted", r.stderr)

    def test_an_acceptance_lapses_when_the_environment_changes_again(self):
        self.record(environment_acceptances=[
            acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"])])
        self.c.write("pixi.lock", "version: 6\npackages: [three]\n")
        self.c.commit("relock again")
        r = self.c.environment()
        self.assertEqual(r.returncode, 12, r.stderr)
        self.assertEqual(json.loads(r.stdout)["status"], "changed")
        self.assertIn("lapsed", r.stderr)

    def test_an_acceptance_for_another_run_does_not_apply(self):
        other = "0" * 40
        self.record(environment_acceptances=[
            acceptance(other, self.held["environment_sha256"], self.held["head"]["commit"])])
        self.assertEqual(self.c.environment().returncode, 12)

    def test_an_acceptance_with_a_head_sha_outside_the_head_history_does_not_lift(self):
        env = self.held["environment_sha256"]
        git(self.c.root, "checkout", "-q", "-b", "side")
        self.c.write("notes.md", "side\n")
        self.c.commit("side commit")
        side = self.c.head()
        git(self.c.root, "checkout", "-q", "main")
        for name, sha in (("unknown commit", "1" * 40), ("commit on another branch", side)):
            with self.subTest(head_sha=name):
                self.record(environment_acceptances=[acceptance(self.c.run_commit, env, sha)])
                r = self.c.environment()
                self.assertEqual(r.returncode, 12, r.stderr)
                self.assertIsNone(json.loads(r.stdout)["acceptance"])

    def test_a_later_acceptance_with_a_valid_head_sha_still_lifts(self):
        env = self.held["environment_sha256"]
        self.record(environment_acceptances=[acceptance(self.c.run_commit, env, self.held["head"]["commit"])])
        self.assertEqual(self.c.environment().returncode, 0)

    def test_ledger_ok_reports_the_ledger_check(self):
        r = self.c.environment()
        self.assertIsNone(json.loads(r.stdout)["ledger_ok"])
        self.record(environment_acceptances=[
            acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"])])
        self.assertIs(json.loads(self.c.environment().stdout)["ledger_ok"], True)
        self.record(environment_acceptances=[
            acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"], by="claude")])
        self.assertIs(json.loads(self.c.environment().stdout)["ledger_ok"], False)

    def test_the_help_lists_exit_11_before_12_and_keeps_its_precedence_note_with_11(self):
        out = " ".join(run(RELEASE, ["--help"], REPO).stdout.split())
        self.assertLess(out.index("· 11 "), out.index("· 12 "))
        self.assertRegex(out, r"· 11 .*11 takes precedence over 10\..*· 12 ")

    def test_an_uncommitted_acceptance_does_not_count(self):
        self.c.write(".sqlreview/ledger.json", ledger([entry(environment_acceptances=[
            acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"])])]))
        self.assertEqual(self.c.environment().returncode, 12)

    def test_a_ci_waiver_does_not_accept_changed_execution_evidence(self):
        head = self.held["head"]["commit"]
        self.record(gate_waivers=[{
            "gate": "ci", "check": "unit-tests", "head_sha": head, "issue": "example-org/example-scaffold#12",
            "by": "engineer-handle", "at": "2026-12-03",
            "source": "https://github.com/example-org/THHSRDLENQ-99186/pull/4#issuecomment-1002",
            "reason": "Known scaffold failure"}])
        r = self.c.environment()
        self.assertEqual(r.returncode, 12, r.stderr)

    def test_an_invalid_ledger_at_the_head_gives_no_acceptance(self):
        self.record(environment_acceptances=[
            acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"],
                       by="claude")])
        r = self.c.environment()
        self.assertEqual(r.returncode, 12, r.stderr)
        self.assertIn("ledger", r.stderr)
        self.assertIn("repair the ledger first", r.stderr)
        self.assertIn("sqlreview.sh ledger check", r.stderr)


UNPARSED_FORMS = {
    "split inline table": (
        "pixi.toml", "[pypi-dependencies]\nrdl-extract = {{ git = \"https://example.invalid/x.git\",\n"
        "  rev = \"{rev}\" }}\n"),
    "dotted table": (
        "pixi.toml", "[tool.pixi.pypi-dependencies.rdl-extract]\ngit = \"https://example.invalid/x.git\"\n"
        "rev = \"{rev}\"\n"),
    "PEP 508 string": (
        "pyproject.toml", "[project]\ndependencies = [\n  \"rdl-extract @ git+https://example.invalid/x@{rev}\",\n]\n"),
    "query-builder dotted table": (
        "pixi.toml", "[pypi-dependencies.query-builder]\ngit = \"x\"\nrev = \"{rev}\"\n"),
    "dotted name in a PEP 508 string": (
        "pyproject.toml", "[project]\ndependencies = [\n  \"rdl.extract @ git+https://example.invalid/x@{rev}\",\n]\n"),
    "dotted name in a PEP 508 string, mixed case": (
        "pyproject.toml", "[project]\ndependencies = [\n  \"Query.Builder @ git+https://example.invalid/x@{rev}\",\n]\n"),
    "repeated separator in a table key": (
        "pyproject.toml", "[tool.pixi.pypi-dependencies]\n\"rdl--extract\" = {{ git = \"x\",\n  rev = \"{rev}\" }}\n"),
    "name split by a backslash continuation": (
        "pyproject.toml", "[project]\ndescription = \"\"\"rdl-\\\n  extract @ git+https://example.invalid/x@{rev}\"\"\"\n"),
    "name split by a continuation after the separator": (
        "pixi.toml", "[project]\ndescription = \"\"\"query-b\\\nuilder @ x@{rev}\"\"\"\n"),
    "name split across a multi-line string": (
        "pixi.toml", "[project]\ndescription = \"\"\"query-\nbuilder @ x@{rev}\"\"\"\n"),
    "name as a key in a nested inline table": (
        "pixi.toml", "[feature.x]\npypi-dependencies = {{ rdl-extract = {{ git = 'u', rev = '{rev}' }} }}\n"),
    "query-builder as a key in an inline dependencies table": (
        "pixi.toml", "dependencies = {{ query-builder = '=={rev}' }}\n"),
    "name as a key in an inline sources table": (
        "pyproject.toml", "[tool.uv]\nsources = {{ query-builder = {{ git = 'u', rev = '{rev}' }} }}\n"),
    "name as a key in a nested tool.pixi table": (
        "pyproject.toml", "[tool]\npixi = {{ pypi-dependencies = {{ rdl-extract = {{ git = 'u', rev = '{rev}' }} }} }}\n"),
    "name as a second key in an inline table": (
        "pixi.toml", "[feature.x]\ndependencies = {{ numpy = '1', \"query-builder\" = '=={rev}' }}\n"),
    "name in a triple-quoted string": (
        "pyproject.toml", "[project]\ndependencies = [\"\"\"rdl-extract=={rev}\"\"\"]\n"),
    "name in a triple-quoted literal string": (
        "pyproject.toml", "[project]\ndependencies = ['''rdl-extract @ x@{rev}''']\n"),
}


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class UnparsedPins(unittest.TestCase):
    """A pin form that the single-line rule cannot read fails closed: any change to that manifest holds."""

    def child(self, name, rev):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c = Child(tmp.name, pinned=False)
        path, text = UNPARSED_FORMS[name]
        c.write(path, text.format(rev=rev))
        c.commit("pin in a form the helper cannot read")
        c.run_commit = c.head()
        return c, path, text

    def test_a_changed_rev_in_each_unreadable_form_holds(self):
        for name in UNPARSED_FORMS:
            with self.subTest(form=name):
                c, path, text = self.child(name, "v1")
                c.write(path, text.format(rev="v9"))
                c.commit("move the rev")
                r = c.environment()
                self.assertEqual(r.returncode, 12, r.stderr)
                doc = json.loads(r.stdout)
                self.assertEqual([(ch["kind"], ch["path"]) for ch in doc["changes"]], [("pin_unparsed", path)])
                self.assertRegex(doc["changes"][0]["to"], "^[0-9a-f]{40}$")

    def test_a_multiline_triple_quoted_string_holds_on_any_change(self):
        """The string opens and closes on lines other than the requirement (#602 review)."""
        for q in ('"' * 3, "\'" * 3):
            body = "[project]\ndependencies = [\n  %s\nrdl-extract @ git+https://example.invalid/repo.git@{rev}\n%s,\n]\n" % (q, q)
            other = "[project]\nname = '{rev}'\ndependencies = [\n  %s\nnumpy\n%s,\n]\n" % (q, q)
            for label, text, path in (("pin", body, "pyproject.toml"), ("pixi", body, "pixi.toml"),
                                      ("elsewhere", other, "pyproject.toml")):
                with self.subTest(quote=q, case=label):
                    tmp = tempfile.TemporaryDirectory()
                    self.addCleanup(tmp.cleanup)
                    c = Child(tmp.name, pinned=False)
                    c.write(path, text.format(rev="v1"))
                    c.commit("pin")
                    c.run_commit = c.head()
                    c.write(path, text.format(rev="v2"))
                    c.commit("move")
                    r = c.environment()
                    self.assertEqual(r.returncode, 12, r.stderr)
                    changes = json.loads(r.stdout)["changes"]
                    self.assertEqual([(ch["kind"], ch["path"]) for ch in changes], [("pin_unparsed", path)])

    def test_an_unchanged_multiline_manifest_does_not_hold(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c = Child(tmp.name, pinned=False)
        c.write("pyproject.toml", '[project]\ndescription = """\nfirst line\nsecond line\n"""\n')
        c.commit("multiline")
        c.run_commit = c.head()
        c.write("README.md", "docs\n")
        c.commit("docs")
        r = c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_multiline_string_inside_a_comment_does_not_count(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c = Child(tmp.name, pinned=False)
        text = '[project]\nname = "{rev}"\n# note = """\n# more\n'
        c.write("pyproject.toml", text.format(rev="v1"))
        c.commit("comment")
        c.run_commit = c.head()
        c.write("pyproject.toml", text.format(rev="v2"))
        c.commit("rename")
        r = c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_normalised_name_on_a_key_line_is_read_as_a_pin(self):
        for key in ("rdl_extract", "RDL.Extract", "rdl--extract"):
            with self.subTest(key=key):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                c = Child(tmp.name, pinned=False)
                text = '[tool.pixi.pypi-dependencies]\n"%s" = {{ git = "x", rev = "{rev}" }}\n' % key
                c.write("pyproject.toml", text.format(rev="v1"))
                c.commit("pin")
                c.run_commit = c.head()
                c.write("pyproject.toml", text.format(rev="v9"))
                c.commit("move")
                r = c.environment()
                self.assertEqual(r.returncode, 12, r.stderr)
                self.assertEqual([ch["kind"] for ch in json.loads(r.stdout)["changes"]], ["runtime_pin"])

    def test_an_unchanged_manifest_with_an_unreadable_form_does_not_hold(self):
        for name in UNPARSED_FORMS:
            with self.subTest(form=name):
                c, _, _ = self.child(name, "v1")
                c.write("README.md", "docs\n")
                c.commit("docs")
                r = c.environment()
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(json.loads(r.stdout)["status"], "unchanged")

    def test_a_comment_line_that_names_the_package_is_not_an_unreadable_pin(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c = Child(tmp.name, pinned=False)
        c.write("pixi.toml", "# rdl-extract is pinned in pyproject.toml\n[workspace]\nname = \"x\"\n")
        c.commit("comment")
        c.run_commit = c.head()
        c.write("pixi.toml", "# rdl-extract is pinned in pyproject.toml\n[workspace]\nname = \"y\"\n")
        c.commit("rename")
        r = c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["status"], "not-pinned")


TASKS = (
    '[tool.pixi.tasks]\n'
    'check = {{ cmd = "echo ok", description = "Check the pinned rdl-extract and query-builder versions" }}\n'
    'show = {{ cmd = "echo rdl-extract", description = "Show rdl-extract" }}\n'
)


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class NameMentions(unittest.TestCase):
    """Only a key at line start or a PEP 508 string that starts with the name is a pin."""

    def child(self, body):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c = Child(tmp.name, pinned=False)
        c.write("pyproject.toml", body.format(rev="v1"))
        c.commit("pin")
        c.run_commit = c.head()
        return c

    def test_a_mention_in_a_task_description_is_not_an_unreadable_pin(self):
        body = TASKS + '[tool.pixi.pypi-dependencies]\nrdl-extract = {{ git = "x", rev = "{rev}" }}\n'
        c = self.child(body)
        c.write("pyproject.toml", body.replace("Show rdl-extract", "Show it").format(rev="v1"))
        c.commit("edit a description")
        r = c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["changes"], [])
        c.write("pyproject.toml", body.format(rev="v2"))
        c.commit("move the pin")
        r = c.environment()
        self.assertEqual(r.returncode, 12, r.stderr)
        self.assertEqual([ch["kind"] for ch in json.loads(r.stdout)["changes"]], ["runtime_pin"])

    def test_a_pep_508_string_that_starts_with_the_name_is_a_pin(self):
        body = TASKS + '[project]\ndependencies = [\n  "rdl-extract @ git+https://example.invalid/x@{rev}",\n]\n'
        c = self.child(body)
        c.write("pyproject.toml", body.format(rev="v9"))
        c.commit("move")
        self.assertEqual(c.environment().returncode, 12)

    def test_the_same_pin_line_under_another_table_holds(self):
        line = 'rdl-extract = {{ git = "x", rev = "{rev}" }}\n'
        c = self.child("[tool.pixi.pypi-dependencies]\n" + line)
        c.write("pyproject.toml", ("[tool.pixi.feature.x.pypi-dependencies]\n" + line).format(rev="v1"))
        c.commit("move the line")
        r = c.environment()
        self.assertEqual(r.returncode, 12, r.stderr)
        self.assertEqual([ch["kind"] for ch in json.loads(r.stdout)["changes"]], ["runtime_pin"])


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class NullSpellings(unittest.TestCase):
    def test_every_yaml_null_spelling_reads_as_the_empty_value(self):
        for spelling in ("~", "null", "Null", "NULL", "~ # none"):
            with self.subTest(spelling=spelling):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                c = Child(tmp.name)
                c.write(".copier-answers.yml", ANSWERS.format(runtime="v0.5.11", framework=""))
                c.commit("empty")
                c.run_commit = c.head()
                c.write(".copier-answers.yml", ANSWERS.format(runtime="v0.5.11", framework=spelling))
                c.commit("null spelling")
                r = c.environment()
                self.assertEqual(r.returncode, 0, r.stderr)


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class QuotedNullSpellings(unittest.TestCase):
    """A quoted value is a literal ref, even when its text is a YAML null spelling."""

    def verdict(self, before, after):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c = Child(tmp.name)
        c.write(".copier-answers.yml", ANSWERS.format(runtime="v0.5.11", framework=before))
        c.commit("before")
        c.run_commit = c.head()
        c.write(".copier-answers.yml", ANSWERS.format(runtime="v0.5.11", framework=after))
        c.write("notes.txt", "a later docs change\n")
        c.commit("after")
        return c.environment()

    def test_a_change_from_unquoted_null_to_a_quoted_spelling_holds(self):
        for before, after in (("null", "'null'"), ("null", '"null"'), ("~", "'~'"), ("", "''"), ("null", '""')):
            with self.subTest(before=before, after=after):
                r = self.verdict(before, after)
                self.assertEqual(r.returncode, 12, r.stderr)
                self.assertEqual([ch["kind"] for ch in json.loads(r.stdout)["changes"]], ["framework_ref"])

    def test_an_unchanged_quoted_spelling_does_not_hold(self):
        r = self.verdict("'null'", "'null'")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_change_between_two_unquoted_null_spellings_does_not_hold(self):
        r = self.verdict("null", "NULL")
        self.assertEqual(r.returncode, 0, r.stderr)


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class AnswersForms(unittest.TestCase):
    """.copier-answers.yml is read as PyYAML reads it: the last duplicate wins, and a value form that the
    single-line rule cannot read fails closed."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.c = Child(self._tmp.name, pinned=False)

    def answers(self, text):
        self.c.write(".copier-answers.yml", text)
        self.c.commit("answers")

    def verdict(self, code):
        r = self.c.environment()
        self.assertEqual(r.returncode, code, r.stderr)
        return json.loads(r.stdout)

    def test_the_last_duplicate_key_is_the_value(self):
        self.answers("runtime_ref: v1\nproject_slug: x\nruntime_ref: v2\n")
        self.c.run_commit = self.c.head()
        self.answers("runtime_ref: v0\nproject_slug: x\nruntime_ref: v2\n")
        self.assertEqual(self.verdict(0)["status"], "unchanged")
        self.answers("runtime_ref: v0\nproject_slug: x\nruntime_ref: v3\n")
        doc = self.verdict(12)
        change = next(ch for ch in doc["changes"] if ch["kind"] == "runtime_ref")
        self.assertEqual((change["from"], change["to"]), ("v2", "v3"))

    def test_an_unreadable_value_form_holds_when_the_file_changes(self):
        for form in ("|\n  {rev}", ">\n  {rev}", "&pin {rev}", "*pin{rev}", "[{rev}]", "{{tag: {rev}}}"):
            for key in ("runtime_ref", "framework_ref"):
                with self.subTest(form=form, key=key):
                    self.answers("{}: {}\n".format(key, form.format(rev="v1")))
                    self.c.run_commit = self.c.head()
                    self.answers("{}: {}\n".format(key, form.format(rev="v9")))
                    doc = self.verdict(12)
                    self.assertEqual([(ch["kind"], ch["path"]) for ch in doc["changes"]],
                                     [("answers_unparsed", ".copier-answers.yml")])

    def test_a_plain_value_that_reads_unparsed_is_a_value(self):
        self.answers("runtime_ref: unparsed\n")
        self.c.run_commit = self.c.head()
        self.answers("runtime_ref: v2\n")
        doc = self.verdict(12)
        self.assertEqual([ch["kind"] for ch in doc["changes"]], ["runtime_ref"])

    def test_an_unreadable_value_form_does_not_hold_while_the_file_is_unchanged(self):
        self.answers("runtime_ref: |\n  v1\n")
        self.c.run_commit = self.c.head()
        self.c.write("README.md", "docs\n")
        self.c.commit("docs")
        self.assertEqual(self.verdict(0)["status"], "unchanged")

    def test_an_unreadable_key_form_holds_when_the_file_changes(self):
        forms = (
            '"{key}": {rev}\n',
            "'{key}': {rev}\n",
            "{key} : {rev}\n",
            "{{{key}: {rev}}}\n",
            "extra:\n  {key}: {rev}\n",
            "  {key}: {rev}\n",
            "{key}: first\n  {rev}\n",
            "{key}: first\n    {rev}\nother: x\n",
        )
        for form in forms:
            for key in ("runtime_ref", "framework_ref"):
                with self.subTest(form=form, key=key):
                    self.answers(form.format(key=key, rev="v1"))
                    self.c.run_commit = self.c.head()
                    self.answers(form.format(key=key, rev="v9"))
                    doc = self.verdict(12)
                    self.assertIn(("answers_unparsed", ".copier-answers.yml"),
                                  [(ch["kind"], ch["path"]) for ch in doc["changes"]])

    def test_an_escaped_quote_in_a_single_quoted_value_does_not_hide_a_change(self):
        self.answers("runtime_ref: 'it''s #a'\nframework_ref: x\n")
        self.c.run_commit = self.c.head()
        self.answers("runtime_ref: 'it''s #b'\nframework_ref: x\n")
        doc = self.verdict(12)
        change = next(ch for ch in doc["changes"] if ch["kind"] == "runtime_ref")
        self.assertEqual((change["from"], change["to"]), ("it's #a", "it's #b"))

    def test_a_comment_that_names_a_key_and_a_plain_key_line_are_readable(self):
        self.answers("# runtime_ref: v1\nruntime_ref: v1\nproject_slug: x\n")
        self.c.run_commit = self.c.head()
        self.answers("# runtime_ref: v2 changed comment\nruntime_ref: v1\nproject_slug: x\n")
        self.assertEqual(self.verdict(0)["status"], "unchanged")


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class TrailingComments(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.c = Child(self._tmp.name)

    def test_a_trailing_comment_on_an_answer_or_a_pin_does_not_hold(self):
        self.c.write(".copier-answers.yml", ANSWERS.format(runtime="v0.5.11  # the tested runtime", framework="'v0.10.0' # note"))
        self.c.write("pyproject.toml", PYPROJECT.format(runtime="v0.5.11", framework="v0.10.0").replace(
            'subdirectory = "packages/rdl-extract" }', 'subdirectory = "packages/rdl-extract" }   # tested'))
        self.c.commit("comments")
        r = self.c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["changes"], [])

    def test_a_hash_inside_a_quoted_value_or_without_a_space_is_not_stripped(self):
        for value in ("'v0.5.11 # new'", "v0.5.11#new"):
            with self.subTest(value=value):
                self.c.write(".copier-answers.yml", ANSWERS.format(runtime=value, framework="v0.10.0"))
                self.c.commit("hash in value")
                r = self.c.environment()
                self.assertEqual(r.returncode, 12, r.stderr)
                self.assertEqual([ch["kind"] for ch in json.loads(r.stdout)["changes"]], ["runtime_ref"])

    def test_a_comment_with_an_apostrophe_is_stripped_from_an_answer_and_a_pin(self):
        self.c.write(".copier-answers.yml", ANSWERS.format(runtime="v0.5.11 # it's the tested one", framework="v0.10.0"))
        self.c.write("pyproject.toml", PYPROJECT.format(runtime="v0.5.11", framework="v0.10.0").replace(
            'subdirectory = "packages/rdl-extract" }', 'subdirectory = "packages/rdl-extract" } # it\'s tested'))
        self.c.commit("apostrophe comments")
        r = self.c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["changes"], [])

    def test_a_changed_rev_still_holds_when_a_comment_follows(self):
        self.c.write("pyproject.toml", PYPROJECT.format(runtime="v0.5.12", framework="v0.10.0").replace(
            'subdirectory = "packages/rdl-extract" }', 'subdirectory = "packages/rdl-extract" } # moved'))
        self.c.commit("move")
        self.assertEqual(self.c.environment().returncode, 12)


DOTTED_PINS = {
    "dotted rev": 'query-builder.rev = "{rev}"\n',
    "underscore name": 'query_builder.rev = "{rev}"\n',
    "spaces around the dot": 'query-builder . rev = "{rev}"\n',
    "dotted git": 'query-builder.git = "{rev}"\n',
    "rdl-extract rev": 'rdl-extract.rev = "{rev}"\n',
    "quoted name": '"rdl-extract".rev = "{rev}"\n',
    "full dotted path": 'tool.pixi.pypi-dependencies.rdl-extract.rev = "{rev}"\n',
}


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class DottedKeysAndBareNames(unittest.TestCase):
    """Review of #602: dotted keys on a package name are never ignored, and a bare name is not a pin."""

    def child(self, body, rev="v1"):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c = Child(tmp.name, pinned=False)
        if body is not None:
            c.write("pixi.toml", body.format(rev=rev))
        c.commit("start")
        c.run_commit = c.head()
        return c

    def test_a_changed_dotted_key_holds_with_and_without_a_header(self):
        for name, line in DOTTED_PINS.items():
            for head in ("", "[pypi-dependencies]\n"):
                with self.subTest(form=name, header=head):
                    c = self.child(head + line)
                    c.write("pixi.toml", (head + line).format(rev="v9"))
                    c.commit("move")
                    r = c.environment()
                    self.assertEqual(r.returncode, 12, r.stderr)

    def test_an_unchanged_dotted_key_does_not_hold(self):
        c = self.child('[workspace]\nname = "x"\n[pypi-dependencies]\nquery-builder.rev = "{rev}"\n')
        c.write("README.md", "docs\n")
        c.commit("docs")
        self.assertEqual(c.environment().returncode, 0)

    UNRELATED = (
        '[workspace]\nname = "{rev}"\nkeywords = ["rdl-extract", "query-builder"]\n'
        '[tasks]\nrun = {{ cmd = ["rdl-extract", "run"], depends-on = ["rdl-extract"] }}\n'
        '[environments]\nextract = ["rdl-extract"]\n'
        '[project.optional-dependencies]\nextras = ["rdl-extract"]\n'
    )

    def test_a_bare_name_in_a_list_is_neither_a_pin_nor_unreadable(self):
        c = self.child(self.UNRELATED)
        c.write("pixi.toml", self.UNRELATED.format(rev="v2"))
        c.commit("edit an unrelated key")
        r = c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["changes"], [])

    def test_a_specifier_after_the_name_makes_it_a_pin(self):
        body = '[project]\nname = "x"\ndependencies = [\n  "rdl-extract @ git+https://example.invalid/x@{rev}",\n]\n'
        c = self.child(body)
        c.write("pixi.toml", body.format(rev="v2"))
        c.commit("move")
        self.assertEqual(c.environment().returncode, 12)

    def test_each_specifier_form_is_a_pin(self):
        for spec in ("==1", ">=1", "<=1", "~=1", "!=1", "<2", ">0", "===1", "[extra]", " ; python_version>'3'", " (>=1)"):
            with self.subTest(spec=spec):
                body = '[project]\ndependencies = ["rdl-extract%s", "x{rev}"]\n' % spec
                c = self.child(body)
                c.write("pixi.toml", body.format(rev="v2"))
                c.commit("edit")
                self.assertEqual(c.environment().returncode, 12)

    def test_a_dependency_added_with_a_specifier_holds(self):
        c = self.child('[project]\nname = "x"\n')
        c.write("pixi.toml", '[project]\nname = "x"\ndependencies = ["rdl-extract>=1"]\n')
        c.commit("add")
        self.assertEqual(c.environment().returncode, 12)

    def test_a_task_table_that_names_a_package_is_not_unreadable(self):
        body = '[feature.rdl-extract.tasks]\nrun = "echo {rev}"\n[tasks.query-builder-docs]\ncmd = "echo {rev}"\n'
        c = self.child(body)
        c.write("pixi.toml", body.format(rev="v2"))
        c.commit("edit tasks")
        r = c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["changes"], [])

    def test_a_dependency_table_form_that_names_a_package_stays_unreadable(self):
        for header in ("[tool.pixi.pypi-dependencies.rdl-extract]", "[feature.x.dependencies.query-builder]",
                       "[target.linux-64.pypi-dependencies.rdl-extract]", "[tool.uv.sources.query-builder]",
                       "[project.optional-dependencies.rdl-extract]", "[dependency-groups.rdl-extract]"):
            with self.subTest(header=header):
                body = header + '\ngit = "x"\nrev = "{rev}"\n'
                c = self.child(body)
                c.write("pixi.toml", body.format(rev="v9"))
                c.commit("move")
                r = c.environment()
                self.assertEqual(r.returncode, 12, r.stderr)


OTHER_TICKET = "example-org/service-desk#90211"


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class TicketScope(AcceptanceBase):
    """An acceptance counts only for the ticket that holds it (#602 review)."""

    def two_entries(self):
        acc = acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"])
        self.c.write(".sqlreview/ledger.json", ledger([
            entry(environment_acceptances=[acc], handoff=dict(HANDOFF)),
            entry(ticket=OTHER_TICKET, enquiry="THHSRDLENQ-99187")]))
        self.c.commit("ledger")

    def test_an_acceptance_in_ticket_a_does_not_lift_ticket_b(self):
        self.two_entries()
        r = self.c.environment(ticket=OTHER_TICKET)
        self.assertEqual(r.returncode, 12, r.stderr)
        self.assertEqual(json.loads(r.stdout)["status"], "changed")

    def test_the_ticket_that_holds_the_acceptance_lifts_the_hold(self):
        self.two_entries()
        r = self.c.environment(ticket=TICKET)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["acceptance"]["ticket"], TICKET)

    def test_several_entries_without_a_ticket_read_no_acceptance_and_say_so(self):
        self.two_entries()
        r = self.c.environment()
        self.assertEqual(r.returncode, 12, r.stderr)
        self.assertIn("environment note:", r.stderr)
        self.assertIn("--ticket", r.stderr)

    def test_a_one_entry_ledger_needs_no_ticket(self):
        acc = acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"])
        self.record(environment_acceptances=[acc])
        r = self.c.environment()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("--ticket", r.stderr)


@unittest.skipUnless(shutil.which("jq"), "the ledger check needs jq")
class LedgerSchema(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def check(self, e):
        f = self.root / "ledger.json"
        f.write_text(ledger([e]))
        return run(SQLREVIEW, ["ledger", "check", str(f)], self.root)

    def test_a_valid_acceptance_passes(self):
        r = self.check(entry(environment_acceptances=[acceptance("a" * 40, "b" * 64, "c" * 40)]))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_bad_acceptances_name_the_field(self):
        bad = [
            acceptance("a" * 40, "b" * 64, "c" * 40, by="github-actions"),
            acceptance("a" * 40, "b" * 64, "c" * 40, by="dependabot[bot]"),
            acceptance("a" * 39, "b" * 64, "c" * 40),
            acceptance("a" * 40, "B" * 64, "c" * 40),
            acceptance("a" * 40, "b" * 64, "c" * 40, source="unlinked (verbal)"),
            acceptance("a" * 40, "b" * 64, "c" * 40, reason=""),
            acceptance("a" * 40, "b" * 64, "c" * 40, scope="everything"),
        ]
        for a in bad:
            with self.subTest(a=a):
                r = self.check(entry(environment_acceptances=[a]))
                self.assertEqual(r.returncode, 4, r.stderr)
                self.assertIn("environment_acceptances", r.stderr)
        missing = acceptance("a" * 40, "b" * 64, "c" * 40)
        del missing["reason"]
        self.assertEqual(self.check(entry(environment_acceptances=[missing])).returncode, 4)

    def test_one_acceptance_per_run_and_environment(self):
        a = acceptance("a" * 40, "b" * 64, "c" * 40)
        self.assertEqual(self.check(entry(environment_acceptances=[a, dict(a)])).returncode, 4)

    def test_the_handoff_can_record_the_run_commit(self):
        handoff = {"pr": PR, "head_sha": "c" * 40, "reviewer": "reviewer-handle", "board_state": "pending",
                   "date": "2026-12-03"}
        self.assertEqual(self.check(entry(handoff=handoff)).returncode, 0)
        self.assertEqual(self.check(entry(handoff=dict(handoff, run_commit="a" * 40))).returncode, 0)
        r = self.check(entry(handoff=dict(handoff, run_commit="HEAD")))
        self.assertEqual(r.returncode, 4)
        self.assertIn("handoff", r.stderr)


def flat(path):
    return " ".join((REPO / path).read_text().split())


class SkillContract(unittest.TestCase):
    def test_the_handoff_gate_runs_the_environment_verdict(self):
        rst = flat("skills/data-request-triage/references/handoff.rst")
        self.assertIn('release.sh" environment --ticket "$TICKET" "<run commit>" "$PR_HEAD"', rst)
        self.assertIn("exit 12", rst)
        self.assertIn("environment_acceptances", rst)
        self.assertIn("A CI waiver does not accept", rst)
        self.assertIn("run_commit", rst)

    def test_the_release_skill_runs_the_same_verdict(self):
        body = flat("skills/data-request-release/SKILL.md")
        self.assertIn('release.sh" environment --ticket "$TICKET" "<run commit>" "<ref>"', body)
        self.assertIn("exit 12", body)
        self.assertIn("handoff.run_commit", body)

    def test_the_ledger_reference_documents_the_acceptance(self):
        rst = flat("skills/data-request-triage/references/ledger.rst")
        for token in ("environment_acceptances", "run_commit", "environment_sha256", "A CI waiver"):
            self.assertIn(token, rst)
        # The human rule (#570): the source comment is checked, and offline is never verified.
        self.assertIn("checks the source through the GitHub REST API", rst)
        self.assertIn("cannot tell an agent from a human", rst)

    def test_release_sh_help_documents_the_command_and_exit_code(self):
        r = run(RELEASE, ["--help"], REPO)
        self.assertEqual(r.returncode, 0)
        self.assertIn("environment [--ticket TICKET] RUN HEAD", r.stdout)
        self.assertIn("12", r.stdout)
        flat_help = " ".join(r.stdout.split()).lower()
        self.assertIn("only pyproject.toml and pixi.toml at the project root", flat_help)
        self.assertIn("the root pixi.lock and .copier-answers.yml are compared", flat_help)


if __name__ == "__main__":
    unittest.main()
