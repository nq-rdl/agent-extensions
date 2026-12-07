---
name: draft
license: CC-BY-4.0
description: Draft or revise RDL cohort SQL from a defined request and verified source
  mappings, working autonomously on settled requirements or co-developing unresolved
  decisions.
compatibility: RDL cohort SQL; verify target engine/version, dataops schema and query-builder
  column-spec metadata at use time. record_assumption/record_limitation need query-builder
  0.6.0 or later.
metadata:
  repo: https://github.com/nq-rdl/agent-extensions
---

## Codex execution

Before shell examples, set PLUGIN_ROOT to the absolute installed plugin directory: two parent directories above this SKILL.md’s containing skill directory. Derive it from the loaded file path, never the working directory. This variable is not automatically supplied to ordinary shell tools. Quote it in commands.

Here $ARGUMENTS means the user’s supplied skill arguments. Codex does not populate a shell variable for them. Pass arguments with shell quoting that preserves literal text; never evaluate user text as shell code.

# Data Request — draft

The **Data Engineer** runs draft from the Data Analyst's request and confirmed
intake carried into scope by bootstrap. Preserve analyst upstream decisions and
their actors. Label missing research decisions `Analyst question:` and return
them to the analyst to consult the requester; engineer technical choices do not
replace those answers.

Invoke `$data-request:guardrails` first and apply its **Engineer decisions: proceed and flag**
in `${PLUGIN_ROOT}/skills/guardrails/references/decision-authority.rst`. Arguments: `$ARGUMENTS`.
Use the requested SQL path, existing SQL, request and any supplied scope. Drafting
requires no formal scope/review record. Before writing SQL outside the composition
API, silently publish a lift candidate under the pipeline path, following
`${PLUGIN_ROOT}/skills/setup/references/lifts.rst`. Cite the actual pin,
inspected unit/resolver/tests and shortfall first. No entry means no hand SQL;
leave classification and confirmation for `$data-request:lift` at close-out.

Before you propose any new code, config format, helper or text parser, follow the check-first list in
`${PLUGIN_ROOT}/skills/guardrails/references/library.rst` and name the path you searched.
Every new reference constant cites a probe id or a library default. Do not override a library default
without a probe.
Read `${PLUGIN_ROOT}/skills/guardrails/references/house-conventions.rst` for the test and citation
rules and for who owns each decision. Ward, location and facility sets are cohort decisions for the
analyst. Column naming, read isolation and the form of UAT are engineer decisions: ask for any that the
scope leaves unrecorded.

Use the evidenced grain and requested finer outputs, not the bare answers default;
follow guardrails `references/grain.rst` for source-citing records and drift handling.
Establish the population, exclusions, output grain, anchor, window boundaries and
required columns from explicit instructions or confirmed scope. Consult column-spec
metadata and dataops DDL comments for every field whose interpretation affects the
result; use `$data-request:map` for unresolved source/resolver choices. Verify dialect and
correctness-critical syntax using the canonical docs linked by guardrails.
Apply guardrails **House defaults**: import the recorded `tuh-facility` ruling without a fresh question, tell the engineer
which item you used, and let the engineer override it. Use TUH `00200` unless the request
explicitly changes the cohort's facility set (another facility/HHS/network scope). Reuse one standard assumption from setup's
`tuh-facility` entry, its `upstream` marker and original confirmation per
`${PLUGIN_ROOT}/skills/setup/references/recurring-decisions.rst`; do not duplicate an existing scope item.
Record the same wording/rationale once at the facility-filter logic with `record_assumption`,
including original decision evidence in the SQL header and analyst hand-off. Verify each
system's representation/crosswalk per guardrails `references/sources.rst`; never filter an
ieMR institution directly on `00200`. An unanswered explicit exception gets one analyst
question instead of a runnable TUH-filtered substitute; an answered exception replaces TUH.

**Autonomous:** implement evidenced engineer-owned technical defaults and flag them, without
waiting for analyst approval. Do not attribute an agent default to the engineer. Stop only the
dependent portion for known governance restrictions, cohort expansion, released-output row-count
changes or an unsupported requester-defined measure (clinical, research or business definition)
that changes inclusion or output meaning; name the class and continue independent work.
Do not make the dependent SQL executable by inventing a measure, even at unchanged cohort/grain.
Batch remaining questions with defaults/evidence into one analyst message; keep building on safe defaults.
Deliver only the narrowest supported request; offer extras in hand-off, do not build them.
**Co-develop:** present alternatives and effects to the owning engineer or analyst, obtain the
decision, then proceed and flag. Infer mode if absent. Neither mode manufactures confirmation fields.

