#!/usr/bin/env bash
#
# Usage: merge-sarif.sh <outdir> <dest> [skill ...]
#
# Combine the per-skill SARIF reports (<outdir>/<skill>.report) written by
# scan.sh into a SARIF document with a SINGLE run at <dest>, prepending each finding's
# location with its "skills/<name>/" prefix (SkillSpector emits paths relative to
# the scanned skill dir, e.g. "SKILL.md"). One run is required: the CodeQL
# upload-sarif action rejects multiple runs that share one category.
# SkillSpector references rules only by ruleId string (no ruleIndex), so results
# concatenate directly; the per-skill tool.driver.rules are unioned by id.
# Every result is also downgraded to SARIF level "note" so the code-scanning PR
# check GitHub auto-creates from the upload never gates the PR (see the inline
# comment at the result-collection step below). Per-skill files that are not
# valid SARIF (e.g. an empty report from a failed scan) contribute no findings.
#
# Each rule and result is also classified against the OWASP Agentic Skills Top
# 10 using owasp-ast10.json (exact rule id first, then the id's family prefix):
# results gain properties["owasp-ast10"] (e.g. "AST03", or "unmapped") and an
# "owasp-ast10/<id>" tag; rules gain the same tag and a helpUri to the OWASP
# risk page, so code scanning can filter alerts by OWASP risk.
#
# The scanner's message.text is only the rule's category label (for example
# "Tool Parameter Abuse"), which is all code scanning shows. The detail is kept in
# the result's properties, where the alert UI never reads it, so each result's
# message is rebuilt from explanation, code_snippet and remediation (message.markdown
# for code scanning, message.text as the plain form) and each OWASP-mapped rule gets
# the mapping's one-line reason as its fullDescription. A result with none of those
# properties keeps its message exactly.
#
# The merged run keeps the scanner's columnKind (SkillSpector reports columns in
# Unicode code points; SARIF otherwise assumes UTF-16 code units) and every
# skill's invocations, tagged with properties.skill and with notification
# locations prefixed like findings. Invocations carry executionSuccessful,
# analysisCompleteness and the warnings for files that were only partially
# inspected, which owasp-summary.sh reports. scan.sh passes the skills it
# expected to scan; a skill whose report is missing or not valid SARIF gets a
# failed placeholder invocation, so it still counts as not inspected; a valid
# report without invocations gets an "unknown" completeness placeholder. Without
# skill arguments, every <outdir>/*.report is merged.
#
# Called by scan.sh; standalone so the merge and OWASP classification are
# unit-tested without Docker (tests/test_skillspector_owasp.py). Needs jq.
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "usage: $0 <outdir> <dest> [skill ...]" >&2
  exit 2
