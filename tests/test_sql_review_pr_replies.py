"""Issue 599: sqlreview.sh pr-replies lists PR comments newer than the recorded scope or review.

A fake gh executable stands in for the GitHub API. It maps the requested path to fixture JSON,
logs its arguments and reads nothing the test did not give it. Prose assertions are instruction
contracts, not evidence of live model behaviour.
"""
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_sql_review_scripts import REPO, SCRIPT, Project, SQL_V1, review_doc, run, scope_doc

FAKE_GH = '''#!/usr/bin/env python3
import json, os, sys
log = os.environ.get("FAKE_GH_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\\n")
host_log = os.environ.get("FAKE_GH_HOST_LOG")
if host_log:
    with open(host_log, "a") as f:
        f.write(os.environ.get("GH_HOST", "unset") + "\\n")
stdin_log = os.environ.get("FAKE_GH_STDIN_LOG")
if stdin_log:
    with open(stdin_log, "a") as f:
        f.write("stdin:" + sys.stdin.read() + "\\n")
fixture = json.load(open(os.environ["FAKE_GH_FIXTURE"]))
mode = fixture.get("__mode")
if mode == "offline":
    sys.stderr.write("error connecting to api.github.com ZZTEST-secret-detail\\n")
    sys.exit(1)
if mode == "empty":
    sys.exit(0)
if mode == "unauthenticated":
    sys.stderr.write("gh: To use GitHub CLI, run: gh auth login ZZTEST-secret-detail\\n")
    sys.exit(4)
args = sys.argv[1:]
if args[:1] != ["api"] or "--paginate" not in args:
    sys.stderr.write("fake gh: unsupported call\\n")
    sys.exit(2)
rest = args[1:]
if "--hostname" in rest:
    i = rest.index("--hostname")
    del rest[i:i + 2]
path = [a for a in rest if not a.startswith("-")][0]
route, _, query = path.partition("?")
if query != "per_page=100":
    sys.stderr.write("fake gh: per_page=100 required\\n")
    sys.exit(2)
if route in fixture.get("__fail", []):
    sys.stderr.write("HTTP 502 ZZTEST-secret-detail\\n")
    sys.exit(1)
if route not in fixture:
    sys.stderr.write("HTTP 404\\n")
    sys.exit(1)
sys.stdout.write(json.dumps(fixture[route]))
'''

PR = "example-org/example-repo#7"
BASE = "repos/example-org/example-repo"
URL = "https://github.com/example-org/example-repo/pull/7#"


def issue_comment(n, at, login, body="ZZTEST-body"):
    return {"id": n, "created_at": at, "user": {"login": login}, "html_url": URL + "issuecomment-%d" % n, "body": body}


def line_comment(n, at, login, body="ZZTEST-body"):
    return {"id": n, "created_at": at, "user": {"login": login}, "html_url": URL + "discussion_r%d" % n, "body": body}


def review(n, at, login, body="ZZTEST-body"):
    return {"id": n, "submitted_at": at, "user": {"login": login}, "html_url": URL + "pullrequestreview-%d" % n, "body": body}


