"""Output coverage before the hand-off (issue #568).

`release.sh outputs --runbook FILE --dictionary FILE --uat FILE` reads every `-- @extract:` marker
in the reviewed SQL of the project and the outputs table of each of the three documents. Every
marked output must appear in each document with its delivery kind (sheet, file or internal). A
missing document, an omitted output, an extra output or a changed delivery kind stops the hand-off
with exit 13 and names the output and the document. A generated shell (a table with no real row)
does not prove coverage.

Fixtures are synthetic. The subprocess runner strips GIT_* and SQLREVIEW_* variables.
"""

import json
import shutil
import unittest
import tempfile
from pathlib import Path

from test_data_request_release import RELEASE, REPO, SLUG, SQL_PATH, Project, git, run

SQL = ("-- @extract: cohort\nSELECT p.person_id FROM omop.person p;\nGO\n"
       "-- @extract: events file\nSELECT e.person_id FROM omop.visit e;\nGO\n"
       "-- @extract: audit internal\nSELECT 1 AS n;\n")
SECOND_SLUG = "sql__v1__second"
SECOND_PATH = "sql/v1/second.sql"
SECOND_SQL = "-- @extract: linked_extract\nSELECT 2 AS n;\n"

ROWS = [("cohort", "sheet"), ("events", "file"), ("audit", "internal")]
DOCS = {"runbook": "docs/runbook.md", "dictionary": "docs/data-dictionary.md", "uat": "specs/uat-checklist.md"}


def table(rows, header=("Output", "Delivery", "Notes")):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for name, kind in rows:
        lines.append(f"| `{name}` | {kind} | synthetic |")
    return "\n".join(lines) + "\n"


def doc(title, rows, **kw):
    return f"# {title}\n\nSome prose.\n\n## Outputs\n\n{table(rows, **kw)}\nMore prose.\n"


