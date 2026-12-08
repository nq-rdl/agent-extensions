"""Where and when a waiver or acceptance source comment was written.

Two rules add to the source check of the human rule (#570):

* The source must be a comment on the request's own deliverable pull request (the ledger entry's handoff.pr, or a
  pr in its handoff_history) or on the issue the ledger names (the entry's ticket). Any other pull request or issue
  is refuted before any call to GitHub. Owner and repository names ignore case.
* The comment must not be created or edited after the record says the decision was made. GitHub gives updated_at for
  an issue comment and a review-line comment, and submitted_at for a review. A record `at` of a full time with a zone
  counts from that time. A date with no time counts to the end of that day in every time zone (12:00 UTC the next
  day). Both allow 10 minutes for clock skew. An `at` that is neither is refuted.

The API is mocked: tests/gh_mock.py. All values are synthetic.
"""

import importlib
import datetime
import json
import os
import shutil
import subprocess
import unittest
import unittest.mock

import gh_mock

hs = importlib.import_module(
    f"{__package__}.test_data_request_human_source" if __package__ else "test_data_request_human_source")
envmod = hs.envmod

HEAD, ISSUE_PATH, THREAD_ISSUE, THREAD_PULL, MARKER = hs.HEAD, hs.ISSUE_PATH, hs.THREAD_ISSUE, hs.THREAD_PULL, hs.MARKER
waiver = hs.waiver
TICKET = "example-org/example-desk#90903"
TICKET_SRC = "https://github.com/example-org/example-desk/issues/90903#issuecomment-2002"
TICKET_PATH = "repos/example-org/example-desk/issues/comments/2002"
TICKET_THREAD = "https://api.github.com/repos/example-org/example-desk/issues/90903"
BIND = "the source comment is not on the hand-off pull request or the ticket of this request"
EDITED = "the source comment was created or edited after the time in at"
BAD_AT = "the at of the record is not a date (YYYY-MM-DD) or a time with a zone"
NO_TIME = "the GitHub API answer has no edit time"
FUTURE_AT = "the at of the record is later than now"


def handoff(pr="example-org/example-request#4"):
    return {"pr": pr, "head_sha": HEAD, "reviewer": "reviewer-handle", "board_state": "pending", "date": "2026-11-11"}


def comment(updated_at="2026-11-11T09:00:00Z", **over):
    c = gh_mock.comment("engineer-handle", f"I waive unit-tests at {HEAD[:7]}. {MARKER}", issue_url=THREAD_ISSUE,
                        updated_at=updated_at)
    c.update(over)
    return c


