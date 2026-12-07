"""Supplied tables match released behaviour, and a reviewer checks them without reading a value (#516).

`sqlreview.sh supplied SQL` reads the SQL text only. For each `-- @supplied:` declaration it reports the
kind, whether the script creates, loads and joins the declared `#` table, and whether the DVC pointer and
the header-only template are tracked (existence only, never content). It flags an identifier literal and an
inline load of the supplied table by line number and rule, never by value. A `VALUES` list is listed for
review, because a recorded code list may use one. The command never opens a file under `data/00_raw/`.

The acceptance fixture `tests/fixtures/supplied-cohort/sample_cohort_request.sql` is SQL that released
query-builder v0.10.0 wrote for a synthetic supplied-cohort scope (`generate.py` beside it). It joins the
declared table and holds no literal identifier. All identifiers are synthetic.
"""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SQLREVIEW = REPO / "skills" / "data-request-setup" / "scripts" / "sqlreview.sh"
FIXTURES = REPO / "tests" / "fixtures" / "supplied-cohort"
COHORT_SQL = (FIXTURES / "sample_cohort_request.sql").read_text()
CODES_HEADER = (FIXTURES / "sample_codes_header.txt").read_text().strip()
SQL_PATH = "sql/v1/sample_cohort_request.sql"
POINTER = "outs:\n- md5: 00000000000000000000000000000000\n  size: 1\n  path: sample_cohort.csv\n"
LEAK = "ZZTEST-123456"


def clean_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SQLREVIEW_"))}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    return env


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True,
                          env=clean_env()).stdout.strip()


def reference_sql(header=CODES_HEADER):
    return "\n".join([
        header,
        'CREATE TABLE "#SampleCodes" ("code" VARCHAR(20) NOT NULL);',
        "GO",
        "-- @supplied-load: sample_codes",
        "DECLARE @g INT = (SELECT COUNT(*) FROM \"#SampleCodes\");",
        "GO",
        "-- @extract: events",
        'SELECT "e"."event_id" FROM "omop"."events" "e" JOIN "#SampleCodes" "c" ON "c"."code" = "e"."code";',
        "",
    ])


class Project:
    def __init__(self, tmp, sql=COHORT_SQL, pointer=True, template=True, sub=""):
        self.top = Path(tmp)
        self.root = self.top / sub if sub else self.top
        self.root.mkdir(parents=True, exist_ok=True)
        git(self.top, "init", "-q", "-b", "main")
        git(self.top, "config", "user.email", "t@example.org")
        git(self.top, "config", "user.name", "t")
        r = self.sqlreview("init", env={"SQLREVIEW_ROOT": str(self.root)})
        assert r.returncode == 0, r.stderr
        self.write(SQL_PATH, sql)
        if pointer:
            self.write("data/00_raw/sample_cohort.csv.dvc", POINTER)
            self.write("data/00_raw/sample_codes.csv.dvc", POINTER.replace("sample_cohort", "sample_codes"))
        if template:
            self.write("conf/base/supplied/sample_cohort.template.csv", "study_id,participant_urn\n")
            self.write("conf/base/supplied/sample_codes.template.csv", "code\n")
        git(self.top, "add", "-A")
        git(self.top, "commit", "-q", "-m", "request")
        # The supplied file itself is gitignored in a child. A FIFO here hangs any command that opens it.
        os.mkfifo(self.root / "data" / "00_raw" / "sample_cohort.csv") if pointer else None

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def sqlreview(self, *args, env=None):
        return subprocess.run(["bash", str(SQLREVIEW), *args], cwd=self.root, env={**clean_env(), **(env or {})},
                              capture_output=True, text=True, timeout=30)


class Base(unittest.TestCase):
    def project(self, **kw):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Project(tmp.name, **kw)

    def check(self, project, rc=0, path=SQL_PATH):
        r = project.sqlreview("supplied", path)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        self.assertNotIn(LEAK, r.stdout + r.stderr)
        return json.loads(r.stdout), r.stderr

    def rules(self, out):
        return {f["rule"] for f in out["findings"]}


class Acceptance(Base):
    def test_released_query_builder_sql_joins_the_declared_table_and_holds_no_literal(self):
        out, err = self.check(self.project())
        self.assertEqual(out["status"], "clean")
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["literals"], [])
        (d,) = out["declarations"]
        self.assertEqual((d["name"], d["kind"], d["table"]), ("sample_cohort", "cohort", "#SampleCohort"))
        self.assertEqual(d["key"], ["study_id"])
        for key in ("created", "loaded", "joined", "unmatched_batch", "dvc_pointer", "template"):
            with self.subTest(key=key):
                self.assertIs(d[key], True)
        self.assertIsNone(d["needs"])

    def test_the_fixture_was_written_by_released_query_builder(self):
        self.assertIn('-- @supplied: {"format": 1, "name": "sample_cohort"', COHORT_SQL)
        self.assertIn("-- @supplied-load: sample_cohort", COHORT_SQL)
        self.assertIn("-- @supplied-unmatched: sample_cohort", COHORT_SQL)
        self.assertIn('JOIN "#SampleCohort"', COHORT_SQL)
        self.assertNotRegex(COHORT_SQL, r"(?i)\bVALUES\s*\(")

    def test_never_opens_the_supplied_file(self):
        # The FIFO at data/00_raw/sample_cohort.csv would block an open() until the 30 s timeout.
        p = self.project()
        self.assertTrue((p.root / "data/00_raw/sample_cohort.csv").exists())
        self.check(p)


