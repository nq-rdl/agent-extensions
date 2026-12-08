"""The source check of the human rule (#570).

A gate waiver or an environment acceptance counts only when its `source` comment exists on GitHub, its author
login equals `by`, and its body holds the decision: a waiver names the check and waives it, an acceptance names
the run commit and accepts it. The comment must belong to the PR or issue that the link names. The comment is
read through the GitHub REST API with `gh api` only. Without an authenticated gh, offline or on an API
error, the result is "unverified" and the gate holds. It is never treated as verified.

The denylist of agent logins stays. Agents post under a human account, so this check cannot tell an agent from a
human. The API is mocked: tests/gh_mock.py. All values are synthetic.
"""

import importlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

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
# The source must be on the request's own hand-off PR or its ticket, so the waiver entries carry a hand-off.
HANDOFF = {"pr": "example-org/example-request#4", "head_sha": HEAD, "reviewer": "reviewer-handle",
           "board_state": "pending", "date": "2026-11-11"}


def bound_entry(**extra):
    doc = entry(**extra)
    doc["handoff"] = dict(HANDOFF)
    return doc


def good_waiver_comment(**over):
    c = gh_mock.comment("engineer-handle", f"I waive unit-tests at {HEAD[:7]}. {MARKER}", issue_url=THREAD_ISSUE)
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
        doc = bound_entry()
        doc["gate_waivers"] = waivers or [waiver()]
        self.save(doc)
        r = self.run_helper("waivers", TICKET, HEAD)
        return [row.split("\t") for row in r.stdout.splitlines()], r

    def test_a_verified_source_gives_a_waived_row(self):
        rows, r = self.rows({ISSUE_PATH: good_waiver_comment()})
        self.assertEqual(rows, [["waived", "ci", "unit-tests", "engineer-handle", "2026-11-11",
                                 "https://github.com/example-org/example-request/pull/4#issuecomment-1001"]])
        self.assertNotIn(MARKER, r.stdout + r.stderr)

    def test_the_head_may_be_named_in_upper_case_and_longer_than_seven_characters(self):
        for text in (f"waive unit-tests {HEAD[:7].upper()}", f"waived unit-tests at {HEAD[:20]}."):
            with self.subTest(text=text):
                rows, _ = self.rows({ISSUE_PATH: good_waiver_comment(body=text)})
                self.assertEqual(rows[0][0], "waived")

    def test_a_longer_commit_id_must_be_a_prefix_of_the_head(self):
        other = HEAD[:7] + "f" * 33
        for text, ok in ((f"I waive unit-tests at {other}", False), (f"I waive unit-tests at {HEAD[:7]}fff", False),
                         (f"I waive unit-tests at {HEAD}", True), (f"I waive unit-tests at {HEAD[:12].upper()}", True),
                         (f"I waive unit-tests at {other}, the head is {HEAD[:9]}", True),
                         (f"I waive unit-tests at x{HEAD[:7]}", False)):
            with self.subTest(text=text):
                rows, _ = self.rows({ISSUE_PATH: good_waiver_comment(body=text)})
                self.assertEqual(rows[0][0], "waived" if ok else "refuted")

    def test_the_check_name_is_a_whole_token(self):
        for text, ok in ((f"waive (unit-tests) {HEAD[:7]}", True), (f"waive unit-tests, {HEAD[:7]}", True),
                         (f"waive my.unit-tests {HEAD[:7]}", False), (f"waive unit_tests-x {HEAD[:7]}", False),
                         (f"waive xunit-tests {HEAD[:7]}", False)):
            with self.subTest(text=text):
                rows, _ = self.rows({ISSUE_PATH: good_waiver_comment(body=text)})
                self.assertEqual(rows[0][0], "waived" if ok else "refuted")

    def test_a_sentence_ending_full_stop_may_follow_the_check_name(self):
        for text, check, ok in ((f"I waive lint. {HEAD[:7]}", "lint", True), (f"waive lint-python. {HEAD[:7]}", "lint-python", True),
                                (f"waive {HEAD[:7]} for lint.", "lint", True), (f"waive lint.extra {HEAD[:7]}", "lint", False),
                                (f"waive lint-python {HEAD[:7]}", "lint", False), (f"waive lint.x {HEAD[:7]}", "lint", False),
                                (f"({HEAD[:7]}: waive lint.)", "lint", True), (f'"waive lint." {HEAD[:7]}', "lint", True),
                                (f"[waive lint.] {HEAD[:7]}", "lint", True), (f"waive lint.)x {HEAD[:7]}", "lint", True)):
            with self.subTest(text=text):
                rows, _ = self.rows({ISSUE_PATH: good_waiver_comment(body=text)}, waivers=[waiver(check=check)])
                self.assertEqual(rows[0][0], "waived" if ok else "refuted")

    def test_a_backslash_in_a_check_name_is_literal(self):
        rows, _ = self.rows({ISSUE_PATH: good_waiver_comment(body=f"waive a_b {HEAD[:7]}")}, waivers=[waiver(check="a\\wb")])
        self.assertEqual(rows[0][0], "refuted")
        rows, _ = self.rows({ISSUE_PATH: good_waiver_comment(body=f"waive a\\wb {HEAD[:7]}")}, waivers=[waiver(check="a\\wb")])
        self.assertEqual(rows[0][0], "waived")

    def test_a_check_name_with_regex_characters_matches_literally(self):
        rows, _ = self.rows({ISSUE_PATH: good_waiver_comment(body=f"waive a+b {HEAD[:7]}")},
                            waivers=[waiver(check="a+b")])
        self.assertEqual(rows[0][0], "waived")
        rows, _ = self.rows({ISSUE_PATH: good_waiver_comment(body=f"waive aab {HEAD[:7]}")},
                            waivers=[waiver(check="a+b")])
        self.assertEqual(rows[0][0], "refuted")

    def test_the_api_call_pins_the_host(self):
        self.rows({ISSUE_PATH: good_waiver_comment()})
        argv = gh_mock.calls(self.env)[0]["argv"]
        self.assertEqual(argv[argv.index("--hostname") + 1], "github.com")

    def test_an_unknown_kind_is_never_verified(self):
        self.env.update(gh_mock.install(self.root, {ISSUE_PATH: good_waiver_comment()}))
        script = (f'. "{base.SCRIPT.parent}/sqlreview-ghsource.sh"; sr_gh_source_check '
                  '"https://github.com/example-org/example-request/pull/4#issuecomment-1001" engineer-handle bogus x')
        r = subprocess.run(["bash", "-c", script], env={**os.environ, **self.env}, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "unverified\tunknown source kind", r.stderr)

    def test_an_unknown_kind_makes_no_call_even_for_a_bad_link(self):
        env = gh_mock.install(self.root, {})
        for url in ("https://example.org/not-a-comment",
                    "https://github.com/example-org/example-request/pull/4#issuecomment-1001"):
            script = f'. "{base.SCRIPT.parent}/sqlreview-ghsource.sh"; sr_gh_source_check "{url}" engineer-handle bogus x'
            r = subprocess.run(["bash", "-c", script], env={**os.environ, **env}, capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), "unverified\tunknown source kind", r.stderr)
        self.assertEqual(gh_mock.calls(env), [])

    def test_a_login_that_differs_only_in_case_is_the_same_login(self):
        rows, _ = self.rows({ISSUE_PATH: good_waiver_comment(user={"login": "Engineer-Handle"})})
        self.assertEqual(rows[0][0], "waived")

    def test_review_and_review_line_links_are_read_from_their_endpoints(self):
        review = gh_mock.comment("engineer-handle", f"Waived: unit-tests at {HEAD[:7]}", pull_request_url=THREAD_PULL,
                                 updated_at=None)
        review["submitted_at"] = "2026-01-01T00:00:00Z"  # a review has submitted_at, not updated_at
        line = gh_mock.comment("engineer-handle", f"Waive unit-tests at {HEAD[:7]} here", pull_request_url=THREAD_PULL)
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
            ("missing", 404, "the source comment does not exist or is not visible to these credentials"),
            ("no head", good_waiver_comment(body=f"I waive unit-tests at this head. {MARKER}"),
             "the source comment does not name the head of the waiver"),
            ("unwaived", good_waiver_comment(body=f"unwaived: unit-tests {HEAD[:7]} {MARKER}"),
             "the source comment does not waive the named check"),
            ("longer check name", good_waiver_comment(body=f"waive unit-tests-fast {HEAD[:7]} {MARKER}"),
             "the source comment does not waive the named check"),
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
                ("refused", {ISSUE_PATH: "refused"}, "gh credentials were refused"),
                ("unauthenticated", {"__gh": "unauthenticated"}, "gh is not authenticated")):
            with self.subTest(case=name):
                rows, _ = self.rows(responses)
                self.assertEqual(rows[0][0], "unverified")
                self.assertEqual(rows[0][-1], reason)

    def test_no_gh_and_no_token_is_unverified(self):
        rows, _ = self.rows({ISSUE_PATH: good_waiver_comment()}, gh=False, curl=False, hide_real=True)
        self.assertEqual(rows[0][0], "unverified")
        self.assertEqual(rows[0][-1], "the gh command is not installed")

    def test_without_gh_a_token_and_curl_do_not_verify(self):
        # gh only: there is no curl fallback, so a token in the environment never leaves through curl.
        for var in ("GH_TOKEN", "GITHUB_TOKEN"):
            with self.subTest(var=var):
                self.env.update(gh_mock.install(self.root, {ISSUE_PATH: good_waiver_comment()}, gh=False,
                                                hide_real=True))
                self.env.pop("GH_TOKEN", None)
                self.env.pop("GITHUB_TOKEN", None)
                self.env[var] = "ZZTEST-TOKEN-VALUE"
                doc = bound_entry()
                doc["gate_waivers"] = [waiver()]
                self.save(doc)
                r = self.run_helper("waivers", TICKET, HEAD)
                row = r.stdout.rstrip("\n").split("\t")
                self.assertEqual(row[0], "unverified")
                self.assertEqual(row[-1], "the gh command is not installed")
                self.assertEqual(gh_mock.calls(self.env), [])
                self.assertNotIn("ZZTEST-TOKEN-VALUE", r.stdout + r.stderr)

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
        with unittest.mock.patch.dict(os.environ, env):
            return self.c.environment()

    def body(self, text, login="engineer-handle", thread="https://api.github.com/repos/example-org/THHSRDLENQ-99186/issues/4"):
        return gh_mock.comment(login, text, issue_url=thread)

    PATH = "repos/example-org/THHSRDLENQ-99186/issues/comments/1001"
    SRC = "https://github.com/example-org/THHSRDLENQ-99186/pull/4#issuecomment-"

    def test_a_verified_acceptance_lifts_the_hold(self):
        r = self.accept({self.PATH: self.body(f"I accept the relock for run {self.c.run_commit[:12]}.")})
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["status"], "accepted")
        self.assertEqual(doc["acceptance_source"], {"state": "verified", "reason": None})

    def test_a_longer_run_id_must_be_a_prefix_of_the_run_commit(self):
        run = self.c.run_commit
        bad = run[:7] + ("0" if run[7] != "0" else "1") + run[8:]
        r = self.accept({self.PATH: self.body(f"I accept the relock for run {bad}.")})
        self.assertEqual(json.loads(r.stdout)["acceptance_source"]["state"], "refuted")
        r = self.accept({self.PATH: self.body(f"I accept the relock for run {run}.")})
        self.assertEqual(json.loads(r.stdout)["acceptance_source"]["state"], "verified")

    def test_a_whole_word_is_needed_for_the_decision(self):
        r = self.accept({self.PATH: self.body(f"unacceptable for run {self.c.run_commit[:12]}")})
        doc = json.loads(r.stdout)
        self.assertEqual(doc["acceptance_source"], {
            "state": "refuted", "reason": "the source comment does not accept the named run commit"})

    def test_an_unchanged_environment_makes_no_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            child = envmod.Child(tmp)
            fp = json.loads(child.environment().stdout)["environment_sha256"]
            acc = envmod.acceptance(child.run_commit, fp, child.head())
            child.write(".sqlreview/ledger.json", envmod.ledger([envmod.entry(environment_acceptances=[acc])]))
            child.commit("ledger")
            env = gh_mock.install(tmp, {})
            with unittest.mock.patch.dict(os.environ, env):
                r = child.environment()
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["status"], "unchanged")
            self.assertEqual(gh_mock.calls(env), [])

    def test_an_offline_acceptance_is_unverified_and_holds(self):
        r = self.accept({self.PATH: "offline"})
        self.assertEqual(r.returncode, 12, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual((doc["status"], doc["hold"]), ("unverified", True))
        self.assertEqual(doc["acceptance_source"]["state"], "unverified")
        self.assertIn("run environment again with gh installed and authenticated", r.stderr)

    def test_without_gh_a_token_and_curl_do_not_verify_an_acceptance(self):
        # gh only: a token and curl on PATH are not a way round a missing gh.
        good = self.body(f"I accept the relock for run {self.c.run_commit[:12]}.")
        acc = envmod.acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"])
        self.record(environment_acceptances=[acc])
        with tempfile.TemporaryDirectory() as fake:  # setUp put a fake gh in its own directory
            env = gh_mock.install(fake, {self.PATH: good}, gh=False, hide_real=True)
            env["GH_TOKEN"] = "ZZTEST-TOKEN-VALUE"
            with unittest.mock.patch.dict(os.environ, env):
                r = self.c.environment()
            made = gh_mock.calls(env)
        self.assertEqual(r.returncode, 12, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["acceptance_source"], {"state": "unverified", "reason": "the gh command is not installed"})
        self.assertEqual(made, [])
        self.assertNotIn("ZZTEST-TOKEN-VALUE", r.stdout + r.stderr)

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
