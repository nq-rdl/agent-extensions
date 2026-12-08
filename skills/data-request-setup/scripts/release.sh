#!/usr/bin/env bash
# release.sh — evidence and record helper for /data-request:release (#407). The skill drafts the
# researcher-facing release body; this helper answers the questions it must not guess, and checks
# and renders the analyst's record. It writes no file: the skill writes the record, the guard checks it.
# Only environment uses the network: it reads the source comment of an acceptance through the GitHub REST API
# (#570). Evidence reads local refs only: fetch before you run it.
#
#   fetch-command            print the one fetch command for this project, and run nothing: tags
#                            from origin, else the first configured remote, as
#                            git -C '<project root>' fetch --tags <remote>, so it runs from any
#                            directory. With no remote it
#                            prints a comment line that says to skip the fetch and say so. A fetch
#                            never decides a release: run it, report any failure to the human, and
#                            run evidence anyway. Only exit 2 or 11 of evidence stops the release.
#
#   evidence [--no-amend-hold] REF [SLUG...]
#                            does each .sqlreview review apply to the release at REF? JSON
#                            {ref, commit, reviews: [{slug, kind, sql_path, revision, applies,
#                            sql_sha256_reviewed, sql_sha256_at_ref, sql_body_sha256_note, reviewed_commit,
#                            reviewed_commit_in_ref, other_paths_changed_since_review, assumptions,
#                            limitations, open_questions}]}.
#                            The reviews are read from the working tree (the newest record); the SQL
#                            is read from REF, never the working tree. applies:
#                              current         the SQL at REF is the reviewed SQL
#                              header-only     only the leading comment header differs
#                              layout-only     the exact hash differs and the normalised hash (query-builder
#                                              script_fingerprint) is equal: the SQL differs in layout only. The review
#                                              does not apply until the engineer runs sqlreview.sh rebind (exit 10).
#                                              Never reported when the record or the library has no normalised value
#                              changed         the SQL at REF differs: the review is stale for REF
#                              missing-at-ref  REF has no file at sql_path: the review may describe a draft
#                              unreviewed      scope only, no review
#                              unavailable     the reviewed SQL cannot be read from git at the
#                                              review's git_commit, or its SHA differs: reassess
#                              invalid         the record fails sqlreview.sh check
#                            matched_level: "exact" (current), "header-only", "normalised" (layout-only) or null;
#                            sql_normalised_sha256_reviewed/_at_ref and layout_rebinds (each rebind: engineer, time,
#                            old and new sql_sha256 and library versions) say how a rebound record got its binding.
#                            reviewed_commit_in_ref: whether the review's git_commit is an ancestor of
#                            REF (null when the review has none or git cannot tell).
#                            other_paths_changed_since_review: committed paths in the whole repository, outside
#                            sql_path and .sqlreview/, that differ between the review baseline and REF (git_commit, or the first
#                            layout re-bind's from.git_commit, so a re-bind never hides earlier changes). The paths
#                            are relative to the git top-level, also when .sqlreview/ is in a subdirectory
#                            (null when unknown).
#                            SQL can be unchanged while code, pins or exports change (#521).
#                            Amend gate: each .sqlreview/amendments/<request>.json is
#                            {schemaVersion: 1, parts: [{id: "P<n>", status, ...}]}, status
#                            "done" (with commit), "handed off" or "withdrawn" (with reason).
#                            A handed-off part, a done commit that is not verified in REF or a
#                            malformed record holds the release (exit 11, ids and fields on stderr).
#                            A done commit is verified against local refs only: rev-parse --verify
#                            to one full SHA, then merge-base --is-ancestor. Only exit 0 of the last
#                            step verifies. Any other result keeps the part open. A commit that is
#                            missing here gets the next line "run the fetch command, then run
#                            evidence again". A commit that is here but not in REF gets the next
#                            line "release from a ref that contains the commit". Evidence checks
#                            exactly the REF given: a local branch is not updated by a fetch, so
#                            name a remote-tracking ref such as origin/main, or a tag.
#                            An entry of .sqlreview/ledger.json at the amend stage whose artifact
#                            names a record file that does not exist holds too. An empty or
#                            malformed record or ledger holds. --no-amend-hold is for the engineer
#                            hand-off gate: it never exits 11 and reports each open part,
#                            malformed record or missing record on stderr as "amend note:".
#   environment [--ticket TICKET] RUN HEAD
#                            did the execution environment change between the commit of the operator run (RUN)
#                            and the checked hand-off or release head (HEAD)? JSON {run: {ref, commit}, head: {ref,
#                            commit}, run_in_head, status, changes: [{kind, path, from, to}], environment_sha256,
#                            ledger_ok (true or false: the ledger at HEAD passes its check, null: no ledger), acceptance, hold}. The acceptance is read only from the ledger entry of TICKET. Without
#                            --ticket it is read only when the ledger has exactly one entry.
#                            kind: runtime_ref or framework_ref (.copier-answers.yml), answers_unparsed (a value of one of
#                            them that the single-line rule cannot read, such as a quoted or indented key, a flow
#                            mapping or a multi-line value: the blob id of the file),
#                            runtime_pin or framework_pin (the rdl-extract or query-builder line of pyproject.toml
#                            or pixi.toml), pin_unparsed (a manifest that names rdl-extract or query-builder in a
#                            form that the single-line rule cannot read, such as a split or dotted table or a
#                            PEP 508 string, or a triple-quoted string that spans lines: the blob id of that manifest, so any change to it holds). A manifest
#                            that names a pinned package outside a key line, such as in a description string
#                            or a PEP 508 string, is compared as a whole file, so any edit to it holds. The
#                            acceptance path applies. Names match as pip does: case is ignored and a run of
#                            hyphens, underscores or dots is one separator,
#                            lock (pixi.lock, by blob id). Only pyproject.toml and pixi.toml at the project root,
#                            the root pixi.lock and .copier-answers.yml are compared.
#                            from or to is null where the file or key is absent at that commit. status:
#                              unchanged   no execution dependency differs (a docs-only change, for example)
#                              changed     at least one differs: the hold (exit 12)
#                              accepted    changed, and a human acceptance in the ledger at HEAD names RUN and
#                                          the environment_sha256 at HEAD, and its head_sha is HEAD or an
#                                          ancestor of HEAD
#                              unverified  changed, and an acceptance names RUN and the fingerprint, but its source
#                                          comment is not verified: the hold (exit 12). acceptance_source gives
#                                          {state: unverified (the GitHub REST API could not be read) or refuted
#                                          (the comment does not exist, is by another login, or does not name RUN
#                                          and hold accept, accepted, accepts or accepting as a whole word),
#                                          reason}. Every candidate acceptance is tried in order, and the first
#                                          that verifies counts. Offline is never verified
#                              not-pinned  no environment pin was found at either commit, so the environment is
#                                          not compared (exit 0)
#                            environment_sha256 is the fingerprint of the execution dependencies at HEAD, so an
#                            acceptance lapses when they change again. The acceptance is read only from
#                            .sqlreview/ledger.json committed at HEAD (environment_acceptances, see the triage
#                            ledger reference), never from the working tree. A CI waiver (gate_waivers) never
#                            accepts it. The applicability of each review (evidence) and the evidence of the
#                            operator run stay separate questions. Exit 12 on the hold, with the compared
#                            commits, the changed kinds and the next step on stderr.
#   runtime [REF]            which extract runtime does the project at REF (default HEAD) select, and what does it
#                            guarantee? Read only from git at REF, never the work tree, and needs no .sqlreview/. JSON
#                            {ref, commit, layout, template: {source, version, compat}, runtime: {ref, pin, lock,
#                            version}, framework: {ref, pin, lock, version}, execution: {task, command,
#                            framework_command, implementation, shim}, source, guarantees, template_newer_than_runtime,
#                            missing, problems, status}.
#                            layout: packaged (the rdl-extract runtime: a runtime_ref answer, an rdl-extract pin or lock
#                            entry), legacy (no runtime: the runner is scripts/run_extract.py in the project itself) or
#                            unknown. template.version is the _commit answer. runtime.version and framework.version
#                            are the release tag that answers, manifest pin and pixi.lock agree on, else null (pins or
#                            lock entries that differ in any way, a commit pin, or nothing pinned). A lock URL is read
#                            for rev, then tag, then branch, like a manifest pin. lock holds {rev, commit, url, subdirectory}
#                            from pixi.lock. source is where to read the implementation that runs: the runtime's
#                            repository, subdirectory, locked commit and compat.json, or scripts/run_extract.py at REF.
#                            guarantees: each of internal_extract_marker (runtime v0.5.2), supplied_cohort_load
#                            (runtime v0.5.2, framework v0.7.2), supplied_step_handoff (runtime v0.5.9, framework
#                            v0.7.2), supplied_kinds (runtime v0.5.11, framework v0.10.0) and recorded_sql_binding
#                            (runtime v0.5.11) as {state: yes, no or unknown, needs, why}, for the runtime actually
#                            selected, never the template: a newer template with an older runtime does not gain them.
#                            A legacy runner has none of them. Missing or disagreeing metadata gives unknown, never
#                            the newest behaviour: a missing runtime or framework pin or lock gives unknown with the
#                            reason "pin or lock is missing". The extract task is read from a tasks table or a
#                            tasks.extract table with a cmd string. Any other form is a problem. missing names each absent fact (template_version, template_compat,
#                            runtime_ref, runtime_pin, runtime_lock, framework_ref, framework_pin, framework_lock,
#                            extract_task). problems names each disagreement or unreadable form. status: complete
#                            when both are empty, else incomplete (exit 10, with "runtime note:" lines on stderr).
#   amend-check FILE | amend-check --stdin [--name NAME]
#                            validate an amendment part-state record (.sqlreview/amendments/<request>.json),
#                            as the guard does on each Write, with the rules that the amend gate applies:
#                            one JSON object, schemaVersion 1, kind "amendment" when present, parts[]
#                            with a unique id P<n> and a status done (with commit), handed off or
#                            withdrawn (with reason). One "<field>: <rule>" line per violation, exit 4;
#                            "ok" otherwise. Never a value. --name NAME also checks that the record name
#                            has lower-case letters, digits and hyphens, as the guard needs
#   check FILE | check --stdin
#                            validate a release record (.sqlreview/releases/<tag>/release.json):
#                            one violation per line, exit 4. "ok" otherwise. Inside the project,
#                            an approved record without a criteria table fails when the sidecar
#                            at its commit has a live criterion. A kept or pending claim whose
#                            review or scope source cites another revision than the current one
#                            fails an approved record ("approved: C<n>: review <slug> revision <n>
#                            is older than the current revision <m>", or "is newer than") and is a
#                            "held:" line on stderr for a draft (exit 0). Two rules say what
#                            "current" means. A draft is compared with the working-tree reviews,
#                            the newest records. An approved record is compared with the reviews
#                            in git at its own commit, so a published record stays valid after a
#                            later revision. An approved record whose commit is not in this clone
#                            fails (fetch it first, for a shallow clone git fetch --unshallow), and
#                            so does one whose commit is not an ancestor of HEAD or HEAD itself.
#                            A review or scope file that is not a plain file with a whole-number
#                            revision is not skipped: it is a violation for an approved record and
#                            a "held:" line for a draft. A
#                            source with no current record gets a "note:" line and is not compared.
#                            Outside a project a "note:" line says that nothing is compared. If the
#                            revisions cannot be read, an approved record fails. render marks a
#                            held draft claim [held]. A FILE outside a .sqlreview/releases/<tag>/ path
#                            is compared with the project of the current directory
#   candidate FILE | candidate --stdin
#                            is the record's commit a release candidate for a new approval (#608)? The
#                            commit must be the full id: exactly 40 lowercase hexadecimal characters (64 in
#                            a SHA-256 repository). A short id or a name is refused. The candidate is HEAD,
#                            the commit of the record's own tag, the upstream tip of the current branch, or
#                            the remote default branch tip. The upstream counts only when it is a
#                            remote-tracking branch. The default branch counts only when origin/HEAD points
#                            to a remote-tracking branch of origin, else origin/main when origin/HEAD is not
#                            set. If origin/HEAD points elsewhere, there is no default form. The commit must
#                            also be an ancestor of HEAD or HEAD itself. Any other remote-tracking tip is
#                            refused, and the message names each such branch. The tag is shown only when it
#                            is a valid tag name, else "(invalid)". "ok head", "ok tag", "ok upstream" or
#                            "ok default" (exit 0), else one "approved:" line (exit 4).
#                            Replace refs are ignored. A grafts file refuses the check.
#                            The guard runs it for a write that makes a record approved, or that changes
#                            the commit or claims of an approved record
#   render FILE              the paste-ready release body (Markdown) from a valid record; a draft
#                            shows its pending claims and open questions. Before the limitations
#                            comes "## Criteria in this release" (the criteria table), or one line:
#                            "Criteria table held: <reasons>" for a held table, "Criteria are not
#                            itemised for this request." for a record without a criteria object
#   criteria TAG [--fingerprints FILE | --answers-invalid]
#                            the record's `criteria` object (the scaffold's criteria design, release-criteria.jq) from
#                            answers.intake.json and the one scope carrying criteria_status at TAG,
#                            the previous release's record (the greatest earlier stable X.Y.Z whose
#                            .sqlreview/releases/<tag>/release.json is in TAG's tree) and this tag's
#                            working-tree record, whose analyst decisions are kept while a row's
#                            note is unchanged. FILE is validate-answers --fingerprints output for
#                            answers.yaml at TAG; --answers-invalid says that validation failed;
#                            with neither the table is held (fingerprints-unchecked). Prints null
#                            when the criteria are not itemised (no sidecar, a schema 1 sidecar,
#                            or no live criterion at TAG); live criteria with no scope carrying
#                            criteria_status hold the table (no-owning-scope). Runs no Python.
#                            Exit 10 when held.
#   outputs --runbook FILE --dictionary FILE --uat FILE [--slug SLUG]...
#                            output coverage before the hand-off (#568). Reads every `-- @extract: <name>
#                            [file|internal]` marker in the reviewed SQL of each review (the file must be the reviewed
#                            SQL) and the outputs tables of the three documents: Markdown tables with an Output (or
#                            Output name) column and a Delivery (or Delivery kind) column. Every marked output must
#                            appear in each document with its delivery kind: sheet (no flag), file or internal. JSON
#                            {status, reviews: [{slug, outputs}] (one per review read), outputs: [{name, delivery,
#                            slugs}], documents: [{role, path, exists, tables, outputs}], problems}. A missing document,
#                            a document without an outputs table, an omitted, extra or conflicting output, a changed
#                            delivery kind, SQL that is not the reviewed SQL or SQL with no marker (also when other
#                            reviews have markers) is a problem: one "coverage stop: ..." line each on stderr and exit
#                            13. A row whose output cell is not a marker name (a template placeholder) is not read, so a
#                            generated shell does not prove coverage. Unmarked result sets (extract_NN) are not checked.
#                            Every review is read unless --slug SLUG (repeatable) names the reviews handed off. With
#                            --slug, the check reads only the named reviews. An unknown slug is exit 2. A review.json
#                            that is a symlink, or has no sql_path, is a problem. A malformed review.json is exit 2
#                            ("cannot read review"), not a coverage problem. A review directory name outside letters,
#                            digits, _, %, . and - is exit 2. Reading rules: a marker name is case-sensitive and bare
#                            (as in the SQL). The delivery cell is read as a whole, in any case, without surrounding
#                            punctuation or emphasis marks: it must be exactly sheet, file or internal. Emphasis marks
#                            around the output name are ignored, except in a name written as one code span. A table
#                            needs a leading pipe and an Output and Delivery header. Code fences, raw HTML blocks, HTML
#                            comments, table lines indented 4 or more spaces and the text of an escaped pipe (\|) are
#                            not table structure. The SQL must be UTF-8: a UTF-8 BOM is ignored, UTF-16 and line breaks
#                            that the runner reads but this check cannot (a lone CR, VT, FF, 0x1c-0x1e, NEL, U+2028,
#                            U+2029) are exit 2.
#
# -h or --help (alone or after any subcommand) prints this text and exits 0, also outside a project.
# Exit codes: 0 ok · 1 usage · 2 error (unknown ref or slug, no jq or git) · 3 not initialised ·
# 4 invalid record · 10 at least one review does not apply to REF (evidence), or the criteria
# table is held (criteria) · 11 release held by the amend gate (evidence): a part in
# .sqlreview/amendments/*.json is handed off, empty, malformed or done by a commit outside REF.
# The JSON is still printed. 11 takes precedence over 10. --no-amend-hold never gives 11 ·
# 12 the execution environment changed after the operator run and no acceptance names it (environment) ·
# 13 output coverage stops the hand-off (outputs). The JSON is still printed. For runtime, 10 means that a fact is
# missing or disagrees, and the JSON is still printed.
set -u
SR_SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
# shellcheck source=sqlreview-lib.sh
. "$SR_SCRIPT_DIR/sqlreview-lib.sh"
# shellcheck source=sqlreview-lifts.sh
. "$SR_SCRIPT_DIR/sqlreview-lifts.sh"   # for _sr_release_tag, the stable X.Y.Z rule
. "$SR_SCRIPT_DIR/sqlreview-ghsource.sh"   # the source check of the human rule (#570), environment only

help_text() { awk 'NR > 1 && !/^#/ { exit } NR > 1' "$0" | sed 's/^# \{0,1\}//'; }
usage() {
  help_text >&2
  exit 1
}

# Shared jq definitions: record validation and rendering. The criteria table is release-criteria.jq.
RL_JQ='include "sqlreview-identity";
include "sqlreview-noecho";
include "release-criteria";
def str: type == "string" and length > 0;
def arr: if type == "array" then . else [] end;
def kept: .decision == "accepted" or .decision == "reworded";
# A claim sourced from a research criterion is in the criteria table, never repeated under
# "Extraction Assumptions / Important limitations" (FR-018; rc_criterion_claim). $itemised: the
# record has a criteria object; a legacy record keeps every claim.
def limitation_shown($itemised): .section != "assumptions" or ($itemised | not) or (rc_criterion_claim | not);
# A source label is written into an HTML comment of the paste-ready body. A double hyphen, an angle bracket or a
# control character could close the comment and render text or a link. The finding names the field and the rule.
def label_errors($cid):
  ("slug", "item", "path", "ref") as $f
  | if has($f) and .[$f] != null and (.[$f] | type) != "string" then "\($cid): source \($f) must be a string"
    elif (.[$f] | type) == "string" and (.[$f] | test("--|<|>|[\\x00-\\x1f\\x7f]"))
    then "\($cid): source \($f) must not contain --, < or > or control characters"
    else empty end;
