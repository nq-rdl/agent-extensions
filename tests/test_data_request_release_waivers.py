"""CI waivers in the release record (issue #570).

The triage hand-off records a human CI waiver in the ledger (`gate_waivers`) for one check on one head. The
release stage reads those waivers and names them in the release record as `ci_waivers`, so the release does
not see red CI with no record of who accepted it. `release.sh check` validates each entry with the ledger's
rules: one check on one 40-hex head, a human `by`, a GitHub comment URL as `source`, and an issue ticket.
`render` keeps them out of the researcher-facing body.
"""

import json
import re
import unittest

from test_data_request_release import REPO, RELEASE, record, run, violations

WAIVER = {"check": "Unit tests", "head_sha": "b" * 40, "issue": "example-org/child-repo#7",
          "by": "engineer-login", "at": "2026-12-01",
          "source": "https://github.com/example-org/child-repo/pull/3#issuecomment-123"}
SKILL = REPO / "skills/data-request-release/SKILL.md"
LEDGER_JQ = REPO / "skills/data-request-setup/scripts/sqlreview-ledger.jq"


class CiWaivers(unittest.TestCase):
    def assertViolation(self, doc, fragment):
        code, out = violations(doc)
        self.assertEqual(code, 4, out)
        self.assertIn(fragment, out)

    def test_a_record_without_ci_waivers_is_still_valid(self):
        code, out = violations(record())
        self.assertEqual(code, 0, out)

    def test_a_valid_waiver_passes(self):
        code, out = violations(record(ci_waivers=[WAIVER]))
        self.assertEqual(code, 0, out)

    def test_each_rule_is_named(self):
        cases = [({"by": "claude"}, "ci_waivers[0]: by must be a human login"),
                 ({"by": "x[bot]"}, "ci_waivers[0]: by must be a human login"),
                 ({"by": "a@example.org"}, "ci_waivers[0]: by must be a human login"),
                 ({"head_sha": "b" * 12}, "ci_waivers[0]: head_sha must be a full commit hash"),
                 ({"source": "https://example.org/x"}, "ci_waivers[0]: source must be a GitHub comment URL"),
                 ({"issue": "7"}, "ci_waivers[0]: issue must be owner/repo#n"),
                 ({"check": ""}, "ci_waivers[0]: check is empty"),
                 ({"at": ""}, "ci_waivers[0]: at is empty"),
                 ({"check": "a\tb"}, "ci_waivers[0]: no field may hold a tab or a line break")]
        for change, fragment in cases:
            with self.subTest(change=change):
                self.assertViolation(record(ci_waivers=[{**WAIVER, **change}]), fragment)

    def test_shape_rules(self):
        self.assertViolation(record(ci_waivers={}), "ci_waivers must be an array")
        self.assertViolation(record(ci_waivers=[{**WAIVER, "reason": "x"}]),
                             "ci_waivers[0]: keys must be at, by, check, head_sha, issue and source")
        self.assertViolation(record(ci_waivers=[WAIVER, WAIVER]), "ci_waivers: a check and head appear twice")

    def test_render_keeps_waivers_out_of_the_researcher_body(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "release.json"
            f.write_text(json.dumps(record(ci_waivers=[WAIVER])))
            r = run(RELEASE, ["render", str(f)], tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("Unit tests", r.stdout)
            self.assertNotIn("issuecomment", r.stdout)

    def test_the_human_rule_matches_the_ledger(self):
        pattern = r'IN\(("[^)]*")\)'
        ledger = re.search(pattern, LEDGER_JQ.read_text().split("def human:")[1]).group(1)
        release = re.search(pattern, RELEASE.read_text().split("def ci_human:")[1]).group(1)
        self.assertEqual(release, ledger)


class Contract(unittest.TestCase):
    def test_release_reads_and_records_the_waivers(self):
        text = " ".join(SKILL.read_text().split())
        for token in ('sqlreview.sh" ledger waivers "$TICKET" "<hand-off head>"', "`ci_waivers`",
                      "A `lapsed` row", "Name each waiver to the analyst"):
            with self.subTest(token=token):
                self.assertIn(token, text)


if __name__ == "__main__":
    unittest.main()
