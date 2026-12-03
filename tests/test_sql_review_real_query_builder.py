"""The SQL review helper against the released query-builder, not the stand-in (#587).

tests/test_sql_review_layout_only.py drives the helper through a stand-in named by SQLREVIEW_NORMALISE_CMD. This module
drives the DEFAULT route instead: the helper runs `python3` in the project root, and `python3` here is a symlink to a
Python that can import the real `pypika_queries.script_fingerprint`. The library is a private repository, so public CI
cannot install it and every test skips unless SQLREVIEW_TEST_QB_PYTHON names such a Python. To run it:
`SQLREVIEW_TEST_QB_PYTHON=/path/to/venv/bin/python pixi run python3 -m unittest tests.test_sql_review_real_query_builder`,
where that environment has query-builder 0.10.0 installed.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import test_sql_review_layout_only as lo
    from test_sql_review_scripts import Project, review_doc, scope_doc
except ModuleNotFoundError:
    from tests import test_sql_review_layout_only as lo
    from tests.test_sql_review_scripts import Project, review_doc, scope_doc

QB_PYTHON = os.environ.get("SQLREVIEW_TEST_QB_PYTHON", "")
LIBRARY_VERSION = "0.10.0"


def _can_import_library():
    if not QB_PYTHON or not Path(QB_PYTHON).exists():
        return False
    probe = subprocess.run([QB_PYTHON, "-c", "from pypika_queries.script_fingerprint import script_header"],
                           capture_output=True, text=True, check=False)
    return probe.returncode == 0


READY = _can_import_library()
SKIP_REASON = "set SQLREVIEW_TEST_QB_PYTHON to a Python that can import query-builder (private repository)"

# The real normal form keeps the text of each CTE as written and only lays the CTE list out one per line, so a
# single-CTE script that is reflowed is NOT layout-only here (unlike the stand-in, which collapses all white space).
# Two CTEs let a layout change that the library does recognise be written.
BASE = (
    "WITH stays AS (\n  SELECT * FROM adm.stays\n  WHERE discharge_date IS NOT NULL\n),\n"
    "recent AS (\n  SELECT * FROM stays\n  WHERE month > 3\n)\n"
    "SELECT month, COUNT(*) AS n\nFROM recent\nGROUP BY month;\n"
)
# Same statements: the second CTE starts on the line of the first one's closing bracket, a line carries trailing
# spaces and the file ends in blank lines. All three are removed by the normal form.
LAYOUT = (
    BASE.replace("),\nrecent AS (", "), recent AS (")
    .replace("FROM adm.stays\n", "FROM adm.stays   \n")
    .rstrip("\n") + "\n\n\n"
)
# A changed literal and a changed operator: both change what the script returns.
MEANING_LITERAL = BASE.replace("month > 3", "month > 4")
MEANING_OPERATOR = BASE.replace("month > 3", "month >= 3")
# A reflowed single-line CTE list that the real library does NOT treat as equal to BASE.
UNRECOGNISED_REFLOW = BASE.replace("WHERE discharge_date IS NOT NULL\n", "WHERE discharge_date IS NOT NULL ").replace(
    "  SELECT * FROM adm.stays\n", "  SELECT * FROM adm.stays ")

HEADER_A = "/* notes: first draft */\n"
HEADER_B = "/* notes: second draft, edited by engineer-login */\n"


def library(code, *args):
    """Run a snippet in the library's own Python and return its stdout."""
    r = subprocess.run([QB_PYTHON, "-c", "import sys\nfrom pypika_queries import script_fingerprint as m\n" + code, *args],
                       capture_output=True, text=True, check=False)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return r.stdout


def normalised(text):
    return library("print(m.script_fingerprint(sys.argv[1], level='normalised'))", text).strip()


def header_of(text):
    return library("sys.stdout.write(m.script_header(sys.argv[1]))", text)


def launcher_env(scratch):
    """PATH with a `python3` symlink to the library's Python first, so the helper's default route finds it.

    A venv interpreter finds its site-packages through pyvenv.cfg beside the executable, so a bare symlink in another
    directory would lose the library. The directory therefore mirrors the venv: its own pyvenv.cfg and a lib link.
    A Python that is not a venv needs neither.
    """
    root = Path(scratch) / "qb-python"
    (root / "bin").mkdir(parents=True)
    interpreter = Path(QB_PYTHON).absolute()
    (root / "bin" / "python3").symlink_to(interpreter)
    venv = interpreter.parent.parent
    if (venv / "pyvenv.cfg").is_file():
        shutil.copy(venv / "pyvenv.cfg", root / "pyvenv.cfg")
        for name in ("lib", "lib64"):
            if (venv / name).exists():
                (root / name).symlink_to(venv / name)
    return {"PATH": os.pathsep.join([str(root / "bin"), os.environ["PATH"]])}