def src_kind_errors($cid; $kept; $ev):
  if .kind == "review" then
    if (.slug | str) and (.item | str) and (.revision | type) == "number" then
      if $kept | not then empty
      else . as $s | ([$ev[] | select(.slug == $s.slug)][0]) as $e
        | if $e == null then "\($cid): review \(.slug | safe_slug) is not in evidence"
          elif $e.revision != .revision then
            "\($cid): review \(.slug | safe_slug) revision \(.revision) is not the revision in evidence (\($e.revision))"
          elif $e.applies == "current" or $e.applies == "header-only" then empty
          else "\($cid): review \(.slug | safe_slug) does not apply to the release (\($e.applies)); cite the release files that support the claim, or raise it as a question" end
      end
    else "\($cid): a review source needs slug, item and revision" end
  elif .kind == "scope" then
    if (.slug | str) and (.revision | type) == "number" then empty
    else "\($cid): a scope source needs slug and revision" end
  elif .kind == "file" then
    if (.path | str) and (.ref | str) then empty else "\($cid): a file source needs path and ref" end
  else "\($cid): source kind must be review, scope or file" end;
def src_errors($cid; $kept; $ev):
  if type != "object" then "\($cid): every source must be an object"
  else label_errors($cid), src_kind_errors($cid; $kept; $ev) end;
def claim_errors($ev):
  (.id | safe_id("^C[1-9][0-9]*$")) as $id
  | (if (.id | str) and (.id | test("^C[1-9][0-9]*$")) then empty else "claim id must be C<n>" end),
    (if .section == "summary" or .section == "assumptions" then empty
     else "\($id): section must be summary or assumptions" end),
    (if (.proposed | str) then empty else "\($id): proposed wording is empty" end),
    (if .decision == "pending" or .decision == "accepted" or .decision == "reworded" or .decision == "rejected" then empty
     else "\($id): decision must be pending, accepted, reworded or rejected" end),
    (if .decision == "pending" then empty else
       (if (.decided_by | str) then empty else "\($id): decided_by is required for a decided claim" end),
       (if (.decided_at | str) then empty else "\($id): decided_at is required for a decided claim" end)
     end),
    (if .decision == "accepted" and .final != .proposed then
       "\($id): an accepted claim keeps the proposed wording as final"
     elif .decision == "reworded" and ((.final | str | not) or .final == .proposed) then
       "\($id): a reworded claim needs new final wording"
     elif .decision == "rejected" and .final != null then "\($id): a rejected claim has no final wording"
     elif .decision == "pending" and .final != null then "\($id): a pending claim has no final wording"
     else empty end),
    (if (.sources | type) == "array" and (.sources | length) > 0
     then kept as $k | .sources[] | src_errors($id; $k; $ev)
     else "\($id): sources must be a nonempty array" end);
def question_errors:
  (.id | safe_id("^Q[1-9][0-9]*$")) as $id
  | (if (.id | str) and (.id | test("^Q[1-9][0-9]*$")) then empty else "question id must be Q<n>" end),
    (if (.text | str) then empty else "\($id): text is empty" end),
    (if (.sources | type) == "array" then empty else "\($id): sources must be an array" end),
    (if .resolution == null then empty
     elif (.resolution | str) and (.resolved_by | str) and (.resolved_at | str) then empty
     else "\($id): a resolution needs resolved_by and resolved_at" end);
# CI waivers that the triage hand-off recorded in the ledger (gate_waivers, #570), copied into the record so the
# release names who accepted a red check. The rules are those of the ledger waiver def, without gate and reason.
# ci_human keeps the agent list of sqlreview-ledger.jq human: a test checks that the two lists are equal.
def ci_human: type == "string" and test("\\S") and (contains("@") | not) and (test("\\[bot\\]$") | not) and
  (ascii_downcase | IN("claude", "codex", "copilot", "github-actions", "agent") | not);
def ci_one($w):
  if type != "object" then "\($w): every waiver must be an object"
  elif keys != ["at", "by", "check", "head_sha", "issue", "source"] then
    "\($w): keys must be at, by, check, head_sha, issue and source"
  elif any(.[]; type != "string") then "\($w): every field must be a string"
  elif any(.[]; test("[\\t\\r\\n]")) then "\($w): no field may hold a tab or a line break"
  else
    (if .check | test("\\S") then empty else "\($w): check is empty" end),
    (if .at | test("\\S") then empty else "\($w): at is empty" end),
    (if .head_sha | test("^[0-9a-f]{40}$") then empty else "\($w): head_sha must be a full commit hash" end),
    (if .issue | test("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[1-9][0-9]*$") then empty
     else "\($w): issue must be owner/repo#n" end),
    (if .by | ci_human then empty else "\($w): by must be a human login, not an agent, a bot or an email" end),
    (if .source | test("^https://github\\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(pull|issues)/[1-9][0-9]*#(issuecomment-[0-9]+|pullrequestreview-[0-9]+|discussion_r[0-9]+)$")
     then empty else "\($w): source must be a GitHub comment URL" end)
  end;
def ci_waiver_errors:
  if has("ci_waivers") | not then empty
  elif (.ci_waivers | type) != "array" then "ci_waivers must be an array"
  else
    (.ci_waivers | to_entries | map(.key as $k | {v: .value, e: [.value | ci_one("ci_waivers[\($k)]")]})) as $rows
    | $rows[].e[],
      # A duplicate is looked for only among the entries that pass the shape rules.
      (if [$rows[] | select(.e == []) | .v | [.check, .head_sha]] | (length != (unique | length))
       then "ci_waivers: a check and head appear twice" else empty end)
  end;