fi
OWASP_MAP="$(cd "$(dirname "$0")" && pwd)/owasp-ast10.json"
outdir="$1" dest="$2"
shift 2
if [ "$#" -eq 0 ]; then # no expected skills given: merge whatever reports exist
  for f in "$outdir"/*.report; do
    [ -f "$f" ] && set -- "$@" "$(basename "$f" .report)"
  done
fi
schema="" version="" tool=""
parts="$(mktemp)"
trap 'rm -f "$parts"' EXIT
for name in "$@"; do
  f="$outdir/$name.report"
  if ! jq -e '.runs[0]' "$f" >/dev/null 2>&1; then
    # Missing or non-SARIF report (e.g. the scan raised before writing one):
    # record a failed invocation so the skill is counted as not inspected.
    reason=report_invalid
    [ -f "$f" ] || reason=report_missing
    jq -nc --arg skill "$name" --arg reason "$reason" '{
      rules: [], results: [],
      invocations: [ {
        executionSuccessful: false,
        toolExecutionNotifications: [ {
          message: { text: "SkillSpector produced no valid SARIF report for this skill." },
          level: "warning",
          properties: { reasonCode: $reason } } ],
        properties: { skill: $skill,
          analysisCompleteness: { isComplete: false, status: "failed", coveragePercent: 0 } } } ] }' >>"$parts"
    continue
  fi
  if [ -z "$schema" ]; then # capture the SARIF envelope + tool from the first run
    schema="$(jq -r '."$schema" // empty' "$f")"
    version="$(jq -r '.version // empty' "$f")"
    tool="$(jq -c '.runs[0].tool' "$f")"
  fi
  # Collect this skill's rules and results, prefixing each relative finding
  # location uri and downgrading every result to SARIF level "note". The
  # downgrade is what actually keeps SkillSpector non-gating: uploading the
  # SARIF makes GitHub code scanning auto-create a separate PR check (named
  # "skillspector", owned by the GitHub Advanced Security app) that fails on any
  # *new* "error"-level alert — independent of this workflow's own
  # continue-on-error / informational summary. Emitting every finding at "note"
  # keeps them visible in the Security tab (category "skillspector") as
  # informational alerts without failing the PR check. Real per-skill severity
  # is still surfaced by the terminal scan (the lefthook pre-push hook) and
  # reflected in this script's aggregate exit code.
  jq -c --arg p "skills/$name/" --arg skill "$name" '
    def one_line: if type == "string" then gsub("[\\r\\n\\t ]+"; " ") | sub("^ "; "") | sub(" $"; "") else "" end;
    def clip($n): if length > $n then .[0:$n] + "…" else . end;
    def enriched:
      (.properties // {}) as $p
      | ($p.explanation | one_line | clip(400)) as $why
      | ($p.code_snippet | one_line | gsub("`"; "\u0027") | clip(300)) as $snip
      | ($p.remediation | one_line | clip(300)) as $fix
      | ((.message.text // .ruleId) + (if ($p.confidence | type) == "number" then " (confidence \($p.confidence))" else "" end)) as $head
      | if $why == "" and $snip == "" and $fix == "" then .
        else .message = {
          text: ([ $head, (if $why != "" then $why else empty end),
                   (if $snip != "" then "Matched: " + $snip else empty end),
                   (if $fix != "" then "Fix: " + $fix else empty end) ] | join("\n")),
          markdown: ([ "**" + $head + "**", (if $why != "" then $why else empty end),
                       (if $snip != "" then "Matched: `" + $snip + "`" else empty end),
                       (if $fix != "" then "Fix: " + $fix else empty end) ] | join("\n\n")) } end;
    def prefixed: (. // [])
      | map( if (.physicalLocation.artifactLocation.uri | type) == "string"
             then .physicalLocation.artifactLocation.uri = ($p + .physicalLocation.artifactLocation.uri)
             else . end );
    {
    columnKind: ([ .runs[].columnKind // empty ] | first),
    rules: [ .runs[].tool.driver.rules[]? ],
    results: [ .runs[].results[]?
      | .level = "note"
      | enriched
      | .locations |= prefixed ],
    invocations: ([ .runs[].invocations[]?
      | .properties = ((.properties // {}) + { skill: $skill })
      | if .toolExecutionNotifications
        then .toolExecutionNotifications |= map(if .locations then .locations |= prefixed else . end)
        else . end ]
      # A valid report without invocations (e.g. an older scanner) still
      # counts: its completeness is unknown, never assumed complete.
      | if length > 0 then . else [ {
          executionSuccessful: true,
          toolExecutionNotifications: [ {
            message: { text: "SkillSpector reported no inspection completeness for this skill." },
            level: "warning",
            properties: { reasonCode: "completeness_unknown" } } ],
          properties: { skill: $skill,
            analysisCompleteness: { isComplete: null, status: "unknown" } } } ] end) }' "$f" >>"$parts"
done
[ -n "$schema" ] || schema="https://json.schemastore.org/sarif-2.1.0.json"
[ -n "$version" ] || version="2.1.0"
[ -n "$tool" ] || tool='{"driver":{"name":"skillspector"}}'
jq -n --arg schema "$schema" --arg version "$version" \
  --argjson tool "$tool" --slurpfile parts "$parts" --slurpfile map "$OWASP_MAP" '
  $map[0] as $m
  | def owasp($id):
      ($m.rules[$id] // $m.families[$id | sub("[0-9]+$"; "")]) as $hit
      | if $hit then $hit.risk else "unmapped" end;
    def why($id): ($m.rules[$id] // $m.families[$id | sub("[0-9]+$"; "")]).why;
    def tagged($risk): ((.properties.tags // []) + ["owasp-ast10/" + $risk]) | unique;
  ([ $parts[].results[] ] | map(owasp(.ruleId) as $r
      | .properties = ((.properties // {}) + { "owasp-ast10": $r })
      | .properties.tags = tagged($r))) as $results
  # Union declared rule descriptors with a stub for every ruleId a result
  # uses, so each referenced rule carries its OWASP tag.
  | ([ $parts[].rules[] ] + [ $results[] | { id: .ruleId } ]
      | group_by(.id) | map(add)
      | map(owasp(.id) as $r
          | .properties.tags = tagged($r)
          | if $r == "unmapped" then .
            else .helpUri = ($m.source.pages + "/" + ($r | ascii_downcase))
              | if .fullDescription then . else .fullDescription = { text: why(.id) } end end)) as $rules
  | ([ $parts[].columnKind // empty ] | first) as $columnKind
  | { "$schema": $schema, version: $version,
      runs: [ { tool: ($tool | .driver.rules = $rules), results: $results }
              + (if $columnKind then { columnKind: $columnKind } else {} end)
              + { invocations: [ $parts[].invocations[] ] } ] }' >"$dest"