class Findings(Base):
    def test_a_missing_pointer_and_template_are_findings(self):
        out, err = self.check(self.project(pointer=False, template=False), rc=10)
        self.assertEqual(self.rules(out), {"no-dvc-pointer", "no-template"})
        self.assertIn("supplied finding:", err)

    def test_an_unloaded_or_unjoined_table_is_a_finding(self):
        sql = COHORT_SQL.replace("-- @supplied-load: sample_cohort", "-- a comment")
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("not-loaded", self.rules(out))
        sql = "\n".join(line for line in COHORT_SQL.splitlines()
                        if "FROM" not in line.upper() and "JOIN" not in line.upper()) + "\n"
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("not-joined", self.rules(out))

    def test_an_identifier_literal_is_flagged_by_line_never_by_value(self):
        sql = COHORT_SQL.replace("-- @extract: cohort",
                                 f"-- @extract: cohort\n-- people: '{LEAK}'\n"
                                 f"SELECT 1 WHERE \"participant_urn\" IN ('{LEAK}', 'ZZTEST-123457');\nGO")
        out, err = self.check(self.project(sql=sql), rc=10)
        self.assertEqual(self.rules(out), {"identifier-literal"})
        lines = sorted(f["line"] for f in out["findings"])
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(isinstance(n, int) for n in lines))

    def test_an_inline_load_of_the_supplied_table_is_a_finding(self):
        sql = COHORT_SQL.replace("-- @supplied-load: sample_cohort",
                                 "-- @supplied-load: sample_cohort\n"
                                 "INSERT INTO \"#SampleCohort\" (\"study_id\") VALUES ('A'), ('B');")
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("inline-load", self.rules(out))

    def test_a_code_list_values_is_listed_for_review_not_failed(self):
        sql = COHORT_SQL.replace("-- @extract: cohort",
                                 'INSERT INTO "#CodeSet" ("code") VALUES (\'A01\'), (\'B02\');\nGO\n-- @extract: cohort')
        out, _ = self.check(self.project(sql=sql))
        self.assertEqual(out["findings"], [])
        self.assertEqual([lit["rule"] for lit in out["literals"]], ["values-list"])

    def test_an_unreadable_header_is_a_finding(self):
        sql = COHORT_SQL.replace('-- @supplied: {"format": 1', '-- @supplied: {"format": 1,,', 1)
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("header-unreadable", self.rules(out))

    def test_no_declaration_still_flags_an_identifier_list(self):
        sql = f"-- @extract: x\nSELECT 1 FROM \"t\" WHERE \"study_id\" = '{LEAK}';\n"
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertEqual(out["declarations"], [])
        self.assertEqual(self.rules(out), {"identifier-literal"})


class Kinds(Base):
    def test_a_reference_kind_needs_the_supplied_kinds_guarantee(self):
        out, _ = self.check(self.project(sql=reference_sql()))
        (d,) = out["declarations"]
        self.assertEqual(d["kind"], "reference")
        self.assertEqual(d["format"], 2)
        self.assertIs(d["joined"], True)
        self.assertIs(d["unmatched_batch"], False)
        self.assertEqual(d["needs"], "supplied_kinds")
        self.assertEqual(out["findings"], [])

    def test_a_kind_in_the_wrong_format_is_a_finding(self):
        out, _ = self.check(self.project(sql=reference_sql(CODES_HEADER.replace('"format": 2', '"format": 1'))), rc=10)
        self.assertIn("kind-format", self.rules(out))


class Paths(Base):
    def test_a_path_under_data_is_refused(self):
        p = self.project()
        p.write("data/01_interim/x.sql", COHORT_SQL)
        r = p.sqlreview("supplied", "data/01_interim/x.sql")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(r.stdout, "")


def without_from_join(sql, keep_unmatched=False):
    """Drop every line with FROM or JOIN, optionally keeping the line after the unmatched marker."""
    out, prev = [], ""
    for line in sql.splitlines():
        keep = "FROM" not in line.upper() and "JOIN" not in line.upper()
        if keep_unmatched and prev.startswith("-- @supplied-unmatched:"):
            keep = True
        if keep:
            out.append(line)
        prev = line
    return "\n".join(out) + "\n"


