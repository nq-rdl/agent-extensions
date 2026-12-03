"""Release claims that cite an older review revision (#589).

A release record binds each claim to a review item and its revision. A later fix can publish a new
review revision. Inside the project, `release.sh check` compares each cited review or scope revision
with the current record: a draft gets a `held:` line on stderr for each stale claim, an approved record
fails (exit 4), and `render` marks a stale draft claim `[held]`. The guard refuses an approved record
with a stale claim. A record whose own evidence array was updated to the new revision still fails, so
a current review does not hide a claim that describes the old one.

All fixtures are synthetic.
"""

import json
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
        r = self.check(record())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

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
        r = self.check(record())
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn(f"approved: C1: review {SLUG} revision 2 is older than the current revision 3", r.stdout)

    def test_updating_the_evidence_array_does_not_hide_the_stale_claim(self):
        self.publish_revision_3()
        doc = record()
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
        doc = record()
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
        r = self.render(record())
        self.assertEqual(r.returncode, 4)
        self.assertEqual(r.stdout, "")

    def test_outside_a_project_nothing_is_compared(self):
        self.publish_revision_3()
        with tempfile.TemporaryDirectory() as tmp:
            r = run(RELEASE, ["check", "--stdin"], tmp, stdin=json.dumps(record()))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_review_with_no_current_record_is_not_compared_and_says_so(self):
        doc = record(status="draft")
        doc["claims"][1]["sources"] = [{"kind": "review", "slug": "sql__v1__other", "item": "A1", "revision": 1}]
        doc["evidence"].append({"slug": "sql__v1__other", "revision": 1, "applies": "current"})
        r = self.check(doc)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("note: C2: review sql__v1__other has no current record here", r.stderr)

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
        decision, reason = self.guard(record())
        self.assertEqual(decision, "deny")
        self.assertIn("older than the current revision 3", reason)
        self.assertEqual(self.guard(record(status="draft"))[0], "allow")


def flat(path):
    return " ".join((Path(__file__).resolve().parent.parent / path).read_text().split())


class SkillContract(unittest.TestCase):
    def test_the_release_skill_checks_an_existing_record_and_holds_stale_claims(self):
        body = flat("skills/data-request-release/SKILL.md")
        self.assertIn("held:", body)
        self.assertIn("older than the current revision", body)
        self.assertIn("re-derive", body)


if __name__ == "__main__":
    unittest.main()