When the cohort is researcher-supplied, declare its shape with query-builder's `SuppliedCohort` and join to its
`#` table; the runner loads the file at run time. Never write a cohort value into SQL, comments, specs or
tests (use `example_rows(n)`), and never read the file under `data/00_raw/`. Follow `${PLUGIN_ROOT}/skills/guardrails/references/supplied-cohorts.rst`.
Set `kind` (type `SuppliedKind`) to `reference` or `handoff` only when the pinned query-builder is v0.10.0 or later
and `release.sh runtime` reports `supplied_kinds: yes`. Otherwise stop and report the blocker. Never write the values
into the SQL instead.

Before proposing probes or carrying their evidence into headers, rationale or limitations,
follow **Probe disclosure control** in
`${PLUGIN_ROOT}/skills/guardrails/references/release.rst`.

Before writing, apply guardrails `references/delivery.rst`: estimate each output's
rows from available probe counts at the drafted grain and check text length bands.
Record row/cell-limit risks and near-limit (within 10%) uncertainty as limitations
at the affected logic; put the delivery choice to the engineer, flagged for the
analyst. Do not silently change grain or cut requested text to fit Excel.

When the draft adds, removes or renames an output, or changes a server or a delivery kind, list the
runbook, the data dictionary and the UAT checklist as files to change in the same change. Name each
output with its `-- @extract:` delivery kind (sheet, file or internal). The hand-off runs
`release.sh outputs` and stops on a document that does not match the marked outputs. Pass `--slug` for every handed-off review, as listed by `release.sh evidence`. Without `--slug`, the check reads every review in `.sqlreview/reviews/`. The `reviews` list in the JSON shows which reviews were read. The check reads only marked outputs, so every delivered output needs a `-- @extract:` marker, also for a single output. SQL with no marker stops the hand-off.

Write the requested SQL, preserving unrelated edits. Keep indexed filter columns
bare, transform verified anchors, and use verified encounter/event join keys. Trace
the resulting grain through joins and exclusions. Keep unresolved placeholders out
of executable SQL; if only a partial draft is possible, present it as incomplete
and explain the missing decision before creating a runnable file.
In pipeline or resolver code, record each reading you commit to with
`pipeline.record_assumption(text, rationale=...)` and each accepted weakness with
`pipeline.record_limitation(text, consequence=...)` at the line that introduces it
(guardrails), not in a separate notes file. For a genuinely stated engineer decision,
record `Engineer decision (<login>, <date>), flagged for the data analyst` as the rationale
(or limitation consequence). Use the actual human handle and original date or UTC ISO
instant, never a role label, recorder or inferred approval. Preserve any independently
known decision origin/source. Unknown attribution stays unknown and is walked in analyse.
Include real engineer login/date and decision evidence in the generated SQL header and
analyst hand-off per the shared authority rule.

Copy confirmed scope wording verbatim into each `record_assumption` and `record_limitation` text.
Do not reword it, or the SQL header check fails.

## Commit builder SQL

Builder SQL is generated, so commit it through the scaffold's amend guard:

1. Write the SQL to `sql/v<N>/<name>_request.sql`. The `_request.sql` suffix is the naming rule.
   Then run `bash "${PLUGIN_ROOT}/skills/setup/scripts/sqlreview.sh" lint --notes sql/v<N>/<name>_request.sql`.
   It lints the `record_assumption` and `record_limitation` text in the header. Fix each hit in the builder
   and write the SQL again before you record it. The review gate runs the same rules later.
2. Run `pixi run --environment framework amend record sql/v<N>/<name>_request.sql --builder MODULE:FUNCTION
   --server ALIAS --input FILE` for it. Take `ALIAS` from the server configuration. Without `--server`, the
   guard records the scaffold default alias. Repeat `--input` once for each repo-local input of the builder.
   The guard accepts both being absent, so check them.
3. After any edit to a builder, even a docstring, run `pixi run --environment framework amend regenerate`
   with no argument. It regenerates every generated SQL file at its newest version. Every SQL file that
   imports the builder changes provenance.
4. Commit only after steps 2 and 3, and after the static `$data-request:validate` check passes. A block that
   names missing provenance means step 2 was skipped.

The amend guard checks the commit. The operator's `--builder` run is checked against the recorded SQL only when
`bash "${PLUGIN_ROOT}/skills/setup/scripts/release.sh" runtime` reports that `guarantees.recorded_sql_binding.state` is `yes`.
With `no` or `unknown`, do not tell the operator that the run is bound to the reviewed SQL.

Return the path, implemented cohort definition, evidence locations for mappings and
conversions, and any unresolved limitations. Perform a static check using
`$data-request:validate`; do not execute SQL against a database as part of drafting.
For a formal handoff, proceed to `$data-request:analyse`. Leave existing `.sqlreview/`
snapshots and confirmations untouched: edits to SQL must remain visible as stale
until a fresh review is completed.
Child tests must check item identifier lists and must not pin revision numbers in scope/review records.
