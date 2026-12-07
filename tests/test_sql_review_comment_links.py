"""Issue 601: a GitHub comment link in a decision source is not a code value.

Runs the real helper. The exemption covers four field paths and only a string that is exactly
one comment link. Prose assertions are instruction contracts, not evidence of live model behaviour.
"""
import copy
import json
import re
import tempfile
import unittest
from pathlib import Path

from test_sql_review_scripts import REPO, Project, SQL_V1, item, review_doc, run, scope_doc

LINK = "https://github.com/example-org/example-repo/pull/12#issuecomment-4400000123"
REVIEW_LINK = "https://github.com/example-org/example-repo/pull/12#pullrequestreview-4400000124"
LINE_LINK = "https://github.com/example-org/example-repo/pull/12#discussion_r4400000125"
ISSUE_LINK = "https://github.com/example-org/example-repo/issues/9#issuecomment-4400000126"
DECIDED = {"by": "requester-login", "role": "requester", "at": "2026-10-01", "source": LINK}
CLOSED = {"answer": "Use the approved wards.", "by": "engineer-login", "at": "2026-09-29", "source": LINK}


def questions_doc(**closed):
    return {"schemaVersion": 1, "kind": "questions", "slug": "q", "sql_path": "q.sql",
            "questions": [{"id": "Q1", "text": "Which wards?", "applies": "scope", "owner": None,
                           "status": "closed", "closed": dict(CLOSED, **closed)}]}


