"""`sqlreview.sh status` names the next command for each state (#514).

The next command comes from existing records only: the state, scope.json and its
sql_sha256 binding, the root answers.intake.json and explain.json. When a bound scope's
SQL body, its imported analyst intake or, for the scope that owns them, its research criteria
changed after the scope, the next command is
bootstrap, to publish the next scope revision, then analyse. Analyse fingerprints, and a bound
bootstrap publishes, only from a tree with no uncommitted source (sr_source_clean), so any
uncommitted source is named for a commit first. Each fixture that expects a committed state
commits its SQL.
"""

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

try:  # `unittest discover -s tests` puts tests/ on sys.path; `-m unittest tests.x` does not
    from test_sql_review_scripts import SQL_V1, SQL_V2, Project, git, review_doc, run, scope_doc
    from test_sql_review_hooks import PREFLIGHT, decision, env_for, run_hook
    from test_data_request_lifts import ledger
    from test_sql_review_criteria_status import full_status
    from test_sql_review_criteria_status import sidecar as criteria_sidecar
except ModuleNotFoundError:
    from tests.test_sql_review_scripts import SQL_V1, SQL_V2, Project, git, review_doc, run, scope_doc
    from tests.test_sql_review_hooks import PREFLIGHT, decision, env_for, run_hook
    from tests.test_data_request_lifts import ledger
    from tests.test_sql_review_criteria_status import full_status
    from tests.test_sql_review_criteria_status import sidecar as criteria_sidecar

SLUG, SQL = "reports__monthly", "reports/monthly.sql"
HEADER_V1 = "-- original header\n" + SQL_V1


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def sidecar(text="Include adults aged 18 and over."):
    return {"schemaVersion": 1, "approval_number": "THHSAQUIRE-042", "open_questions": [], "decisions": [
        {"id": "age", "topic": "cohort", "text": text, "rationale": "The requester studies adults.",
         "confirmed_by": "analyst-login", "confirmed_role": "analyst", "confirmed_at": "2026-09-29T10:00:00Z"}]}


OPERATOR_NEXT = (f"the authorised operator run of {SQL} and UAT, then /data-request:triage to record the hand-off "
                 f"in the ledger, then /data-request:explain {SQL}")
INTAKE_DRAFT_HINT = " (when the new intake needs SQL changes, run /data-request:draft first, so one rescope covers both)"


def ledger_entry(**over):
    """A schema-1 triage ledger entry, as `ledger set` stores it."""
    try:
        from test_data_request_ledger import entry
    except ModuleNotFoundError:
        from tests.test_data_request_ledger import entry
    return dict(entry(), **over)


HANDOFF = {"pr": "example-org/extract-example#4", "head_sha": "a" * 40, "reviewer": "reviewer-handle",
           "board_state": "In-Review", "date": "2026-09-29"}


