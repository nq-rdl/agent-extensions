"""Tests for the SkillSpector OWASP Agentic Skills Top 10 classification.

``tools/skillspector/merge-sarif.sh`` merges the per-skill SARIF reports from
``scan.sh`` and tags every rule and result with its OWASP AST risk from
``tools/skillspector/owasp-ast10.json``; ``owasp-summary.sh`` renders the CI
job-summary table. Both are exercised here on fixture reports, so no Docker or
SkillSpector image is needed. Requires ``jq`` (as the scripts do).
"""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools" / "skillspector"
MAP = json.loads((TOOLS / "owasp-ast10.json").read_text())


def result(rule_id, uri="SKILL.md", suppressed=False):
    r = {
        "ruleId": rule_id,
        "level": "error",
        "message": {"text": f"{rule_id} finding"},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": uri},
                    "region": {"startLine": 1},
                }
            }
        ],
    }
    if suppressed:
        r["suppressions"] = [{"kind": "external", "justification": "baseline"}]
    return r


def invocation(complete=True, successful=True, reasons=()):
    """A SkillSpector-shaped invocation with completeness and notifications."""
    return {
        "executionSuccessful": successful,
        "toolExecutionNotifications": [
            {
                "message": {"text": reason},
                "level": "warning",
                "locations": [{"physicalLocation": {"artifactLocation": {"uri": "SKILL.md"}}}],
                "properties": {"reasonCode": reason, "fatal": False},
            }
            for reason in reasons
        ],
        "properties": {
            "analysisCompleteness": {
                "isComplete": complete,
                "status": "complete" if complete else "partial",
                "coveragePercent": 100.0 if complete else 50.0,
            }
        },
    }


def report(results, rules=None, invocations=None, column_kind=None):
    driver = {"name": "skillspector", "version": "test"}
    if rules is not None:
        driver["rules"] = [{"id": r, "shortDescription": {"text": r}} for r in rules]
    run = {"tool": {"driver": driver}, "results": results}
    if column_kind:
        run["columnKind"] = column_kind
    if invocations is not None:
        run["invocations"] = invocations
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [run],
    }