class Statements(Base):
    def test_the_unmatched_batch_does_not_count_as_a_join(self):
        sql = without_from_join(COHORT_SQL, keep_unmatched=True)
        self.assertIn('FROM "#SampleCohort" WHERE NOT EXISTS', sql)
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("not-joined", self.rules(out))

    def test_another_step_that_reads_the_table_still_counts(self):
        sql = without_from_join(COHORT_SQL, keep_unmatched=True).replace(
            "-- @extract: cohort", '-- @extract: cohort\nSELECT 1 FROM "#SampleCohort";')
        out, _ = self.check(self.project(sql=sql))
        self.assertEqual(out["findings"], [])

    def test_a_commented_reference_is_not_a_join(self):
        sql = without_from_join(COHORT_SQL).replace(
            "-- @extract: cohort",
            '-- @extract: cohort\n-- FROM "#SampleCohort"\n/* JOIN "#SampleCohort"\n   ON 1 = 1 */')
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("not-joined", self.rules(out))

    def test_a_commented_create_is_not_a_create(self):
        sql = COHORT_SQL.replace('CREATE TABLE "#SampleCohort" (', '-- CREATE TABLE "#SampleCohort" (\nSELECT 1; /*', 1)
        sql = sql.replace('GO\nCREATE UNIQUE', '*/\nGO\nCREATE UNIQUE', 1)
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("not-created", self.rules(out))

    def test_a_commented_out_inline_load_is_not_a_finding(self):
        sql = COHORT_SQL.replace("-- @extract: cohort",
                                 "-- @extract: cohort\n-- INSERT INTO \"#SampleCohort\" VALUES ('A')\n"
                                 "/* INSERT INTO \"#SampleCohort\" VALUES ('B') */")
        out, _ = self.check(self.project(sql=sql))
        self.assertNotIn("inline-load", self.rules(out))

    def test_a_value_in_a_comment_is_still_an_identifier_literal(self):
        sql = COHORT_SQL.replace("-- @extract: cohort",
                                 f"-- @extract: cohort\n-- WHERE \"participant_urn\" = '{LEAK}'")
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertEqual(self.rules(out), {"identifier-literal"})

    def test_an_inline_load_across_lines_is_a_finding(self):
        sql = COHORT_SQL.replace("-- @extract: cohort",
                                 "-- @extract: cohort\nINSERT INTO \"#SampleCohort\" (\"study_id\")\n"
                                 "VALUES ('A');")
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("inline-load", self.rules(out))
        (f,) = [f for f in out["findings"] if f["rule"] == "inline-load"]
        self.assertIsInstance(f["line"], int)

    def test_a_statement_ended_by_a_semicolon_does_not_reach_a_later_values(self):
        sql = COHORT_SQL.replace("-- @extract: cohort",
                                 "-- @extract: cohort\nINSERT INTO \"#SampleCohort\" SELECT s.id FROM src s;\n"
                                 "INSERT INTO \"#Other\" VALUES ('A');")
        out, _ = self.check(self.project(sql=sql))
        self.assertNotIn("inline-load", self.rules(out))

    def test_the_load_block_ends_at_the_next_marker_without_a_go(self):
        sql = reference_sql().replace("GO\n-- @extract: events", "-- @extract: events")
        self.assertEqual(sql.count("\nGO\n"), 1)
        out, _ = self.check(self.project(sql=sql))
        (d,) = out["declarations"]
        self.assertIs(d["joined"], True)
        self.assertEqual(out["findings"], [])


class WholeStatements(Base):
    def base(self):
        return without_from_join(COHORT_SQL, keep_unmatched=True)

    def test_a_join_split_across_lines_is_a_join(self):
        sql = self.base().replace("-- @extract: cohort",
                                  '-- @extract: cohort\nSELECT x\nFROM\n    "#SampleCohort" c;')
        out, _ = self.check(self.project(sql=sql))
        self.assertNotIn("not-joined", self.rules(out))

    def test_a_comma_join_is_a_join(self):
        sql = self.base().replace("-- @extract: cohort",
                                  '-- @extract: cohort\nSELECT x\nFROM other o,\n  "#SampleCohort" c;')
        out, _ = self.check(self.project(sql=sql))
        self.assertNotIn("not-joined", self.rules(out))

    def test_a_values_list_in_a_later_statement_without_a_semicolon_is_not_an_inline_load(self):
        sql = self.base().replace("-- @extract: cohort",
                                  '-- @extract: cohort\nINSERT INTO "#SampleCohort" ("study_id")\nSELECT s.id FROM src s\n'
                                  'SELECT * FROM (VALUES (1),(2)) v(a)\nSELECT y FROM "#SampleCohort"')
        out, _ = self.check(self.project(sql=sql))
        self.assertNotIn("inline-load", self.rules(out))
        (d,) = out["declarations"]
        self.assertIs(d["joined"], True)

    def test_an_insert_select_continuation_stays_one_statement(self):
        sql = self.base().replace("-- @extract: cohort",
                                  '-- @extract: cohort\nINSERT INTO "#SampleCohort" ("study_id")\nSELECT 1\nUNION ALL\n'
                                  "SELECT 2\nVALUES ('A')")
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("inline-load", self.rules(out))

    def test_a_delete_from_the_table_is_not_a_join(self):
        sql = self.base().replace("-- @extract: cohort",
                                  '-- @extract: cohort\nDELETE FROM "#SampleCohort" WHERE "study_id" IS NULL;')
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("not-joined", self.rules(out))


