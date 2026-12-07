"""`sqlreview.sh status` stays inside the SessionStart hook's 5-second timeout.

The preflight hook runs `status --json`, and Claude Code stops the hook after 5 seconds without
a message. Most of the cost of status is the processes that it starts for each review folder.
A PATH shim logs each command that status starts, so these tests count processes, not seconds,
and do not depend on the speed of the machine.
"""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path

try:  # `unittest discover -s tests` puts tests/ on sys.path; `-m unittest tests.x` does not
    from test_sql_review_scripts import SCRIPT, SQL_V1, SQL_V2, Project, review_doc, run, scope_doc
    from test_sql_review_hooks import PREFLIGHT, env_for, run_hook
except ModuleNotFoundError:
    from tests.test_sql_review_scripts import SCRIPT, SQL_V1, SQL_V2, Project, review_doc, run, scope_doc
    from tests.test_sql_review_hooks import PREFLIGHT, env_for, run_hook


# Commands that status or its helpers can start. Each one gets a logging shim.
SHIMMED = ("jq", "sha256sum", "shasum", "cat", "mktemp", "rm", "tail", "awk", "sed", "grep", "tr",
           "cut", "dirname", "basename", "bash", "git", "date", "sort", "head", "wc", "mkdir")
# Processes per review folder, measured over three folder shapes (scope and review, stale
# review over a scope, scope only): about 20. Before this test, status started about 136.
MAX_PER_FOLDER = 25


def build(root, units):
    """`units` groups of three folders: a current review with a scope, a stale review with a
    scope, and a bound scope without a review. The SQL is committed and fingerprinted (#505)."""
    root.mkdir(parents=True, exist_ok=True)
    p = Project(str(root))
    folders = [(f"r__{kind}{i}", f"r/{kind}{i}.sql", kind) for i in range(units)
               for kind in ("current", "stale", "scoped")]
    for _, sql, _ in folders:
        p.sql(sql, SQL_V1)
    p.commit("reviewed maintained SQL")
    for slug, sql, kind in folders:
        r = run(["fingerprint", sql], p.root)
        assert r.returncode == 0, r.stderr
        fp = json.loads(r.stdout)
        fp.pop("sql_path")
        p.write_json(slug, "scope.json", scope_doc(slug, sql, revision=2, sql_sha256=fp["sql_sha256"],
                                                   sql_body_sha256=fp["sql_body_sha256"]))
        if kind == "scoped":
            continue
        p.write_json(slug, "review.json", review_doc(slug, sql, **fp))
        r = run(["snapshot", slug, sql], p.root)
        assert r.returncode == 0, r.stderr
    for _, sql, kind in folders:
        if kind == "stale":
            p.sql(sql, SQL_V2)
    p.commit("changed maintained SQL")
    return p