# The waivers the ledger holds at the record commit, compared with the record ($ledger is the validated store).
# Each ci_waivers entry must be a gate_waiver of the ledger at the hand-off head, and every waiver of the hand-off
# head must be named. A ticket that is in no entry is an error whenever a comparison is needed: the record names a
# waiver, or the ledger holds any gate_waivers at all. Then an unknown ticket cannot pass without a comparison.
def ci_ident: {check, head_sha, issue, by, at, source};
def ci_ledger_errors($ledger):
  (.ticket | if type == "string" then . else null end) as $t
  | ((.ci_waivers | if type == "array" then . else [] end)) as $cw
  | ([$ledger.entries[] | select(.handoff | type == "object") | select((.gate_waivers // []) | length > 0)
      | .handoff.head_sha as $h | select(any(.gate_waivers[]; .head_sha == $h))] | length > 0) as $held
  | ([$ledger.entries[] | select((.gate_waivers // []) | length > 0)] | length > 0) as $anywaiver
  | ($ledger.entries
     | if $t != null then map(select(.ticket == $t))
       elif length <= 1 then .
       else null end) as $entries
  | ([$ledger.entries[] | select((.gate_waivers // []) | length > 0)
      | select((.handoff | type) != "object" or ((.handoff.head_sha | type == "string" and test("\\A[0-9a-f]{40}\\z")) | not))]
     | length > 0) as $badany
  | if $entries == null then
      (if ($cw | length) > 0 or $held or $badany then "approved: the ledger has several entries, so the record needs ticket" else empty end)
    elif $t != null and ($entries | length) == 0 then
      (if ($cw | length) > 0 or $anywaiver then "approved: the record ticket is not in the ledger" else empty end)
    else
      ([$entries[] | select((.gate_waivers // []) | length > 0)
        | if (.handoff | type) != "object" then "approved: the ledger entry holds gate_waivers without a hand-off"
          elif (.handoff.head_sha | type == "string" and test("\\A[0-9a-f]{40}\\z")) then empty
          else "approved: the hand-off head is not a full commit, so ci_waivers cannot be checked" end]) as $bad
      | ([$entries[] | (.gate_waivers // [])[] | ci_ident]) as $any
      | ([$entries[] | select(.handoff | type == "object") | .handoff.head_sha as $h
          | (.gate_waivers // [])[] | select(.head_sha == $h) | ci_ident]) as $known
      | ([$cw[] | select(type == "object") | ci_ident]) as $named
      | if ($bad | length) > 0 then $bad[] else
        ($cw | to_entries[] | select(.value | type == "object")
         | select(.value | ci_ident as $x | any($known[]; . == $x) | not)
         | if (.value | ci_ident as $x | any($any[]; . == $x))
           then "approved: ci_waivers[\(.key)]: not a waiver at the hand-off head"
           else "approved: ci_waivers[\(.key)]: no matching waiver in the ledger at the record commit" end),
        ($known[] | select(. as $x | any($named[]; . == $x) | not)
         | (if .check | test("[[:cntrl:]]") then "a check" else "check \(.check)" end) as $c
         | "approved: the hand-off waived \($c), and ci_waivers does not name it")
        end
    end;
def ticket_errors:
  if has("ticket") | not then empty
  elif (.ticket | type) == "string" and (.ticket | test("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[1-9][0-9]*$")) then empty
  else "ticket must be owner/repo#n" end;
# A kept or pending claim whose review or scope source cites a revision other than the current record (#589).
# $cur is {review: {slug: revision}, scope: {slug: revision}}, or null when nothing is compared. A value is the
# revision, or "unreadable" for a file that is not a plain file with a whole-number revision. A rejected claim may
# keep its old source. A slug with no current record is not compared (cur_missing names it). Each finding is
# {msg, hint}: an approved record shows msg as a violation, and a draft shows msg and hint as a held line.
def stale_sources($cur):
  if $cur == null or .decision == "rejected" then empty else
    (.id | safe_id("^C[1-9][0-9]*$")) as $cid
    | .sources | arr | .[] | objects | select(.kind == "review" or .kind == "scope")
    | select((.slug | str) and (.revision | type) == "number")
    | ($cur[.kind][.slug]) as $now
    | select($now != null)
    | if $now == "unreadable" then
        {msg: "\($cid): \(.kind) \(.slug | safe_slug) has a current record that cannot be read",
         hint: "fix the review file and check again"}
      elif $now == .revision then empty
      elif .revision < $now then
        {msg: "\($cid): \(.kind) \(.slug | safe_slug) revision \(.revision) is older than the current revision \($now)",
         hint: "re-derive or reword the claim"}
      else
        {msg: "\($cid): \(.kind) \(.slug | safe_slug) revision \(.revision) is newer than the current revision \($now)",
         hint: "check that the record and the reviews come from the same branch",
         approved_hint: "the record is compared with the reviews committed at its commit, so commit the reviews before approval"}
      end
  end;
# An approved record is compared at its own commit ($cur.at_commit). A cited slug with no record there is a violation.
def missing_at_commit($cur):
  if $cur == null or $cur.at_commit != true or .decision == "rejected" then empty else
    (.id | safe_id("^C[1-9][0-9]*$")) as $cid
    | .sources | arr | .[] | objects | select(.kind == "review" or .kind == "scope")
    | select((.slug | str) and (.revision | type) == "number" and $cur[.kind][.slug] == null)
    | "\($cid): \(.kind) \(.slug | safe_slug) has no record at the record commit"
  end;
def cur_missing($cur):
  if $cur == null or $cur.at_commit == true or .decision == "rejected" then empty else
    .id as $cid
    | .sources | arr | .[] | objects | select(.kind == "review" or .kind == "scope")
    | select((.slug | str) and (.revision | type) == "number" and $cur[.kind][.slug] == null)
    | "\($cid | safe_id("^C[1-9][0-9]*$")): \(.kind) \(.slug | safe_slug) has no current record here, so its revision is not compared"
  end;
def stale_claim($cur): [stale_sources($cur)] | length > 0;
def held_lines($cur):
  if type == "object" and .status == "draft" then
    (.claims | arr | .[] | objects | stale_sources($cur) | "held: \(.msg); \(.hint)"),
    (.claims | arr | .[] | objects | cur_missing($cur) | "note: \(.)")
  elif type == "object" then (.claims | arr | .[] | objects | cur_missing($cur) | "note: \(.)")
  else empty end;
def release_errors($cur):
  if type != "object" then "not a JSON object"
  else
    (.evidence | arr) as $ev
    | identity_violations,
      (if .schemaVersion == 1 then empty else "schemaVersion must be 1" end),
      (if .kind == "release" then empty else "kind must be release" end),
      (if (.tag | str) and (.tag | test("^[A-Za-z0-9][A-Za-z0-9._-]*$")) and (.tag | contains("..") | not)
       then empty else "tag must be a release tag name (letters, digits, . _ -)" end),
      (if (.commit | type) == "string" and (.commit | test("^[0-9a-f]{7,64}$")) then empty
       else "commit must be the hash of the tagged commit" end),
      (if .status == "draft" or .status == "approved" then empty else "status must be draft or approved" end),
      (if (.recorded_at | str) and (.recorded_by | str) then empty else "recorded_at and recorded_by are required" end),
      (if (.evidence | type) == "array"
          and all(.evidence[]; type == "object" and (.slug | str) and (.revision | type) == "number" and (.applies | str))
       then empty else "evidence must be an array of {slug, revision, applies} from release.sh evidence" end),
      (if (.questions | type) == "array" then empty else "questions must be an array" end),
      (if (.claims | type) == "array" and (.claims | length) > 0 then empty else "claims must be a nonempty array" end),
      (.claims | arr | .[] | if type == "object" then claim_errors($ev) else "every claim must be an object" end),
      (.questions | arr | .[] | if type == "object" then question_errors else "every question must be an object" end),
      (.claims | arr | map(objects | .id) | group_by(.)[] | select(length > 1) | "duplicate claim id \(.[0] | safe_id("^C[1-9][0-9]*$"))"),
      (.questions | arr | map(objects | .id) | group_by(.)[] | select(length > 1) | "duplicate question id \(.[0] | safe_id("^Q[1-9][0-9]*$"))"),
      (if .status != "approved" then empty else
         (.claims | arr | .[] | objects | select(.decision == "pending") | "approved: \(.id | safe_id("^C[1-9][0-9]*$")) is pending"),
         (.claims | arr | .[] | objects | stale_sources($cur)
            | "approved: \(.msg)\(if .approved_hint then " (" + .approved_hint + ")" else "" end)"),
         (.claims | arr | .[] | objects | missing_at_commit($cur) | "approved: \(.)"),
         (.questions | arr | .[] | objects | select(.resolution == null) | "approved: \(.id | safe_id("^Q[1-9][0-9]*$")) is unresolved"),
         (((.criteria | type) == "object") as $itemised
          | ("summary", "assumptions") as $s
          | if any(.claims | arr | .[] | objects; .section == $s and kept and limitation_shown($itemised)) then empty
            else "approved: no kept claim in \($s)" end)
       end),
      ci_waiver_errors,
      ticket_errors,
      rc_errors
  end;
def src_label:
  if .kind == "review" then "review \(.slug) \(.item) r\(.revision)"
  elif .kind == "scope" then "scope \(.slug)\(if .item then " " + .item else "" end) r\(.revision)"
  else "file \(.path)@\(.ref)" end;
def claim_line($cur):
  "- \(if stale_claim($cur) then "[held] " else "" end)\(if .decision == "pending" then "[pending] " + .proposed else .final end)"
  + " <!-- \(.id): \(.sources | map(src_label) | join("; ")) -->";
def section_lines($s; $cur):
  ((.criteria | type) == "object") as $itemised
  | [.claims[] | select(.section == $s and (kept or .decision == "pending") and limitation_shown($itemised)) | claim_line($cur)]
  | if length == 0 then ["_No claims yet._"] else . end | join("\n");
def render($cur):
  (if .status == "draft"
   then "> **Draft, not approved.** Resolve the pending claims and open questions below before release.\n\n"
   else "" end)
  + "## Extraction Summary\n\n" + section_lines("summary"; $cur) + "\n\n"
  + rc_section
  + "## Extraction Assumptions / Important limitations\n\n" + section_lines("assumptions"; $cur) + "\n"
  + ([.questions[] | select(.resolution == null) | "- \(.id): \(.text)"]
     | if length == 0 then "" else "\n## Open questions (resolve before release)\n\n" + join("\n") + "\n" end);
'

# An approved record with no criteria table, at a commit whose answers.intake.json is a schema 2
# sidecar with a live criterion: `release.sh criteria` gives such a tag a table (held, at worst, as
# no-owning-scope), so null there would tell the researcher "not itemised" falsely (FR-017). Read
# only when the record sits in a .sqlreview/ project whose git history holds its commit; elsewhere
# (a record checked outside its repository) the held table from `criteria` is the gate.
rl_itemised_without_table() { # <record file>; prints the violation, returns 4 when found
  local commit tag root
  commit="$(jq -r 'select(type == "object" and .status == "approved" and .criteria == null) | .commit | strings' "$1" 2>/dev/null)"
  case "$commit" in ""|*[!0-9a-f]*) return 0 ;; esac
  command -v git >/dev/null 2>&1 || return 0
  root="$(sr_find_root)" || return 0
  commit="$(git -C "$root" rev-parse --verify --quiet "$commit^{commit}" 2>/dev/null)" || return 0
  git -C "$root" cat-file -e "$commit:answers.intake.json" 2>/dev/null || return 0
  git -C "$root" show "$commit:answers.intake.json" 2>/dev/null |
    jq -e '.schemaVersion == 2 and any(.criteria | if type == "array" then .[] else empty end;
             type == "object" and .withdrawn == null)' >/dev/null 2>&1 || return 0
  tag="$(jq -r '.tag | strings | select(test("^[A-Za-z0-9][A-Za-z0-9._-]*$"))' "$1" 2>/dev/null)"
  printf 'approved: criteria are itemised at %s; embed the release.sh criteria table\n' "${tag:-the release commit}"
  return 4
}

# The project root of a record at <root>/.sqlreview/releases/<tag>/release.json, so a check run from another
# directory still reads the ledger of the project that holds the record. Prints nothing for any other path.
rl_record_root() { # <record file>
  local f dir base link abs root tagpart n=0
  f="$1"
  # Follow a symlinked record file, then resolve the directory physically, so a path reached through a link maps to its project.
  while [ -L "$f" ] && [ "$n" -lt 20 ]; do
    link="$(readlink "$f")" || return 1
    case "$link" in /*) f="$link" ;; *) f="$(dirname -- "$f")/$link" ;; esac
    n=$((n + 1))
  done
  [ "$n" -lt 20 ] || return 1
  dir="$(cd -P -- "$(dirname -- "$f")" 2>/dev/null && pwd -P)" || return 1
  base="$(basename -- "$f")"
  abs="$dir/$base"
  root="${abs%/.sqlreview/releases/*/release.json}"
  [ "$root" != "$abs" ] && [ -d "$root/.sqlreview" ] || return 1
  tagpart="${abs#"$root"/.sqlreview/releases/}"; tagpart="${tagpart%/release.json}"
  case "$tagpart" in ""|*/*) return 1 ;; esac
  printf '%s\n' "$root"
}

# An approved record checked inside its project (same conditions as rl_itemised_without_table) is compared
# with the ledger: every ci_waivers entry is a ledger waiver at the hand-off head, and every waiver of the
# hand-off head is named (#570). The project is the one that holds the record path, else the one found from
# the current directory. The ledger is the one at the record commit. When that commit is not in this clone,
# the check fails and says to fetch it: the working-tree ledger is never a substitute. A ledger at the commit
# that is not valid also fails. Prints the violations and returns 4 when found. An approved record with a commit
# also fails when no project or no git is found, because the waivers cannot be compared. The record path is
# resolved physically first, so a path reached through a symlink still maps to its project.
rl_ledger_waivers() { # <record file>
  local commit root status led out n rc resolved
  n="$(jq -r 'select(type == "object") | (.ci_waivers | if type == "array" then length else 0 end)' "$1" 2>/dev/null)"
  status="$(jq -r 'select(type == "object") | .status | strings' "$1" 2>/dev/null)"
  [ "$status" = draft ] && return 0
  commit="$(jq -r 'select(type == "object" and .status == "approved") | .commit | strings' "$1" 2>/dev/null)"
  case "$commit" in ""|*[!0-9a-f]*)
    # No usable commit: the shape rules report it, and there is no commit to read the ledger at.
    [ "${n:-0}" -gt 0 ] && printf 'note: ci_waivers were not compared with the ledger\n' >&2
    return 0 ;;
  esac
  if ! command -v git >/dev/null 2>&1; then
    printf 'approved: git is not available, so ci_waivers cannot be checked\n'
    return 4
  fi
  root="$(rl_record_root "$1")" || root="$(sr_find_root)" || root=""
  if [ -z "$root" ]; then
    printf 'approved: no project found for the record, so ci_waivers cannot be checked\n'
    return 4
  fi
  if resolved="$(git -C "$root" rev-parse --verify --quiet "$commit^{commit}" 2>/dev/null)"; then
    commit="$resolved"
  else
    printf 'approved: the record commit is not in this clone, so ci_waivers cannot be checked. Fetch the commit or run git fetch --unshallow\n'
    return 4
  fi
  led="$(mktemp)" || { printf 'approved: ci_waivers cannot be checked: no temporary file\n'; return 4; }
  if ! git -C "$root" cat-file -e "$commit:./.sqlreview/ledger.json" 2>/dev/null; then
    # No ledger at the commit: there is nothing to compare, which is fine only when the record names no waiver.
    if [ "${n:-0}" -gt 0 ]; then out='approved: ci_waivers cannot be checked: no valid ledger at the record commit'
    else out=''; fi
  elif git -C "$root" show "$commit:./.sqlreview/ledger.json" > "$led" 2>/dev/null &&
       jq -e --arg mode store -f "$SR_SCRIPT_DIR/sqlreview-ledger.jq" "$led" >/dev/null 2>&1; then
    out="$(jq -r -L "$SR_SCRIPT_DIR" --slurpfile ledger "$led" "$RL_JQ"' ci_ledger_errors($ledger[0])' "$1" 2>/dev/null)"
    rc=$?
    [ "$rc" -eq 0 ] || out='approved: ci_waivers cannot be checked: the ledger comparison failed'
  else
    out='approved: the ledger at the record commit is not valid, so ci_waivers cannot be checked'
  fi
  rm -f -- "$led"
  [ -z "$out" ] && return 0
  printf '%s\n' "$out"
  return 4
}

# The current revision of every review and scope that a claim cites, as {review: {slug: n}, scope: {slug: n}}. A file that is not a plain
# file with a whole-number revision gets the value "unreadable". For an approved record the reviews are read from git at
# the record's own commit, so a published record stays valid after a later revision. A draft reads the working tree,
# the newest records. $1 is the record file. $2 "quiet" prints no note. Prints null with a note outside a project
# (status 0). Prints null with status 1 when the map fails, status 3 when an approved record commit is not in this
# clone (there is no fallback to the working tree, which could fail a valid historical record), and status 4 when
# it is not an ancestor of HEAD (and not HEAD itself).
rl_current_revisions() {
  local root commit="" crc=0 out='{"review":{},"scope":{},"at_commit":false}' quiet="${2:-}" pairs
  root="$(sr_find_root 2>/dev/null)" || {
    [ "$quiet" = quiet ] || printf 'note: not in a .sqlreview project, so claim revisions are not compared\n' >&2
    printf 'null'; return 0
  }
  commit="$(jq -r 'select(type == "object" and .status == "approved") | .commit | strings' "$1" 2>/dev/null)"
  case "$commit" in ""|*[!0-9a-f]*) commit="" ;; esac
  if [ -n "$commit" ]; then
    command -v git >/dev/null 2>&1 || { printf 'null'; return 5; }
    commit="$(git -C "$root" rev-parse --verify --quiet "$commit^{commit}" 2>/dev/null)" || { printf 'null'; return 3; }
    out='{"review":{},"scope":{},"at_commit":true}'
    git -C "$root" merge-base --is-ancestor "$commit" HEAD 2>/dev/null || crc=$?
    # Status 1 means not an ancestor. Other statuses (no HEAD yet) say nothing useful.
    [ "$crc" -ne 1 ] || { printf 'null'; return 4; }
  fi
  pairs="$(rl_cited_pairs "$1")"
  if [ -n "$commit" ]; then out="$(rl_revisions_at_commit "$root" "$commit" "$out" "$pairs")" || { printf 'null'; return 1; }
  else out="$(rl_revisions_in_tree "$root" "$out" "$pairs")" || { printf 'null'; return 1; }
  fi
  printf '%s' "$out"
}

# $1 is the record file. Prints each review or scope that a claim cites, as "kind<TAB>slug" lines without repeats.
# The map holds only these, because the checks look up nothing else, so a project with many reviews costs the same
# as one with few (#589). A slug that fails the safe-slug rule never matches a record directory, so it is left out.
rl_cited_pairs() {
  local kind slug tab
  tab="$(printf '\t')"
  jq -r '[.claims? | arrays | .[] | objects | .sources? | arrays | .[] | objects
          | select(.kind == "review" or .kind == "scope") | select(.slug | type == "string")
          | [.kind, .slug]] | unique | .[] | @tsv' "$1" 2>/dev/null |
    while IFS="$tab" read -r kind slug; do
      case "$slug" in ""|.|..|*[!A-Za-z0-9_%.-]*) continue ;; esac
      printf '%s\t%s\n' "$kind" "$slug"
    done
}

# <map> then stdin lines "kind<TAB>slug<TAB>revision or unreadable" -> the map with those entries, from one jq process.
# Fails when jq fails.
rl_revisions_merge() {
  jq -nRc --argjson m "$1" '
    reduce (inputs | split("\t")) as $l ($m;
      .[$l[0]][$l[1]] = (if $l[2] == "unreadable" then "unreadable" else ($l[2] | tonumber) end))'
}

# stdin: a JSON document. Prints its revision when that is a whole number, else "unreadable".
rl_whole_revision() {
  local rev
  rev="$(jq -r '.revision | numbers' 2>/dev/null)" || { printf 'unreadable'; return 0; }
  case "$rev" in ""|*[!0-9]*) printf 'unreadable' ;; *) printf '%s' "$rev" ;; esac
}

rl_revisions_in_tree() { # <root> <map> <cited pairs>
  local root="$1" out="$2" pairs="$3" f slug kind rev tab lines=""
  tab="$(printf '\t')"
  while IFS="$tab" read -r kind slug; do
    [ -n "$kind" ] || continue
    f="$root/$SR_DIR/reviews/$slug/$kind.json"
    [ -e "$f" ] || [ -L "$f" ] || continue
    if [ -f "$f" ] && [ ! -L "$f" ]; then rev="$(rl_whole_revision < "$f")"; else rev=unreadable; fi
    lines="$lines$kind$tab$slug$tab$rev
"
  done <<EOF
$pairs
EOF
  printf '%s' "$lines" | rl_revisions_merge "$out"
}

rl_revisions_at_commit() { # <root> <commit> <map> <cited pairs>
  local root="$1" commit="$2" out="$3" pairs="$4" listing meta path rel slug kind mode rev tab nl lines=""
  tab="$(printf '\t')"
  nl="
"
  listing="$(git -C "$root" ls-tree -r "$commit" -- "$SR_DIR/reviews" 2>/dev/null)" || return 1
  while IFS="$tab" read -r meta path; do
    case "$path" in "$SR_DIR"/reviews/*/review.json|"$SR_DIR"/reviews/*/scope.json) ;; *) continue ;; esac
    rel="${path#"$SR_DIR"/reviews/}"; slug="${rel%/*}"; kind="${rel##*/}"; kind="${kind%.json}"
    case "$slug" in */*|"") continue ;; esac
    case "$nl$pairs$nl" in *"$nl$kind$tab$slug$nl"*) ;; *) continue ;; esac
    mode="${meta%% *}"
    case "$mode" in
      100644|100755) rev="$(git -C "$root" show "$commit:./$path" 2>/dev/null | rl_whole_revision)" ;;
      *) rev=unreadable ;;
    esac
    lines="$lines$kind$tab$slug$tab$rev$nl"
  done <<EOF
$listing
EOF
  printf '%s' "$lines" | rl_revisions_merge "$out"
}

# Validate a record read from $1 (a file) and print its violations; returns 4 when any. A claim that cites another
# review or scope revision than the current one is a violation of an approved record, and a "held:" line on stderr
# for a draft (#589). If the current revisions cannot be read, an approved record fails.
rl_check_file() {
  local out more cur crc=0 failed="" waivers
  cur="$(rl_current_revisions "$1")" || crc=$?
  if [ "$crc" -ne 0 ]; then
    cur=null
    case "$crc" in
      3) printf -v failed '%s' 'approved: the record commit is not in this clone, so the claims cannot be compared;'
         printf -v failed '%s %s' "$failed" 'fetch it (git fetch --unshallow, or fetch the commit) before checking' ;;
      5) failed='approved: git is needed to compare the claims with the reviews at the record commit' ;;
      4) failed='approved: the record commit is not an ancestor of HEAD; set commit to the release candidate commit on this branch' ;;
      *) printf 'note: the current review revisions could not be read, so claim revisions are not compared\n' >&2
         failed='approved: the current review revisions could not be read' ;;
    esac
    jq -e 'type == "object" and .status == "approved"' "$1" >/dev/null 2>&1 || failed=""
  fi
  out="$(jq -r -L "$SR_SCRIPT_DIR" --argjson cur "$cur" "$RL_JQ"' release_errors($cur)' "$1" 2>/dev/null)" || { printf 'not valid JSON\n'; return 4; }
  jq -r -L "$SR_SCRIPT_DIR" --argjson cur "$cur" "$RL_JQ"' held_lines($cur)' "$1" >&2 2>/dev/null || true
  more="$(rl_itemised_without_table "$1")"
  waivers="$(rl_ledger_waivers "$1")"
  [ -z "$out" ] && [ -z "$more" ] && [ -z "$failed" ] && [ -z "$waivers" ] && return 0
  [ -z "$out" ] || printf '%s\n' "$out"
  [ -z "$failed" ] || printf '%s\n' "$failed"
  [ -z "$more" ] || printf '%s\n' "$more"
  [ -z "$waivers" ] || printf '%s\n' "$waivers"
  return 4
}

# A record file under <root>/.sqlreview/releases/<tag>/release.json is compared with the reviews of that project,
# whatever the cwd. The root is the part before the FIRST /.sqlreview/ and must hold a .sqlreview directory.
# It replaces SQLREVIEW_ROOT, which would otherwise point at another project. Other paths change nothing.
rl_root_from_path() { # <record file>
  local abs root rest
  # A directory that cannot be entered means the path is not a project record, so the cwd project stays.
  abs="$(cd "$(dirname "$1")" 2>/dev/null && pwd -P)" || return 0
  abs="$abs/$(basename "$1")"
  case "$abs" in */.sqlreview/releases/*/release.json) ;; *) return 0 ;; esac
  root="${abs%%/.sqlreview/*}"; rest="${abs#"$root"/.sqlreview/}"
  case "$rest" in releases/*/release.json) ;; *) return 0 ;; esac
  [ -n "$root" ] && [ -d "$root/$SR_DIR" ] || return 0
  SQLREVIEW_ROOT="$root"; export SQLREVIEW_ROOT
}

cmd_check() {
  sr_need_jq
  local f tmp rc
  case "${1:-}" in
    --stdin) [ $# -eq 1 ] || usage
      tmp="$(mktemp)" || sr_die 2 "mktemp failed"
      cat > "$tmp"
      rl_check_file "$tmp"; rc=$?
      rm -f -- "$tmp" ;;
    "") usage ;;
    *) [ $# -eq 1 ] || usage
      f="$1"; [ -f "$f" ] || sr_die 2 "no such file: $f"
      rl_root_from_path "$f"
      rl_check_file "$f"; rc=$? ;;
  esac
  [ "$rc" -eq 0 ] && printf 'ok\n'
  return "$rc"
}

cmd_render() {
  sr_need_jq
  [ $# -eq 1 ] || usage
  [ -f "$1" ] || sr_die 2 "no such file: $1"
  rl_root_from_path "$1"
  local errs
  errs="$(rl_check_file "$1")" || { printf '%s\n' "$errs" >&2; exit 4; }
  local cur
  cur="$(rl_current_revisions "$1" quiet)" || cur=null
  jq -r -L "$SR_SCRIPT_DIR" --argjson cur "$cur" "$RL_JQ"' render($cur)' "$1"
}

# One review directory -> one JSON row on stdout.
rl_review_row() ( # <slug> <commit>
  local slug="$1" commit="$2" d="$SR_REVIEWS/$1" doc kind sql reviewed at="" body_at="" body_note="" applies tmp gc inref="null" binding others="null" top prefix
  doc="$(sr_doc_for "$slug")" || return 1
  kind="$(jq -r '.kind // ""' "$doc")"
  if ! bash "$SR_SCRIPT_DIR/sqlreview.sh" check "$doc" >/dev/null 2>&1; then
    jq -nc --arg slug "$slug" --arg kind "$kind" \
      '{slug: $slug, kind: $kind, sql_path: null, revision: null, applies: "invalid"}'
    return 0
  fi
  sql="$(jq -r '.sql_path' "$doc")"
  # A stored path is read from git at REF, never from the work tree, so a legacy record bound to a path the
  # input policy now refuses must not block the release: structural check only (#516).
  sr_safe_path "$sql"
  reviewed="$(jq -r '.sql_sha256 // ""' "$doc")"
  local rc norm_at="" level=null
  tmp="$(sr_source_workspace)" || return 2
  # tmp is deliberately not local: the EXIT trap runs after this function returns and reads it then.
  trap 'rm -rf "$tmp"' EXIT
  trap 'exit 2' HUP INT TERM
  applies=unavailable
  if [ "$kind" = scope ]; then applies=unreviewed
  else
    sr_source_auth "$doc" "$tmp/recorded.sql"; rc=$?
    case "$rc" in 0) ;; 6) ;; *) return 2 ;; esac
  fi
  if [ "$kind" = scope ] || [ "$rc" = 0 ]; then
    sr_source_show "$commit" "$sql" "$tmp/release.sql" 2>/dev/null; rc=$?
    case "$rc" in
      0)
        at="$(sr_sha256 "$tmp/release.sql")" || return 2
        # SQL whose header never closes has no body hash. That is a change to report, not a stop.
        # The note is fixed text and never echoes the SQL.
        body_at="$(sr_body_sha256 "$tmp/release.sql")" || { body_at=""; body_note="The SQL body hash could not be computed at the ref."; }
        if [ "$kind" != scope ]; then
          sr_binding "$doc" "$tmp/release.sql" "$tmp/recorded.sql"; binding=$?
          case "$binding" in 0) applies=current level='"exact"' ;; 10) applies=header-only level='"header-only"' ;; *) applies=changed ;; esac
          # Layout-only (#586): the exact hash differs and query-builder's normalised hash is equal. Never when either
          # value is absent. It is evidence, not a pass: the engineer re-binds the record (sqlreview.sh rebind) first.
          # Only an exact-hash mismatch needs the library: where the exact binding holds or only the header differs,
          # starting it per review would cost an interpreter start for nothing (the 5 s preflight budget).
          # An exact match has the recorded bytes, so its normalised value is the recorded one.
          if [ "$binding" = 0 ]; then norm_at="$(jq -r '.sql_normalised_sha256 // "" | strings' "$doc")"
          elif [ "$binding" = 1 ]; then
            if sr_normalised "$tmp/release.sql"; then norm_at="$SR_NORM_SHA"; fi
            if [ -n "$norm_at" ] && [ "$norm_at" = "$(jq -r '.sql_normalised_sha256 // "" | strings' "$doc")" ]; then
              applies=layout-only level='"normalised"'
            fi
          fi
        fi ;;
      6) [ "$kind" = scope ] || applies=missing-at-ref ;;
      *) return 2 ;;
    esac
  fi
  gc="$(jq -r '.git_commit // "" | strings' "$doc")"
  case "$gc" in
    ""|*[!0-9a-f]*) ;;
    *) if git -C "$SR_ROOT" merge-base --is-ancestor "$gc" "$commit" 2>/dev/null; then inref=true
       elif [ $? -eq 1 ]; then inref=false; fi
       # A layout re-bind moves git_commit to the commit of the re-bind (#586), but the other paths were last
       # reviewed at the original baseline: the first re-bind of this revision's from.git_commit (publish keeps
       # earlier revisions' entries, which must not move the baseline). Diff from there, so a non-SQL
       # change made before the re-bind is still reported. The SQL itself is read from git_commit (its hash matches).
       local gb
       gb="$(jq -r '.revision as $rev | [(.layout_rebinds // [])[] | select(.revision == $rev)][0].from.git_commit // "" | strings' "$doc")"
       case "$gb" in ""|*[!0-9a-f]*) gb="$gc" ;; esac
       # SQL can stay identical while code, pins or exports change (#521). Report the paths as evidence;
       # the reviewer decides whether a change matters.
       # The whole repository counts, not only the subtree that holds .sqlreview/, because a pin or a sidecar can sit
       # above it. Run from the git top-level, so the paths are relative to it, and exclude the store and the SQL by
       # their literal paths: a [ or * in sql_path must not act as a pattern.
       if top="$(git -C "$SR_ROOT" rev-parse --show-toplevel 2>/dev/null)" &&
          prefix="$(git -C "$SR_ROOT" rev-parse --show-prefix 2>/dev/null)" &&
          git -C "$top" diff --name-only -z "$gb" "$commit" -- . ":(exclude,literal)${prefix}.sqlreview" ":(exclude,literal)${prefix}$sql" \
         > "$tmp/others" 2>/dev/null; then
         others="$(tr '\0' '\n' < "$tmp/others" | jq -Rsc 'split("\n") | map(select(length > 0))')" || return 2
       fi ;;
  esac
  local question_doc question_rc
  # Question evidence reads no SQL: structural path checks only, as status does.
  question_doc="$(SR_Q_STRUCTURAL=1 bash "$SR_SCRIPT_DIR/sqlreview.sh" questions "$slug" "$kind")" || {
    question_rc=$?
    [ "$question_rc" -eq 4 ] || sr_die 2 "cannot read shared question evidence"
    jq -nc --arg slug "$slug" --arg kind "$kind" \
      '{slug: $slug, kind: $kind, sql_path: null, revision: null, applies: "invalid"}'
    return 0
  }
  jq -c --argjson question_doc "$question_doc" --arg slug "$slug" --arg applies "$applies" --arg at "$at" --arg body_at "$body_at" --arg body_note "$body_note" --arg norm_at "$norm_at" --argjson level "$level" --argjson inref "$inref" --argjson others "$others" '
    def items: [(. // [])[] | {id, text, rationale, confirmed_revision}
      + (if .sql_status == "not-implemented" then {not_implemented: true} else {} end)];
    {slug: $slug, kind, sql_path, revision, applies: $applies,
     sql_sha256_reviewed: .sql_sha256, sql_sha256_at_ref: (if $at == "" then null else $at end),
     sql_body_sha256_reviewed: (.sql_body_sha256 // null), sql_body_sha256_at_ref: (if $body_at == "" then null else $body_at end),
     sql_body_sha256_note: (if $body_note == "" then null else $body_note end),
     matched_level: $level,
     sql_normalised_sha256_reviewed: (.sql_normalised_sha256 // null),
     sql_normalised_sha256_at_ref: (if $norm_at == "" then null else $norm_at end),
     layout_rebinds: [(.layout_rebinds // [])[] | {at, confirmed_by, from_sql_sha256: .from.sql_sha256, to_sql_sha256: .to.sql_sha256,
                                                  from_library_version: .from.library_version, to_library_version: .to.library_version}],
     reviewed_commit: .git_commit, reviewed_commit_in_ref: $inref, other_paths_changed_since_review: $others,
     assumptions: (.assumptions | items), limitations: (.limitations | items),
     questions: $question_doc.questions,
     open_questions: [$question_doc.questions[] | select(.status == "open") | .text]}' "$doc"
)

# The amendment record validator (SR_AMEND_JQ) and the ledger filter (SR_AMEND_LEDGER_JQ) live in
# sqlreview-lib.sh, because status reads the same definitions.

# One jq read of .sqlreview/ledger.json. Sets $missing to one hold line per amended entry whose
# amend artifact names a record file that does not exist. An amended entry that names no record is
# a single-part amendment: it writes none, so it does not hold. A ledger that is empty or not valid
# JSON also holds.
rl_amend_ledger_missing() {
  local ledger="$SR_ROOT/$SR_DIR/ledger.json" line nl='
' next="$SR_AMEND_NEXT"
  missing=""
  [ -e "$ledger" ] || return 0
  sr_no_symlinks "$ledger" || exit 2
  while read -r line; do
    case "$line" in
      "") ;;
      bad) missing="$missing${nl}$SR_AMEND_LEDGER_HELD. Next: $SR_AMEND_LEDGER_NEXT" ;;
      path*) line="${line#path?}"
        [ -f "$SR_ROOT/$line" ] ||
          missing="$missing${nl}release held: the ledger shows an amendment but $line is missing. Next: $next" ;;
    esac
  done <<EOT
