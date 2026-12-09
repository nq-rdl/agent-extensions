"""Release claims that cite an older review revision (#589).

A release record binds each claim to a review item and its revision. A later fix can publish a new
review revision. Inside the project, `release.sh check` compares each cited review or scope revision
with the current record: a draft gets a `held:` line on stderr for each stale claim, an approved record
fails (exit 4), and `render` marks a stale draft claim `[held]`. The guard refuses an approved record
with a stale claim. A record whose own evidence array was updated to the new revision still fails, so
a current review does not hide a claim that describes the old one.

A draft is compared with the working-tree reviews, the newest records. An approved record is compared
with the reviews at its own commit, so a published record stays valid after a later review revision.

All fixtures are synthetic.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_data_request_release import (
    GUARD, RELEASE, SLUG, SQL_PATH, SQL_V2, Project, claim, clean_env, git, record, run)

RECORD = ".sqlreview/releases/v1.0.0/release.json"


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class StaleClaims(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.p = Project(self._tmp.name)  # one review of SQL_V1 at revision 2
        self.base = git(self.p.root, "rev-parse", "HEAD")  # the commit that holds revision 2

    def publish_revision_3(self):
        path = self.p.root / ".sqlreview/reviews" / SLUG / "review.json"
        self.p.write(SQL_PATH, SQL_V2)
        self.p.commit("fix the rule")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(SQL_V2)
        doc = json.loads(path.read_text())
        doc["revision"] = 3
        path.write_text(json.dumps(doc, indent=2))
        self.p.commit("review revision 3")
        self.head = git(self.p.root, "rev-parse", "HEAD")  # the commit that holds revision 3

    def check(self, doc):
        self.p.write(RECORD, json.dumps(doc))
        return run(RELEASE, ["check", RECORD], self.p.root)

    def render(self, doc):
        self.p.write(RECORD, json.dumps(doc))
        return run(RELEASE, ["render", RECORD], self.p.root)

    def test_a_current_record_has_no_held_claim(self):
        r = self.check(record(status="draft"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("held:", r.stderr)
        r = self.check(record(commit=self.base))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("note:", r.stderr)

    def test_a_draft_that_cites_an_older_revision_gets_a_held_line(self):
        self.publish_revision_3()
        r = self.check(record(status="draft"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ok", r.stdout)
        self.assertIn(f"held: C1: review {SLUG} revision 2 is older than the current revision 3", r.stderr)
        self.assertNotIn("C2", r.stderr)
        self.assertNotIn("C3", r.stderr)

    def test_an_approved_record_that_cites_an_older_revision_fails(self):
        self.publish_revision_3()
        r = self.check(record(commit=self.head))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn(f"approved: C1: review {SLUG} revision 2 is older than the current revision 3", r.stdout)

    def test_updating_the_evidence_array_does_not_hide_the_stale_claim(self):
        self.publish_revision_3()
        doc = record(commit=self.head)
        doc["evidence"][0]["revision"] = 3
        r = self.check(doc)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("revision 2 is older than the current revision 3", r.stdout)

    def test_a_pending_claim_on_an_older_revision_is_held_in_a_draft(self):
        self.publish_revision_3()
        doc = record(status="draft")
        doc["claims"][0] = claim("C1", "summary", "Falls by complaint text.", decision="pending",
                                 sources=[{"kind": "review", "slug": SLUG, "item": "A1", "revision": 2}])
        r = self.check(doc)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("held: C1:", r.stderr)

    def test_a_rejected_claim_may_keep_its_old_source(self):
        self.publish_revision_3()
        doc = record(commit=self.head)
        doc["claims"][0].update(decision="rejected", final=None)
        doc["claims"].append(claim("C4", "summary", "Encounter-level falls extract."))
        doc["evidence"][0]["revision"] = 3
        doc["questions"][0]["sources"][0]["revision"] = 3
        r = self.check(doc)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("held:", r.stderr)

    def test_a_stale_scope_source_is_held_too(self):
        d = self.p.root / ".sqlreview/reviews" / SLUG
        (d / "scope.json").write_text(json.dumps({"kind": "scope", "slug": SLUG, "revision": 4}))
        doc = record(status="draft")
        doc["claims"][1]["sources"] = [{"kind": "scope", "slug": SLUG, "item": "A2", "revision": 3}]
        r = self.check(doc)
        self.assertIn(f"held: C2: scope {SLUG} revision 3 is older than the current revision 4", r.stderr)

    def test_render_marks_a_stale_draft_claim_and_refuses_a_stale_approved_record(self):
        self.publish_revision_3()
        r = self.render(record(status="draft"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("- [held] Adults who presented", r.stdout)
        self.assertIn("- Age is the patient's age on the day they arrived.", r.stdout)
        r = self.render(record(commit=self.head))
        self.assertEqual(r.returncode, 4)
        self.assertEqual(r.stdout, "")

    def test_outside_a_project_a_draft_is_not_compared_and_it_says_so(self):
        self.publish_revision_3()
        with tempfile.TemporaryDirectory() as tmp:
            r = run(RELEASE, ["check", "--stdin"], tmp, stdin=json.dumps(record(status="draft")))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.strip(), "ok")
        self.assertIn("note: not in a .sqlreview project, so claim revisions are not compared", r.stderr)

    def test_outside_a_project_an_approved_record_fails_closed(self):
        # The ci_waivers comparison (#570) needs the project ledger, so an approved record outside a project fails.
        self.publish_revision_3()
        with tempfile.TemporaryDirectory() as tmp:
            r = run(RELEASE, ["check", "--stdin"], tmp, stdin=json.dumps(record()))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("approved: no project found for the record", r.stdout)

    def test_an_approved_record_stays_valid_after_a_later_review_revision(self):
        self.p.tag("v1.0.0")
        self.publish_revision_3()
        doc = record(commit=self.base)
        r = self.check(doc)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("note:", r.stderr)
        r = self.render(doc)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("[held]", r.stdout)
        self.assertEqual(self.guard(doc)[0], "allow")

    def test_an_approved_record_is_compared_with_the_reviews_at_its_own_commit(self):
        self.publish_revision_3()
        r = self.check(record(commit=self.head))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn(f"approved: C1: review {SLUG} revision 2 is older than the current revision 3", r.stdout)

    def test_an_approved_record_whose_commit_is_not_in_the_clone_fails_without_a_fallback(self):
        want = "approved: the record commit is not in this clone"
        r = self.check(record())
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn(want, r.stdout)
        self.assertIn("git fetch --unshallow", r.stdout)
        self.assertNotIn("working-tree", r.stderr)

    def test_a_shallow_clone_does_not_fail_a_valid_historical_record(self):
        self.publish_revision_3()
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "clone"
            subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{self.p.root}", str(clone)],
                           check=True, capture_output=True, env=clean_env())
            rec = clone / RECORD
            rec.parent.mkdir(parents=True, exist_ok=True)
            rec.write_text(json.dumps(record(commit=self.base)))
            r = run(RELEASE, ["check", RECORD], clone)
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
            self.assertIn("approved: the record commit is not in this clone", r.stdout)
            self.assertNotIn("older than", r.stdout)
            git(clone, "fetch", "-q", "--unshallow")
            r = run(RELEASE, ["check", RECORD], clone)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_draft_is_compared_with_the_working_tree_whatever_its_commit(self):
        self.publish_revision_3()
        r = self.check(record(status="draft", commit=self.base))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("held: C1:", r.stderr)
        self.assertNotIn("the record commit is not in this clone", r.stderr)

    def review_path(self):
        return self.p.root / ".sqlreview/reviews" / SLUG / "review.json"

    def symlink_review(self):
        path = self.review_path()
        real = path.with_name("real-review.json")
        path.rename(real)
        path.symlink_to(real.name)

    def test_a_symlinked_review_is_not_skipped(self):
        self.symlink_review()
        want = f"C1: review {SLUG} has a current record that cannot be read"
        r = self.check(record(status="draft"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"held: {want}; ", r.stderr)
        self.assertNotIn("no current record", r.stderr)
        self.p.commit("symlink the review")
        r = self.check(record(commit=git(self.p.root, "rev-parse", "HEAD")))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn(f"approved: {want}", r.stdout)

    def test_a_review_with_a_non_integer_revision_or_invalid_json_is_not_skipped(self):
        path = self.review_path()
        want = f"C1: review {SLUG} has a current record that cannot be read"
        for body in ('{"revision": 2.5}', '{"revision": "2"}', "{not json"):
            with self.subTest(body=body):
                path.write_text(body)
                self.p.commit(f"review {body}")
                r = self.check(record(commit=git(self.p.root, "rev-parse", "HEAD")))
                self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
                self.assertIn(f"approved: {want}", r.stdout)
                r = self.check(record(status="draft"))
                self.assertIn(f"held: {want}; ", r.stderr)

    def test_a_symlinked_review_at_the_record_commit_is_not_skipped(self):
        self.symlink_review()
        self.p.commit("symlink the review")
        r = self.check(record(commit=git(self.p.root, "rev-parse", "HEAD")))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn(f"approved: C1: review {SLUG} has a current record that cannot be read", r.stdout)

    def test_a_cited_revision_above_the_current_one_is_called_newer(self):
        doc = record(status="draft")
        doc["claims"][0]["sources"][0]["revision"] = 5
        doc["evidence"][0]["revision"] = 5
        r = self.check(doc)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"held: C1: review {SLUG} revision 5 is newer than the current revision 2; ", r.stderr)
        self.assertIn("same branch", r.stderr)
        self.assertNotIn("re-derive", r.stderr)
        self.assertNotIn("older", r.stderr)
        doc = record(commit=self.base)
        doc["claims"][0]["sources"][0]["revision"] = 5
        doc["evidence"][0]["revision"] = 5
        r = self.check(doc)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn(f"approved: C1: review {SLUG} revision 5 is newer than the current revision 2", r.stdout)

    def failing_git(self, tmp):
        real = shutil.which("git")
        fake = Path(tmp) / "git"
        fake.write_text('#!/bin/sh\nfor a in "$@"; do [ "$a" = ls-tree ] && exit 1; done\n'
                        f'exec "{real}" "$@"\n')
        fake.chmod(0o755)
        return {"PATH": f"{tmp}:{os.environ['PATH']}"}

    def test_a_failed_revision_map_fails_an_approved_record(self):
        note = "note: the current review revisions could not be read, so claim revisions are not compared"
        with tempfile.TemporaryDirectory() as tmp:
            env = self.failing_git(tmp)
            self.p.write(RECORD, json.dumps(record(commit=self.base)))
            r = run(RELEASE, ["check", RECORD], self.p.root, env=env)
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
            self.assertIn("approved: the current review revisions could not be read", r.stdout)
            self.assertIn(note, r.stderr)

    def test_without_git_an_approved_record_says_git_is_needed_and_gives_no_fetch_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            for d in os.environ["PATH"].split(os.pathsep):
                for f in Path(d).glob("*") if Path(d).is_dir() else []:
                    if f.name != "git" and not (Path(tmp) / f.name).exists() and os.access(f, os.X_OK):
                        (Path(tmp) / f.name).symlink_to(f)
            self.p.write(RECORD, json.dumps(record(commit=self.base)))
            r = run(RELEASE, ["check", RECORD], self.p.root, env={"PATH": tmp})
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
            self.assertIn("git is needed", r.stdout)
            self.assertNotIn("unshallow", r.stdout + r.stderr)

    def test_a_review_with_no_current_record_is_not_compared_and_says_so(self):
        doc = record(status="draft")
        doc["claims"][1]["sources"] = [{"kind": "review", "slug": "sql__v1__other", "item": "A1", "revision": 1}]
        doc["evidence"].append({"slug": "sql__v1__other", "revision": 1, "applies": "current"})
        r = self.check(doc)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("note: C2: review sql__v1__other has no current record here", r.stderr)

    def test_an_approved_record_citing_a_review_absent_at_its_commit_fails(self):
        # The "draft sql" commit holds no reviews at all.
        r = self.check(record(commit=self.p.review_commit))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn(f"approved: C1: review {SLUG} has no record at the record commit", r.stdout)
        self.assertNotIn("note: C1", r.stderr)
    def test_an_approved_record_citing_another_missing_slug_fails(self):
        doc = record(commit=self.base)
        doc["claims"][1]["sources"] = [{"kind": "scope", "slug": "sql__v1__other", "item": "A1", "revision": 1}]
        r = self.check(doc)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("approved: C2: scope sql__v1__other has no record at the record commit", r.stdout)

    def test_an_approved_record_commit_that_is_not_an_ancestor_of_head_fails(self):
        git(self.p.root, "checkout", "-q", "-b", "side")
        self.p.write("side.txt", "x")
        self.p.commit("side work")
        side = git(self.p.root, "rev-parse", "HEAD")
        git(self.p.root, "checkout", "-q", "main")
        r = self.check(record(commit=side))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("approved: the record commit is not an ancestor of HEAD", r.stdout)
        r = self.check(record(status="draft", commit=side))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.check(record(commit=self.base))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("ancestor", r.stdout + r.stderr)
        r = self.check(record(commit=git(self.p.root, "rev-parse", "HEAD")))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_newer_approved_citation_says_to_commit_the_reviews_first(self):
        doc = record(commit=self.base)
        doc["claims"][0]["sources"][0]["revision"] = 5
        doc["evidence"][0]["revision"] = 5
        r = self.check(doc)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("is newer than the current revision 2 (the record is compared with the reviews committed at its commit, so commit the reviews before approval)", r.stdout)
        doc["status"] = "draft"
        r = self.check(doc)
        self.assertIn("same branch", r.stderr)

    def test_check_from_an_unrelated_cwd_takes_the_root_from_the_path(self):
        self.publish_revision_3()
        self.p.write(RECORD, json.dumps(record(commit=self.head)))
        with tempfile.TemporaryDirectory() as tmp:
            r = run(RELEASE, ["check", str(self.p.root / RECORD)], tmp)
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
            self.assertIn("older than the current revision 3", r.stdout)
            r = run(RELEASE, ["check", str(self.p.root / RECORD)], tmp, env={"SQLREVIEW_ROOT": tmp})
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
            r = run(RELEASE, ["render", str(self.p.root / RECORD)], tmp)
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)

    def test_check_from_another_project_uses_the_record_project(self):
        self.publish_revision_3()
        self.p.write(RECORD, json.dumps(record(commit=self.head)))
        with tempfile.TemporaryDirectory() as tmp:
            other = Project(tmp)
            r = run(RELEASE, ["check", str(self.p.root / RECORD)], other.root)
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)

    def guard_raw(self, path, doc):
        event = {"tool_name": "Write", "cwd": str(self.p.root),
                 "tool_input": {"file_path": str(path), "content": json.dumps(doc)}}
        r = subprocess.run(["bash", str(GUARD)], input=json.dumps(event), text=True, capture_output=True,
                           env=clean_env(), timeout=60, cwd="/")
        out = json.loads(r.stdout)["hookSpecificOutput"]
        return out["permissionDecision"], out["permissionDecisionReason"]

    def test_the_guard_uses_the_first_sqlreview_segment_for_a_nested_path(self):
        self.publish_revision_3()
        nested = self.p.root / ".sqlreview/releases/x/.sqlreview/releases/v1.0.0/release.json"
        decision, reason = self.guard_raw(nested, record(commit=self.head))
        self.assertEqual(decision, "deny")
        self.assertIn("older than the current revision 3", reason)

    def test_the_guard_denies_when_the_derived_root_has_no_sqlreview(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".sqlreview/releases/v1.0.0/release.json"
            decision, reason = self.guard_raw(path, record(status="draft"))
            self.assertEqual(decision, "deny")
            self.assertIn("no .sqlreview directory", reason)

    def guard(self, doc):
        event = {"tool_name": "Write", "cwd": str(self.p.root),
                 "tool_input": {"file_path": str(self.p.root / RECORD), "content": json.dumps(doc)}}
        r = subprocess.run(["bash", str(GUARD)], input=json.dumps(event), text=True, capture_output=True,
                           env=clean_env(), timeout=60, cwd="/")
        if not r.stdout.strip():
            return "allow", ""
        out = json.loads(r.stdout)["hookSpecificOutput"]
        return out["permissionDecision"], out["permissionDecisionReason"]

    def test_the_guard_refuses_a_stale_approved_record_and_allows_the_draft(self):
        self.publish_revision_3()
        decision, reason = self.guard(record(commit=self.head))
        self.assertEqual(decision, "deny")
        self.assertIn("older than the current revision 3", reason)
        self.assertEqual(self.guard(record(status="draft"))[0], "allow")

    def test_the_guard_denies_approval_at_an_older_ancestor_commit(self):
        self.publish_revision_3()
        decision, reason = self.guard(record(commit=self.base))
        self.assertEqual(decision, "deny")
        self.assertIn("rejected by release.sh candidate", reason)
        self.assertIn(self.head, reason)
        # An older record on disk is also a new approval when the file is a draft.
        self.p.write(RECORD, json.dumps(record(status="draft")))
        self.assertEqual(self.guard(record(commit=self.base))[0], "deny")

    def test_the_guard_allows_approval_at_head(self):
        self.assertEqual(self.guard(record(commit=self.base))[0], "allow")
        self.publish_revision_3()
        doc = record(commit=self.head)
        doc["claims"][0]["sources"][0]["revision"] = 3
        doc["evidence"][0]["revision"] = 3
        self.assertEqual(self.guard(doc)[0], "allow")

    def current_record(self, commit, **over):
        doc = record(commit=commit, **over)
        doc["claims"][0]["sources"][0]["revision"] = 3
        doc["evidence"][0]["revision"] = 3
        return doc

    def tag_revision_3_then_commit_docs(self, tag="v1.0.0"):
        self.publish_revision_3()
        git(self.p.root, "tag", tag)
        self.tagged = self.head
        self.p.write("docs/notes.md", "A docs-only change after the tag.")
        self.p.commit("docs only")
        self.docs_head = git(self.p.root, "rev-parse", "HEAD")
        self.assertNotEqual(self.docs_head, self.tagged)

    def test_the_guard_allows_approval_at_the_commit_of_the_records_own_existing_tag(self):
        self.tag_revision_3_then_commit_docs()
        doc = self.current_record(self.tagged)
        # The guard runs first: check writes the record, and an approved file on disk would take the ancestor rule.
        self.assertEqual(self.guard(doc)[0], "allow")
        r = self.check(doc)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ok", r.stdout)

    def test_the_guard_allows_a_new_claim_set_at_the_tag_commit_when_the_file_is_approved(self):
        self.tag_revision_3_then_commit_docs()
        self.p.write(RECORD, json.dumps(self.current_record(self.tagged)))
        doc = self.current_record(self.tagged)
        doc["claims"][1]["final"] = "Age is the age in years on the day of arrival."
        self.assertEqual(self.guard(doc)[0], "allow")

    def test_the_guard_denies_an_older_commit_that_is_no_tag_and_not_head(self):
        self.tag_revision_3_then_commit_docs()
        decision, reason = self.guard(record(commit=self.base))
        self.assertEqual(decision, "deny")
        self.assertIn("rejected by release.sh candidate", reason)

    def test_the_guard_denies_a_tag_commit_when_the_commit_field_names_another_commit(self):
        self.tag_revision_3_then_commit_docs()
        decision, reason = self.guard(record(commit=self.base))
        self.assertEqual(decision, "deny")
        self.assertIn(self.docs_head, reason)
        self.assertIn(self.tagged, reason)

    def test_the_guard_denies_the_commit_of_a_tag_that_is_not_the_records_tag(self):
        self.tag_revision_3_then_commit_docs(tag="v0.9.0")
        decision, reason = self.guard(self.current_record(self.tagged))
        self.assertEqual(decision, "deny")
        self.assertIn("rejected by release.sh candidate", reason)

    def test_the_guard_refuses_the_tip_of_an_unrelated_remote_tracking_branch(self):
        # #608: only the upstream tip and the remote default branch tip count, not any remote-tracking tip.
        self.publish_revision_3()
        git(self.p.root, "update-ref", "refs/remotes/origin/release", self.head)
        self.p.write("docs/notes.md", "A docs-only change after the fetch.")
        self.p.commit("docs only")
        decision, reason = self.guard(self.current_record(self.head))
        self.assertEqual(decision, "deny")
        self.assertIn("origin/release", reason)
        self.assertIn("rejected by release.sh candidate", reason)

    def test_the_guard_allows_the_remote_default_branch_tip(self):
        self.publish_revision_3()
        git(self.p.root, "update-ref", "refs/remotes/origin/main", self.head)
        self.p.write("docs/notes.md", "A docs-only change after the fetch.")
        self.p.commit("docs only")
        self.assertEqual(self.guard(self.current_record(self.head))[0], "allow")

    def test_the_guard_refuses_a_stale_feature_tip_that_is_an_ancestor_of_head(self):
        self.publish_revision_3()
        git(self.p.root, "update-ref", "refs/remotes/origin/old-feature", self.base)
        decision, reason = self.guard(record(commit=self.base))
        self.assertEqual(decision, "deny")
        self.assertIn("origin/old-feature", reason)

    def test_the_guard_refuses_a_short_commit_id_for_a_new_approval(self):
        self.publish_revision_3()
        decision, reason = self.guard(self.current_record(self.head[:12]))
        self.assertEqual(decision, "deny")
        self.assertIn("the full commit id (40 hexadecimal characters, or 64 in a SHA-256 repository)", reason)
        self.assertIn("Fix the cause it names, or keep status draft.", reason)

    def test_the_guard_keeps_the_ancestor_rule_for_a_record_already_approved_on_disk(self):
        self.p.write(RECORD, json.dumps(record(commit=self.base)))
        self.publish_revision_3()
        self.assertEqual(self.guard(record(commit=self.base))[0], "allow")

    def test_a_second_write_cannot_move_an_approved_record_to_an_older_commit(self):
        self.publish_revision_3()
        current = record(commit=self.head)
        current["claims"][0]["sources"][0]["revision"] = 3
        current["evidence"][0]["revision"] = 3
        self.assertEqual(self.guard(current)[0], "allow")
        self.p.write(RECORD, json.dumps(current))  # write 1 is now on disk and approved
        decision, reason = self.guard(record(commit=self.base))  # write 2 cites the older revision 2
        self.assertEqual(decision, "deny")
        self.assertIn("rejected by release.sh candidate", reason)

    def test_a_same_content_rewrite_after_later_revisions_stays_allowed(self):
        doc = record(commit=self.base)
        self.p.write(RECORD, json.dumps(doc))
        self.publish_revision_3()
        self.assertEqual(self.guard(json.loads(json.dumps(doc)))[0], "allow")

    def test_a_rewrite_that_changes_only_an_unrelated_field_stays_allowed(self):
        self.p.write(RECORD, json.dumps(record(commit=self.base)))
        self.publish_revision_3()
        doc = record(commit=self.base, recorded_at="2026-10-01T02:00:00Z")
        doc["questions"][0]["resolution"] = "Yes, the pipeline matches the diagnosis too."
        self.assertEqual(self.guard(doc)[0], "allow")


def flat(path):
    return " ".join((Path(__file__).resolve().parent.parent / path).read_text().split())


class SkillContract(unittest.TestCase):
    def test_the_release_skill_checks_an_existing_record_and_holds_stale_claims(self):
        body = flat("skills/data-request-release/SKILL.md")
        self.assertIn("held:", body)
        self.assertIn("older than the current revision", body)
        self.assertIn("re-derive", body)
        self.assertIn("newer than the current revision", body)
        self.assertIn("at its own commit", body)
        self.assertIn("cannot be read", body)
        self.assertIn("outside a `.sqlreview` project", body)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class RevisionScanCost(unittest.TestCase):
    """The revision map reads only the reviews that the record cites (#589).

    The guard hook has a 10 second timeout, and a timed-out hook lets the write proceed. A scan that starts
    several processes for every committed review would run past it, so the test counts processes instead of time.
    """

    OTHERS = 200
    MAX_CALLS = 25

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.p = Project(self._tmp.name)
        for n in range(self.OTHERS):
            self.p.write(f".sqlreview/reviews/sql__v1__other{n:03d}/review.json", json.dumps({"revision": 1}))
            self.p.write(f".sqlreview/reviews/sql__v1__other{n:03d}/scope.json", json.dumps({"revision": 1}))
        self.p.commit("many reviews")
        self.head = git(self.p.root, "rev-parse", "HEAD")
        self.counter = Path(self._tmp.name).parent / f"{Path(self._tmp.name).name}-calls.txt"
        self.addCleanup(lambda: self.counter.unlink() if self.counter.exists() else None)

    def wrappers(self):
        bindir = Path(self._tmp.name).parent / f"{Path(self._tmp.name).name}-bin"
        bindir.mkdir()
        self.addCleanup(shutil.rmtree, bindir, True)
        for name in ("git", "jq"):
            real = shutil.which(name)
            fake = bindir / name
            fake.write_text(f'#!/bin/sh\necho {name} >> "{self.counter}"\nexec "{real}" "$@"\n')
            fake.chmod(0o755)
        return {"PATH": f"{bindir}:{os.environ['PATH']}"}

    def counted_check(self, doc):
        self.p.write(RECORD, json.dumps(doc))
        r = run(RELEASE, ["check", RECORD], self.p.root, env=self.wrappers())
        calls = self.counter.read_text().split() if self.counter.exists() else []
        return r, len(calls)

    def test_an_approved_record_reads_only_the_cited_reviews(self):
        r, calls = self.counted_check(record(commit=self.head))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(calls, self.MAX_CALLS, f"{calls} git and jq calls")

    def test_a_stale_approved_record_is_still_refused_with_many_reviews(self):
        path = self.p.root / ".sqlreview/reviews" / SLUG / "review.json"
        doc = json.loads(path.read_text())
        doc["revision"] = 3
        path.write_text(json.dumps(doc))
        self.p.commit("review revision 3")
        head = git(self.p.root, "rev-parse", "HEAD")
        r, calls = self.counted_check(record(commit=head))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn(f"approved: C1: review {SLUG} revision 2 is older than the current revision 3", r.stdout)
        self.assertLess(calls, self.MAX_CALLS, f"{calls} git and jq calls")

    def test_a_draft_reads_only_the_cited_reviews(self):
        path = self.p.root / ".sqlreview/reviews" / SLUG / "review.json"
        doc = json.loads(path.read_text())
        doc["revision"] = 3
        path.write_text(json.dumps(doc))
        r, calls = self.counted_check(record(status="draft"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"held: C1: review {SLUG} revision 2 is older than the current revision 3", r.stderr)
        self.assertLess(calls, self.MAX_CALLS, f"{calls} git and jq calls")
