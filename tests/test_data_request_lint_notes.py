"""The builder's recorded assumption and limitation text is linted before the regenerate (#569).

`sqlreview.sh lint --notes SQL` reads the analysis-notes header that query-builder writes from
`record_assumption()` and `record_limitation()`. It applies the record lint (provisional wording) and the STE
lint (sentence length, contractions, semicolons, "e.g."/"i.e.") to each text and rationale. Each hit is one
"<item>@<line>\t<field>\t<rule>\t<detail>" line, so a wording problem shows at the builder line before a new
fingerprint is made. All text here is synthetic.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SQLREVIEW = REPO / "skills" / "data-request-setup" / "scripts" / "sqlreview.sh"
SQL = "sql/v1/sample_request.sql"
LONG = " ".join(["word"] * 30) + "."
BAD = f"""/*
assumptions:
  - The cohort isn't limited by ward; it uses e.g. every ward
    rationale: TBC with the analyst
  - {LONG}
    rationale: The library default
limitations:
  - A short limitation
    consequence: Some rows are proposed for removal later
*/
SELECT 1;
"""
CLEAN = """/*
assumptions:
  - The cohort uses every ward
    rationale: The request names no ward
limitations:
  - The source has no discharge time
    consequence: Length of stay is in whole days
*/
SELECT 1;
"""


def clean_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SQLREVIEW_"))}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    return env


class LintNotes(unittest.TestCase):
    def run_lint(self, sql, *args):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True, env=clean_env())
        r = subprocess.run(["bash", str(SQLREVIEW), "init"], cwd=root, capture_output=True, text=True, env=clean_env())
        self.assertEqual(r.returncode, 0, r.stderr)
        p = root / SQL
        p.parent.mkdir(parents=True)
        p.write_text(sql)
        return subprocess.run(["bash", str(SQLREVIEW), "lint", *args, SQL], cwd=root, capture_output=True,
                              text=True, env=clean_env(), timeout=30)

    def rows(self, r):
        return [line.split("\t") for line in r.stdout.splitlines()]

    def test_each_rule_is_reported_at_the_builder_text(self):
        r = self.run_lint(BAD, "--notes")
        self.assertEqual(r.returncode, 10, r.stderr)
        rows = self.rows(r)
        self.assertTrue(all(len(row) == 4 for row in rows), rows)
        found = {(row[0], row[1], row[2]) for row in rows}
        for expected in (("A1@3", "text", "contraction"), ("A1@3", "text", "semicolon"),
                         ("A1@3", "text", "abbreviation"), ("A1@3", "rationale", "provisional"),
                         ("A2@5", "text", "sentence-length"), ("L1@8", "rationale", "provisional")):
            with self.subTest(expected=expected):
                self.assertIn(expected, found)

    def test_clean_text_passes(self):
        r = self.run_lint(CLEAN, "--notes")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_no_header_passes(self):
        r = self.run_lint("SELECT 1;\n", "--notes")
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_a_malformed_header_exits_4(self):
        r = self.run_lint("/*\nsomething:\n  - x\n*/\nSELECT 1;\n", "--notes")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)

    def test_the_record_lint_is_unchanged(self):
        r = self.run_lint(CLEAN, "--ste")  # a SQL file is not a record
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)


TREES = (("skills", "data-request-"), ("plugins/data-request/skills", ""),
         ("dist/codex/plugins/data-request/skills", ""))


class Guidance(unittest.TestCase):
    def test_draft_and_fix_lint_the_builder_text_before_the_regenerate(self):
        for tree, prefix in TREES:
            for rel in ("draft/SKILL.md", "fix/SKILL.md"):
                text = " ".join((REPO / tree / (prefix + rel)).read_text().split())
                with self.subTest(tree=tree, file=rel):
                    self.assertIn("sqlreview.sh\" lint --notes", text)

    def test_the_help_documents_the_option(self):
        r = subprocess.run(["bash", str(SQLREVIEW), "--help"], capture_output=True, text=True, env=clean_env())
        self.assertIn("lint --notes SQL", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