$(jq -rs "$SR_AMEND_LEDGER_JQ" "$ledger" 2>/dev/null || printf 'bad\n')
EOT
}

# Print, and never run, the one fetch command: tags from origin, else the first configured remote.
# The command names the project root with -C, so it fetches into the project that the remotes came
# from, whatever the caller's directory is. The root is single-quoted, and so is a remote name that is not plain; each embedded single quote
# is written as '\'' . This is plain POSIX quoting, because printf %q differs between Bash versions.
# No remote prints a comment line, so a shell that runs the output does nothing. Every skill and
# every hint takes the command from here, so there is one instruction. This function uses no network.
rl_fetch_command() {
  local remote root nl='
'
  remote="$(git -C "$SR_ROOT" remote 2>/dev/null </dev/null)" || remote=""
  case "$nl$remote$nl" in
    *"${nl}origin${nl}"*) remote=origin ;;
    *) remote="${remote%%"$nl"*}" ;;
  esac
  case "$remote" in
    ""|-*) printf '# no remote is configured: skip the fetch and say so\n' ;;
    *)
      root="$(printf '%s\n' "$SR_ROOT" | sed "s/'/'\\\\''/g")"
      # A plain name stays bare. Any other name is single-quoted the same way as the root.
      case "$remote" in
        *[!A-Za-z0-9._@+=:/,-]*) remote="'$(printf '%s\n' "$remote" | sed "s/'/'\\\\''/g")'" ;;
      esac
      printf "git -C '%s' fetch --tags %s\n" "$root" "$remote" ;;
  esac
}

cmd_fetch_command() {
  [ $# -eq 0 ] || usage
  command -v git >/dev/null 2>&1 || sr_die 2 "git is required to read the remotes"
  sr_require_root
  rl_fetch_command
}

# The fixed line for a local branch that is behind its upstream. It compares two local refs and
# uses no network. A fetch moves origin/<branch>, never the local branch itself.
rl_behind_note() { # <ref>
  local n
  git -C "$SR_ROOT" show-ref --verify --quiet "refs/heads/$1" </dev/null 2>/dev/null || return 0
  n="$(git -C "$SR_ROOT" rev-list --count "$1..$1@{upstream}" 2>/dev/null </dev/null)" || return 0
  case "$n" in ""|0) return 0 ;; esac
  printf 'next: %s is behind its upstream: fast-forward it, or release from the remote-tracking ref (such as origin/main), then run evidence again\n' "$1" >&2
}

# Verify one done commit as /data-request:amend step 2 does, against local refs only: resolve to
# one full SHA, then merge-base --is-ancestor. Only exit 0 of the last step verifies the part. Returns 0 verified,
# 1 not in the release, 3 not a commit here, 4 check could not run (such as exit 128). stdin is
# closed so git cannot read the record rows that the caller is looping over.
rl_amend_verify() { # <commit> <release commit>
  local full rc=0
  full="$(git -C "$SR_ROOT" rev-parse --verify --quiet "$1^{commit}" 2>/dev/null </dev/null)" || return 3
  git -C "$SR_ROOT" merge-base --is-ancestor "$full" "$2" </dev/null >/dev/null 2>&1 || rc=$?
  case "$rc" in 0) return 0 ;; 1) return 1 ;; *) return 4 ;; esac
}

# Hold while any part in .sqlreview/amendments/*.json is handed off, malformed, or done by a
# commit that is not verified in the release. One jq read per document; the messages name part
# ids, files and fields only. Prints the hold on stderr and returns 11 when held. With mode "note"
# it verifies no commit, prints "amend note:" lines for the open parts and findings, and returns 0.
rl_amend_hold() { # <ref> <commit> [note]
  local ref="$1" commit="$2" mode="${3:-hold}" f rel kind id field c rows open="" stale="" unver="" bad="" missing="" vrc fc nl='
'
  local ncg; ncg="$(shopt -p nocaseglob)"
  shopt -s nocaseglob  # a record named req.JSON still counts (#563)
  for f in "$SR_ROOT/$SR_DIR"/amendments/*.json; do
    [ -e "$f" ] || continue
    # A record file name prints only in the shape that the guard allows (no-echo), as status does.
    sr_amend_label "$f"
    rel="$SR_DIR/amendments/$SR_AMEND_NAME.json"
    sr_no_symlinks "$f" || exit 2
    rows="$(sr_amend_rows "$f")"
    [ "$SR_AMEND_EXT_BAD" = 0 ] || bad="$bad${nl}release held: $rel: $SR_AMEND_EXT_RULE"
    while IFS="$(printf '\t')" read -r kind id field c; do
      if [ "$kind" = open ]; then open="$open $id"
      elif [ "$kind" = bad ]; then bad="$bad${nl}release held: $rel: field $field is missing or invalid"
      elif [ "$kind" = done ] && [ "$mode" = hold ]; then
        vrc=0
        rl_amend_verify "$c" "$commit" || vrc=$?
        case "$vrc" in
          0) ;;
          1) stale="$stale $id" ;;
          *) unver="$unver $id" ;;
        esac
      fi
    done <<EOT
$rows
EOT
  done
  eval "$ncg"
  rl_amend_ledger_missing  # sets missing: amended in the ledger, record file named but absent
  [ -n "$open$stale$unver$bad$missing" ] || return 0
  if [ "$mode" = note ]; then
    [ -z "$open" ] || printf 'amend note: amend part handed off and open:%s\n' "$open" >&2
    [ -z "$bad" ] || printf '%s\n' "${bad#?}" | sed 's/^release held:/amend note:/' >&2
    [ -z "$missing" ] || printf '%s\n' "${missing#?}" | sed 's/^release held:/amend note:/' >&2
    printf 'amend note: %s\n' "this does not block the hand-off, but the release stays held until the record is closed" >&2
    return 0
  fi
  [ -z "$open" ] || printf 'release held: amend part handed off and open:%s\n' "$open" >&2
  [ -z "$stale" ] || printf 'release held: amend part done by a commit not in %s:%s\n' "$ref" "$stale" >&2
  [ -z "$unver" ] || printf 'release held: amend part done but its commit is not verified (rev-parse or merge-base did not succeed):%s\n' "$unver" >&2
  [ -z "$bad" ] || printf '%s\n' "${bad#?}" >&2
  [ -z "$missing" ] || printf '%s\n' "${missing#?}" >&2
  # Each next line names the real part id, so the reader can paste it (N2). Part ids are the P<n>
  # values already checked by SR_AMEND_JQ, so they carry no record text.
  for id in $open; do
    printf 'next: the engineer comments done: %s <commit> or the analyst comments withdrawn: %s <reason> on the deliverable PR, then the record is updated\n' "$id" "$id" >&2
  done
  for id in $stale; do
    printf 'next: %s is done by a commit outside %s: release from a ref that contains the commit, or the engineer comments done: %s <commit> with a commit in %s\n' "$id" "$ref" "$id" "$ref" >&2
  done
  if [ -n "$unver" ]; then
    fc="$(rl_fetch_command)"
    case "$fc" in
      "#"*) fc="no remote is configured, so fetch nothing: check that the commit is in this clone" ;;
      *) fc="run $fc" ;;
    esac
    for id in $unver; do
      printf 'next: the commit of %s is missing here or does not resolve: %s, then run evidence again\n' "$id" "$fc" >&2
    done
  fi
  [ -z "$stale$unver" ] || rl_behind_note "$ref"
  [ -z "$bad" ] || printf '%s\n' "next: correct each record field named above, then run evidence again" >&2
  return 11
}

cmd_evidence() {
  local amend=hold
  if [ "${1:-}" = --no-amend-hold ]; then amend=note; shift; fi
  [ $# -ge 1 ] || usage
  sr_need_jq
  command -v git >/dev/null 2>&1 || sr_die 2 "git is required to read the release"
  local ref="$1" commit slug rows="" row
  shift
  sr_require_root
  sr_partial_gate || exit 2
  case "$ref" in ""|-*) sr_die 2 "unsafe ref: $ref" ;; esac
  commit="$(git -C "$SR_ROOT" rev-parse --verify --quiet "$ref^{commit}" 2>/dev/null)" ||
    sr_die 2 "unknown ref: $ref (give the release tag or candidate commit)"
  if [ $# -eq 0 ]; then
    for d in "$SR_REVIEWS"/*/; do
      [ -d "$d" ] || continue
      slug="$(basename "$d")"
      [ -f "$d/review.json" ] || [ -f "$d/scope.json" ] || continue
      set -- "$@" "$slug"
    done
  fi
  for slug in "$@"; do
    sr_safe_slug "$slug"
    [ -f "$SR_REVIEWS/$slug/review.json" ] || [ -f "$SR_REVIEWS/$slug/scope.json" ] ||
      sr_die 2 "no review or scope for slug: $slug"
    row="$(rl_review_row "$slug" "$commit")" || sr_die 2 "cannot read review $slug"
    rows="$rows$row"$'\n'
  done
  printf '%s' "$rows" | jq -s --arg ref "$ref" --arg commit "$commit" \
    '{ref: $ref, commit: $commit, reviews: .}' || sr_die 2 "cannot assemble evidence"
  if [ "$amend" = note ]; then rl_amend_hold "$ref" "$commit" note
  else rl_amend_hold "$ref" "$commit" || exit 11
  fi
  printf '%s' "$rows" | jq -se 'all(.[]; .applies == "current" or .applies == "header-only")' >/dev/null || exit 10
}

# Is the owning scope current for the SQL at COMMIT? The body rule of carry_criteria_rows in
# sqlreview-carry.jq: the full sha256 is equal (both absent counts), or the body sha256 of the SQL at
# COMMIT equals a body the scope recorded, so a header-only change is current. The recorded bodies are
# sql_body_sha256, each header_revisions body, and the body of the SQL at the scope's own git_commit
# when its sha256 equals the recorded one (hash-only reviews, #548: no scope.source.sql copy exists).
# One git show per file. Exit 0 current, 1 stale, 2 operational.
# It installs process-wide EXIT, HUP, INT and TERM traps, so call it once per run and never from a shell that has its own.
rl_scope_current() { # <slug> <commit>
  local slug="$1" commit="$2" doc sql full gc at="" body known rc
  doc="$(git -C "$SR_ROOT" show "$commit:./$SR_DIR/reviews/$slug/scope.json" 2>/dev/null)" || return 2
  sql="$(printf '%s' "$doc" | jq -r '.sql_path // "" | strings' 2>/dev/null)" || return 2
  full="$(printf '%s' "$doc" | jq -r '.sql_sha256 // "" | strings' 2>/dev/null)" || return 2
  [ -z "$sql" ] || sr_safe_path "$sql"
  # The blobs come from the shared source reader (#563): a symlink or a missing file is unavailable (status 6) and
  # reads as stale. Only an operational failure (status 2) stops. The workspace has an EXIT trap like rl_review_row.
  sc_tmp="$(sr_source_workspace)" || return 2
  # sc_tmp is deliberately not local: the EXIT trap runs after this function returns and reads it then.
  trap 'rm -rf "$sc_tmp"' EXIT
  trap 'exit 2' HUP INT TERM
  if [ -n "$sql" ]; then
    rc=0; sr_source_show "$commit" "$sql" "$sc_tmp/sql" 2>/dev/null || rc=$?
    case "$rc" in 0) at="$(sr_sha256 "$sc_tmp/sql")" || return 2 ;; 6) ;; *) return 2 ;; esac
  fi
  [ "$at" != "$full" ] || return 0
  if [ -z "$at" ] || [ -z "$full" ] || ! body="$(sr_body_sha256 "$sc_tmp/sql")"; then return 1; fi
  known="$(printf '%s' "$doc" | jq -r '(.sql_body_sha256, (.header_revisions // [] | .[]? | .sql_body_sha256)) | strings' 2>/dev/null)"
  gc="$(printf '%s' "$doc" | jq -r '.git_commit // "" | strings' 2>/dev/null)" || gc=""
  case "$gc" in
    ""|*[!0-9a-f]*) ;;
    *) rc=0; sr_source_show "$gc" "$sql" "$sc_tmp/base" 2>/dev/null || rc=$?
       case "$rc" in
         0) if [ "$(sr_sha256 "$sc_tmp/base")" = "$full" ]; then
              known="$known
$(sr_body_sha256 "$sc_tmp/base" || true)"
            fi ;;
         6) ;;
         *) return 2 ;;
       esac ;;
  esac
  printf '%s\n' "$known" | grep -qx "$body"
}

# Greatest stable release below TAG whose record is in TAG's tree (research R9); prints nothing for a
# first release, or when TAG has no X.Y.Z version (a pre-release TAG compares by its X.Y.Z). Stable is
# _sr_release_tag's rule; jq sorts the versions numerically, since Bash 3.2 has no sort -V.
release_previous_tag() { # <tag>  (needs SR_ROOT)
  local tag="$1" commit path name names=""
  commit="$(git -C "$SR_ROOT" rev-parse --verify --quiet "$tag^{commit}" 2>/dev/null)" || return 1
  while IFS= read -r path; do
    case "$path" in "$SR_DIR"/releases/*/release.json) ;; *) continue ;; esac
    name="${path#"$SR_DIR"/releases/}"; name="${name%/release.json}"
    case "$name" in */*) continue ;; esac
    _sr_release_tag "$name" || continue
    names="$names$name"$'\n'
  done <<EOF
$(git -C "$SR_ROOT" ls-tree -r --name-only "$commit" -- "$SR_DIR/releases" 2>/dev/null)
EOF
  printf '%s' "$names" | jq -Rnr --arg tag "$tag" '
    def ver: capture("^v?(?<a>[0-9]+)\\.(?<b>[0-9]+)\\.(?<c>[0-9]+)") | [.a, .b, .c] | map(tonumber);
    ([$tag | ver][0]) as $cur
    | if $cur == null then empty
      else [inputs | select(length > 0) | {name: ., v: ver} | select(.v < $cur)]
        | sort_by(.v, .name) | last | .name // empty end'
}

cmd_criteria() {
  [ $# -ge 1 ] || usage
  local tag="$1" mode=unchecked fpfile="" fp=null commit tmp intake path slug doc row rows="" scopes stale=false review_prefix previous_src
  local prev previous=null current=null f out
  shift
  case "$tag" in ""|-*) usage ;; esac
  while [ $# -gt 0 ]; do
    case "$1" in
      --fingerprints) { [ $# -ge 2 ] && [ "$mode" = unchecked ]; } || usage
        mode=fingerprints; fpfile="$2"; shift 2 ;;
      --answers-invalid) [ "$mode" = unchecked ] || usage
        mode=answers-invalid; shift ;;
      *) usage ;;
    esac
  done
  sr_need_jq
  command -v git >/dev/null 2>&1 || sr_die 2 "git is required to read the release"
  sr_require_root
  sr_partial_gate || exit 2
  commit="$(git -C "$SR_ROOT" rev-parse --verify --quiet "$tag^{commit}" 2>/dev/null)" ||
    sr_die 2 "unknown ref: $tag (give the release tag)"
  if [ "$mode" = fingerprints ]; then
    [ -f "$fpfile" ] || sr_die 2 "no such fingerprints file"
    fp="$(jq -sce '
      ["cohort_entry_event", "exclusion_criteria", "inclusion_criteria", "requested_data_elements"] as $k
      | if length == 1 and (.[0] | type == "object" and keys == $k
             and all(.[]; type == "string" and test("^sha256:[0-9a-f]{64}\\z")))
        then .[0] else error("fingerprints") end' "$fpfile" 2>/dev/null)" ||
      sr_die 2 "invalid fingerprints file: pass the validate-answers --fingerprints output for answers.yaml at $tag"
  fi
  # The analyst's sidecar at the tag (the git top level), read through `sqlreview.sh intake` so its
  # validation applies. No sidecar: the criteria are not itemised.
  if ! git -C "$SR_ROOT" cat-file -e "$commit:answers.intake.json" 2>/dev/null; then
    printf 'null\n'
    return 0
  fi
  tmp="$(mktemp)" || sr_die 2 "mktemp failed"
  if ! git -C "$SR_ROOT" show "$commit:answers.intake.json" > "$tmp" 2>/dev/null; then
    rm -f "$tmp"; sr_die 2 "cannot read answers.intake.json at $tag"
  fi
  # A render of a committed blob, outside the project: mark it so intake accepts it there.
  if ! sr_write_render_marker "$tmp"; then
    rm -f "$tmp" "$tmp.sqlreview-render"; sr_die 2 "cannot mark answers.intake.json at $tag"
  fi
  if ! intake="$(bash "$SR_SCRIPT_DIR/sqlreview.sh" intake "$tmp" 1 2>/dev/null)"; then
    rm -f "$tmp" "$tmp.sqlreview-render"; sr_die 2 "invalid analyst intake (answers.intake.json) at $tag; run validate-answers and correct the sidecar"
  fi
  rm -f "$tmp" "$tmp.sqlreview-render"
  # Every scope at the tag that carries criteria_status; exactly one may own the criteria (research R6).
  review_prefix="$SR_DIR/reviews/"
  while IFS= read -r path; do
    case "$path" in "$SR_DIR"/reviews/*/scope.json) ;; *) continue ;; esac
    slug="${path#$review_prefix}"; slug="${slug%/scope.json}"
    case "$slug" in */*|.|..|*[!A-Za-z0-9_%.-]*) sr_die 2 "unsafe review directory name at $tag" ;; esac
    doc="$(git -C "$SR_ROOT" show "$commit:./$path" 2>/dev/null)" || sr_die 2 "cannot read $slug/scope.json at $tag"
    row="$(printf '%s' "$doc" | jq -c --arg slug "$slug" '
      select(type == "object" and has("criteria_status")) | {slug: $slug, revision, criteria_status}' 2>/dev/null)" ||
      sr_die 2 "cannot read $slug/scope.json at $tag"
    [ -z "$row" ] || rows="$rows$row"$'\n'
  done <<EOF