@unittest.skipUnless(shutil.which("jq") and shutil.which("python3"), "the ledger needs jq")
class WaiverRules(unittest.TestCase):
    setUp_ledger = hs.base.Ledger.setUp
    run_helper = hs.base.Ledger.run_helper

    def save(self, doc):
        self.draft.write_text(json.dumps(doc))
        return self.run_helper("set", TICKET, str(self.draft))

    def setUp(self):
        self.setUp_ledger()

    def row(self, responses, at="2026-11-11", source=hs.waiver()["source"], **entry_fields):
        self.env.update(gh_mock.install(self.root, responses))
        doc = hs.entry(ticket=TICKET)
        doc.update({"handoff": handoff()}, **entry_fields)
        doc = {k: v for k, v in doc.items() if v is not None}
        doc["gate_waivers"] = [waiver(at=at, source=source)]
        self.save(doc)
        r = self.run_helper("waivers", TICKET, HEAD)
        rows = [line.split("\t") for line in r.stdout.splitlines()]
        self.assertEqual(len(rows), 1, r.stdout + r.stderr)
        self.assertNotIn(MARKER, r.stdout + r.stderr)
        return rows[0]

    # Binding: the request's own PR or ticket.

    def test_a_comment_on_the_hand_off_pr_is_waived(self):
        self.assertEqual(self.row({ISSUE_PATH: comment()})[0], "waived")

    def test_a_comment_on_the_ticket_is_waived(self):
        answer = comment(issue_url=TICKET_THREAD)
        self.assertEqual(self.row({TICKET_PATH: answer}, source=TICKET_SRC)[0], "waived")

    def test_a_comment_on_an_earlier_hand_off_pr_is_waived(self):
        src = "https://github.com/example-org/example-request/pull/3#issuecomment-3003"
        answer = comment(issue_url="https://api.github.com/repos/example-org/example-request/issues/3")
        row = self.row({"repos/example-org/example-request/issues/comments/3003": answer}, source=src,
                       handoff_history=[handoff("example-org/example-request#3")])
        self.assertEqual(row[0], "waived")

    def test_owner_and_repository_names_ignore_case(self):
        src = "https://github.com/Example-Org/Example-Request/pull/4#issuecomment-1001"
        self.assertEqual(self.row({"repos/Example-Org/Example-Request/issues/comments/1001": comment()},
                                  source=src)[0], "waived")

    def test_a_comment_on_another_pr_or_issue_is_refuted_with_no_call(self):
        for src in ("https://github.com/example-org/example-request/pull/5#issuecomment-1001",
                    "https://github.com/example-org/other-request/pull/4#issuecomment-1001",
                    "https://github.com/other-org/example-request/pull/4#issuecomment-1001",
                    "https://github.com/example-org/example-desk/issues/90904#issuecomment-2002",
                    "https://github.com/example-org/example-request/pull/40#issuecomment-1001"):
            with self.subTest(src=src):
                row = self.row({}, source=src)
                self.assertEqual((row[0], row[-1]), ("refuted", BIND))
                self.assertEqual(gh_mock.calls(self.env), [])

    def test_with_no_hand_off_only_the_ticket_binds(self):
        row = self.row({ISSUE_PATH: comment()}, handoff=None)
        self.assertEqual((row[0], row[-1]), ("refuted", BIND))
        answer = comment(issue_url=TICKET_THREAD)
        self.assertEqual(self.row({TICKET_PATH: answer}, source=TICKET_SRC, handoff=None)[0], "waived")

    # Edit time: never after the record.

    def test_a_date_counts_to_the_end_of_that_day_in_every_zone_plus_skew(self):
        for updated, state in (("2026-11-10T23:00:00Z", "waived"), ("2026-11-12T12:09:59Z", "waived"),
                               ("2026-11-12T12:10:01Z", "refuted"), ("2026-12-01T00:00:00Z", "refuted")):
            with self.subTest(updated=updated):
                row = self.row({ISSUE_PATH: comment(updated_at=updated)})
                self.assertEqual(row[0], state)
                if state == "refuted":
                    self.assertEqual(row[-1], EDITED)

    def test_a_time_counts_from_that_time_plus_skew(self):
        for at in ("2026-11-11T09:00:00Z", "2026-11-11T19:00:00+10:00", "2026-11-11T04:00:00-05:00",
                   "2026-11-11T09:00:00.250Z"):
            for updated, state in (("2026-11-11T09:09:59Z", "waived"), ("2026-11-11T09:10:01Z", "refuted")):
                with self.subTest(at=at, updated=updated):
                    row = self.row({ISSUE_PATH: comment(updated_at=updated)}, at=at)
                    self.assertEqual(row[0], state)
                    if state == "refuted":
                        self.assertEqual(row[-1], EDITED)

    def test_an_at_that_is_not_a_date_or_a_zoned_time_is_refuted(self):
        for at in ("yesterday", "11/11/2026", "2026-11-11T09:00:00", "2026-11-11 09:00:00Z", "2026-13-45",
                   "2026-11-11T25:00:00Z"):
            with self.subTest(at=at):
                row = self.row({ISSUE_PATH: comment()}, at=at)
                self.assertEqual((row[0], row[-1]), ("refuted", BAD_AT))

    def test_an_at_in_the_future_is_refuted(self):
        # A far-future at would switch the edit rule off, so the record time may not be later than now.
        soon = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for at in ("9999-12-31", "2099-01-01T00:00:00Z", soon):
            with self.subTest(at=at):
                row = self.row({ISSUE_PATH: comment()}, at=at)
                self.assertEqual((row[0], row[-1]), ("refuted", FUTURE_AT))

    def test_today_as_a_date_is_not_in_the_future(self):
        today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        self.assertEqual(self.row({ISSUE_PATH: comment()}, at=today)[0], "waived")

    def test_only_real_zone_offsets_are_accepted(self):
        for at, state in (("2026-11-11T23:00:00+14:00", "waived"), ("2026-11-10T21:00:00-12:00", "waived"),
                          ("2026-11-11T23:00:00+14:30", "refuted"), ("2026-11-10T21:00:00-12:30", "refuted"),
                          ("2026-11-10T21:00:00-14:00", "refuted")):
            with self.subTest(at=at):
                row = self.row({ISSUE_PATH: comment(updated_at="2026-11-01T00:00:00Z")}, at=at)
                self.assertEqual(row[0], state)
                if state == "refuted":
                    self.assertEqual(row[-1], BAD_AT)

    def test_a_comment_is_timed_by_updated_at_only(self):
        # submitted_at belongs to a review. An issue or review-line comment without updated_at has no edit time.
        answer = comment(updated_at=None)
        answer["submitted_at"] = "2026-11-01T00:00:00Z"
        row = self.row({ISSUE_PATH: answer})
        self.assertEqual((row[0], row[-1]), ("unverified", NO_TIME))

    def test_the_targets_are_whole_owner_repo_numbers(self):
        # The schema refuses a space, but its ^...$ test lets a trailing newline through, so this filter drops it.
        doc = {"ticket": "example-org/example-desk#90903",
               "handoff": {"pr": "example-org/example-request#4 other-org/other-request#9"},
               "handoff_history": [{"pr": "example-org/example-request#3\n"}, {"pr": "Example-Org/Example-Request#2"}]}
        script = f'. "{hs.base.SCRIPT.parent}/sqlreview-ghsource.sh"; sr_source_targets'
        r = subprocess.run(["bash", "-c", script], input=json.dumps(doc), capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "example-org/example-desk#90903 example-org/example-request#2", r.stderr)

    def test_an_answer_with_no_edit_time_is_not_waived(self):
        row = self.row({ISSUE_PATH: comment(updated_at=None)})
        self.assertEqual((row[0], row[-1]), ("unverified", NO_TIME))

    def test_a_review_uses_its_submitted_time(self):
        src = "https://github.com/example-org/example-request/pull/4#pullrequestreview-77"
        for submitted, state in (("2026-11-11T08:00:00Z", "waived"), ("2026-11-13T08:00:00Z", "refuted")):
            with self.subTest(submitted=submitted):
                review = gh_mock.comment("engineer-handle", f"Waived: unit-tests at {HEAD[:7]}",
                                         pull_request_url=THREAD_PULL, updated_at=None)
                review["submitted_at"] = submitted
                self.assertEqual(self.row({hs.REVIEW_PATH: review}, source=src)[0], state)


