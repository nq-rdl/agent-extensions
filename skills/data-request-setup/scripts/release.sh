#!/usr/bin/env bash
# release.sh — evidence and record helper for /data-request:release (#407). The skill drafts the
# researcher-facing release body; this helper answers the questions it must not guess, and checks
# and renders the analyst's record. It writes no file: the skill writes the record, the guard checks it.
# No command here uses the network. Evidence reads local refs only: fetch before you run it.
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
#                            PEP 508 string: the blob id of that manifest, so any change to it holds). A manifest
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
#                              not-pinned  no environment pin was found at either commit, so the environment is
#                                          not compared (exit 0)
#                            environment_sha256 is the fingerprint of the execution dependencies at HEAD, so an
#                            acceptance lapses when they change again. The acceptance is read only from
#                            .sqlreview/ledger.json committed at HEAD (environment_acceptances, see the triage
#                            ledger reference), never from the working tree. A CI waiver (gate_waivers) never
#                            accepts it. The applicability of each review (evidence) and the evidence of the
#                            operator run stay separate questions. Exit 12 on the hold, with the compared
#                            commits, the changed kinds and the next step on stderr.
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
#                            one violation per line, exit 4; "ok" otherwise. Inside the project,
#                            an approved record without a criteria table fails when the sidecar
#                            at its commit has a live criterion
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
#
# -h or --help (alone or after any subcommand) prints this text and exits 0, also outside a project.
# Exit codes: 0 ok · 1 usage · 2 error (unknown ref or slug, no jq or git) · 3 not initialised ·
# 4 invalid record · 10 at least one review does not apply to REF (evidence), or the criteria
# table is held (criteria) · 11 release held by the amend gate (evidence): a part in
# .sqlreview/amendments/*.json is handed off, empty, malformed or done by a commit outside REF.
# The JSON is still printed. 11 takes precedence over 10. --no-amend-hold never gives 11 ·
# 12 the execution environment changed after the operator run and no acceptance names it (environment).
set -u
SR_SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
# shellcheck source=sqlreview-lib.sh
. "$SR_SCRIPT_DIR/sqlreview-lib.sh"
# shellcheck source=sqlreview-lifts.sh
. "$SR_SCRIPT_DIR/sqlreview-lifts.sh"   # for _sr_release_tag, the stable X.Y.Z rule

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
def release_errors:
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
         (.questions | arr | .[] | objects | select(.resolution == null) | "approved: \(.id | safe_id("^Q[1-9][0-9]*$")) is unresolved"),
         (((.criteria | type) == "object") as $itemised
          | ("summary", "assumptions") as $s
          | if any(.claims | arr | .[] | objects; .section == $s and kept and limitation_shown($itemised)) then empty
            else "approved: no kept claim in \($s)" end)
       end),
      rc_errors
  end;
def src_label:
  if .kind == "review" then "review \(.slug) \(.item) r\(.revision)"
  elif .kind == "scope" then "scope \(.slug)\(if .item then " " + .item else "" end) r\(.revision)"
  else "file \(.path)@\(.ref)" end;
def claim_line:
  "- \(if .decision == "pending" then "[pending] " + .proposed else .final end)"
  + " <!-- \(.id): \(.sources | map(src_label) | join("; ")) -->";
def section_lines($s):
  ((.criteria | type) == "object") as $itemised
  | [.claims[] | select(.section == $s and (kept or .decision == "pending") and limitation_shown($itemised)) | claim_line]
  | if length == 0 then ["_No claims yet._"] else . end | join("\n");
def render:
  (if .status == "draft"
   then "> **Draft, not approved.** Resolve the pending claims and open questions below before release.\n\n"
   else "" end)
  + "## Extraction Summary\n\n" + section_lines("summary") + "\n\n"
  + rc_section
  + "## Extraction Assumptions / Important limitations\n\n" + section_lines("assumptions") + "\n"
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

# Validate a record read from $1 (a file) and print its violations; returns 4 when any.
rl_check_file() {
  local out more
  out="$(jq -r -L "$SR_SCRIPT_DIR" "$RL_JQ"' release_errors' "$1" 2>/dev/null)" || { printf 'not valid JSON\n'; return 4; }
  more="$(rl_itemised_without_table "$1")"
  [ -z "$out" ] && [ -z "$more" ] && return 0
  [ -z "$out" ] || printf '%s\n' "$out"
  [ -z "$more" ] || printf '%s\n' "$more"
  return 4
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
      rl_check_file "$f"; rc=$? ;;
  esac
  [ "$rc" -eq 0 ] && printf 'ok\n'
  return "$rc"
}