$(git -C "$SR_ROOT" ls-tree -r --name-only "$commit" -- "$SR_DIR/reviews" 2>/dev/null)
EOF
  scopes="$(printf '%s' "$rows" | jq -sc '.')" || sr_die 2 "cannot assemble the scopes at $tag"
  # The owning scope's review must apply to the tag, by release.sh evidence's rule (current or
  # header-only); a scope with no review in the working tree is stale too.
  if [ "$(printf '%s' "$scopes" | jq 'length')" = 1 ]; then
    slug="$(printf '%s' "$scopes" | jq -r '.[0].slug')"
    sr_safe_slug "$slug"
    if [ -f "$SR_REVIEWS/$slug/review.json" ] || [ -f "$SR_REVIEWS/$slug/scope.json" ]; then
      row="$(rl_review_row "$slug" "$commit")" || sr_die 2 "cannot read review $slug"
      printf '%s' "$row" | jq -e '.applies == "current" or .applies == "header-only"' >/dev/null || stale=true
    else
      stale=true
    fi
  fi
  prev="$(release_previous_tag "$tag")" || sr_die 2 "cannot list the release records at $tag"
  if [ -n "$prev" ]; then
    previous_src="$(git -C "$SR_ROOT" show "$commit:./$SR_DIR/releases/$prev/release.json" 2>/dev/null)"
    previous="$(printf '%s' "$previous_src" | jq -c --arg tag "$prev" '{tag: $tag, criteria: (.criteria // null)}' 2>/dev/null)" ||
      sr_die 2 "cannot read the release record of $prev at $tag"
  fi
  # The record of this tag in the working tree: its analyst decisions survive while the note of a row is unchanged.
  case "$tag" in
    *..*|*[!A-Za-z0-9._-]*|[!A-Za-z0-9]*) ;;
    *) f="$SR_ROOT/$SR_DIR/releases/$tag/release.json"
       sr_no_symlinks "$f" || exit 2
       if [ -f "$f" ]; then current="$(jq -c '.criteria // null' "$f" 2>/dev/null)" || current=null; fi
       [ -n "$current" ] || current=null ;;
  esac
  # The states of the owning scope describe the SQL it recorded. A changed SQL body at the tag holds the table.
  local scope_stale=false
  if [ "$(printf '%s' "$scopes" | jq 'length')" = 1 ]; then
    slug="$(printf '%s' "$scopes" | jq -r '.[0].slug')"
    rl_scope_current "$slug" "$commit"
    case $? in
      0) ;;
      1) scope_stale=true
         printf 'criteria held: scope %s is stale (scope-stale): rescope with /data-request:bootstrap, then publish\n' "$slug" >&2 ;;
      *) sr_die 2 "cannot read scope $slug at $tag" ;;
    esac
  fi
  out="$(jq -n -L "$SR_SCRIPT_DIR" --argjson intake "$intake" --argjson scopes "$scopes" --argjson stale "$stale" \
    --argjson previous "$previous" --argjson current "$current" --argjson fp "$fp" --arg mode "$mode" \
    --argjson scope_stale "$scope_stale" \
    'include "release-criteria"; rc_build($intake; $scopes; $stale; $previous; $current; $fp; $mode)
     | rc_scope_stale($scope_stale)')" ||
    sr_die 2 "cannot build the criteria table"
  printf '%s\n' "$out"
  printf '%s' "$out" | jq -e '. == null or .status == "complete"' >/dev/null || exit 10
}

# The execution dependencies of the project at one commit, as one JSON object: the runtime_ref and framework_ref
# answers, the rdl-extract and query-builder pin lines of pyproject.toml and pixi.toml, and the blob id of pixi.lock.
# A file or key that is absent is null. Paths are read from git, relative to the project root, never the work tree.
# A trailing comment is cut at the first hash that follows a space and sits outside a quoted value. A quote opens only
# at the start of a token, so an apostrophe inside a word, or inside the comment itself, never hides the comment.
RL_COMMENT_JQ='
def uncomment_with($yaml): . as $s | explode as $c
  | reduce range(0; $c | length) as $i ({q: 0, esc: false, cut: null};
      if .cut != null then .
      else $c[$i] as $ch | (if $i == 0 then 32 else $c[$i - 1] end) as $p
        | if .q != 0 then
            (if .esc then .esc = false
             elif $ch == 92 and .q == 34 then .esc = true
             elif $ch == .q then (if $yaml and .q == 39 and $c[$i + 1] == 39 then .esc = true else .q = 0 end)
             else . end)
          elif ($ch == 34 or $ch == 39) and ([32, 9, 61, 91, 123, 44, 58, 40, 46] | index($p)) != null then .q = $ch
          elif $ch == 35 and ([32, 9] | index($p)) != null then .cut = $i
          else . end end)
  | .cut as $k | if $k == null then $s else $s[0:$k] end;
def uncomment: uncomment_with(false);
'
# One manifest (raw text on stdin) to {runtime, framework, unparsed}. A recognised pin is one complete line:
# a key that starts with rdl-extract or query-builder, alone or followed by dotted parts, an equals sign and a value
# whose braces and brackets balance. It is recorded with the TOML table header above it. These forms set unparsed:
# a key line that is not complete, a dotted key that holds a package name after a dependency word, a table header
# that holds a package name after a dependency word, a package name used as a key after an opening brace or a comma,
# a PEP 508 string, quoted or triple-quoted, that holds a package name and a specifier or marker, and a triple-quoted
# string that opens on one line and closes on a later line (its contents are not read). A bare quoted name in a list, a table header such as a task table, and a mention inside the
# value of another key do not count. A comment-only line is ignored.
RL_PIN_JQ="$RL_COMMENT_JQ"'
def clean: uncomment | gsub("[[:space:]]+"; " ") | sub("^ "; "") | sub(" $"; "");
def balanced: (split("{") | length) == (split("}") | length) and (split("[") | length) == (split("]") | length);
def rx: "(rdl[-_.]+extract|query[-_.]+builder)";
def keyed: test("^[A-Za-z0-9_.\"\u0027 -]+ ?=");
def kp: if keyed then sub(" ?=.*$"; "") else "" end;
def keyname($k): kp | test("^[\"\u0027]?(" + $k + ")[\"\u0027]?( ?\\. ?.*)?$"; "i");
def depword: "(^|[.\\[ \"\u0027])((pypi-|optional-)?dependencies|dependency-groups|sources)[\"\u0027]? ?\\. ?";
def depcomp($t): $t | test(depword + "(.*[.\"\u0027 ])?" + rx + "([.\"\u0027 \\]]|$)"; "i");
def depstr: test("(^|[\\[,])[[:space:]]*[\"\u0027][[:space:]]*" + rx + "[[:space:]]*(===|==|>=|<=|~=|!=|<|>|@|\\[|;|\\()"; "i");
def header: test("^\\[[^=]*\\]$");
def inkey: test("[{,][[:space:]]*[\"\u0027]?[[:space:]]*" + rx + "[[:space:]]*[\"\u0027]?[[:space:]]*="; "i");
def tqstr: test("\"\"\"|\u0027\u0027\u0027") and test(rx + "[[:space:]]*(===|==|>=|<=|~=|!=|<|>|@|\\[|;|\\()"; "i");
def names: keyname(rx) or depcomp(kp) or depstr or inkey or tqstr or (header and depcomp(.));
def isr: keyname("rdl[-_.]+extract") and balanced;
def isq: keyname("query[-_.]+builder") and balanced;
def joined: if length == 0 then null else join(" | ") end;
def tagged: reduce .[] as $x ({h: "", out: []};
  if ($x | header) then .h = $x else .out += [{h: .h, l: $x}] end) | .out;
