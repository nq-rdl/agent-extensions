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
import os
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

    def second_review(self, sql):
        self.p.write(SECOND_PATH, sql)
        self.p.commit("second sql")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(sql, slug=SECOND_SLUG, sql_path=SECOND_PATH)
        self.p.commit("second review")

    def test_an_unmarked_review_stops_when_other_reviews_have_markers(self):
        self.second_review("SELECT 2 AS n;\n")
        r = self.outputs()
        self.stop(r, f"review {SECOND_SLUG}: its SQL has no -- @extract: marker, so its outputs cannot be checked")
        self.assertNotIn(f"review {SLUG}:", r.stderr)

    def test_the_json_lists_each_review_that_was_read(self):
        self.second_review(SECOND_SQL)
        self.write_docs(ROWS + [("linked_extract", "sheet")])
        self.p.commit("documents")
        out = json.loads(self.outputs().stdout)
        self.assertEqual(sorted((x["slug"], x["outputs"]) for x in out["reviews"]),
                         sorted([(SLUG, 3), (SECOND_SLUG, 1)]))
        out = json.loads(self.outputs("--slug", SLUG).stdout)
        self.assertEqual(out["reviews"], [{"slug": SLUG, "outputs": 3}])

    def test_a_slug_is_never_expanded_as_a_glob(self):
        (self.p.root / "zz-bait").write_text("x")
        r = self.outputs("--slug", "*")
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        for bait in ("zz-bait", "docs", "specs"):
            self.assertNotIn(bait, r.stderr)

    def test_a_utf8_bom_on_a_document_is_ignored(self):
        text = table(ROWS).encode()
        for role, path in DOCS.items():
            (self.p.root / path).write_bytes(b"\xef\xbb\xbf" + text)
        r = self.outputs()
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))

    def test_a_utf8_bom_is_ignored_in_every_awk_and_locale(self):
        # gawk in a UTF-8 locale counts characters, so substr(s, 4) cut two real characters after the BOM.
        text = table(ROWS).encode()
        for role, path in DOCS.items():
            (self.p.root / path).write_bytes(b"\xef\xbb\xbf" + text)
        shims = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, shims, ignore_errors=True)
        args = []
        for role, path in DOCS.items():
            args += [f"--{role}", path]
        ran = 0
        for name in ("mawk", "gawk", "original-awk"):
            real = shutil.which(name)
            if not real:
                continue
            shim = shims / name
            shim.mkdir()
            (shim / "awk").symlink_to(real)
            for locale in ("C", "C.UTF-8"):
                with self.subTest(awk=name, locale=locale):
                    path = f"{shim}{os.pathsep}{os.environ['PATH']}"
                    r = run(RELEASE, ["outputs", *args], self.p.root, env={"PATH": path, "LC_ALL": locale})
                    self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
                    ran += 1
        if not ran:
            self.skipTest("no mawk, gawk or original-awk on PATH")

    def test_a_review_problem_does_not_add_extra_output_noise(self):
        self.p.write(SQL_PATH, SQL + "-- @extract: late\nSELECT 3;\n")
        self.p.commit("unreviewed change")
        r = self.outputs()
        self.stop(r, "not the reviewed SQL")
        self.assertNotIn("which no reviewed SQL marks", r.stderr)
        (self.p.root / DOCS["uat"]).unlink()
        self.stop(self.outputs(), "UAT checklist", "does not exist", "not the reviewed SQL")

    def test_a_marker_with_trailing_text_is_an_error(self):
        sql = SQL.replace("@extract: events file", "@extract: events file -- note")
        self.p.write(SQL_PATH, sql)
        self.p.commit("trailing text")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(sql)
        self.p.commit("re-review")
        r = self.outputs()
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("marker", r.stderr)

    def test_guidance_says_slug_names_every_handed_off_review(self):
        for key in ("handoff", "analyse", "draft", "fix"):
            with self.subTest(skill=key):
                t = self.text_of(key)
                self.assertIn("Pass `--slug` for every handed-off review", t.replace("``", "`"))
                self.assertIn("`reviews` list", t.replace("``", "`"))

    def text_of(self, key):
        return " ".join((REPO / SKILLS[key]).read_text().split())

    def test_all_three_documents_are_required_arguments(self):
        r = self.outputs(docs={"runbook": DOCS["runbook"], "uat": DOCS["uat"]})
        self.assertEqual(r.returncode, 1, (r.stdout, r.stderr))

    def test_a_document_under_data_is_refused(self):
        self.p.write("data/00_raw/notes.md", doc("raw", ROWS))
        r = self.outputs(docs={**DOCS, "uat": "data/00_raw/notes.md"})
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("refused", r.stderr)
        self.assertNotIn("synthetic", r.stdout + r.stderr)

    # --- review fixes (#611) ------------------------------------------------------------

    def reviewed(self, data, slug=SLUG, path=SQL_PATH):
        """Write SQL bytes, then record a review whose digest matches those bytes."""
        import hashlib
        self.p.write(path, "")
        (self.p.root / path).write_bytes(data)
        self.p.review("x", slug=slug, sql_path=path)
        rj = self.p.root / ".sqlreview/reviews" / slug / "review.json"
        doc_ = json.loads(rj.read_text())
        doc_["sql_sha256"] = hashlib.sha256(data).hexdigest()
        rj.write_text(json.dumps(doc_))

    def test_a_utf8_bom_on_line_one_is_ignored(self):
        self.reviewed(b"\xef\xbb\xbf" + SQL.encode())
        r = self.outputs()
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))

    def test_utf16_sql_is_an_error(self):
        self.reviewed(SQL.encode("utf-16"))
        r = self.outputs()
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("UTF-8", r.stderr)
        self.assertIn(SLUG, r.stderr)

    def test_crlf_is_still_read(self):
        self.reviewed(SQL.replace("\n", "\r\n").encode())
        self.assertEqual(self.outputs().returncode, 0)

    def test_line_breaks_awk_does_not_split_are_refused(self):
        breaks = {"lone CR": b"\r", "VT": b"\x0b", "FF": b"\x0c", "FS": b"\x1c", "GS": b"\x1d",
                  "RS": b"\x1e", "NEL": b"\xc2\x85", "LS": b"\xe2\x80\xa8", "PS": b"\xe2\x80\xa9"}
        for name, b in breaks.items():
            with self.subTest(brk=name):
                self.reviewed(SQL.encode() + b"SELECT 1;" + b + b"-- @extract: hidden\nSELECT 2;\n")
                r = self.outputs()
                self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
                self.assertIn(SLUG, r.stderr)
                self.assertIn("line break", r.stderr)

    def review_dir(self, slug, **files):
        d = self.p.root / ".sqlreview/reviews" / slug
        d.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (d / name).write_text(text)
        return d

    def test_a_review_with_a_bad_sql_path_is_a_coverage_problem(self):
        cases = {"nopath": {}, "numpath": {"sql_path": 5}, "emptypath": {"sql_path": ""}}
        for slug, body in cases.items():
            with self.subTest(slug=slug):
                self.review_dir(slug, **{"review.json": json.dumps(body)})
                self.stop(self.outputs(), f"review {slug}:")
                shutil.rmtree(self.p.root / ".sqlreview/reviews" / slug)

    def test_a_symlinked_review_json_is_a_coverage_problem(self):
        d = self.review_dir("linked")
        (d / "review.json").symlink_to(self.p.root / ".sqlreview/reviews" / SLUG / "review.json")
        self.stop(self.outputs(), "review linked:")

    def test_a_scope_only_directory_is_skipped(self):
        self.review_dir("scoped", **{"scope.json": "{}"})
        self.assertEqual(self.outputs().returncode, 0)

    def test_fenced_code_is_not_read(self):
        extra = "```\n" + table([("ghost", "sheet")]) + "```\n~~~\n" + table([("ghost2", "file")]) + "~~~\n"
        self.p.write(DOCS["runbook"], doc("runbook", ROWS) + "\n" + extra)
        self.assertEqual(self.outputs().returncode, 0)
        self.p.write(DOCS["runbook"], "# R\n\n   ```\n" + table(ROWS) + "   ```\n")
        self.stop(self.outputs(), "runbook", "has no outputs table")

    def test_html_comments_are_not_read(self):
        extra = "<!--\n" + table([("ghost", "sheet")]) + "-->\n<!-- " + "one line -->\n"
        self.p.write(DOCS["runbook"], doc("runbook", ROWS) + "\n" + extra)
        self.assertEqual(self.outputs().returncode, 0)
        self.p.write(DOCS["runbook"], "# R\n\n<!--\n" + table(ROWS) + "-->\n")
        self.stop(self.outputs(), "runbook", "has no outputs table")

    def test_an_indented_code_table_is_not_read(self):
        indented = "".join("    " + line + "\n" for line in table(ROWS).splitlines())
        self.p.write(DOCS["runbook"], "# R\n\n" + indented)
        self.stop(self.outputs(), "runbook", "has no outputs table")

    def test_an_escaped_pipe_is_a_literal_pipe(self):
        text = ("# R\n\n| Notes | Output | Delivery |\n|---|---|---|\n| a \\| b | cohort | sheet |\n"
                "| c | events | file |\n| d | audit | internal |\n")
        self.p.write(DOCS["runbook"], text)
        r = self.outputs()
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))

    def test_no_sed_reads_a_backslash_t(self):
        body = RELEASE.read_text().split("cmd_outputs() {")[1].split("\ncmd=")[0]
        self.assertNotIn("sed -n 's/^bad\\t", body)
        self.assertNotIn('sed -n "s/^ok\\t', body)

    def test_the_temporary_directory_is_removed_on_an_error(self):
        self.reviewed(SQL.encode())
        rj = self.p.root / ".sqlreview/reviews" / SLUG / "review.json"
        rj.write_text(rj.read_text().replace(SQL_PATH, "sql/../x.sql"))
        tmpdir = Path(self.tmp.name) / "tmpdir"
        tmpdir.mkdir()
        r = run(RELEASE, ["outputs", *[a for k, v in DOCS.items() for a in (f"--{k}", v)]], self.p.root,
                env={"TMPDIR": str(tmpdir)})
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertEqual(list(tmpdir.iterdir()), [])

    def test_slug_limits_the_check_to_the_handed_off_reviews(self):
        self.p.write(SECOND_PATH, SECOND_SQL)
        self.p.commit("second sql")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(SECOND_SQL, slug=SECOND_SLUG, sql_path=SECOND_PATH)
        self.p.commit("second review")
        self.stop(self.outputs(), "linked_extract")
        r = self.outputs("--slug", SLUG)
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        r = self.outputs("--slug", SLUG, "--slug", SECOND_SLUG)
        self.assertEqual(r.returncode, 13, (r.stdout, r.stderr))

    def test_an_unknown_slug_is_an_error(self):
        r = self.outputs("--slug", "nosuch")
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        r = self.outputs("--slug", "bad slug!")
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))

    def test_json_delivery_is_never_raw_document_text(self):
        self.write_docs([("cohort", "sheet"), ("events", "SECRET-word"), ("audit", "internal")], only="uat")
        r = self.outputs()
        self.assertEqual(r.returncode, 13)
        self.assertNotIn("SECRET", r.stdout)
        uat = [d for d in json.loads(r.stdout)["documents"] if d["role"] == "uat"][0]
        self.assertIn("invalid", [o["delivery"] for o in uat["outputs"]])
        self.assertTrue(all(o["delivery"] in ("sheet", "file", "internal", "invalid") for o in uat["outputs"]))

    def test_help_documents_the_reading_rules(self):
        t = " ".join(run(RELEASE, ["--help"], self.p.root).stdout.split())
        self.assertIn("--slug SLUG", t)
        self.assertIn("exactly sheet, file or internal", t)
        self.assertIn("case-sensitive", t)

    def test_help_documents_the_command(self):
        r = run(RELEASE, ["--help"], self.p.root)
        self.assertIn("outputs --runbook FILE --dictionary FILE --uat FILE", r.stdout)
        self.assertIn("13", r.stdout)

    # --- review fixes (second pass) -----------------------------------------------------

    def test_an_unlisted_output_in_a_review_dir_with_a_space_is_not_skipped(self):
        d = self.p.root / ".sqlreview/reviews/my review"
        d.mkdir(parents=True)
        other = "-- @extract: hidden_extract\nSELECT 2 AS n;\n"
        self.p.write(SECOND_PATH, other)
        self.p.commit("second sql")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(other, slug=SECOND_SLUG, sql_path=SECOND_PATH)
        shutil.move(str(self.p.root / ".sqlreview/reviews" / SECOND_SLUG), str(d.parent / "tmp-move"))
        shutil.rmtree(d)
        shutil.move(str(d.parent / "tmp-move"), str(d))
        self.p.commit("odd review dir")
        r = self.outputs()
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("unsafe", r.stderr)

    def test_a_dot_named_review_dir_is_read(self):
        d = self.review_dir(".hid", **{"review.json": json.dumps({"sql_path": ""})})
        self.stop(self.outputs(), "review .hid:")

    def test_rows_in_html_blocks_do_not_count(self):
        extra = "<div hidden>\n" + table([("ghost", "sheet")]) + "</div>\n"
        self.p.write(DOCS["runbook"], doc("runbook", ROWS) + "\n" + extra)
        self.assertEqual(self.outputs().returncode, 0)
        self.p.write(DOCS["runbook"], "# R\n\n<div hidden>\n" + table(ROWS))
        self.stop(self.outputs(), "runbook", "has no outputs table")
        self.p.write(DOCS["runbook"], "# R\n\n<pre>\n\n" + table(ROWS) + "\n</pre>\n")
        self.stop(self.outputs(), "runbook", "has no outputs table")

    def test_a_delivery_cell_is_read_without_punctuation_or_emphasis(self):
        rows = [("cohort", "Sheet."), ("events", "File."), ("audit", "*internal*")]
        self.write_docs(rows, only="runbook")
        r = self.outputs()
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.write_docs([("cohort", "**sheet**"), ("events", "__file__"), ("audit", "(internal)")], only="uat")
        self.assertEqual(self.outputs().returncode, 0)

    def test_help_says_the_table_needs_a_leading_pipe_and_headers(self):
        t = " ".join(run(RELEASE, ["--help"], self.p.root).stdout.split())
        self.assertIn("leading pipe", t)
        self.assertIn("Output and Delivery", t)

    # --- review fixes (third pass) ------------------------------------------------------

    def test_a_review_dir_with_a_newline_in_its_name_is_refused(self):
        other = "-- @extract: hidden_extract\nSELECT 2 AS n;\n"
        self.p.write(SECOND_PATH, other)
        self.p.commit("second sql")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(other, slug=SECOND_SLUG, sql_path=SECOND_PATH)
        base = self.p.root / ".sqlreview/reviews"
        shutil.move(str(base / SECOND_SLUG), str(base / "x\ny"))
        self.p.commit("odd review dir")
        r = self.outputs()
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertNotIn("x\ny", r.stderr)

    def _html_then_rows(self, first, kind="sheet"):
        body = doc("runbook", ROWS) + "\n" + first + "\n" + table([("ghost", kind)])
        self.p.write(DOCS["runbook"], body)

    def test_inline_html_and_autolinks_do_not_hide_later_tables(self):
        for first in ("<b>x</b>", "<br>", "</span>x", "<https://example.invalid>"):
            with self.subTest(first=first):
                self._html_then_rows(first)
                self.stop(self.outputs(), "ghost", "runbook")
                self._html_then_rows(first, kind="file")
                self.stop(self.outputs(), "ghost", "runbook")

    def test_block_level_html_still_hides_rows_to_the_blank_line(self):
        for first in ("<div>", "</section>", "<TABLE>", "<h2>"):
            with self.subTest(first=first):
                self.p.write(DOCS["runbook"], doc("runbook", ROWS) + "\n" + first + "\n" + table([("ghost", "sheet")]))
                self.assertEqual(self.outputs().returncode, 0)

    def test_a_delivery_cell_must_be_exactly_one_kind(self):
        cases = [("events", "file/sheet"), ("events", "file, sheet"), ("events", "file sheet"),
                 ("audit", "internal-only"), ("cohort", "sheet (was file)")]
        for name, cell in cases:
            with self.subTest(cell=cell):
                rows = [(n, cell if n == name else k) for n, k in ROWS]
                self.write_docs(rows, only="runbook")
                self.stop(self.outputs(), name, "runbook")
        self.write_docs([("cohort", "**sheet**"), ("events", "File."), ("audit", "(internal)")], only="runbook")
        self.assertEqual(self.outputs().returncode, 0)
        self.write_docs([("cohort", "_sheet_"), ("events", "(file)"), ("audit", "*internal*")], only="runbook")
        self.assertEqual(self.outputs().returncode, 0)

    def test_emphasis_around_the_output_name_is_ignored(self):
        for fmt in ("*{}*", "_{}_", "**{}**", "__{}__", "`{}`", "*`{}`*"):
            with self.subTest(fmt=fmt):
                lines = "\n".join(f"| {fmt.format(n)} | {k} | x |" for n, k in ROWS)
                self.p.write(DOCS["runbook"], "# R\n\n| Output | Delivery | Notes |\n|---|---|---|\n" + lines + "\n")
                r = self.outputs()
                self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))

    def test_a_code_span_keeps_the_underscores_of_a_marker_name(self):
        sql = SQL.replace("-- @extract: audit internal", "-- @extract: _audit_ internal")
        self.p.write(SQL_PATH, sql)
        self.p.commit("underscore marker")
        self.p.review_commit = git(self.p.root, "rev-parse", "HEAD")
        self.p.review(sql)
        self.write_docs([("cohort", "sheet"), ("events", "file"), ("_audit_", "internal")])
        self.p.commit("documents")
        r = self.outputs()
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.p.write(DOCS["uat"], "# U\n\n| Output | Delivery |\n|---|---|\n| `cohort` | sheet |\n"
                     "| `events` | file |\n| `audit` | internal |\n")
        self.stop(self.outputs(), "_audit_")

    def test_help_says_slug_narrows_the_check(self):
        t = " ".join(run(RELEASE, ["--help"], self.p.root).stdout.split())
        self.assertIn("reads only the named reviews", t)

    def test_a_malformed_review_json_is_exit_two_and_the_header_says_so(self):
        (self.p.root / ".sqlreview/reviews" / SLUG / "review.json").write_text("{trunc")
        r = self.outputs()
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("cannot read review", r.stderr)
        t = " ".join(RELEASE.read_text().split())
        self.assertIn("A malformed review.json is exit 2", t)
        self.assertNotIn("cannot be used is a coverage problem", t)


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

    def test_draft_and_bootstrap_require_a_marker_for_every_delivered_output(self):
        for key in ("draft", "bootstrap"):
            with self.subTest(skill=key):
                t = self.text(key)
                self.assertIn("every delivered output needs a `-- @extract:` marker", t)
                self.assertIn("single output", t)

    def test_every_skill_states_the_slug_rule_the_same_way(self):
        rule = ("Pass `--slug` for every handed-off review, as listed by `release.sh evidence`. "
                "Without `--slug`, the check reads every review in `.sqlreview/reviews/`.")
        for key in ("analyse", "draft", "fix"):
            with self.subTest(skill=key):
                self.assertIn(rule, self.text(key))
        self.assertIn(rule.replace("`", "``"), self.text("handoff"))

    def test_fix_treats_a_missing_document_as_a_stop(self):
        t = self.text("fix")
        self.assertNotIn("say so", t)
        self.assertIn("missing document is a coverage stop that blocks the hand-off", t)


if __name__ == "__main__":
    unittest.main()