class SpellingsAndSplits(Base):
    """Inline loads, CREATE before SELECT and one-line DROP then CREATE are read whatever the spelling (#516)."""

    EXT = "-- @extract: events\n"

    def codes(self, sql, rc=None):
        project = self.project(sql=sql, pointer=False, template=False)
        r = project.sqlreview("supplied", SQL_PATH)
        if rc is not None:
            self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        self.assertNotIn(LEAK, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        (d,) = out["declarations"]
        return out, d

    def test_every_spelling_of_an_inline_load_outside_the_load_block_is_found(self):
        spellings = {
            "no INTO": "INSERT \"#SampleCodes\" (code) VALUES ('ZZTEST-1');",
            "table on the next line": "INSERT INTO\n \"#SampleCodes\" (code) VALUES ('ZZTEST-1');",
            "dbo prefix": "INSERT INTO dbo.\"#SampleCodes\" (code) VALUES ('ZZTEST-1');",
            "bracket prefix": "INSERT INTO [dbo].[#SampleCodes] (code) VALUES ('ZZTEST-1');",
            "bare name": "INSERT INTO #SampleCodes (code) VALUES ('ZZTEST-1');",
            "constant select": "INSERT INTO \"#SampleCodes\" (code) SELECT 'ZZTEST-1' UNION ALL SELECT 'ZZTEST-2';",
            "number select": 'INSERT INTO "#SampleCodes" (code) SELECT 1;',
            "no semicolon": "INSERT INTO \"#SampleCodes\" (code)\nSELECT 'ZZTEST-1'\nUNION ALL\nSELECT 'ZZTEST-2'",
        }
        for name, stmt in spellings.items():
            with self.subTest(name):
                out, _ = self.codes(reference_sql().replace(self.EXT, self.EXT + stmt + "\n"))
                self.assertIn("inline-load", self.rules(out))

    def test_an_insert_from_a_table_or_into_another_table_is_not_an_inline_load(self):
        for stmt in ('INSERT INTO "#SampleCodes" (code) SELECT s.code FROM "omop"."src" s;',
                     "INSERT INTO \"#Other\" (code) VALUES ('ZZTEST-1');",
                     'INSERT INTO "#SampleCodes2" (code) VALUES (1);'):
            with self.subTest(stmt):
                out, _ = self.codes(reference_sql().replace(self.EXT, self.EXT + stmt + "\n"))
                self.assertNotIn("inline-load", self.rules(out))

    def test_a_select_after_a_create_table_column_list_is_a_new_statement(self):
        sql = reference_sql().replace(self.EXT, self.EXT + "CREATE TABLE #R (a int)\n")
        sql = sql.replace('SELECT "e"."event_id" FROM "omop"."events" "e" JOIN "#SampleCodes" "c" ON "c"."code" = "e"."code";',
                          'SELECT * FROM omop.p JOIN "#SampleCodes" ON 1=1')
        out, d = self.codes(sql)
        self.assertNotIn("not-joined", self.rules(out))
        self.assertIs(d["joined"], True)

    def test_a_create_table_as_select_stays_one_statement(self):
        sql = reference_sql().replace(self.EXT, self.EXT + 'CREATE TABLE #R AS\nSELECT * FROM "#SampleCodes";\n')
        out, d = self.codes(sql)
        self.assertIs(d["created"], True)

    def test_a_one_line_drop_then_create_is_a_create(self):
        sql = reference_sql().replace('CREATE TABLE "#SampleCodes"',
                                      'DROP TABLE IF EXISTS "#SampleCodes"; CREATE TABLE "#SampleCodes"')
        out, d = self.codes(sql)
        self.assertNotIn("not-created", self.rules(out))
        self.assertIs(d["created"], True)

    def test_a_quoted_create_is_not_a_create(self):
        sql = reference_sql().replace('CREATE TABLE "#SampleCodes"', "SELECT 'CREATE TABLE \"#SampleCodes\"' AS x; --")
        out, d = self.codes(sql)
        self.assertIs(d["created"], False)

    def test_a_large_script_with_many_declarations_is_checked_quickly(self):
        import time
        heads, bodies = [], []
        for n in range(20):
            heads.append(CODES_HEADER.replace("sample_codes", f"codes_{n}").replace("#SampleCodes", f"#Codes{n}"))
            bodies += [f'CREATE TABLE "#Codes{n}" ("code" VARCHAR(20) NOT NULL);', "GO",
                       f"-- @supplied-load: codes_{n}", f'DECLARE @g{n} INT = (SELECT COUNT(*) FROM "#Codes{n}");', "GO"]
        bodies.append("-- @extract: events")
        for i in range(1000):
            bodies += [f'SELECT "e"."id" FROM "omop"."t{i}" "e"', f'JOIN "#Codes{i % 20}" "c"',
                       '  ON "c"."code" = "e"."code"', f"WHERE e.n = {i}", f"AND e.m > {i};"]
        sql = "\n".join(heads + bodies) + "\n"
        self.assertGreater(sql.count("\n"), 5000)
        project = self.project(sql=sql, pointer=False, template=False)
        start = time.monotonic()
        r = project.sqlreview("supplied", SQL_PATH)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 20)
        self.assertNotIn(LEAK, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(len(out["declarations"]), 20)
        self.assertTrue(all(d["created"] and d["joined"] and d["loaded"] for d in out["declarations"]))


class UnmatchedBatch(Base):
    def test_a_cohort_without_an_unmatched_batch_is_a_finding(self):
        sql = COHORT_SQL.replace("-- @supplied-unmatched: sample_cohort", "-- note")
        out, err = self.check(self.project(sql=sql), rc=10)
        self.assertIn({"name": "sample_cohort", "rule": "no-unmatched-batch"}, out["findings"])
        self.assertIn("supplied finding: no-unmatched-batch sample_cohort", err)

    def test_a_handoff_without_an_unmatched_batch_is_a_finding(self):
        sql = reference_sql(CODES_HEADER.replace('"kind": "reference"', '"kind": "handoff"'))
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertEqual(self.rules(out), {"no-unmatched-batch"})

    def test_a_reference_needs_no_unmatched_batch(self):
        out, _ = self.check(self.project(sql=reference_sql()))
        self.assertNotIn("no-unmatched-batch", self.rules(out))


class ColumnRule(Base):
    def test_a_public_reference_column_is_not_an_identifier(self):
        sql = reference_sql() + "SELECT 1 FROM \"omop\".\"events\" WHERE \"code\" = 'E11';\n"
        out, _ = self.check(self.project(sql=sql))
        self.assertNotIn("identifier-literal", self.rules(out))

    def test_a_sensitive_reference_column_is_an_identifier(self):
        header = CODES_HEADER.replace('"sensitivity": "public"', '"sensitivity": "Health"')
        sql = reference_sql(header) + "SELECT 1 FROM \"omop\".\"events\" WHERE \"code\" = 'E11';\n"
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertEqual(self.rules(out), {"identifier-literal"})

    def test_a_cohort_key_column_is_an_identifier(self):
        header_sql = COHORT_SQL.replace('"sensitivity": "personal"', '"sensitivity": "public"')
        sql = header_sql.replace("-- @extract: cohort", "-- @extract: cohort\nSELECT 1 WHERE \"study_id\" = 'A1';")
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertEqual(self.rules(out), {"identifier-literal"})


class AcrossLinesAndSensitivity(Base):
    def test_a_comparison_split_across_lines_is_flagged_once_by_line(self):
        cases = {
            "in-list": "SELECT * FROM omop.person p WHERE p.study_id IN (\n  'ZZTEST-1', 'ZZTEST-2');\n",
            "equals": "SELECT * FROM omop.person p WHERE p.study_id =\n  'ZZTEST-1';\n",
            "reversed": "SELECT * FROM omop.person p WHERE 'ZZTEST-1' =\n  p.study_id;\n",
        }
        for label, tail in cases.items():
            with self.subTest(label):
                out, _ = self.check(self.project(sql=COHORT_SQL + "\nGO\n" + tail), rc=10)
                self.assertEqual(self.rules(out), {"identifier-literal"})
                lines = [f["line"] for f in out["findings"]]
                self.assertEqual(len(lines), len(set(lines)))
                self.assertTrue(lines)

    def test_a_missing_or_odd_sensitivity_does_not_abort(self):
        variants = {
            "missing": re.sub(r',\s*"sensitivity":\s*"[^"]*"', "", COHORT_SQL),
            "null": re.sub(r'"sensitivity":\s*"[^"]*"', '"sensitivity": null', COHORT_SQL),
            "number": re.sub(r'"sensitivity":\s*"[^"]*"', '"sensitivity": 5', COHORT_SQL),
        }
        for label, sql in variants.items():
            with self.subTest(label):
                r = self.project(sql=sql).sqlreview("supplied", SQL_PATH)
                self.assertIn(r.returncode, (0, 10), r.stdout + r.stderr)
                self.assertIn("declarations", json.loads(r.stdout))

    def test_the_cohort_key_stays_an_identifier_without_sensitivity(self):
        sql = re.sub(r',\s*"sensitivity":\s*"[^"]*"', "", COHORT_SQL)
        sql = sql.replace("-- @extract: cohort", "-- @extract: cohort\nSELECT 1 WHERE \"study_id\" = 'A1';")
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertEqual(self.rules(out), {"identifier-literal"})


class ProvenanceRoot(Base):
    def test_a_project_below_the_git_toplevel_finds_its_tracked_files(self):
        p = self.project(sub="proj")
        self.assertNotEqual(p.root, p.top)
        out, _ = self.check(p)
        (d,) = out["declarations"]
        self.assertIs(d["dvc_pointer"], True)
        self.assertIs(d["template"], True)

    def test_a_project_below_the_git_toplevel_still_reports_missing_files(self):
        out, _ = self.check(self.project(sub="proj", pointer=False, template=False), rc=10)
        self.assertEqual(self.rules(out), {"no-dvc-pointer", "no-template"})


TREES = (("skills", "data-request-"), ("plugins/data-request/skills", ""),
         ("dist/codex/plugins/data-request/skills", ""))
GUIDANCE = {
    "guardrails/references/supplied-cohorts.rst": (
        "v0.10.0", "``cohort``", "``reference``", "``handoff``", "format 2", "supplied_kinds",
        "pixi run --environment framework extract", "sqlreview.sh\" supplied", "Stop and report a blocker",
        "Never fall back to literals", "pixi run uat-supplied"),
    "analyse/SKILL.md": ("sqlreview.sh\" supplied", "-- @supplied-load:"),
    "explain/SKILL.md": ("sqlreview.sh\" supplied",),
    "draft/SKILL.md": ("supplied_kinds", "SuppliedKind"),
    "map/SKILL.md": ("kind",),
    "intake/SKILL.md": ("pixi run uat-supplied", "runbook"),
    "triage/SKILL.md": ("pixi run uat-supplied",),
}


class ReviewFixes(Base):
    """A scalar key, a literal hidden in a CTE, a double report and SELECT INTO are read correctly (#516)."""

    EXT = "-- @extract: events\n"

    def codes(self, sql):
        project = self.project(sql=sql, pointer=False, template=False)
        r = project.sqlreview("supplied", SQL_PATH)
        self.assertNotIn(LEAK, r.stdout + r.stderr)
        return r, json.loads(r.stdout)

    def test_a_scalar_key_is_an_unsafe_declaration_not_an_abort(self):
        sql = re.sub(r'"key": *\["study_id"\]', '"key": "study_id"', COHORT_SQL, count=1)
        self.assertNotEqual(sql, COHORT_SQL)
        out, _ = self.check(self.project(sql=sql), rc=10)
        self.assertIn("unsafe-declaration", self.rules(out))

    def test_a_scalar_columns_is_an_unsafe_declaration_not_an_abort(self):
        sql = re.sub(r'"columns": *\[', '"columns": [', CODES_HEADER, count=1)
        sql = re.sub(r'"columns": *\[.*\]', '"columns": "code"', sql, count=1, flags=re.S)
        self.assertIn('"columns": "code"', sql)
        out, _ = self.check(self.project(sql=reference_sql(sql)), rc=10)
        self.assertIn("unsafe-declaration", self.rules(out))

    def test_a_literal_inside_a_cte_or_derived_table_is_an_inline_load(self):
        loads = {
            "cte": "WITH x AS (SELECT 'ZZTEST-1' AS a) INSERT INTO \"#SampleCodes\" SELECT a FROM x;",
            "cte on its own lines": "WITH x AS (\n SELECT 'ZZTEST-1' AS a\n)\nINSERT INTO \"#SampleCodes\" SELECT a FROM x;",
            "derived": "INSERT INTO \"#SampleCodes\" SELECT a FROM (SELECT 'ZZTEST-1' AS a) d;",
        }
        for name, stmt in loads.items():
            with self.subTest(name):
                _, out = self.codes(reference_sql().replace(self.EXT, self.EXT + stmt + "\n"))
                self.assertIn("inline-load", self.rules(out))

    def test_a_select_from_a_table_and_an_exec_are_not_inline_loads(self):
        for stmt in ('INSERT INTO "#SampleCodes" SELECT 1 AS a, id FROM src;', 'INSERT INTO "#SampleCodes" EXEC proc 5;'):
            with self.subTest(stmt):
                _, out = self.codes(reference_sql().replace(self.EXT, self.EXT + stmt + "\n"))
                self.assertNotIn("inline-load", self.rules(out))

    def test_an_inline_insert_in_the_load_block_is_reported_once(self):
        stmt = "INSERT INTO \"#SampleCodes\" (code)\nVALUES ('ZZTEST-1');\n"
        sql = reference_sql().replace("DECLARE @g", stmt + "DECLARE @g")
        _, out = self.codes(sql)
        self.assertEqual([f["rule"] for f in out["findings"]].count("inline-load"), 1)

    def test_select_into_the_declared_table_creates_it(self):
        sql = reference_sql().replace('CREATE TABLE "#SampleCodes" ("code" VARCHAR(20) NOT NULL);',
                                      'SELECT 1 AS code INTO "#SampleCodes" FROM "omop"."src";')
        _, out = self.codes(sql)
        self.assertNotIn("not-created", self.rules(out))


class SelectIntoAndDeclarationFields(Base):
    """A SELECT INTO source is checked for inline values, and an invalid declaration field is never echoed (#516)."""

    CREATE = 'CREATE TABLE "#SampleCodes" ("code" VARCHAR(20) NOT NULL);'

    def codes(self, sql):
        project = self.project(sql=sql, pointer=False, template=False)
        r = project.sqlreview("supplied", SQL_PATH)
        self.assertNotIn(LEAK, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def test_a_select_into_with_a_constant_source_is_an_inline_load(self):
        loads = {
            "string": "SELECT 'ZZTEST-1' AS code INTO \"#SampleCodes\";",
            "number": 'SELECT 1 AS code INTO "#SampleCodes";',
            "subselect": "SELECT (SELECT 'ZZTEST-1') AS code INTO \"#SampleCodes\";",
            "unquoted": "SELECT 'ZZTEST-1' AS code INTO #SampleCodes;",
        }
        for name, stmt in loads.items():
            with self.subTest(name):
                out = self.codes(reference_sql().replace(self.CREATE, stmt))
                self.assertIn("inline-load", self.rules(out))

    def test_a_select_into_from_a_table_is_not_an_inline_load(self):
        stmt = 'SELECT s.id AS code INTO "#SampleCodes" FROM "omop"."src" s;'
        out = self.codes(reference_sql().replace(self.CREATE, stmt))
        self.assertNotIn("inline-load", self.rules(out))

    def header(self, key, value):
        doc = json.loads(CODES_HEADER[len("-- @supplied: "):])
        doc[key] = value
        return "-- @supplied: " + json.dumps(doc)

    def test_an_invalid_declaration_field_is_flagged_and_never_echoed(self):
        bad = {
            "key": [LEAK], "kind": LEAK, "format": LEAK, "name": LEAK, "table": "#" + LEAK,
            "file": LEAK + "/x.csv",
        }
        for field, value in bad.items():
            with self.subTest(field):
                r, out = self.codes_raw(self.header(field, value))
                self.assertNotIn(LEAK, r.stdout + r.stderr)
                self.assertIn("unsafe-declaration", self.rules(out))
                (d,) = out["declarations"]
                self.assertIsNone(d[field])

    def codes_raw(self, header):
        project = self.project(sql=reference_sql(header), pointer=False, template=False)
        r = project.sqlreview("supplied", SQL_PATH)
        self.assertEqual(r.returncode, 10, r.stdout + r.stderr)
        return r, json.loads(r.stdout)

    def test_a_key_that_names_no_declared_column_is_unsafe(self):
        r, out = self.codes_raw(self.header("key", ["other"]))
        self.assertIn("unsafe-declaration", self.rules(out))
        self.assertIsNone(out["declarations"][0]["key"])

    def test_a_valid_declaration_is_echoed_unchanged(self):
        out = self.codes(reference_sql())
        (d,) = out["declarations"]
        self.assertEqual((d["name"], d["kind"], d["format"], d["key"]), ("sample_codes", "reference", 2, ["code"]))
        self.assertNotIn("unsafe-declaration", self.rules(out))


class LeadingSemicolonAndComparisons(Base):
    """A leading semicolon and every comparison form are read like the plain forms (#516)."""

    def codes(self, sql):
        project = self.project(sql=sql, pointer=False, template=False)
        r = project.sqlreview("supplied", SQL_PATH)
        self.assertNotIn(LEAK, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def test_a_leading_semicolon_with_does_not_hide_an_inline_load(self):
        for lead in ("", ";", "  ;", ";  "):
            with self.subTest(lead=lead):
                stmt = ("DECLARE @x int\n" + lead + "WITH a AS (SELECT (SELECT 'ZZTEST-1') x)\n"
                        'INSERT INTO "#SampleCodes" SELECT x FROM a\n')
                out = self.codes(reference_sql().replace("DECLARE @g", stmt + "DECLARE @g"))
                self.assertIn("inline-load", self.rules(out))

    def test_a_leading_semicolon_before_a_keyword_still_splits_statements(self):
        stmt = 'SELECT 1 AS n\n;INSERT INTO "#SampleCodes" VALUES (\'ZZTEST-1\')\n'
        out = self.codes(reference_sql().replace("DECLARE @g", stmt + "DECLARE @g"))
        self.assertIn("inline-load", self.rules(out))

    def full(self, sql):
        project = self.project(sql=sql)
        r = project.sqlreview("supplied", SQL_PATH)
        self.assertNotIn(LEAK, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def append(self, where):
        return COHORT_SQL + "\nGO\nSELECT * FROM omop.person p WHERE " + where + ";\n"

    def test_every_comparison_form_of_an_identifier_literal_is_flagged(self):
        forms = [f"p.study_id {op} 'ZZTEST-1'" for op in ("=", ">=", "<=", "<", ">", "<>", "!=")]
        forms += ["p.study_id BETWEEN 'ZZTEST-1' AND 'ZZTEST-2'", "p.study_id NOT BETWEEN 'ZZTEST-1' AND 'ZZTEST-2'",
                  "p.study_id IN ('ZZTEST-1')", "p.study_id NOT IN ('ZZTEST-1')"]
        forms += [f"'ZZTEST-1' {op} p.study_id" for op in ("=", ">=", "<=", "<", ">", "<>", "!=")]
        for where in forms:
            with self.subTest(where=where):
                out = self.full(self.append(where))
                self.assertEqual(self.rules(out), {"identifier-literal"})

    def test_a_number_or_a_parameter_comparison_is_not_flagged(self):
        for where in ("p.study_id >= 5", "p.study_id <> @id", "5 = p.study_id", "@id = p.study_id",
                      "p.study_id BETWEEN @a AND @b", "p.year_of_birth >= 1990", "'x' = p.gender"):
            with self.subTest(where=where):
                out = self.full(self.append(where))
                self.assertNotIn("identifier-literal", self.rules(out))


class Robustness(Base):
    """A malformed column list and a VALUES list split across lines are read safely (#516)."""

    def header(self, **changes):
        doc = json.loads(CODES_HEADER[len("-- @supplied: "):])
        for k, v in changes.items():
            doc[k] = v
        return "-- @supplied: " + json.dumps(doc)

    def run_sql(self, sql, rc):
        return self.check(self.project(sql=sql, pointer=False, template=False), rc=rc)[0]

    def test_a_columns_value_that_is_not_an_array_is_an_unsafe_declaration(self):
        for bad in (None, "code", 7, {"name": "code"}):
            with self.subTest(columns=bad):
                out = self.run_sql(reference_sql(self.header(columns=bad)), 10)
                self.assertIn("unsafe-declaration", self.rules(out))

    def test_an_absent_columns_value_stays_valid(self):
        doc = json.loads(CODES_HEADER[len("-- @supplied: "):])
        doc.pop("columns", None)
        out = self.run_sql(reference_sql("-- @supplied: " + json.dumps(doc)), 10)
        self.assertNotIn("unsafe-declaration", self.rules(out))

    def test_a_values_list_split_across_lines_is_listed(self):
        for sep in ("\n", "\n\n", "\n  "):
            with self.subTest(sep=repr(sep)):
                stmt = "SELECT * FROM (VALUES" + sep + "('E11'), ('E12')) v(code);"
                sql = reference_sql().replace("-- @extract: events\n", "-- @extract: events\n" + stmt + "\n")
                out = self.run_sql(sql, 10)
                line = sql.split("\n").index("SELECT * FROM (VALUES") + 1
                self.assertEqual([(lit["rule"], lit["line"]) for lit in out["literals"]], [("values-list", line)])

    def test_a_split_values_in_an_inline_load_is_reported_once_as_inline_load(self):
        stmt = 'INSERT INTO "#SampleCodes" (code)\nVALUES\n(\'ZZTEST-1\');'
        sql = reference_sql().replace("-- @extract: events\n", "-- @extract: events\n" + stmt + "\n")
        out = self.run_sql(sql, 10)
        self.assertIn("inline-load", self.rules(out))
        self.assertEqual(out["literals"], [])


class Guidance(unittest.TestCase):
    def test_skills_follow_released_supplied_table_behaviour(self):
        for tree, prefix in TREES:
            for rel, phrases in GUIDANCE.items():
                text = " ".join((REPO / tree / (prefix + rel)).read_text().split())
                for phrase in phrases:
                    with self.subTest(tree=tree, file=rel, phrase=phrase):
                        self.assertIn(phrase, text)

    def test_the_help_documents_the_command(self):
        r = subprocess.run(["bash", str(SQLREVIEW), "--help"], capture_output=True, text=True, env=clean_env())
        self.assertIn("supplied SQL", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