class PrReplies(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)
        self.bin = tmp / "bin"
        self.bin.mkdir()
        gh = self.bin / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
        self.fixture_path = tmp / "fixture.json"
        self.log = tmp / "gh.log"
        self.stdin_log = tmp / "gh-stdin.log"
        self.host_log = tmp / "gh-host.log"
        (tmp / "project").mkdir()
        self.p = Project(tmp / "project")
        self.p.sql("q.sql", SQL_V1)
        self.p.commit()
        fp = self.fp = json.loads(run(["fingerprint", "q.sql"], self.p.root).stdout)
        self.p.write_json("q", "scope.json", scope_doc("q", **fp, recorded_at="2026-09-15T00:00:00Z",
                                                       open_questions=["Which wards?", "Count transfers?"]))
        self.assertEqual(run(["migrate-questions", "q"], self.p.root).returncode, 0)
        store = self.p.review_dir("q") / "questions.json"
        doc = json.loads(store.read_text())
        doc["questions"][0]["owner"] = "Analyst-Login"
        doc["questions"][1]["owner"] = "requester-login"
        doc["questions"][1].update(status="closed", closed={
            "answer": "Yes.", "by": "engineer-login", "at": "2026-09-14", "source": "unlinked (verbal)"})
        draft = self.p.root / "questions.draft.json"
        draft.write_text(json.dumps(doc))
        self.assertEqual(run(["publish-questions", "q", str(draft)], self.p.root).returncode, 0)
        self.ledger([{"ticket": "example-org/example-repo#1", "handoff": {"pr": PR}}])
        self.fixture({
            BASE + "/issues/7/comments": [
                issue_comment(3, "2026-09-18T10:00:00Z", "analyst-login"),
                issue_comment(1, "2026-09-14T10:00:00Z", "analyst-login"),  # older than the scope
                issue_comment(5, "2026-09-20T09:00:00Z", "someone-else"),
            ],
            BASE + "/pulls/7/comments": [
                line_comment(4, "2026-09-19T10:00:00Z", "requester-login"),
            ],
            BASE + "/pulls/7/reviews": [
                review(2, "2026-09-17T10:00:00Z", "Someone-Else"),
                review(6, "2026-09-21T10:00:00Z", "analyst-login", body=""),  # empty body, skipped
                review(7, None, "analyst-login"),  # pending, no time, skipped
            ],
        })

    def ledger(self, entries):
        (self.p.root / ".sqlreview" / "ledger.json").write_text(json.dumps({"schemaVersion": 1, "entries": entries}))

    def fixture(self, data):
        self.fixture_path.write_text(json.dumps(data))

    def env(self, path=None):
        return {"PATH": path or (str(self.bin) + os.pathsep + os.environ["PATH"]),
                "FAKE_GH_FIXTURE": str(self.fixture_path), "FAKE_GH_LOG": str(self.log),
                "FAKE_GH_STDIN_LOG": str(self.stdin_log), "FAKE_GH_HOST_LOG": str(self.host_log)}

    def replies(self, *args, path=None, stdin=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("SQLREVIEW_")}
        env.update(self.env(path))
        return subprocess.run(["bash", str(SCRIPT), "pr-replies", *args], cwd=self.p.root, env=env,
                              input=stdin, capture_output=True, text=True, timeout=60)

    def rows(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return [line.split("\t") for line in result.stdout.splitlines()]

    def test_lists_only_newer_comments_from_all_three_endpoints_oldest_first(self):
        rows = self.rows(self.replies("q"))
        self.assertEqual(rows, [
            ["2026-09-17T10:00:00Z", "Someone-Else", "no", URL + "pullrequestreview-2"],
            ["2026-09-18T10:00:00Z", "analyst-login", "yes", URL + "issuecomment-3"],
            ["2026-09-19T10:00:00Z", "requester-login", "no", URL + "discussion_r4"],
            ["2026-09-20T09:00:00Z", "someone-else", "no", URL + "issuecomment-5"],
        ])
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(sorted([a for a in c if a.startswith("repos/")][0] for c in calls), [
            BASE + "/issues/7/comments?per_page=100", BASE + "/pulls/7/comments?per_page=100",
            BASE + "/pulls/7/reviews?per_page=100"])
        for call in calls:
            self.assertEqual(call[0], "api")
            self.assertIn("--paginate", call)
            self.assertFalse([a for a in call if a in ("-X", "--method", "-f", "-F", "--field", "--input")])

    def test_a_response_larger_than_one_argument_still_lists_replies(self):
        # One execve argument is capped near 128 KiB on Linux: the bodies must not travel as jq arguments.
        self.fixture({
            BASE + "/issues/7/comments": [issue_comment(3, "2026-09-18T10:00:00Z", "analyst-login", body="x" * 200000)],
            BASE + "/pulls/7/comments": [],
            BASE + "/pulls/7/reviews": [],
        })
        self.assertEqual(self.rows(self.replies("q")),
                         [["2026-09-18T10:00:00Z", "analyst-login", "yes", URL + "issuecomment-3"]])

    def test_owner_match_covers_open_questions_only_and_ignores_case(self):
        rows = {r[3]: r[2] for r in self.rows(self.replies("q"))}
        self.assertEqual(rows[URL + "issuecomment-3"], "yes")  # owner Analyst-Login, login analyst-login
        self.assertEqual(rows[URL + "discussion_r4"], "no")    # requester-login owns a closed question
        self.assertEqual(rows[URL + "pullrequestreview-2"], "no")

    def test_since_flag_overrides_the_default_and_the_default_is_the_earliest_recorded_at(self):
        rows = self.rows(self.replies("q", "--since", "2026-09-19T10:00:00Z"))
        self.assertEqual([r[3] for r in rows], [URL + "discussion_r4", URL + "issuecomment-5"])  # same second is kept
        self.assertEqual(self.rows(self.replies("q", "--since", "2026-09-19T19:59:59+10:00"))[0][3], URL + "discussion_r4")
        self.assertEqual(len(self.rows(self.replies("q", "--since", "2026-01-01T00:00:00Z"))), 5)
        # A review recorded earlier than the scope moves the default back, so a reply between them is listed.
        self.p.write_json("q", "review.json", review_doc("q", **self.fp, recorded_at="2026-09-12T12:00:00.5Z",
                                                         open_questions=[]))
        self.assertEqual(len(self.rows(self.replies("q"))), 5)
        # A review recorded later does not move it forward.
        self.p.write_json("q", "review.json", review_doc("q", **self.fp, recorded_at="2026-09-19T12:00:00.5Z",
                                                         open_questions=[]))
        self.assertEqual(len(self.rows(self.replies("q"))), 4)

    def test_an_edited_comment_is_listed_with_its_edit_time(self):
        edited = issue_comment(8, "2026-09-10T10:00:00Z", "analyst-login")
        edited["updated_at"] = "2026-09-22T11:00:00Z"
        edited_line = line_comment(9, "2026-09-10T10:00:00Z", "analyst-login")
        edited_line["updated_at"] = "2026-09-23T11:00:00Z"
        stale = issue_comment(10, "2026-09-10T10:00:00Z", "analyst-login")
        stale["updated_at"] = "2026-09-11T11:00:00Z"
        self.fixture({BASE + "/issues/7/comments": [edited, stale],
                      BASE + "/pulls/7/comments": [edited_line], BASE + "/pulls/7/reviews": []})
        self.assertEqual(self.rows(self.replies("q")), [
            ["2026-09-22T11:00:00Z", "analyst-login", "yes", URL + "issuecomment-8"],
            ["2026-09-23T11:00:00Z", "analyst-login", "yes", URL + "discussion_r9"]])

    def test_an_endpoint_with_no_output_is_unverified_not_empty(self):
        self.fixture({"__mode": "empty"})
        result = self.replies("q")
        self.assertEqual((result.stdout, result.returncode), ("", 5), result.stderr)
        self.assertRegex(result.stderr, r"^pr-replies: unverified: [a-z][a-z ,()-]+\n$")

    def test_dot_and_dot_dot_are_refused_as_owner_or_repo(self):
        for bad in ("./repo#7", "../repo#7", "owner/.#7", "owner/..#7"):
            result = self.replies("q", "--pr", bad)
            self.assertEqual((result.returncode, result.stdout), (4, ""), bad)
        for bad in (".", ".."):
            for pr in (bad + "/repo#7", "owner/" + bad + "#7"):
                self.ledger([{"ticket": "example-org/example-repo#1", "handoff": {"pr": pr}}])
                result = self.replies("q")
                self.assertEqual((result.returncode, result.stdout), (6, ""), pr)
                self.assertIn("no deliverable PR: pass --pr", result.stderr)
        self.assertFalse(self.log.exists())

    def test_pr_comes_from_the_single_ledger_entry_or_the_flag(self):
        self.rows(self.replies("q"))
        self.assertIn(BASE + "/issues/7/comments", self.log.read_text())
        self.log.unlink()
        self.fixture({BASE.replace("example-repo", "other-repo") + "/issues/9/comments": [],
                      BASE.replace("example-repo", "other-repo") + "/pulls/9/comments": [],
                      BASE.replace("example-repo", "other-repo") + "/pulls/9/reviews": []})
        self.assertEqual(self.rows(self.replies("q", "--pr", "example-org/other-repo#9")), [])
        self.assertIn("other-repo/issues/9/comments", self.log.read_text())

    def test_several_entries_need_the_flag_and_none_exits_6(self):
        self.ledger([{"ticket": "example-org/example-repo#1", "handoff": {"pr": PR}},
                     {"ticket": "example-org/example-repo#2", "handoff": {"pr": "example-org/example-repo#8"}}])
        result = self.replies("q")
        self.assertEqual((result.returncode, result.stdout), (6, ""), result.stderr)
        self.assertIn("pass --pr", result.stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(len(self.rows(self.replies("q", "--pr", PR))), 4)
        for entries in ([], [{"ticket": "example-org/example-repo#1"}]):
            self.ledger(entries)
            result = self.replies("q")
            self.assertEqual((result.returncode, result.stdout), (6, ""), result.stderr)
            self.assertIn("no deliverable PR: pass --pr", result.stderr)
        (self.p.root / ".sqlreview" / "ledger.json").unlink()
        result = self.replies("q")
        self.assertEqual((result.returncode, result.stdout), (6, ""), result.stderr)
        self.assertIn("no deliverable PR: pass --pr", result.stderr)

    def test_single_entry_must_list_the_slug_in_its_handoff_reviews(self):
        sha = "a" * 64
        other = [{"slug": "other", "revision": 1, "sql_sha256": sha}]
        self.ledger([{"ticket": "example-org/example-repo#1", "handoff": {"pr": PR, "reviews": other}}])
        result = self.replies("q")
        self.assertEqual((result.returncode, result.stdout), (6, ""), result.stderr)
        self.assertIn("pass --pr", result.stderr)
        self.assertFalse(self.log.exists())
        listed = other + [{"slug": "q", "revision": 1, "sql_sha256": sha}]
        self.ledger([{"ticket": "example-org/example-repo#1", "handoff": {"pr": PR, "reviews": listed}}])
        self.assertEqual(len(self.rows(self.replies("q"))), 4)
        self.log.unlink()
        self.ledger([{"ticket": "example-org/example-repo#1", "handoff": {"pr": PR, "reviews": other}}])
        self.assertEqual(len(self.rows(self.replies("q", "--pr", PR))), 4)

    def test_since_that_is_not_a_real_date_exits_4_before_any_gh_call(self):
        for bad in ("2026-13-45T00:00:00Z", "2026-02-30T00:00:00Z", "2026-09-19T25:00:00Z"):
            result = self.replies("q", "--since", bad)
            self.assertEqual((result.returncode, result.stdout), (4, ""), bad)
            self.assertRegex(result.stderr, r"invalid --since")
        self.assertFalse(self.log.exists())

    def test_a_late_jq_error_prints_no_partial_rows(self):
        bad = issue_comment(9, "2026-09-25T10:00:00Z", "x")
        bad["user"]["login"] = 5
        self.fixture({BASE + "/issues/7/comments": [issue_comment(3, "2026-09-18T10:00:00Z", "analyst-login"), bad],
                      BASE + "/pulls/7/comments": [], BASE + "/pulls/7/reviews": []})
        result = self.replies("q")
        self.assertEqual((result.stdout, result.returncode), ("", 5), result.stderr)

    def test_output_keeps_its_trailing_newline(self):
        result = self.replies("q")
        self.assertTrue(result.stdout.endswith("\n") and not result.stdout.endswith("\n\n"))

    def test_gh_is_pinned_to_github_com(self):
        self.rows(self.replies("q"))
        self.assertEqual(set(self.host_log.read_text().split()), {"github.com"})
        for line in self.log.read_text().splitlines():
            call = json.loads(line)
            self.assertEqual(call[call.index("--hostname") + 1], "github.com")

    def test_docs_state_the_review_edit_gap_and_the_earlier_recorded_at(self):
        script = " ".join((SCRIPT.parent / "sqlreview-pr-replies.sh").read_text().replace("\n#", " ").split())
        text = " ".join((REPO / "skills/data-request-setup/references/questions.rst").read_text().split())
        for doc in (script, text):
            self.assertIn("earlier", doc)
            self.assertRegex(doc, r"review[^.]*no (edit|update)")

    def test_exit_0_with_no_rows_means_the_pr_was_read_and_nothing_is_newer(self):
        result = self.replies("q", "--since", "2030-01-01T00:00:00Z")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(len(self.log.read_text().splitlines()), 3)

    def test_unreadable_pr_prints_nothing_and_exits_5_with_one_fixed_line(self):
        cases = {"offline": {"__mode": "offline"}, "unauthenticated": {"__mode": "unauthenticated"},
                 "one endpoint fails": {"__fail": [BASE + "/pulls/7/reviews"],
                                        BASE + "/issues/7/comments": [issue_comment(3, "2026-09-18T10:00:00Z", "a")],
                                        BASE + "/pulls/7/comments": [], BASE + "/pulls/7/reviews": []},
                 "not json": None}
        for name, data in cases.items():
            with self.subTest(name):
                if data is None:
                    self.fixture_path.write_text("{}")
                    # An endpoint that answers with a non-array is unreadable, not empty.
                    self.fixture({BASE + "/issues/7/comments": {"message": "Bad credentials"},
                                  BASE + "/pulls/7/comments": [], BASE + "/pulls/7/reviews": []})
                else:
                    self.fixture(data)
                result = self.replies("q")
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.returncode, 5, result.stderr)
                lines = result.stderr.splitlines()
                self.assertEqual(len(lines), 1, result.stderr)
                self.assertRegex(lines[0], r"^pr-replies: unverified: [a-z][a-z ,()-]+$")
                self.assertNotIn("ZZTEST", result.stderr)

    def test_missing_gh_exits_5(self):
        safe = Path(self.tmp.name) / "nogh"
        safe.mkdir()
        # Every tool of this PATH except gh, so the helper runs and only gh is missing.
        for directory in os.environ["PATH"].split(os.pathsep):
            if not os.path.isdir(directory) or "rm-guard" in directory:
                continue
            for name in os.listdir(directory):
                target = Path(directory) / name
                if name != "gh" and not (safe / name).exists() and target.is_file() and os.access(target, os.X_OK):
                    (safe / name).symlink_to(target)
        result = self.replies("q", path=str(safe))
        self.assertEqual((result.stdout, result.returncode), ("", 5), result.stderr)
        self.assertRegex(result.stderr, r"^pr-replies: unverified: gh is not installed\n$")

    def test_comment_bodies_are_never_printed(self):
        result = self.replies("q")
        self.assertEqual(result.returncode, 0)
        self.assertNotIn("ZZTEST", result.stdout + result.stderr)
        self.assertGreater(len(result.stdout.splitlines()), 0)
        for row in result.stdout.splitlines():
            self.assertEqual(len(row.split("\t")), 4)

    def test_gh_gets_no_stdin_and_the_callers_stdin_survives(self):
        result = self.replies("q", stdin="ZZTEST-caller-input")
        self.assertEqual(result.returncode, 0, result.stderr)
        logged = self.stdin_log.read_text()
        self.assertNotIn("ZZTEST-caller-input", logged)
        self.assertEqual(set(logged.splitlines()), {"stdin:"})
        # Inside a read loop, the helper must leave the lines after the current one alone.
        env = {k: v for k, v in os.environ.items() if not k.startswith("SQLREVIEW_")}
        env.update(self.env())
        loop = ('while IFS= read -r line; do bash "$0" pr-replies q >/dev/null || exit 9; '
                'printf "seen:%s\\n" "$line"; done')
        out = subprocess.run(["bash", "-c", loop, str(SCRIPT)], cwd=self.p.root, env=env,
                             input="one\ntwo\nthree\n", capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout, "seen:one\nseen:two\nseen:three\n", out.stderr)

    def test_argument_errors(self):
        self.assertEqual(self.replies().returncode, 1)
        self.assertEqual(self.replies("q", "--bogus").returncode, 1)
        self.assertEqual(self.replies("q", "--pr").returncode, 1)
        for bad in ("example-org/example-repo", "example-org/example-repo#0", "x y/z#1", "example-org/example-repo#1x"):
            result = self.replies("q", "--pr", bad)
            self.assertEqual((result.returncode, result.stdout), (4, ""), bad)
        result = self.replies("q", "--since", "yesterday")
        self.assertEqual((result.returncode, result.stdout), (4, ""))
        self.assertFalse(self.log.exists())


class PrRepliesProse(unittest.TestCase):
    def read(self, rel):
        return " ".join((REPO / rel).read_text().split())

    def test_usage_header_lists_the_command(self):
        text = (SCRIPT).read_text().split("\n\n")[0]
        self.assertIn("pr-replies SLUG [--pr OWNER/REPO#N] [--since ISO8601]", text)
        result = run(["--help"], REPO)
        self.assertIn("pr-replies SLUG", result.stderr)

    def test_bootstrap_and_analyse_run_pr_replies_before_a_question_is_opened_or_kept(self):
        for rel in ("skills/data-request-bootstrap/SKILL.md", "skills/data-request-analyse/SKILL.md"):
            with self.subTest(rel=rel):
                text = self.read(rel)
                self.assertIn('sqlreview.sh" pr-replies "$SLUG"', text)
                for token in ("closed.by", "closed.at", "closed.source", "exit 5", "AskUserQuestion"):
                    self.assertIn(token, text.replace("Exit 5", "exit 5"))

    def test_questions_reference_mentions_pr_replies(self):
        text = self.read("skills/data-request-setup/references/questions.rst")
        self.assertIn("pr-replies", text)
        self.assertIn("exit 5", text.replace("Exit 5", "exit 5"))


    def test_script_header_and_questions_reference_say_gh_has_no_time_limit_without_timeout(self):
        script = " ".join((SCRIPT.parent / "sqlreview-pr-replies.sh").read_text().replace("\n#", " ").split())
        self.assertIn("Without the `timeout` command the gh call has no time limit.", script)
        text = self.read("skills/data-request-setup/references/questions.rst")
        self.assertIn("Without the ``timeout`` command the gh call has no time limit.", text)


if __name__ == "__main__":
    unittest.main()
