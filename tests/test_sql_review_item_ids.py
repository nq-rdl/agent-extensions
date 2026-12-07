"""Issue 571: assumption and limitation ids stay unique across a slug's scope and review.

All fixtures are synthetic. Outputs name ids, lists and rules, never item text.
"""
import json
import tempfile
import unittest

from test_sql_review_scripts import Project, git, item, review_doc, run, scope_doc

SLUG = "sql__v1__request"
SQL = "sql/v1/request.sql"


class ItemIds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Project(self.tmp.name)
        self.p.sql(SQL, "SELECT 1;\n")
        self.p.commit()
        r = run(["fingerprint", SQL], self.p.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.fp = json.loads(r.stdout)
        self.dir = self.p.review_dir(SLUG)
        self.draft = self.dir / "work.draft.json"

    def doc(self, kind, revision=1, assumptions=None, limitations=None):
        make = review_doc if kind == "review" else scope_doc
        over = dict(self.fp, assumptions=assumptions if assumptions is not None else [],
                    limitations=limitations if limitations is not None else [])
        return make(SLUG, revision=revision, **over)

    def write(self, name, doc):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=2))
        return path

    def publish(self, doc):
        self.draft.write_text(json.dumps(doc))
        return run(["publish", SLUG, doc["kind"], str(self.draft)], self.p.root)

    def ids(self, kind, field="assumptions"):
        doc = json.loads((self.dir / f"{kind}.json").read_text())
        return [i["id"] for i in doc[field]]

    def next_id(self, kind):
        r = run(["next-id", SLUG, kind], self.p.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.strip()

    # next-id
    def test_next_id_spans_published_drafts_and_history(self):
        self.write("scope.json", self.doc("scope", assumptions=[item("A3", "s3")], limitations=[item("L2", "s")]))
        self.write("review.json", self.doc("review", assumptions=[item("A5", "r5")]))
        self.assertEqual(self.next_id("assumption"), "A6")
        self.assertEqual(self.next_id("limitation"), "L3")
        self.write("scope.draft.json", self.doc("scope", assumptions=[item("A9", "d9")]))
        self.assertEqual(self.next_id("assumption"), "A10")
        self.write("review.draft.json", self.doc("review", limitations=[item("L7", "d7")]))
        self.assertEqual(self.next_id("limitation"), "L8")
        self.write("history/scope/1.json", self.doc("scope", assumptions=[item("A14", "h")]))
        self.assertEqual(self.next_id("assumption"), "A15")
        self.write("history/review/1.json", self.doc("review", limitations=[item("L20", "h")]))
        self.assertEqual(self.next_id("limitation"), "L21")

    def test_next_id_empty_slug_starts_at_one(self):
        self.assertEqual(self.next_id("assumption"), "A1")
        self.assertEqual(self.next_id("limitation"), "L1")

    def test_next_id_ignores_other_id_forms(self):
        self.write("scope.json", self.doc("scope", assumptions=[
            item("A-intake-3", "i"), item("A2", "s2"), item("A99x", "odd")]))
        self.assertEqual(self.next_id("assumption"), "A3")

    def test_next_id_refuses_bad_kind(self):
        r = run(["next-id", SLUG, "question"], self.p.root)
        self.assertNotEqual(r.returncode, 0)

    # publish refusal
    def test_review_with_new_clashing_id_is_refused(self):
        self.write("scope.json", self.doc("scope", assumptions=[item("A12", "Scope meaning")]))
        before = self.write("review.json", self.doc("review", assumptions=[item("A1", "Kept")]))
        text = before.read_bytes()
        r = self.publish(self.doc("review", 2, assumptions=[item("A1", "Kept", 2), item("A12", "Review meaning", 2)]))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("A12\tassumptions\tid clash", r.stdout + r.stderr)
        self.assertNotIn("Scope meaning", r.stdout + r.stderr)
        self.assertNotIn("Review meaning", r.stdout + r.stderr)
        self.assertEqual(before.read_bytes(), text)

    def test_scope_with_new_clashing_limitation_is_refused(self):
        self.write("review.json", self.doc("review", limitations=[item("L4", "Review meaning")]))
        r = self.publish(self.doc("scope", limitations=[item("L4", "Scope meaning")]))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("L4\tlimitations\tid clash", r.stdout + r.stderr)
        self.assertFalse((self.dir / "scope.json").exists())

    def test_same_id_same_text_other_rationale_is_allowed(self):
        self.write("scope.json", self.doc("scope", assumptions=[item("A12", "Same meaning", rationale="one")]))
        r = self.publish(self.doc("review", assumptions=[item("A12", "Same meaning", rationale="two")]))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_next_id_result_publishes(self):
        self.write("scope.json", self.doc("scope", assumptions=[item("A12", "Scope meaning")]))
        new = self.next_id("assumption")
        self.assertEqual(new, "A13")
        r = self.publish(self.doc("review", assumptions=[item(new, "Review meaning")]))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    # existing records keep their ids
    def old_project(self):
        self.write("scope.json", self.doc("scope", assumptions=[item("A12", "Scope meaning")]))
        self.write("review.json", self.doc("review", assumptions=[item("A12", "Review meaning")]))

    def test_existing_shared_id_is_kept_in_next_revision(self):
        self.old_project()
        scope_before = self.ids("scope")
        review_before = self.ids("review")
        r = self.publish(self.doc("review", 2, assumptions=[
            item("A12", "Review meaning", 2)], limitations=[item("L1", "Added limit", 2)]))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.ids("review"), review_before)
        self.assertEqual(self.ids("scope"), scope_before)
        self.assertEqual(self.ids("review"), ["A12"])

    def test_existing_shared_id_scope_revision_is_kept(self):
        self.old_project()
        r = self.publish(self.doc("scope", 2, assumptions=[item("A12", "Scope meaning", 2)]))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.ids("scope"), ["A12"])

    def test_new_clashing_id_in_next_revision_is_refused(self):
        self.old_project()
        self.write("scope.json", self.doc("scope", assumptions=[
            item("A12", "Scope meaning"), item("A13", "Scope other")]))
        r = self.publish(self.doc("review", 2, assumptions=[
            item("A12", "Review meaning", 2), item("A13", "Review other", 2)]))
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("A13\tassumptions\tid clash", r.stdout)
        self.assertNotIn("A12\t", r.stdout)
        self.assertEqual(self.ids("review"), ["A12"])


if __name__ == "__main__":
    unittest.main()