cmd_render() {
  sr_need_jq
  [ $# -eq 1 ] || usage
  [ -f "$1" ] || sr_die 2 "no such file: $1"
  local errs
  errs="$(rl_check_file "$1")" || { printf '%s\n' "$errs" >&2; exit 4; }
  jq -r -L "$SR_SCRIPT_DIR" "$RL_JQ"' render' "$1"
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
  for f in "$SR_ROOT/$SR_DIR"/amendments/*.json; do
    [ -e "$f" ] || continue
    # A record file name prints only in the shape that the guard allows (no-echo), as status does.
    sr_amend_label "$f"
    rel="$SR_DIR/amendments/$SR_AMEND_NAME.json"
    sr_no_symlinks "$f" || exit 2
    rows="$(sr_amend_rows "$f")"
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
rl_scope_current() { # <slug> <commit>
  local slug="$1" commit="$2" doc sql full gc at="" body tmp known
  doc="$(git -C "$SR_ROOT" show "$commit:./$SR_DIR/reviews/$slug/scope.json" 2>/dev/null)" || return 2
  sql="$(printf '%s' "$doc" | jq -r '.sql_path // "" | strings' 2>/dev/null)" || return 2
  full="$(printf '%s' "$doc" | jq -r '.sql_sha256 // "" | strings' 2>/dev/null)" || return 2
  [ -z "$sql" ] || sr_safe_path "$sql"
  tmp="$(mktemp -d)" || return 2
  if [ -n "$sql" ] && git -C "$SR_ROOT" show "$commit:./$sql" > "$tmp/sql" 2>/dev/null; then at="$(sr_sha256 "$tmp/sql")"; fi
  if [ "$at" = "$full" ]; then rm -rf "$tmp"; return 0; fi
  if [ -z "$at" ] || [ -z "$full" ] || ! body="$(sr_body_sha256 "$tmp/sql")"; then rm -rf "$tmp"; return 1; fi
  known="$(printf '%s' "$doc" | jq -r '(.sql_body_sha256, (.header_revisions // [] | .[]? | .sql_body_sha256)) | strings' 2>/dev/null)"
  gc="$(printf '%s' "$doc" | jq -r '.git_commit // "" | strings' 2>/dev/null)" || gc=""
  case "$gc" in
    ""|*[!0-9a-f]*) ;;
    *) if git -C "$SR_ROOT" show "$gc:./$sql" > "$tmp/base" 2>/dev/null && [ "$(sr_sha256 "$tmp/base")" = "$full" ]; then
         known="$known
$(sr_body_sha256 "$tmp/base" || true)"
       fi ;;
  esac
  rm -rf "$tmp"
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
# and a PEP 508 string, quoted or triple-quoted, that holds a package name and a specifier or marker. A bare quoted name in a list, a table header such as a task table, and a mention inside the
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
     or (($l | join("\n") | test("\"\"\"|\u0027\u0027\u0027")) and ($glued > $whole or $jglued > $whole)))}'
# The text of .copier-answers.yml on stdin to the value of the top-level key $k, as PyYAML reads it: the last line
# wins. A value that starts with a block, anchor, alias, tag, flow or other marker is true, which no string value can be. An empty
# value, or an unquoted ~ or null in any of its YAML spellings, is null.
RL_ANSWER_JQ="$RL_COMMENT_JQ"'
split("\n") | map(select(startswith($k + ":"))) | if length == 0 then null else
  (.[-1] | .[($k | length + 1):] | sub("^[[:space:]]+"; "")) as $v
  | if ($v | test("^[|>&*!\\[{]")) then true
    else ($v | uncomment_with(true) | sub("[[:space:]]+$"; "")
            | (if test("^\u0027") then gsub("\u0027\u0027"; "\u0027") else . end)
            | sub("^[\"\u0027]"; "") | sub("[\"\u0027]$"; "")
            | if test("^(~|null|Null|NULL)$") or length == 0 then null else . end) end end'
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
  local run_ref="$1" head_ref="$2" run head r h fp tmp inhead=null ledger acc=null cands cand sha lapsed=0 status doc needticket=0 ledger_ok=null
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
      acc=null
      while IFS= read -r cand; do
        [ -n "$cand" ] || continue
        sha="$(printf '%s' "$cand" | jq -r .head_sha)"
        case "$sha" in *[!0-9a-f]*|"") continue ;; esac
        [ "${#sha}" = 40 ] || continue
        git -C "$SR_ROOT" cat-file -e "$sha^{commit}" 2>/dev/null || continue
        if git -C "$SR_ROOT" merge-base --is-ancestor "$sha" "$head" 2>/dev/null; then acc="$cand"; break; fi
      done <<EOA
$cands
EOA
      lapsed="$(printf '%s' "$ledger" | jq -r --arg run "$run" --arg fp "$fp" --arg ticket "$ticket" "$pool"'
        [pool[] | (.environment_acceptances // [])[] | select(.run_commit == $run and .environment_sha256 != $fp)] | length')" || lapsed=0
    else
      ledger_ok=false
      printf 'environment note: %s/ledger.json at the head fails the ledger check, so no acceptance is read\n' "$SR_DIR" >&2
    fi
  fi
  doc="$(jq -n --argjson r "$r" --argjson h "$h" --arg run_ref "$run_ref" --arg run "$run" --arg head_ref "$head_ref" \
    --arg head "$head" --argjson inhead "$inhead" --arg fp "$fp" --argjson acc "${acc:-null}" --argjson ledger_ok "$ledger_ok" '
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
       elif $acc != null then "accepted"
       else "changed" end) as $status
    | {run: {ref: $run_ref, commit: $run}, head: {ref: $head_ref, commit: $head}, run_in_head: $inhead,
       status: $status, changes: $changes, environment_sha256: $fp, ledger_ok: $ledger_ok,
       acceptance: (if $status == "accepted" then $acc else null end), hold: ($status == "changed")}')" ||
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
  check) [ $# -lt 1 ] || [ "$1" = --stdin ] || sr_guard_input "$1" outside-ok ;;
  render) [ $# -lt 1 ] || sr_guard_input "$1" outside-ok ;;
esac
case "$cmd" in
  evidence) cmd_evidence "$@" ;;
  environment) cmd_environment "$@" ;;
  amend-check) cmd_amend_check "$@" ;;
  fetch-command) cmd_fetch_command "$@" ;;
  check) cmd_check "$@" ;;
  render) cmd_render "$@" ;;
  criteria) cmd_criteria "$@" ;;
  *) usage ;;
esac