def at(f): [tagged[] | select(.l | f) | (if .h == "" then "" else .h + " " end) + .l];
split("\n") | map(select(test("^[[:space:]]*#") | not) | clean | select(length > 0)) as $l
| ($l | join("\n") | gsub("\\\\\n"; "") | split("\n")) as $j
| ($l | join("") | [scan(rx; "i")] | length) as $glued
| ($j | join("") | [scan(rx; "i")] | length) as $jglued
| ([$l[] | [scan(rx; "i")] | length] | add // 0) as $whole
| ($l | at(isr)) as $r | ($l | at(isq)) as $q
| {runtime: ($r | joined), framework: ($q | joined),
   unparsed: (([$j[] | select(names and ((isr or isq) | not))] | length > 0)
     or ([$l[] | select(([scan("\"\"\"")] | length) % 2 == 1 or ([scan("\u0027\u0027\u0027")] | length) % 2 == 1)] | length > 0)
     or (($l | join("\n") | test("\"\"\"|\u0027\u0027\u0027")) and ($glued > $whole or $jglued > $whole)))}'
# The text of .copier-answers.yml on stdin to the value of the top-level key $k, as PyYAML reads it: the last line
# wins. A value that starts with a block, anchor, alias, tag, flow or other marker is true, which no string value can be. An empty
# value, or an unquoted ~ or null in any of its YAML spellings, is null. A quoted value is always a literal ref, even
# when its text is a null spelling, and an empty quoted value is the empty string, so it differs from null.
RL_ANSWER_JQ="$RL_COMMENT_JQ"'
split("\n") | map(select(startswith($k + ":"))) | if length == 0 then null else
  (.[-1] | .[($k | length + 1):] | sub("^[[:space:]]+"; "")) as $v
  | if ($v | test("^[|>&*!\\[{]")) then true
    else ($v | uncomment_with(true) | sub("[[:space:]]+$"; "")
            | if test("^[\"\u0027]") then
                (if test("^\u0027") then gsub("\u0027\u0027"; "\u0027") else . end)
                | sub("^[\"\u0027]"; "") | sub("[\"\u0027]$"; "")
              elif test("^(~|null|Null|NULL)$") or length == 0 then null else . end) end end'
# The text of .copier-answers.yml on stdin to true when a line names runtime_ref or framework_ref in any form but
# an exact top-level key line (a quoted key, a space before the colon, a flow mapping, an indented key), or when the line
# after an exact key line continues it with more indentation (a multi-line plain scalar). A comment line is ignored.
RL_ANSWER_FORMS_JQ='
def names: test("runtime_ref|framework_ref");
def exact: test("^(runtime_ref|framework_ref):");
def comment: test("^[[:space:]]*#");
split("\n") as $l
| any(range(0; $l | length); . as $i | $l[$i] as $x
    | ($x | comment | not) and ($x | names)
      and (($x | exact | not)
        or ($l[$i + 1] != null and ($l[$i + 1] | test("^[[:space:]]+[^[:space:]#]")))))'
rl_env_at() { # <commit>
  local c="$1" answers="" au=null rt=null fw=null f pins='{}' line pin rp fp up lock=null
  if answers="$(git -C "$SR_ROOT" show "$c:./.copier-answers.yml" 2>/dev/null)"; then
    rt="$(printf '%s\n' "$answers" | jq -Rsc --arg k runtime_ref "$RL_ANSWER_JQ")" || return 2
    fw="$(printf '%s\n' "$answers" | jq -Rsc --arg k framework_ref "$RL_ANSWER_JQ")" || return 2
    # A value form that the single-line rule cannot read fails closed: the blob id of the file stands in.
    if [ "$rt" = true ] || [ "$fw" = true ] ||
       [ "$(printf '%s\n' "$answers" | jq -Rsr "$RL_ANSWER_FORMS_JQ")" = true ]; then
      au="$(git -C "$SR_ROOT" rev-parse --verify --quiet "$c:./.copier-answers.yml" 2>/dev/null)" && au="\"$au\"" || return 2
      [ "$rt" != true ] || rt=null
      [ "$fw" != true ] || fw=null
    fi
  fi
  for f in pyproject.toml pixi.toml; do
    rp=null fp=null up=null
    if line="$(git -C "$SR_ROOT" show "$c:./$f" 2>/dev/null)"; then
      pin="$(printf '%s\n' "$line" | jq -Rsc "$RL_PIN_JQ")" || return 2
      rp="$(printf '%s' "$pin" | jq -c .runtime)"
      fp="$(printf '%s' "$pin" | jq -c .framework)"
      # A form that the single-line rule cannot read (a split table, a dotted table, a PEP 508 string) fails closed:
      # the blob id of the whole manifest stands in, so any change to that file holds.
      if [ "$(printf '%s' "$pin" | jq .unparsed)" = true ]; then
        up="$(git -C "$SR_ROOT" rev-parse --verify --quiet "$c:./$f" 2>/dev/null)" && up="\"$up\"" || return 2
      fi
    fi
    pins="$(printf '%s' "$pins" | jq -c --arg f "$f" --argjson r "${rp:-null}" --argjson q "${fp:-null}" --argjson u "$up" \
      '.[$f] = {runtime: $r, framework: $q, unparsed: $u}')" || return 2
  done
  lock="$(git -C "$SR_ROOT" rev-parse --verify --quiet "$c:./pixi.lock" 2>/dev/null)" && lock="\"$lock\"" || lock=null
  jq -nc --argjson rt "$rt" --argjson fw "$fw" --argjson au "$au" --argjson pins "$pins" --argjson lock "$lock" \
    '{runtime_ref: $rt, framework_ref: $fw, answers_unparsed: $au, pins: $pins, lock: $lock}'
}

# The run guarantees of the extract runtime and the first release of each (#541). Each one was read from the
# data-analysis-scaffold tags: the packaged runtime, its internal marker and its supplied-table loader first ship in
# v0.5.2, the supplied_from step hand-off (spec 019) in v0.5.9, and the recorded-SQL binding (run_binding.py) and the
# supplied-table kinds in v0.5.11. The kinds also need query-builder v0.10.0 (SuppliedKind), and the loader needs
# query-builder v0.7.2. A legacy runner (scripts/run_extract.py of scaffold v0.5.1 and earlier) has none of them.
RL_RUNTIME_JQ='
def tagv: if type == "string" and test("^v[0-9]+\\.[0-9]+\\.[0-9]+$") then ltrimstr("v") | split(".") | map(tonumber)
          else null end;
def ge($a; $b): ($a | tagv) >= ($b | tagv);
def norm: ascii_downcase | gsub("[-_.]+"; "-");
# A TOML basic ("...") or literal (\u0027...\u0027) string value. Both forms are valid in a manifest.
def strval: "[[:space:]]*=[[:space:]]*(\"(?<v>[^\"]*)\"|\u0027(?<w>[^\u0027]*)\u0027)";
def pick: .v // .w;
def field($k): ([capture("(^|[{,[:space:]])" + $k + strval)][0] | if . == null then null else pick end);
def pinparts: {rev: (field("rev") // field("tag") // field("branch")), git: field("git"),
               subdirectory: field("subdirectory")};
def urlparts: sub("^git\\+"; "") as $u | ($u | split("#")) as $h | ($h[0] | split("?")) as $q
  | (($q[1] // "") | split("&")) as $kv
  | def kv($k): ([$kv[] | select(startswith($k + "="))][0] // null) | if . == null then null else ltrimstr($k + "=") end;
    {rev: (kv("rev") // kv("tag") // kv("branch")), commit: ($h[1] // null), url: $q[0],
     subdirectory: (kv("subdirectory") | if . == null then null else gsub("%2[Ff]"; "/") end)};
# pixi.lock, version 6 (- pypi: URL, then   name: N) or version 5 (- kind: pypi, then   name: N and   url: URL).
def lockentries: split("\n") | reduce (.[], "") as $l ({cur: null, out: []};
  if ($l | test("^- ")) then .out += [.cur] | .cur = {url: ([$l | capture("^- pypi: (?<u>\\S+)")][0].u // null), name: null}
  elif ($l | test("^[^ ]")) or $l == "" then .out += [.cur] | .cur = null
  elif .cur == null then .
  elif ($l | test("^  name: ")) then .cur.name = ($l | sub("^  name: "; "") | sub("[[:space:]]+$"; ""))
  elif ($l | test("^  url: ")) and .cur.url == null then .cur.url = ($l | sub("^  url: "; "") | sub("[[:space:]]+$"; ""))
  else . end) | .out | map(select(. != null and (.url // "" | startswith("git+")) and .name != null));
# A repository as host plus path, so that scheme, user, case, a trailing slash and a trailing .git do not count.
def repokey: if . == null then null
  else ascii_downcase | sub("^git\\+"; "") | sub("^[a-z][a-z0-9+.-]*://"; "") | sub("^[^/@]*@"; "")
       | sub(":[0-9]+/"; "/") | sub(":"; "/") | sub("/+$"; "") | sub("\\.git$"; "") | sub("/+$"; "") end;
def subkey: if . == null then null else gsub("^/+|/+$"; "") | if . == "" then null else . end end;
def locked($name): [$lock | lockentries[] | select(.name | norm == $name) | .url | urlparts]
  | unique_by([.rev, .commit, (.url | repokey), (.subdirectory | subkey)]);
# Every extract task of a manifest: the extract key of a pixi tasks table, or the cmd of a tasks.extract table, as a
# string, from the default, feature and tasks.extract tables. A task in any other form (an array, a cmd that is not a
# string) sets bad and adds no command.
def task: split("\n") | reduce .[] as $l ({h: "", cmds: [], bad: false};
  if ($l | test("^[[:space:]]*\\[")) then .h = ($l | sub("\\][[:space:]]*#.*$"; "]") | gsub("[[:space:]]"; ""))
  elif (.h | test("^\\[(tool\\.pixi\\.)?(feature\\.[^.\\]]+\\.)?tasks\\]$")) and ($l | test("^[[:space:]]*extract[[:space:]]*="))
  then (([$l | capture("cmd" + strval)][0] // [$l | capture("^[[:space:]]*extract" + strval)][0])
        | if . == null then null else pick end) as $c
       | if $c == null then .bad = true else .cmds += [$c] end
  elif (.h | test("^\\[(tool\\.pixi\\.)?(feature\\.[^.\\]]+\\.)?tasks\\.extract\\]$")) and ($l | test("^[[:space:]]*cmd[[:space:]]*="))
  then ([$l | capture("^[[:space:]]*cmd" + strval)][0] | if . == null then null else pick end) as $c
       | if $c == null then .bad = true else .cmds += [$c] end
  else . end);
# The task runs the packaged module only when its command starts with one of the real invocations.
def runsmodule: test("^\\s*(python3?\\s+-m\\s+rdl_extract|rdl-extract|rdl_extract)(\\s|$)");
def pinlist($k): [$pins[] | .[$k] // empty | split(" | ")[] | pinparts]
  | unique_by([.rev, (.git | repokey), (.subdirectory | subkey)]);
# One version for a package from its answer, manifest pin(s) and lock entry: the value they agree on.
def agree($ref; $p; $l): ([$ref] + [$p[].rev] + [$l[].rev] | map(select(. != null)) | unique) as $v
  | ([$p[].git, $l[].url] | map(select(. != null) | repokey) | unique | length > 1) as $rd
  | ([$p[].subdirectory, $l[].subdirectory] | map(select(. != null) | subkey | select(. != null)) | unique | length > 1) as $sd
  | (($v | length) > 1 or ($p | length) > 1 or ($l | length) > 1 or $rd or $sd) as $d
  # A manifest pin with no rev, tag or branch follows a moving branch. A lock entry with only a commit gives no
  # version evidence. Neither can agree with any version.
  | (($p | any(.rev == null)) or ($l | any(.rev == null))) as $norev
  | {values: $v, disagree: $d, srcdiff: ($rd or $sd), norev: $norev,
     value: (if ($d | not) and ($norev | not) and ($v | length) == 1 then $v[0] else null end)};
# The differing sources, for a disagreement that a single revision does not explain.
def sources($p; $l): ([$p[] | "manifest pin \(.git // "?")\(if .subdirectory then " (" + .subdirectory + ")" else "" end)"]
  + [$l[] | "lock entry \(.url // "?")\(if .subdirectory then " (" + .subdirectory + ")" else "" end)#\(.commit // "?")"]) | join(", ");
def verwhy($what; $a): if $a.disagree then "the \($what) pins disagree"
  elif $a.norev then "the \($what) manifest pin or lock entry names no revision"
  elif $a.value == null then "the \($what) version is missing"
  else "the \($what) is pinned at a commit, not a release tag: read its source at that commit" end;

($a.template) as $tv
| pinlist("runtime") as $rp | pinlist("framework") as $fp
| locked("rdl-extract") as $rl | locked("query-builder") as $fl
| ([$py, $px] | map(task)) as $tasks
| ($tasks | map(.cmds) | add | unique) as $cmds
| (($cmds | length) > 1) as $multi
| (if $multi then null else $cmds[0] // null end) as $task
| ($tasks | any(.bad)) as $taskbad
| (($rp | length) > 0 or $a.runtime_ref != null or ($rl | length) > 0) as $packaged
| (($fp | length) > 0 or $a.framework_ref != null or ($fl | length) > 0) as $fwused
| (if $packaged then "packaged"
   elif ($task // "" | test("scripts/run_extract\\.py")) or $runner == "impl" then "legacy"
   else "unknown" end) as $layout
| agree($a.runtime_ref; $rp; $rl) as $ra | agree($a.framework_ref; $fp; $fl) as $fa
| (if $ra.value | tagv then $ra.value else null end) as $rv
| (if $fa.value | tagv then $fa.value else null end) as $fv
| (try ($compat | fromjson) catch null) as $cj
| ([if $tv == null then "template_version" else empty end,
    (if $layout == "packaged" then
       (if $cj == null then "template_compat" else empty end),
       (if $a.runtime_ref == null then "runtime_ref" else empty end),
       (if ($rp | length) == 0 then "runtime_pin" else empty end),
       (if ($rl | length) == 0 then "runtime_lock" else empty end)
     else empty end),
    (if $fwused then
       (if $a.framework_ref == null then "framework_ref" else empty end),
       (if ($fp | length) == 0 then "framework_pin" else empty end),
       (if ($fl | length) == 0 then "framework_lock" else empty end)
     else empty end),
    (if $task == null and ($taskbad | not) and ($multi | not) then "extract_task" else empty end)]) as $missing
| ($layout == "legacy" and ($tv | tagv) != null and ge($tv; "v0.5.2")) as $legacy_mismatch
| ($layout == "packaged" and $task != null and ($task | runsmodule | not)) as $wrongtask
| ($layout == "packaged" and $rv != null and ($tv | tagv) != null and $rv != $tv and $cj != null
   and (($cj.supported_runtimes // []) | index($rv)) == null) as $notlisted
| (if $layout != "packaged" then null
   elif $multi then "more than one extract task is defined, so the selected one is unknown"
   elif $taskbad then "the extract task is in a form this check cannot read, so the selected one is unknown"
   elif $task == null then "no extract task was found, so the selected run is unknown"
   elif $wrongtask then "the extract task does not run rdl_extract, so the selected run is not the packaged runtime"
   elif $notlisted then "scaffold_compat.json does not list the selected runtime, so its guarantees are unknown"
   else null end) as $selwhy
| ([($a.unparsed[] | "the .copier-answers.yml value of \(.) is in a form this check cannot read"),
    ($pins | to_entries[] | select(.value.unparsed == true)
      | "\(.key) names rdl-extract or query-builder in a form this check cannot read"),
    (if $ra.norev then "the runtime manifest pin or lock entry names no revision, so its version is unknown"
     else empty end),
    (if $fa.norev then "the framework manifest pin or lock entry names no revision, so its version is unknown"
     else empty end),
    (if $ra.disagree then "the runtime pins disagree: \($ra.values | join(", ")) (runtime_ref, manifest pin, pixi.lock)"
        + (if ($ra.values | length) <= 1 or $ra.srcdiff then ": the sources differ: \(sources($rp; $rl))" else "" end)
     else empty end),
    (if $fa.disagree then "the framework pins disagree: \($fa.values | join(", ")) (framework_ref, manifest pin, pixi.lock)"
        + (if ($fa.values | length) <= 1 or $fa.srcdiff then ": the sources differ: \(sources($fp; $fl))" else "" end)
     else empty end),
    (if $taskbad then "the extract task is in a form this check cannot read" else empty end),
    (if $layout == "legacy" and $tv != null and ($tv | tagv) == null
     then "the template version \($tv) is not a release tag, so the legacy runner version is unknown" else empty end),
    (if $legacy_mismatch then "template \($tv) renders the packaged runtime (v0.5.2 and later), but REF has no runtime pin"
     else empty end),
    (if $multi then "more than one extract task is defined, so the selected one is unknown" else empty end),
    (if $wrongtask
     then "the extract task runs \($task | @json), not the rdl_extract module" else empty end),
    (if $notlisted
     then "the template compat file scripts/scaffold_compat.json does not list runtime \($rv) among its supported runtimes"
     else empty end)]) as $problems
| [{name: "internal_extract_marker", rt: "v0.5.2", fw: null},
   {name: "supplied_cohort_load", rt: "v0.5.2", fw: "v0.7.2"},
   {name: "supplied_step_handoff", rt: "v0.5.9", fw: "v0.7.2"},
   {name: "supplied_kinds", rt: "v0.5.11", fw: "v0.10.0"},
   {name: "recorded_sql_binding", rt: "v0.5.11", fw: null}] as $table
| ($table | map(. as $g
   | ("runtime \($g.rt)" + (if $g.fw then " and framework \($g.fw)" else "" end)) as $needs
   | if $layout == "unknown" then {state: "unknown", why: "the extract runner layout is unknown"}
     elif $layout == "legacy" then
       (if $legacy_mismatch or ($tv | tagv) == null
        then {state: "unknown", why: "the legacy runner version is unknown or does not match the layout"}
        else {state: "no", why: "the legacy runner scripts/run_extract.py of template \($tv) predates the packaged runtime"} end)
     elif $selwhy != null then {state: "unknown", why: $selwhy}
     else
       (if ($rp | length) == 0 or ($rl | length) == 0 then {state: "unknown", why: "the runtime pin or lock is missing"}
        elif $rv == null then {state: "unknown", why: verwhy("runtime"; $ra)}
        elif ge($rv; $g.rt) then {state: "yes", why: "runtime \($rv)"}
        else {state: "no", why: "runtime \($rv) is older than \($g.rt)"} end) as $r
       | (if $g.fw == null then {state: "yes", why: null}
          elif $fwused | not then {state: "no", why: "no query-builder framework is pinned"}
          elif ($fp | length) == 0 or ($fl | length) == 0 then {state: "unknown", why: "the framework pin or lock is missing"}
          elif $fv == null then {state: "unknown", why: verwhy("framework"; $fa)}
          elif ge($fv; $g.fw) then {state: "yes", why: "framework \($fv)"}
          else {state: "no", why: "framework \($fv) is older than \($g.fw)"} end) as $f
       | if $r.state == "no" or $f.state == "no" then {state: "no", why: ([$r, $f] | map(select(.state == "no") | .why) | join("; "))}
         elif $r.state == "unknown" or $f.state == "unknown"
         then {state: "unknown", why: ([$r, $f] | map(select(.state == "unknown") | .why) | join("; "))}
         else {state: "yes", why: ([$r.why, $f.why] | map(select(. != null)) | join(", "))} end
     end
   | {key: $g.name, value: (. + {needs: $needs})}) | from_entries) as $guarantees
| {ref: $ref, commit: $commit, layout: $layout,
   template: {source: $a.source, version: $tv,
              compat: (if $cj == null then null else {interface_level: $cj.interface_level,
                                                      supported_runtimes: ($cj.supported_runtimes // null)} end)},
   runtime: {ref: $a.runtime_ref, pin: ($rp[0] // null), lock: ($rl[0] // null), version: $rv},
   framework: {ref: $a.framework_ref, pin: ($fp[0] // null), lock: ($fl[0] // null), version: $fv},
   execution: (if $layout == "packaged" then
                 {task: $task, implementation: (if ($task // "" | runsmodule) then "rdl_extract" else null end),
                  command: (if $task == null then null else "pixi run extract -- <runner arguments>" end),
                  framework_command: (if $task == null then null
                                      else "pixi run --environment framework extract -- <runner arguments>" end),
                  shim: (if $runner == "shim" then "scripts/run_extract.py" else null end)}
               elif $layout == "legacy" then
                 {task: $task, implementation: "scripts/run_extract.py",
                  command: (if $task == null then null else "pixi run extract -- <runner arguments>" end),
                  framework_command: null, shim: null}
               else {task: $task, implementation: null, command: null, framework_command: null, shim: null} end),
   source: (if $layout == "packaged" then
              (($rp[0].subdirectory // $rl[0].subdirectory) // null) as $sub
              | {repository: ($rp[0].git // $rl[0].url // null), subdirectory: $sub, rev: $ra.value,
                 commit: ($rl[0].commit // null),
                 compat: (if $sub == null then null else $sub + "/src/rdl_extract/compat.json" end)}
            elif $layout == "legacy" then {path: "scripts/run_extract.py", commit: $commit}
            else null end),
   guarantees: $guarantees,
   template_newer_than_runtime: (if $layout == "packaged" and ($tv | tagv) != null and $rv != null
                                 then ($tv | tagv) > ($rv | tagv) else null end),
   missing: $missing, problems: $problems,
   status: (if ($missing | length) == 0 and ($problems | length) == 0 then "complete" else "incomplete" end)}'

cmd_runtime() {
  [ $# -le 1 ] || usage
  sr_need_jq
  command -v git >/dev/null 2>&1 || sr_die 2 "git is required to read the commit"
  local ref="${1:-HEAD}" c answers="" a key v unparsed='[]' f pins='{}' pin out rc=0 runner=absent
  case "$ref" in ""|-*) sr_die 2 "unsafe ref: $ref" ;; esac
  # No .sqlreview/ is needed: an operator or an engineer asks this before any review exists.
  if [ -n "${SQLREVIEW_ROOT:-}" ]; then SR_ROOT="$(sr_abspath "$SQLREVIEW_ROOT")"
  else SR_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || sr_die 2 "not inside a git repository"; fi
  c="$(git -C "$SR_ROOT" rev-parse --verify --quiet "$ref^{commit}" 2>/dev/null)" || sr_die 2 "unknown ref: $ref"
  tmp="$(mktemp -d)" || sr_die 2 "mktemp failed"
  # tmp is deliberately not local: the EXIT trap runs after this function returns and reads it then.
  trap 'rm -rf "$tmp"' EXIT
  a='{"template":null,"source":null,"runtime_ref":null,"framework_ref":null}'
  if answers="$(git -C "$SR_ROOT" show "$c:./.copier-answers.yml" 2>/dev/null)"; then
    for key in _commit _src_path runtime_ref framework_ref; do
      v="$(printf '%s\n' "$answers" | jq -Rsc --arg k "$key" "$RL_ANSWER_JQ")" || sr_die 2 "cannot read .copier-answers.yml"
      # true marks a form that the single-line rule cannot read: report it, never guess its value.
      if [ "$v" = true ]; then unparsed="$(printf '%s' "$unparsed" | jq -c --arg k "$key" '. + [$k]')"; v=null; fi
      case "$key" in _commit) key=template ;; _src_path) key=source ;; esac
      a="$(printf '%s' "$a" | jq -c --arg k "$key" --argjson v "$v" '.[$k] = $v')" || sr_die 2 "cannot read .copier-answers.yml"
    done
    if [ "$(printf '%s\n' "$answers" | jq -Rsr "$RL_ANSWER_FORMS_JQ")" = true ] &&
       [ "$(printf '%s' "$unparsed" | jq 'length')" -eq 0 ]; then
      unparsed='["runtime_ref or framework_ref"]'
    fi
  fi
  a="$(printf '%s' "$a" | jq -c --argjson u "$unparsed" '.unparsed = $u')"
  for f in pyproject.toml pixi.toml; do
    : > "$tmp/$f"
    if git -C "$SR_ROOT" show "$c:./$f" > "$tmp/$f" 2>/dev/null; then
      pin="$(jq -Rsc "$RL_PIN_JQ" < "$tmp/$f")" || sr_die 2 "cannot read $f"
      pins="$(printf '%s' "$pins" | jq -c --arg f "$f" --argjson p "$pin" '.[$f] = $p')"
    else : > "$tmp/$f"; fi
  done
  git -C "$SR_ROOT" show "$c:./pixi.lock" > "$tmp/lock" 2>/dev/null || : > "$tmp/lock"
  git -C "$SR_ROOT" show "$c:./scripts/scaffold_compat.json" > "$tmp/compat" 2>/dev/null || : > "$tmp/compat"
  if git -C "$SR_ROOT" show "$c:./scripts/run_extract.py" > "$tmp/runner" 2>/dev/null; then
    if grep -q 'rdl_extract' "$tmp/runner"; then runner=shim; else runner=impl; fi
  fi
  out="$(jq -n --argjson a "$a" --argjson pins "$pins" --rawfile lock "$tmp/lock" --rawfile py "$tmp/pyproject.toml" \
    --rawfile px "$tmp/pixi.toml" --rawfile compat "$tmp/compat" --arg runner "$runner" --arg ref "$ref" --arg commit "$c" \
    "$RL_RUNTIME_JQ")" \
    || sr_die 2 "cannot assemble the runtime report"
  printf '%s\n' "$out"
  if [ "$(printf '%s' "$out" | jq -r .status)" != complete ]; then
    printf '%s' "$out" | jq -r '(.missing[] | "runtime note: missing " + .), (.problems[] | "runtime note: " + .)' >&2
    if printf '%s' "$out" | jq -e '.problems | any(test("pins disagree"))' >/dev/null; then
      printf '%s\n' "next: run pixi run pin-check and pixi run lock-verify in the project, and fix the pins before you name a guarantee" >&2
    fi
    rc=10
  fi
  return "$rc"
}

cmd_environment() {
  local ticket=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --ticket) [ $# -ge 2 ] && [ -z "$ticket" ] || usage
                case "$2" in ""|-*) sr_die 1 "unsafe ticket: $2" ;; esac
                ticket="$2"; shift 2 ;;
      *) break ;;
    esac
  done
  [ $# -eq 2 ] || usage
  sr_need_jq
  command -v git >/dev/null 2>&1 || sr_die 2 "git is required to read the commits"
  sr_require_root
  local run_ref="$1" head_ref="$2" run head r h fp tmp inhead=null ledger acc=null cands cand sha valid lapsed=0 status doc needticket=0 ledger_ok=null srccheck="" srcstate="" srcreason=""
  local srctargets=""
  case "$run_ref" in ""|-*) sr_die 2 "unsafe ref: $run_ref" ;; esac
  case "$head_ref" in ""|-*) sr_die 2 "unsafe ref: $head_ref" ;; esac
  run="$(git -C "$SR_ROOT" rev-parse --verify --quiet "$run_ref^{commit}" 2>/dev/null)" ||
    sr_die 2 "unknown ref: $run_ref (give the commit of the operator run)"
  head="$(git -C "$SR_ROOT" rev-parse --verify --quiet "$head_ref^{commit}" 2>/dev/null)" ||
    sr_die 2 "unknown ref: $head_ref (give the checked hand-off or release head)"
  if git -C "$SR_ROOT" merge-base --is-ancestor "$run" "$head" 2>/dev/null; then inhead=true
  elif [ $? -eq 1 ]; then inhead=false; fi
  r="$(rl_env_at "$run")" || sr_die 2 "cannot read the execution environment at $run_ref"
  h="$(rl_env_at "$head")" || sr_die 2 "cannot read the execution environment at $head_ref"
  tmp="$(mktemp)" || sr_die 2 "mktemp failed"
  printf '%s' "$h" | jq -cS . > "$tmp" || { rm -f "$tmp"; sr_die 2 "cannot fingerprint the environment"; }
  fp="$(sr_sha256 "$tmp")" || { rm -f "$tmp"; sr_die 2 "cannot fingerprint the environment"; }
  rm -f "$tmp"
  # The acceptance must be committed at HEAD and the ledger must pass its schema: a waiver of another kind, an
  # uncommitted draft or an agent login never lifts the hold.
  if ledger="$(git -C "$SR_ROOT" show "$head:./$SR_DIR/ledger.json" 2>/dev/null)"; then
    if printf '%s' "$ledger" | jq -e -s 'length == 1' >/dev/null 2>&1 &&
       printf '%s' "$ledger" | jq -e --arg mode store -f "$SR_SCRIPT_DIR/sqlreview-ledger.jq" >/dev/null 2>&1; then
      ledger_ok=true
      # Only the entry of the ticket counts. Without --ticket the one entry of a one-entry ledger counts, so an
      # acceptance of another ticket never lifts this hold.
      local pool='def pool: if $ticket != "" then [.entries[] | select(.ticket == $ticket)]
                            elif (.entries | length) == 1 then .entries else [] end;'
      [ -n "$ticket" ] || [ "$(printf '%s' "$ledger" | jq '.entries | length')" -le 1 ] || needticket=1
      cands="$(printf '%s' "$ledger" | jq -c --arg run "$run" --arg fp "$fp" --arg ticket "$ticket" "$pool"'
        [pool[] | .ticket as $t | (.environment_acceptances // [])[]
         | select(.run_commit == $run and .environment_sha256 == $fp)
         | {ticket: $t, by, at, source, head_sha}] | .[]')" || cands=""
      # An acceptance counts only when its head_sha is HEAD or an ancestor of it, so a copied entry fails.
      valid=""
      while IFS= read -r cand; do
        [ -n "$cand" ] || continue
        sha="$(printf '%s' "$cand" | jq -r .head_sha)"
        case "$sha" in *[!0-9a-f]*|"") continue ;; esac
        [ "${#sha}" = 40 ] || continue
        git -C "$SR_ROOT" cat-file -e "$sha^{commit}" 2>/dev/null || continue
        if git -C "$SR_ROOT" merge-base --is-ancestor "$sha" "$head" 2>/dev/null; then valid="$valid$cand"$'\n'; fi
      done <<EOA
$cands
EOA
      lapsed="$(printf '%s' "$ledger" | jq -r --arg run "$run" --arg fp "$fp" --arg ticket "$ticket" "$pool"'
        [pool[] | (.environment_acceptances // [])[] | select(.run_commit == $run and .environment_sha256 != $fp)] | length')" || lapsed=0
      # The human rule (#570): the acceptance counts only when its source comment is verified. Without
      # an authenticated gh, offline or on an API error it is unverified, and the hold stays. Every candidate is tried in order, and
      # the first one that verifies wins. Without one, an unverified candidate outranks a refuted one, else the first reports. An environment with no
      # change never reads the network, because no acceptance can matter.
      if [ -n "$valid" ] && [ "$(printf '%s' "$r" | jq -cS .)" != "$(printf '%s' "$h" | jq -cS .)" ]; then
        while IFS= read -r cand; do
          [ -n "$cand" ] || continue
          # The source must be on the hand-off PR or the ticket of the entry that holds the acceptance.
          srctargets="$(printf '%s' "$ledger" | jq -c --arg t "$(printf '%s' "$cand" | jq -r .ticket)" \
            'first(.entries[] | select(.ticket == $t))' | sr_source_targets)" || srctargets=""
          srccheck="$(sr_gh_source_check "$(printf '%s' "$cand" | jq -r .source)" "$(printf '%s' "$cand" | jq -r .by)" \
            acceptance "$run" "" "$(printf '%s' "$cand" | jq -r .at)" "$srctargets")"
          # Unverified (it could not be read) outranks refuted, so the next step is to run again with access.
          if [ "$acc" = null ] || { [ "$srcstate" != unverified ] && [ "${srccheck%%$'\t'*}" = unverified ]; }; then
            acc="$cand"; srcstate="${srccheck%%$'\t'*}"; srcreason=""
            [ "$srcstate" = verified ] || srcreason="${srccheck#*$'\t'}"
          fi
          if [ "${srccheck%%$'\t'*}" = verified ]; then
            acc="$cand"; srcstate=verified; srcreason=""; break
          fi
        done <<EOV
$valid
EOV
      elif [ -n "$valid" ]; then
        acc="${valid%%$'\n'*}"
      fi
    else
      ledger_ok=false
      printf 'environment note: %s/ledger.json at the head fails the ledger check, so no acceptance is read\n' "$SR_DIR" >&2
    fi
  fi
  doc="$(jq -n --argjson r "$r" --argjson h "$h" --arg run_ref "$run_ref" --arg run "$run" --arg head_ref "$head_ref" \
    --arg head "$head" --argjson inhead "$inhead" --arg fp "$fp" --argjson acc "${acc:-null}" --argjson ledger_ok "$ledger_ok" \
    --arg srcstate "$srcstate" --arg srcreason "$srcreason" '
    def change($kind; $path; $a; $b): if $a == $b then empty else {kind: $kind, path: $path, from: $a, to: $b} end;
    def empty_env: .runtime_ref == null and .framework_ref == null and .answers_unparsed == null and .lock == null
      and all(.pins[]; .runtime == null and .framework == null and .unparsed == null);
    [change("runtime_ref"; ".copier-answers.yml"; $r.runtime_ref; $h.runtime_ref),
     change("framework_ref"; ".copier-answers.yml"; $r.framework_ref; $h.framework_ref),
     change("answers_unparsed"; ".copier-answers.yml"; $r.answers_unparsed; $h.answers_unparsed),
     (("pyproject.toml", "pixi.toml") as $f
      | change("runtime_pin"; $f; $r.pins[$f].runtime; $h.pins[$f].runtime),
        change("framework_pin"; $f; $r.pins[$f].framework; $h.pins[$f].framework),
        change("pin_unparsed"; $f; $r.pins[$f].unparsed; $h.pins[$f].unparsed)),
     change("lock"; "pixi.lock"; $r.lock; $h.lock)] as $changes
    | (if ($r | empty_env) and ($h | empty_env) then "not-pinned"
       elif ($changes | length) == 0 then "unchanged"
       elif $acc != null and $srcstate == "verified" then "accepted"
       elif $acc != null then "unverified"
       else "changed" end) as $status
    | {run: {ref: $run_ref, commit: $run}, head: {ref: $head_ref, commit: $head}, run_in_head: $inhead,
       status: $status, changes: $changes, environment_sha256: $fp, ledger_ok: $ledger_ok,
       acceptance: (if $status == "accepted" or $status == "unverified" then $acc else null end),
       acceptance_source: (if $acc == null or $status == "unchanged" or $status == "not-pinned" then null
                           else {state: $srcstate, reason: (if $srcstate == "verified" then null else $srcreason end)} end),
       hold: ($status == "changed" or $status == "unverified")}')" ||
    sr_die 2 "cannot assemble the environment evidence"
  printf '%s\n' "$doc"
  status="$(printf '%s' "$doc" | jq -r .status)"
  local kinds
  kinds="$(printf '%s' "$doc" | jq -r '[.changes[] | .kind + " (" + .path + ")"] | join(", ")')"
  [ "$inhead" != false ] || printf 'environment note: the head %s does not contain the run commit %s\n' \
    "$(printf '%s' "$head" | cut -c1-12)" "$(printf '%s' "$run" | cut -c1-12)" >&2
  case "$status" in
    not-pinned)
      printf 'environment note: no environment pin was found, so the environment is not compared\n' >&2 ;;
    accepted)
      printf 'environment accepted: %s changed after the operator run, accepted by %s (%s)\n' "$kinds" \
        "$(printf '%s' "$doc" | jq -r '.acceptance.by')" "$(printf '%s' "$doc" | jq -r '.acceptance.source')" >&2 ;;
    unverified)
      printf 'environment hold: %s changed after the operator run, and the acceptance by %s is %s: %s\n' "$kinds" \
        "$(printf '%s' "$doc" | jq -r '.acceptance.by')" "$srcstate" "$srcreason" >&2
      if [ "$srcstate" = unverified ]; then
        printf 'next: run environment again with gh installed and authenticated (gh auth login, or GH_TOKEN for gh), so the source comment can be read\n' >&2
      else
        printf 'next: the source must be a comment on the deliverable PR by the login in by that names run %s and accepts it\n' \
          "$(printf '%s' "$run" | cut -c1-12)" >&2
      fi
      return 12 ;;
    changed)
      printf 'environment hold: the execution environment changed between the operator run %s and the head %s: %s\n' \
        "$(printf '%s' "$run" | cut -c1-12)" "$(printf '%s' "$head" | cut -c1-12)" "$kinds" >&2
      [ "$needticket" = 0 ] || printf 'environment note: the ledger has several entries, so no acceptance is read: pass --ticket TICKET\n' >&2
      [ "${lapsed:-0}" = 0 ] || printf 'environment note: an acceptance for this run names another environment, so it lapsed\n' >&2
      [ "$ledger_ok" != false ] || printf 'next: repair the ledger first (sqlreview.sh ledger check), then read the acceptance again\n' >&2
      printf 'next: a new authorised operator run at the head, or a human acceptance recorded in the ledger (environment_acceptances) for run %s and environment %s\n' \
        "$(printf '%s' "$run" | cut -c1-12)" "$(printf '%s' "$fp" | cut -c1-12)" >&2
      return 12 ;;
  esac
  return 0
}

cmd_amend_check() {
  sr_need_jq
  local rows kind id field rule out="" rc=0 nl='
' name="" have_name=0 target=""
  # Arguments: FILE or --stdin, then optionally --name NAME, the record name from the file name.
  while [ $# -gt 0 ]; do
    case "$1" in
      --stdin) [ -z "$target" ] || usage; target=--stdin ;;
      --name) [ $# -ge 2 ] && [ "$have_name" = 0 ] || usage; name="$2"; have_name=1; shift ;;
      "") usage ;;
      *) [ -z "$target" ] || usage; target="$1" ;;
    esac
    shift
  done
  [ -n "$target" ] || usage
  # The rows are the ones the evidence hold reads (sr_amend_rows, SR_AMEND_JQ): a parse failure
  # is one fixed row, because jq error text can quote a value (no-echo). Only bad rows are findings
  # here. Standard input goes straight to jq, with no temporary file to clean up.
  if [ "$target" = --stdin ]; then
    rows="$(sr_amend_rows)"
  else
    # Inside the project, data/ and unreviewed sql/ paths are refused (#516). The output is rule lines only.
    sr_guard_input "$target" outside-ok
    [ -f "$target" ] || sr_die 2 "amend-check: the record file does not exist"
    rows="$(sr_amend_rows "$target")"
  fi
  if [ "$have_name" = 1 ] && ! sr_amend_name_ok "$name"; then out="(name): $SR_AMEND_NAME_RULE"; fi
  while IFS="$(printf '\t')" read -r kind id field rule; do
    if [ "$kind" = bad ]; then out="$out${out:+$nl}$field: $rule"; fi
  done <<EOT
$rows
EOT
  if [ -n "$out" ]; then printf '%s\n' "$out"; rc=4; else printf 'ok\n'; fi
  return "$rc"
}

# --- outputs (#568) ---------------------------------------------------------------------------
# The marked outputs of one SQL file, one line each: "ok<TAB>name<TAB>delivery" or "bad<TAB>line". A marker is a
# whole-line `-- @extract: <name> [file|internal]` comment outside block comments, strings and quoted
# identifiers, as the runner reads it. A trailing word other than file or internal is bad, as in the runner.
rl_markers() { # <sql file>
  LC_ALL=C awk '
    function scan(s,   i, n, c, c2) {
      n = length(s); i = 1
      while (i <= n) {
        c = substr(s, i, 1); c2 = substr(s, i, 2)
        if (depth > 0) {
          if (c2 == "/*") { depth++; i += 2; continue }
          if (c2 == "*/") { depth--; i += 2; continue }
          i++; continue
        }
        if (q != "") {
          if (c == q) { if (substr(s, i + 1, 1) == q) { i += 2; continue } q = "" }
          i++; continue
        }
        if (c2 == "--") return
        if (c2 == "/*") { depth = 1; i += 2; continue }
        if (c == "\047") q = "\047"; else if (c == "\"") q = "\""; else if (c == "[") q = "]"
        i++
      }
    }
    {
      line = $0; sub(/\r$/, "", line)
      if (NR == 1 && index(line, "\357\273\277") == 1) line = substr(line, 4)
      if (depth == 0 && q == "" && tolower(line) ~ /^[ \t]*--[ \t]*@extract:/) {
        rest = line
        sub(/^[ \t]*--[ \t]*@[Ee][Xx][Tt][Rr][Aa][Cc][Tt]:[ \t]*/, "", rest); sub(/[ \t]+$/, "", rest)
        n = split(rest, w, /[ \t]+/); flag = (n >= 2) ? tolower(w[2]) : ""
        if (n < 1 || n > 2 || w[1] !~ /^[A-Za-z0-9_][A-Za-z0-9_-]*$/ || (flag != "" && flag != "file" && flag != "internal")) {
          print "bad\t" NR; next
        }
        print "ok\t" w[1] "\t" (flag == "" ? "sheet" : flag); next
      }
      scan(line)
    }' "$1"
}

# Can the check read this SQL file as the runner does? 0 yes, 1 it holds a NUL byte (UTF-16), 2 it holds a line
# break that the runner honours and awk does not. The checks work on bytes, so they do not depend on the locale.
rl_sql_readable() { # <sql file>
  local f="$1" n1 n2 last cr
  n1="$(LC_ALL=C tr -d '\000' < "$f" | wc -c)"; n2="$(wc -c < "$f")"
  [ $((n1)) -eq $((n2)) ] || return 1
  cr="$(printf '\r')"
  if LC_ALL=C grep -q -e "[$(printf '\013\014\034\035\036')]" -e "$(printf '\302\205')" \
       -e "$(printf '\342\200\250')" -e "$(printf '\342\200\251')" -e "$cr." "$f"; then return 2; fi
  last="$(tail -c 1 "$f" | od -An -tx1 | tr -d ' ')"
  [ "$last" != 0d ] || return 2
  return 0
}

# The rows of every outputs table in one Markdown document: a table whose header has an Output (or Output name)
# column and a Delivery (or Delivery kind) column. One "row<TAB>name<TAB>kind" line per row, then "tables<TAB>N".
# Backticks and bold marks are removed, and paired emphasis marks around the name. The kind is the whole cell, in lower
# case, with surrounding punctuation and emphasis marks removed: it must then be sheet, file or internal, else it is
# "invalid". Raw HTML blocks (the CommonMark block-level tag names, and pre, script, style, textarea) are skipped. A row whose
# output cell is not a marker name is a template placeholder and is not read, so an empty shell proves nothing.
rl_doc_outputs() { # <markdown file>
  # LC_ALL=C: gawk in a UTF-8 locale counts characters, so substr(s, 4) would cut more than the 3 BOM bytes.
  LC_ALL=C awk '
    function cell(s) { gsub(/\001/, "|", s); gsub(/`/, "", s); gsub(/\*\*/, "", s); sub(/^[ \t]+/, "", s); sub(/[ \t]+$/, "", s); return s }
    # Paired emphasis marks around a name: *x*, _x_, **x**, __x__. A lone leading mark belongs to the name.
    function unemph(s, c) {
      while (length(s) > 2) {
        c = substr(s, 1, 1)
        if ((c != "*" && c != "_") || substr(s, length(s), 1) != c) break
        s = substr(s, 2, length(s) - 2)
      }
      return s
    }
    function cells(s, a) { gsub(/\\\|/, "\001", s); sub(/^ ? ? ?\|/, "", s); sub(/\|[ \t]*$/, "", s); return split(s, a, /\|/) }
    # A fence marker: at most 3 spaces of indent, then 3 or more backticks or tildes. Returns the run length, or 0.
    function fence(s, c, k, t) {
      t = s; sub(/^ */, "", t)
      if (length(s) - length(t) > 3) return 0
      c = substr(t, 1, 1)
      if (c != "`" && c != "~") return 0
      k = 1; while (substr(t, k + 1, 1) == c) k++
      if (k < 3) return 0
      fch = c; frest = substr(t, k + 1)
      return k
    }
    { sub(/\r$/, ""); if (NR == 1 && index($0, "\357\273\277") == 1) $0 = substr($0, 4) }
    infence {
      k = fence($0)
      if (k >= flen && fch == fc && frest ~ /^[ \t]*$/) infence = 0
      next
    }
    {
      hadc = 0; out = ""; rest = $0
      while (rest != "") {
        if (incomment) {
          p = index(rest, "-->"); hadc = 1
          if (p == 0) { rest = ""; break }
          rest = substr(rest, p + 3); incomment = 0; continue
        }
        p = index(rest, "<!--")
        if (p == 0) { out = out rest; rest = ""; break }
        out = out substr(rest, 1, p - 1); rest = substr(rest, p + 4); incomment = 1; hadc = 1
      }
      $0 = out
      if (hadc && $0 ~ /^[ \t]*$/) next
    }
    {
      k = fence($0)
      if (k) { infence = 1; flen = k; fc = fch; st = 0; next }
    }
    # A raw HTML block is not table structure. It runs to the next blank line, or for pre, script, style and
    # textarea to the closing tag.
    inhtml == 1 { if ($0 ~ /^[ \t]*$/) inhtml = 0; next }
    inhtml == 2 { if (index(tolower($0), hclose)) inhtml = 0; next }
    match($0, /^ ? ? ?</) {
      tl = tolower(substr($0, RLENGTH))
      if (tl ~ /^<(pre|script|style|textarea)([ \t>]|$)/) {
        match(tl, /^<[a-z]+/); hclose = "</" substr(tl, 2, RLENGTH - 1) ">"
        st = 0; if (!index(tl, hclose)) inhtml = 2
        next
      }
      # CommonMark type 6: only the block-level tag names start a block. An inline tag or an autolink is text.
      if (tl ~ /^<\/?(address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul)([ \t]|\/?>|$)/) { st = 0; inhtml = 1; next }
    }
    st == 1 {
      if ($0 ~ /^ ? ? ?\|[ \t:|-]+$/) { st = 2; tables++; next }
      st = 0
    }
    st == 2 {
      if ($0 !~ /^ ? ? ?\|/) { st = 0; next }
      cells($0, r); name = cell(r[oc]); kind = tolower(cell(r[dc])); sub(/^[^a-z0-9]+/, "", kind); sub(/[^a-z0-9]+$/, "", kind)
      if (kind !~ /^(sheet|file|internal)$/) kind = "invalid"
      # A name written as one code span is literal, so its underscores stay.
      raw = r[oc]; sub(/^[ \t]+/, "", raw); sub(/[ \t]+$/, "", raw)
      if (raw !~ /^`[^`]*`$/) name = unemph(name)
      if (name ~ /^[A-Za-z0-9_][A-Za-z0-9_-]*$/) print "row\t" name "\t" kind
      next
    }
    st == 3 { if ($0 !~ /^ ? ? ?\|/) st = 0; else next }
    st == 0 && /^ ? ? ?\|/ {
      n = cells($0, h); oc = 0; dc = 0
      for (i = 1; i <= n; i++) {
        t = tolower(cell(h[i]))
        if (t == "output" || t == "output name") oc = i
        if (t == "delivery" || t == "delivery kind") dc = i
      }
      st = (oc && dc) ? 1 : 3
    }
    END { print "tables\t" (tables + 0) }' "$1"
}

cmd_outputs() {
  local runbook="" dictionary="" uat="" d f slug sql sha role path line rc=0 reviews="" names="" given="" tab
  tab="$(printf '\t')"
  while [ $# -gt 0 ]; do
    case "$1" in
      --runbook|--dictionary|--uat|--slug) [ $# -ge 2 ] || usage ;;
      *) usage ;;
    esac
    case "$1" in
      --runbook) runbook="$2" ;; --dictionary) dictionary="$2" ;; --uat) uat="$2" ;;
      --slug) given="$given$2
" ;;
    esac
    shift 2
  done
  [ -n "$runbook" ] && [ -n "$dictionary" ] && [ -n "$uat" ] || usage
  sr_need_jq
  # Each document goes through the shared guard first: no data/, no unreviewed sql/, nothing outside the project.
  for path in "$runbook" "$dictionary" "$uat"; do sr_guard_input "$path"; done
  sr_require_root
  RL_TMP="$(mktemp -d)" || sr_die 2 "cannot create a temporary directory"
  # The directory goes away on every exit, also when sr_die stops the command.
  trap 'rm -rf "$RL_TMP"' EXIT
  trap 'exit 2' HUP INT TERM
  local tmp="$RL_TMP"
  : > "$tmp/markers"; : > "$tmp/problems"; : > "$tmp/docs"; : > "$tmp/read"
  if [ -n "$given" ]; then
    # Newline-separated and read line by line, so that no slug is split or expanded as a glob.
    while IFS= read -r slug; do
      [ -n "$slug" ] || continue
      sr_safe_slug "$slug"
      [ -e "$SR_REVIEWS/$slug/review.json" ] || [ -L "$SR_REVIEWS/$slug/review.json" ] ||
        sr_die 2 "unknown review slug: $slug"
      case "
$names" in *"
$slug
"*) ;; *) names="$names$slug
" ;; esac
    done <<< "$given"
  else
    # Every directory, dot-names and names with spaces included, one per line. An unsafe name stops with exit 2,
    # as an unreadable review does, because a review that is skipped by name could hide an unlisted output.
    # A symlink is listed too, so that the shared slug guard refuses it.
    # A name with a newline or another unsafe character would be split or missed below, so it stops first.
    if [ -n "$(find "$SR_REVIEWS" -mindepth 1 -maxdepth 1 -name '*[!A-Za-z0-9_%.-]*' -print 2>/dev/null | head -n 1)" ]; then
      sr_die 2 "unsafe review directory name under $SR_DIR/reviews/ (allowed: letters, digits, _, %, . and -): rename or remove it"
    fi
    names="$(find "$SR_REVIEWS" -mindepth 1 -maxdepth 1 \( -type d -o -type l \) -exec basename {} \; 2>/dev/null | LC_ALL=C sort)"
    [ -z "$names" ] || names="$names
"
    while IFS= read -r slug; do
      [ -n "$slug" ] || continue
      sr_safe_slug "$slug"
    done <<< "$names"
  fi
  # The reviewed SQL of each review. The file must be the reviewed SQL, so a coverage result never describes
  # SQL that nobody reviewed. A directory with no review.json (a scope only) is skipped. A review.json that
  # has no usable sql_path is a coverage problem, not a skip. A malformed one is exit 2.
  while IFS= read -r slug; do
    [ -n "$slug" ] || continue
    f="$SR_REVIEWS/$slug/review.json"
    [ -e "$f" ] || [ -L "$f" ] || continue
    sr_safe_slug "$slug"
    if [ -L "$f" ] || [ ! -f "$f" ]; then
      printf 'review %s: review.json is a symlink or not a regular file, so the review cannot be read\n' "$slug" >> "$tmp/problems"
      continue
    fi
    sql="$(jq -r 'if (.sql_path | type) == "string" then .sql_path else "" end' "$f" 2>/dev/null)" || sr_die 2 "cannot read review $slug"
    sha="$(jq -r '.sql_sha256 | strings' "$f" 2>/dev/null)" || sr_die 2 "cannot read review $slug"
    if [ -z "$sql" ]; then
      printf 'review %s: review.json has no sql_path (a non-empty string), so its outputs cannot be read\n' "$slug" >> "$tmp/problems"
      continue
    fi
    sr_safe_path "$sql"
    reviews="$reviews $slug"
    if [ ! -f "$SR_ROOT/$sql" ]; then
      printf 'review %s: its SQL is missing, so its outputs cannot be read\n' "$slug" >> "$tmp/problems"; continue
    fi
    if [ "$(sr_sha256 "$SR_ROOT/$sql")" != "$sha" ]; then
      printf 'review %s: the SQL file is not the reviewed SQL (run sqlreview.sh status)\n' "$slug" >> "$tmp/problems"
      continue
    fi
    rl_sql_readable "$SR_ROOT/$sql" && line=0 || line=$?
    case "$line" in
      0) ;;
      1) sr_die 2 "review $slug: the SQL holds a NUL byte (UTF-16?), and the check reads UTF-8 SQL only" ;;
      *) sr_die 2 "review $slug: the SQL holds a line break the check cannot read (a lone CR, VT, FF, 0x1c-0x1e, NEL, U+2028 or U+2029): use LF or CRLF" ;;
    esac
    rl_markers "$SR_ROOT/$sql" > "$tmp/m" || sr_die 2 "cannot read the SQL of review $slug"
    if grep -q '^bad' "$tmp/m"; then
      line="$(awk -F"$tab" '$1 == "bad" { print $2; exit }' "$tmp/m")"
      sr_die 2 "review $slug: the -- @extract: marker on line $line is not '<name>', '<name> file' or '<name> internal', as the runner needs"
    fi
    awk -F"$tab" -v s="$slug" '$1 == "ok" { print s "\t" $2 "\t" $3 }' "$tmp/m" >> "$tmp/markers"
    line="$(grep -c '^ok' "$tmp/m" || true)"
    printf '%s\t%s\n' "$slug" "$line" >> "$tmp/read"
    [ "$line" -gt 0 ] ||
      printf 'review %s: its SQL has no -- @extract: marker, so its outputs cannot be checked\n' "$slug" >> "$tmp/problems"
  done <<< "$names"
  [ -n "$reviews" ] || [ -s "$tmp/problems" ] || sr_die 2 "no review in $SR_DIR/reviews/, so no reviewed output can be checked"
  for role in runbook dictionary uat; do
    case "$role" in runbook) path="$runbook" ;; dictionary) path="$dictionary" ;; uat) path="$uat" ;; esac
    sr_path_printable "$path" || path="(a path that is not shown)"
    case "$role" in runbook) f="$runbook" ;; dictionary) f="$dictionary" ;; uat) f="$uat" ;; esac
    if [ -f "$f" ]; then
      rl_doc_outputs "$f" | jq -R --arg role "$role" --arg path "$path" -s '
        split("\n") | map(select(length > 0) | split("\t")) as $l
        | {role: $role, path: $path, exists: true,
           tables: ([$l[] | select(.[0] == "tables") | .[1] | tonumber][0] // 0),
           rows: [$l[] | select(.[0] == "row") | {name: .[1], delivery: .[2]}]}' > "$tmp/doc.$role" ||
        sr_die 2 "cannot read the $role"
    else
      jq -n --arg role "$role" --arg path "$path" '{role: $role, path: $path, exists: false, tables: 0, rows: []}' > "$tmp/doc.$role"
    fi
    cat "$tmp/doc.$role" >> "$tmp/docs"
  done
  jq -n --rawfile m "$tmp/markers" --rawfile p "$tmp/problems" --rawfile rd "$tmp/read" --slurpfile docs "$tmp/docs" '
    ($m | split("\n") | map(select(length > 0) | split("\t") | {slug: .[0], name: .[1], delivery: .[2]})) as $marks
    | ($marks | group_by(.name) | map({name: .[0].name, deliveries: (map(.delivery) | unique),
                                       slugs: (map(.slug) | unique)})) as $outs
    | {runbook: "runbook", dictionary: "data dictionary", uat: "UAT checklist"} as $label
    | ($p | split("\n") | map(select(length > 0))) as $review_problems
    | ($outs | map(select(.deliveries | length > 1)
        | "output \(.name) has more than one delivery in the reviewed SQL: \(.deliveries | join(", "))")) as $sql_problems
    | ($rd | split("\n") | map(select(length > 0) | split("\t") | {slug: .[0], outputs: (.[1] | tonumber)})) as $read
    | ([$docs[] | . as $d | "the \($label[$d.role]) \($d.path)" as $w
        | if $d.exists | not then "\($w) does not exist"
          elif $d.tables == 0 then "\($w) has no outputs table (a Markdown table with Output and Delivery columns)"
          else
            ($d.rows | group_by(.name)) as $g
            | ($g[] | select(map(.delivery) | unique | length > 1)
                | "\($w) gives output \(.[0].name) more than one delivery"),
              ($g[] | select(map(.delivery) | unique | length == 1)
                | select(.[0].delivery | IN("sheet", "file", "internal") | not)
                | "\($w) gives output \(.[0].name) a delivery that is not sheet, file or internal"),
              ($outs[] | select(.deliveries | length == 1) | . as $o
                | [$d.rows[] | select(.name == $o.name)] as $r
                | if ($r | length) == 0 then "\($w) omits output \($o.name) (\($o.deliveries[0]))"
                  elif (($r | map(.delivery) | unique) as $k
                        | ($k | length) == 1 and ($k[0] | IN("sheet", "file", "internal")) and $k[0] != $o.deliveries[0])
                  then "\($w) gives output \($o.name) the delivery \($r[0].delivery), the reviewed SQL marks it \($o.deliveries[0])"
                  else empty end),
              ($g[] | select($review_problems | length == 0) | .[0].name as $n | select([$outs[] | .name] | index($n) | not)
                | "\($w) lists output \($n), which no reviewed SQL marks")
          end]) as $doc_problems
    | ($review_problems + $sql_problems + $doc_problems) as $problems
    | {status: (if ($problems | length) == 0 then "covered" else "stop" end),
       reviews: $read,
       outputs: [$outs[] | {name, delivery: (if (.deliveries | length) == 1 then .deliveries[0] else .deliveries end), slugs}],
       documents: [$docs[] | {role, path, exists, tables,
                              outputs: (.rows | map(.delivery |= (if IN("sheet", "file", "internal") then . else "invalid" end)) | unique)}],
       problems: $problems}' > "$tmp/out" || sr_die 2 "cannot assemble the coverage result"
  cat "$tmp/out"
  if jq -e '.status == "stop"' "$tmp/out" >/dev/null; then
    jq -r '.problems[] | "coverage stop: " + .' "$tmp/out" >&2
    printf '%s\n' "next: make each named document list every marked output with its delivery kind, then run outputs again" >&2
    rc=13
  fi
  return "$rc"
}

# The release candidate rule for a new approval (#608). The release skill reads the candidate with git show and never
# checks it out, so the candidate can be HEAD, the commit of the record's own tag, the upstream tip of the current
# branch, or the remote default branch tip (origin/HEAD, else origin/main). Each form must be an ancestor of HEAD or HEAD
# itself. The tip of any other remote-tracking branch is refused: a stale feature-branch tip can be an ancestor of HEAD,
# and the claims would then be compared with older reviews. The guard calls this for a write that makes a record
# approved or changes the commit or claims of an approved record. Prints "ok <form>" (0) or one "approved:" line (4).
cmd_candidate() {
  sr_need_jq
  command -v git >/dev/null 2>&1 || { printf 'approved: git is needed to check the release candidate commit\n'; return 4; }
  local target="" grafts doc commit tag tagshow defshow root head full tagc up def defref form="" ref tip other="" rc=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --stdin) [ -z "$target" ] || usage; target=--stdin ;;
      "") usage ;;
      *) [ -z "$target" ] || usage; target="$1" ;;
    esac
    shift
  done
  [ -n "$target" ] || usage
  if [ "$target" = --stdin ]; then doc="$(cat)"
  else
    sr_guard_input "$target" outside-ok
    [ -f "$target" ] || sr_die 2 "candidate: the record file does not exist"
    doc="$(cat -- "$target")"
    # A record file names its own project, as in check: resolve HEAD and the refs there, not in the cwd.
    rl_root_from_path "$target"
  fi
  # A parse failure is one fixed line: jq error text can quote a value (no-echo).
  commit="$(printf '%s' "$doc" | jq -r 'if type == "object" then (.commit | strings) else error("x") end' 2>/dev/null)" ||
    { printf 'approved: the record is not one JSON object, so its commit cannot be checked\n'; return 4; }
  tag="$(printf '%s' "$doc" | jq -r '.tag | strings' 2>/dev/null)" || tag=""
  # A full id only: git resolves a short id or a name through refs first, so a tag can stand in for a commit.
  case "$commit" in
    ""|*[!0-9a-f]*) commit="" ;;
  esac
  case "${#commit}" in 40|64) ;; *) commit="" ;; esac
  [ -n "$commit" ] || { printf 'approved: commit must be the full commit id (40 hexadecimal characters, or 64 in a SHA-256 repository) of the release candidate commit\n'; return 4; }
  # The tag is echoed only when it is a valid ref name, so a value with a newline or a control code cannot forge a line.
  tagshow="(none)"
  if [ -n "$tag" ]; then
    if git check-ref-format "refs/tags/$tag" 2>/dev/null; then tagshow="$tag"; else tagshow="(invalid)"; fi
  fi
  if [ -n "${SQLREVIEW_ROOT:-}" ]; then root="$(sr_abspath "$SQLREVIEW_ROOT")"
  else root="$(git rev-parse --show-toplevel 2>/dev/null)" || root=""; fi
  [ -n "$root" ] || { printf 'approved: the project has no HEAD commit, so the release candidate cannot be checked\n'; return 4; }
  # Replace refs and a grafts file rewrite ancestry, so an agent could forge "is an ancestor of HEAD". Ignore replace
  # refs for every git call below and refuse the check when a grafts file exists.
  local GIT_NO_REPLACE_OBJECTS=1; export GIT_NO_REPLACE_OBJECTS
  grafts="$(git -C "$root" rev-parse --git-path info/grafts 2>/dev/null)" || grafts=""
  case "$grafts" in ""|/*) ;; *) grafts="$root/$grafts" ;; esac
  if [ -n "$grafts" ] && [ -e "$grafts" ]; then
    printf 'approved: the project has a git grafts file, which changes commit ancestry, so the release candidate cannot be checked; remove the grafts file\n'
    return 4
  fi
  head="$(git -C "$root" rev-parse --verify --quiet 'HEAD^{commit}' 2>/dev/null)" ||
    { printf 'approved: the project has no HEAD commit, so the release candidate cannot be checked\n'; return 4; }
  full="$(git -C "$root" rev-parse --verify --quiet "$commit^{commit}" 2>/dev/null)" || full=""
  [ "$full" = "$commit" ] ||
    { printf 'approved: commit %s is not a commit in this clone; fetch it, or set commit to the release candidate commit\n' "$commit"; return 4; }
  tagc=""
  if [ -n "$tag" ] && git check-ref-format "refs/tags/$tag" 2>/dev/null; then
    tagc="$(git -C "$root" rev-parse --verify --quiet "refs/tags/$tag^{commit}" 2>/dev/null)" || tagc=""
  fi
  # The upstream counts only as a remote-tracking branch: a local branch can be set as upstream (branch -u).
  up=""
  case "$(git -C "$root" rev-parse --symbolic-full-name '@{upstream}' 2>/dev/null)" in
    refs/remotes/*) up="$(git -C "$root" rev-parse --verify --quiet '@{upstream}^{commit}' 2>/dev/null)" || up="" ;;
  esac
  # The default branch counts only as a remote-tracking branch of origin. When origin/HEAD points anywhere else, there
  # is no default form: origin/main is then not a silent fallback.
  def=""
  if defref="$(git -C "$root" symbolic-ref --quiet refs/remotes/origin/HEAD 2>/dev/null)"; then :
  else defref=refs/remotes/origin/main; fi
  case "$defref" in
    refs/remotes/origin/*) def="$(git -C "$root" rev-parse --verify --quiet "$defref^{commit}" 2>/dev/null)" || def="" ;;
    *) defref="" ;;
  esac
  if [ "$full" = "$head" ]; then form=head
  elif [ -n "$tagc" ] && [ "$full" = "$tagc" ]; then form=tag
  elif [ -n "$up" ] && [ "$full" = "$up" ]; then form=upstream
  elif [ -n "$def" ] && [ "$full" = "$def" ]; then form=default
  fi
  if [ -z "$form" ]; then
    defshow="${defref#refs/remotes/}"; [ -n "$defshow" ] || defshow="none"
    # Name every other remote-tracking branch whose tip is this commit, so the refusal says why that tip is not enough.
    while IFS= read -r ref; do
      [ -n "$ref" ] || continue
      tip="${ref%% *}"; ref="${ref#* }"
      if [ "$tip" = "$full" ] && [ "$ref" != "${defref#refs/remotes/}" ]; then other="${other:+$other, }$ref"; fi
    done <<EOF_REFS
$(git -C "$root" for-each-ref --format='%(objectname) %(refname) %(symref)' refs/remotes 2>/dev/null | awk 'NF == 2 { print $1, $2 }' | sed 's# refs/remotes/# #' | LC_ALL=C sort -k2)
EOF_REFS
    if [ -n "$other" ]; then
      printf 'approved: commit %s is the tip of the remote-tracking branch %s, which is neither the upstream of the current branch nor the remote default branch (%s). Set commit to HEAD (%s), the commit of the tag %s, the upstream tip or the remote default branch tip\n' \
        "$full" "$other" "$defshow" "$head" "$tagshow"
    else
      printf 'approved: commit %s is not a release candidate. Set commit to HEAD (%s), the commit of the tag %s%s, the upstream tip of the current branch or the remote default branch tip (%s)\n' \
        "$full" "$head" "$tagshow" "${tagc:+ ($tagc)}" "$defshow"
    fi
    return 4
  fi
  git -C "$root" merge-base --is-ancestor "$full" "$head" 2>/dev/null || rc=$?
  if [ "$rc" != 0 ]; then
    printf 'approved: commit %s (%s) is not an ancestor of HEAD (%s); release from a commit that this branch contains\n' "$full" "$form" "$head"
    return 4
  fi
  printf 'ok %s\n' "$form"
}

cmd="${1:-}"
[ -n "$cmd" ] || usage
shift
# -h or --help, alone or after a subcommand, prints this text on stdout and exits 0. It runs before
# any project lookup, so it works outside a request repository.
case "$cmd" in -h|--help|help) help_text; exit 0 ;; esac
for arg in "$@"; do case "$arg" in -h|--help) help_text; exit 0 ;; esac; done
# File arguments go through the shared guard (#516): no data/, no unreviewed sql/, nothing outside the project.
case "$cmd" in
  # A release record is checked or rendered anywhere (it is not project input), so only data/ and unreviewed
  # sql/ inside an initialised project are refused, as for amend-check.
  check|candidate) [ $# -lt 1 ] || [ "$1" = --stdin ] || sr_guard_input "$1" outside-ok ;;
  render) [ $# -lt 1 ] || sr_guard_input "$1" outside-ok ;;
esac
case "$cmd" in
  evidence) cmd_evidence "$@" ;;
  environment) cmd_environment "$@" ;;
  runtime) cmd_runtime "$@" ;;
  amend-check) cmd_amend_check "$@" ;;
  fetch-command) cmd_fetch_command "$@" ;;
  check) cmd_check "$@" ;;
  candidate) cmd_candidate "$@" ;;
  render) cmd_render "$@" ;;
  criteria) cmd_criteria "$@" ;;
  outputs) cmd_outputs "$@" ;;
  *) usage ;;
esac