class AcceptanceRules(envmod.AcceptanceBase):
    PATH = "repos/example-org/THHSRDLENQ-99186/issues/comments/1001"
    THREAD = "https://api.github.com/repos/example-org/THHSRDLENQ-99186/issues/4"

    def accept(self, answer, **over):
        acc = envmod.acceptance(self.c.run_commit, self.held["environment_sha256"], self.held["head"]["commit"], **over)
        self.record(environment_acceptances=[acc])
        env = gh_mock.install(self._tmp.name, {self.PATH: answer} if answer else {})
        with unittest.mock.patch.dict(os.environ, env):
            return self.c.environment(), env

    def body(self, updated_at="2026-12-03T09:00:00Z"):
        return gh_mock.comment("engineer-handle", f"I accept run {self.c.run_commit[:12]}.", issue_url=self.THREAD,
                               updated_at=updated_at)

    def test_a_comment_on_the_hand_off_pr_lifts_the_hold(self):
        r, _ = self.accept(self.body())
        self.assertEqual(json.loads(r.stdout)["acceptance_source"], {"state": "verified", "reason": None})

    def test_a_comment_on_another_pr_is_refuted_with_no_call(self):
        r, env = self.accept(None, source="https://github.com/example-org/THHSRDLENQ-99186/pull/5#issuecomment-1001")
        self.assertEqual(r.returncode, 12, r.stderr)
        self.assertEqual(json.loads(r.stdout)["acceptance_source"], {"state": "refuted", "reason": BIND})
        self.assertEqual(gh_mock.calls(env), [])

    def test_a_comment_edited_after_the_acceptance_is_refuted(self):
        r, _ = self.accept(self.body(updated_at="2026-12-05T00:00:00Z"))
        self.assertEqual(r.returncode, 12, r.stderr)
        self.assertEqual(json.loads(r.stdout)["acceptance_source"], {"state": "refuted", "reason": EDITED})

    def test_an_acceptance_time_with_a_zone_is_honoured(self):
        r, _ = self.accept(self.body(updated_at="2026-12-03T09:30:00Z"), at="2026-12-03T09:00:00Z")
        self.assertEqual(json.loads(r.stdout)["acceptance_source"], {"state": "refuted", "reason": EDITED})
        r, _ = self.accept(self.body(updated_at="2026-12-03T09:05:00Z"), at="2026-12-03T09:00:00Z")
        self.assertEqual(json.loads(r.stdout)["acceptance_source"]["state"], "verified")


if __name__ == "__main__":
    unittest.main()