def shim_dir(where, log):
    """A directory of shims that log their own name, then run the real command."""
    where.mkdir()
    for name in SHIMMED:
        real = shutil.which(name)
        if not real:
            continue
        shim = where / name
        shim.write_text(f'#!/bin/sh\nprintf "%s\\n" {name} >> "{log}"\nexec "{real}" "$@"\n')
        shim.chmod(shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return where


class StatusProcessCount(unittest.TestCase):
    def count(self, units, amendments=0):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            p = build(tmp / "project", units)
            for i in range(amendments):  # each record has one handed-off part
                rec = p.root / ".sqlreview" / "amendments" / f"enq{90100 + i}.json"
                rec.parent.mkdir(exist_ok=True)
                rec.write_text(json.dumps({"schemaVersion": 1, "kind": "amendment", "parts": [
                    {"id": "P1", "status": "done", "commit": "a" * 40}, {"id": "P2", "status": "handed off"}]}))
            log = tmp / "spawned.log"
            env = dict(os.environ, PATH=f"{shim_dir(tmp / 'shims', log)}{os.pathsep}{os.environ['PATH']}")
            r = subprocess.run(["bash", str(SCRIPT), "status", "--json"], cwd=p.root, env=env,
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["counts"]["total"], 3 * units)
            return Counter(log.read_text().split()) if log.exists() else Counter()

    def test_processes_per_review_folder_stay_bounded(self):
        one, three = self.count(1), self.count(3)
        per_folder = {name: (three[name] - one[name]) / 6 for name in set(one) | set(three)}
        self.assertLessEqual(sum(per_folder.values()), MAX_PER_FOLDER, per_folder)
        # The two largest costs before the limit: a child bash per review, and a dirname per
        # path component in each symlink check.
        for name in ("bash", "dirname", "basename"):
            self.assertEqual(per_folder.get(name, 0), 0, f"{name} runs once per review folder")

    def test_each_amendment_record_costs_one_jq_read(self):
        none, four = self.count(1), self.count(1, amendments=4)
        extra = {name: four[name] - none[name] for name in set(none) | set(four) if four[name] != none[name]}
        self.assertEqual(extra, {"jq": 4}, "one jq read per amendment record and no other process")


class NormaliseCalls(unittest.TestCase):
    """The normalised fingerprint starts an interpreter (or pixi) per call, so status and release evidence
    must ask for it once per distinct SQL content and never where the exact binding is current (#586)."""

    TALL = "SELECT a\nFROM t\nWHERE b = 1;\n"
    FLAT = "SELECT a FROM t WHERE b = 1;\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)
        self.log = tmp / "normalise.log"
        stub = tmp / "stub.py"
        stub.write_text("import hashlib, re, sys\n"
                        f"open({str(self.log)!r}, 'a').write('x\\n')\n"
                        "t = re.sub(r'\\s+', ' ', sys.stdin.read()).strip()\n"
                        "print(hashlib.sha256(t.encode()).hexdigest(), '0.0.1')\n")
        self.env = {"SQLREVIEW_NORMALISE_CMD": f"python3 {stub}"}
        (tmp / "project").mkdir()
        self.p = Project(str(tmp / "project"))
        self.slugs = [(f"r__q{i}", f"r/q{i}.sql") for i in range(4)]
        for _, sql in self.slugs:
            self.p.sql(sql, self.TALL)
        self.p.commit("reviewed")
        for slug, sql in self.slugs:
            r = run(["fingerprint", sql], self.p.root, env=self.env)
            self.assertEqual(r.returncode, 0, r.stderr)
            fp = json.loads(r.stdout)
            fp.pop("sql_path")
            for kind, make in (("scope", scope_doc), ("review", review_doc)):
                d = self.p.review_dir(slug) / "draft.json"
                d.write_text(json.dumps(make(slug, sql, **fp)))
                r = run(["publish", slug, kind, str(d)], self.p.root, env=self.env)
                self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(run(["snapshot", slug, sql], self.p.root, env=self.env).returncode, 0)
        self.recorded = self.log.read_text().count("x")

    def calls(self):
        return self.log.read_text().count("x") - self.recorded

    def test_status_asks_once_per_distinct_sql_content(self):
        for _, sql in self.slugs:
            self.p.sql(sql, self.FLAT)
        self.p.commit("layout")
        r = run(["status", "--json"], self.p.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        states = {x["state"] for x in json.loads(r.stdout)["reviews"]}
        self.assertEqual(states, {"layout-only"})
        self.assertEqual(self.calls(), 1, "four reviews over identical SQL start the library once")

    def test_status_of_current_reviews_never_asks(self):
        r = run(["status", "--json"], self.p.root, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), 0)

    def test_release_evidence_asks_only_for_an_exact_mismatch(self):
        def evidence():
            e = {k: v for k, v in os.environ.items() if not k.startswith("SQLREVIEW_")}
            e.update(self.env)
            return subprocess.run(["bash", str(SCRIPT.parent / "release.sh"), "evidence", "--no-amend-hold", "HEAD"],
                                  cwd=self.p.root, env=e, capture_output=True, text=True, timeout=120)
        r = evidence()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), 0, "a current exact binding needs no normalised value")
        rows = [x for x in json.loads(r.stdout)["reviews"] if x["kind"] == "review"]
        self.assertTrue(all(x["sql_normalised_sha256_at_ref"] == x["sql_normalised_sha256_reviewed"] for x in rows))
        self.p.sql(self.slugs[0][1], self.FLAT)
        self.p.commit("layout")
        self.assertEqual(evidence().returncode, 10)
        self.assertEqual(self.calls(), 1, "only the one review whose exact hash differs asks")


