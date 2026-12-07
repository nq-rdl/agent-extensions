"""The guard reads record names in lower case only (issue #563).

The store reads lower-case record names only. A write to a record-shaped name in another case would be
allowed with invalid content, and the store would then ignore it. The guard denies such a write with a rule
message and does not validate it. A slug or a release tag keeps its own case. The values here are synthetic.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GUARD = REPO / "hooks" / "data-request-guard.sh"
RULE = "record file names are lower case"
BAD = "ZZTEST not json {"


def decide(rel, content=BAD, tool="Write", store=".sqlreview", fake_tr=None):
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / store).mkdir()
        event = {"tool_name": tool, "cwd": tmp, "tool_input": {"file_path": f"{tmp}/{store}/{rel}", "content": content}}
        env = {k: v for k, v in os.environ.items() if not k.startswith("SQLREVIEW_") and k != "CLAUDE_PLUGIN_ROOT"}
        if fake_tr is not None:
            shim = Path(tmp) / "shim"
            shim.mkdir()
            (shim / "tr").write_text(f"#!/bin/sh\n{fake_tr}\n")
            (shim / "tr").chmod(0o755)
            env["PATH"] = f"{shim}{os.pathsep}{env['PATH']}"
        r = subprocess.run(["bash", str(GUARD)], input=json.dumps(event), text=True, cwd=tmp, capture_output=True,
                           env=env, timeout=60)
    if not r.stdout.strip():
        return "allow", ""
    out = json.loads(r.stdout)["hookSpecificOutput"]
    return out["permissionDecision"], out["permissionDecisionReason"]


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class RecordNameCase(unittest.TestCase):
    def test_a_record_shaped_name_in_another_case_is_denied_with_the_rule(self):
        for rel, canonical in (("reviews/x/REVIEW.JSON", "reviews/<slug>/review.json"),
                               ("reviews/x/Scope.json", "reviews/<slug>/scope.json"),
                               ("releases/v1.0.0/RELEASE.JSON", "releases/<tag>/release.json"),
                               ("reviews/x/EXPLAIN.json", "reviews/<slug>/explain.json"),
                               ("reviews/x/Review.md", "reviews/<slug>/review.md"),
                               ("ledger.JSON", "ledger.json"),
                               ("Config.json", "config.json"),
                               ("Reviews/x/review.json", "reviews/<slug>/review.json")):
            with self.subTest(rel=rel):
                decision, reason = decide(rel)
                self.assertEqual(decision, "deny", reason)
                self.assertIn(RULE, reason)
                self.assertIn(f"write {canonical}", reason)
                self.assertNotIn("ZZTEST", reason)

    def test_a_record_in_a_store_directory_in_another_case_is_denied(self):
        decision, reason = decide("reviews/x/review.json", store=".SQLREVIEW")
        self.assertEqual(decision, "deny", reason)
        self.assertIn(RULE, reason)

    def test_a_slug_and_a_release_tag_keep_their_own_case(self):
        # The case rule applies to the fixed names only, so the usual validation still runs and denies the content.
        for rel in ("reviews/MixedSlug/review.json", "releases/v1.0.0-RC1/release.json"):
            with self.subTest(rel=rel):
                decision, reason = decide(rel)
                self.assertEqual(decision, "deny", reason)
                self.assertNotIn(RULE, reason)

    def test_lower_case_names_are_unchanged(self):
        self.assertEqual(decide("reviews/x/review.draft.json")[0], "allow")
        self.assertEqual(decide("templates/Report.md", content="x")[0], "allow")
        self.assertEqual(decide("reviews/x/Review.Draft.json")[0], "allow")
        decision, reason = decide("reviews/x/review.json")
        self.assertEqual(decision, "deny")
        self.assertNotIn(RULE, reason)
        self.assertEqual(decide("ledger.json")[0], "deny")
        self.assertEqual(decide("config.json")[0], "ask")
        self.assertEqual(decide("reviews/x/review.md")[0], "deny")


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class FoldFailsClosed(unittest.TestCase):
    PATHS = ("reviews/Abc/review.json", "ledger.json", "releases/v1/release.json")

    def test_a_failing_or_silent_tr_denies_instead_of_allowing(self):
        for fake in ("exit 1", "exit 0", "cat >/dev/null"):
            for rel in self.PATHS:
                with self.subTest(fake=fake, rel=rel):
                    decision, reason = decide(rel, fake_tr=fake)
                    self.assertEqual(decision, "deny", reason)
                    self.assertIn("fold", reason)
                    self.assertNotIn(rel, reason)


@unittest.skipUnless(shutil.which("jq"), "the guard needs jq")
class DirectoryAliases(unittest.TestCase):
    def test_a_directory_with_a_trailing_dot_or_blank_is_denied_by_rule(self):
        for rel, store in (("reviews./x/review.json", ".sqlreview"), ("reviews/x/review.json", ".sqlreview."),
                           ("reviews /x/review.json", ".sqlreview"), ("reviews/x/review.json", ".sqlreview ")):
            with self.subTest(rel=rel, store=store):
                decision, reason = decide(rel, store=store)
                self.assertEqual(decision, "deny", reason)
                self.assertIn("may not end in a dot or blank", reason)
                self.assertNotIn("review.json", reason)

    def test_a_normal_write_still_reaches_validation(self):
        decision, reason = decide("reviews/x/review.json")
        self.assertEqual(decision, "deny", reason)
        self.assertNotIn("dot or blank", reason)


if __name__ == "__main__":
    unittest.main()