class StatusNext(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Project(self.tmp.name)
        # A real project commits .sqlreview/ (config.json is source); fingerprint refuses it uncommitted.
        self.p.commit("init .sqlreview")

    def status(self):
        r = run(["status", "--json"], self.p.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        return {row["slug"]: row for row in json.loads(r.stdout)["reviews"]}

    def commit_sidecar(self, value):
        """Write and commit the root answers.intake.json, as intake leaves it for the engineer."""
        source = self.p.root / "answers.intake.json"
        source.write_text(value if isinstance(value, str) else json.dumps(value))
        git(self.p.root, "add", "--", "answers.intake.json")
        git(self.p.root, "commit", "-q", "-m", "intake")
        return source

    def sql(self, text, rel=SQL, commit=True):
        """Write the SQL and, unless commit is False, commit it, as analyse's fingerprint requires."""
        self.p.sql(rel, text)
        if commit:
            git(self.p.root, "add", "--", rel)
            git(self.p.root, "commit", "-q", "-m", f"sql {rel}")

    def row(self, slug=SLUG):
        return self.status()[slug]

    def fingerprint(self, rel=SQL):
        """Commit everything first, as a real project would, then fingerprint (#505)."""
        if git(self.p.root, "status", "--porcelain").stdout.strip():
            self.p.commit("record state before fingerprint")
        r = run(["fingerprint", rel], self.p.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        fp = json.loads(r.stdout)
        fp.pop("sql_path")
        return fp

    def reviewed(self, slug, rel):
        """A review fingerprinted from committed SQL (#505)."""
        self.p.write_json(slug, "review.json", review_doc(slug, rel, **self.fingerprint(rel)))
        r = run(["snapshot", slug, rel], self.p.root)
        self.assertEqual(r.returncode, 0, r.stderr)

    def scope(self, sql_text=None, revision=3, **over):
        """A scope bound to sql_text by sql_sha256 and sql_body_sha256 (None: framed before the SQL existed)."""
        if sql_text is not None:
            fp = self.fingerprint()
            self.assertEqual(fp["sql_sha256"], sha(sql_text))
            over.setdefault("sql_sha256", fp["sql_sha256"])
            over.setdefault("sql_body_sha256", fp["sql_body_sha256"])
        self.p.write_json(SLUG, "scope.json", scope_doc(SLUG, SQL, revision=revision, **over))

    def review(self):
        self.reviewed(SLUG, SQL)

    def handoff(self, **over):
        """A hand-off record whose head is the current commit, so it contains the reviewed commit (#600)."""
        if git(self.p.root, "status", "--porcelain").stdout.strip():
            self.p.commit("record state before the hand-off")
        return dict(HANDOFF, head_sha=git(self.p.root, "rev-parse", "HEAD").stdout.strip(), **over)

    def assert_rescope(self, row, why, then, pre=""):
        # An intake change alone may need new SQL, so the hint offers the draft before the one rescope.
        hint = INTAKE_DRAFT_HINT if why == "The analyst intake" else ""
        self.assertEqual(row["next"], f"{why} changed after scope revision 3: {pre}run /data-request:bootstrap {SQL} "
                                      f"to publish scope revision 4, then {then}{hint}")

    # --- scope only -------------------------------------------------------------------------
    def test_scoped_without_sql_names_draft_then_analyse(self):
        self.scope()
        self.assertEqual(self.row()["state"], "scoped")
        self.assertEqual(self.row()["next"], f"/data-request:draft to write {SQL}, then /data-request:analyse {SQL}")

    def test_scoped_with_unchanged_sql_names_analyse(self):
        self.sql(SQL_V1)
        self.scope(SQL_V1)
        self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")

    def test_stale_scope_names_bootstrap_to_rescope_then_analyse(self):
        self.sql(SQL_V1)
        self.scope(SQL_V1)
        self.sql(SQL_V2)
        row = self.row()
        self.assertEqual(row["state"], "stale")
        self.assert_rescope(row, "The SQL", f"/data-request:analyse {SQL}")

    def test_scoped_header_only_names_bootstrap_header_revision(self):
        self.sql(HEADER_V1)
        self.scope(HEADER_V1)
        self.sql(HEADER_V1.replace("original", "corrected"))
        row = self.row()
        self.assertEqual(row["state"], "scoped-header-only")
        self.assertEqual(row["next"], f"/data-request:bootstrap {SQL} to record the header revision of the scope")

    # --- review with a scope ----------------------------------------------------------------
    def test_current_review_over_a_stale_scope_names_bootstrap_first(self):
        # The issue's case: the SQL changed and analyse ran again, but scope.json stayed behind.
        self.sql(SQL_V1)
        self.scope(SQL_V1)
        self.sql(SQL_V2)
        self.review()
        row = self.row()
        self.assertEqual(row["state"], "current")
        self.assert_rescope(row, "The SQL", f"/data-request:analyse {SQL} --update")

    def test_stale_review_and_stale_scope_names_bootstrap_first(self):
        self.sql(SQL_V1)
        self.scope(SQL_V1)
        self.review()
        self.sql(SQL_V2)
        row = self.row()
        self.assertEqual(row["state"], "stale")
        self.assert_rescope(row, "The SQL", f"/data-request:analyse {SQL} --update")

    # --- a scope framed before the SQL existed (no SQL binding) ------------------------------
    def test_unbound_scope_with_sql_names_bootstrap_to_bind(self):
        self.scope()
        self.sql(SQL_V1)
        row = self.row()
        self.assertEqual(row["state"], "scoped")
        self.assertEqual(row["next"], f"/data-request:bootstrap {SQL} to bind the scope to the SQL, "
                                      f"then /data-request:analyse {SQL}")

    def test_current_review_over_an_unbound_scope_before_a_body_change_names_no_rescope(self):
        self.scope()
        self.sql(SQL_V1)
        self.review()
        row = self.row()
        self.assertEqual(row["state"], "current")
        # No rescope: the stage order after analyse applies (no hand-off is recorded yet).
        self.assertEqual(row["next"], OPERATOR_NEXT)

    def test_stale_review_over_an_unbound_scope_names_the_rescope(self):
        self.scope()                    # framed before the SQL existed: no binding to compare
        self.sql(SQL_V1)
        self.review()
        self.sql(SQL_V2)
        row = self.row()
        self.assertEqual(row["state"], "stale")
        self.assertEqual(row["next"], f"The SQL changed after scope revision 3, which has no SQL binding: "
                                      f"run /data-request:bootstrap {SQL} to publish scope revision 4, "
                                      f"then /data-request:analyse {SQL} --update")

    # --- the SQL's working-tree state -------------------------------------------------------
    def test_uncommitted_sql_names_the_commit_before_analyse(self):
        self.sql(SQL_V1, commit=False)  # untracked
        self.scope(sql_sha256=sha(SQL_V1))  # bound by hash: fingerprint would commit the SQL first
        self.assertEqual(self.row()["next"], f"commit {SQL}, then /data-request:analyse {SQL} to review the SQL")
        git(self.p.root, "add", "--", SQL)  # staged is still not committed
        self.assertEqual(self.row()["next"], f"commit {SQL}, then /data-request:analyse {SQL} to review the SQL")

    def test_modified_sql_names_the_commit_before_analyse_update(self):
        self.sql(SQL_V1)
        self.review()
        self.sql(SQL_V2, commit=False)  # tracked, modified in the working tree
        row = self.row()
        self.assertEqual(row["state"], "stale")
        self.assertEqual(row["next"], f"commit {SQL}, then /data-request:analyse {SQL} --update")

    def test_committed_sql_names_analyse_alone(self):
        self.sql(SQL_V1)
        self.review()
        self.sql(SQL_V2)
        self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} --update")

    def test_uncommitted_sql_with_a_space_in_its_path(self):
        # A space is a valid sql_path, but status prints a path only from [A-Za-z0-9_./-] (M2), so the hint
        # shows the fixed text instead of the path.
        rel = "reports/monthly report.sql"
        self.sql(SQL_V1, rel=rel, commit=False)
        r = run(["slug", rel], self.p.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        slug = r.stdout.strip()
        self.reviewed(slug, rel)  # fingerprint commits the SQL first (#505)
        self.sql(SQL_V2, rel=rel, commit=False)
        row = self.row(slug)
        self.assertEqual(row["state"], "stale")
        self.assertEqual(row["next"], "(unsafe sql_path) repair the record, then run sqlreview.sh status --verbose")

    def test_uncommitted_unbound_and_rescope_lines_name_the_commit(self):
        self.scope()
        self.sql(SQL_V1, commit=False)
        # Bootstrap binds the scope to committed bytes, so the commit comes first (N1).
        self.assertEqual(self.row()["next"], f"commit {SQL}, then /data-request:bootstrap {SQL} to bind the scope "
                                             f"to the SQL, then /data-request:analyse {SQL}")

    def test_uncommitted_sql_after_a_rescope_names_the_commit_before_bootstrap(self):
        self.sql(SQL_V1)
        self.scope(SQL_V1)
        self.sql(SQL_V2, commit=False)
        self.assertEqual(self.row()["next"], f"The SQL changed after scope revision 3: commit {SQL}, then run "
                                             f"/data-request:bootstrap {SQL} to publish scope revision 4, "
                                             f"then /data-request:analyse {SQL}")

    # Fingerprint and a bound publish refuse any uncommitted source (sr_source_clean), not only the SQL.
    def test_uncommitted_builder_names_the_commit_before_analyse(self):
        # The review comment's case: committed SQL and a bound scope, but builder.conf is modified.
        self.p.sql("builder.conf", "a=1\n")
        self.sql(SQL_V1)
        self.scope(SQL_V1)
        self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")
        self.p.sql("builder.conf", "a=2\n")
        self.assertEqual(self.row()["next"], "commit the uncommitted source changes (git status), "
                                             f"then /data-request:analyse {SQL} to review the SQL")
        r = run(["fingerprint", SQL], self.p.root)  # the step it guards really is refused
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("uncommitted source changes", r.stderr)

    def test_uncommitted_intake_names_the_commit_before_bootstrap(self):
        self.sql(SQL_V1)
        source, imported = self.import_intake()
        self.scope(SQL_V1, assumptions=scope_doc(revision=3)["assumptions"] + imported)
        source.write_text(json.dumps(sidecar("Include adults aged 16 and over.")))  # not committed
        self.assert_rescope(self.row(), "The analyst intake", f"/data-request:analyse {SQL}",
                            pre="commit the uncommitted source changes (git status), then ")

    def test_uncommitted_sql_and_another_source_are_named_together(self):
        self.p.sql("builder.conf", "a=1\n")  # untracked
        self.sql(SQL_V1, commit=False)
        self.scope(sql_sha256=sha(SQL_V1))
        self.assertEqual(self.row()["next"], f"commit {SQL} and the other uncommitted source changes (git status), "
                                             f"then /data-request:analyse {SQL} to review the SQL")

    def test_store_records_are_exempt_and_config_json_is_source(self):
        self.sql(SQL_V1)
        self.scope(SQL_V1)
        self.p.commit("record scope")
        # Review records under the store are exempt, as sr_source_clean exempts them.
        for rel in ("reviews/x/scope.draft.json", "releases/r.json", "templates/extra.md", "ledger.json"):
            path = self.p.root / ".sqlreview" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}")
        self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")
        # config.json is source.
        cfg = self.p.root / ".sqlreview" / "config.json"
        cfg.write_text(cfg.read_text() + "\n")
        self.assertTrue(self.row()["next"].startswith("commit the uncommitted source changes (git status), then "))

    def test_an_uncommitted_amendment_record_is_exempt_for_status_and_fingerprint(self):
        # Review findings 2 and 3: the amendment part-state record is a store record, not source.
        self.sql(SQL_V1)
        self.scope(SQL_V1)
        self.p.commit("record scope")
        path = self.p.root / ".sqlreview" / "amendments" / "ZZTEST-req.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"schemaVersion": 1, "parts": []}')
        self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")  # status exempts it
        r = run(["fingerprint", SQL], self.p.root)  # sr_source_clean exempts it
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_uncommitted_source_above_a_nested_project_root_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = os.path.realpath(tmp)
            git(top, "init", "-q")
            git(top, "config", "user.email", "t@example")
            git(top, "config", "user.name", "t")
            sub = os.path.join(top, "request")
            os.makedirs(sub)
            self.p = Project(sub, git_repo=False, init=False)
            r = run(["init"], self.p.root, env={"SQLREVIEW_ROOT": sub})  # not the git top-level
            self.assertEqual(r.returncode, 0, r.stderr)
            self.sql(SQL_V1)
            self.scope(SQL_V1)
            self.p.commit("nested project")
            self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")
            with open(os.path.join(top, "pins.txt"), "w") as f:
                f.write("x\n")
            self.assertTrue(self.row()["next"].startswith("commit the uncommitted source changes (git status), then "))

    def test_outside_a_git_repository_names_analyse_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.p = Project(tmp, git_repo=False)
            self.p.sql(SQL, SQL_V1)
            self.scope(sql_sha256=sha(SQL_V1))  # no git: bound by hash, not by fingerprint
            self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")

    def test_one_git_call_per_status_run(self):
        for i in range(3):
            self.p.sql(f"r/q{i}.sql", SQL_V1)
            self.p.write_json(f"r__q{i}", "review.json", review_doc(f"r__q{i}", f"r/q{i}.sql"))
        log = self.p.root.parent / f"{self.p.root.name}-git.log"
        shims = self.p.root.parent / f"{self.p.root.name}-shims"
        shims.mkdir()
        real = shutil.which("git")
        (shims / "git").write_text(f'#!/bin/sh\nprintf "git\\n" >> "{log}"\nexec "{real}" "$@"\n')
        (shims / "git").chmod(0o755)
        self.addCleanup(shutil.rmtree, shims, True)
        self.addCleanup(lambda: log.unlink(missing_ok=True))
        r = run(["status", "--json"], self.p.root, env={"PATH": f"{shims}{os.pathsep}{os.environ['PATH']}"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(json.loads(r.stdout)["reviews"]), 3)
        self.assertEqual(log.read_text().split(), ["git"])

    # --- an empty project -------------------------------------------------------------------
    def test_empty_project_names_bootstrap_on_one_line(self):
        text = run(["status"], self.p.root).stdout
        self.assertEqual(text, "no reviews yet\tnext=/data-request:bootstrap <sql path> to scope the first SQL file\n")
        r = run(["status", "--json"], self.p.root)
        doc = json.loads(r.stdout)
        self.assertEqual((doc["reviews"], doc["next"]),
                         ([], "/data-request:bootstrap <sql path> to scope the first SQL file"))

    def test_a_project_with_reviews_has_no_project_next(self):
        self.scope()
        self.assertIsNone(json.loads(run(["status", "--json"], self.p.root).stdout)["next"])

    def test_header_only_change_keeps_the_scope_and_names_analyse(self):
        self.sql(HEADER_V1)
        self.scope(HEADER_V1)
        self.review()
        self.sql(HEADER_V1.replace("original", "corrected"))
        row = self.row()
        self.assertEqual(row["state"], "header-only")
        self.assertEqual(row["next"], f"/data-request:analyse {SQL} to record the header revision of the review")

    # --- review without a scope -------------------------------------------------------------
    def test_no_baseline_names_analyse_update(self):
        self.sql(SQL_V1)
        self.p.write_json(SLUG, "review.json", review_doc(SLUG, SQL))
        row = self.row()
        self.assertEqual(row["state"], "no-baseline")
        self.assertEqual(row["next"], f"/data-request:analyse {SQL} --update")

    def test_current_review_names_explain_resume_or_release(self):
        self.sql(SQL_V1)
        self.review()
        # Without a recorded hand-off the operator run, UAT and hand-off come first (StatusStageOrder).
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)
        self.p.root.joinpath(".sqlreview", "ledger.json").write_text(
            json.dumps({"schemaVersion": 1, "entries": [ledger_entry(handoff=self.handoff())]}))
        self.assertEqual(self.row()["next"], f"/data-request:explain {SQL} to walk the analyst through the review")
        marker = self.p.review_dir(SLUG) / "explain.json"
        base = {"sql_sha256": sha(SQL_V1), "review_revision": 1, "at": "2026-09-30T00:00:00Z", "by": "analyst-login"}
        marker.write_text(json.dumps(dict(base, completed=False, last_step="logic")))
        self.assertEqual(self.row()["next"], f"/data-request:explain {SQL} to resume the walkthrough")
        marker.write_text(json.dumps(dict(base, completed=True, last_step="outputs")))
        self.assertEqual(self.row()["next"],
                         "/data-request:release <candidate ref> after the analyst accepts the explained SQL")
        # A marker for an older snapshot does not count.
        marker.write_text(json.dumps(dict(base, sql_sha256=sha(SQL_V2), completed=True)))
        self.assertEqual(self.row()["next"], f"/data-request:explain {SQL} to walk the analyst through the review")

    # --- analyst intake ---------------------------------------------------------------------
    def import_intake(self):
        source = self.commit_sidecar(sidecar())
        r = run(["intake", str(source), "3"], self.p.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        return source, json.loads(r.stdout)["assumptions"]

    def test_changed_intake_names_bootstrap_to_rescope(self):
        self.sql(SQL_V1)
        source, imported = self.import_intake()
        self.scope(SQL_V1, assumptions=scope_doc(revision=3)["assumptions"] + imported)
        self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")
        self.commit_sidecar(sidecar("Include adults aged 16 and over."))
        self.assert_rescope(self.row(), "The analyst intake", f"/data-request:analyse {SQL}")

    def test_intake_and_sql_changes_are_named_together(self):
        self.sql(SQL_V1)
        source, imported = self.import_intake()
        self.scope(SQL_V1, assumptions=scope_doc(revision=3)["assumptions"] + imported)
        self.review()
        self.sql(SQL_V2)
        self.commit_sidecar(sidecar("Include adults aged 16 and over."))
        self.assert_rescope(self.row(), "The SQL and the analyst intake", f"/data-request:analyse {SQL} --update")

    def test_unreadable_intake_gives_no_signal(self):
        self.sql(SQL_V1)
        source, imported = self.import_intake()
        self.scope(SQL_V1, assumptions=scope_doc(revision=3)["assumptions"] + imported)
        self.commit_sidecar("{not json")
        self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")

    # --- research criteria (schema 2 intake) ------------------------------------------------
    # The criteria fixture's sidecar confirms every criterion at 2026-10-13T01:00:00Z.
    def criteria_scope(self, criteria, status=None, recorded_at="2026-10-14T00:00:00Z", **over):
        """A bound scope over SQL_V1 that owns the criteria, under a schema 2 sidecar."""
        value = criteria_sidecar()
        value["criteria"] = criteria
        self.commit_sidecar(value)
        self.sql(SQL_V1)
        self.scope(SQL_V1, criteria_status=full_status(3) if status is None else status,
                   recorded_at=recorded_at, **over)

    def test_unchanged_criteria_name_analyse(self):
        self.criteria_scope(criteria_sidecar()["criteria"])
        self.assertEqual(self.row()["state"], "scoped")
        self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")

    def test_added_data_element_names_bootstrap_to_rescope(self):
        criteria = criteria_sidecar()["criteria"]
        criteria.append(dict(criteria[-1], id="D3", text="Ward at admission"))
        self.criteria_scope(criteria)
        self.assert_rescope(self.row(), "The analyst intake", f"/data-request:analyse {SQL}")

    def test_withdrawn_inclusion_names_bootstrap_to_rescope(self):
        criteria = criteria_sidecar()["criteria"]
        criteria[1]["withdrawn"] = {"reason": "The researcher dropped the age limit", "at": "2026-10-20"}
        self.criteria_scope(criteria)
        self.assert_rescope(self.row(), "The analyst intake", f"/data-request:analyse {SQL}")

    def test_reworded_criterion_after_the_scope_names_bootstrap(self):
        criteria = criteria_sidecar()["criteria"]
        criteria[1].update(text="Aged 70 and over", confirmed_at="2026-10-20T01:00:00Z")
        self.criteria_scope(criteria)
        self.assert_rescope(self.row(), "The analyst intake", f"/data-request:analyse {SQL}")

    def test_criteria_change_under_a_current_review_names_bootstrap_first(self):
        criteria = criteria_sidecar()["criteria"]
        self.criteria_scope(criteria)
        self.review()
        self.assertEqual(self.row()["state"], "current")
        criteria.append(dict(criteria[-1], id="D3", text="Ward at admission"))
        value = criteria_sidecar()
        value["criteria"] = criteria
        self.commit_sidecar(value)
        self.assert_rescope(self.row(), "The analyst intake", f"/data-request:analyse {SQL} --update")

    def test_criteria_confirmed_before_the_scope_or_without_a_utc_stamp_give_no_signal(self):
        # A row carried from an earlier revision keeps its older confirmation; the scope's own
        # recorded_at is what the criteria are compared with.
        self.criteria_scope(criteria_sidecar()["criteria"])
        for recorded_at in ("2026-10-13T01:00:00Z", "2026-10-13T01:00:00.500Z", "2026-10-13 11:00 +10:00", None):
            with self.subTest(recorded_at=recorded_at):
                self.scope(SQL_V1, criteria_status=full_status(3), recorded_at=recorded_at)
                self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")

    def test_a_scope_without_criteria_status_ignores_the_criteria(self):
        # Only the owning scope carries criteria_status; another scope in the repository leaves it out.
        criteria = criteria_sidecar()["criteria"]
        criteria.append(dict(criteria[-1], id="D3", text="Ward at admission"))
        self.criteria_scope(criteria)
        self.scope(SQL_V1, recorded_at="2026-10-14T00:00:00Z")
        self.assertEqual(self.row()["next"], f"/data-request:analyse {SQL} to review the SQL")

    # --- states without a workflow position -------------------------------------------------
    def test_missing_invalid_draft_and_lifts(self):
        self.p.sql("gone.sql", SQL_V1)
        self.p.write_json("gone", "review.json", review_doc("gone", "gone.sql"))
        run(["snapshot", "gone", "gone.sql"], self.p.root)
        (self.p.root / "gone.sql").unlink()
        self.p.review_dir("broken").joinpath("review.json").write_text("{}")
        self.p.write_json("planned", "scope.draft.json", scope_doc("planned", "planned.sql"))
        self.p.write_json("reviewing", "review.draft.json", review_doc("reviewing", "reviewing.sql"))
        self.p.sql("pipeline.py", 'db.query("SELECT 1")\n')
        doc = ledger()
        draft = self.p.write_json(doc["slug"], "lifts.draft.json", doc)
        self.assertEqual(run(["publish", doc["slug"], "lifts", str(draft)], self.p.root).returncode, 0)
        rows = self.status()
        self.assertEqual({s: (r["state"], r["next"]) for s, r in rows.items()}, {
            "gone": ("missing", "sqlreview.sh move 'gone.sql' <new path> if the SQL moved"),
            "broken": ("invalid", "run sqlreview.sh status --verbose to see why, then repair the documents"),
            "planned": ("draft", "resume /data-request:bootstrap to finish the scope draft"),
            "reviewing": ("draft", "resume /data-request:analyse to finish the review draft"),
            "pipeline.py": ("lifts", "/data-request:lift to close out the lift ledger"),
        })

    # --- output forms -----------------------------------------------------------------------
    def test_text_output_adds_a_next_column_after_lifts(self):
        self.scope()
        text = run(["status"], self.p.root).stdout
        self.assertRegex(text, rf"(?m)^{SLUG}\tscoped\t{SQL}\t3\tlifts=\{{\}}\tnext=/data-request:draft to write {SQL}, "
                               rf"then /data-request:analyse {SQL}$")
        self.assertEqual(len(text.splitlines()), 1)

    def test_preflight_hook_names_the_rescope_step(self):
        self.sql(SQL_V1)
        self.scope(SQL_V1)
        self.sql(SQL_V2)
        self.review()
        self.p.sql("other.sql", SQL_V1)
        self.reviewed("other", "other.sql")
        ctx = decision(run_hook(PREFLIGHT, {"cwd": str(self.p.root)}, env_for()))["additionalContext"]
        lines = ctx.splitlines()
        # One summary line, one line for the review that needs action, then the plugin build line. The
        # plain current review needs no engineer action, so it adds no line.
        self.assertEqual(len(lines), 3, ctx)
        self.assertTrue(lines[2].startswith("Plugin build: data-request "), ctx)
        self.assertIn(f"- next for {SLUG} (current): The SQL changed after scope revision 3: "
                      f"run /data-request:bootstrap {SQL} to publish scope revision 4", lines[1])
        self.assertNotIn("other", ctx)




class StatusStageOrder(StatusNext):
    """The next command follows the stage order after analyse, setup before anything, and the path guard.

    It reuses StatusNext's fixtures. The inherited tests are not run again here.
    """

    def write_ledger(self, *entries):
        path = self.p.root / ".sqlreview" / "ledger.json"
        path.write_text(json.dumps({"schemaVersion": 1, "entries": list(entries)}, indent=2))
        return path

    # --- setup first ------------------------------------------------------------------------
    def test_a_ledger_only_store_is_not_initialised(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Project(tmp, init=False)
            (p.root / ".sqlreview").mkdir()
            (p.root / ".sqlreview" / "ledger.json").write_text(json.dumps({"schemaVersion": 1, "entries": [ledger_entry()]}))
            for args in (["status"], ["status", "--json"]):
                with self.subTest(args=args):
                    r = run(args, p.root)
                    self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
                    self.assertEqual(r.stdout, "")
                    self.assertIn("not initialised", r.stderr)
                    self.assertIn("config.json", r.stderr)
                    self.assertIn("/data-request:setup", r.stderr)
                    self.assertNotIn(tmp, r.stderr)
            # The preflight hook names setup for a ledger-only store even when the project has no SQL yet.
            ctx = decision(run_hook(PREFLIGHT, {"cwd": str(p.root)}, env_for()))["additionalContext"]
            self.assertIn("/data-request:setup", ctx)
            self.assertIn("ledger", ctx)
            self.assertNotIn("has no .sqlreview/ directory", ctx)
            # Setup completes the ledger-only tree, and status then names the first bootstrap.
            self.assertEqual(run(["init"], p.root).returncode, 0)
            self.assertEqual(run(["status"], p.root).returncode, 0)

    # --- after analyse: operator run, UAT and hand-off before explain -----------------------
    def test_current_review_without_a_recorded_handoff_names_the_operator_run_uat_and_handoff(self):
        self.sql(SQL_V1)
        self.review()
        self.assertEqual(self.row()["state"], "current")
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)
        # A ledger entry without a handoff object is no hand-off.
        self.write_ledger(ledger_entry())
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_current_review_with_a_recorded_handoff_names_explain(self):
        self.sql(SQL_V1)
        self.review()
        self.write_ledger(ledger_entry(handoff=self.handoff()))
        self.assertEqual(self.row()["next"], f"/data-request:explain {SQL} to walk the analyst through the review")
        # One ticket covers the whole project, so an artifact that names another SQL file does not unbind it.
        self.write_ledger(ledger_entry(handoff=self.handoff(), stage_evidence=self.evidence("sql/v1/other.sql")))
        self.assertEqual(self.row()["next"], f"/data-request:explain {SQL} to walk the analyst through the review")

    @staticmethod
    def evidence(*paths):
        """Stage evidence whose draft stage records each path as an artifact."""
        stages = ledger_entry()["stage_evidence"]
        stages["draft"] = dict(stages["draft"], artifacts=[{"path": p, "sha256": "0" * 64} for p in paths])
        return stages

    def test_another_tickets_handoff_does_not_count_for_this_review(self):
        self.sql(SQL_V1)
        self.review()
        explain = f"/data-request:explain {SQL} to walk the analyst through the review"
        a, b = "example-org/service-desk#1", "example-org/service-desk#2"
        cases = [
            # No entry names this SQL, so nothing ties a hand-off to this review.
            ("no association", [ledger_entry(ticket=a, handoff=self.handoff()), ledger_entry(ticket=b)], OPERATOR_NEXT),
            # The hand-off belongs to the ticket of another SQL file. This review's ticket has none.
            ("other ticket", [ledger_entry(ticket=a, handoff=self.handoff(), stage_evidence=self.evidence("sql/v1/other.sql")),
                              ledger_entry(ticket=b, stage_evidence=self.evidence(SQL))], OPERATOR_NEXT),
            # A ticket that names this SQL and has no hand-off means the work is not handed off (#600).
            ("one of two", [ledger_entry(ticket=a, handoff=self.handoff(), stage_evidence=self.evidence(SQL)),
                            ledger_entry(ticket=b, stage_evidence=self.evidence(SQL))], OPERATOR_NEXT),
            ("own ticket", [ledger_entry(ticket=a, stage_evidence=self.evidence("sql/v1/other.sql")),
                            ledger_entry(ticket=b, handoff=self.handoff(), stage_evidence=self.evidence(SQL))], explain),
        ]
        for name, entries, want in cases:
            with self.subTest(name):
                self.assertEqual(run(["ledger", "check", str(self.write_ledger(*entries))], self.p.root).returncode, 0)
                self.assertEqual(self.row()["next"], want)

    def test_an_explain_marker_for_the_current_review_keeps_the_walkthrough_steps(self):
        # A walkthrough already started means the hand-off happened before the ledger recorded it.
        self.sql(SQL_V1)
        self.review()
        marker = self.p.review_dir(SLUG) / "explain.json"
        marker.write_text(json.dumps({"sql_sha256": sha(SQL_V1), "review_revision": 1, "at": "2026-09-30T00:00:00Z",
                                      "by": "analyst-login", "completed": False, "last_step": "logic"}))
        self.assertEqual(self.row()["next"], f"/data-request:explain {SQL} to resume the walkthrough")

    def test_open_lift_entries_put_the_lift_close_out_first(self):
        self.sql(SQL_V1)
        self.review()
        doc = ledger()
        doc.update(slug=SLUG, sql_path=SQL)
        doc["lifts"][0]["workaround"]["file"] = SQL
        draft = self.p.write_json(SLUG, "lifts.draft.json", doc)
        r = run(["publish", SLUG, "lifts", str(draft)], self.p.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.row()["state"], "current")
        self.assertEqual(self.row()["next"], "/data-request:lift to close out the open lift entries, then " + OPERATOR_NEXT)
        # A filed entry is closed out, so the stage order resumes.
        lifts = self.p.review_dir(SLUG) / "lifts.json"
        stored = json.loads(lifts.read_text())
        stored["lifts"][0]["status"] = "released"
        lifts.write_text(json.dumps(stored))
        self.assertNotIn("/data-request:lift", self.row()["next"] or "")

    # --- the path guard ---------------------------------------------------------------------
    def test_a_binding_the_path_guard_refuses_names_the_move_first(self):
        for old in ("sql/monthly.sql", "sql/pipeline_a/monthly.sql", "SQL/monthly.sql", "data/monthly.sql"):
            with self.subTest(path=old), tempfile.TemporaryDirectory() as tmp:
                p = Project(tmp)
                p.sql(old, SQL_V1)
                slug = old[:-len(".sql")].replace("/", "__")
                p.write_json(slug, "scope.json", scope_doc(slug, old))
                p.commit("sources")
                rows = {row["slug"]: row for row in json.loads(run(["status", "--json"], p.root).stdout)["reviews"]}
                self.assertEqual(rows[slug]["state"], "scoped")
                self.assertEqual(rows[slug]["next"],
                                 f"{old} is outside a reviewed sql/v<N>/ directory, so the helpers refuse it: "
                                 f"git mv {old} sql/v<N>/<name>_request.sql, then run "
                                 f"sqlreview.sh move '{old}' sql/v<N>/<name>_request.sql")

    def test_a_reviewed_version_directory_keeps_the_usual_next_step(self):
        rel = "sql/v2.1/monthly_request.sql"
        self.sql(SQL_V1, rel=rel)
        self.p.write_json("sql__v2.1__monthly_request", "scope.json", scope_doc("sql__v2.1__monthly_request", rel))
        self.p.commit("scope")
        self.assertEqual(self.row("sql__v2.1__monthly_request")["next"],
                         f"/data-request:bootstrap {rel} to bind the scope to the SQL, then /data-request:analyse {rel}")

    # --- intake change with a draft to come -------------------------------------------------
    def test_an_intake_only_change_offers_the_draft_before_the_rescope(self):
        self.sql(SQL_V1)
        source, imported = self.import_intake()
        self.scope(SQL_V1, assumptions=scope_doc(revision=3)["assumptions"] + imported)
        self.commit_sidecar(sidecar("Include adults aged 16 and over."))
        self.assertEqual(self.row()["next"],
                         f"The analyst intake changed after scope revision 3: run /data-request:bootstrap {SQL} "
                         f"to publish scope revision 4, then /data-request:analyse {SQL}" + INTAKE_DRAFT_HINT)

    def test_a_sql_change_gets_no_draft_hint(self):
        self.sql(SQL_V1)
        self.scope(SQL_V1)
        self.sql(SQL_V2)
        self.assertNotIn("/data-request:draft", self.row()["next"])


# Run only the new tests in StatusStageOrder: the inherited ones already run in StatusNext.
for _name in [n for n in dir(StatusNext) if n.startswith("test_")]:
    if _name not in StatusStageOrder.__dict__:
        setattr(StatusStageOrder, _name, None)
del _name


class HandoffBinding(unittest.TestCase):
    """#600: a hand-off counts only for the review revision and SQL that it handed off."""

    setUp, status, sql, row, fingerprint, reviewed, scope, review, handoff = (
        StatusNext.setUp, StatusNext.status, StatusNext.sql, StatusNext.row, StatusNext.fingerprint,
        StatusNext.reviewed, StatusNext.scope, StatusNext.review, StatusNext.handoff)
    EXPLAIN = f"/data-request:explain {SQL} to walk the analyst through the review"

    @staticmethod
    def evidence(*paths):
        stages = ledger_entry()["stage_evidence"]
        stages["draft"] = dict(stages["draft"], artifacts=[{"path": p, "sha256": "0" * 64} for p in paths])
        return stages

    def two_entries(self, first, second):
        a, b = "example-org/service-desk#1", "example-org/service-desk#2"
        kw = {"stage_evidence": self.evidence(SQL)}
        entries = [ledger_entry(ticket=a, **kw, **({"handoff": first} if first else {})),
                   ledger_entry(ticket=b, **kw, **({"handoff": second} if second else {}))]
        self.write_ledger(*entries)

    def write_ledger(self, *entries):
        path = self.p.root / ".sqlreview" / "ledger.json"
        path.write_text(json.dumps({"schemaVersion": 1, "entries": list(entries)}, indent=2))
        r = run(["ledger", "check", str(path)], self.p.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        return path

    def review_json(self):
        return json.loads((self.p.review_dir(SLUG) / "review.json").read_text())

    def bound(self):
        doc = self.review_json()
        return [{"slug": SLUG, "revision": doc["revision"], "sql_sha256": doc["sql_sha256"]}]

    def send_back_and_revise(self, revision=2, recorded_at="2026-10-02T00:00:00Z"):
        """The analyst sends back. The engineer changes the SQL and publishes the next review revision."""
        self.sql(SQL_V2)
        self.p.write_json(SLUG, "review.json", review_doc(SLUG, SQL, revision=revision, recorded_at=recorded_at,
                                                          **self.fingerprint()))
        r = run(["snapshot", SLUG, SQL], self.p.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.row()["state"], "current")

    def test_a_bound_hand_off_names_explain(self):
        self.sql(SQL_V1)
        self.review()
        self.write_ledger(ledger_entry(handoff=self.handoff(reviews=self.bound())))
        self.assertEqual(self.row()["next"], self.EXPLAIN)

    def test_a_new_review_revision_after_a_bound_hand_off_names_the_operator_run_again(self):
        self.sql(SQL_V1)
        self.review()
        self.write_ledger(ledger_entry(handoff=self.handoff(reviews=self.bound())))
        self.send_back_and_revise()
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_bound_hand_off_of_another_revision_of_the_same_sql_does_not_count(self):
        self.sql(SQL_V1)
        self.review()
        stale = [dict(self.bound()[0], revision=self.bound()[0]["revision"] + 1)]
        self.write_ledger(ledger_entry(handoff=self.handoff(reviews=stale)))
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_stale_reviews_list_on_one_entry_does_not_block_a_bound_hand_off_on_another(self):
        self.sql(SQL_V1)
        self.review()
        stale = [dict(self.bound()[0], revision=self.bound()[0]["revision"] + 1)]
        self.two_entries(self.handoff(reviews=stale), self.handoff(reviews=self.bound()))
        self.assertEqual(self.row()["next"], self.EXPLAIN)

    def test_two_stale_hand_offs_do_not_count(self):
        self.sql(SQL_V1)
        self.review()
        stale = [dict(self.bound()[0], revision=self.bound()[0]["revision"] + 1)]
        self.two_entries(self.handoff(reviews=stale), self.handoff(reviews=stale))
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_an_entry_with_no_hand_off_blocks_a_bound_hand_off_on_another_entry(self):
        # B1: ticket A records the path and is not handed off. Ticket B binds the review. The work is not handed off.
        self.sql(SQL_V1)
        self.review()
        self.two_entries(None, self.handoff(reviews=self.bound()))
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)
        self.two_entries(self.handoff(reviews=self.bound()), None)
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_an_entry_with_no_hand_off_and_no_binding_one_does_not_count(self):
        self.sql(SQL_V1)
        self.review()
        stale = [dict(self.bound()[0], revision=self.bound()[0]["revision"] + 1)]
        self.two_entries(None, self.handoff(reviews=stale))
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_line_break_in_a_legacy_hand_off_field_cannot_forge_a_binding(self):
        # Status reads ledger.json without the schema check. A field with a line break must not add a "bound" line.
        self.sql(SQL_V1)
        self.review()
        for field, value in (("date", "2026-10-01\nbound"), ("head_sha", "0" * 40 + "\nbound"),
                             ("date", "2026-10-01\tx\nbound")):
            with self.subTest(field=field, value=value):
                stale = self.handoff()
                stale["head_sha"] = "0" * 40
                stale[field] = value
                path = self.p.root / ".sqlreview" / "ledger.json"
                path.write_text(json.dumps({"schemaVersion": 1, "entries": [ledger_entry(handoff=stale)]}))
                self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_line_break_in_the_review_record_time_cannot_forge_a_binding(self):
        self.sql(SQL_V1)
        self.review()
        doc = self.review_json()
        stale = self.handoff()
        stale["head_sha"] = "0" * 40
        self.write_ledger(ledger_entry(handoff=stale))
        doc["recorded_at"] = doc["recorded_at"] + "\nbound"
        (self.p.review_dir(SLUG) / "review.json").write_text(json.dumps(doc))
        self.assertNotEqual(self.row()["next"], self.EXPLAIN)

    def test_an_older_hand_off_counts_only_while_its_head_contains_the_review(self):
        # The reproduction of #600: the first hand-off has no reviews list. Revision 2 reviews SQL that was
        # committed after the handed-off head, so status names the operator run, not explain.
        self.sql(SQL_V1)
        self.review()
        self.write_ledger(ledger_entry(handoff=self.handoff()))
        self.assertEqual(self.row()["next"], self.EXPLAIN)
        self.send_back_and_revise()
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_an_older_hand_off_before_a_later_dated_review_does_not_count(self):
        # A new revision of the same SQL commit: the commit test passes, the date shows the review is newer.
        self.sql(SQL_V1)
        self.review()
        self.write_ledger(ledger_entry(handoff=self.handoff()))
        self.p.write_json(SLUG, "review.json", review_doc(SLUG, SQL, revision=2, recorded_at="2026-10-05T00:00:00Z",
                                                          **self.fingerprint()))
        self.assertEqual(self.row()["state"], "current")
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_an_older_hand_off_whose_head_is_not_here_does_not_count(self):
        self.sql(SQL_V1)
        self.review()
        self.write_ledger(ledger_entry(handoff=dict(HANDOFF, head_sha="b" * 40)))
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)
        self.write_ledger(ledger_entry(handoff=dict(HANDOFF, head_sha="commit-the-gate-was-checked-on")))
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def rerecord(self, recorded_at, revision=2):
        # The same SQL commit: only the revision and the record time change, as in a re-review.
        old = self.review_json()
        fp = {k: old[k] for k in ("sql_sha256", "git_commit", "git_dirty") if k in old}
        doc = review_doc(SLUG, SQL, revision=revision, recorded_at=recorded_at, **fp)
        self.p.write_json(SLUG, "review.json", doc)
        self.assertEqual(self.row()["state"], "current")

    def test_a_timestamped_hand_off_compares_the_time_on_the_same_day(self):
        self.sql(SQL_V1)
        self.review()
        stamped = self.handoff(date="2026-10-01T10:00:00Z")
        self.write_ledger(ledger_entry(handoff=stamped))
        self.rerecord("2026-10-01T12:00:00Z")
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)
        self.rerecord("2026-10-01T09:00:00Z")
        self.assertEqual(self.row()["next"], self.EXPLAIN)
        self.rerecord("2026-10-01T10:00:00Z")
        self.assertEqual(self.row()["next"], self.EXPLAIN)

    def test_a_bare_day_hand_off_on_the_recorded_day_counts_only_for_revision_one(self):
        # A legacy hand-off cannot show that it covers a later revision recorded on its own day.
        self.sql(SQL_V1)
        self.review()
        self.write_ledger(ledger_entry(handoff=self.handoff(date="2026-10-01")))
        self.rerecord("2026-10-01T23:00:00Z", revision=1)
        self.assertEqual(self.row()["next"], self.EXPLAIN)
        self.rerecord("2026-10-01T23:00:00Z", revision=2)
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_bare_day_hand_off_before_the_recorded_day_does_not_count(self):
        self.sql(SQL_V1)
        self.review()
        self.write_ledger(ledger_entry(handoff=self.handoff(date="2026-10-01")))
        self.rerecord("2026-10-02T00:00:00Z", revision=1)
        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_bare_day_hand_off_after_the_recorded_day_counts_for_a_later_revision(self):
        self.sql(SQL_V1)
        self.review()
        self.write_ledger(ledger_entry(handoff=self.handoff(date="2026-10-03")))
        self.rerecord("2026-10-02T00:00:00Z", revision=2)
        self.assertEqual(self.row()["next"], self.EXPLAIN)

    def test_a_hand_off_date_that_does_not_parse_does_not_count(self):
        self.sql(SQL_V1)
        self.review()
        for bad in ("TBD", "2026-10-01T10:00:00+10:00", "2026-10-01T10:00:00.5Z", "1 Oct 2026"):
            with self.subTest(date=bad):
                self.write_ledger(ledger_entry(handoff=self.handoff(date=bad)))
                self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_legacy_hand_off_needs_a_readable_recorded_at(self):
        # A review time that cannot be read cannot show that the hand-off came later, for any revision.
        self.sql(SQL_V1)
        self.review()
        for bad in (None, "", "garbage", 5):
            for revision in (1, 2):
                for date in ("2026-12-31", "2026-12-31T00:00:00Z"):
                    with self.subTest(recorded_at=bad, revision=revision, date=date):
                        self.write_ledger(ledger_entry(handoff=self.handoff(date=date)))
                        self.rerecord(bad, revision=revision)
                        self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_timestamp_hand_off_needs_a_later_day_when_recorded_at_is_not_a_strict_timestamp(self):
        self.sql(SQL_V1)
        self.review()
        for recorded in ("2026-09-15T12:00:00.5Z",):
            with self.subTest(recorded_at=recorded):
                self.write_ledger(ledger_entry(handoff=self.handoff(date="2026-09-15T01:00:00Z")))
                self.rerecord(recorded, revision=1)
                self.assertEqual(self.row()["next"], OPERATOR_NEXT)
                self.write_ledger(ledger_entry(handoff=self.handoff(date="2026-09-16T01:00:00Z")))
                self.assertEqual(self.row()["next"], self.EXPLAIN)
                self.write_ledger(ledger_entry(handoff=self.handoff(date="2026-09-15")))
                self.assertEqual(self.row()["next"], self.EXPLAIN)

    def test_a_date_outside_the_calendar_ranges_does_not_count(self):
        self.sql(SQL_V1)
        self.review()
        for bad in ("9999-99-99", "2026-13-01", "2026-00-10", "2026-10-00", "2026-10-32",
                    "9999-99-99T00:00:00Z", "2026-10-02T24:00:00Z", "2026-10-02T00:60:00Z", "2026-10-02T00:00:60Z"):
            with self.subTest(date=bad):
                self.write_ledger(ledger_entry(handoff=self.handoff(date=bad)))
                self.rerecord("2026-10-01T00:00:00Z", revision=1)
                self.assertEqual(self.row()["next"], OPERATOR_NEXT)
        for bad in ("9999-99-99", "2026-13-01", "2026-10-01T24:00:00Z", "2026-10-32T00:00:00Z"):
            with self.subTest(recorded_at=bad):
                self.write_ledger(ledger_entry(handoff=self.handoff(date="9999-12-31")))
                self.rerecord(bad, revision=1)
                self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_recorded_at_with_an_offset_never_lets_a_legacy_hand_off_count(self):
        # A local day with an offset is not a UTC day: 23:00-10:00 on 1 October is 09:00Z on 2 October.
        self.sql(SQL_V1)
        self.review()
        for recorded, revision in (("2026-10-01T23:00:00-10:00", 2), ("2026-09-15T12:00:00+10:00", 1)):
            for date in ("2026-10-02T01:00:00Z", "2026-10-05T01:00:00Z", "2026-10-02", "2026-10-05"):
                with self.subTest(recorded_at=recorded, date=date):
                    self.write_ledger(ledger_entry(handoff=self.handoff(date=date)))
                    self.rerecord(recorded, revision=revision)
                    self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_day_that_is_not_on_the_calendar_does_not_count(self):
        self.sql(SQL_V1)
        self.review()
        for bad in ("2026-02-29", "2026-02-31", "2026-04-31", "2026-02-31T00:00:00Z"):
            with self.subTest(date=bad):
                self.write_ledger(ledger_entry(handoff=self.handoff(date=bad)))
                self.rerecord("2026-02-01T00:00:00Z", revision=1)
                self.assertEqual(self.row()["next"], OPERATOR_NEXT)
        for bad in ("2026-02-31", "2026-02-31T10:00:00Z"):
            with self.subTest(recorded_at=bad):
                self.write_ledger(ledger_entry(handoff=self.handoff(date="2026-03-05")))
                self.rerecord(bad, revision=1)
                self.assertEqual(self.row()["next"], OPERATOR_NEXT)
        with self.subTest(date="2028-02-29"):
            self.write_ledger(ledger_entry(handoff=self.handoff(date="2028-02-29")))
            self.rerecord("2028-02-01T00:00:00Z", revision=1)
            self.assertEqual(self.row()["next"], self.EXPLAIN)

    def test_a_recorded_at_with_trailing_text_does_not_count(self):
        self.sql(SQL_V1)
        self.review()
        self.write_ledger(ledger_entry(handoff=self.handoff(date="2026-09-29T00:00:00Z")))
        for bad in ("2026-09-15T12:00:00junk", "2026-09-15T12:00:00.5Zx", "2026-09-15T12:00:00+1000"):
            with self.subTest(recorded_at=bad):
                self.rerecord(bad, revision=1)
                self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_a_hand_off_object_with_no_fields_counts_as_no_hand_off(self):
        self.sql(SQL_V1)
        self.review()
        path = self.p.root / ".sqlreview" / "ledger.json"
        bound = ledger_entry(ticket="example-org/service-desk#1", stage_evidence=self.evidence(SQL),
                             handoff=self.handoff(reviews=self.bound()))
        empty = dict(ledger_entry(ticket="example-org/service-desk#2", stage_evidence=self.evidence(SQL)), handoff={})
        for entries in ([dict(ledger_entry(), handoff={})], [bound, empty]):
            with self.subTest(entries=len(entries)):
                path.write_text(json.dumps({"schemaVersion": 1, "entries": entries}))
                self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_reviews_that_is_not_an_array_reads_as_unbound(self):
        self.sql(SQL_V1)
        self.review()
        for bad in ("x", None, {"slug": SLUG}):
            with self.subTest(reviews=bad):
                path = self.p.root / ".sqlreview" / "ledger.json"
                path.write_text(json.dumps({"schemaVersion": 1, "entries": [
                    ledger_entry(handoff=dict(self.handoff(), reviews=bad))]}))
                self.assertEqual(self.row()["next"], OPERATOR_NEXT)

    def test_the_earlier_hand_off_stays_as_history_after_the_new_one(self):
        self.sql(SQL_V1)
        self.review()
        first = self.handoff(reviews=self.bound())
        self.send_back_and_revise()
        second = self.handoff(reviews=self.bound(), date="2026-10-03")
        self.write_ledger(ledger_entry(handoff=second, handoff_history=[first]))
        self.assertEqual(self.row()["next"], self.EXPLAIN)


@unittest.skipUnless(shutil.which("jq"), "the ledger check needs jq")
class HandoffSchema(unittest.TestCase):
    def check(self, **extra):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "ledger.json"
            f.write_text(json.dumps({"schemaVersion": 1, "entries": [ledger_entry(**extra)]}))
            return run(["ledger", "check", str(f)], tmp)

    def test_reviews_and_history_are_optional_and_checked(self):
        good = [{"slug": SLUG, "revision": 2, "sql_sha256": "c" * 64}]
        self.assertEqual(self.check(handoff=HANDOFF).returncode, 0)
        self.assertEqual(self.check(handoff=dict(HANDOFF, reviews=good)).returncode, 0)
        self.assertEqual(self.check(handoff=dict(HANDOFF, reviews=good), handoff_history=[HANDOFF]).returncode, 0)
        bad = [[], [{"slug": SLUG, "revision": 2}], [{"slug": SLUG, "revision": "2", "sql_sha256": "c" * 64}],
               [{"slug": SLUG, "revision": 2, "sql_sha256": "C" * 64}], good + good,
               [dict(good[0], note="x")]]
        for reviews in bad:
            with self.subTest(reviews=reviews):
                r = self.check(handoff=dict(HANDOFF, reviews=reviews))
                self.assertEqual(r.returncode, 4, r.stderr)
                self.assertIn("handoff", r.stderr)
        r = self.check(handoff=HANDOFF, handoff_history=[{"pr": "not a ticket"}])
        self.assertEqual(r.returncode, 4)
        self.assertIn("handoff_history", r.stderr)

    def test_a_reviews_item_that_is_not_an_object_names_the_handoff_field(self):
        r = self.check(handoff=dict(HANDOFF, reviews=[1]))
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertIn("handoff", r.stderr)
        self.assertNotIn("unreadable", r.stderr)

    def test_a_history_item_needs_the_fields_of_a_handoff(self):
        for field in ("reviewer", "board_state", "pr", "head_sha", "date"):
            with self.subTest(field=field):
                item = {k: v for k, v in HANDOFF.items() if k != field}
                r = self.check(handoff=HANDOFF, handoff_history=[item])
                self.assertEqual(r.returncode, 4, r.stderr)
                self.assertIn("handoff_history", r.stderr)
        good = [{"slug": SLUG, "revision": 2, "sql_sha256": "c" * 64}]
        self.assertEqual(self.check(handoff=HANDOFF, handoff_history=[dict(HANDOFF, reviews=good)]).returncode, 0)


class HandoffContract(unittest.TestCase):
    def test_the_hand_off_records_its_reviews_and_keeps_history(self):
        root = Path(__file__).resolve().parent.parent / "skills" / "data-request-triage" / "references"
        rst = " ".join((root / "handoff.rst").read_text().split())
        for token in ("Add ``reviews``", "sql_sha256_reviewed", "handoff_history", "Never delete it",
                      "After a send-back", "stage: fix"):
            self.assertIn(token, rst)
        ledger = " ".join((root / "ledger.rst").read_text().split())
        self.assertIn("``handoff.reviews`` is optional", ledger)
        self.assertIn("needs the hand-off head in local history", ledger)
        self.assertIn("a bare-day hand-off on the recorded day does not count", ledger)
        self.assertIn("A slug migration after a hand-off", ledger)
        script = " ".join((root.parent.parent / "data-request-setup" / "scripts" / "sqlreview.sh").read_text().split())
        self.assertIn("needs the hand-off head in local history", script)


class StatusAmendment(unittest.TestCase):
    """An open amendment part (#534) gets one status line: its part ids and the next action."""

    setUp, status, sql, row, fingerprint, reviewed, scope, review = (
        StatusNext.setUp, StatusNext.status, StatusNext.sql, StatusNext.row, StatusNext.fingerprint,
        StatusNext.reviewed, StatusNext.scope, StatusNext.review)

    REC = "enq90177-falls"

    def record(self, parts, name=None):
        path = self.p.root / ".sqlreview" / "amendments" / f"{name or self.REC}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"schemaVersion": 1, "kind": "amendment", "parts": parts}))
        return path

    def part(self, pid, status, **fields):
        return {"id": pid, "status": status, "text": "LEAK-CANARY change", **fields}

    def text(self):
        r = run(["status"], self.p.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_a_handed_off_part_is_named_with_its_next_action(self):
        self.record([self.part("P1", "done", commit="a" * 40), self.part("P2", "handed off")])
        line = [ln for ln in self.text().splitlines() if ln.startswith("amendment ")]
        self.assertEqual(line, [f"amendment {self.REC}\thanded off: P2\tnext=the engineer comments done: P2 <commit> "
                                "or the analyst comments withdrawn: P2 <reason> on the deliverable PR, then "
                                f"/data-request:amend updates .sqlreview/amendments/{self.REC}.json before release"])
        j = json.loads(run(["status", "--json"], self.p.root).stdout)
        self.assertEqual(j["amendments"], [{"record": f".sqlreview/amendments/{self.REC}.json",
                                            "handed_off": ["P2"], "next": line[0].split("next=", 1)[1]}])

    def test_several_open_parts_each_get_a_line_with_their_own_id(self):
        # release.sh prints one next line for each part id, and status does the same.
        self.record([self.part("P2", "handed off"), self.part("P3", "handed off")])
        lines = [ln for ln in self.text().splitlines() if ln.startswith("amendment ")]
        self.assertEqual([ln.split("\t")[1] for ln in lines], ["handed off: P2", "handed off: P3"])
        for part, line in zip(("P2", "P3"), lines):
            self.assertIn(f"comments done: {part} <commit> or the analyst comments withdrawn: {part} <reason>", line)
        self.assertNotIn("P<n>", "".join(lines))
        j = json.loads(run(["status", "--json"], self.p.root).stdout)
        self.assertEqual([a["handed_off"] for a in j["amendments"]], [["P2"], ["P3"]])
        for part, row in zip(("P2", "P3"), j["amendments"]):
            self.assertIn(f"done: {part} <commit>", row["next"])
        self.sql(SQL_V1)
        self.review()
        ctx = decision(run_hook(PREFLIGHT, {"cwd": str(self.p.root)}, env_for()))["additionalContext"]
        self.assertIn(f"(handed off: P2): the engineer comments done: P2 <commit>", ctx)
        self.assertIn(f"(handed off: P3): the engineer comments done: P3 <commit>", ctx)

    def test_closed_records_add_no_line(self):
        self.record([self.part("P1", "done", commit="a" * 40), self.part("P2", "withdrawn", reason="r")])
        text = self.text()
        self.assertNotIn("amendment ", text)
        self.assertEqual(json.loads(run(["status", "--json"], self.p.root).stdout)["amendments"], [])

    def raw_record(self, body, name):
        path = self.p.root / ".sqlreview" / "amendments" / f"{name}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(body)
        return path

    def test_a_record_that_release_refuses_is_named_with_its_fields_and_rules(self):
        # Release holds (exit 11) on each of these, so status names the record, the field and the rule.
        cases = {
            "enq90178-falls": (json.dumps({"schemaVersion": 1, "parts": [self.part("LEAK-CANARY", "handed off")]}),
                              "parts[0].id: must be P<n>"),
            "enq90179-falls": ("{LEAK-CANARY", "(document): not valid JSON"),
            "enq90180-falls": (json.dumps({"schemaVersion": 1, "parts": []}), "parts: must be a nonempty array"),
            "enq90181-falls": ("", "(document): must be one JSON document"),
            "enq90182-falls": (json.dumps({"schemaVersion": 1, "parts": [self.part("P1", "LEAK-CANARY")]}),
                              "parts[0].status: must be done, handed off or withdrawn"),
            "enq90183-falls": (json.dumps({"parts": [self.part("P1", "done", commit="a" * 40)]}),
                              "schemaVersion: must be 1"),
        }
        for name, (body, _) in cases.items():
            self.raw_record(body, name)
        lines = {ln.split("\t")[0]: ln for ln in self.text().splitlines() if ln.startswith("amendment ")}
        for name, (_, finding) in cases.items():
            with self.subTest(name):
                line = lines[f"amendment {name}"]
                self.assertIn(f"\tinvalid: ", line)
                self.assertIn(finding, line)
                self.assertIn(f"next=correct each field named, then /data-request:amend writes the whole record again", line)
                self.assertNotIn("LEAK-C", line)
        j = json.loads(run(["status", "--json"], self.p.root).stdout)
        row = {a["record"]: a for a in j["amendments"]}[".sqlreview/amendments/enq90178-falls.json"]
        self.assertEqual(row["handed_off"], [])
        self.assertEqual(row["invalid"], [{"field": "parts[0].id", "rule": "must be P<n>"}])
        ctx = decision(run_hook(PREFLIGHT, {"cwd": str(self.p.root)}, env_for()))["additionalContext"]
        self.assertIn("- next for .sqlreview/amendments/enq90178-falls.json (invalid: parts[0].id must be P<n>): correct", ctx)
        self.assertNotIn("LEAK-C", ctx)

    def test_a_valid_handed_off_part_and_an_invalid_one_in_one_record_get_both_lines(self):
        self.record([self.part("P1", "handed off"), self.part("P2", "done")])
        lines = [ln for ln in self.text().splitlines() if ln.startswith("amendment ")]
        self.assertEqual([ln.split("\t")[1] for ln in lines],
                         ["handed off: P1", "invalid: parts[1].commit: required for a done part (a commit hash)"])

    def test_a_symlinked_record_is_named_as_release_refuses_it(self):
        target = self.p.root / "elsewhere.json"
        target.write_text(json.dumps({"schemaVersion": 1, "parts": [self.part("P1", "handed off")]}))
        link = self.p.root / ".sqlreview" / "amendments" / f"{self.REC}.json"
        link.parent.mkdir(exist_ok=True)
        link.symlink_to(target)
        lines = [ln for ln in self.text().splitlines() if ln.startswith("amendment ")]
        self.assertEqual([ln.split("\t")[:2] for ln in lines],
                         [[f"amendment {self.REC}", "invalid: (file): must not be a symbolic link"]])
        # A dangling link is not a record: release skips it, so status does too.
        link.unlink()
        link.symlink_to(self.p.root / "no-such-file.json")
        self.assertNotIn("amendment ", self.text())

    def test_a_record_name_prints_only_in_its_allowed_shape(self):
        self.raw_record(json.dumps({"schemaVersion": 1, "parts": [self.part("P1", "handed off")]}), "LEAK-CANARY")
        text = self.text()
        self.assertIn("amendment (invalid name)\thanded off: P1", text)
        self.assertNotIn("LEAK-C", text)

    def test_the_preflight_hook_names_the_open_part(self):
        self.record([self.part("P2", "handed off")])
        for with_review in (False, True):
            with self.subTest(with_review=with_review):
                if with_review:
                    self.sql(SQL_V1)
                    self.review()
                ctx = decision(run_hook(PREFLIGHT, {"cwd": str(self.p.root)}, env_for()))["additionalContext"]
                self.assertIn(f"- next for .sqlreview/amendments/{self.REC}.json (handed off: P2): the engineer "
                              "comments done: P2 <commit>", ctx)
                self.assertNotIn("LEAK-C", ctx)

    def ledger(self, artifacts, stages_done=("intake", "amend")):
        """The triage ledger shows an amendment (the amend stage), with or without its record path."""
        entry = {"ticket": "rdl-service-desk/service-desk#90177", "enquiry": "ENQ90177", "stage": "release",
                 "stages_done": list(stages_done), "evidence_revision": {"ticket": "2026-11-01", "pr": "abc1234"},
                 "stage_evidence": {"intake": {"sources": ["ticket"], "artifacts": []}},
                 "decisions": [], "blockers": [], "depends_on": [], "next_action": "analyst-handle: release",
                 "verification": {"status": "unverified", "commands": [], "at": "2026-11-01"}}
        if "amend" in stages_done:
            entry["stage_evidence"]["amend"] = {"sources": ["pr"], "artifacts": artifacts}
        (self.p.root / ".sqlreview" / "ledger.json").write_text(json.dumps({"schemaVersion": 1, "entries": [entry]}))
        r = run(["ledger", "check", ".sqlreview/ledger.json"], self.p.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    MISSING_NEXT = ("write it from the amendment hand-off comment on the deliverable PR "
                    "(/data-request:amend step 5)")

    def test_a_ledger_amendment_with_no_record_file_is_named(self):
        # Release holds on it, so status and preflight say so before release is tried.
        self.ledger([{"path": f".sqlreview/amendments/{self.REC}.json", "sha256": "0" * 64}])
        lines = [ln for ln in self.text().splitlines() if ln.startswith("amendment ")]
        self.assertEqual(lines, [f"amendment {self.REC}\trecord missing\tnext={self.MISSING_NEXT}"])
        j = json.loads(run(["status", "--json"], self.p.root).stdout)
        self.assertEqual(j["amendments"], [{"record": f".sqlreview/amendments/{self.REC}.json", "handed_off": [],
                                            "next": self.MISSING_NEXT, "missing": True}])
        ctx = decision(run_hook(PREFLIGHT, {"cwd": str(self.p.root)}, env_for()))["additionalContext"]
        self.assertIn(f"- next for .sqlreview/amendments/{self.REC}.json (record missing): {self.MISSING_NEXT}", ctx)

    def test_two_ledger_entries_naming_one_record_give_one_line(self):
        self.ledger([{"path": f".sqlreview/amendments/{self.REC}.json", "sha256": "0" * 64},
                     {"path": f".sqlreview/amendments/{self.REC}.json", "sha256": "1" * 64}])
        store = json.loads((self.p.root / ".sqlreview" / "ledger.json").read_text())
        store["entries"].append(dict(store["entries"][0], ticket="rdl-service-desk/service-desk#90178"))
        (self.p.root / ".sqlreview" / "ledger.json").write_text(json.dumps(store))
        lines = [ln for ln in self.text().splitlines() if ln.startswith("amendment ")]
        self.assertEqual(lines, [f"amendment {self.REC}\trecord missing\tnext={self.MISSING_NEXT}"])
        j = json.loads(run(["status", "--json"], self.p.root).stdout)
        self.assertEqual(len(j["amendments"]), 1)

    def test_a_single_part_amendment_names_no_record_and_adds_no_line(self):
        # A single-part amendment writes no record, so release does not hold on it either.
        self.ledger([])
        self.assertNotIn("amendment ", self.text())

    def test_a_ledger_amendment_with_its_record_or_without_an_amendment_adds_no_line(self):
        self.ledger([{"path": f".sqlreview/amendments/{self.REC}.json", "sha256": "0" * 64}])
        self.record([self.part("P1", "done", commit="a" * 40)])
        self.assertNotIn("amendment ", self.text())
        self.ledger([], stages_done=("intake",))
        self.assertNotIn("amendment ", self.text())
        (self.p.root / ".sqlreview" / "ledger.json").write_text("{LEAK-CANARY")
        text = self.text()
        self.assertNotIn("amendment ", text)
        self.assertNotIn("LEAK-C", text)

    LEDGER_HELD = "release held: .sqlreview/ledger.json: field entries is missing or invalid"
    LEDGER_NEXT = ("from the project root, run git restore --source=HEAD -- .sqlreview/ledger.json when HEAD holds a "
                   "valid copy, otherwise ask the human to repair the file to the schema in "
                   "skills/data-request-triage/references/ledger.rst, then run status again")

    def test_a_ledger_release_holds_on_is_named_with_a_fixed_line(self):
        # Review finding 4: release holds (exit 11) on a ledger with no entries array or bad JSON.
        for label, body in (("bad json", "{LEAK-CANARY"), ("empty", ""), ("no entries", '{"LEAK-CANARY": 1}'),
                            ("entries not a list", '{"entries": "LEAK-CANARY"}')):
            with self.subTest(label):
                (self.p.root / ".sqlreview" / "ledger.json").write_text(body)
                text = self.text()
                self.assertIn(f"ledger\t{self.LEDGER_HELD}\tnext={self.LEDGER_NEXT}", text.splitlines())
                self.assertNotIn("LEAK-C", text)
                j = json.loads(run(["status", "--json"], self.p.root).stdout)
                self.assertEqual(j["amendments"], [{"record": ".sqlreview/ledger.json", "handed_off": [],
                                                    "next": self.LEDGER_NEXT, "ledger_invalid": True}])
                ctx = decision(run_hook(PREFLIGHT, {"cwd": str(self.p.root)}, env_for()))["additionalContext"]
                self.assertIn(f"- next for .sqlreview/ledger.json (release held: ledger entries missing or invalid): "
                              f"{self.LEDGER_NEXT}", ctx)
                self.assertNotIn("LEAK-C", ctx)

    def test_ledger_set_refuses_the_bad_store_and_the_git_restore_hint_clears_the_hold(self):
        # Codex round 1: the old hint named ledger set, which refuses this exact state.
        self.ledger([])
        self.p.commit("valid ledger")
        path = self.p.root / ".sqlreview" / "ledger.json"
        entry = json.loads(path.read_text())["entries"][0]
        for label, body in (("bad json", "{ZZTEST"), ("empty", ""), ("no entries", "{}"), ("not a list", '{"entries": 1}')):
            with self.subTest(label):
                path.write_text(body)
                staged = self.p.root / "entry.json"
                staged.write_text(json.dumps(entry))
                r = run(["ledger", "set", entry["ticket"], str(staged)], self.p.root)
                self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
                self.assertIn("invalid ledger store schema", r.stderr)
                self.assertIn(f"ledger\t{self.LEDGER_HELD}\tnext={self.LEDGER_NEXT}", self.text().splitlines())
                # Follow the restore option the hint names.
                git(self.p.root, "restore", "--source=HEAD", "--", ".sqlreview/ledger.json")
                self.assertNotIn("release held", self.text())

    def test_a_valid_ledger_adds_no_ledger_line(self):
        (self.p.root / ".sqlreview" / "ledger.json").write_text('{"schemaVersion": 1, "entries": []}')
        self.assertNotIn("release held", self.text())



if __name__ == "__main__":
    unittest.main()
