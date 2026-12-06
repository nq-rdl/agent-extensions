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
    def __init__(self, tmp, sql=COHORT_SQL, pointer=True, template=True):
        self.root = Path(tmp)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "t@example.org")
        git(self.root, "config", "user.name", "t")
        r = self.sqlreview("init")
        assert r.returncode == 0, r.stderr
        self.write(SQL_PATH, sql)
        if pointer:
            self.write("data/00_raw/sample_cohort.csv.dvc", POINTER)
            self.write("data/00_raw/sample_codes.csv.dvc", POINTER.replace("sample_cohort", "sample_codes"))
        if template:
            self.write("conf/base/supplied/sample_cohort.template.csv", "study_id,participant_urn\n")
            self.write("conf/base/supplied/sample_codes.template.csv", "code\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "request")
        # The supplied file itself is gitignored in a child. A FIFO here hangs any command that opens it.
        os.mkfifo(self.root / "data" / "00_raw" / "sample_cohort.csv") if pointer else None

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def sqlreview(self, *args):
        return subprocess.run(["bash", str(SQLREVIEW), *args], cwd=self.root, env=clean_env(),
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