@unittest.skipUnless(READY, SKIP_REASON)
class RealBase(lo.Base):
    """lo.Base with the default route: no SQLREVIEW_NORMALISE_CMD, and a project that is not a pixi workspace."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.env = launcher_env(self.scratch.name)
        self.p = Project(self.tmp.name)
        self.sql = self.p.sql(self.path, BASE)
        self.d = self.p.review_dir(self.slug)
        self.p.commit()
        # The python3 branch only runs when the project has neither manifest. Project() creates neither, and the
        # repository's own pyproject.toml is not in this temporary directory.
        for manifest in ("pixi.toml", "pyproject.toml"):
            self.assertFalse((self.p.root / manifest).exists(), manifest)

    def stored(self, kind="review"):
        return json.loads((self.d / f"{kind}.json").read_text())

    def evidence_row(self, ref="HEAD"):
        env = {k: v for k, v in os.environ.items() if not k.startswith("SQLREVIEW_")}
        env.update(self.env)
        r = subprocess.run(["bash", str(lo.RELEASE), "evidence", "--no-amend-hold", ref], cwd=self.p.root, env=env,
                           capture_output=True, text=True, timeout=60, check=False)
        self.last = r
        return next(x for x in json.loads(r.stdout)["reviews"] if x["kind"] == "review")


def confirmations(doc):
    """Every confirmed_* field of every item, in a stable text form."""
    return json.dumps(
        {key: [{k: v for k, v in it.items() if k.startswith("confirmed_")} for it in doc[key]]
         for key in ("assumptions", "limitations")}, sort_keys=True)


class Fingerprint(RealBase):
    def test_records_the_normalised_value_and_library_version(self):
        fp = self.fingerprint()
        self.assertRegex(fp["sql_normalised_sha256"], "^[0-9a-f]{64}$")
        self.assertEqual(fp["fingerprint_library_version"], LIBRARY_VERSION)
        self.assertEqual(fp["sql_normalised_sha256"], normalised(BASE))  # the helper asked the library, nothing else

    def test_the_fixtures_are_what_this_module_claims(self):
        self.assertEqual(normalised(BASE), normalised(LAYOUT))
        self.assertNotEqual(normalised(BASE), normalised(MEANING_LITERAL))
        self.assertNotEqual(normalised(BASE), normalised(MEANING_OPERATOR))
        self.assertNotEqual(normalised(BASE), normalised(UNRECOGNISED_REFLOW))


class LayoutOnly(RealBase):
    def test_a_layout_change_is_reported_and_rebinds_keeping_every_confirmation(self):
        fp = self.record()
        before = {kind: self.stored(kind) for kind in ("scope", "review")}
        head = self.change_layout(LAYOUT)
        self.assertEqual(self.status_row()["state"], "layout-only")
        # Without the confirmation the rebind is refused, and nothing is written.
        self.assertNotEqual(self.sr("rebind", self.slug).returncode, 0)
        self.assertNotIn("layout_rebinds", self.stored())
        r = self.sr("rebind", self.slug, "--confirmed-by", "engineer-login")
        self.assertEqual(r.returncode, 0, r.stderr)
        new = self.fingerprint()
        for kind in ("scope", "review"):
            doc = self.stored(kind)
            self.assertEqual(doc["git_commit"], head, kind)
            self.assertEqual(doc["sql_sha256"], new["sql_sha256"], kind)
            self.assertNotEqual(doc["sql_sha256"], fp["sql_sha256"], kind)
            self.assertEqual(doc["sql_normalised_sha256"], fp["sql_normalised_sha256"], kind)
            entry = doc["layout_rebinds"][-1]
            self.assertEqual(entry["confirmed_by"], "engineer-login", kind)
            self.assertEqual(entry["from"]["sql_sha256"], fp["sql_sha256"], kind)
            self.assertEqual(entry["to"]["sql_sha256"], new["sql_sha256"], kind)
            self.assertEqual(entry["from"]["library_version"], LIBRARY_VERSION, kind)
            self.assertEqual(entry["to"]["library_version"], LIBRARY_VERSION, kind)
            self.assertEqual(confirmations(doc), confirmations(before[kind]), kind)
        self.assertEqual(self.stored()["assumptions"][0]["confirmed_by"], "analyst-login")
        self.assertEqual(self.status_row()["state"], "current")

    def test_a_scope_alone_reports_the_scoped_variant(self):
        fp = self.fingerprint()
        self.assertEqual(self.publish(scope_doc(self.slug, **fp)).returncode, 0)
        self.change_layout(LAYOUT)
        self.assertEqual(self.status_row()["state"], "scoped-layout-only")

    def test_a_reflow_the_library_does_not_recognise_is_stale_not_layout_only(self):
        self.record()
        self.change_layout(UNRECOGNISED_REFLOW)
        self.assertEqual(self.status_row()["state"], "stale")
        self.assertEqual(self.sr("rebind", self.slug, "--confirmed-by", "engineer-login").returncode, 10)


class MeaningChange(RealBase):
    def test_a_changed_literal_or_operator_is_stale_and_the_rebind_is_refused(self):
        self.record()
        review_text = (self.d / "review.json").read_text()
        scope_text = (self.d / "scope.json").read_text()
        for name, text in (("literal", MEANING_LITERAL), ("operator", MEANING_OPERATOR)):
            with self.subTest(name):
                try:
                    self.change_layout(text, name)
                    self.assertNotIn(self.status_row()["state"], ("layout-only", "scoped-layout-only"))
                    self.assertEqual(self.status_row()["state"], "stale")
                    r = self.sr("rebind", self.slug, "--confirmed-by", "engineer-login")
                    self.assertEqual(r.returncode, 10, r.stderr)
                    self.assertIn("not a layout-only change", r.stderr)
                    self.assertEqual((self.d / "review.json").read_text(), review_text)
                    self.assertEqual((self.d / "scope.json").read_text(), scope_text)
                finally:
                    self.change_layout(BASE, "restore")


class HeaderAgreement(RealBase):
    def test_header_only_binding_agrees_with_the_library(self):
        old, new = HEADER_A + BASE, HEADER_B + BASE
        self.change_layout(old, "first header")
        self.record()
        self.change_layout(new, "second header")
        # The helper: only the leading comment differs.
        self.assertEqual(self.status_row()["state"], "header-only")
        evidence = self.evidence_row()
        self.assertEqual((evidence["applies"], evidence["matched_level"]), ("header-only", "header-only"))
        # The library: the headers differ, what follows them is identical, and the normal form ignores the header.
        old_header, new_header = header_of(old), header_of(new)
        self.assertNotEqual(old_header, new_header)
        self.assertEqual(old_header, HEADER_A.strip())
        self.assertEqual(old[len(HEADER_A):], new[len(HEADER_B):])
        self.assertEqual(old.split(old_header, 1)[1].lstrip(), new.split(new_header, 1)[1].lstrip())
        self.assertEqual(normalised(old), normalised(new))
        # A header is not a layout change: the rebind leaves it to analyse.
        r = self.sr("rebind", self.slug, "--confirmed-by", "engineer-login")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("header-only", r.stdout)
        self.assertNotIn("layout_rebinds", self.stored())


class Evidence(RealBase):
    def test_a_layout_change_is_normalised_and_does_not_pass_the_hand_off_gate(self):
        self.record()
        self.change_layout(LAYOUT)
        row = self.evidence_row()
        self.assertEqual((row["applies"], row["matched_level"]), ("layout-only", "normalised"))
        self.assertEqual(self.last.returncode, 10, self.last.stderr)  # exact binding is still required to pass
        self.assertNotIn(row["applies"], ("current", "header-only"))
        self.assertEqual(row["sql_normalised_sha256_reviewed"], row["sql_normalised_sha256_at_ref"])

    def test_a_meaning_change_has_no_matched_level(self):
        self.record()
        self.change_layout(MEANING_LITERAL)
        row = self.evidence_row()
        self.assertEqual((row["applies"], row["matched_level"]), ("changed", None))


class CrossDirectory(RealBase):
    """sql/v2/q.sql carries from sql/v1/q.sql (the helper functions are the existing tests', not copies)."""

    path = "sql/v1/q.sql"
    slug = "sql__v1__q"
    new_path = "sql/v2/q.sql"
    new_slug = "sql__v2__q"
    put_new = lo.CrossDirectory.put_new
    draft = lo.CrossDirectory.draft
    carry = lo.CrossDirectory.carry

    def setUp(self):
        super().setUp()
        self.old = self.record()

    def test_a_layout_change_carries_every_item_with_the_old_confirmation(self):
        fp = self.put_new(LAYOUT)
        self.assertEqual(fp["fingerprint_library_version"], LIBRARY_VERSION)
        path, _ = self.draft("review", fp)
        r, out = self.carry("review", path)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(out["cross_directory"])
        self.assertEqual({x["id"]: x["basis"] for x in out["carry"]},
                         {"A1": "sql-normalised-unchanged", "L1": "sql-normalised-unchanged"})
        self.assertEqual(out["walk"] + out["bulk"], [])
        predecessor = {i["id"]: i for i in self.stored()["assumptions"] + self.stored()["limitations"]}
        for row in out["carry"]:
            for field in ("confirmed_by", "confirmed_at"):
                self.assertEqual(row["set"].get(field), predecessor[row["id"]][field], (row["id"], field))
            self.assertEqual(row["set"]["carried_from_slug"], self.slug)

    def test_a_meaning_change_walks_every_item(self):
        for text in (MEANING_LITERAL, MEANING_OPERATOR):
            fp = self.put_new(text)
            path, _ = self.draft("review", fp)
            r, out = self.carry("review", path)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(out["carry"], [])
            self.assertEqual({x["id"] for x in out["walk"]}, {"A1", "L1"})


if __name__ == "__main__":
    unittest.main()