SKILLS = {
    "handoff": "skills/data-request-triage/references/handoff.rst",
    "analyse": "skills/data-request-analyse/SKILL.md",
    "draft": "skills/data-request-draft/SKILL.md",
    "bootstrap": "skills/data-request-bootstrap/SKILL.md",
    "fix": "skills/data-request-fix/SKILL.md",
}


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class Coverage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Project(self.tmp.name)
        self.p.write(SQL_PATH, SQL)
        self.p.commit("marked sql")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(SQL)
        self.write_docs(ROWS)
        self.p.commit("review and documents")

    def write_docs(self, rows, only=None):
        for role, path in DOCS.items():
            if only is None or role == only:
                self.p.write(path, doc(role, rows))

    def outputs(self, *extra, docs=None):
        args = ["outputs"]
        for role, path in (docs or DOCS).items():
            args += [f"--{role}", path]
        return run(RELEASE, [*args, *extra], self.p.root)

    def stop(self, r, *needles):
        self.assertEqual(r.returncode, 13, (r.stdout, r.stderr))
        self.assertIn("coverage stop:", r.stderr)
        for needle in needles:
            self.assertIn(needle, r.stderr)
        self.assertEqual(json.loads(r.stdout)["status"], "stop")

    def test_full_coverage_passes(self):
        r = self.outputs()
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["status"], "covered")
        self.assertEqual(sorted((o["name"], o["delivery"]) for o in out["outputs"]), sorted(ROWS))
        self.assertEqual({o["name"]: o["slugs"] for o in out["outputs"]}["cohort"], [SLUG])
        self.assertEqual(out["problems"], [])
        self.assertNotIn("coverage stop", r.stderr)

    def test_missing_document_stops(self):
        (self.p.root / DOCS["dictionary"]).unlink()
        self.stop(self.outputs(), "data dictionary", DOCS["dictionary"], "does not exist")

    def test_omitted_output_stops_and_names_it(self):
        self.write_docs([("cohort", "sheet"), ("audit", "internal")], only="uat")
        r = self.outputs()
        self.stop(r, "UAT checklist", DOCS["uat"], "omits output events (file)")
        self.assertNotIn("runbook", r.stderr.split("coverage stop:")[1].split("\n")[0].lower().replace(
            "uat checklist", ""))

    def test_extra_output_stops(self):
        self.write_docs(ROWS + [("old_output", "sheet")], only="runbook")
        self.stop(self.outputs(), "runbook", "lists output old_output, which no reviewed SQL marks")

    def test_changed_delivery_kind_stops(self):
        self.write_docs([("cohort", "sheet"), ("events", "sheet"), ("audit", "internal")], only="dictionary")
        self.stop(self.outputs(), "data dictionary", "gives output events the delivery sheet",
                  "the reviewed SQL marks it file")

    def test_marker_delivery_change_stops_until_the_documents_follow(self):
        sql = SQL.replace("@extract: audit internal", "@extract: audit file")
        self.p.write(SQL_PATH, sql)
        self.p.commit("deliver the audit")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(sql)
        self.p.commit("re-review")
        r = self.outputs()
        self.stop(r, "runbook", "gives output audit the delivery internal", "marks it file")
        self.write_docs([("cohort", "sheet"), ("events", "file"), ("audit", "file")])
        self.assertEqual(self.outputs().returncode, 0)

    def test_generated_shell_does_not_prove_coverage(self):
        self.p.write(DOCS["uat"], "# UAT\n\n" + table([("<output>", "<sheet|file|internal>")]))
        self.stop(self.outputs(), "UAT checklist", "omits output cohort (sheet)")

    def test_a_document_without_an_outputs_table_stops(self):
        self.p.write(DOCS["runbook"], "# Runbook\n\nThe outputs are cohort, events and audit.\n")
        self.stop(self.outputs(), "runbook", "has no outputs table")

    def test_an_unknown_delivery_word_stops(self):
        self.write_docs([("cohort", "sheet"), ("events", "TBD"), ("audit", "internal")], only="uat")
        self.stop(self.outputs(), "UAT checklist", "output events", "not sheet, file or internal")

    def test_conflicting_rows_in_one_document_stop(self):
        self.p.write(DOCS["runbook"], doc("runbook", ROWS) + "\n" + table([("events", "sheet")]))
        self.stop(self.outputs(), "runbook", "output events", "more than one delivery")

    def test_header_variants_and_two_tables_are_read(self):
        text = ("# Dictionary\n\n" + table(ROWS[:1], header=("Output name", "Delivery kind", "Notes"))
                + "\n" + table(ROWS[1:], header=("Notes", "output", "delivery"))).replace(
            "| `events` | file | synthetic |", "| synthetic | `events` | File |").replace(
            "| `audit` | internal | synthetic |", "| synthetic | audit | internal |")
        self.p.write(DOCS["dictionary"], text)
        r = self.outputs()
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))

    def test_markers_inside_comments_and_strings_are_not_outputs(self):
        sql = SQL + "GO\n/* -- @extract: commented\n*/\nSELECT '\n-- @extract: quoted\n' AS s;\n"
        self.p.write(SQL_PATH, sql)
        self.p.commit("comments")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(sql)
        self.p.commit("re-review")
        r = self.outputs()
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))

    def test_a_bad_marker_flag_is_an_error(self):
        sql = SQL.replace("@extract: events file", "@extract: events csv")
        self.p.write(SQL_PATH, sql)
        self.p.commit("typo")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(sql)
        self.p.commit("re-review")
        r = self.outputs()
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("marker", r.stderr)

    def test_every_review_is_read(self):
        self.p.write(SECOND_PATH, SECOND_SQL)
        self.p.commit("second sql")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(SECOND_SQL, slug=SECOND_SLUG, sql_path=SECOND_PATH)
        self.p.commit("second review")
        self.stop(self.outputs(), "omits output linked_extract (sheet)")

    def test_a_review_that_is_not_current_stops(self):
        self.p.write(SQL_PATH, SQL + "-- @extract: late\nSELECT 3;\n")
        self.p.commit("unreviewed change")
        self.stop(self.outputs(), SLUG, "not the reviewed SQL")

    def test_the_same_output_with_two_kinds_in_two_sql_files_stops(self):
        other = "-- @extract: cohort file\nSELECT 2 AS n;\n"
        self.p.write(SECOND_PATH, other)
        self.p.commit("second sql")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(other, slug=SECOND_SLUG, sql_path=SECOND_PATH)
        self.p.commit("second review")
        self.stop(self.outputs(), "output cohort", "more than one delivery")

    def test_no_marked_output_is_a_note_not_a_pass_of_nothing(self):
        sql = "SELECT 1 AS n;\n"
        self.p.write(SQL_PATH, sql)
        self.p.commit("unmarked")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(sql)
        self.p.commit("re-review")
        self.write_docs([])
        r = self.outputs()
        self.assertEqual(r.returncode, 13, (r.stdout, r.stderr))
        self.assertIn("no -- @extract: marker", r.stderr)

    def test_all_three_documents_are_required_arguments(self):
        r = self.outputs(docs={"runbook": DOCS["runbook"], "uat": DOCS["uat"]})
        self.assertEqual(r.returncode, 1, (r.stdout, r.stderr))

    def test_a_document_under_data_is_refused(self):
        self.p.write("data/00_raw/notes.md", doc("raw", ROWS))
        r = self.outputs(docs={**DOCS, "uat": "data/00_raw/notes.md"})
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("refused", r.stderr)
        self.assertNotIn("synthetic", r.stdout + r.stderr)

    def test_help_documents_the_command(self):
        r = run(RELEASE, ["--help"], self.p.root)
        self.assertIn("outputs --runbook FILE --dictionary FILE --uat FILE", r.stdout)
        self.assertIn("13", r.stdout)


class Guidance(unittest.TestCase):
    def text(self, key):
        return " ".join((REPO / SKILLS[key]).read_text().split())

    def test_handoff_runs_the_check_and_stops(self):
        t = self.text("handoff")
        self.assertIn('release.sh" outputs --runbook', t)
        self.assertIn("An exit 13", t)
        self.assertIn("A generated shell", t)

    def test_analyse_runs_the_check(self):
        self.assertIn('release.sh" outputs --runbook', self.text("analyse"))

    def test_draft_bootstrap_and_fix_name_the_documents(self):
        for key in ("draft", "bootstrap", "fix"):
            with self.subTest(skill=key):
                t = self.text(key)
                self.assertIn("data dictionary", t)
                self.assertIn("UAT checklist", t)
                self.assertIn("delivery kind", t)


if __name__ == "__main__":
    unittest.main()
