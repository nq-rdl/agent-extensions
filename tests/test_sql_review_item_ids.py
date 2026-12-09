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

    def test_a_clashing_free_text_id_is_not_echoed(self):
        bad = "ZZTEST free text\nsecond line"
        self.write("review.json", self.doc("review", assumptions=[item(bad, "Review meaning")]))
        r = self.publish(self.doc("scope", assumptions=[item(bad, "Scope meaning")]))
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 4, out)
        self.assertNotIn("ZZTEST", out)
        self.assertNotIn("second line", out)
        self.assertIn("(invalid id)\tassumptions\tid clash: review (invalid id) has other text", out)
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

    # unreadable records and oversized ids
    def assert_next_id_fails(self, kind="assumption"):
        r = run(["next-id", SLUG, kind], self.p.root)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertNotIn(str(self.p.root), r.stderr)
        self.assertNotIn("A3", r.stderr)
        return r

    def test_next_id_fails_on_corrupt_review(self):
        self.write("scope.json", self.doc("scope", assumptions=[item("A3", "s3")]))
        (self.dir / "review.json").write_text("{not json")
        self.assert_next_id_fails()

    def test_next_id_fails_on_an_empty_null_or_misshapen_record(self):
        for body in ("", "null", '{"assumptions": "x"}', '{"assumptions": {"id": "A9"}}'):
            with self.subTest(body=body):
                self.write("scope.json", self.doc("scope", assumptions=[item("A3", "s3")]))
                (self.dir / "review.json").write_text(body)
                self.assert_next_id_fails()

    def test_next_id_fails_on_corrupt_history_file(self):
        self.write("scope.json", self.doc("scope", assumptions=[item("A3", "s3")]))
        bad = self.dir / "history" / "review" / "1.json"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_text("[[")
        self.assert_next_id_fails()

    def test_next_id_fails_on_corrupt_draft_and_scope(self):
        self.write("review.json", self.doc("review", assumptions=[item("A3", "r3")]))
        (self.dir / "scope.draft.json").write_text("nope")
        self.assert_next_id_fails()
        (self.dir / "scope.draft.json").unlink()
        (self.dir / "scope.json").write_text("nope")
        self.assert_next_id_fails()

    def test_next_id_fails_on_a_ten_digit_id(self):
        self.write("scope.json", self.doc("scope", assumptions=[item("A99999999999999999999", "big")]))
        r = self.assert_next_id_fails()
        self.assertNotIn("99999", r.stderr)

    def test_next_id_counts_a_nine_digit_id(self):
        self.write("scope.json", self.doc("scope", assumptions=[item("A999999999", "big")]))
        self.assertEqual(self.next_id("assumption"), "A1000000000")

    def test_next_id_ten_digit_id_of_other_list_is_ignored(self):
        self.write("scope.json", self.doc("scope", limitations=[item("L99999999999", "big")],
                                          assumptions=[item("A2", "s")]))
        self.assertEqual(self.next_id("assumption"), "A3")

    def test_next_id_counts_an_id_found_only_in_history(self):
        self.write("history/scope/1.json", self.doc("scope", assumptions=[item("A8", "old")]))
        self.assertEqual(self.next_id("assumption"), "A9")
        self.assertEqual(self.next_id("limitation"), "L1")

    # ids of another shape are not rejected by check: the clash test matches ids exactly
    def test_check_accepts_ids_that_differ_only_in_shape(self):
        for odd in ("A03", " A3", "a3", "A3 "):
            with self.subTest(id=odd):
                path = self.write("odd.json", self.doc("scope", assumptions=[item(odd, "s")]))
                r = run(["check", str(path)], self.p.root)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_shared_id_stays_grandfathered_after_a_move(self):
        self.old_project()
        git(self.p.root, "add", "-A")
        git(self.p.root, "commit", "-qm", "records")
        git(self.p.root, "mv", SQL, "sql/v1/moved.sql")
        git(self.p.root, "commit", "-qam", "rename")
        r = run(["move", SQL, "sql/v1/moved.sql"], self.p.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        new_slug = "sql__v1__moved"
        fp = json.loads(run(["fingerprint", "sql/v1/moved.sql"], self.p.root).stdout)
        for kind, make, text in (("review", review_doc, "Review meaning"), ("scope", scope_doc, "Scope meaning")):
            with self.subTest(kind=kind):
                doc = make(new_slug, revision=2, **dict(fp, assumptions=[item("A12", text, 2)], limitations=[]))
                draft = self.dir.parent / new_slug / "work.draft.json"
                draft.write_text(json.dumps(doc))
                r = run(["publish", new_slug, kind, str(draft)], self.p.root)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
