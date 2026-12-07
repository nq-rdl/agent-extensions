"""The source check of the human rule (#570).

A gate waiver or an environment acceptance counts only when its `source` comment exists on GitHub, its author
login equals `by`, and its body holds the decision: a waiver names the check and waives it, an acceptance names
the run commit and accepts it. The comment must belong to the PR or issue that the link names. The comment is
read through the GitHub REST API (`gh api`, or `curl` with GH_TOKEN). Offline, without credentials or on an API
error, the result is "unverified" and the gate holds. It is never treated as verified.

The denylist of agent logins stays. Agents post under a human account, so this check cannot tell an agent from a
human. The API is mocked: tests/gh_mock.py. All values are synthetic.
"""

import importlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import gh_mock

base = importlib.import_module(f"{__package__}.test_data_request_ledger" if __package__ else "test_data_request_ledger")
envmod = importlib.import_module(
    f"{__package__}.test_data_request_environment" if __package__ else "test_data_request_environment")
policy = importlib.import_module(
    f"{__package__}.test_data_request_ledger_policy" if __package__ else "test_data_request_ledger_policy")

TICKET, entry, waiver = base.TICKET, base.entry, policy.waiver
HEAD = "0123456789abcdef0123456789abcdef01234567"
ISSUE_PATH = "repos/example-org/example-request/issues/comments/1001"
REVIEW_PATH = "repos/example-org/example-request/pulls/4/reviews/77"
LINE_PATH = "repos/example-org/example-request/pulls/comments/88"
THREAD_ISSUE = "https://api.github.com/repos/example-org/example-request/issues/4"
THREAD_PULL = "https://api.github.com/repos/example-org/example-request/pulls/4"
MARKER = "ZZTEST-BODY-MARKER"


def good_waiver_comment(**over):
    c = gh_mock.comment("engineer-handle", f"I waive unit-tests at this head. {MARKER}", issue_url=THREAD_ISSUE)
    c.update(over)
    return c