class PreflightBudget(unittest.TestCase):
    def test_status_past_its_budget_reports_one_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = build(Path(tmp), 1)
            event = {"hook_event_name": "SessionStart", "cwd": str(p.root)}
            r = run_hook(PREFLIGHT, event, env_for(SQLREVIEW_PREFLIGHT_BUDGET="0"))
            self.assertEqual(r.returncode, 0, r.stderr)
            ctx = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
            self.assertEqual(ctx, "SQL Review: status did not finish in the 0-second session-start budget, so this "
                                  "summary is not available. Run sqlreview.sh status to see each review and its "
                                  "next command.")

    def test_status_inside_its_budget_reports_the_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = build(Path(tmp), 1)
            event = {"hook_event_name": "SessionStart", "cwd": str(p.root)}
            for budget in ("30", "not-a-number"):  # an unusable budget falls back to 4 seconds
                r = run_hook(PREFLIGHT, event, env_for(SQLREVIEW_PREFLIGHT_BUDGET=budget))
                ctx = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
                self.assertIn("3 reviews: 1 current, 1 scoped (bootstrap only), 1 stale (r__stale0)", ctx)

    def run_stub(self, body, budget="1"):
        """Run the hook against a stub status helper; return the result and the seconds it took."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            helper = root / "plugin" / "skills" / "setup" / "scripts" / "sqlreview.sh"
            helper.parent.mkdir(parents=True)
            helper.write_text("#!/usr/bin/env bash\n" + body)
            (root / "project").mkdir()
            event = {"hook_event_name": "SessionStart", "cwd": str(root / "project")}
            start = time.monotonic()
            # The hook runs the stub for status (in the event directory, root/project) and for version (in the hook's
            # own working directory). Run the hook in root so a relative write from either call stays in root,
            # which is removed whole.
            r = run_hook(PREFLIGHT, event, env_for(root / "plugin", SQLREVIEW_PREFLIGHT_BUDGET=budget), cwd=root)
            took = time.monotonic() - start
            self.marker_written = (helper.parent / "marker-written").exists()
            self.strays = sorted(p.name for p in root.rglob("pipe:*"))
            return r, took

    def test_status_blocked_in_a_child_is_stopped_at_the_budget(self):
        # Bash defers its TERM trap until the child returns, so signalling only the status shell
        # waited the full 6 seconds; signalling its process group does not.
        for body in ('trap "exit 143" TERM\nsleep 6\n',
                     'bash -c \'trap "" TERM; sleep 6\'\n'):  # a child that ignores TERM gets KILL
            r, took = self.run_stub(body)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("did not finish in the 1-second", json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])
            self.assertLess(took, 4, body)

    @unittest.skipUnless(os.path.exists("/proc/self/fd"), "the stub finds its output file through /proc")
    def test_a_status_that_finished_as_the_budget_expired_is_not_reported_as_a_timeout(self):
        # Review finding 10: the watchdog can create its marker just after status exits. The stub makes that
        # outcome certain: it creates the marker itself, then prints a valid summary and exits 0.
        # Only the status call writes to the hook's output file. The version call writes to a pipe, where readlink
        # gives a relative name such as pipe:[N], so the stub leaves the marker only beside a real absolute file.
        body = ('out="$(readlink "/proc/$$/fd/1")"\n'
                'case "$out" in /*) [ -f "$out" ] && : > "$out.timeout" && : > "$(dirname "$0")/marker-written" ;; esac\n'
                'printf \'%s\\n\' \'{"schemaVersion":2,"reviews":[],"counts":{"total":0},"amendments":[]}\'\nexit 0\n')
        r, _ = self.run_stub(body, budget="30")
        self.assertEqual(self.strays, [], "the stub must not write a marker named after a pipe")
        self.assertTrue(self.marker_written, "the stub never created the marker where the hook looks for it")
        self.assertEqual(r.returncode, 0, r.stderr)
        ctx = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("is initialised (schema 2) with no reviews yet", ctx)
        self.assertNotIn("did not finish", ctx)

    def test_a_status_stopped_by_the_watchdog_is_still_a_timeout(self):
        r, _ = self.run_stub('trap "exit 2" TERM\nsleep 6\n')
        self.assertIn("did not finish in the 1-second", json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_a_descendant_holding_stdout_does_not_hold_the_hook(self):
        # Status has exited, but a background child still has its stdout. Before, the capture
        # pipe stayed open until that child ended.
        r, took = self.run_stub("(sleep 6) &\nexit 0\n", budget="30")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(took, 4)


if __name__ == "__main__":
    unittest.main()