@unittest.skipUnless(shutil.which("jq"), "jq is required")
class SkillSpectorOwaspTest(unittest.TestCase):
    def merge(self, reports, expected=()):
        """Write {skill: report} as <skill>.report, merge, and return the SARIF.

        ``expected`` lists the skills scan.sh would pass; empty merges every report.
        """
        with tempfile.TemporaryDirectory() as tmp:
            outdir = Path(tmp) / "out"
            outdir.mkdir()
            for name, body in reports.items():
                text = body if isinstance(body, str) else json.dumps(body)
                (outdir / f"{name}.report").write_text(text)
            dest = Path(tmp) / "merged.sarif"
            subprocess.run(
                [str(TOOLS / "merge-sarif.sh"), str(outdir), str(dest), *expected],
                check=True,
                capture_output=True,
                text=True,
            )
            return json.loads(dest.read_text())

    def summary(self, sarif):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "merged.sarif"
            path.write_text(json.dumps(sarif))
            proc = subprocess.run(
                [str(TOOLS / "owasp-summary.sh"), str(path)],
                check=True,
                capture_output=True,
                text=True,
            )
            return proc.stdout

    def test_mapping_targets_known_risks(self):
        self.assertEqual(sorted(MAP["risks"]), [f"AST{i:02d}" for i in range(1, 11)])
        for table in ("families", "rules"):
            for rule, entry in MAP[table].items():
                with self.subTest(table=table, rule=rule):
                    self.assertIn(entry["risk"], MAP["risks"])
                    self.assertTrue(entry["why"].strip())
        for family in MAP["families"]:
            self.assertRegex(family, r"^[A-Z]+$")

    def test_merge_single_run_prefixed_and_note_level(self):
        merged = self.merge(
            {
                "alpha": report([result("PE2", "scripts/run.sh")], rules=["PE2"]),
                "beta": report([result("SC1")]),
                "broken": "not sarif",
            }
        )
        self.assertEqual(len(merged["runs"]), 1)
        results = merged["runs"][0]["results"]
        uris = [r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for r in results]
        self.assertEqual(uris, ["skills/alpha/scripts/run.sh", "skills/beta/SKILL.md"])
        self.assertEqual({r["level"] for r in results}, {"note"})

    def test_results_and_rules_tagged_with_owasp_risk(self):
        merged = self.merge(
            {
                "alpha": report([result("PE2"), result("TM4"), result("ZZ9")], rules=["PE2"]),
                "beta": report([result("PE2"), result("SC10")], rules=["PE2", "SC10"]),
            }
        )
        run = merged["runs"][0]
        got = {r["ruleId"]: r["properties"]["owasp-ast10"] for r in run["results"]}
        # Family prefix, exact-rule override, multi-digit suffix, and unmapped.
        self.assertEqual(got, {"PE2": "AST03", "TM4": "AST06", "SC10": "AST02", "ZZ9": "unmapped"})
        for r in run["results"]:
            self.assertIn("owasp-ast10/" + r["properties"]["owasp-ast10"], r["properties"]["tags"])

        rules = {r["id"]: r for r in run["tool"]["driver"]["rules"]}
        # Declared descriptors are unioned by id; result-only rule ids get a stub.
        self.assertEqual(sorted(rules), ["PE2", "SC10", "TM4", "ZZ9"])
        self.assertEqual(rules["PE2"]["shortDescription"]["text"], "PE2")
        self.assertEqual(rules["PE2"]["properties"]["tags"], ["owasp-ast10/AST03"])
        self.assertTrue(rules["TM4"]["helpUri"].endswith("/ast06"))
        self.assertNotIn("helpUri", rules["ZZ9"])

    def test_message_carries_the_detail_the_alert_ui_never_reads(self):
        detailed = result("TM1")
        detailed["message"] = {"text": "Tool Parameter Abuse"}
        detailed["properties"] = {
            "confidence": 0.85,
            "explanation": "A destructive command takes a quoted path.\n  Check it.",
            "code_snippet": 'jq --slurpfile rm "$work/x.json"\n  `tick`',
            "remediation": "Quote the path and validate it.",
            "evidence": ["ignored"],
        }
        merged = self.merge({"alpha": report([detailed, result("PE2")], rules=["TM1"])})
        first, plain = merged["runs"][0]["results"]
        self.assertEqual(
            first["message"]["text"],
            "Tool Parameter Abuse (confidence 0.85)\nA destructive command takes a quoted path. Check it."
            "\nMatched: jq --slurpfile rm \"$work/x.json\" 'tick'\nFix: Quote the path and validate it.",
        )
        self.assertEqual(
            first["message"]["markdown"].split("\n\n"),
            [
                "**Tool Parameter Abuse (confidence 0.85)**",
                "A destructive command takes a quoted path. Check it.",
                "Matched: `jq --slurpfile rm \"$work/x.json\" 'tick'`",
                "Fix: Quote the path and validate it.",
            ],
        )
        self.assertNotIn("evidence", first["message"]["text"])
        self.assertEqual(plain["message"], {"text": "PE2 finding"})  # nothing to add: unchanged

    def test_long_detail_is_clipped_and_non_string_detail_ignored(self):
        noisy = result("TM1")
        noisy["properties"] = {"explanation": "x" * 1000, "code_snippet": ["not", "a", "string"], "remediation": 7}
        merged = self.merge({"alpha": report([noisy])})
        text = merged["runs"][0]["results"][0]["message"]["text"]
        self.assertEqual(text.split("\n")[1], "x" * 400 + "…")
        self.assertEqual(len(text.split("\n")), 2)

    def test_mapped_rules_gain_a_description_and_declared_ones_keep_theirs(self):
        merged = self.merge({"alpha": report([result("TM1"), result("ZZ9")], rules=["TM1"])})
        rules = {r["id"]: r for r in merged["runs"][0]["tool"]["driver"]["rules"]}
        self.assertEqual(rules["TM1"]["fullDescription"], {"text": MAP["families"]["TM"]["why"]})
        self.assertEqual(rules["TM1"]["shortDescription"], {"text": "TM1"})
        self.assertNotIn("fullDescription", rules["ZZ9"])
        declared = report([result("TM1")])
        declared["runs"][0]["tool"]["driver"]["rules"] = [{"id": "TM1", "fullDescription": {"text": "scanner text"}}]
        kept = self.merge({"alpha": declared})["runs"][0]["tool"]["driver"]["rules"][0]
        self.assertEqual(kept["fullDescription"], {"text": "scanner text"})

    def test_skillspector_ast10_is_not_owasp_ast10(self):
        # SkillSpector's AST10 is its Python-AST deserialization rule (OWASP AST04).
        merged = self.merge({"alpha": report([result("AST10"), result("AST4")])})
        got = [r["properties"]["owasp-ast10"] for r in merged["runs"][0]["results"]]
        self.assertEqual(got, ["AST04", "AST03"])

    def test_summary_counts_unsuppressed_findings(self):
        merged = self.merge(
            {
                "alpha": report(
                    [result("PE2"), result("EA1"), result("P1", suppressed=True), result("ZZ9")]
                )
            }
        )
        rows = {}
        for line in self.summary(merged).splitlines()[2:]:
            if not line.startswith("| "):
                break
            label, count = [c.strip() for c in line.strip("|").split("|")]
            rows[re.sub(r"^\[(AST\d\d) .*", r"\1", label)] = count
        self.assertEqual(rows["AST01"], "0")  # P1 is suppressed
        self.assertEqual(rows["AST03"], "2")
        self.assertEqual(rows["AST05"], "no SkillSpector rule")
        self.assertEqual(rows[next(k for k in rows if k.startswith("Unmapped"))], "1")

    def test_summary_omits_unmapped_row_when_none(self):
        merged = self.merge({"alpha": report([result("PE2")])})
        self.assertNotIn("Unmapped", self.summary(merged))

    def test_merge_keeps_unicode_column_kind(self):
        # SkillSpector counts columns in code points; without columnKind SARIF
        # consumers assume UTF-16 units and misplace findings after an emoji.
        finding = result("P1")
        finding["locations"][0]["physicalLocation"]["region"].update(
            {"startColumn": 3, "endColumn": 9}
        )
        merged = self.merge(
            {"alpha": report([finding], column_kind="unicodeCodePoints")}
        )
        run = merged["runs"][0]
        self.assertEqual(run["columnKind"], "unicodeCodePoints")
        region = run["results"][0]["locations"][0]["physicalLocation"]["region"]
        self.assertEqual((region["startColumn"], region["endColumn"]), (3, 9))

    def test_merge_omits_column_kind_when_scanner_does(self):
        merged = self.merge({"alpha": report([result("P1")])})
        self.assertNotIn("columnKind", merged["runs"][0])

    def test_merge_keeps_per_skill_invocations(self):
        merged = self.merge(
            {
                "alpha": report([], invocations=[invocation(False, reasons=["static_parse_limit"])]),
                "beta": report([], invocations=[invocation()]),
            }
        )
        invocations = merged["runs"][0]["invocations"]
        self.assertEqual([i["properties"]["skill"] for i in invocations], ["alpha", "beta"])
        self.assertFalse(invocations[0]["properties"]["analysisCompleteness"]["isComplete"])
        note = invocations[0]["toolExecutionNotifications"][0]
        self.assertEqual(
            note["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
            "skills/alpha/SKILL.md",
        )

    def test_summary_reports_incomplete_inspection(self):
        merged = self.merge(
            {
                "alpha": report(
                    [],
                    invocations=[
                        invocation(False, reasons=["static_parse_limit", "static_parse_limit"])
                    ],
                ),
                "beta": report([], invocations=[invocation()]),
                "gamma": report([], invocations=[invocation(successful=False)]),
            }
        )
        out = self.summary(merged)
        self.assertIn("1 of 3 skills fully inspected, 2 incomplete (1 failed)", out)
        self.assertIn("| `alpha` | partial | 50.0% | static_parse_limit ×2 |", out)
        self.assertIn("| `gamma` | failed |", out)
        self.assertNotIn("`beta`", out)

    def test_missing_or_invalid_reports_count_as_failed(self):
        # A scan that raised before writing SARIF must not vanish from the totals.
        merged = self.merge(
            {
                "alpha": report([], invocations=[invocation()]),
                "broken": "not sarif",
            },
            expected=("alpha", "broken", "ghost"),
        )
        invocations = merged["runs"][0]["invocations"]
        self.assertEqual([i["properties"]["skill"] for i in invocations], ["alpha", "broken", "ghost"])
        reasons = [
            i["toolExecutionNotifications"][0]["properties"]["reasonCode"]
            for i in invocations[1:]
        ]
        self.assertEqual(reasons, ["report_invalid", "report_missing"])
        out = self.summary(merged)
        self.assertIn("1 of 3 skills fully inspected, 2 incomplete (2 failed)", out)
        self.assertIn("| `ghost` | failed | 0% | report_missing ×1 |", out)

    def test_valid_report_without_invocations_counts_as_unknown(self):
        # A report with findings but no completeness metadata must not shrink
        # the denominator or read as fully inspected.
        merged = self.merge(
            {
                "alpha": report([result("PE2")]),
                "beta": report([], invocations=[invocation()]),
            }
        )
        invocations = merged["runs"][0]["invocations"]
        self.assertEqual([i["properties"]["skill"] for i in invocations], ["alpha", "beta"])
        self.assertIsNone(invocations[0]["properties"]["analysisCompleteness"]["isComplete"])
        out = self.summary(merged)
        self.assertIn("1 of 2 skills fully inspected, 1 incomplete (0 failed, 1 unknown)", out)
        self.assertIn("| `alpha` | unknown | ? | completeness_unknown ×1 |", out)

    def test_summary_without_any_reports_says_not_reported(self):
        merged = self.merge({})
        self.assertIn("Inspection completeness: not reported", self.summary(merged))


if __name__ == "__main__":
    unittest.main()