@unittest.skipUnless(shutil.which("jq") and shutil.which("python3"), "the ledger needs jq")
class WaiverSource(unittest.TestCase):
    setUp_ledger = base.Ledger.setUp
    run_helper = base.Ledger.run_helper
    save = base.Ledger.save

    def setUp(self):
        self.setUp_ledger()

    def rows(self, responses, waivers=None, **install):
        self.env.update(gh_mock.install(self.root, responses, **install))
        doc = entry()
        doc["gate_waivers"] = waivers or [waiver()]
        self.save(doc)
        r = self.run_helper("waivers", TICKET, HEAD)
        return [row.split("\t") for row in r.stdout.splitlines()], r

    def test_a_verified_source_gives_a_waived_row(self):
        rows, r = self.rows({ISSUE_PATH: good_waiver_comment()})
        self.assertEqual(rows, [["waived", "ci", "unit-tests", "engineer-handle", "2026-11-11",
                                 "https://github.com/example-org/example-request/pull/4#issuecomment-1001"]])
        self.assertNotIn(MARKER, r.stdout + r.stderr)

    def test_a_login_that_differs_only_in_case_is_the_same_login(self):
        rows, _ = self.rows({ISSUE_PATH: good_waiver_comment(user={"login": "Engineer-Handle"})})
        self.assertEqual(rows[0][0], "waived")

    def test_review_and_review_line_links_are_read_from_their_endpoints(self):
        review = gh_mock.comment("engineer-handle", "Waived: unit-tests", pull_request_url=THREAD_PULL)
        line = gh_mock.comment("engineer-handle", "Waive unit-tests here", pull_request_url=THREAD_PULL)
        base_src = "https://github.com/example-org/example-request/pull/4#"
        rows, _ = self.rows({REVIEW_PATH: review, LINE_PATH: line}, waivers=[
            waiver(source=base_src + "pullrequestreview-77"),
            waiver(check="framework-tests", source=base_src + "discussion_r88")])
        self.assertEqual([r[0] for r in rows], ["waived", "refuted"])  # the line comment names unit-tests only
        self.assertEqual(rows[1][-1], "the source comment does not waive the named check")

    def test_refuted_sources_name_the_rule_and_never_the_body(self):
        cases = [
            ("author", good_waiver_comment(user={"login": "someone-else"}),
             "the author of the source comment is not the login in by"),
            ("no check", good_waiver_comment(body=f"I waive the failing test. {MARKER}"),
             "the source comment does not waive the named check"),
            ("no decision", good_waiver_comment(body=f"unit-tests fails again. {MARKER}"),
             "the source comment does not waive the named check"),
            ("other thread", good_waiver_comment(
                issue_url="https://api.github.com/repos/example-org/example-request/issues/5"),
             "the source comment belongs to another pull request or issue"),
            ("missing", 404, "the source comment does not exist"),
        ]
        for name, answer, reason in cases:
            with self.subTest(case=name):
                rows, r = self.rows({ISSUE_PATH: answer})
                self.assertEqual(rows[0][0], "refuted")
                self.assertEqual(rows[0][-1], reason)
                self.assertNotIn(MARKER, r.stdout + r.stderr)

    def test_offline_or_unauthenticated_is_unverified_never_waived(self):
        for name, responses, reason in (
                ("offline", {ISSUE_PATH: "offline"}, "the GitHub API request failed"),
                ("unauthenticated", {"__gh": "unauthenticated"}, "gh is not authenticated")):
            with self.subTest(case=name):
                rows, _ = self.rows(responses)
                self.assertEqual(rows[0][0], "unverified")
                self.assertEqual(rows[0][-1], reason)

    def test_no_gh_and_no_token_is_unverified(self):
        rows, _ = self.rows({ISSUE_PATH: good_waiver_comment()}, gh=False, curl=False, hide_real=True)
        self.assertEqual(rows[0][0], "unverified")
        self.assertIn("no gh command", rows[0][-1])

    def test_curl_with_a_token_verifies_and_keeps_the_token_off_the_command_line(self):
        self.env.update(gh_mock.install(self.root, {ISSUE_PATH: good_waiver_comment()}, gh=False, hide_real=True))
        self.env["GH_TOKEN"] = "ZZTEST-TOKEN-VALUE"
        doc = entry()
        doc["gate_waivers"] = [waiver()]
        self.save(doc)
        r = self.run_helper("waivers", TICKET, HEAD)
        self.assertEqual(r.stdout.split("\t")[0], "waived")
        calls = gh_mock.calls(self.env)
        self.assertEqual([c["cmd"] for c in calls], ["curl"])
        self.assertNotIn("ZZTEST-TOKEN-VALUE", " ".join(calls[0]["argv"]))
        self.assertIn("ZZTEST-TOKEN-VALUE", calls[0]["stdin"])

    def test_a_lapsed_waiver_reads_nothing_from_github(self):
        other = "fedcba9876543210fedcba9876543210fedcba98"
        rows, _ = self.rows({}, waivers=[waiver(head_sha=other)])
        self.assertEqual(rows, [["lapsed", "ci", "unit-tests", "head " + other[:12]]])
        self.assertEqual(gh_mock.calls(self.env), [])

    def test_the_denylist_still_refuses_an_agent_login(self):
        self.env.update(gh_mock.install(self.root, {}))
        doc = entry()
        doc["gate_waivers"] = [waiver(by="claude")]
        r = self.save(doc, ok=False)
        self.assertEqual(r.returncode, 4)


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class AcceptanceSource(envmod.AcceptanceBase):
    def accept(self, responses, **install):
        acc = envmod.acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"])
        self.record(environment_acceptances=[acc])
        env = gh_mock.install(self._tmp.name, responses, **install)
        with mock.patch.dict(os.environ, env):
            return self.c.environment()

    def body(self, text, login="engineer-handle", thread="https://api.github.com/repos/example-org/THHSRDLENQ-99186/issues/4"):
        return gh_mock.comment(login, text, issue_url=thread)

    PATH = "repos/example-org/THHSRDLENQ-99186/issues/comments/1001"

    def test_a_verified_acceptance_lifts_the_hold(self):
        r = self.accept({self.PATH: self.body(f"I accept the relock for run {self.c.run_commit[:12]}.")})
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["status"], "accepted")
        self.assertEqual(doc["acceptance_source"], {"state": "verified", "reason": None})

    def test_an_offline_acceptance_is_unverified_and_holds(self):
        r = self.accept({self.PATH: "offline"})
        self.assertEqual(r.returncode, 12, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual((doc["status"], doc["hold"]), ("unverified", True))
        self.assertEqual(doc["acceptance_source"]["state"], "unverified")
        self.assertIn("run environment again with GitHub access", r.stderr)

    def test_a_refuted_acceptance_holds_and_names_the_rule(self):
        cases = [
            ("author", self.body(f"I accept run {self.c.run_commit[:12]}", login="someone-else"),
             "the author of the source comment is not the login in by"),
            ("no run", self.body("I accept the relock."), "the source comment does not accept the named run commit"),
            ("no decision", self.body(f"Run {self.c.run_commit[:12]} relocked."),
             "the source comment does not accept the named run commit"),
        ]
        for name, answer, reason in cases:
            with self.subTest(case=name):
                r = self.accept({self.PATH: answer})
                self.assertEqual(r.returncode, 12, r.stderr)
                doc = json.loads(r.stdout)
                self.assertEqual(doc["status"], "unverified")
                self.assertEqual(doc["acceptance_source"], {"state": "refuted", "reason": reason})
                self.assertIn(reason, r.stderr)


if __name__ == "__main__":
    unittest.main()
