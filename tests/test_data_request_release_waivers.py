"""CI waivers in the release record (issue #570).

The triage hand-off records a human CI waiver in the ledger (`gate_waivers`) for one check on one head. The
release stage reads those waivers and names them in the release record as `ci_waivers`, so the release does
not see red CI with no record of who accepted it. `release.sh check` validates each entry with the ledger's
rules: one check on one 40-hex head, a human `by`, a GitHub comment URL as `source`, and an issue ticket.
`render` keeps them out of the researcher-facing body.
"""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_data_request_release import (REPO, RELEASE, Project, git, in_shared_project, record, run,
                                       shared_project, violations)

WAIVER = {"check": "Unit tests", "head_sha": "b" * 40, "issue": "example-org/child-repo#7",
          "by": "engineer-login", "at": "2026-12-01",
          "source": "https://github.com/example-org/child-repo/pull/3#issuecomment-123"}
SKILL = REPO / "skills/data-request-release/SKILL.md"
LEDGER_JQ = REPO / "skills/data-request-setup/scripts/sqlreview-ledger.jq"


@unittest.skipUnless(shutil.which("jq"), "release.sh needs jq")
class CiWaivers(unittest.TestCase):
    def assertViolation(self, doc, fragment):
        code, out = violations(doc)
        self.assertEqual(code, 4, out)
        self.assertIn(fragment, out)

    def test_a_record_without_ci_waivers_is_still_valid(self):
        code, out = violations(record())
        self.assertEqual(code, 0, out)

    def test_a_valid_waiver_passes(self):
        # An approved record is compared with the ledger, so the project needs the waiver in its ledger.
        with tempfile.TemporaryDirectory() as tmp:
            project = Project(tmp)
            waived = {**WAIVER, "gate": "ci", "reason": "Known failure"}
            entry = ledger_entry([waived], ticket=WAIVER["issue"])
            project.write(".sqlreview/ledger.json", json.dumps({"schemaVersion": 1, "entries": [entry]}))
            project.commit("ledger")
            doc = record(ci_waivers=[WAIVER], commit=git(project.root, "rev-parse", "HEAD"))
            r = run(RELEASE, ["check", "--stdin"], project.root, stdin=json.dumps(doc))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_each_rule_is_named(self):
        cases = [({"by": "claude"}, "ci_waivers[0]: by must be a human login"),
                 ({"by": "x[bot]"}, "ci_waivers[0]: by must be a human login"),
                 ({"by": "a@example.org"}, "ci_waivers[0]: by must be a human login"),
                 ({"head_sha": "b" * 12}, "ci_waivers[0]: head_sha must be a full commit hash"),
                 ({"source": "https://example.org/x"}, "ci_waivers[0]: source must be a GitHub comment URL"),
                 ({"issue": "7"}, "ci_waivers[0]: issue must be owner/repo#n"),
                 ({"check": ""}, "ci_waivers[0]: check is empty"),
                 ({"at": ""}, "ci_waivers[0]: at is empty"),
                 ({"check": "a\tb"}, "ci_waivers[0]: no field may hold a tab or a line break")]
        for change, fragment in cases:
            with self.subTest(change=change):
                self.assertViolation(record(ci_waivers=[{**WAIVER, **change}]), fragment)

    def test_shape_rules(self):
        self.assertViolation(record(ci_waivers={}), "ci_waivers must be an array")
        self.assertViolation(record(ci_waivers=[{**WAIVER, "reason": "x"}]),
                             "ci_waivers[0]: keys must be at, by, check, head_sha, issue and source")
        self.assertViolation(record(ci_waivers=[WAIVER, WAIVER]), "ci_waivers: a check and head appear twice")

    def test_render_keeps_waivers_out_of_the_researcher_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "release.json"
            f.write_text(json.dumps(in_shared_project(record(ci_waivers=[WAIVER], status="draft"))))
            r = run(RELEASE, ["render", str(f)], shared_project().root)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("Unit tests", r.stdout)
            self.assertNotIn("issuecomment", r.stdout)

    def test_duplicates_are_reported_only_for_entries_that_pass_the_shape_rules(self):
        code, out = violations(record(ci_waivers=[{}, {}]))
        self.assertEqual(code, 4, out)
        self.assertIn("ci_waivers[1]: keys must be", out)
        self.assertNotIn("appear twice", out)

    def test_the_human_rule_matches_the_ledger(self):
        """One list of logins goes through the ledger's `human` and through release.sh with the same result."""
        logins = ["claude", "Claude", "codex", "copilot", "github-actions", "agent", "x[bot]", "a@b",
                  "engineer-login", "claude-code"]
        # The ledger file ends in a main program, so a test cannot include it. Keep its definitions only.
        defs = LEDGER_JQ.read_text().split("\nif $mode ==")[0]
        program = defs + "\n$logins | map({key: ., value: human}) | from_entries"
        r = subprocess.run(["jq", "-n", "-c", "--argjson", "logins", json.dumps(logins), program],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        ledger = json.loads(r.stdout)
        waivers = [{**WAIVER, "check": "check %d" % i, "by": login} for i, login in enumerate(logins)]
        code, out = violations(record(ci_waivers=waivers))
        for i, login in enumerate(logins):
            with self.subTest(login=login):
                refused = ("ci_waivers[%d]: by must be a human login" % i) in out
                self.assertEqual(not refused, ledger[login], out)
        self.assertEqual(sum(ledger.values()), 2, "the list holds two human logins")


LEDGER_ISSUE = "example-org/child-repo#7"
HEAD = "b" * 40
CHECK_URL = "https://github.com/example-org/child-repo/pull/3#issuecomment-123"


def ledger_waiver(**over):
    doc = {"gate": "ci", "check": "Unit tests", "head_sha": HEAD, "issue": LEDGER_ISSUE, "by": "engineer-login",
           "at": "2026-12-01", "source": CHECK_URL, "reason": "Known failure, not caused by this request"}
    doc.update(over)
    return doc


def ledger_entry(waivers, handoff=True, ticket=LEDGER_ISSUE):
    doc = {"ticket": ticket, "enquiry": "THHSRDLENQ-90210", "stage": "release", "stages_done": ["intake"],
           "evidence_revision": {"ticket": "2026-12-01"},
           "stage_evidence": {"intake": {"sources": ["ticket"], "artifacts": []}},
           "decisions": [], "blockers": [], "depends_on": [], "next_action": "analyst: release",
           "verification": {"status": "partial", "commands": ["check: pass"], "at": "2026-12-01"},
           "gate_waivers": waivers}
    if handoff:
        doc["handoff"] = {"pr": "example-org/child-repo#3", "head_sha": HEAD, "reviewer": "analyst-login",
                          "board_state": "In review", "date": "2026-12-01"}
    return doc


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class LedgerCrossCheck(unittest.TestCase):
    """An approved record checked inside its project is compared with the ledger at the record commit."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Project(self.tmp.name)

    def commit_ledger(self, entries):
        self.project.write(".sqlreview/ledger.json", json.dumps({"schemaVersion": 1, "entries": entries}))
        self.project.commit("ledger")

    def check(self, waivers=None, env=None, **over):
        over.setdefault("commit", git(self.project.root, "rev-parse", "HEAD"))
        doc = record(**over)
        if waivers is not None:
            doc["ci_waivers"] = waivers
        r = run(RELEASE, ["check", "--stdin"], self.project.root, stdin=json.dumps(doc), env=env)
        return r.returncode, r.stdout + r.stderr

    def named(self, **over):
        return {k: v for k, v in ledger_waiver(**over).items() if k not in ("gate", "reason")}

    def test_a_matching_waiver_passes(self):
        self.commit_ledger([ledger_entry([ledger_waiver()])])
        code, out = self.check([self.named()])
        self.assertEqual(code, 0, out)

    def test_a_fabricated_waiver_is_refused(self):
        self.commit_ledger([ledger_entry([ledger_waiver()])])
        for field, value in (("issue", "example-org/child-repo#99"), ("by", "other-login"),
                             ("at", "2026-12-02"), ("check", "Lint"), ("head_sha", "c" * 40),
                             ("source", "https://github.com/example-org/child-repo/pull/3#issuecomment-999")):
            with self.subTest(field=field):
                code, out = self.check([self.named(**{field: value})])
                self.assertEqual(code, 4, out)
                self.assertIn("approved: ci_waivers[0]: no matching waiver in the ledger at the record commit", out)

    def test_an_omitted_waiver_is_refused(self):
        self.commit_ledger([ledger_entry([ledger_waiver(), ledger_waiver(check="Lint")])])
        code, out = self.check([self.named()])
        self.assertEqual(code, 4, out)
        self.assertIn("approved: the hand-off waived check Lint, and ci_waivers does not name it", out)
        code, out = self.check()
        self.assertEqual(code, 4, out)
        self.assertIn("the hand-off waived check Unit tests, and ci_waivers does not name it", out)

    def test_a_waiver_for_another_head_need_not_be_named(self):
        self.commit_ledger([ledger_entry([ledger_waiver(head_sha="c" * 40)])])
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_an_entry_with_waivers_and_no_handoff_is_refused(self):
        self.commit_ledger([ledger_entry([ledger_waiver()], handoff=False)])
        for waivers in (None, [self.named()]):
            with self.subTest(waivers=waivers):
                code, out = self.check(waivers)
                self.assertEqual(code, 4, out)
                self.assertIn("approved: the ledger entry holds gate_waivers without a hand-off", out)

    def test_an_entry_with_no_waivers_and_no_handoff_is_valid(self):
        self.commit_ledger([ledger_entry([], handoff=False)])
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def with_head(self, head, waivers=None):
        entry = ledger_entry(waivers if waivers is not None else [ledger_waiver()])
        entry["handoff"]["head_sha"] = head
        return entry

    def test_a_handoff_head_that_is_not_a_full_commit_is_refused(self):
        message = "approved: the hand-off head is not a full commit, so ci_waivers cannot be checked"
        for head in (HEAD[:7], HEAD.upper(), HEAD + " ", HEAD + "\n", " " + HEAD):
            with self.subTest(head=head):
                self.commit_ledger([self.with_head(head, [ledger_waiver(head_sha=HEAD)])])
                for waivers in (None, [self.named()]):
                    code, out = self.check(waivers)
                    self.assertEqual(code, 4, out)
                    # The ledger check refuses the head first, so either message holds the line.
                    self.assertTrue(message in out or "the ledger at the record commit is not valid" in out, out)

    def test_a_short_head_in_one_of_several_entries_needs_a_ticket(self):
        other = "example-org/child-repo#8"
        entry = self.with_head(HEAD[:7], [ledger_waiver(head_sha=HEAD[:7])])
        self.commit_ledger([entry, ledger_entry([], ticket=other)])
        code, out = self.check()
        self.assertEqual(code, 4, out)
        self.assertTrue("so the record needs ticket" in out or "the ledger at the record commit is not valid" in out, out)

    def test_a_short_head_without_waivers_is_not_an_error(self):
        entry = ledger_entry([])
        entry["handoff"]["head_sha"] = HEAD[:7]
        self.commit_ledger([entry])
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_a_check_name_with_a_control_character_is_not_printed(self):
        self.commit_ledger([ledger_entry([ledger_waiver(check="Lint\x1b[31m")])])
        code, out = self.check()
        self.assertEqual(code, 4, out)
        self.assertIn("the hand-off waived a check, and ci_waivers does not name it", out)
        self.assertNotIn("\x1b", out)

    def test_no_ledger_with_waivers_is_refused(self):
        code, out = self.check([self.named()])
        self.assertEqual(code, 4, out)
        self.assertIn("approved: ci_waivers cannot be checked: no valid ledger at the record commit", out)

    def test_an_invalid_ledger_is_refused_even_without_waivers(self):
        message = "approved: the ledger at the record commit is not valid, so ci_waivers cannot be checked"
        for text in (json.dumps({"schemaVersion": 1, "entries": [{"ticket": LEDGER_ISSUE}]}), "{not json"):
            self.project.write(".sqlreview/ledger.json", text)
            self.project.commit("ledger")
            for waivers in (None, [], [self.named()]):
                with self.subTest(text=text[:12], waivers=waivers):
                    code, out = self.check(waivers)
                    self.assertEqual(code, 4, out)
                    self.assertIn(message, out)

    def test_no_ledger_and_no_waivers_is_valid(self):
        for waivers in (None, []):
            with self.subTest(waivers=waivers):
                code, out = self.check(waivers)
                self.assertEqual(code, 0, out)

    def test_an_unresolvable_commit_is_refused_and_the_working_tree_ledger_is_not_used(self):
        missing = "d" * 40
        self.project.write(".sqlreview/ledger.json", json.dumps(
            {"schemaVersion": 1, "entries": [ledger_entry([ledger_waiver()])]}))
        for waivers in (None, [], [self.named()]):
            with self.subTest(waivers=waivers):
                code, out = self.check(waivers, commit=missing)
                self.assertEqual(code, 4, out)
                self.assertIn("approved: the record commit is not in this clone, so ci_waivers cannot be checked", out)
                self.assertIn("git fetch --unshallow", out)
                self.assertNotIn("working-tree ledger", out)

    def test_an_unresolvable_commit_without_a_ledger_is_refused(self):
        code, out = self.check(commit="d" * 40)
        self.assertEqual(code, 4, out)
        self.assertIn("the record commit is not in this clone", out)

    def test_a_failing_comparison_fails_closed(self):
        self.commit_ledger([ledger_entry([ledger_waiver()])])
        real = shutil.which("jq")
        bindir = Path(self.tmp.name).parent / (Path(self.tmp.name).name + "-bin")
        bindir.mkdir()
        self.addCleanup(shutil.rmtree, bindir, True)
        fake = bindir / "jq"
        fake.write_text('#!/bin/sh\ncase "$*" in *--slurpfile*) exit 5 ;; esac\nexec "%s" "$@"\n' % real)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        code, out = self.check([self.named()], env={"PATH": "%s:%s" % (bindir, os.environ["PATH"])})
        self.assertEqual(code, 4, out)
        self.assertIn("approved: ci_waivers cannot be checked: the ledger comparison failed", out)

    def test_a_ticket_compares_only_with_its_own_entry(self):
        other = "example-org/other-repo#8"
        self.commit_ledger([ledger_entry([ledger_waiver()]),
                            ledger_entry([ledger_waiver(check="Lint", issue=other)], ticket=other)])
        code, out = self.check([self.named()], ticket=LEDGER_ISSUE)
        self.assertEqual(code, 0, out)
        # Another ticket's waiver does not satisfy this record.
        code, out = self.check([self.named(check="Lint", issue=other)], ticket=LEDGER_ISSUE)
        self.assertEqual(code, 4, out)
        self.assertIn("ci_waivers[0]: no matching waiver in the ledger", out)
        self.assertIn("the hand-off waived check Unit tests, and ci_waivers does not name it", out)
        # Another ticket's waiver is not required.
        self.assertNotIn("check Lint", out)
        code, out = self.check([self.named(check="Lint", issue=other)], ticket=other)
        self.assertEqual(code, 0, out)

    def test_one_entry_needs_no_ticket(self):
        self.commit_ledger([ledger_entry([ledger_waiver()])])
        code, out = self.check([self.named()])
        self.assertEqual(code, 0, out)

    def test_an_unknown_ticket_is_refused_when_the_ledger_holds_waivers(self):
        message = "approved: the record ticket is not in the ledger"
        unknown = "example-org/other-repo#99"
        self.commit_ledger([ledger_entry([ledger_waiver()])])
        for waivers in (None, [], [self.named()]):
            with self.subTest(single=True, waivers=waivers):
                code, out = self.check(waivers, ticket=unknown)
                self.assertEqual(code, 4, out)
                self.assertIn(message, out)
        other = "example-org/other-repo#8"
        self.commit_ledger([ledger_entry([ledger_waiver()]), ledger_entry([], ticket=other)])
        code, out = self.check(ticket=unknown)
        self.assertEqual(code, 4, out)
        self.assertIn(message, out)
        # The ticket of the waiver-free entry is fine, because that entry holds no waivers.
        code, out = self.check(ticket=other)
        self.assertEqual(code, 0, out)
        # A waiver named under the waiver-free entry matches nothing in it.
        code, out = self.check([self.named()], ticket=other)
        self.assertEqual(code, 4, out)
        self.assertIn("ci_waivers[0]: no matching waiver in the ledger", out)

    def test_an_unknown_ticket_needs_no_comparison_when_nothing_is_waived(self):
        self.commit_ledger([ledger_entry([])])
        code, out = self.check(ticket="example-org/other-repo#99")
        self.assertEqual(code, 0, out)

    def test_a_waiver_at_another_head_is_not_accepted(self):
        other_head = "c" * 40
        self.commit_ledger([ledger_entry([ledger_waiver(), ledger_waiver(head_sha=other_head)])])
        code, out = self.check([self.named(), self.named(head_sha=other_head)])
        self.assertEqual(code, 4, out)
        self.assertIn("approved: ci_waivers[1]: not a waiver at the hand-off head", out)
        self.assertNotIn("ci_waivers[0]", out)
        self.assertNotIn("does not name it", out)

    def test_the_root_comes_from_the_record_path(self):
        self.commit_ledger([ledger_entry([ledger_waiver(), ledger_waiver(check="Lint")])])
        rel = ".sqlreview/releases/v1.0.0/release.json"
        doc = record(commit=git(self.project.root, "rev-parse", "HEAD"), ci_waivers=[self.named()])
        self.project.write(rel, json.dumps(doc))
        parent = Path(self.project.root).parent
        r = run(RELEASE, ["check", str(Path(self.project.root).name) + "/" + rel], parent)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("the hand-off waived check Lint, and ci_waivers does not name it", r.stdout)
        r = run(RELEASE, ["check", str(Path(self.project.root) / rel)], parent,
                env={"SQLREVIEW_ROOT": str(parent)})
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)

    def test_several_entries_need_a_ticket_when_a_comparison_is_needed(self):
        other = "example-org/other-repo#8"
        message = "approved: the ledger has several entries, so the record needs ticket"
        self.commit_ledger([ledger_entry([ledger_waiver()]), ledger_entry([], ticket=other)])
        code, out = self.check([self.named()])
        self.assertEqual(code, 4, out)
        self.assertIn(message, out)
        code, out = self.check()
        self.assertEqual(code, 4, out)
        self.assertIn(message, out)
        self.commit_ledger([ledger_entry([], handoff=False), ledger_entry([], ticket=other)])
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_the_ticket_shape_is_checked(self):
        for bad in ("7", "example-org/child-repo", "", 7):
            with self.subTest(ticket=bad):
                code, out = violations(record(ticket=bad))
                self.assertEqual(code, 4, out)
                self.assertIn("ticket must be owner/repo#n", out)
        code, out = violations(record(ticket=LEDGER_ISSUE))
        self.assertEqual(code, 0, out)

    def test_a_draft_record_is_not_cross_checked(self):
        self.commit_ledger([ledger_entry([ledger_waiver()])])
        code, out = self.check([self.named(issue="example-org/child-repo#99")], status="draft")
        self.assertEqual(code, 0, out)
        code, out = self.check(status="draft")
        self.assertEqual(code, 0, out)

    def test_an_approved_record_outside_a_project_is_refused(self):
        message = "approved: no project found for the record, so ci_waivers cannot be checked"
        with tempfile.TemporaryDirectory() as tmp:
            for waivers in ([WAIVER], None):
                with self.subTest(waivers=waivers):
                    doc = record(**({"ci_waivers": waivers} if waivers else {}))
                    r = run(RELEASE, ["check", "--stdin"], tmp, stdin=json.dumps(doc))
                    self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
                    self.assertIn(message, r.stdout)

    def test_a_draft_record_outside_a_project_is_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run(RELEASE, ["check", "--stdin"], tmp, stdin=json.dumps(record(status="draft")))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def record_file(self):
        doc = record(commit=git(self.project.root, "rev-parse", "HEAD"))
        target = self.project.root / ".sqlreview" / "releases" / "v1.0.0" / "release.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(doc))
        return target

    def test_a_record_reached_through_a_symlink_is_compared_with_its_project(self):
        self.commit_ledger([ledger_entry([ledger_waiver()])])
        target = self.record_file()
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        file_link = Path(elsewhere.name) / "file-link.json"
        file_link.symlink_to(target)
        dir_link = Path(elsewhere.name) / "dir-link"
        dir_link.symlink_to(target.parent)
        for path in (file_link, dir_link / "release.json"):
            with self.subTest(path=path.name):
                r = run(RELEASE, ["check", str(path)], "/")
                self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
                self.assertIn("the hand-off waived check Unit tests, and ci_waivers does not name it", r.stdout)

    def test_a_failing_temporary_file_fails_closed(self):
        self.commit_ledger([ledger_entry([ledger_waiver()])])
        target = self.record_file()
        r = run(RELEASE, ["check", str(target)], self.project.root, env={"TMPDIR": "/nonexistent-dir-for-test"})
        code, out = r.returncode, r.stdout + r.stderr
        self.assertEqual(code, 4, out)
        self.assertIn("approved: ci_waivers cannot be checked: no temporary file", out)


@unittest.skipUnless(shutil.which("jq"), "the contract tests run release.sh and jq")
class Contract(unittest.TestCase):
    def test_release_reads_and_records_the_waivers(self):
        text = " ".join(SKILL.read_text().split())
        for token in ('sqlreview.sh" ledger waivers "$TICKET" "<hand-off head>"', "`ci_waivers`",
                      "A `lapsed` row is for another head", '"ticket": "<owner/repo#n>"',
                      "Name each waiver to the analyst", "written or checked again"):
            with self.subTest(token=token):
                self.assertIn(token, text)


if __name__ == "__main__":
    unittest.main()