class CommentLinkLint(unittest.TestCase):
    def lint(self, doc, name="doc.json"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.write_text(json.dumps(doc))
            result = run(["lint", "--ste", str(path)], tmp)
            self.assertNotRegex(result.stdout + result.stderr, r"[0-9]{8,10}")
            return result

    def code_fields(self, doc, name="doc.json"):
        result = self.lint(doc, name)
        rows = [line.split("\t") for line in result.stdout.splitlines()]
        return [row[:2] for row in rows if "code-value" in row]

    def with_decided(self, factory, key, source):
        doc = factory(**{key: [item("A1", "Use wards", decided=dict(DECIDED, source=source))]})
        return doc

    def test_all_comment_link_kinds_pass_in_item_decided_source(self):
        for factory in (scope_doc, review_doc):
            for key in ("assumptions", "limitations"):
                for link in (LINK, REVIEW_LINK, LINE_LINK, ISSUE_LINK):
                    for name in ("scope.json", "review.json", "scope.draft.json", "review.draft.json"):
                        with self.subTest(kind=factory.__name__, key=key, link=link[-24:], name=name):
                            self.assertEqual(self.code_fields(self.with_decided(factory, key, link), name), [])

    def test_question_closed_and_decided_source_pass(self):
        doc = questions_doc()
        doc["questions"][0]["decided"] = dict(DECIDED)
        for name in ("questions.json", "questions.draft.json"):
            self.assertEqual(self.code_fields(doc, name), [])

    def test_the_same_link_elsewhere_is_still_flagged(self):
        sentence = LINK
        doc = scope_doc(assumptions=[item("A1", sentence, rationale=sentence,
                                          upstream={"source": sentence},
                                          decided=dict(DECIDED, role=sentence, by=sentence))])
        doc["extension"] = {"note": sentence}
        fields = [f for _, f in self.code_fields(doc)]
        for field in ("text", "rationale", "upstream.source", "decided.role", "decided.by"):
            self.assertIn(field, fields)
        self.assertIn("extension.note", fields)
        for key in ("answer", "by"):
            self.assertEqual(self.code_fields(questions_doc(**{key: sentence})), [["Q1", "closed." + key]])
        q = questions_doc()
        q["questions"][0]["text"] = LINK
        q["questions"][0]["closed"]["source"] = "request.md#answer"
        self.assertEqual(self.code_fields(q), [["Q1", "text"]])

    def test_a_scope_or_review_is_not_exempt_at_question_paths(self):
        doc = scope_doc()
        doc["questions"] = questions_doc()["questions"]
        self.assertEqual(self.code_fields(doc), [["Q1", "closed.source"]])

    def test_link_with_other_text_or_a_malformed_link_is_flagged(self):
        for source in (LINK + " (see thread)", "see " + LINK, LINK + "\n", " " + LINK,
                       LINK + "/extra", LINK.replace("https", "http"),
                       LINK.replace("issuecomment-4400000123", "issuecomment-4400000123x"),
                       LINK.replace("issuecomment-", "commit-"),
                       LINK.replace("/pull/12", "/pull/0"),
                       LINK.replace("github.com", "example.com"),
                       LINK + " " + REVIEW_LINK):
            with self.subTest(source=source[-30:]):
                for fields in (self.code_fields(self.with_decided(scope_doc, "assumptions", source)),
                               self.code_fields(questions_doc(source=source))):
                    self.assertTrue(fields and all(f[1].endswith(".source") for f in fields), fields)

    def test_a_long_pull_number_alone_is_not_exempt_elsewhere(self):
        # The exemption is the whole link at a listed path. A bare digit run next to it stays flagged.
        doc = scope_doc(assumptions=[item("A1", "Use wards", decided=dict(DECIDED, at="20261001"))])
        self.assertEqual(self.code_fields(doc), [["A1", "decided.at"]])

    def test_recurring_decisions_asset_links_are_outside_the_four_paths(self):
        # The bundled list is not linted. A house default reaches a scope through assumptions[n].decided.source.
        asset = json.loads((REPO / "skills/data-request-setup/assets/recurring-decisions.json").read_text())
        found = []
        def walk(value, path=()):
            if isinstance(value, str):
                if re.search(r"issuecomment-[0-9]{8,10}", value):
                    found.append(path)
            elif isinstance(value, dict):
                for k, v in value.items():
                    walk(v, (*path, k))
            elif isinstance(value, list):
                for i, v in enumerate(value):
                    walk(v, (*path, i))
        walk(asset)
        self.assertTrue(found)
        for path in found:
            self.assertNotIn(path[0], ("assumptions", "limitations", "questions"))
            self.assertNotIn(path[-2:], (("closed", "source"),))


class CommentLinkPublish(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Project(self.tmp.name)
        self.p.sql("q.sql", SQL_V1)
        (self.p.root / ".gitignore").write_text("*.draft.json\n")
        self.p.commit()
        self.fp = json.loads(run(["fingerprint", "q.sql"], self.p.root).stdout)
        self.d = self.p.review_dir("q")

    def publish(self, kind, doc):
        draft = self.p.root / (kind + ".draft.json")
        draft.write_text(json.dumps(doc))
        return run(["publish", "q", kind, str(draft)], self.p.root)

    def test_scope_and_review_with_a_link_in_decided_source_publish_without_code_value_refusal(self):
        scope = scope_doc("q", **self.fp, open_questions=[],
                          assumptions=[item("A1", "Only completed stays", decided=dict(DECIDED))],
                          limitations=[item("L1", "Excludes transfers", decided=dict(DECIDED, source=REVIEW_LINK))])
        r = self.publish("scope", scope)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("code-value", r.stdout + r.stderr)
        review = review_doc("q", **self.fp, open_questions=[],
                            assumptions=[item("A1", "Discharge date is set", decided=dict(DECIDED))])
        r = self.publish("review", review)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("code-value", r.stdout + r.stderr)

    def test_the_same_link_in_rationale_still_refuses_publish(self):
        scope = scope_doc("q", **self.fp, open_questions=[],
                          assumptions=[item("A1", "Only completed stays", rationale=LINK)])
        r = self.publish("scope", scope)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("A1\trationale", r.stdout)

    def test_a_closure_with_a_link_publishes_once_and_lints_clean(self):
        self.p.write_json("q", "scope.json", scope_doc("q", **self.fp, open_questions=["Which wards?"]))
        self.assertEqual(run(["migrate-questions", "q"], self.p.root).returncode, 0)
        store = self.d / "questions.json"
        doc = json.loads(store.read_text())
        doc["questions"][0].update(status="closed", closed=dict(CLOSED), decided=dict(DECIDED))
        draft = self.p.root / "questions.draft.json"
        draft.write_text(json.dumps(doc))
        r = run(["publish-questions", "q", str(draft)], self.p.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = run(["lint", str(store)], self.p.root)
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        r = run(["lint", "--ste", str(store)], self.p.root)
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        # The history rule: a published closure cannot change its source later.
        later = copy.deepcopy(doc)
        later["questions"][0]["closed"]["source"] = REVIEW_LINK
        draft.write_text(json.dumps(later))
        self.assertEqual(run(["publish-questions", "q", str(draft)], self.p.root).returncode, 4)


class CommentLinkProse(unittest.TestCase):
    def read(self, rel):
        return " ".join((REPO / rel).read_text().split())

    def test_questions_reference_says_to_record_the_link_as_the_source(self):
        text = self.read("skills/data-request-setup/references/questions.rst")
        self.assertIn("closed.source", text)
        self.assertIn("exactly as GitHub gives it", text)
        self.assertIn("cannot change", text)

    def test_bootstrap_and_analyse_say_to_record_the_comment_link_once(self):
        for rel in ("skills/data-request-bootstrap/SKILL.md", "skills/data-request-analyse/SKILL.md"):
            with self.subTest(rel=rel):
                text = self.read(rel)
                self.assertIn("exactly as GitHub gives it", text)


if __name__ == "__main__":
    unittest.main()
