#!/usr/bin/env bash
# sqlreview.sh — the data-request plugin's shared helper. One entry point, subcommands below.
# Shared by /data-request:setup, :bootstrap, :analyse and :explain via
#   S="${CLAUDE_PLUGIN_ROOT}/skills/setup/scripts"; bash "$S/sqlreview.sh" <command> ...
# and by the plugin's hooks. Contract: docs/specs/2026-09-15-sql-review-plugin-design.md §4.
#
#   init [--diff] [--apply PATH...] [--json]   create .sqlreview/ from the bundled default (plus an empty
#                                              reviews/.gitkeep so git keeps reviews/); never overwrites
#   status [--json] [--verbose]                reviews, their state and the next command (bootstrap first when the
#                                              SQL or intake changed after the scope, or to bind an unbound scope;
#                                              a commit before analyse when git lists the SQL or another source
#                                              that fingerprint refuses as uncommitted; an open amendment part
#                                              (.sqlreview/amendments/*.json, "handed off") gets its own line
#                                              for each part id with its next action, a record that fails
#                                              the amend check (release.sh amend-check) gets an invalid line
#                                              with each field and rule, and so does an amendment
#                                              in .sqlreview/ledger.json whose record file is missing; an
#                                              empty project names bootstrap; --verbose: why invalid/missing,
#                                              and the move that migrates a legacy-encoded slug); exit 3 when not initialised,
#                                              which includes a .sqlreview/ without config.json (a triage ledger alone);
#                                              a current review names the operator run, UAT and the triage hand-off
#                                              before explain until any ledger entry has a handoff object (an
#                                              entry whose artifact records its sql_path, else the only one) that
#                                              handed off this review: its reviews list names the slug, revision and
#                                              sql_sha256, or, for an older handoff without that list, its head_sha
#                                              contains the review's git_commit and the review is not recorded later
#                                              (by time when the hand-off date is a UTC timestamp, else by day; a
#                                              handoff reviews list not an array counts as unbound); such an older
#                                              handoff needs the hand-off head in local history, so a fetch or a
#                                              new hand-off with reviews restores it;
#                                              a new review revision or changed SQL names them again (#600), open lift
#                                              entries before that; a bound path outside sql/v<N>/ names the move first
#                                              missing bundled templates: JSON missing_templates, else one stderr line;
#                                              DATA_REQUEST_EXPECT_BUILD set and not matched: one stderr line
#   version [--json] [--expect DIGEST]         the plugin name, version and build digest of the tree this helper
#                                              runs from (the SHA-256 over its skills/, hooks/ and manifest files);
#                                              --expect: exit 10 unless the digest starts with DIGEST (12-64 hex)
#   slug PATH                                  slug for a project path; exit 5 on a conflicting binding. Readable:
#                                              sql/v1/cohort_pipeline/x.sql -> sql__v1__cohort_pipeline__x; an existing
#                                              legacy-encoded reviews/sql__v1__cohort%5Fpipeline__x/ is kept
#   check FILE | check --stdin                 validate a review/scope JSON; exit 4 with one violation per line
#   ledger [--session] get TICKET [--against REVISIONS]  load one triage entry; optional selective recheck
#   ledger [--session] set TICKET ENTRY         validate, lock and atomically save .sqlreview/ledger.json
#                                              --session uses durable user state, never writes a child repository
#   ledger check FILE                          validate a schema-1 triage ledger store; no init required
#   ledger [--session] waivers TICKET HEAD     one row per gate waiver: waived (source verified), unverified (the GitHub
#                                              REST API could not be read), refuted (the source fails a rule) or lapsed
#                                              (another head). Exit 0 means the ledger was read. Only waived passes the gate. The one network read here
#   lint FILE                                  prose code values (validated machine metadata exempt), provisional wording (not in quotes) or
#                                              unlinked decision sources; three columns, exit 10 when any
#   lint --notes SQL                           the builder's recorded assumption and limitation text in the analysis-notes
#                                              header (as notes reads it) through the lint and STE rules, before a regenerate:
#                                              one "<A|L><n>@<line>\t<field>\t<rule>\t<detail>" line per hit (rule provisional,
#                                              sentence-length, contraction, semicolon, abbreviation, decision-source or
#                                              code-value); exit 10 when any, 4 for a malformed header (#569)
#   lint --ste FILE                            also STE wording in intent and item text/rationale, any status: one
#                                              "<id>\t<field>\t<rule>\t<detail>" line per hit; exit 10 when any
#   criteria SLUG | criteria DRAFT             a scope's criteria_status against the schema 2 answers.intake.json at
#                                              the git top-level: states by kind, coverage of non-withdrawn criteria,
#                                              withdrawn, researcher-applies basis, one owning scope (a DRAFT path stands
#                                              in for its slug's scope). "<id>\t<field>\t<rule>" per finding, no values;
#                                              exit 10 when any, 2 operational. No sidecar or schema 1: no-itemised-criteria
#   pr-replies SLUG [--pr OWNER/REPO#N] [--since ISO8601]
#                                              read-only: the comments, reviews and review-line comments on the
#                                              deliverable PR that are newer than --since, one row each, oldest first:
#                                              "<time>\t<author login>\t<yes|no>\t<link>". yes: the author owns an open
#                                              question of SLUG. It never prints a comment body: open each link. PR:
#                                              --pr, else handoff.pr of the only ledger entry (exit 6 when there are
#                                              several entries or none, or when its handoff.reviews does not list
#                                              SLUG). Since: the earlier recorded_at of the published scope and review. Uses gh GETs only. Exit 5, nothing on stdout and one
#                                              "pr-replies: unverified: <reason>" line on stderr, when gh cannot read the
#                                              PR: unverified, never "no replies". Exit 0 with no rows: read, none newer
#   publish SLUG scope|review|lifts DRAFT             validate a staged copy, then atomically replace the final JSON
#                                              (a scope carrying criteria_status must pass criteria first). A scope
#                                              or review also runs lint and lint --ste: a new hit exits 4 with one
#                                              "<id>\t<field>\t<rule>" line each; a decision-source hit, a hit the
#                                              published revision had, or one in verbatim analyst-intake, lift or
#                                              notes-header text is a "lint-warning" line on stderr.
#                                              A scope or review also refuses (exit 4) a NEW assumption or limitation id
#                                              that the other record uses for other text: "<id>\t<list>\tid clash: ..."
#                                              (ids already in the published revision are kept, never refused; #571)
#   publish --reconfirm-all SLUG KIND DRAFT    same, but refuse any carried (carried_from_revision) confirmation
#   discard-draft [--unpublished] SLUG scope|review|lifts|questions
#                                              remove only reviews/SLUG/<kind>.draft.json; absent is a no-op. Exit 4
#                                              keeps a draft that may hold unpublished work: a revision newer than
#                                              the published record (or none published), the same revision with
#                                              other content, or a questions draft that differs from questions.json.
#                                              --unpublished removes it anyway
#   roles ENGINEER ANALYST                     update only the two confirmed role names in config.json
#   guard string-sql on|off                    set only guard.require_lift_for_string_sql in config.json
#   lifts-stale SLUG --tag TAG                  read-only JSON nudges for units newly present at a stable library tag
#                                              uses authenticated gh GETs; unavailable evidence is unknown, never absent
#   lifts-uncovered SLUG                        read-only JSON list of request-local TypedTable classes no ledger entry names
#   fingerprint SQL                            committed SQL at a clean HEAD: hashes, git_commit, git_dirty:false.
#                                              Also sql_normalised_sha256 and fingerprint_library_version from
#                                              query-builder's script_fingerprint (null when it is unavailable)
#   rebind SLUG --confirmed-by HANDLE          re-bind a review and its scope after a layout-only change: the exact hash
#                                              differs and the normalised hash is equal. One explicit engineer
#                                              confirmation; keeps every item confirmation, appends layout_rebinds
#                                              (old and new fingerprints, library versions); exit 10 when the
#                                              normalised hash differs or is absent, 6 when git cannot supply the
#                                              recorded SQL, 2 on a dirty tree
#   materialize SLUG scope|review REVISION OUTPUT  git show + SHA check of that revision into an external file; caller deletes it
#   snapshot SLUG SQL                          verify the final review against the committed SQL; no SQL writes
#   delta SLUG [scope|review]                  body binding + full hashes; exit 0 full/header-only, 10 body change, 6 no baseline
#                                              (a scope with no SQL binding names the bootstrap bind step, not the path)
#   next-id SLUG assumption|limitation         the next id (A<n> or L<n>) above every plain A<n>/L<n> number of that
#                                              kind in the slug's published scope and review, drafts and history;
#                                              read-only; ids like A-intake-3 are ignored. Allocate each new id with it
#   carryover SLUG DRAFT                       review draft items matching confirmed, still-valid scope items (JSON)
#   intake FILE REVISION [DRAFT]              read analyst answers sidecar; optional collision-safe scope draft merge
#                                              missing FILE is a legacy no-op (with DRAFT it prints the draft unchanged,
#                                              or exits 4 when the draft is not a readable file); invalid intake exits 4;
#                                              never writes; a refused merge names the draft field and its rule.
#                                              FILE named answers.intake.draft.json is read as a draft
#                                              (criteria may lack fingerprints, output adds "draft": true; no DRAFT merge)
#   intake-draft answers.intake.draft.json      stage the interview so far: read a sidecar-shaped JSON document on stdin,
#                                              validate it as a draft (see intake), then atomically replace the draft in the
#                                              current directory; prints "staged<TAB>decisions<TAB>questions". Needs no
#                                              .sqlreview/. Only that file name is written, never through a symlink;
#                                              exit 4 for an invalid document (the old draft stays), 2 for any other name
#   now                                        print the current UTC time as YYYY-MM-DDTHH:MM:SSZ, for confirmed_at
#   carryforward SLUG scope|review DRAFT       draft items whose previous-revision confirmation may be carried (JSON)
#                                              walk/bulk rows name the carried_* fields to clear (clear), and
#                                              first_binding is true when the scope had no SQL and the SQL now exists
#   carry-list SLUG carryover|carryforward DRAFT  write each carry question's items (id, basis, location, stored
#                                              text and rationale) to reviews/SLUG/carry-list.md, then print the
#                                              count, ids, bases and lines of each list (JSON)
#   remap SLUG [DRAFT]                         atomically remap unchanged location/logic ranges in a draft (JSON report)
#                                              default: review.draft.json, else scope.draft.json; seed from published JSON
#                                              changed/ambiguous ranges stay untouched in walk; never publish or confirm
#   impact SLUG                                heuristic: identifiers in the diff traced into unchanged lines
#   notes SQL [--against JSON] [--questions JSON] [--confirmed-by HANDLE]
#                                              read-only: parse the query-builder >= 0.6.0 analysis-notes header
#                                              (leading /* [inputs:] assumptions: / limitations: */ block in the first GO batch,
#                                              before any -- @extract: marker) into JSON {present, lines,
#                                              assumptions, limitations: [{text, rationale, lines}]}; a limitation's
#                                              consequence becomes its rationale; absent detail -> null; no header
#                                              -> present false, exit 0. --against adds match {id, rationale_same}
#                                              (same list, same text) from a review/scope/draft JSON, else null.
#                                              Scope --against adds scope_check: unmatched_header, rationale_differences,
#                                              and question_checks (all open scope-question/header pairs; NOT conflicts).
#                                              --questions selects a staged store; default: sibling questions.json, else
#                                              legacy projection. A declared missing store fails; stage fresh questions.
#                                              Review --against + explicit human HANDLE adds header_carry_over and
#                                              header_walk with git-source evidence; never sets confirmed_*.
#                                              Needs no .sqlreview/. Exit 4: malformed header or unknown first section,
#                                              "line N: why" on stderr
#   supplied SQL                               read-only, value-free check of the supplied tables of one SQL file (#516):
#                                              each -- @supplied: declaration with its name, kind (cohort, reference or
#                                              handoff), format, table and key, and whether the script creates, loads
#                                              (-- @supplied-load:) and joins (FROM, JOIN or a comma join, read across
#                                              lines and not DELETE FROM) the declared # table, has an
#                                              unmatched batch, and whether git tracks data/00_raw/<file>.dvc and
#                                              conf/base/supplied/<name>.template.csv, by existence only, never content. A
#                                              handoff has neither. needs: supplied_kinds for a reference or handoff
#                                              (release.sh runtime must report it yes). findings, by line or name and
#                                              rule, never a value: header-unreadable, unsafe-declaration, kind-format,
#                                              not-created, not-loaded, not-joined, no-unmatched-batch (a cohort or
#                                              handoff with no unmatched batch), inline-load, identifier-literal (a
#                                              literal compared with a personal, sensitive or health column, a key of a
#                                              cohort or handoff, an identifier-named column, or a quoted
#                                              prefix-and-digits value), no-dvc-pointer, no-template, provenance-unreadable.
#                                              literals lists each other VALUES list for review (a recorded code list may
#                                              use one). It never opens a file under data/. Exit 10 with findings and
#                                              "supplied finding:" lines on stderr. Passing is not permission.
#   public-check DRAFT | public-check --stdin  read-only check of a public issue or comment draft before it is filed (#527).
#                                              Generic forms, matched ignoring case: enquiry-or-approval-number,
#                                              non-library-link (GitHub with or without a scheme, or git@ form, outside the
#                                              owning libraries, or the service desk), request-file-reference, ledger-id
#                                              and confirmer. A library link must end its repo name at a slash, hash,
#                                              question mark, .git, space or bracket. Confirmer needs a handle: @name, an
#                                              email, or a token with a dot, underscore, hyphen or digit. Inside a git project it also reads the private references:
#                                              request answers (.copier-answers.yml, answers.yaml, read with CRLF, comments
#                                              and quotes removed, a leading BOM skipped, whole words only; a 3-digit
#                                              number counts), the git remotes (not an owning library, and a fork
#                                              does not register a library name) and each confirmed_by in .sqlreview/
#                                              except role words such as engineer or analyst. A draft that is a link
#                                              into data/ is refused. A hit names the line, the
#                                              class and the source name, never the value. JSON {sources, hits, status}.
#                                              Needs no .sqlreview/. Exit 10 with hits and "public-check hit:" lines on
#                                              stderr. A clean result is not permission: read the draft cold as well.
#   move OLDPATH NEWPATH                       rebind a review directory after the SQL moved (to the readable slug)
#                                              identical bytes keep carried evidence, changed bytes force reassessment,
#                                              and the markdown it replaces is rendered again
#   move PATH PATH                             migrate a legacy-encoded slug to the readable one (no rebind needed)
#   move --slug OLDSLUG NEWPATH                rebind a legacy review whose slug no current path derives
#   questions SLUG [scope|review]                  read shared question store (legacy projection if unmigrated)
#   migrate-questions SLUG                         create stable IDs from legacy strings; no document edits
#   publish-questions SLUG DRAFT                   validate and atomically update only questions.json
#   render SLUG scope|review|lifts                   JSON + templates/<kind>.md -> reviews/SLUG/<kind>.md
#                                              (a missing templates/<kind>.md is first installed from the bundled default)
#
# SQL paths (slug, fingerprint, snapshot, move's new path, notes, supplied, and the sql_path of drafts and records) and the
# intake sidecar are refused when their canonical path is under data/ or under sql/ outside a reviewed
# sql/v<N>/ directory (v[0-9]+([.-][0-9]+)*), or outside the project root, or cannot be resolved: exit 2, naming the rule (#516).
# Exit codes: 0 ok · 1 usage · 2 error · 3 not initialised · 4 invalid document or notes header · 5 slug conflict ·
# 6 no baseline · 10 differences or findings (init --diff / delta / lint / criteria / supplied / public-check).
set -u
SR_SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
# shellcheck source=sqlreview-lib.sh
. "$SR_SCRIPT_DIR/sqlreview-lib.sh"
. "$SR_SCRIPT_DIR/sqlreview-lifts.sh"
. "$SR_SCRIPT_DIR/sqlreview-questions.sh"
. "$SR_SCRIPT_DIR/sqlreview-pr-replies.sh"
SR_ASSETS="$SR_SCRIPT_DIR/../assets/sqlreview"

usage() {
  awk 'NR > 1 && !/^#/ { exit } NR > 1' "$0" | sed 's/^# \{0,1\}//' >&2
  exit 1
}

# ---------------------------------------------------------------------------------------------
# True when a project config.json differs from the bundled default only in the keys that `roles` and `guard`
# set: the two role names (nonempty strings) and guard.require_lift_for_string_sql (a boolean). Those are
# project settings, so init --diff reports the file as the same and setup asks no Keep or Replace for it.
_init_settings_only() { # <bundled config> <project config>
  jq -ne --slurpfile a "$1" --slurpfile b "$2" '
    ($b | length) == 1 and ($b[0] | type) == "object" and ($a[0] | del(.roles, .guard)) == ($b[0] | del(.roles, .guard))
    and ($b[0].roles | type) == "object" and ($b[0].roles | keys) == ($a[0].roles | keys)
    and all($b[0].roles[]; type == "string" and test("\\S"))
    and ($b[0].guard | type) == "object" and ($b[0].guard | keys) == ($a[0].guard | keys)
    and ($b[0].guard.require_lift_for_string_sql | type) == "boolean"' >/dev/null 2>&1
}

cmd_init() {
  local mode="create" json=0 apply=() root target f fdir state rc=0 any=0 entries="[]"
  while [ $# -gt 0 ]; do
    case "$1" in
      --diff) mode="diff" ;;
      --json) json=1 ;;
      --apply) mode="apply"; shift; while [ $# -gt 0 ]; do apply+=("$1"); shift; done; break ;;
      *) usage ;;
    esac
    shift
  done
  [ -d "$SR_ASSETS" ] || sr_die 2 "bundled default not found at $SR_ASSETS (plugin install incomplete)"
  root="$(sr_init_root)"
  target="$root/$SR_DIR"
  sr_no_symlinks "$target" || exit 2
  local files
  files="$(cd "$SR_ASSETS" && find . -type f | sed 's|^\./||' | sort)"

  if [ "$mode" = "apply" ]; then
    [ "${#apply[@]}" -gt 0 ] || sr_die 1 "--apply needs at least one path (relative to $SR_DIR/)"
    for f in "${apply[@]}"; do
      case "$f" in config.json|templates/scope.md|templates/review.md|templates/lifts.md) ;; *) sr_die 2 "unknown bundled path: $f" ;; esac
      printf '%s\n' "$files" | grep -Fxq -- "$f" || sr_die 2 "no such file in the bundled default: $f"
      sr_no_symlinks "$target/$f" || exit 2
      fdir="${f%/*}"; [ "$fdir" != "$f" ] || fdir=.
      mkdir -p "$target/$fdir" || sr_die 2 "cannot create target directory"
      cp "$SR_ASSETS/$f" "$target/$f" || sr_die 2 "cannot copy $f"
      printf 'applied\t%s\n' "$f"
    done
    return 0
  fi

  # A ledger saved before setup is session state, not an initialized project.
  # Complete only that exact ledger-only tree; any other existing state stays report-only.
  local ledger_only=0
  if [ -f "$target/ledger.json" ] &&
     [ -z "$(find "$target" -mindepth 1 -maxdepth 1 ! -name ledger.json -print)" ]; then
    ledger_only=1
  fi
  if [ "$mode" = "create" ] && { [ ! -d "$target" ] || [ "$ledger_only" = 1 ]; }; then
    for f in $files; do
      sr_no_symlinks "$target/$f" || exit 2
      fdir="${f%/*}"; [ "$fdir" != "$f" ] || fdir=.
      mkdir -p "$target/$fdir" || sr_die 2 "cannot create target directory"
      cp "$SR_ASSETS/$f" "$target/$f" || sr_die 2 "cannot copy $f"
    done
    # Git does not track an empty directory: a placeholder keeps reviews/ in a committed .sqlreview/
    # (#379). It is project state, not a bundled default, so --diff/--apply never report it; every
    # reader of reviews/ iterates slug directories only.
    mkdir -p "$target/reviews" || sr_die 2 "cannot create reviews"
    [ -e "$target/reviews/.gitkeep" ] || : > "$target/reviews/.gitkeep" || sr_die 2 "cannot create reviews/.gitkeep"
    # Review records hold hashes and commits only (#505). The ignore keeps legacy SQL copies out of git,
    # and keeps working drafts (<kind>.draft.json) out of a broad git add.
    sr_no_symlinks "$target/.gitignore" || exit 2
    [ -e "$target/.gitignore" ] ||
      printf '%s\n' '/reviews/**/source.sql' '/reviews/**/scope.source.sql' '/reviews/**/history/*.sql' \
        '/reviews/**/*.draft.json' '*.sql' '*.csv' '*.tsv' '*.parquet' '*.xlsx' '*.xls' '!templates/**' \
        > "$target/.gitignore" || sr_die 2 "cannot create .gitignore"
    if [ "$json" = 1 ]; then
      jq -n --arg root "$root" --arg files "$files" '{root: $root, created: true, files: ($files | split("\n") + ["reviews/.gitkeep", ".gitignore"])}'
    else
      printf 'created\t%s\n' "$target"
      for f in $files reviews/.gitkeep .gitignore; do printf 'file\t%s\n' "$f"; done
    fi
    return 0
  fi

  # Report mode (explicit --diff, or init on an existing tree): never write anything.
  for f in $files; do
    if [ ! -f "$target/$f" ]; then state="new"; any=1
    elif cmp -s "$SR_ASSETS/$f" "$target/$f"; then state="same"
    elif [ "$f" = config.json ] && _init_settings_only "$SR_ASSETS/$f" "$target/$f"; then state="same"
    else state="differs"; any=1
    fi
    if [ "$json" = 1 ]; then
      entries="$(printf '%s' "$entries" | jq -c --arg p "$f" --arg s "$state" '. + [{path: $p, state: $s}]')"
    else
      printf '%s\t%s\n' "$state" "$f"
      if [ "$state" = "differs" ]; then
        diff -u -L "bundled default: $f" -L "project: $SR_DIR/$f" "$SR_ASSETS/$f" "$target/$f" | sed 's/^/    /'
      fi
    fi
  done
  [ "$any" = 1 ] && rc=10
  if [ "$json" = 1 ]; then
    printf '%s' "$entries" | jq --arg root "$root" --argjson exists "$([ -d "$target" ] && echo true || echo false)" \
      '{root: $root, exists: $exists, files: .}'
  fi
  return "$rc"
}

# ---------------------------------------------------------------------------------------------
# What holds the release in .sqlreview/amendments (#534): one row for each handed-off part, each record
# that the shared validator refuses, and each ledger amendment whose record file is missing. Release
# holds (exit 11) or stops (exit 2) on the same records, so status names them before release is tried.
# Rows go to $SR_AMEND_ROWS as name TAB kind TAB detail TAB next, and print as text lines unless JSON is on.
#   open     detail is one part id, and there is one row for each part, as release.sh prints one next line each
#   invalid  detail is "field: rule; field: rule" from the validator, or a symbolic link refusal, never a value
#   missing  detail is empty
# One jq read for each record and one for the ledger, and no other process: status runs from the hook.
_status_amendments() { # <json 0|1>
  local json="$1" arec aname akind aid af ac open findings nxt id lline lfile="$SR_ROOT/$SR_DIR/ledger.json"
  SR_AMEND_ROWS=""
  local ncg; ncg="$(shopt -p nocaseglob)"
  shopt -s nocaseglob  # a record named req.JSON still counts (#563)
  for arec in "$SR_ROOT/$SR_DIR"/amendments/*.json; do
    [ -e "$arec" ] || continue
    sr_amend_label "$arec"; aname="$SR_AMEND_NAME"
    open=""; findings=""
    [ "$SR_AMEND_EXT_BAD" = 0 ] || findings="(file): $SR_AMEND_EXT_RULE"
    if sr_no_symlinks "$arec" 2>/dev/null; then
      while IFS="$SR_TAB" read -r akind aid af ac; do
        case "$akind" in
          open) open="${open:+$open }$aid" ;;
          bad) findings="${findings:+$findings; }$af: $ac" ;;
        esac
      done <<EOT
$(sr_amend_rows "$arec")
EOT
    else
      findings="${findings:+$findings; }(file): must not be a symbolic link"
    fi
    for id in $open; do
      nxt="the engineer comments done: $id <commit> or the analyst comments withdrawn: $id <reason> on the deliverable PR, then /data-request:amend updates $SR_DIR/amendments/$aname.json before release"
      SR_AMEND_ROWS="$SR_AMEND_ROWS$aname${SR_TAB}open$SR_TAB$id$SR_TAB$nxt$SR_NL"
      [ "$json" = 1 ] || printf 'amendment %s\thanded off: %s\tnext=%s\n' "$aname" "$id" "$nxt"
    done
    if [ -n "$findings" ]; then
      nxt="correct each field named, then /data-request:amend writes the whole record again before release"
      SR_AMEND_ROWS="$SR_AMEND_ROWS$aname${SR_TAB}invalid$SR_TAB$findings$SR_TAB$nxt$SR_NL"
      [ "$json" = 1 ] || printf 'amendment %s\tinvalid: %s\tnext=%s\n' "$aname" "$findings" "$nxt"
    fi
  done
  eval "$ncg"
  # The ledger shows an amendment but its record file is missing. The filter lists each path once.
  if [ -f "$lfile" ] && [ ! -L "$lfile" ]; then
    while IFS= read -r lline; do
      case "$lline" in
        path*) aname="${lline#path?}"
          [ -f "$SR_ROOT/$aname" ] && continue
          aname="${aname#"$SR_DIR"/amendments/}"; aname="${aname%.json}" ;;
        bad) # release holds on this too (rl_amend_ledger_missing): a fixed line, never the ledger text
          SR_AMEND_ROWS="$SR_AMEND_ROWS-${SR_TAB}ledger$SR_TAB$SR_TAB$SR_AMEND_LEDGER_NEXT$SR_NL"
          [ "$json" = 1 ] || printf 'ledger\t%s\tnext=%s\n' "$SR_AMEND_LEDGER_HELD" "$SR_AMEND_LEDGER_NEXT"
          continue ;;
        *) continue ;;
      esac
      SR_AMEND_ROWS="$SR_AMEND_ROWS$aname${SR_TAB}missing$SR_TAB$SR_TAB$SR_AMEND_NEXT$SR_NL"
      [ "$json" = 1 ] || printf 'amendment %s\trecord missing\tnext=%s\n' "$aname" "$SR_AMEND_NEXT"
    done <<EOF
$(jq -rs "$SR_AMEND_LEDGER_JQ" "$lfile" 2>/dev/null || printf 'bad\n')
EOF
  fi
}

# ---------------------------------------------------------------------------------------------
# With DATA_REQUEST_EXPECT_BUILD set, one stderr line when the loaded plugin build does not match it. The digest
# is computed only then, so a normal status run (and the session-start hook, which clears it) pays nothing.
_status_build_check() {
  local want root got
  [ -n "${DATA_REQUEST_EXPECT_BUILD:-}" ] || return 0
  if ! want="$(sr_build_expect "$DATA_REQUEST_EXPECT_BUILD")"; then
    printf 'sqlreview: DATA_REQUEST_EXPECT_BUILD is not 12 to 64 hexadecimal characters, so the plugin build was not checked\n' >&2
    return 0
  fi
  root="$(sr_plugin_root)" || {
    printf 'sqlreview: this helper does not run from a plugin tree, so DATA_REQUEST_EXPECT_BUILD was not checked\n' >&2
    return 0
  }
  got="$(sr_build_digest "$root")" || return 0
  case "$got" in "$want"*) ;; *)
    printf 'sqlreview: the loaded plugin build %s does not match DATA_REQUEST_EXPECT_BUILD %s. Run sqlreview.sh version for the full digest\n' \
      "$(printf '%s' "$got" | cut -c1-12)" "$want" >&2 ;;
  esac
}

# ---------------------------------------------------------------------------------------------
# The ledger holds one entry per ticket, so a hand-off counts only for the reviews of its own ticket. A ticket
# belongs to a review when a stage artifact of the entry records the review's sql_path. One jq call per run sets:
#   SR_HANDOFF_MAP  "<path><tab><JSON array>" lines: the handoff object (or null) of every entry that records the path
#   SR_HANDOFF_ONE  the JSON array [handoff] when the ledger has exactly one entry and it has a handoff object (that
#                   ticket is the project), else empty
# An invalid or unreadable ledger gives no hand-off.
_status_handoffs() {
  local f="$SR_ROOT/$SR_DIR/ledger.json" out
  SR_HANDOFF=0 SR_HANDOFF_ONE="" SR_HANDOFF_MAP="$SR_NL"
  [ -f "$f" ] && [ ! -L "$f" ] || return 0
  out="$(jq -r '[.entries[]? | objects] as $e
    | (if ($e | length) == 1 and ($e[0].handoff | type) == "object" then [$e[0].handoff] | tojson else "-" end),
      ([$e[] | (if (.handoff | type) == "object" then .handoff else null end) as $h
        | [.stage_evidence | objects | .[] | objects | .artifacts | arrays | .[] | objects | .path | strings
           | select(length > 0 and (test("[\\t\\r\\n]") | not))] | unique[] | {p: ., h: $h}]
       | group_by(.p)[] | .[0].p + "\t" + (map(.h) | tojson))' "$f" 2>/dev/null)" || return 0
  case "$out" in "-"*) ;; *) SR_HANDOFF_ONE="${out%%"$SR_NL"*}" ;; esac
  SR_HANDOFF_MAP="$SR_NL${out#*"$SR_NL"}$SR_NL"
  case "$out" in *"$SR_NL"*) ;; *) SR_HANDOFF_MAP="$SR_NL" ;; esac
}

# True when the first ten characters of $1 are a day on the calendar: the month has that day, and 29 February is in a
# leap year. The caller has already matched YYYY-MM-DD, so each part is a plain number.
_sr_on_calendar() {
  local y=$((10#${1:0:4})) m=$((10#${1:5:2})) d=$((10#${1:8:2})) last=31
  case "$m" in
    4|6|9|11) last=30 ;;
    2) last=28; if [ $((y % 4)) = 0 ] && { [ $((y % 100)) != 0 ] || [ $((y % 400)) = 0 ]; }; then last=29; fi ;;
  esac
  [ "$d" -le "$last" ]
}

# Sets SR_HANDOFF for one current review (#600). The hand-offs that decide are those of every entry that records the
# review's path, else the one-entry rule. The review counts as handed off when at least one of them binds it and no
# entry that records the path lacks a hand-off. An entry whose hand-off does not bind the review is historical and
# is ignored. An entry with no hand-off means that work is not handed off. A hand-off binds the review when:
#   - a handoff with a reviews list names the review's slug, revision and sql_sha256 (the record of the hand-off);
#   - an older handoff without that list counts only when its head_sha is a commit here that contains the review's
#     git_commit, its date reads as a real YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ, and the review has a readable recorded_at
#     that is not later. A handoff object with no head_sha, date or reviews counts as no hand-off. For a
#     revision above 1 a hand-off on the recorded day does not count, because it cannot show it covers that revision.
# A newer review revision or changed SQL therefore names the operator run, UAT and the hand-off again. The handoff
# object stays in the ledger as the record of the earlier hand-off.
_status_handoff_for() { # <sql_path> <slug>
  local path="$1" slug="$2" hs="" line rev doc gc rat rn head ok=0 none=0 legacy day hday hdate later
  local ymd='[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])' hms='T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]'
  local rre="^$ymd$hms"'(\.[0-9]+)?(Z|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$' dre="^$ymd\$" tre="^$ymd${hms}Z\$"
  SR_HANDOFF=0
  if [ -n "$path" ]; then
    case "$SR_HANDOFF_MAP" in
      *"${SR_NL}${path}${SR_TAB}"*)
        line="${SR_HANDOFF_MAP#*"${SR_NL}${path}${SR_TAB}"}"; hs="${line%%"$SR_NL"*}" ;;
    esac
  fi
  [ -n "$hs" ] || hs="$SR_HANDOFF_ONE"
  [ -n "$hs" ] || return 0
  doc="$SR_REVIEWS/$slug/review.json"
  [ -f "$doc" ] && [ ! -L "$doc" ] || return 0
  # One jq call. The first line is the review's git_commit and recorded_at. Then one line for each hand-off: "bound"
  # or "unbound" when it has a reviews list, "legacy<tab>head<tab>date" for an older one, "none" for no handoff.
  rev="$(jq -r --argjson hs "$hs" --arg slug "$slug" '
    # A value with a control character becomes "" or "none": a line break in a field must never add a line.
    def plain: type == "string" and (test("[[:cntrl:]]") | not);
    . as $r
    | ([.git_commit | select(plain)][0] // "") + "\t" + ([.recorded_at | select(plain)][0] // "") + "\t"
      + ([.revision | select(type == "number" and . == floor)][0] // "" | tostring),
      ($hs[] | if type != "object" or (has("head_sha") or has("date") or has("reviews") | not) then "none"
               elif has("reviews") then
                 (if (.reviews | type) == "array" and any(.reviews[]; type == "object" and .slug == $slug
                         and .revision == $r.revision and .sql_sha256 == $r.sql_sha256)
                  then "bound" else "unbound" end)
               elif (.head_sha | plain) and (.date | plain) then "legacy\t" + .head_sha + "\t" + .date
               else "unbound" end)' "$doc" 2>/dev/null)" || return 0
  case "$rev" in *"$SR_NL"*) ;; *) return 0 ;; esac
  gc="${rev%%"$SR_NL"*}"; rat="${gc#*"$SR_TAB"}"; gc="${gc%%"$SR_TAB"*}"
  rn="${rat#*"$SR_TAB"}"; rat="${rat%%"$SR_TAB"*}"
  day="${rat:0:10}"
  # One binding hand-off is needed. A stale one is ignored, but an entry with no hand-off at all blocks the rest.
  while IFS= read -r line; do
    case "$line" in
      none) none=1 ;;
      bound) ok=1 ;;
      legacy"$SR_TAB"*)
        legacy="${line#legacy"$SR_TAB"}"; head="${legacy%%"$SR_TAB"*}"; hdate="${legacy#*"$SR_TAB"}"; hday="${hdate:0:10}"
        case "$gc" in ""|*[!0-9a-f]*) continue ;; esac
        case "$head" in ""|*[!0-9a-f]*) continue ;; esac
        git -C "$SR_ROOT" merge-base --is-ancestor "$gc" "$head" >/dev/null 2>&1 || continue
        # A hand-off date that is not a real YYYY-MM-DD day or YYYY-MM-DDTHH:MM:SSZ timestamp does not count. Month
        # runs 01-12, the day must be on the calendar for that month and year, hour 00-23, minute and second 00-59.
        # A review recorded_at that is missing, or that is not a real day or a real timestamp, cannot show that the
        # hand-off came later, so it blocks the hand-off for every revision. A real timestamp may have fractional
        # seconds or an offset, and nothing after them. A hand-off date and a recorded_at that both read as strict
        # timestamps compare as UTC times: a revision recorded later on the hand-off day is newer, and an equal time
        # counts. A recorded_at with fractional seconds is compared only with a timestamp hand-off on a strictly
        # later day. A recorded_at with an offset never lets a legacy hand-off count. Otherwise both days compare as text: a review recorded on a later day is newer. The
        # same day counts for revision 1 only, so a later revision needs a later day.
        [[ "$hdate" =~ $dre ]] || [[ "$hdate" =~ $tre ]] || continue
        [[ "$day" =~ $dre ]] || continue
        [[ "$rat" =~ $dre ]] || [[ "$rat" =~ $rre ]] || continue
        _sr_on_calendar "$hdate" && _sr_on_calendar "$rat" || continue
        # An offset puts the local day up to a day away from the UTC day, so no order with the hand-off is proven.
        case "$rat" in *T*[+-][0-9][0-9]:[0-9][0-9]) continue ;; esac
        later=0
        if [[ "$rat" =~ $tre ]] && [[ "$hdate" =~ $tre ]]; then
          [[ "$rat" > "$hdate" ]] && later=1
        elif [[ "$hdate" =~ $tre ]] && ! [[ "$rat" =~ $dre ]]; then
          [[ "$hday" > "$day" ]] || later=1
        elif [[ "$day" > "$hday" ]]; then later=1
        elif [ "$day" = "$hday" ] && [ "$rn" != 1 ]; then later=1; fi
        [ "$later" = 0 ] || continue
        ok=1 ;;
      *) ;;
    esac
  done <<SR_EOF
${rev#*"$SR_NL"}
SR_EOF
  [ "$none" = 0 ] || ok=0
  SR_HANDOFF="$ok"
}

# ---------------------------------------------------------------------------------------------
# Which plugin build runs this helper. A session proves its build by comparing this digest with the one that
# `sqlreview.sh version` prints from plugins/data-request in a checkout of the commit under test.
cmd_version() {
  local json=0 has_expect=0 expect="" want="" root="" name="data-request" ver="" digest="" manifest
  while [ $# -gt 0 ]; do
    case "$1" in
      --json) json=1 ;;
      --expect) [ $# -ge 2 ] || usage; has_expect=1; expect="$2"; shift ;;
      *) usage ;;
    esac
    shift
  done
  if [ "$has_expect" = 1 ]; then
    want="$(sr_build_expect "$expect")" || sr_die 1 "--expect needs 12 to 64 hexadecimal characters of a build digest"
  fi
  sr_need_jq
  if root="$(sr_plugin_root)"; then
    manifest="$root/.claude-plugin/plugin.json"
    [ -f "$manifest" ] || manifest="$root/.codex-plugin/plugin.json"
    IFS="$SR_TAB" read -r name ver <<EOF
$(jq -r '[(.name // "data-request" | tostring), (.version // "unknown" | tostring)] | join("\t")' "$manifest" 2>/dev/null)
EOF
    [ -n "$name" ] || name="data-request"
    [ -n "$ver" ] || ver="unknown"
    digest="$(sr_build_digest "$root")" || sr_die 2 "cannot compute the build digest of the plugin tree"
  fi
  if [ "$json" = 1 ]; then
    jq -n --arg name "$name" --arg ver "$ver" --arg digest "$digest" \
      '{plugin: $name, version: (if $ver == "" then null else $ver end), build: (if $digest == "" then null else $digest end)}'
  elif [ -n "$digest" ]; then
    printf '%s %s build %s\n' "$name" "$ver" "$digest"
  else
    printf '%s source checkout: not a plugin build, so it has no build digest\n' "$name"
  fi
  [ "$has_expect" = 1 ] || return 0
  [ -n "$digest" ] || sr_die 2 "no build digest: this helper does not run from a plugin tree"
  case "$digest" in "$want"*) return 0 ;; esac
  sr_die 10 "the loaded build $(printf '%s' "$digest" | cut -c1-12) does not match the expected build $want"
}

# ---------------------------------------------------------------------------------------------
cmd_status() {
  local json=0 verbose=0 d slug state reason migrate next schema lifts rows="[]" f missing="" seen=0 amend shown
  while [ $# -gt 0 ]; do
    case "$1" in --json) json=1 ;; --verbose) verbose=1 ;; *) usage ;; esac
    shift
  done
  sr_need_jq
  sr_require_root
  # Initialisation keys on config.json, not on the directory: ledger set creates .sqlreview/ before setup.
  [ -f "$SR_ROOT/$SR_DIR/config.json" ] ||
    sr_die 3 "not initialised: $SR_DIR/ has no config.json, and a triage ledger alone does not initialise the project. $SR_SETUP_HINT"
  _status_build_check
  # One jq call per run reads which reviews have a recorded triage hand-off (_status_handoff_for, then sr_next).
  _status_handoffs
  SR_CHECKED="$SR_NL"
  SR_CHECK_TMP="$(mktemp)" || sr_die 2 "mktemp failed"
  # One normalised fingerprint per distinct SQL content in this run (sr_normalised), not one interpreter start per call.
  SR_NORM_CACHE="$(sr_private_tmpdir sqlreview-norm)" || sr_die 2 "mktemp failed"
  trap 'rm -f "$SR_CHECK_TMP"; sr_rm_private_tmpdir "$SR_NORM_CACHE"' EXIT
  trap 'exit 2' HUP INT TERM
  schema="$(jq -r '.schemaVersion // "?"' "$SR_ROOT/$SR_DIR/config.json" 2>/dev/null || echo '?')"
  # Bundled templates the project lacks (e.g. lifts.md in a project initialised before lifts, #349).
  for f in "$SR_ASSETS"/templates/*.md; do
    [ -f "$f" ] || continue
    f="templates/${f##*/}"
    [ -f "$SR_ROOT/$SR_DIR/$f" ] || missing="$missing${missing:+ }$f"
  done
  if [ -n "$missing" ] && [ "$json" = 0 ]; then
    printf 'sqlreview: missing bundled template(s): %s; render installs them automatically, or add them now with: sqlreview.sh init --apply %s\n' "$missing" "$missing" >&2
  fi
  # One git call per run, not one per review: which sources are not committed yet (sr_next reads it).
  sr_load_uncommitted
  if [ -d "$SR_REVIEWS" ]; then
    for d in "$SR_REVIEWS"/*/; do
      [ -d "$d" ] || continue
      seen=1
      slug="${d%/}"; slug="${slug##*/}"
      IFS="$SR_TAB" read -r state SR_SQL_PATH SR_REVISION <<EOF
$(sr_state "$slug")
EOF
      lifts="{}"
      if [ -f "$d/lifts.json" ]; then
        if cmd_check "$d/lifts.json" >/dev/null; then
          lifts="$(jq -c '.lifts | group_by(.status) | map({key: .[0].status, value: length}) | from_entries' "$d/lifts.json")"
        else lifts='{"invalid":true}'; fi
      fi
      reason="" migrate=""
      # Open lift entries: candidate or confirmed, from the counts above, with no further process.
      case "$lifts" in *'"candidate":'*|*'"confirmed":'*) SR_LIFTS_OPEN=1 ;; *) SR_LIFTS_OPEN=0 ;; esac
      SR_HANDOFF=0
      [ "$state" != current ] || _status_handoff_for "$SR_SQL_PATH" "$slug"
      next="$(sr_next "$slug" "$state" "$SR_SQL_PATH")"
      [ "$verbose" = 1 ] && reason="$(sr_state_reason "$slug" "$state")"
      # A legacy-encoded slug (#353) of the path it records can be migrated to the readable one.
      if [ "$verbose" = 1 ] && sr_path_printable "$SR_SQL_PATH" &&
         [ "$(sr_slug_pair "$SR_SQL_PATH" | sed -n 2p)" = "$slug" ] && [ "$(sr_slug_new "$SR_SQL_PATH")" != "$slug" ]; then
        migrate="sqlreview.sh move '$SR_SQL_PATH' '$SR_SQL_PATH'"
      fi
      # The text column is a prose surface: a path prints there only when it holds letters, digits and _ . / -
      # (the rule of the hints). The JSON field keeps the real path, because JSON encoding escapes it as data.
      shown="$SR_SQL_PATH"
      if [ -n "$shown" ] && [ "$shown" != "$SR_UNSAFE" ] && ! sr_path_printable "$shown"; then shown="$SR_UNSAFE"; fi
      if [ "$json" = 1 ]; then
        rows="$(printf '%s' "$rows" | jq -c --arg slug "$slug" --arg state "$state" --arg sql "$SR_SQL_PATH" --arg rev "$SR_REVISION" --argjson lifts "$lifts" \
          --arg reason "$reason" --arg migrate "$migrate" --argjson verbose "$verbose" --arg next "$next" \
          '. + [{slug: $slug, state: $state, sql_path: $sql, revision: ($rev | tonumber? // null), lifts: $lifts,
                 next: (if $next == "" then null else $next end)}
                + (if $verbose == 1 then {reason: (if $reason == "" then null else $reason end),
                                          migrate: (if $migrate == "" then null else $migrate end)} else {} end)]')"
      else
        printf '%s\t%s\t%s\t%s\tlifts=%s' "$slug" "$state" "$shown" "$SR_REVISION" "$lifts"
        [ -z "$next" ] || printf '\tnext=%s' "$next"
        [ -z "$reason" ] || printf '\treason=%s' "$reason"
        [ -z "$migrate" ] || printf '\tmigrate=%s' "$migrate"
        printf '\n'
      fi
    done
  fi
  _status_amendments "$json"
  amend="$SR_AMEND_ROWS"
  # An empty project has one next step: scope the first SQL file.
  next=""
  [ "$seen" = 1 ] || next="/data-request:bootstrap <sql path> to scope the first SQL file"
  if [ "$json" = 0 ] && [ -n "$next" ]; then printf 'no reviews yet\tnext=%s\n' "$next"; fi
  if [ "$json" = 1 ]; then
    printf '%s' "$rows" | jq --arg root "$SR_ROOT" --arg schema "$schema" --arg missing "$missing" --arg next "$next" --arg amend "$amend" \
      '{root: $root, schemaVersion: ($schema | tonumber? // $schema), reviews: ., next: (if $next == "" then null else $next end),
        amendments: [$amend | split("\n")[] | select(. != "") | split("\t") | . as [$name, $kind, $detail, $act]
                     | {record: (if $kind == "ledger" then ".sqlreview/ledger.json" else ".sqlreview/amendments/\($name).json" end), handed_off: (if $kind == "open" then [$detail] else [] end), next: $act}
                       + (if $kind == "missing" then {missing: true}
                          elif $kind == "ledger" then {ledger_invalid: true}
                          elif $kind == "invalid" then {invalid: ($detail | split("; ") | map(split(": ") | {field: .[0], rule: .[1]}))}
                          else {} end)],
        counts: (group_by(.state) | map({key: .[0].state, value: length}) | from_entries | . + {total: (map(.) | add // 0)}),
        missing_templates: ($missing | split(" ") | map(select(. != ""))),
        missing_templates_fix: (if $missing == "" then null else "sqlreview.sh init --apply " + $missing end)}'
  fi
  return 0
}

# ---------------------------------------------------------------------------------------------
cmd_slug() {
  [ $# -eq 1 ] || usage
  sr_need_jq
  sr_require_root
  local rel slug doc bound
  # sr_relpath applies the reviewed-tree rule, so a second sr_safe_sql on its result is not needed.
  rel="$(sr_relpath "$1")" || exit $?
  slug="$(sr_slug "$rel")" || exit $?
  sr_safe_slug "$slug"
  if doc="$(sr_doc_for "$slug")"; then
    bound="$(jq -r '.sql_path // ""' "$doc")"
    if [ -n "$bound" ] && [ "$bound" != "$rel" ]; then
      sr_die 5 "reviews/$slug/ is already bound to '$bound', not '$rel'. If the SQL moved, run: sqlreview.sh move '$bound' '$rel'"
    fi
  elif [ -d "$SR_REVIEWS" ]; then
    # A legacy review (non-path-derived slug) bound to this path would otherwise be silently orphaned.
    for doc in "$SR_REVIEWS"/*/review.json "$SR_REVIEWS"/*/scope.json; do
      [ -f "$doc" ] && [ ! -L "$doc" ] || continue
      bound="$(basename "$(dirname "$doc")")"
      [ "$bound" != "$slug" ] && [ "$(jq -r '.sql_path // "" | strings' "$doc" 2>/dev/null)" = "$rel" ] || continue
      printf 'sqlreview: legacy review reviews/%s/ records sql_path %s; to keep its history run: sqlreview.sh move --slug %s %s\n' "$bound" "$rel" "$bound" "$rel" >&2
      break
    done
  fi
  printf '%s\n' "$slug"
}

# ---------------------------------------------------------------------------------------------
cmd_check() {
  [ $# -eq 1 ] || usage
  sr_need_jq
  local src="$1" tmp out rc kind
  # status checks each document once per run, though sr_state and the question store both ask (SR_CHECKED).
  case "${SR_CHECKED-}" in *"
$src
"*) printf 'ok\n'; return 0 ;; esac
  # status passes one temporary file (SR_CHECK_TMP) for all its checks, and removes it itself.
  tmp="${SR_CHECK_TMP:-$(mktemp)}" || sr_die 2 "mktemp failed"

  if [ "$src" = "--stdin" ]; then cat > "$tmp"; else
    [ -f "$src" ] || { [ -n "${SR_CHECK_TMP-}" ] || rm -f "$tmp"; sr_die 2 "no such file: $src"; }
    cat "$src" > "$tmp"
  fi
  # One jq call both parses the document and reads its kind.
  kind="$(jq -sr 'if length == 1 and (.[0] | type == "object") then .[0].kind == "questions" else empty end' "$tmp" 2>/dev/null)"
  if [ -z "$kind" ]; then
    [ -n "${SR_CHECK_TMP-}" ] || rm -f "$tmp"; printf 'invalid JSON: the document does not parse\n'; return 4
  fi
  if [ "$kind" = true ]; then
    out="$(jq -r -L "$SR_SCRIPT_DIR" 'include "sqlreview-questions"; question_errors' "$tmp" 2>/dev/null)"; rc=$?
  else
    out="$(jq -r -L "$SR_SCRIPT_DIR" -f "$SR_SCRIPT_DIR/sqlreview-check.jq" "$tmp" 2>/dev/null)"; rc=$?
  fi
  [ -n "${SR_CHECK_TMP-}" ] || rm -f "$tmp"
  # jq's own error text can quote a document value, so it never reaches the output (no-echo).
  if [ "$rc" -ne 0 ]; then printf 'check failed to run\n'; return 4; fi
  if [ -n "$out" ]; then printf '%s\n' "$out"; return 4; fi
  [ -z "${SR_CHECKED+x}" ] || [ "$src" = --stdin ] || SR_CHECKED="$SR_CHECKED$src
"
  printf 'ok\n'
  return 0
}

# ---------------------------------------------------------------------------------------------
# Advisory, not part of check: a confirmed item whose text or rationale still reads as a proposal
# contradicts its confirmation (#340), or decision provenance lacks a written source (#434). Prints "<id>\t<field>\t<phrases>" per hit; exit 10 when any.
# --ste (#394) checks STE wording instead, whatever the status, so it can run on candidates before
# the human is asked: intent, and each assumption/limitation text and rationale. One
# "<id>\t<field>\t<rule>\t<detail>" line per hit (id "-" for intent); exit 10 when any. Rules:
#   sentence-length  a sentence of more than 25 words (the STE limit for descriptive text);
#                    detail = its word count. A backtick span or quoted literal counts as one word;
#                    a hyphenated term is one word; "e.g."/"i.e." do not end a sentence.
#   contraction      n't, 're, 've, 'll, 'd, 'm, and 's after a pronoun (not a possessive); detail = the words
#   semicolon        detail = how many
#   abbreviation     e.g. / i.e.; detail = which
# code-value (#439) checks string leaves in scopes/reviews/drafts at any status,
# including nested provenance and future fields, except validated known machine metadata:
# root SQL path/bound slug, SHA256/git fingerprints and known ISO timestamp locations.
# One warning per maximal run of 8 to 10 digits; never reword fingerprints or path bindings.
# Item = nearest id, else indexed object path (logic[0]), else "-"; field = relative leaf path.
# No matched value is printed; all lint diagnostics redact such runs, including ids/keys.
# --ste uses four columns, including decision-source/code-value warnings; plain lint keeps three
# columns (the third starts "code-value:" for this rule). This does not change check/publish.
# lint --notes SQL (#569): the builder's recorded assumption and limitation text, read from the analysis-notes
# header by notes, through the same rules as a record. Each item becomes A<n>@<line> or L<n>@<line>, so a hit
# points at the builder text before a regenerate makes a new fingerprint. Rows carry the rule column, as --ste.
_sr_lint_notes() {
  [ $# -eq 1 ] || usage
  case "$1" in ""|-*) usage ;; esac
  sr_need_jq
  local notes rec rc=0 prov ste
  # notes applies the reviewed-tree path rule and exits 4 on a malformed header.
  notes="$(cmd_notes "$1")" || exit $?
  rec="$(mktemp "${TMPDIR:-/tmp}/sqlreview-notes.XXXXXX")" || sr_die 2 "cannot create a temp file"
  printf '%s' "$notes" | jq '
    def items($src; $k): [$src // [] | to_entries[]
      | {id: "\($k)\(.key + 1)@\(.value.lines[0] // "?")", status: "confirmed",
         text: .value.text, rationale: .value.rationale}];
    {assumptions: items(.assumptions; "A"), limitations: items(.limitations; "L")}' > "$rec" \
    || { rm -f "$rec"; sr_die 2 "cannot read the notes header of $1"; }
  # Provisional wording, with the same pattern and quote rule as the record lint.
  prov="$(jq -r '
    ("should be confirmed|to be confirmed|needs? (to be )?confirm(ing|ed|ation)?|pending confirmation|awaiting confirmation|unconfirmed|\\bproposed\\b|\\btbc\\b") as $re
    | (.assumptions[], .limitations[]) as $item
    | ("text", "rationale") as $field
    | ([($item[$field] // "" | strings | gsub("`[^`]*`|\"[^\"]*\"|“[^”]*”"; ""))
        | match($re; "gi").string | ascii_downcase] | unique) as $hits
    | select($hits | length > 0)
    | "\($item.id)\t\($field)\tprovisional\t\($hits | join(", "))"' "$rec")" || { rm -f "$rec"; sr_die 2 "lint failed"; }
  ste="$(cmd_lint --ste "$rec")" || rc=$?
  rm -f "$rec"
  [ "$rc" -eq 0 ] || [ "$rc" -eq 10 ] || exit "$rc"
  [ -n "$prov$ste" ] || return 0
  { [ -z "$prov" ] || printf '%s\n' "$prov"; [ -z "$ste" ] || printf '%s\n' "$ste"; }
  return 10
}

cmd_lint() {
  local ste=0
  if [ "${1:-}" = "--notes" ]; then shift; _sr_lint_notes "$@"; return; fi
  if [ "${1:-}" = "--ste" ]; then ste=1; shift; fi
  [ $# -eq 1 ] || usage
  case "$1" in -*) usage ;; esac
  sr_need_jq
  [ -f "$1" ] || sr_die 2 "no such file: $1"
  # jq runtime errors can quote malformed draft values. Suppress raw diagnostics;
  # the generic exit-4 error below is safe and keeps the existing failure contract.
  local out
  if [ "$ste" = 1 ]; then
    out="$(jq -r '
      def words: [splits("\\s+") | select(test("[[:alnum:]]"))] | length;
      def sentences:
        gsub("`[^`]*`"; "CODE") | gsub("\"[^\"]*\""; "QUOTE") | gsub("\\b[eE]\\.[gG]\\."; "eg")
        | gsub("\\b[iI]\\.[eE]\\."; "ie")
        | [splits("[.!?]+[\"'"'"')\\]]*(\\s+|$)|\\n+")] | map(select(test("[[:alnum:]]")));
      def hits($id; $field):
        strings as $t
        | ($t | sentences[] | words | select(. > 25) | "\($id)\t\($field)\tsentence-length\t\(.)"),
          ([$t | match("\\b[A-Za-z]+n[\u0027\u2019]t\\b|\\b[A-Za-z]+[\u0027\u2019](re|ve|ll|d|m)\\b|\\b(it|that|there|what|here|he|she|who|where|how|let)[\u0027\u2019]s\\b"; "gi").string]
           | select(length > 0) | "\($id)\t\($field)\tcontraction\t\(join(", "))"),
          ([$t | match(";"; "g")] | length | select(. > 0) | "\($id)\t\($field)\tsemicolon\t\(.)"),
          ([$t | match("\\b[eE]\\.[gG]\\.?|\\b[iI]\\.[eE]\\.?"; "g").string | ascii_downcase | if endswith(".") then . else . + "." end]
           | unique | .[] | "\($id)\t\($field)\tabbreviation\t\(.)");
      (.intent // null | hits("-"; "intent")),
      ((.assumptions // [], .limitations // []) | if type == "array" then .[] else empty end
       | select(type == "object") | . as $item
       | ("text", "rationale") as $field | $item[$field] | hits($item.id // "?"; $field))
    ' "$1" 2>/dev/null)" || sr_die 4 "invalid JSON: $1"
  else
  out="$(jq -r '
    ("should be confirmed|to be confirmed|needs? (to be )?confirm(ing|ed|ation)?|pending confirmation|awaiting confirmation|unconfirmed|\\bproposed\\b|\\btbc\\b") as $re
    | (.assumptions // [], .limitations // [])[]
    | select(type == "object" and .status == "confirmed") as $item
    | ("text", "rationale") as $field
    # A status word in quotes or backticks reports what another source says (the library marks a
    # schema as "unconfirmed"). It is not provisional wording of the record, so it is skipped.
    | ([($item[$field] // "" | strings | gsub("`[^`]*`|\"[^\"]*\"|\u201c[^\u201d]*\u201d"; ""))
        | match($re; "gi").string | ascii_downcase] | unique) as $hits
    | select($hits | length > 0)
    | "\($item.id // "?")\t\($field)\t\($hits | join(", "))"
  ' "$1" 2>/dev/null)" || sr_die 4 "invalid JSON: $1"
  fi
  local decisions
  decisions="$(jq -L "$SR_SCRIPT_DIR" -r --argjson ste "$ste" '
    include "sqlreview-decision";
    decision_source_warnings
    | if $ste == 1 then "\(.id)\t\(.field)\tdecision-source\t\(.detail)"
      else "\(.id)\t\(.field)\t\(.detail)" end
  ' "$1" 2>/dev/null)" || sr_die 4 "invalid JSON: $1"
  local codes
  codes="$(jq -L "$SR_SCRIPT_DIR" -r --argjson ste "$ste" '
    include "sqlreview-code-values";
    code_value_warnings
    | if $ste == 1 then "\(.id)\t\(.field)\tcode-value\t\(.detail)"
      else "\(.id)\t\(.field)\tcode-value: \(.detail)" end
  ' "$1" 2>/dev/null)" || sr_die 4 "invalid JSON: $1"
  [ -n "$out" ] || [ -n "$decisions" ] || [ -n "$codes" ] || return 0
  {
    [ -z "$out" ] || printf '%s\n' "$out"
    [ -z "$decisions" ] || printf '%s\n' "$decisions"
    [ -z "$codes" ] || printf '%s\n' "$codes"
  } | jq -L "$SR_SCRIPT_DIR" -Rr 'include "sqlreview-code-values"; code_value_redact' || sr_die 4 "lint redaction failed"
  return 10
}

# ---------------------------------------------------------------------------------------------
# Research criteria (the scaffold's criteria design). check validates the shape of a scope's criteria_status on every
# write, but cannot see the analyst's sidecar; this checks the rest against answers.intake.json at
# the git top-level, read through `intake` so the sidecar's own validation applies. Rules live in
# sqlreview-criteria-check.jq. The argument is a slug (its published scope.json) or a scope draft
# path (anything with a slash or ending .json), which stands in for its slug's published scope when
# counting owners. A scope without criteria_status is clean. Findings print as lint's do: one
# "<id>\t<field>\t<rule>" line each, exit 10; operational failures exit 2.
cmd_criteria() {
  [ $# -eq 1 ] || usage
  case "$1" in ""|-*) usage ;; esac
  sr_need_jq
  sr_require_root
  local doc slug top sidecar intake others=0 f rc out
  case "$1" in
    */*|*.json)
      doc="$(sr_abspath "$1")"
      [ -f "$doc" ] || sr_die 2 "no such scope draft: $1" ;;
    *)
      sr_safe_slug "$1"
      doc="$SR_REVIEWS/$1/scope.json"
      sr_no_symlinks "$doc" || exit 2
      [ -f "$doc" ] || sr_die 2 "no published scope for slug: $1" ;;
  esac
  jq -se 'length == 1 and (.[0] | type == "object" and .kind == "scope" and (.slug | type == "string"))' "$doc" >/dev/null 2>&1 \
    || sr_die 2 "not a scope document: $1"
  slug="$(jq -r .slug "$doc")"
  # Refuse an unsafe slug without echoing it (sr_safe_slug would print the document's value).
  case "$slug" in ""|.|..|*[!A-Za-z0-9_%.-]*) sr_die 2 "unsafe slug in scope document: $1" ;; esac
  sr_safe_slug "$slug"
  for f in "$SR_REVIEWS"/*/scope.json; do
    [ -f "$f" ] || continue
    [ "$(basename "$(dirname "$f")")" != "$slug" ] || continue
    sr_no_symlinks "$f" || exit 2
    jq -e 'type == "object" and has("criteria_status")' "$f" >/dev/null 2>&1; rc=$?
    case "$rc" in
      0) others=$((others + 1)) ;;
      1) ;;
      *) sr_die 2 "cannot read $(basename "$(dirname "$f")")/scope.json" ;;
    esac
  done
  top="$(git -C "$SR_ROOT" rev-parse --show-toplevel 2>/dev/null)" || top="$SR_ROOT"
  [ -n "$top" ] || top="$SR_ROOT"
  sidecar="$top/answers.intake.json"
  sr_no_symlinks "$sidecar" || exit 2
  intake="$(cmd_intake "$sidecar" 1 2>/dev/null)" \
    || sr_die 2 "invalid analyst intake (answers.intake.json); run validate-answers and correct the sidecar"
  out="$(jq -r -L "$SR_SCRIPT_DIR" --argjson intake "$intake" --argjson others "$others" \
    -f "$SR_SCRIPT_DIR/sqlreview-criteria-check.jq" "$doc" 2>/dev/null)" || sr_die 2 "criteria check failed to run"
  [ -n "$out" ] || return 0
  printf '%s\n' "$out"
  return 10
}

# ---------------------------------------------------------------------------------------------
# Supplied tables (#516). The rules read the SQL text only. A declaration's name and file must have the shape
# that query-builder's SuppliedCohort enforces before either is used in a git path.
SR_SUPPLIED_JQ='
def esc: gsub("(?<c>[.*+?^${}()|\\[\\]\\\\])"; "\\\(.c)");
def safe_id: type == "string" and test("^[A-Za-z_][A-Za-z0-9_]{0,115}$");
def safe_file: type == "string" and test("^[A-Za-z0-9][A-Za-z0-9_.-]{0,250}\\.csv$");
gsub("\r"; "") as $txt | ($txt | split("\n")) as $L
# $S is $L without block and line comments, so the structural tests read statements only. Line numbers hold.
| ($txt | gsub("(?<c>/\\*[\\s\\S]*?\\*/)"; (.c | gsub("[^\n]"; ""))) | split("\n") | map(sub("--.*$"; ""))) as $S
| def isgo: test("^[[:space:]]*GO[[:space:]]*$"; "i");
# $sid holds the first line of the statement that each line belongs to. A statement ends at a semicolon, a GO line or a
# marker. It also ends before a line that starts a new statement keyword, so T-SQL without semicolons still splits.
def hardkw: ["INSERT", "UPDATE", "DELETE", "DECLARE", "DROP", "CREATE", "EXEC", "EXECUTE", "SET", "IF", "MERGE", "TRUNCATE"];
def pcount($c): ($c | [match("\\("; "g")] | length) - ($c | [match("\\)"; "g")] | length);
($S | map(gsub("\u0027[^\u0027]*\u0027"; "\u0027\u0027") | sub("[[:space:]]+$"; ""))) as $C
| (reduce range(0; $L | length) as $i ({sid: [], start: 0, depth: 0, fresh: true, kw: "", sel0: false, prev: ""};
    ($C[$i]) as $c
    | ($c | capture("^[[:space:]]*;*[[:space:]]*(?<w>[A-Za-z]+)")? // {w: ""} | .w | ascii_upcase) as $first
    | if ($L[$i] | startswith("-- @")) or ($L[$i] | isgo) then .sid[$i] = $i | .fresh = true | .depth = 0 | .prev = ""
      elif $c == "" then .sid[$i] = (if .fresh then $i else .start end)
      else
        (.fresh
         or (.depth == 0
             and ((($first | IN(hardkw[])) and .kw != "MERGE" and (($first == "SET" and .kw == "UPDATE") | not)
                   and (($first == "IF" and .kw == "DROP") | not)
                   and (($first == "INSERT" and .kw == "WITH" and (.sel0 | not)) | not))
                  or ($first == "WITH" and ($c | test("^[[:space:]]*;*[[:space:]]*WITH[[:space:]]+[A-Za-z_\\[]"; "i")))
                  or ($first == "SELECT"
                      and ((((.kw | IN("INSERT", "MERGE", "WITH")) and (.sel0 | not))
                            or (.prev | test("(\\(|,|[[:space:]]UNION|[[:space:]]ALL|[[:space:]]INTERSECT|[[:space:]]EXCEPT|(^|[[:space:]])AS|[=<>+*/-])$"; "i"))) | not))))) as $split
        | (if $split then .start = $i | .kw = $first | .depth = 0 | .sel0 = false else . end)
        | .sid[$i] = .start
        | (if .depth == 0 and (($first == "SELECT") or (.kw | IN("INSERT", "CREATE", "MERGE")) and ($c | test("\\bSELECT\\b"; "i")))
           then .sel0 = true else . end)
        | .depth += pcount($c) | .prev = $c | .fresh = ($c | test(";$"))
      end) | .sid) as $sid
| ($sid | . as $a | reduce range(0; length) as $i ({}; .[$a[$i] | tostring] = $i)) as $lastof
# Everything below is computed once. Each declaration then only looks its table up.
# Table names are normalised: no quotes or brackets and lower case. A schema prefix is skipped.
| def norm: gsub("[\"\\[\\]]"; "") | ascii_downcase;
  ("(?:(?:\\[[^\\]]*\\]|\"[^\"]*\"|[A-Za-z_][A-Za-z0-9_]*)[[:space:]]*\\.[[:space:]]*)*"
   + "(?<t>\"#[A-Za-z0-9_]+\"|\\[#[A-Za-z0-9_]+\\]|#[A-Za-z0-9_]+)") as $tref
| ("\\bINSERT([[:space:]]+INTO)?[[:space:]]+" + $tref) as $insre
| ("\\bCREATE[[:space:]]+TABLE[[:space:]]+" + $tref) as $crere
| ("\\bSELECT\\b[^;]*?\\bINTO[[:space:]]+" + $tref) as $selre
| ("(FROM|JOIN|,)[[:space:]]*" + $tref) as $refre
# An insert whose source is VALUES, or a SELECT with no FROM that holds a quoted string or a number, is a literal load.
# A parenthesised SELECT with no FROM and a quoted string also counts, so a CTE or a derived table cannot hide a literal.
# The statement text already has each string reduced to two quotes.
| def literal_source:
    test("\\bVALUES\\b"; "i")
    or any(match("\\([[:space:]]*SELECT\\b([^()]|\\([^()]*\\))*\\)"; "gi") | .string;
           (test("\\bFROM\\b"; "i") | not) and test("\u0027\u0027"))
    or (test("\\bSELECT\\b"; "i") and (test("\\bFROM\\b"; "i") | not)
        and (capture("\\bSELECT\\b(?<r>.*)"; "i").r | test("\u0027\u0027|(^|[^A-Za-z0-9_@#\\[\\].\"])[0-9]")));
  ([range(0; $L | length)] | group_by($sid[.]) | map(. as $ls
     | ($ls | map($C[.]) | join(" ")) as $ct | ($ls | map($S[.]) | join(" ")) as $st
     | {start: $ls[0], end: $ls[-1],
        ins: [$ct | split(";")[] | . as $p | (capture($insre; "i"), capture($selre; "i")) | {t: (.t | norm), inline: ($p | literal_source)}],
        crt: [$ct | split(";")[] | (capture($crere; "i"), capture($selre; "i")) | .t | norm],
        refs: [$st | gsub("DELETE[[:space:]]+FROM[[:space:]]+"; "DELETE "; "i") | split(";")[]
               | select(test("^[[:space:]]*(DROP|CREATE)[[:space:]]"; "i") | not)
               | capture($refre; "gi") | .t | norm]})) as $stmts
| ([$stmts[] | .crt[] | {key: ., value: true}] | from_entries) as $created
| (reduce ($stmts[] | . as $g | .ins[] | select(.inline) | {t, start: $g.start, end: $g.end}) as $x ({};
     .[$x.t] += [{start: $x.start, end: $x.end}])) as $inlineat
| ([$stmts[] | select(.refs | length > 0)]) as $readers
| ([range(0; $L | length) | $S[.] | test("\\bVALUES\\b"; "i")]) as $hasvalues
# A VALUES keyword that ends its line and has "(" on the next non-blank line of the same statement is a split list.
| ([range(0; $L | length) as $i | select($S[$i] | test("\\bVALUES[[:space:]]*$"; "i"))
    | ([range($i + 1; $L | length) | select($S[.] | test("[^[:space:]]"))][0]) as $j
    | select($j != null and $sid[$j] == $sid[$i] and ($S[$j] | test("^[[:space:]]*\\("))) | $i]) as $splitvalues
| ([range(0; $L | length) | select(($L[.] | isgo) or ($L[.] | startswith("-- @")))]) as $stops
| def firstat($pre): reduce range(0; $L | length) as $i ({};
    if ($L[$i] | rtrimstr(" ") | startswith($pre)) then ($L[$i] | rtrimstr(" ") | .[($pre | length):]) as $k
      | (if has($k) then . else .[$k] = $i end) else . end);
  firstat("-- @supplied-load: ") as $loadat | firstat("-- @supplied-unmatched: ") as $unmatchedat
| def blockend($from): ([$stops[] | select(. > $from)][0] // ($L | length));
  [range(0; $L | length) as $i | select($L[$i] | startswith("-- @supplied: "))
   | {line: ($i + 1), doc: (try ($L[$i][14:] | fromjson) catch null)}] as $heads
| ([$heads[] | .line]) as $headlines
| [$heads[] | select(.doc | type == "object") | .doc as $d | .line as $hl
   # Each field is checked before it is echoed. A failing field is reported as null and its value never leaves the script.
   | ($d.name | safe_id) as $nok
   | ($d.table | type == "string" and startswith("#") and (.[1:] | safe_id)) as $tok
   | (($d | has("file") | not) or ($d.file | safe_file)) as $fok
   | (($d | has("kind") | not) or ($d.kind | type == "string" and IN("cohort", "reference", "handoff"))) as $kok
   | (($d | has("format") | not) or ($d.format | type == "number" and (. == 1 or . == 2))) as $mok
   # A present columns value must be an array. A null, a string, a number or an object is unsafe and is never iterated.
   | (($d | has("columns") | not) or ($d.columns | type == "array")) as $cok
   # A key member must be a declared column name. Without declared columns it must be a plain identifier.
   | (if $cok and ($d | has("columns")) then [$d.columns[] | .name? | select(safe_id)] else null end) as $cnames
   | (($d | has("key") | not)
      or ($d.key | type == "array"
          and all(.[]; . as $m | type == "string" and (if $cnames == null then safe_id else any($cnames[]; . == $m) end)))) as $yok
   | if ($nok and $tok and $fok and $kok and $mok and $cok and $yok)
     then ($loadat[$d.name]) as $lp
       | (if $lp == null then null else blockend($lp) end) as $le
       | ($unmatchedat[$d.name]) as $up
       | (if $up == null then null else blockend($up) end) as $ue
       | ($d.table | ascii_downcase) as $tl
       | ($inlineat[$tl] // []) as $ins
       | ([range($lp // 0; $le // 0) | select($hasvalues[.]) | . as $v | select(any($ins[]; $v >= .start and $v <= .end) | not)]) as $loadvalues
       | ($d.kind // "cohort") as $k
       | {line: $hl, name: $d.name, kind: $k, format: $d.format, table: $d.table, key: $d.key, file: ($d.file // null),
          created: ($created | has($tl)),
          loaded: ($lp != null),
          joined: any($readers[]; (.start as $s0 | (($lp != null and $s0 >= $lp and $s0 < $le) or ($up != null and $s0 >= $up and $s0 < $ue)) | not)
                                  and any(.refs[]; . == $tl)),
          unmatched_batch: ($up != null),
          kind_ok: (($k == "cohort" and $d.format == 1) or (($k == "reference" or $k == "handoff") and $d.format == 2)),
          inline: ([$ins[] | .start + 1] + [$loadvalues[] | . + 1] | unique),
          inline_all: ([$ins[] | range(.start + 1; .end + 2)] + [$loadvalues[] | . + 1] | unique),
          columns: ([($d.columns // [])[] | select(.name? | safe_id)
                       | select((.sensitivity | if type == "string" then ascii_downcase else "" end)
                                | . == "personal" or . == "sensitive" or . == "health") | .name]
                    + (if $k == "cohort" or $k == "handoff" then [($d.key // [])[] | select(safe_id)] else [] end)),
          needs: (if $k == "cohort" then null else "supplied_kinds" end)}
     else {unsafe: true, line: $hl, name: (if $nok then $d.name else null end), kind: (if $kok then $d.kind else null end),
           format: (if $mok then $d.format else null end), table: (if $tok then $d.table else null end),
           key: (if $yok then $d.key else null end), file: (if $fok then ($d.file // null) else null end)} end] as $decls
| ([$decls[] | .inline_all[]?]) as $inline
| (["urn", "mrn", "study_?id", "person_?id", "patient_?id", "participant_?id", "alias", "nhi", "ur_?number"]
   + [$decls[] | .columns[]? | esc] | unique | join("|")) as $cols
# A comparison is flagged in both orders. The older operators also flag a number. The new ones flag a quoted value only.
| ("(^|[^A-Za-z0-9_])(" + $cols + ")[\"\\]]?[[:space:]]*") as $lhs
| ("(=|<>|!=|(NOT[[:space:]]+)?LIKE[[:space:]]|(NOT[[:space:]]+)?IN[[:space:]]*\\()[[:space:]]*(N?\u0027|[0-9])") as $oldop
| ("(<=|>=|<|>)[[:space:]]*N?\u0027"
   + "|(NOT[[:space:]]+)?BETWEEN[[:space:]]+(N?\u0027|[^[:space:]]+[[:space:]]+AND[[:space:]]+N?\u0027)") as $newop
| ("N?\u0027[^\u0027]*\u0027[[:space:]]*(=|<>|!=|<=|>=|<|>)[[:space:]]*([A-Za-z0-9_\"\\[\\]]+[[:space:]]*\\.[[:space:]]*)*"
   + "[\"\\[]?(" + $cols + ")[\"\\]]?([^A-Za-z0-9_]|$)") as $rev
| ($lhs + "(" + $oldop + "|" + $newop + ")") as $cmp
| ("(^|[^A-Za-z0-9_])(" + $cols + ")[\"\\]]?") as $colre
# Each line is tested alone. Each statement is also tested as one text, joined with single spaces, so a comparison that
# breaks across lines is found. That match is reported at the first line that names a column, else at the first line.
| [range(0; $L | length) as $i | select(($headlines | index($i + 1)) == null) | $L[$i] as $x
   | select(($x | test($cmp; "i")) or ($x | test($rev; "i")) or ($x | test("\u0027[A-Za-z]{1,8}-?[0-9]{5,}\u0027")))
   | $i] as $linehits
| ([range(0; $L | length)] | group_by($sid[.]) | map(map(. as $n | select(($headlines | index($n + 1)) == null)) | select(length > 0)
     | . as $ls | ($ls | map($S[.]) | join(" ")) as $st
     | select(($st | test($cmp; "i")) or ($st | test($rev; "i")))
     | ([$ls[] | select($S[.] | test($colre; "i"))][0] // $ls[0]))) as $stmthits
| ([$linehits[], $stmthits[]] | unique | map({line: (. + 1), rule: "identifier-literal"})) as $idlit
| {declarations: [$decls[] | del(.kind_ok, .inline, .inline_all, .columns)],
   literals: [range(0; $L | length) as $i | select(($headlines | index($i + 1)) == null)
              | select(($inline | index($i + 1)) == null) | select(($L[$i] | test("\\bVALUES[[:space:]]*\\("; "i")) or ($splitvalues | index($i)) != null)
              | {line: ($i + 1), rule: "values-list"}],
   findings: ([$heads[] | select(.doc | type != "object") | {line, rule: "header-unreadable"}]
     + [$decls[] | select(has("unsafe")) | {line: .line, rule: "unsafe-declaration"}]
     + [$decls[] | select(has("unsafe") | not) | . as $d
        | (if .kind_ok then empty else {name: $d.name, rule: "kind-format"} end),
          (if .created then empty else {name: $d.name, rule: "not-created"} end),
          (if .loaded then empty else {name: $d.name, rule: "not-loaded"} end),
          (if .joined then empty else {name: $d.name, rule: "not-joined"} end),
          (if .unmatched_batch or .kind == "reference" then empty else {name: $d.name, rule: "no-unmatched-batch"} end),
          (.inline[] | {name: $d.name, line: ., rule: "inline-load"})]
     + $idlit)}'

cmd_supplied() {
  [ $# -eq 1 ] || usage
  case "$1" in ""|-*) usage ;; esac
  sr_need_jq
  local sql="$1" out top base n name file kind ptr tpl decls i=0
  # Read as given, like notes: the reviewed-tree rule applies here, so data/ and unreviewed sql/ are refused.
  sr_guard_input "$sql" helper-render
  [ -f "$sql" ] && [ -r "$sql" ] || sr_die 2 "no such readable file: $sql"
  out="$(jq -Rs "$SR_SUPPLIED_JQ" < "$sql")" || sr_die 2 "cannot read $sql"
  # Paths are relative to the initialised project root (the directory holding .sqlreview/), else the git toplevel.
  top="$(git -C "$(dirname "$sql")" rev-parse --show-toplevel 2>/dev/null)" || top=""
  base="$(sr_find_root)" || base=""
  if [ -n "$base" ] && git -C "$base" rev-parse --show-toplevel >/dev/null 2>&1; then top="$base"; fi
  decls="$(printf '%s' "$out" | jq -c '.declarations')"
  n="$(printf '%s' "$decls" | jq 'length')"
  # Provenance by existence in the git index only. No file under data/ is opened or read.
  while [ "$i" -lt "$n" ]; do
    # An unsafe declaration has no checked name or file, so no path is built from it.
    if [ "$(printf '%s' "$decls" | jq -r --argjson i "$i" '.[$i].unsafe // false')" = true ]; then
      i=$((i + 1))
      continue
    fi
    name="$(printf '%s' "$decls" | jq -r --argjson i "$i" '.[$i].name')"
    file="$(printf '%s' "$decls" | jq -r --argjson i "$i" '.[$i].file // ""')"
    kind="$(printf '%s' "$decls" | jq -r --argjson i "$i" '.[$i].kind')"
    if [ "$kind" = handoff ]; then ptr=null tpl=null
    elif [ -z "$top" ]; then ptr=null tpl=null
      out="$(printf '%s' "$out" | jq -c --arg n "$name" '.findings += [{name: $n, rule: "provenance-unreadable"}]')"
    else
      ptr=false tpl=false
      [ -z "$file" ] || ! git -C "$top" ls-files --error-unmatch -- "data/00_raw/$file.dvc" >/dev/null 2>&1 || ptr=true
      git -C "$top" ls-files --error-unmatch -- "conf/base/supplied/$name.template.csv" >/dev/null 2>&1 && tpl=true
      [ "$ptr" = true ] || out="$(printf '%s' "$out" | jq -c --arg n "$name" '.findings += [{name: $n, rule: "no-dvc-pointer"}]')"
      [ "$tpl" = true ] || out="$(printf '%s' "$out" | jq -c --arg n "$name" '.findings += [{name: $n, rule: "no-template"}]')"
    fi
    out="$(printf '%s' "$out" | jq -c --argjson i "$i" --argjson p "$ptr" --argjson t "$tpl" \
      '.declarations[$i] += {dvc_pointer: $p, template: $t}')"
    i=$((i + 1))
  done
  out="$(printf '%s' "$out" | jq --arg p "$sql" '{sql_path: $p} + . + {status: (if (.findings | length) == 0 then "clean" else "findings" end)}')"
  printf '%s\n' "$out"
  if [ "$(printf '%s' "$out" | jq -r .status)" != clean ]; then
    printf '%s' "$out" | jq -r '.findings[] | "supplied finding: \(.rule) " + (if .name then .name else "" end)
      + (if .line then " line \(.line)" else "" end)' >&2
    return 10
  fi
}

# Public drafts (#527). The value of a private reference reaches jq only. Output names its source.
SR_PUBLIC_JQ='
def esc: gsub("(?<c>[.*+?^${}()|\\[\\]\\\\])"; "\\\(.c)");
# The owning libraries. The exemption ends at the repo name: a suffix or a dot-dot segment is a different target.
# An at sign is allowed only when a git ref follows it. A ref names no other repository.
def lib: "nq-rdl/(query-builder|agent-extensions|data-analysis-scaffold)(?![A-Za-z0-9_-]|@(?![A-Za-z0-9._/-])|\\.(?!git(?![A-Za-z0-9_-]))[A-Za-z0-9_]|[^[:space:])#?]*/\\.\\.(?![A-Za-z0-9_.-]))";
def generic: lib as $lib | [
  {class: "enquiry-or-approval-number", re: "\\bTHHS[A-Z]+-[0-9]+\\b|\\bENQ[0-9]{3,}\\b|\\b[0-9]{4,}_request\\b", f: "i"},
  {class: "non-library-link", re: ("(https?://([^/@[:space:]]*@)?((www|api)\\.)?|git@|(?<![A-Za-z0-9.@-]))github\\.com[/:](?!(repos/(?<=api\\.github\\.com/repos/))?" + $lib + ")[^[:space:]]+|https?://[^[:space:]]*service-desk[^[:space:]]*"), f: "i"},
  {class: "request-file-reference", re: "\\bsql/v[0-9]+([.-][0-9]+)*/|_request\\.sql\\b|\\.sqlreview/|\\banswers\\.yaml\\b|\\bcohort/request\\.json\\b|\\bdata/0[0-9]_|\\bconf/base/", f: "i"},
  {class: "ledger-id", re: "\\bLIFT-[0-9]+\\b", f: "i"},
  {class: "confirmer", re: "\\bconfirmed[[:space:]]+by:?[[:space:]]+(@[A-Za-z0-9_.-]+|[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+|[A-Za-z]+[._0-9-][A-Za-z0-9_.-]*)", f: "i"}];
def refpat: if .mode == "digits" then "(?<![0-9])" + (.value | esc) + "(?![0-9])"
            elif .mode == "word" then "(?<![A-Za-z0-9_.-])" + (.value | esc) + "(?![A-Za-z0-9])"
            else (.value | esc) end;
($text | gsub("\r"; "") | split("\n")) as $L
| {sources: ([$refs[].source] | unique),
   hits: [range(0; $L | length) as $i | $L[$i] as $x
          | (generic[] as $g | select($x | test($g.re; $g.f)) | {line: ($i + 1), class: $g.class}),
            ([$refs[] | select(. as $r | $x | test($r | refpat; "i")) | .source] | unique[]
             | {line: ($i + 1), class: "private-reference", source: .})]}
| . + {status: (if (.hits | length) == 0 then "clean" else "hits" end)}'

# One private reference as JSON on stdout. Short values are skipped: they would match ordinary words.
# A digits value may be 3 long, because its lookarounds stop a match inside a longer number.
_sr_public_ref() { # SOURCE MODE VALUE
  if [ "$2" = digits ]; then [ "${#3}" -ge 3 ] || return 0; else [ "${#3}" -ge 4 ] || return 0; fi
  jq -cn --arg s "$1" --arg m "$2" --arg v "$3" '{source: $s, mode: $m, value: $v}'
}

# The value of an answers line: no CR, quotes removed with their escapes undone, or a plain value without
# a trailing " # comment". Blanks and tabs around the value are removed. The comment is only cut where whitespace precedes the hash and no quote is open.
_sr_answer_value() { # RAW
  local v="${1%$'\r'}" q
  v="${v#"${v%%[![:space:]]*}"}"; v="${v%"${v##*[![:space:]]}"}"
  q="$(printf '%s' "$v" | sed -n -E 's/^"(([^"\\]|\\.)*)".*$/\1/p')"
  if [ -n "$q" ]; then
    printf '%s' "$q" | sed -E 's/\\(["\\])/\1/g'; return
  fi
  q="$(printf '%s' "$v" | sed -n -E "s/^'(([^']|'')*)'.*\$/\\1/p")"
  if [ -n "$q" ]; then
    printf '%s' "$q" | sed -E "s/''/'/g"; return
  fi
  # The strip above removes the blank before a comment, so a value that starts with # is only a comment.
  printf '%s' "$v" | sed -E 's/^#.*$//; s/[[:space:]]+#.*$//; s/[[:space:]]+$//'
}

cmd_public_check() {
  [ $# -eq 1 ] || usage
  sr_need_jq
  local draft="$1" text top f k v line url path owner repo n refs d tf first hop dir tgt
  if [ "$draft" = --stdin ]; then text="$(cat; printf x)"; text="${text%x}"
  else
    case "$draft" in ""|-*) usage ;; esac
    [ -f "$draft" ] && [ -r "$draft" ] || sr_die 2 "no such readable draft: $draft"
    d="$draft"; hop=0
    while [ -L "$d" ] && [ "$hop" -lt 40 ]; do
      tgt="$(readlink "$d")" || break
      case "$tgt" in /*) d="$tgt" ;; *) d="$(dirname "$d")/$tgt" ;; esac
      hop=$((hop + 1))
    done
    [ "$hop" -lt 40 ] || sr_die 2 "too many symbolic links: $draft"
    dir="$(cd "$(dirname "$d")" 2>/dev/null && pwd -P)" || sr_die 2 "no such readable draft: $draft"
    d="$dir/$(basename "$d")"
    top="$(git rev-parse --show-toplevel 2>/dev/null)" || top=""
    case "$draft" in data/*|./data/*) sr_die 2 "refused: a draft under data/ ($draft)" ;; esac
    if [ -n "$top" ]; then
      case "$d" in "$(cd "$top" && pwd -P)"/data/*) sr_die 2 "refused: a draft under data/ ($draft)" ;; esac
    fi
    text="$(cat "$draft"; printf x)"; text="${text%x}"
  fi
  top="$(git rev-parse --show-toplevel 2>/dev/null)" || top=""
  refs="$(
    [ -n "$top" ] || exit 0
    for f in "$top/.copier-answers.yml" "$top/answers.yaml"; do
      [ -f "$f" ] && [ ! -L "$f" ] || continue
      first=1
      while IFS= read -r line || [ -n "$line" ]; do
        if [ "$first" = 1 ]; then first=0; line="${line#$'\xef\xbb\xbf'}"; fi
        k="${line%%:*}"
        # A key may be quoted and may have blanks before the colon. Block scalars are not handled: copier never writes them.
        k="${k%"${k##*[![:space:]]}"}"
        case "$k" in \"*\"|\'*\') k="${k#?}"; k="${k%?}" ;; esac
        case "$k" in
          request_id|approval_number|project_slug|short_title|project_title|requestor_name|requestor_email|\
          org_isilon_endpoint|org_vault_addr|org_metavision_host) ;;
          *) continue ;;
        esac
        v="$(_sr_answer_value "${line#*:}")"
        [ -n "$v" ] || continue
        _sr_public_ref "$k" word "$v"
        case "$k" in request_id|approval_number)
          n="$(printf '%s' "$v" | sed -n 's/^.*[^0-9]\([0-9][0-9][0-9]*\)$/\1/p')"
          [ -z "$n" ] || [ "$k" != request_id ] || _sr_public_ref request_number digits "$n"
          [ -z "$n" ] || [ "$k" != approval_number ] || _sr_public_ref approval_number digits "$n" ;;
        esac
      done < "$f"
    done
    git -C "$top" remote 2>/dev/null | while IFS= read -r k; do
      url="$(git -C "$top" remote get-url "$k" 2>/dev/null)" || continue
      path="$(printf '%s' "$url" | sed -E 's#\.git$##; s#^[a-z]+://([^@/]*@)?[^/]+/##; s#^[^@:/]+@[^:]+:##')"
      owner="${path%/*}"; repo="${path##*/}"
      [ -n "$owner" ] && [ -n "$repo" ] && [ "$owner" != "$path" ] || continue
      case "$(printf '%s/%s' "$owner" "$repo" | tr '[:upper:]' '[:lower:]')" in
        nq-rdl/query-builder|nq-rdl/agent-extensions|nq-rdl/data-analysis-scaffold) continue ;; esac
      _sr_public_ref git_remote text "$owner/$repo"
      case "$(printf '%s' "$repo" | tr '[:upper:]' '[:lower:]')" in
        query-builder|agent-extensions|data-analysis-scaffold) ;;
        *) _sr_public_ref git_remote_name word "$repo" ;;
      esac
    done
    if [ -d "$top/.sqlreview" ]; then
      find "$top/.sqlreview" -name '*.json' -type f 2>/dev/null | while IFS= read -r f; do
        jq -r '.. | objects | .confirmed_by? | strings' "$f" 2>/dev/null
      done | sort -u | while IFS= read -r v; do
        case "$v" in *[A-Za-z]*) ;; *) continue ;; esac
        case "$(printf '%s' "$v" | tr '[:upper:]' '[:lower:]')" in
          engineer|analyst|"data engineer"|"data analyst"|data-engineer|data-analyst|reviewer|operator|de|da|requester|house-default) continue ;; esac
        _sr_public_ref confirmer word "$v"
      done
    fi
  )" || refs=""
  [ -n "$top" ] || printf 'public-check: no project here, so only the generic forms were checked\n' >&2
  local out
  tf="$(mktemp "${TMPDIR:-/tmp}/sqlreview-public.XXXXXX")" || sr_die 2 "mktemp failed"
  printf '%s' "$text" > "$tf" || { rm -f "$tf"; sr_die 2 "cannot check the draft"; }
  out="$(printf '%s\n' "$refs" | jq -s -c '[.[] | select(type == "object")]' | jq -c --rawfile text "$tf" \
    --slurpfile r /dev/stdin -n '($r[0]) as $refs | '"$SR_PUBLIC_JQ")" || { rm -f "$tf"; sr_die 2 "cannot check the draft"; }
  rm -f "$tf"
  printf '%s\n' "$out" | jq .
  if [ "$(printf '%s' "$out" | jq -r .status)" != clean ]; then
    printf '%s' "$out" | jq -r '.hits[] | "public-check hit: line \(.line) \(.class)" + (if .source then " \(.source)" else "" end)' >&2
    return 10
  fi
}

# ---------------------------------------------------------------------------------------------
cmd_roles() (
  [ $# -eq 2 ] || usage
  sr_need_jq
  sr_require_root
  local config="$SR_ROOT/$SR_DIR/config.json" tmp
  sr_no_symlinks "$config" || exit 2
  [ -f "$config" ] || sr_die 2 "config.json is missing"
  [ -n "$1" ] && [ -n "$2" ] || sr_die 4 "role names must not be empty"
  tmp="$(mktemp "$SR_ROOT/$SR_DIR/.roles.XXXXXX")" || sr_die 2 "mktemp failed"
  trap 'rm -f "$tmp"' EXIT
  trap 'exit 2' HUP INT TERM
  jq -se --arg engineer "$1" --arg analyst "$2" '
    if length == 1 and (.[0] | type == "object" and (.schemaVersion == 1 or .schemaVersion == 2) and (.roles | type == "object"))
    then .[0] | .roles.engineer = $engineer | .roles.analyst = $analyst
    else error("expected one schema-1 or schema-2 configuration with a roles object") end
  ' "$config" > "$tmp" || sr_die 4 "invalid configuration; original preserved"
  mv "$tmp" "$config" || sr_die 2 "cannot update roles"
  printf 'updated\tconfig.json roles\n'
)

# ---------------------------------------------------------------------------------------------
# The experimental string-SQL lift guard (#379): set only guard.require_lift_for_string_sql, as
# roles does for the role names, so setup never patches config.json by hand.
cmd_guard() (
  [ $# -eq 2 ] && [ "$1" = string-sql ] || usage
  local value config tmp
  case "$2" in on) value=true ;; off) value=false ;; *) usage ;; esac
  sr_need_jq
  sr_require_root
  config="$SR_ROOT/$SR_DIR/config.json"
  sr_no_symlinks "$config" || exit 2
  [ -f "$config" ] || sr_die 2 "config.json is missing"
  tmp="$(mktemp "$SR_ROOT/$SR_DIR/.guard.XXXXXX")" || sr_die 2 "mktemp failed"
  trap 'rm -f "$tmp"' EXIT
  trap 'exit 2' HUP INT TERM
  jq -se --argjson v "$value" '
    if length == 1 and (.[0] | type == "object" and .schemaVersion == 2 and ((.guard // {}) | type == "object"))
    then .[0] | .guard = ((.guard // {}) + {require_lift_for_string_sql: $v})
    else error("expected one schema-2 configuration") end
  ' "$config" > "$tmp" || sr_die 4 "invalid configuration; original preserved"
  mv "$tmp" "$config" || sr_die 2 "cannot update guard"
  printf 'updated\tconfig.json guard.require_lift_for_string_sql=%s\n' "$value"
)

# Re-prove fresh header claims on every publish path, including header-only/idempotent returns.
_verify_header_decisions() ( # DOC SQL binding reconfirm-all
  local doc="$1" sql="$2" binding="$3" reconfirm_all="$4" actor notes proof="$1" tmp
  jq -e 'any((.assumptions[], .limitations[]); .carried_basis == "header-decision")' "$doc" >/dev/null || return 0
  [ "$(jq -r .kind "$doc")" = review ] && [ "$reconfirm_all" = false ] || sr_die 4 "header-decision basis requires a review carry-all answer"
  # publish has already applied the full policy to this record's sql_path. A render of that committed blob in the
  # private workspace gets a marker, so the inner notes accepts it outside the project (#516).
  case "$sql" in "$SR_ROOT"/*) ;; *) sr_write_render_marker "$sql" || sr_die 2 "cannot mark header evidence" ;; esac
  if [ "$binding" = 10 ]; then
    # The authenticated body binding permits the old full hash, but notes must inspect
    # current SQL. Refresh only the proof copy, never the published fingerprint/answers.
    tmp="$(mktemp -d)" || sr_die 2 "mktemp failed"
    trap 'rm -rf "$tmp"' EXIT
    trap 'exit 2' HUP INT TERM
    proof="$tmp/proof.json"
    jq --arg sha "$(sr_sha256 "$sql")" '.sql_sha256 = $sha' "$doc" > "$proof" || sr_die 2 "cannot stage header evidence"
  fi
  while IFS= read -r actor; do
    notes="$(cmd_notes "$sql" --against "$proof" --confirmed-by "$actor")" || sr_die 4 "cannot verify header-decision evidence"
    printf '%s' "$notes" | jq -e --slurpfile doc "$doc" --arg actor "$actor" '
      .header_carry_over as $rows | all(("assumptions", "limitations") as $k | $doc[0][$k][] |
        select(.carried_basis == "header-decision" and .confirmed_by == $actor) | {kind:$k, item:.};
        .kind as $k | .item as $item | any($rows[]; .kind == $k and .id == $item.id and .decided == $item.decided and .location == $item.location))' >/dev/null || sr_die 4 "header-decision evidence refused; walk the affected items"
  done < <(jq -r '[.assumptions[], .limitations[] | select(.carried_basis == "header-decision") | .confirmed_by] | unique[]' "$doc")
)

# ---------------------------------------------------------------------------------------------
# The record whose sql_path and git_commit authenticate DOC's revision. move rewrites the
# current document's sql_path but cannot rewrite its commit, so it first archives the
# pre-move binding as history/<kind>/<revision>.json; that archive, when present, is read.
sr_binding_doc() { # <review dir> <kind> <doc>
  local revision archive
  revision="$(jq -r '.revision // "" | tostring' "$3")" || return 2
  archive="$1/history/$2/$revision.json"
  sr_no_symlinks "$archive" || return 2
  if [ -f "$archive" ]; then printf '%s\n' "$archive"; else printf '%s\n' "$3"; fi
}

# EXIT cleanup for cmd_publish. It reads that subshell's locals and removes only paths the
# command created itself: the staged copy, the staged history copy and the private work directory.
# A history entry added for this publish is rolled back unless the final document is the one
# this publish wrote.
sr_publish_cleanup() {
  if [ "$history_added" = true ] && [ "$committed" = false ]; then
    if [ ! -f "$dest" ] || [ "$(sr_sha256 "$dest" 2>/dev/null)" != "$proposed_sha" ]; then
      rm -f -- "$history"
    fi
  fi
  rm -f -- "$tmp"
  if [ -n "$history_tmp" ]; then rm -f -- "$history_tmp"; fi
  if [ -n "$work" ]; then rm -rf -- "$work"; fi
}

# publish runs lint and lint --ste itself, so a failed lint earlier in a command chain cannot be
# skipped. Each hit is "<id>\t<field>\t<rule>" with no detail, so no value is printed. A hit refuses
# (stdout, return 4) unless it is only a warning (stderr, "lint-warning\t..."):
#   decision-source      always: an honest verbal source cannot link a written one
#   unchanged            the published revision has the same hit (same id, field, rule and detail).
#                        For a review, the published scope counts too: carried scope wording stays.
#                        An open question has no id and intake sorts the list, so a question that
#                        the published revision has at any index is unchanged.
#   verbatim             any field of an analyst-intake item (intake refuses a changed answer), an
#                        analyst question (intake_questions), text or rationale of a linked lift
#                        limitation (publish fixes that wording), or text or rationale of an item
#                        whose text equals a notes-header item of the bound SQL (both are copied
#                        from the header). Each exemption covers only its own item
_publish_lint() { # <staged doc> <bound SQL or ""> <published doc>...
  local doc="$1" sql="$2" new prior="" more header="[]" rc hits old asked="[]"
  shift 2
  new="$(_publish_lint_rows "$doc")" || return 2
  [ -n "$new" ] || return 0
  for old in "$@"; do
    [ -f "$old" ] || continue
    more="$(_publish_lint_rows "$old")" || return 2
    prior="$prior${more:+$more
}"
    more="$(jq -c --argjson a "$asked" '$a + [.open_questions // [] | arrays | .[] | strings]' "$old" 2>/dev/null)" || return 2
    asked="$more"
  done
  if [ -n "$sql" ] && [ -f "$sql" ]; then
    header="$(_notes_scan "$sql" | jq -R -s '[split("\n")[] | split("\u001f") | select(.[0] == "I") | .[4]]' 2>/dev/null)" || header="[]"
  fi
  hits="$(jq -r -n -L "$SR_SCRIPT_DIR" --arg new "$new" --arg prior "$prior" --argjson header "$header" \
      --argjson asked "$asked" --slurpfile doc "$doc" '
    include "sqlreview-code-values";
    def rows($s): $s | split("\n") | map(select(. != "") | split("\t"));
    # Row ids are redacted by lint, so the ids they are compared with are redacted too.
    def ids(f): [(.assumptions // [], .limitations // []) | arrays | .[] | objects | select(f) | .id | strings
      | code_value_redact];
    $doc[0] as $d
    | ($d | ids(.upstream?.source? == "analyst-intake")) as $intake
    | ($d | ids(has("lift_id"))) as $verbatim
    | ($d | ids(.text as $t | ($t | type) == "string" and ($header | index([$t])) != null)) as $headertext
    | ($d.intake_questions // [] | if type == "array" then . else [] end) as $analyst
    # The question that a row "-" <list>[N] names, or null.
    | def question:
        if .[0] != "-" then null
        else ([.[1] | capture("^(?<k>open_questions|intake_questions)\\[(?<n>[0-9]+)\\]$")][0]) as $m
          | if $m == null then null else ($d[$m.k] | if type == "array" then .[$m.n | tonumber] else null end) end
        end;
    (rows($prior) | map(join("\t"))) as $old
    | rows($new)[]
    | question as $q
    # Bind the row id first: inside "$ids | index(...)" the input is the id array, not the row.
    | .[0] as $id
    | (if .[2] == "decision-source" or ((. | join("\t")) as $l | $old | index([$l]) != null)
         or ($intake | index([$id])) != null
         or ((.[1] == "text" or .[1] == "rationale") and ($verbatim | index([$id])) != null)
         or ((.[1] == "text" or .[1] == "rationale") and ($headertext | index([$id])) != null)
         or ($q != null and (($analyst | index([$q])) != null or ($asked | index([$q])) != null))
       then "warn" else "refuse" end) + "\t" + (.[0:3] | join("\t"))
  ' 2>/dev/null)" || return 2
  printf '%s\n' "$hits" | awk -F '\t' '$1 == "warn" { print "lint-warning\t" $2 "\t" $3 "\t" $4 }' >&2
  rc=0
  if printf '%s\n' "$hits" | grep -q '^refuse'; then
    printf '%s\n' "$hits" | awk -F '\t' '$1 == "refuse" { print $2 "\t" $3 "\t" $4 }'
    rc=4
  fi
  return "$rc"
}

# Both lints of one document as "<id>\t<field>\t<rule>\t<detail>" rows: every lint --ste row, and
# each plain provisional-wording row as rule provisional-wording (its decision-source and code-value
# rows repeat --ste). The ids are already redacted by lint.
_publish_lint_rows() { # <doc>
  local plain ste rc
  ste="$(cmd_lint --ste "$1")"; rc=$?
  case "$rc" in 0|10) ;; *) return 2 ;; esac
  plain="$(cmd_lint "$1")"; rc=$?
  case "$rc" in 0|10) ;; *) return 2 ;; esac
  [ -z "$ste" ] || printf '%s\n' "$ste"
  [ -z "$plain" ] || printf '%s\n' "$plain" | awk -F '\t' '
    ($2 == "text" || $2 == "rationale") && $3 !~ /^code-value: / { print $1 "\t" $2 "\tprovisional-wording\t" $3 }'
}

# A new id in <doc> that the other published record uses for other text, as
# "<id>\t<assumptions|limitations>\tid clash: <other kind> <id> has other text; take sqlreview.sh next-id".
# An id already in this record's published revision (<old>) is kept. Prints ids and rules only: an id
# of another shape prints as "(invalid id)", so free text in an id field never reaches the output.
_publish_id_clash() { # <staged doc> <published doc of this kind> <other kind> <other published doc>
  local doc="$1" old="$2" other_kind="$3" other="$4"
  [ -f "$other" ] || return 0
  [ -f "$old" ] || old=/dev/null
  jq -r -L "$SR_SCRIPT_DIR" --slurpfile old "$old" --slurpfile other "$other" --arg ok "$other_kind" '
    include "sqlreview-noecho";
    def items($d; $l): [($d[$l] // [])[]? | objects | select((.id | type) == "string")];
    ("assumptions", "limitations") as $l
    | ([items($old[0] // {}; $l)[].id]) as $kept
    | items(.; $l)[] | select(.id as $i | ($kept | index($i)) == null)
    | .id as $i | .text as $t
    | select(items($other[0]; $l) | any(.id == $i and .text != $t))
    | ($i | safe_id) as $shown
    | "\($shown)\t\($l)\tid clash: \($ok) \($shown) has other text; take sqlreview.sh next-id"' "$doc"
}

# Allocate the next free assumption or limitation id across a slug's records (#571).
cmd_next_id() (
  [ $# -eq 2 ] || usage
  sr_need_jq
  sr_require_root
  local slug="$1" prefix list dir f max
  sr_safe_slug "$slug"
  case "$2" in assumption) prefix=A list=assumptions ;; limitation) prefix=L list=limitations ;; *) usage ;; esac
  dir="$SR_REVIEWS/$slug"
  local files=()
  for f in "$dir/scope.json" "$dir/review.json" "$dir/scope.draft.json" "$dir/review.draft.json" \
      "$dir"/history/scope/*.json "$dir"/history/review/*.json; do
    [ -f "$f" ] && [ ! -L "$f" ] && files+=("$f")
  done
  max=0
  # An empty record hides its ids just as a corrupt one does, so it fails too.
  for f in ${files[@]+"${files[@]}"}; do [ -s "$f" ] || sr_die 2 "cannot read records"; done
  if [ "${#files[@]}" -gt 0 ]; then
    # One id per output line: its number for 1 to 9 digits, or "big" for 10 or more (too large to count
    # exactly). pipefail makes an unreadable or invalid record fail the whole command (#571).
    max="$(set -o pipefail
      jq -r --arg l "$list" --arg p "$prefix" '
        if type != "object" then error("x") else . end
        | (.[$l] // []) | if type != "array" then error("x") else .[] end | objects | .id | strings | select(test("^" + $p + "[0-9]+$")) | ltrimstr($p)
        | if length > 9 then "big" else . end' "${files[@]}" 2>/dev/null \
      | awk '$0 == "big" { print "big"; next } { if ($0 + 0 > m) m = $0 + 0 } END { if (m == "") m = 0; printf "%d\n", m }' \
      | sort | tail -1)" || sr_die 2 "cannot read records"
    [ "$max" != "big" ] || sr_die 2 "an id is too large to count"
    case "$max" in ''|*[!0-9]*) sr_die 2 "cannot read records" ;; esac
  fi
  printf '%s%s\n' "$prefix" "$((max + 1))"
)

cmd_publish() (
  local reconfirm_all=false
  if [ "${1:-}" = "--reconfirm-all" ]; then reconfirm_all=true; shift; fi
  [ $# -eq 3 ] || usage
  sr_need_jq
  sr_require_root
  local slug="$1" kind="$2" draft="$3" dest tmp rel previous work history="" history_tmp="" history_src="" history_added=false committed=false
  local original_dest="" original_draft head="" current_sql="" header_only=false already=false proposed_sha="" check_out=""
  sr_safe_slug "$slug"
  case "$kind" in scope|review|lifts) ;; *) usage ;; esac
  dest="$SR_REVIEWS/$slug/$kind.json"
  sr_no_symlinks "$dest" || exit 2
  [ ! -d "$dest" ] || sr_die 2 "publish destination is a directory"
  # The draft's own path is read into .sqlreview/ too, not only the sql_path inside it.
  sr_refuse_unreviewed "$(sr_rawabs "$draft")" "$draft" || exit 2
  sr_no_symlinks "$(sr_abspath "$draft")" || exit 2
  [ -f "$draft" ] || sr_die 2 "no such draft: $draft"
  mkdir -p "$SR_REVIEWS/$slug" || sr_die 2 "cannot create review directory"
  tmp="$(mktemp "$SR_REVIEWS/$slug/.publish.XXXXXX")" || sr_die 2 "mktemp failed"
  umask 077
  work=""
  trap sr_publish_cleanup EXIT
  work="$(sr_private_tmpdir sqlreview-publish)" || sr_die 2 "mktemp failed"
  trap 'exit 2' HUP INT TERM
  original_draft="$(sr_sha256 "$draft")"
  cp "$draft" "$tmp" || sr_die 2 "cannot stage draft"
  # Hold the check output: its "ok" is printed only when publish succeeds, so a later refusal prints none.
  check_out="$(cmd_check "$tmp")" || { printf '%s\n' "$check_out"; exit 4; }
  jq -e --arg s "$slug" --arg k "$kind" '.slug == $s and .kind == $k' "$tmp" >/dev/null || sr_die 4 "document slug/kind must match destination"
  # A scope that owns research criteria must match the analyst's sidecar before anything is written.
  if [ "$kind" = scope ] && jq -e 'has("criteria_status")' "$tmp" >/dev/null; then
    local findings crc
    findings="$(cmd_criteria "$tmp")"; crc=$?
    case "$crc" in
      0) ;;
      10) printf '%s\n' "$findings"; sr_die 4 "research criteria refused (sqlreview.sh criteria); correct criteria_status, or re-run intake" ;;
      *) sr_die 2 "research criteria check failed to run" ;;
    esac
  fi
  rel="$(jq -r .sql_path "$tmp")"
  sr_safe_sql "$rel"
  local bound_doc
  if bound_doc="$(sr_doc_for "$slug")"; then
    [ "$(jq -r .sql_path "$bound_doc")" = "$rel" ] || sr_die 5 "slug is bound to another pipeline path"
  fi
  previous=0
  if [ -f "$dest" ]; then
    cmd_check "$dest" >/dev/null || sr_die 4 "existing document is invalid"
    previous="$(jq -r .revision "$dest")"
    original_dest="$(sr_sha256 "$dest")"
  fi
  # Header history is helper-owned. A draft may retain it or omit it, never alter it.
  if jq -e 'has("header_revisions")' "$tmp" >/dev/null; then
    local history_doc=/dev/null
    [ ! -f "$dest" ] || history_doc="$dest"
    jq -e --slurpfile old "$history_doc" '.header_revisions == ($old[0].header_revisions // [])' "$tmp" >/dev/null || sr_die 4 "header_revisions is helper-owned; retain or omit the published history"
  fi
  # layout_rebinds is helper-owned in the same way (#586): rebind writes it, a draft retains or omits it.
  if jq -e 'has("layout_rebinds")' "$tmp" >/dev/null; then
    local rebinds_doc=/dev/null
    [ ! -f "$dest" ] || rebinds_doc="$dest"
    jq -e --slurpfile old "$rebinds_doc" '.layout_rebinds == ($old[0].layout_rebinds // [])' "$tmp" >/dev/null || sr_die 4 "layout_rebinds is helper-owned; retain or omit the published history"
  fi
  if [ -f "$dest" ] && jq -e 'has("layout_rebinds")' "$dest" >/dev/null; then
    local rebinds_kept
    rebinds_kept="$(jq --slurpfile old "$dest" '.layout_rebinds = $old[0].layout_rebinds' "$tmp")" || sr_die 2 "cannot preserve layout re-bind history"
    printf '%s\n' "$rebinds_kept" > "$tmp"
  fi
  if [ -f "$dest" ] && jq -e 'has("header_revisions")' "$dest" >/dev/null; then
    local inherited
    inherited="$(jq --slurpfile old "$dest" '.header_revisions = $old[0].header_revisions' "$tmp")" || sr_die 2 "cannot preserve header history"
    printf '%s\n' "$inherited" > "$tmp"
  fi
  if [ "$kind" = review ] || { [ "$kind" = scope ] && jq -e '.sql_sha256 | type == "string"' "$tmp" >/dev/null; }; then
    local binding
    sr_source_clean || exit 2
    # Read and authenticate the recorded bytes from git before considering a body match,
    # even when HEAD's full hash is identical. Legacy records use the same authentication.
    sr_source_auth "$tmp" "$work/recorded.sql" || exit $?
    sr_source_show HEAD "$rel" "$work/current.sql" || exit 2
    head="$SR_SOURCE_COMMIT"
    current_sql="$work/current.sql"
    sr_binding "$tmp" "$current_sql" "$work/recorded.sql"; binding=$?
    case "$binding" in
      0) ;;
      10)
        local amended
        amended="$(jq --arg sha "$(sr_sha256 "$current_sql")" --arg at "$(sr_now)" --arg body "$(sr_body_sha256 "$current_sql")" \
          --arg commit "$head" '
          .header_revisions = ((.header_revisions // []) +
            (if any((.header_revisions // [])[]; .sql_sha256 == $sha and .git_commit == $commit) then []
             else [{sql_sha256: $sha, sql_body_sha256: $body, revision: .revision, at: $at,
               git_commit: $commit, git_dirty: false}] end))' "$tmp")" || sr_die 2 "cannot record header revision"
        printf '%s\n' "$amended" > "$tmp"
        ;;
      *) sr_die 2 "SQL changed since fingerprint; reassess before publishing; re-put intent, inputs, outputs and affected items, then refresh sql_sha256" ;;
    esac
  fi
  if [ "$kind" != lifts ]; then
    local lint_rc=0
    if [ "$kind" = review ]; then
      sr_no_symlinks "$SR_REVIEWS/$slug/scope.json" || exit 2
      _publish_lint "$tmp" "$current_sql" "$dest" "$SR_REVIEWS/$slug/scope.json" || lint_rc=$?
    else
      _publish_lint "$tmp" "$current_sql" "$dest" || lint_rc=$?
    fi
    case "$lint_rc" in
      0) ;;
      4) sr_die 4 "lint refused: reword each listed field, then publish again (sqlreview.sh lint and lint --ste)" ;;
      *) sr_die 2 "lint failed to run" ;;
    esac
    _verify_header_decisions "$tmp" "${current_sql:-$SR_ROOT/$rel}" "${binding:-0}" "$reconfirm_all" || exit $?
    # A new id must not reuse the other record's id for other text (#571); published ids are kept.
    local other_kind clashes
    if [ "$kind" = review ]; then other_kind=scope; else other_kind=review; fi
    sr_no_symlinks "$SR_REVIEWS/$slug/$other_kind.json" || exit 2
    clashes="$(_publish_id_clash "$tmp" "$dest" "$other_kind" "$SR_REVIEWS/$slug/$other_kind.json")" || sr_die 2 "id check failed to run"
    if [ -n "$clashes" ]; then printf '%s\n' "$clashes"; sr_die 4 "id clash refused: allocate each new id with sqlreview.sh next-id"; fi
  fi
  if [ -f "$dest" ] && cmp -s "$tmp" "$dest"; then
    already=true
  fi
  if [ "$kind" != lifts ] && [ "${binding:-}" = 10 ] && [ -f "$dest" ] && jq -e --slurpfile old "$dest" '
    del(.header_revisions) == ($old[0] | del(.header_revisions))' "$tmp" >/dev/null; then
    header_only=true
  fi
  if [ "$header_only" = false ] && [ "$already" = false ]; then
    jq -e --argjson previous "$previous" '.revision == ($previous + 1)' "$tmp" >/dev/null || sr_die 4 "revision must follow the existing document (first revision is 1)"
    local needs_carry=false
    if [ "$kind" != lifts ]; then
      # criteria_status rows carry too (#515), so a carried row there also needs the proof.
      needs_carry="$(jq -r 'any((.assumptions[], .limitations[], (.criteria_status | arrays | .[])); .carried_from_revision != null)' "$tmp")" || sr_die 2 "cannot inspect carried confirmations"
    fi
    if [ "$needs_carry" = true ]; then
      # A carried confirmation must be proved from the prior revision and its SQL.
      local violations
      # Items carried from another version directory name their predecessor (#586); one predecessor per document.
      # Only the first revision of a slug can carry across directories; a later revision's carried_from_slug is
      # inherited from its own previous revision, which carry_violations compares.
      CF_FROM=""
      if [ ! -f "$dest" ]; then
        CF_FROM="$(jq -r '[(.assumptions[], .limitations[]) | select(type == "object") | .carried_from_slug | strings] | unique | if length > 1 then "MANY" else (.[0] // "") end' "$tmp")" || sr_die 2 "cannot inspect carried confirmations"
        [ "$CF_FROM" != MANY ] || sr_die 4 "carried items name more than one predecessor slug"
      fi
      _carry_context "$slug" "$kind" "$rel"
      violations="$(_carry_jq "$tmp" 'carry_violations($ctx; $reconfirm_all)' --argjson reconfirm_all "$reconfirm_all")" || sr_die 2 "carry-forward check failed to run"
      if [ -n "$violations" ]; then printf '%s\n' "$violations"; sr_die 4 "carried confirmations refused; re-confirm those items for this revision"; fi
    fi
  fi
  if [ "$kind" = lifts ] && [ ! -f "$dest" ]; then
    jq -e 'all(.lifts[]; .revision == 1 and .status == "candidate")' "$tmp" >/dev/null || sr_die 4 "new ledger entries start as candidates"
  fi
  if [ "$kind" = lifts ] && [ -f "$dest" ]; then
    # Entry revisions let silent capture append candidates without refreshing human answers.
    jq -e --slurpfile old "$dest" '
      def rank: ["candidate", "confirmed", "filed", "released", "recomposed"] as $states | . as $s | $states | index($s);
      all(.lifts[]; . as $new |
        ([$old[0].lifts[] | select(.id == $new.id)][0]) as $prior |
        if $prior == null then .revision == 1 and .status == "candidate"
        else
          if (.status | rank) < ($prior.status | rank) or (.status | rank) > (($prior.status | rank) + (if (.status | rank) <= ("filed" | rank) then 2 else 1 end)) then false
          else (del(.status,.issue_url,.confirmed_by,.confirmed_at,.confirmed_revision,.revision,.release_evidence,.recomposition_evidence) ==
            ($prior | del(.status,.issue_url,.confirmed_by,.confirmed_at,.confirmed_revision,.revision,.release_evidence,.recomposition_evidence))) as $same |
          if $same then .revision == $prior.revision
          else .revision == ($prior.revision + 1) end end
        end)
    ' "$tmp" >/dev/null || sr_die 4 "lift entry revision must match its evidence; new entries start as candidates"
  fi
  if [ "$kind" = review ] && jq -e 'any(.limitations[]; has("lift_id"))' "$tmp" >/dev/null; then
    local ledger="$SR_REVIEWS/$slug/lifts.json"
    sr_no_symlinks "$ledger" || exit 2
    cmd_check "$ledger" >/dev/null || sr_die 4 "linked limitations require a valid lift ledger"
    jq -e --slurpfile ledger "$ledger" '
      all(.limitations[] | select(has("lift_id")); . as $lim |
        [$ledger[0].lifts[] | select(.id == $lim.lift_id and
          (.status == "filed" or .status == "released" or .status == "recomposed"))] as $entries |
        ($entries | length) == 1 and
        $lim.text == ($entries[0].need + " resolved with in-repo SQL. Library unit tracked in " + $entries[0].issue_url + ". Not backported."))
    ' "$tmp" >/dev/null || sr_die 4 "lift limitation wording must match its ledger entry"
  fi
  if [ -f "$dest" ] && [ "$header_only" = false ] && [ "$already" = false ]; then
    history="$SR_REVIEWS/$slug/history/$kind/$previous.json"
    sr_no_symlinks "$history" || exit 2
    history_src="$dest"
    if [ -e "$history" ] && ! { [ -f "$history" ] && cmp -s "$dest" "$history"; }; then
      # move archived this revision with its pre-move slug and sql_path, the path its git_commit
      # holds. Keep that archive; it may differ from the moved document only in those two fields.
      [ -f "$history" ] && jq -e -s '(.[0] | del(.sql_path, .slug)) == (.[1] | del(.sql_path, .slug))' "$dest" "$history" \
        >/dev/null 2>&1 || sr_die 2 "$kind history conflict"
      history_src="$history"
    fi
    mkdir -p "$(dirname "$history")" || sr_die 2 "cannot create $kind history"
    history_tmp="$(mktemp "$(dirname "$history")/.history.XXXXXX")" || sr_die 2 "cannot stage $kind history"
    cp "$history_src" "$history_tmp" || sr_die 2 "cannot stage $kind history"
  fi
  # Refuse stale work after validation, before any history/final mutation.
  [ "$(sr_sha256 "$draft")" = "$original_draft" ] || sr_die 2 "draft changed during publication"
  sr_no_symlinks "$dest" || exit 2
  if [ -n "$original_dest" ]; then
    [ -f "$dest" ] && [ "$(sr_sha256 "$dest")" = "$original_dest" ] || sr_die 2 "published document changed during publication"
  else
    [ ! -e "$dest" ] || sr_die 2 "published document appeared during publication"
  fi
  if [ -n "$head" ]; then
    sr_source_clean || exit 2
    [ "$(git -C "$SR_ROOT" rev-parse --verify HEAD)" = "$head" ] || sr_die 2 "source commit changed during publication"
  fi
  if [ "$already" = true ]; then
    printf '%s\n' "$check_out"
    printf 'already published\t%s\n' "${dest#"$SR_ROOT"/}"
    exit 0
  fi
  proposed_sha="$(sr_sha256 "$tmp")"
  if [ -n "$history" ] && [ -e "$history" ]; then
    sr_no_symlinks "$history" || exit 2
    [ -f "$history" ] && cmp -s "$history_tmp" "$history" || sr_die 2 "$kind history changed during publication"
  fi
  if [ -n "$history" ] && [ ! -e "$history" ]; then
    mkdir -p "$(dirname "$history")" || sr_die 2 "cannot create $kind history"
    sr_no_symlinks "$history" || exit 2
    # Set rollback intent before the move so a trapped signal cannot leave history advanced.
    history_added=true
    mv "$history_tmp" "$history" || sr_die 2 "cannot retain $kind history"
  fi
  mv "$tmp" "$dest" || sr_die 2 "cannot publish document"
  committed=true
  # The carry-list file only serves the question just answered: a stale copy must not stay in the store.
  local carry_list="$SR_REVIEWS/$slug/carry-list.md"
  if [ -f "$carry_list" ] && [ ! -L "$carry_list" ]; then
    rm -- "$carry_list" || printf 'warning: could not remove the carry list\n' >&2
  fi
  printf '%s\n' "$check_out"
  printf 'published\t%s\n' "${dest#"$SR_ROOT"/}"
)

# ---------------------------------------------------------------------------------------------
cmd_fingerprint() (
  [ $# -eq 1 ] || usage
  sr_need_jq
  sr_require_root
  local rel sha body="" tmp
  rel="$(sr_relpath "$1")" || exit $?
  sr_source_clean || exit 2
  umask 077
  tmp="$(sr_private_tmpdir sqlreview-fingerprint)" || exit 2
  trap 'rm -rf "$tmp"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM HUP
  sr_source_show HEAD "$rel" "$tmp/committed.sql" || exit 2
  sha="$(sr_sha256 "$tmp/committed.sql")"
  body="$(sr_body_sha256 "$tmp/committed.sql" || true)"
  # The normalised value comes from query-builder (sr_normalised). Absent is null, and null is never "layout-only".
  sr_normalised "$tmp/committed.sql" || true
  jq -n --arg p "$rel" --arg sha "$sha" --arg body "$body" --arg c "$SR_SOURCE_COMMIT" \
    --arg norm "$SR_NORM_SHA" --arg lib "$SR_NORM_VERSION" \
    '{sql_path: $p, sql_sha256: $sha, sql_body_sha256: (if $body == "" then null else $body end),
      sql_normalised_sha256: (if $norm == "" then null else $norm end),
      fingerprint_library_version: (if $lib == "" then null else $lib end),
      git_commit: $c, git_dirty: false}'
)

# ---------------------------------------------------------------------------------------------
# rebind SLUG --confirmed-by HANDLE (#586): re-bind a scope and review after a layout-only change.
# "Layout-only" is query-builder's claim: the exact hash differs and the normalised hash (script_fingerprint,
# level "normalised") is equal. The helper never decides that a person confirmed it: the engineer's explicit
# answer reaches it as --confirmed-by. It keeps every item confirmation (confirmed_by, confirmed_at,
# confirmed_revision, carried_*) untouched and never refreshes one. It replaces the binding (sql_sha256,
# sql_body_sha256, git_commit) with the committed SQL at HEAD and appends the old and new fingerprints and the
# library versions to layout_rebinds. All records are checked before any is written.
#   exit 10  the normalised hash differs, or is absent, or the library is unavailable: this is not layout-only
#   exit 6   git cannot supply the recorded SQL, or the recorded normalised value does not match it
cmd_rebind() (
  [ $# -eq 3 ] && [ "$2" = --confirmed-by ] || usage
  sr_need_jq
  sr_require_root
  local slug="$1" who="$3" kind doc sql work rc at head binding rec old_ver new_ver new_sha new_body staged="" dest count=0 note
  sr_safe_slug "$slug"
  case "$who" in ""|*[!A-Za-z0-9_.-]*) sr_die 2 "--confirmed-by needs the engineer's login (letters, digits, dot, underscore, hyphen)" ;; esac
  [ -d "$SR_REVIEWS/$slug" ] || sr_die 2 "no review directory for slug '$slug'"
  sr_no_symlinks "$SR_REVIEWS/$slug/rebind-required" || exit 2
  [ ! -e "$SR_REVIEWS/$slug/rebind-required" ] ||
    sr_die 2 "the SQL path moved and the review awaits reassessment (rebind-required); run /data-request:analyse, not rebind"
  sr_source_clean || exit 2
  work="$(sr_source_workspace)" || exit 2
  trap 'rm -rf "$work"' EXIT
  trap 'exit 2' HUP INT TERM
  at="$(sr_now)"
  for kind in scope review; do
    doc="$SR_REVIEWS/$slug/$kind.json"
    sr_no_symlinks "$doc" || exit 2
    [ -f "$doc" ] || continue
    cmd_check "$doc" >/dev/null || sr_die 4 "$kind.json is invalid; see sqlreview.sh check"
    jq -e '.sql_sha256 | type == "string"' "$doc" >/dev/null 2>&1 || continue   # a scope with no SQL binding
    sr_no_symlinks "$SR_REVIEWS/$slug/history/$kind/$(jq -r .revision "$doc").json" || exit 2
    [ ! -e "$SR_REVIEWS/$slug/history/$kind/$(jq -r .revision "$doc").json" ] ||
      sr_die 2 "$kind.json was moved at this revision; reassess it with /data-request:analyse instead of rebinding"
    sql="$(jq -r '.sql_path // "" | strings' "$doc")"
    sr_safe_sql "$sql"
    sr_source_auth "$doc" "$work/$kind.recorded.sql"; rc=$?
    [ "$rc" = 0 ] || exit "$rc"
    sr_source_show HEAD "$sql" "$work/$kind.current.sql" || exit 2
    head="$SR_SOURCE_COMMIT"
    sr_binding "$doc" "$work/$kind.current.sql" "$work/$kind.recorded.sql"; binding=$?
    case "$binding" in
      0) printf 'unchanged\t%s\t%s\tthe exact hash already matches\n' "$slug" "$kind"; continue ;;
      10) printf 'unchanged\t%s\t%s\theader-only: only the leading comment differs, use /data-request:analyse to record it\n' "$slug" "$kind"; continue ;;
    esac
    rec="$(jq -r '.sql_normalised_sha256 // "" | strings' "$doc")"
    [ -n "$rec" ] || sr_die 10 "$kind.json records no normalised fingerprint, so the change cannot be called layout-only; reassess with /data-request:analyse --update"
    # The recorded value must be the one the library gives for the recorded SQL, so a wrong or stale value cannot rebind.
    sr_normalised "$work/$kind.recorded.sql" ||
      sr_die 10 "the normalised fingerprint is unavailable (query-builder script_fingerprint not found in the child's environment)"
    [ "$SR_NORM_SHA" = "$rec" ] || sr_die 6 "the recorded normalised fingerprint of $kind.json does not match its recorded SQL; reassess"
    sr_normalised "$work/$kind.current.sql" || sr_die 10 "the normalised fingerprint is unavailable"
    [ "$SR_NORM_SHA" = "$rec" ] ||
      sr_die 10 "the SQL differs from the reviewed SQL at the normalised level, so this is not a layout-only change; reassess with /data-request:analyse --update"
    new_ver="$SR_NORM_VERSION"
    old_ver="$(jq -r '.fingerprint_library_version // "" | strings' "$doc")"
    new_sha="$(sr_sha256 "$work/$kind.current.sql")" || exit 2
    new_body="$(sr_body_sha256 "$work/$kind.current.sql" || true)"
    # The record's line ranges point into the layout it was reviewed against, and the baseline is about to become the
    # new layout. A range left as it is would be read against the wrong text by every later remap and carry, so each
    # one is re-located by the same diff rule remap uses, or dropped when the diff cannot prove it: an item's
    # location becomes null (the next carry asks about it), and a logic step is reported, as its lines are required.
    jq -e -L "$SR_SCRIPT_DIR" 'include "sqlreview-remap"; remap_valid' "$doc" >/dev/null ||
      sr_die 4 "$kind.json has line ranges the line map cannot read; reassess with /data-request:analyse --update"
    LC_ALL=C diff -U 0 "$work/$kind.recorded.sql" "$work/$kind.current.sql" > "$work/$kind.diff"
    [ $? -le 1 ] || sr_die 2 "diff failed"
    grep -q '^@@ ' "$work/$kind.diff" || sr_die 2 "diff has no text line map (binary SQL is unsupported)"
    jq -L "$SR_SCRIPT_DIR" --slurpfile prior "$doc" --rawfile base "$work/$kind.recorded.sql" \
      --rawfile cur "$work/$kind.current.sql" --rawfile delta "$work/$kind.diff" '
      include "sqlreview-remap"; remap_result' "$doc" > "$work/$kind.remap.json" || sr_die 2 "cannot compute the line map"
    jq '.report.walk as $walk | .draft
        | reduce $walk[] as $w (.;
            if $w.kind == "assumptions" or $w.kind == "limitations" then
              .[$w.kind] |= map(if .id == $w.id then .location = null else . end)
            elif $w.kind == "criteria_status" then
              .criteria_status |= map(if .criterion == $w.id then .location = null else . end)
            else . end)' "$work/$kind.remap.json" > "$work/$kind.relocated.json" || sr_die 2 "cannot apply the line map"
    jq --slurpfile remap "$work/$kind.remap.json" --arg at "$at" --arg who "$who" --arg sha "$new_sha" --arg body "$new_body" --arg head "$head" \
      --arg oldver "$old_ver" --arg newver "$new_ver" --arg norm "$rec" '
      def nul: if . == "" then null else . end;
      .layout_rebinds = ((.layout_rebinds // []) + [{
        at: $at, confirmed_by: $who, revision: .revision,
        from: {sql_sha256, sql_body_sha256: (.sql_body_sha256 // null), sql_normalised_sha256: $norm, git_commit,
               library_version: ($oldver | nul)},
        to: {sql_sha256: $sha, sql_body_sha256: ($body | nul), sql_normalised_sha256: $norm, git_commit: $head,
             library_version: ($newver | nul)},
        locations: {relocated: ($remap[0].report.remapped | length),
                    dropped: [$remap[0].report.walk[] | select(.kind != "logic") | "\(.kind):\(.id)"],
                    logic_unplaced: [$remap[0].report.walk[] | select(.kind == "logic") | .id]}}])
      | .sql_sha256 = $sha | .sql_body_sha256 = ($body | nul) | .git_commit = $head | .git_dirty = false
      | .fingerprint_library_version = ($newver | nul)' "$work/$kind.relocated.json" > "$work/$kind.rebound.json" || sr_die 2 "cannot build the re-bound $kind record"
    cmd_check "$work/$kind.rebound.json" >/dev/null || sr_die 4 "the re-bound $kind record is invalid"
    staged="$staged $kind"
    count=$((count + 1))
  done
  if [ "$count" = 0 ]; then printf 'nothing to rebind\n'; return 0; fi
  sr_source_clean || exit 2
  [ "$(git -C "$SR_ROOT" rev-parse --verify HEAD)" = "$head" ] || sr_die 2 "source commit changed during the re-bind"
  for kind in $staged; do
    dest="$SR_REVIEWS/$slug/$kind.json"
    sr_no_symlinks "$dest" || exit 2
    note="$(mktemp "$SR_REVIEWS/$slug/.$kind.rebind.XXXXXX")" || sr_die 2 "mktemp failed"
    cp "$work/$kind.rebound.json" "$note" && mv "$note" "$dest" || { rm -f "$note"; sr_die 2 "cannot write the re-bound $kind record"; }
    printf 'rebound\t%s\t%s\t%s\n' "$slug" "$kind" "$(jq -r '.layout_rebinds[-1] | "\(.from.sql_sha256) -> \(.to.sql_sha256)"' "$dest")"
    cmd_render "$slug" "$kind" >/dev/null || printf 'warning: could not re-render %s.md\n' "$kind" >&2
  done
  printf 'note: every confirmation is unchanged. Line ranges the diff could prove moved to the new layout; an item whose range it could not prove lost its location (the next carry asks about it), and logic steps listed as logic_unplaced keep the previous layout'"'"'s lines. Re-locate both in the next /data-request:analyse --update.\n'
)

# ---------------------------------------------------------------------------------------------
# EXIT cleanup for cmd_materialize: the private workspace from sr_source_workspace and, when the
# rename did not happen, the staged output sibling. Neither path comes from the caller.
sr_materialize_cleanup() {
  if [ -n "$staged" ]; then rm -f -- "$staged"; fi
  if [ -n "$work" ]; then rm -rf -- "$work"; fi
}

cmd_materialize() (
  [ $# -eq 4 ] || usage
  sr_need_jq
  sr_require_root
  local slug="$1" kind="$2" revision="$3" output parent doc current work staged=""
  sr_safe_slug "$slug"
  case "$kind" in scope|review) ;; *) usage ;; esac
  case "$revision" in ""|*[!0-9]*|0|0*) sr_die 2 "revision must be a positive integer" ;; esac
  case "$4" in /*) output="$(sr_normpath "$4")" ;; *) sr_die 2 "output must be absolute and outside the git tree" ;; esac
  sr_source_context || exit 2
  # Resolve the output directory to its physical path: the usual scratch locations are reached
  # through symlinks (macOS /tmp and /var/folders), and a linked directory could otherwise point
  # into the repository past a textual check. The file itself must not be a symlink.
  parent="$(cd "$(dirname "$output")" 2>/dev/null && pwd -P)" || sr_die 2 "output directory does not exist"
  output="${parent%/}/$(basename "$output")"
  [ ! -L "$output" ] || sr_die 2 "symlink path refused (rule: no symbolic link in a path)"
  sr_no_symlinks "$output" || exit 2
  case "$output" in "$SR_SOURCE_TOP"|"$SR_SOURCE_TOP"/*) sr_die 2 "output must be outside the git tree" ;; esac
  [ ! -e "$output" ] || [ -f "$output" ] || sr_die 2 "output is not a regular file"
  current="$SR_REVIEWS/$slug/$kind.json"
  sr_no_symlinks "$current" || exit 2
  # A history entry holds the revision's source binding, including a current revision move archived.
  doc="$SR_REVIEWS/$slug/history/$kind/$revision.json"
  sr_no_symlinks "$doc" || exit 2
  if [ ! -e "$doc" ] && [ -f "$current" ] && [ "$(jq -r '.revision' "$current")" = "$revision" ]; then doc="$current"; fi
  sr_no_symlinks "$doc" || exit 2
  [ -f "$doc" ] || sr_die 6 "recorded $kind revision $revision unavailable"
  cmd_check "$doc" >/dev/null || sr_die 4 "invalid recorded $kind revision"
  # A history entry keeps the slug it was recorded under (a later move renames only the directory).
  jq -e --arg slug "$slug" --arg kind "$kind" --argjson revision "$revision" --arg current "$current" --arg doc "$doc" \
    '(.slug == $slug or $doc != $current) and .kind == $kind and .revision == $revision' "$doc" >/dev/null || sr_die 4 "recorded revision identity differs"
  work="$(sr_source_workspace)" || exit 2
  trap sr_materialize_cleanup EXIT
  trap 'exit 2' HUP INT TERM
  cp "$doc" "$work/document.json" || exit 2
  sr_source_auth "$work/document.json" "$work/recorded.sql" || exit $?
  # Never truncate an existing output inode: an external hard link may share
  # that inode with an in-repository file. Stage a fresh sibling and rename it.
  umask 077
  staged="$(mktemp "$(dirname "$output")/.sqlreview-materialize.XXXXXX")" || sr_die 2 "cannot stage authenticated output"
  cp "$work/recorded.sql" "$staged" || sr_die 2 "cannot copy authenticated SQL to output"
  sr_no_symlinks "$output" || exit 2
  [ ! -e "$output" ] || [ -f "$output" ] || sr_die 2 "output is not a regular file"
  mv "$staged" "$output" || sr_die 2 "cannot publish authenticated output"
  staged=""
  # Mark the output so notes and intake accept it outside the project, but only when the record's own
  # path passes the full policy: a record bound to pipeline SQL or data/ must not launder it through here.
  # The record's sql_path is a document value, so a refusal prints nothing.
  if ( sr_safe_sql "$(jq -r '.sql_path // ""' "$doc")" ) >/dev/null 2>&1; then
    sr_write_render_marker "$output" || sr_die 2 "cannot mark authenticated output"
  fi
)

# Remove a draft only at its canonical path, after the same slug and symlink checks as publish,
# so callers never pass a constructed path to rm. A draft that may hold unpublished work stays
# (exit 4) unless --unpublished: a scope, review or lifts draft whose revision is newer than the published
# record (or with no published record, or no readable revision), or at the published revision with other
# content (publish refuses it, so its edits are not published; header_revisions is helper-owned and does
# not count), and a questions draft that differs from questions.json. A failed publish in a command
# chain therefore cannot lose the draft.
cmd_discard_draft() (
  local unpublished=false
  if [ "${1:-}" = --unpublished ]; then unpublished=true; shift; fi
  [ $# -eq 2 ] || usage
  sr_need_jq
  sr_require_root
  local slug="$1" kind="$2" draft published
  sr_safe_slug "$slug"
  case "$kind" in scope|review|lifts|questions) ;; *) usage ;; esac
  draft="$SR_REVIEWS/$slug/$kind.draft.json"
  published="$SR_REVIEWS/$slug/$kind.json"
  sr_no_symlinks "$draft" || exit 2
  [ -e "$draft" ] || exit 0
  [ -f "$draft" ] || sr_die 2 "draft is not a regular file"
  if [ "$unpublished" = false ]; then
    sr_no_symlinks "$published" || exit 2
    if [ "$kind" = questions ]; then
      { [ -f "$published" ] && jq -e -n --slurpfile d "$draft" --slurpfile p "$published" \
          '($d | length) == 1 and $d == $p' >/dev/null 2>&1; } ||
        sr_die 4 "discard-draft refused: the questions draft differs from questions.json or none is published; publish-questions first, or pass --unpublished to discard it"
    else
      { [ -f "$published" ] && jq -e -n --slurpfile d "$draft" --slurpfile p "$published" '
          ($d | length) == 1 and ($p | length) == 1
          and ($d[0].revision | type) == "number" and ($p[0].revision | type) == "number"
          and ($d[0].revision < $p[0].revision
               or ($d[0].revision == $p[0].revision
                   and ($d[0] | del(.header_revisions)) == ($p[0] | del(.header_revisions))))' >/dev/null 2>&1; } ||
        sr_die 4 "discard-draft refused: the draft revision is newer than the published $kind, or has other content at the same revision, or none is published, or the draft has no readable revision; publish it first, or pass --unpublished to discard it"
    fi
  fi
  rm -f -- "$draft" || sr_die 2 "cannot remove draft"
  printf 'discarded\t%s\n' "${draft#"$SR_ROOT"/}"
)

cmd_snapshot() (
  [ $# -eq 2 ] || usage
  sr_need_jq
  sr_require_root
  local slug="$1" rel doc work binding original head
  rel="$(sr_relpath "$2")" || exit $?
  sr_safe_slug "$slug"
  [ "$slug" = "$(sr_slug "$rel")" ] || sr_die 2 "slug/path mismatch"
  doc="$SR_REVIEWS/$slug/review.json"
  sr_no_symlinks "$doc" || exit 2
  cmd_check "$doc" >/dev/null || sr_die 4 "write a validated review before snapshot verification"
  [ "$(jq -r .sql_path "$doc")" = "$rel" ] || sr_die 2 "review/path mismatch"
  sr_source_clean || exit 2
  umask 077
  work="$(sr_private_tmpdir sqlreview-verify)" || sr_die 2 "mktemp failed"
  trap 'rm -rf "$work"' EXIT
  trap 'exit 2' HUP INT TERM
  original="$(sr_sha256 "$doc")"
  cp "$doc" "$work/review.json" || sr_die 2 "cannot stage review verification"
  sr_source_auth "$work/review.json" "$work/recorded.sql" || exit $?
  sr_source_show HEAD "$rel" "$work/current.sql" || exit 2
  head="$SR_SOURCE_COMMIT"
  sr_binding "$work/review.json" "$work/current.sql" "$work/recorded.sql"; binding=$?
  sr_no_symlinks "$doc" || exit 2
  [ "$(sr_sha256 "$doc")" = "$original" ] || sr_die 2 "published document changed during verification"
  sr_source_clean || exit 2
  [ "$(git -C "$SR_ROOT" rev-parse --verify HEAD)" = "$head" ] || sr_die 2 "source commit changed during verification"
  case "$binding" in
    0|10) ;;
    *) sr_die 2 "SQL changed since fingerprint; reassess before snapshot verification" ;;
  esac
  # A review verified at the moved path is the reassessment that move asked for. A review
  # not yet re-fingerprinted fails authentication above, so it never reaches this point.
  sr_no_symlinks "$SR_REVIEWS/$slug/rebind-required" || exit 2
  (
    cd "$SR_REVIEWS/$slug" || exit 2
    rm -f -- rebind-required
  ) || sr_die 2 "cannot clear rebind marker"
  printf 'verified\t%s\t%s\n' "$slug" "$(jq -r .sql_sha256 "$doc")"
)

# ---------------------------------------------------------------------------------------------
# The move marker, rebind-required, records how the SQL bytes compared when `move` ran.
#   sql-identical  the new file held every recorded sql_sha256: delta, impact, remap and carryforward
#                  still compare, and read the archived pre-move binding from git (history/, #505)
#   anything else  (sql-changed, or the empty marker of an older helper) the review needs reassessment
#                  before any comparison. A symlinked marker also blocks: it is never read.
_rebind_blocks() { # <slug> -> 0 when the marker forces reassessment
  local m="$SR_REVIEWS/$1/rebind-required" line=""
  [ -e "$m" ] || [ -L "$m" ] || return 1
  [ -f "$m" ] && [ ! -L "$m" ] || return 0
  IFS= read -r line < "$m" || true
  [ "$line" != sql-identical ]
}

# ---------------------------------------------------------------------------------------------
# Shared by delta and impact: sets SR_BASE, SR_CUR, SR_SQL_PATH; returns 0 unchanged, 10 changed.
_delta_prepare() {
  local slug="$1" kind="${2:-}" doc
  sr_need_jq
  sr_require_root
  sr_safe_slug "$slug"
  [ -d "$SR_REVIEWS/$slug" ] || sr_die 2 "no review directory for slug '$slug'"
  if [ -n "$kind" ]; then
    case "$kind" in scope|review) ;; *) usage ;; esac
    doc="$SR_REVIEWS/$slug/$kind.json"
    sr_no_symlinks "$doc" || exit 2
    [ -f "$doc" ] || sr_die 6 "no published $kind source evidence"
  else
    doc="$(sr_doc_for "$slug")" || sr_die 2 "reviews/$slug/ has no review.json or scope.json"
  fi
  cmd_check "$doc" >/dev/null || sr_die 4 "invalid document"
  local bound
  IFS="$SR_TAB" read -r SR_SQL_PATH bound <<EOF
$(jq -r '[(.sql_path // ""), (if .kind == "scope" and .sql_sha256 == null then "unbound" else "bound" end)] | join("\t")' "$doc" 2>/dev/null)
EOF
  sr_safe_sql "$SR_SQL_PATH"
  # A scope framed before the SQL existed has no recorded SQL to compare with: name the bind step.
  # The message names the step, not the path: the path is a document value (no-echo), and the scope has it.
  [ "$bound" = bound ] ||
    sr_die 6 "scope $slug has no SQL binding: run /data-request:bootstrap with the reviewed SQL path once the SQL exists to bind it"
  SR_BASE="$work/base.sql"
  SR_CUR="$SR_ROOT/$SR_SQL_PATH"
  [ -f "$SR_CUR" ] || sr_die 2 "the reviewed SQL no longer exists: $SR_SQL_PATH (moved? see: sqlreview.sh move)"
  local bdoc binding
  bdoc="$(sr_binding_doc "$SR_REVIEWS/$1" "$(jq -r .kind "$doc" 2>/dev/null)" "$doc")" || exit 2
  # After a byte-identical move the current revision is read from its archived pre-move binding. It still
  # names the old path, so the record needs a new revision at the new path (SR_MOVED, see cmd_delta).
  SR_MOVED=false
  [ "$bdoc" = "$doc" ] || [ "$(jq -r '.sql_path // ""' "$bdoc" 2>/dev/null)" = "$SR_SQL_PATH" ] || SR_MOVED=true
  sr_source_auth "$bdoc" "$SR_BASE" || exit $?
  sr_binding "$doc" "$SR_CUR" "$SR_BASE"; binding=$?
  [ "$binding" = 10 ] && { printf 'header-only revision; SQL body unchanged\n'; return 0; }
  [ "$binding" = 0 ] && return 0
  return 10
}

cmd_delta() (
  [ $# -eq 1 ] || [ $# -eq 2 ] || usage
  local rc work
  case "${2:-}" in ""|scope|review) ;; *) usage ;; esac
  sr_require_root
  sr_safe_slug "$1"
  if _rebind_blocks "$1"; then
    printf 'SQL path moved; binding requires reassessment before comparison\n'; return 10
  fi
  work="$(sr_source_workspace)" || exit 2
  trap 'rm -rf "$work"' EXIT
  trap 'exit 2' HUP INT TERM
  _delta_prepare "$@"; rc=$?
  printf 'baseline_sha256=%s current_sha256=%s sql_path=%s\n' "$(sr_sha256 "$SR_BASE")" "$(sr_sha256 "$SR_CUR")" "$SR_SQL_PATH"
  if [ "$rc" -eq 0 ] && cmp -s "$SR_BASE" "$SR_CUR"; then
    printf 'unchanged since the reviewed source\n'
  else
    local diff_rc
    diff -u -L "reviewed ($1 recorded source)" -L "current ($SR_SQL_PATH)" "$SR_BASE" "$SR_CUR"; diff_rc=$?
    [ "$diff_rc" -le 1 ] || sr_die 2 "cannot diff the reviewed source against current SQL"
  fi
  # Exit 10, not 0: republishing the moved record as it is would fail, because its commit has no SQL at the new path.
  if [ "$SR_MOVED" = true ]; then
    printf 'SQL path moved with identical bytes. Publish a new revision at the new path. carryforward carries unchanged items.\n'
    return 10
  fi
  return "$rc"
)

cmd_impact() (
  [ $# -eq 1 ] || usage
  local rc changed idents ident work diff_rc
  sr_require_root
  sr_safe_slug "$1"
  if _rebind_blocks "$1"; then
    printf 'SQL path moved; binding requires reassessment before comparison\n'; return 10
  fi
  work="$(sr_source_workspace)" || exit 2
  trap 'rm -rf "$work"' EXIT
  trap 'exit 2' HUP INT TERM
  _delta_prepare "$1"; rc=$?
  if [ "$rc" -eq 0 ]; then
    if cmp -s "$SR_BASE" "$SR_CUR"; then
      printf 'no change since the reviewed snapshot; nothing to trace\n'
    else
      printf 'no SQL body change since the reviewed snapshot; nothing to trace\n'
    fi
    return 0
  fi
  printf '# impact hints — HEURISTIC. Identifiers that appear in the changed lines, traced to unchanged lines\n'
  printf '# that mention them. This suggests where to look; it does not prove anything unaffected. Every\n'
  printf '# assumption and limitation is reassessed on an update regardless of this list.\n'
  diff -u "$SR_BASE" "$SR_CUR" > "$work/diff"; diff_rc=$?
  [ "$diff_rc" -le 1 ] || sr_die 2 "cannot diff the reviewed source against current SQL"
  # Line numbers (in the current file) that belong to the diff hunks.
  changed="$(awk '
    /^@@/ { split($3, p, ","); n = substr(p[1], 2) + 0; next }
    /^\+\+\+/ || /^---/ { next }
    /^\+/ { print n; n++; next }
    /^-/ { next }
    { n++ }' "$work/diff")"
  # Identifiers on added/removed lines, minus SQL keywords and common functions.
  idents="$(awk '/^[+-]/ && !/^(\+\+\+|---)/' "$work/diff" | sed 's/^[+-]//' \
    | tr -c 'A-Za-z0-9_\n' '\n' | grep -E '^[A-Za-z_][A-Za-z0-9_]*$' | sort -u \
    | grep -Eivx 'select|from|where|join|left|right|inner|outer|full|cross|on|as|with|group|by|order|having|limit|offset|and|or|not|null|is|in|exists|between|like|case|when|then|else|end|union|all|distinct|count|sum|min|max|avg|coalesce|cast|over|partition|asc|desc|true|false|into|insert|update|delete|set|values|create|table|view|temp|temporary|if|top|using|natural|except|intersect|fetch|first|next|rows|only|int|integer|varchar|text|date|timestamp|numeric|decimal|boolean' || true)"
  for ident in $idents; do
    grep -n -w -- "$ident" "$SR_CUR" | while IFS= read -r hit; do
      local n="${hit%%:*}" text="${hit#*:}"
      printf '%s\n' "$changed" | grep -qx "$n" && continue
      printf '%s\tline %s\t%s\n' "$ident" "$n" "$text"
    done
  done
  return 0
)

# ---------------------------------------------------------------------------------------------
# Which review-draft items restate a confirmed item of the current scope revision (same list, same
# text and rationale). Analyse offers each list as one bulk confirmation (#346); the basis says why.
# carry_over: the SQL under the item did not change since scope publish
#   sql-unchanged       the whole SQL is unchanged (SHA)
#   sql-body-unchanged  only the leading comment header changed, e.g. the scope copied into the SQL
#                       header (#366, sr_body_start); the rest of the file is byte-identical
#   lines-unchanged     the draft item's location lines are unchanged
# carry_over_intent: the SQL changed (or did not exist) under an unchanged scope statement (#366)
#   scope-before-sql    the scope was confirmed before the SQL existed (sql_sha256 null, no baseline)
#   intent-unchanged    the SQL changed, but the scope item has no location: it states intent
# Every other matching item is walked, as is every new or reworded item.
# Validate one sidecar-shaped file and print its import JSON (empty on failure). DRAFT (true or false)
# relaxes only the rule that confirmed criteria need fingerprints: the interview fingerprints at its end.
sr_intake_eval() {
  jq -se 'if length == 1 then .[0] else error("expected one intake object") end' "$1" 2>/dev/null |
    jq -L "$SR_SCRIPT_DIR" --arg source "$1" --argjson revision "$2" --argjson draft "$3" \
      -f "$SR_SCRIPT_DIR/sqlreview-intake.jq" 2>/dev/null
}

cmd_intake() {
  [ $# -eq 2 ] || [ $# -eq 3 ] || usage
  sr_need_jq
  case "$2" in ''|*[!0-9]*|0) sr_die 1 "revision must be an integer >= 1" ;; esac
  # The staged interview draft is read back under the draft rules and is never imported into a scope.
  local out draft=false
  case "$1" in answers.intake.draft.json|*/answers.intake.draft.json) draft=true ;; esac
  [ $# -eq 2 ] || [ "$draft" = false ] || sr_die 4 "cannot merge intake: a staged interview draft is not the sidecar"
  if [ ! -e "$1" ]; then
    # A legacy no-op. With DRAFT it prints the draft as it is, the same output that the merge gives
    # when the sidecar adds nothing. It must not print nothing: the documented pattern writes the output
    # to a temporary file and moves that file over the draft, so an empty output would empty the draft.
    # The draft is the caller's own file, so printing it echoes no document value. A draft that cannot be
    # read exits 4 with a fixed line and no output, so the move does not happen.
    if [ $# -eq 3 ]; then
      [ -f "$3" ] && [ ! -L "$3" ] || sr_die 4 "cannot merge intake: the draft is not a regular file"
      cat -- "$3" 2>/dev/null || sr_die 4 "cannot merge intake: the draft cannot be read"
      return 0
    fi
    printf '%s\n' '{"present":false,"assumptions":[],"analyst_questions":[]}'
    return 0
  fi
  [ -f "$1" ] || sr_die 4 "intake must be a regular JSON file"
  out="$(sr_intake_eval "$1" "$2" "$draft")" || sr_die 4 "invalid analyst intake; run validate-answers and correct the sidecar"
  [ -n "$out" ] || sr_die 4 "invalid analyst intake; expected one JSON object"
  if [ $# -eq 3 ]; then
    # Name the first draft field that blocks the merge, and its rule. The lines are fixed text: no value.
    local why
    why="$(printf '%s\n' "$out" | jq -r --slurpfile drafts "$3" --argjson revision "$2" '
      . as $intake | $drafts[0] as $d |
      if ($drafts | length) != 1 or ($d | type) != "object" then "(draft): must be one JSON object"
      elif $d.kind != "scope" then "kind: must be scope"
      elif $d.revision != $revision then "revision: must equal the REVISION argument"
      elif ($d.assumptions | type) != "array" then "assumptions: must be an array"
      elif ($d.open_questions | type) != "array" then "open_questions: must be an array (use [] when there are none)"
      elif ($d.approval_number != null and $d.approval_number != $intake.approval_number)
      then "approval_number: must be null or match the intake sidecar"
      elif ($d.assumptions | any(.[]; .upstream?.source? == "analyst-intake" and
             .upstream.approval_number != $intake.approval_number))
      then "assumptions[].upstream.approval_number: an analyst-intake item must match the intake sidecar"
      elif ($d | has("intake_questions") and (.intake_questions | type != "array" or
             (all(.[]; type == "string" and startswith("Analyst question: ")) | not)))
      then "intake_questions: must be an array of \"Analyst question: \" strings"
      elif ($d.assumptions | map(.id?) | length != (unique | length)) then "assumptions[].id: must be unique"
      else empty end' 2>/dev/null)" || sr_die 4 "cannot merge intake: the draft is not readable JSON"
    [ -z "$why" ] || sr_die 4 "cannot merge intake: draft field $why"
    printf '%s\n' "$out" | jq --slurpfile drafts "$3" --argjson revision "$2" '
      . as $intake | $drafts[0] as $d |
      reduce $intake.assumptions[] as $item ($d;
        [.assumptions[] | select(.id == $item.id)] as $matches |
        if ($matches | length) == 0 then .assumptions += [$item]
        elif ($matches[0] | {text, rationale, location, confirmed_by, confirmed_at, upstream, decided}) ==
             ($item | {text, rationale, location, confirmed_by, confirmed_at, upstream, decided}) then .
        else error("collision") end)
      # Only replace questions owned by the previous sidecar import. Independently
      # raised research gaps also use the prefix and must not disappear on refresh.
      | ($d.open_questions - ($d.intake_questions // [])) as $manual
      | .open_questions = ($manual + $intake.analyst_questions | unique)
      | .intake_questions = ($intake.analyst_questions - $manual | unique)
    ' 2>/dev/null || sr_die 4 "cannot merge intake: draft field assumptions[].id: an A-intake item collides with or changes an analyst answer; ask the analyst"
  else
    printf '%s\n' "$out"
  fi
}

# The interview's resume point. The draft is a sidecar-shaped file that `intake` reads back with the draft rules.
# A document that fails them never replaces the last good draft, and no diagnostic carries a value.
# A subshell, like the other commands that trap EXIT: the trap then runs while `tmp` is still set.
cmd_intake_draft() (
  [ $# -eq 1 ] || usage
  sr_need_jq
  [ "$1" = answers.intake.draft.json ] || sr_die 2 "the draft file name must be answers.intake.draft.json in the current directory"
  sr_no_symlinks "$1" || exit 2
  # mv would move the new file into a directory of that name and still report success.
  [ ! -e "$1" ] || [ -f "$1" ] || sr_die 2 "the draft file name is taken by something that is not a regular file"
  local tmp counts checked
  tmp="$(mktemp "./.answers.intake.draft.XXXXXX")" || sr_die 2 "cannot stage draft"
  trap 'rm -f "$tmp"' EXIT
  trap 'exit 2' HUP INT TERM
  cat > "$tmp" || sr_die 2 "cannot stage draft"
  # Draft rules: schema 1, or schema 2 with confirmed criteria whose fingerprints may still be missing.
  checked="$(sr_intake_eval "$tmp" 1 true)" && [ -n "$checked" ] ||
    sr_die 4 "invalid analyst intake draft; correct the document and stage it again"
  counts="$(jq -r '[(.decisions | length), (.open_questions | length)] | @tsv' "$tmp")" || sr_die 2 "cannot stage draft"
  mv -f "$tmp" "$1" || sr_die 2 "cannot stage draft"
  printf 'staged\t%s\n' "$counts"
)

cmd_now() { [ $# -eq 0 ] || usage; sr_now; }

cmd_carryover() (
  [ $# -eq 2 ] || usage
  sr_need_jq
  sr_require_root
  local slug="$1" draft="$2" scope base sql cur scope_sha cur_sha have_base body_same before_sql work
  sr_safe_slug "$slug"
  [ -f "$draft" ] || sr_die 2 "no such draft: $draft"
  jq -e 'type == "object"' "$draft" >/dev/null 2>&1 || sr_die 4 "invalid JSON: $draft"
  sql="$(jq -r '.sql_path // "" | strings' "$draft")"
  sr_safe_sql "$sql"
  work="$(sr_source_workspace)" || exit 2
  trap 'rm -rf "$work"' EXIT
  trap 'exit 2' HUP INT TERM
  _carry_context "$slug" scope "$sql"
  scope="$CF_PRIOR" base="$CF_BASE" cur="$CF_CUR"
  scope_sha="$CF_PRIOR_SHA" cur_sha="$CF_CUR_SHA" have_base="$CF_HAVE_BASE"
  body_same="$CF_BODY_SAME" before_sql="$CF_PRIOR_ABSENT"
  jq -n --slurpfile scope "$scope" --slurpfile draft "$draft" \
    --rawfile base "$([ "$have_base" = true ] && echo "$base" || echo /dev/null)" \
    --rawfile cur "$([ -n "$cur_sha" ] && echo "$cur" || echo /dev/null)" \
    --argjson have_base "$have_base" --arg scope_sha "$scope_sha" --arg cur_sha "$cur_sha" \
    --argjson body_same "$body_same" --argjson before_sql "$before_sql" '
    ($scope[0] // {revision: null, assumptions: [], limitations: []}) as $s | ($draft[0]) as $d
    | ($scope_sha != "" and $cur_sha != "" and $scope_sha == $cur_sha) as $unchanged
    | ($unchanged or $body_same) as $body
    | ($base | split("\n")) as $b | ($cur | split("\n")) as $c
    | def lines_same($l): $have_base and $cur_sha != "" and ($l | type) == "array" and ($l | length) == 2 and
        ($l | all(type == "number" and . >= 1)) and $l[0] <= $l[1] and $l[1] <= ($b | length) and $l[1] <= ($c | length) and $b[$l[0] - 1:$l[1]] == $c[$l[0] - 1:$l[1]];
    [ ("assumptions", "limitations") as $k | ($d[$k] // [])[] | select(type == "object") | . as $i
      | ([$s[$k][] | select(.text == $i.text and .rationale == $i.rationale and .decided == $i.decided)][0]) as $m
      | {kind: $k, id: $i.id, text: $i.text, rationale: $i.rationale, location: $i.location}
        + (if $i | has("decided") then {decided: $i.decided} else {} end)
        + if $m == null then {basis: null, why: "new, or text/rationale/decided provenance differs from the scope"}
          # An intake item the scope marked "not implemented by this SQL" is never carried as confirmed.
          elif $m.sql_status == "not-implemented" then {scope_id: $m.id, basis: null, not_implemented: true,
            why: "the scope marks \($m.id) not implemented by this SQL: confirm how the review records it"}
          elif $unchanged then {scope_id: $m.id, basis: "sql-unchanged"}
          elif $body then {scope_id: $m.id, basis: "sql-body-unchanged"}
          elif lines_same(($i.location | objects | .lines) // null) then {scope_id: $m.id, basis: "lines-unchanged"}
          elif $before_sql then {scope_id: $m.id, basis: "scope-before-sql"}
          elif $m.location == null then {scope_id: $m.id, basis: "intent-unchanged"}
          else {scope_id: $m.id, basis: null, why: "SQL changed since scope publish, scope item \($m.id) has a location, and the lines at the draft location differ between the scope baseline and the current SQL"} end
    ] as $rows
    | {scope_revision: $s.revision, sql_unchanged: $unchanged, sql_body_unchanged: $body,
       scope_before_sql: $before_sql,
       carry_over: [$rows[] | select(.basis == "sql-unchanged" or .basis == "sql-body-unchanged" or .basis == "lines-unchanged")],
       carry_over_intent: [$rows[] | select(.basis == "scope-before-sql" or .basis == "intent-unchanged")],
       not_implemented: [$rows[] | select(.not_implemented) | {kind, id, scope_id}],
       walk: [$rows[] | select(.basis == null) | {kind, id, why}
              + (if has("decided") then {decided} else {} end)]}' 2>/dev/null ||
    # jq error text can quote a draft value (no-echo), so only a fixed line is printed.
    sr_die 4 "carryover failed to run: check the draft with sqlreview.sh check"
)

# ---------------------------------------------------------------------------------------------
# Evidence for carrying scope/review confirmations forward (#348), shared by publish and
# carryforward. The previous published <kind>.json is the prior revision; its SQL is read from
# git at the recorded commit and authenticated against the full recorded SHA before any comparison.
# Sets CF_KIND, CF_PRIOR, CF_BASE, CF_CUR (a path or /dev/null), CF_HAVE_BASE, CF_HAVE_CUR, CF_PRIOR_SHA,
# CF_CUR_SHA and CF_BODY_SAME (baseline and current SQL differ at most in the leading comment header, #366).
# CF_DELTA is the zero-context diff of baseline and current SQL (or /dev/null with CF_HAVE_DELTA false): the
# carry rules re-locate each range with it, as remap does. With CF_SOFT_REPROOF=true (carryforward only) a
# recorded SQL that git cannot supply or that fails its SHA check sets CF_REPROOF_FAILED instead of exiting:
# every item is then touched and walked. publish never sets it, so a carried claim is still refused (#505).
# CF_FROM (set by the caller, #586) names a predecessor slug under another version directory: the first revision of
# the new slug then carries from that slug's published record, compared as a whole script (sqlreview-carry.jq).
_carry_context() { # <slug> <scope|review> <sql_path>
  local d="$SR_REVIEWS/${CF_FROM:-$1}" auth rec
  CF_CROSS=false CF_NORM_SAME=false
  if [ -n "${CF_FROM:-}" ]; then
    sr_safe_slug "$CF_FROM"
    [ "$CF_FROM" != "$1" ] || sr_die 4 "the predecessor must be another slug"
    sr_no_symlinks "$SR_REVIEWS/$1/$2.json" || exit 2
    [ ! -e "$SR_REVIEWS/$1/$2.json" ] || sr_die 4 "a cross-directory carry applies to the first revision of a slug; $1 already has a $2.json"
    sr_no_symlinks "$d/$2.json" || exit 2
    [ -f "$d/$2.json" ] || sr_die 4 "no published $2 for the predecessor slug"
    CF_CROSS=true
  fi
  CF_KIND="$2" CF_PRIOR=/dev/null CF_BASE=/dev/null CF_CUR=/dev/null CF_DELTA=/dev/null
  CF_HAVE_BASE=false CF_HAVE_CUR=false CF_HAVE_DELTA=false CF_REPROOF_FAILED=false CF_PRIOR_SHA="" CF_CUR_SHA=""
  CF_BODY_SAME=false CF_PRIOR_ABSENT=false CF_CUR_ABSENT=false CF_CRITERIA=null
  [ "$2" != scope ] || _carry_criteria
  sr_no_symlinks "$d/$2.json" || exit 2
  if [ -f "$d/$2.json" ]; then
    cmd_check "$d/$2.json" >/dev/null || sr_die 4 "existing $2.json is invalid; see sqlreview.sh check"
    CF_PRIOR="$d/$2.json"
    CF_PRIOR_SHA="$(jq -r '.sql_sha256 // "" | strings' "$CF_PRIOR")"
    if [ "$2" = scope ] && [ -z "$CF_PRIOR_SHA" ]; then
      CF_PRIOR_ABSENT=true
    else
      CF_BASE="$work/carry-base.sql"
      sr_source_auth "$(sr_binding_doc "$d" "$2" "$CF_PRIOR")" "$CF_BASE"; auth=$?
      if [ "$auth" = 6 ] && [ "${CF_SOFT_REPROOF:-false}" = true ]; then
        CF_REPROOF_FAILED=true CF_BASE=/dev/null
      elif [ "$auth" != 0 ]; then exit "$auth"
      else CF_HAVE_BASE=true; fi
    fi
  fi
  # Current SQL is the working file. publish has already refused uncommitted changes.
  if [ -f "$SR_ROOT/$3" ]; then
    CF_CUR="$SR_ROOT/$3"; CF_HAVE_CUR=true
    CF_CUR_SHA="$(sr_sha256 "$CF_CUR")" || exit 2
  else CF_CUR_ABSENT=true; fi
  if [ "$CF_HAVE_BASE" = true ] && [ "$CF_HAVE_CUR" = true ]; then
    if sr_body_same "$CF_BASE" "$CF_CUR"; then CF_BODY_SAME=true; fi
    local diff_rc
    CF_DELTA="$work/carry-delta"
    LC_ALL=C diff -U 0 "$CF_BASE" "$CF_CUR" > "$CF_DELTA"; diff_rc=$?
    [ "$diff_rc" -le 1 ] || sr_die 2 "cannot diff the recorded SQL against the current SQL"
    CF_HAVE_DELTA=true
    # Whole-script comparison at the normalised level (#586). The predecessor's recorded value must be what the
    # library gives for its authenticated SQL, and the current SQL must give the same. Absent counts as different.
    if [ "$CF_CROSS" = true ]; then
      rec="$(jq -r '.sql_normalised_sha256 // "" | strings' "$CF_PRIOR")"
      if [ -n "$rec" ] && sr_normalised "$CF_BASE" && [ "$SR_NORM_SHA" = "$rec" ] &&
         sr_normalised "$CF_CUR" && [ "$SR_NORM_SHA" = "$rec" ]; then CF_NORM_SAME=true; fi
    fi
  fi
}

# Sets CF_CRITERIA to the live criteria array of the analyst's schema 2 sidecar (answers.intake.json at the git
# top-level), or null when there is none, it is a symlink or it is invalid. The carry then cannot show that a
# criteria_status row is unchanged, so it walks the row.
_carry_criteria() {
  local top sidecar intake
  top="$(git -C "$SR_ROOT" rev-parse --show-toplevel 2>/dev/null)" || top="$SR_ROOT"
  [ -n "$top" ] || top="$SR_ROOT"
  sidecar="$top/answers.intake.json"
  [ -f "$sidecar" ] && [ ! -L "$sidecar" ] || return 0
  intake="$(cmd_intake "$sidecar" 1 2>/dev/null)" || return 0
  CF_CRITERIA="$(printf '%s' "$intake" | jq -c '.criteria // null' 2>/dev/null)" || CF_CRITERIA=null
  [ -n "$CF_CRITERIA" ] || CF_CRITERIA=null
}

# Run a jq filter over a draft with sqlreview-carry.jq included and $ctx bound (see its header).
_carry_jq() { # <draft> <filter> [jq options...]
  local draft="$1" filter="$2"
  shift 2
  jq -r -L "$SR_SCRIPT_DIR" "$@" --slurpfile prior "$CF_PRIOR" --rawfile base "$CF_BASE" --rawfile cur "$CF_CUR" \
    --argjson have_base "$CF_HAVE_BASE" --argjson have_cur "$CF_HAVE_CUR" --arg prior_sha "$CF_PRIOR_SHA" --arg cur_sha "$CF_CUR_SHA" \
    --argjson body_same "$CF_BODY_SAME" --argjson criteria "$CF_CRITERIA" --argjson prior_absent "$CF_PRIOR_ABSENT" --argjson cur_absent "$CF_CUR_ABSENT" --arg cf_kind "$CF_KIND" \
    --rawfile delta "$CF_DELTA" --argjson have_delta "$CF_HAVE_DELTA" --argjson reproof_failed "$CF_REPROOF_FAILED" \
    --argjson cross "$CF_CROSS" --arg from_slug "${CF_FROM:-}" --argjson norm_same "$CF_NORM_SAME" \
    "include \"sqlreview-carry\";
     {kind: \$cf_kind, prior: \$prior[0], base: (if \$have_base then \$base else null end), cur: (if \$have_cur then \$cur else null end),
      prior_sha: (if \$reproof_failed then \"\" else \$prior_sha end), cur_sha: \$cur_sha, prior_absent: \$prior_absent, cur_absent: \$cur_absent,
      body_unchanged: \$body_same, criteria: \$criteria, delta: (if \$have_delta then \$delta else null end),
      reproof_failed: \$reproof_failed, cross: \$cross, from_slug: \$from_slug, norm_same: \$norm_same} as \$ctx | $filter" "$draft"
}

# Which draft items may keep the confirmation of the previous published revision (#348). Read-only.
cmd_carryforward() (
  # carryforward SLUG KIND DRAFT [--from PREDECESSOR_SLUG] (#586): the first revision of a slug in another sql/v<N>/.
  [ $# -eq 3 ] || { [ $# -eq 5 ] && [ "$4" = --from ]; } || usage
  sr_need_jq
  sr_require_root
  local slug="$1" kind="$2" draft="$3" sql work
  CF_FROM=""
  [ $# -lt 5 ] || CF_FROM="$5"
  work="$(sr_source_workspace)" || exit 2
  trap 'rm -rf "$work"' EXIT
  trap 'exit 2' HUP INT TERM
  sr_safe_slug "$slug"
  case "$kind" in scope|review) ;; *) usage ;; esac
  [ -f "$draft" ] || sr_die 2 "no such draft: $draft"
  jq -e 'type == "object"' "$draft" >/dev/null 2>&1 || sr_die 4 "invalid JSON: $draft"
  sql="$(jq -r '.sql_path // "" | strings' "$SR_REVIEWS/$slug/$kind.json" 2>/dev/null)"
  [ -n "$sql" ] || sql="$(jq -r '.sql_path // "" | strings' "$draft")"
  sr_safe_sql "$sql"
  CF_SOFT_REPROOF=true _carry_context "$slug" "$kind" "$sql"
  # first_binding: the previous scope was confirmed before the SQL existed and the SQL now exists. Its intent
  # items carry, so the skill reads the SQL against each one. clear: carried_* fields a walked row must drop.
  _carry_jq "$draft" '. as $d | carry_rows($ctx) as $rows
    | def cleared($r): ($d | carry_clear($r)) as $c | if ($c | length) > 0 then {clear: $c} else {} end;
    {document: $document, prior_revision: ($ctx.prior.revision // null),
       revision: (if $ctx.prior == null or $ctx.cross then 1 else $ctx.prior.revision + 1 end),
       cross_directory: $ctx.cross, from_slug: (if $ctx.cross then $ctx.from_slug else null end),
       sql_normalised_unchanged: $ctx.norm_same,
       sql_unchanged: ($ctx.prior_sha != "" and $ctx.prior_sha == $ctx.cur_sha),
       sql_body_unchanged: (($ctx.prior_sha != "" and $ctx.prior_sha == $ctx.cur_sha) or $ctx.body_unchanged),
       first_binding: ($ctx.prior != null and $ctx.prior_absent and $ctx.cur_sha != ""),
       reproof_failed: $ctx.reproof_failed,
       carry: [$rows[] | select(.basis != null) | {kind, id, basis, set}],
       bulk: [$rows[] | select(.basis == null and .bulk) | . as $r | {kind, id, text, rationale, location, why} + cleared(.)
         + (if ([($d[$r.kind] // []) | if type == "array" then .[] else empty end
                 | select(type == "object" and .id == $r.id)][0].sql_status?) == "not-implemented"
            then {not_implemented: true} else {} end)],
       walk: [$rows[] | select(.basis == null and (.bulk | not)) | {kind, id, why} + cleared(.)],
       # The decided re-walk rule: every item the change does not touch goes into ONE carry question. A carry row
       # keeps its set fields on "carry all"; a bulk row (basis null) gets a fresh confirmation from that answer.
       # "Carry all" keeps a not-implemented mark, so the question must show it beside the item.
       carry_question: [$rows[] | select(.basis != null or .bulk)
         | . as $r | ([($d[$r.kind] // []) | if type == "array" then .[] else empty end
                      | select(type == "object" and (if $r.kind == "criteria_status" then .criterion else .id end) == $r.id)][0]) as $i
         | {kind, id, basis, lines: ($i.location.lines? // null)}
           + (if $r.kind != "criteria_status" and $i.sql_status? == "not-implemented" then {not_implemented: true} else {} end)]}' --arg document "$kind" || exit $?
  # Exit 6 keeps the contract that unproved evidence is unavailable. The JSON above still lists every item
  # in walk, because a failed re-proof touches every item.
  [ "$CF_REPROOF_FAILED" = false ] || return 6
)

# The carry questions list many items. A dialog cannot show each item's stored text and rationale, so this
# writes them, verbatim, to reviews/SLUG/carry-list.md. The question then shows the count, ids, bases and
# lines, and points to the file. Read-only for records: it reads what carryover or carryforward reads.
cmd_carry_list() (
  [ $# -eq 3 ] || { [ $# -eq 5 ] && [ "$4" = --from ]; } || usage
  sr_need_jq
  sr_require_root
  local slug="$1" mode="$2" draft="$3" kind rows dest tmp
  sr_safe_slug "$slug"
  [ -f "$draft" ] || sr_die 2 "no such draft: $draft"
  jq -e 'type == "object"' "$draft" >/dev/null 2>&1 || sr_die 4 "invalid JSON: $draft"
  case "$mode" in
    carryover) rows="$(cmd_carryover "$slug" "$draft")" || exit $? ;;
    carryforward)
      kind="$(jq -r '.kind // ""' "$draft")"
      case "$kind" in scope|review) ;; *) sr_die 4 "carry-list carryforward needs a scope or review draft" ;; esac
      rows="$(cmd_carryforward "$slug" "$kind" "$draft" ${4:+"$4" "$5"})" || exit $? ;;
    *) usage ;;
  esac
  dest="$SR_REVIEWS/$slug/carry-list.md"
  sr_no_symlinks "$dest" || exit 2
  [ ! -d "$dest" ] || sr_die 2 "carry-list.md is a directory"
  tmp="$(mktemp "$SR_REVIEWS/$slug/.carry-list.XXXXXX")" || sr_die 2 "mktemp failed"
  trap 'rm -f "$tmp"' EXIT
  # For carryforward, the one carry question (the decided re-walk rule) lists every item the change does not
  # touch. Its rows hold ids only, so the stored text and rationale (a criteria row: its state, reason and flag)
  # come from the draft, which carries them unchanged from the confirmed revision.
  printf '%s\n' "$rows" | jq -r --slurpfile draft "$draft" --arg slug "$slug" --arg mode "$mode" '
    $draft[0] as $d
    | def from_draft: . as $r
      | if .kind == "criteria_status" then
          ([($d.criteria_status // [])[] | select(type == "object" and .criterion == $r.id)][0] // {}) as $row
          | . + {text: ("state \($row.state // "none")" + (if $row.reason then ", reason: \($row.reason)" else "" end)
                        + (if ($row.flag | type) == "object" then ", flag: \($row.flag.output // "")/\($row.flag.column // "")" else "" end)),
                 rationale: null, location: ($row.location // null)}
        else ([($d[.kind] // [])[] | select(type == "object" and .id == $r.id)][0] // {}) as $item
          | . + {text: ($item.text // .text), rationale: ($item.rationale // .rationale),
                 location: ($item.location // .location // null), decided: ($item.decided // .decided // null),
                 not_implemented: (.not_implemented // false)}
        end;
    def lists: if $mode == "carryover" then [["carry_over", .carry_over], ["carry_over_intent", .carry_over_intent]]
      else [["carry_question", [.carry_question[] | from_draft]]] end;
    def where: if (.location | type) == "object" and (.location.lines | type) == "array"
      then "lines \(.location.lines[0])-\(.location.lines[1])" else "the whole SQL (no location)" end;
    def sql_status: if .not_implemented == true then ["- SQL status: not implemented by this SQL"] else [] end;
    def decided: if (.decided | type) == "object"
      then ["- Decided: \(.decided.by // "unknown") (\(.decided.role // "unknown"), \(.decided.at // "no date")), source \(.decided.source // "none")"]
      else [] end;
    ["# Carry list for \($slug) (\($mode))", "",
     "This file shows each item that one carry question covers, with its stored text and rationale verbatim.",
     "The answer to a question confirms every item in its list. Delete this file after the answer.", ""]
    + [lists[] | .[0] as $name | (.[1] // []) as $items
       | "## \($name): \($items | length) items", "",
         ($items[] | (["### \(.id) (\(.kind))", "", "- Basis: \(.basis // "none: the SQL changed under the item, so the answer is a fresh confirmation")",
           "- Location: \(where)"] + sql_status + decided + ["- Text: \(.text)", "- Rationale: \(.rationale // "none")", ""])[])
      ] | .[]' > "$tmp" 2>/dev/null || sr_die 4 "carry-list cannot render the rows: check the draft with sqlreview.sh check"
  mv "$tmp" "$dest" || sr_die 2 "cannot write carry-list.md"
  printf '%s\n' "$rows" | jq --arg file "${dest#"$SR_ROOT"/}" --arg mode "$mode" '
    (if $mode == "carryover" then [["carry_over", .carry_over], ["carry_over_intent", .carry_over_intent]]
     else [["carry_question", .carry_question]] end) as $lists
    | {file: $file, lists: [$lists[] | {list: .[0], count: (.[1] // [] | length),
        items: [(.[1] // [])[] | {kind, id, basis: (.basis // null), lines: (.location.lines? // .lines // null)}
                 + (if .not_implemented == true then {not_implemented: true} else {} end)]}]}'
)

# Draft range plumbing only: diff authentic baseline bytes against frozen current SQL.
# Match ranges by published item id/logic step, so retries cannot apply an offset twice.
cmd_remap() (
  [ $# -ge 1 ] && [ $# -le 2 ] || usage
  sr_need_jq
  sr_require_root
  local slug="$1" draft="${2:-}" kind prior sql work input code had_draft=false
  sr_safe_slug "$slug"
  if [ -z "$draft" ]; then
    prior="$(sr_doc_for "$slug")" || sr_die 6 "no published scope/review baseline"
    kind="$(jq -r .kind "$prior")"
    case "$kind" in scope|review) ;; *) sr_die 4 "remap requires scope or review" ;; esac
    draft="$SR_REVIEWS/$slug/$kind.draft.json"
  fi
  draft="$(sr_abspath "$draft")"
  sr_no_symlinks "$draft" || exit 2
  [ "$(dirname "$draft")" = "$SR_REVIEWS/$slug" ] || sr_die 2 "draft must be directly inside this slug's review directory"
  case "$(basename "$draft")" in
    scope.json|review.json|lifts.json) sr_die 2 "remap cannot write published JSON" ;;
    *.json) ;; *) sr_die 2 "draft must be a JSON file, never an SQL snapshot" ;;
  esac
  [ ! -d "$draft" ] || sr_die 2 "draft is a directory"
  if [ -f "$draft" ]; then
    had_draft=true
    input="$draft"
    kind="$(jq -r '.kind // ""' "$input" 2>/dev/null)" || sr_die 4 "invalid draft JSON"
  else
    [ $# -eq 1 ] || sr_die 2 "no such draft: $draft"
    input="$prior"
  fi
  case "$kind" in scope|review) ;; *) sr_die 4 "remap requires scope or review" ;; esac
  prior="$SR_REVIEWS/$slug/$kind.json"
  sr_no_symlinks "$prior" || exit 2
  [ -f "$prior" ] || sr_die 6 "no published $kind source evidence"
  cmd_check "$prior" >/dev/null || sr_die 4 "published $kind is invalid"
  sql="$(jq -r .sql_path "$prior")"
  sr_safe_sql "$sql"
  ! _rebind_blocks "$slug" || sr_die 6 "SQL path moved; reassess before remapping"
  [ -f "$SR_ROOT/$sql" ] || sr_die 2 "no such SQL: $sql"
  jq -e --arg s "$slug" --arg k "$kind" --arg p "$sql" '
    .slug == $s and .kind == $k and .sql_path == $p' "$input" >/dev/null || sr_die 4 "draft slug/kind/sql_path must match published source"
  work="$(sr_source_workspace)" || exit 2
  trap 'rm -rf "$work"; [ -z "${staged:-}" ] || rm -f "$staged"' EXIT
  trap 'exit 2' HUP INT TERM
  cp "$input" "$work/draft.json" && cp "$prior" "$work/prior.json" &&
    cp "$SR_ROOT/$sql" "$work/current.sql" || sr_die 2 "cannot stage remap inputs"
  # After a move the published record names the new path at the old commit. The archived pre-move binding
  # authenticates the baseline, as delta, carry and materialize do.
  sr_source_auth "$(sr_binding_doc "$SR_REVIEWS/$slug" "$kind" "$work/prior.json")" "$work/base.sql" || exit $?
  local staged=""
  jq -e -L "$SR_SCRIPT_DIR" 'include "sqlreview-remap"; remap_valid' "$work/draft.json" >/dev/null || sr_die 4 "invalid draft ranges"
  LC_ALL=C diff -U 0 "$work/base.sql" "$work/current.sql" > "$work/diff"
  code=$?
  [ "$code" -le 1 ] || sr_die 2 "diff failed"
  if [ "$code" -eq 1 ]; then
    grep -q '^@@ ' "$work/diff" || sr_die 2 "diff has no text line map (binary SQL is unsupported)"
  fi
  jq -e -L "$SR_SCRIPT_DIR" --slurpfile prior "$work/prior.json" --rawfile base "$work/base.sql" \
    --rawfile cur "$work/current.sql" --rawfile delta "$work/diff" '
      include "sqlreview-remap"; remap_result' "$work/draft.json" > "$work/result.json" || sr_die 2 "cannot compute line map"
  jq '.draft' "$work/result.json" > "$work/remapped.json" || sr_die 2 "cannot stage remapped draft"
  # Refuse concurrent edits rather than overwriting work or publishing a map for stale SQL.
  cmp -s "$prior" "$work/prior.json" && cmp -s "$SR_ROOT/$sql" "$work/current.sql" &&
    cmp -s "$input" "$work/draft.json" || sr_die 2 "remap inputs changed; retry"
  sr_no_symlinks "$draft" || exit 2
  if [ "$had_draft" = false ] && [ -e "$draft" ]; then sr_die 2 "draft appeared during remap; retry"; fi
  if ! cmp -s "$draft" "$work/remapped.json"; then
    # JSON-only sibling staging keeps the final rename on the destination filesystem.
    staged="$(mktemp "$SR_REVIEWS/$slug/.remap-json.XXXXXX")" || sr_die 2 "mktemp failed"
    cp "$work/remapped.json" "$staged" || sr_die 2 "cannot stage remapped draft"
    cmp -s "$prior" "$work/prior.json" && cmp -s "$SR_ROOT/$sql" "$work/current.sql" &&
      cmp -s "$input" "$work/draft.json" || sr_die 2 "remap inputs changed; retry"
    sr_no_symlinks "$draft" || exit 2
    if [ "$had_draft" = false ] && [ -e "$draft" ]; then sr_die 2 "draft appeared during remap; retry"; fi
    mv "$staged" "$draft" || sr_die 2 "cannot replace draft"
  fi
  jq '.report' "$work/result.json"
)

# ---------------------------------------------------------------------------------------------
# query-builder >= 0.6.0 renders record_assumption()/record_limitation() as a leading comment header
# (nq-rdl/query-builder docs/ANALYSIS_NOTES.md, #355). Read-only: the header is review *evidence*;
# analyse seeds candidates from it and the human still confirms every item.
# Search window: from the top of the file, skipping blank lines, `--` comments, SET/USE statements
# and other block comments; it ends at a `-- @extract:` marker, a GO line or any other statement.
# The header is a block whose `/*` and `*/` lines stand alone and whose first line is a section key.
# Sections come in the order inputs:, assumptions:, limitations:, each at most once. inputs: lists the
# files the script reads (query-builder >= 0.7.2). Its items are checked and not reported. A block whose
# first line is any other bare lowercase key is an unknown section: exit 4, never a silent "no header".
_notes_scan() { # <sql file> → records separated by \037: H start end · I kind start end text has_detail detail · E line why
  awk '
    function rtrim(s) { sub(/[ \t\r]+$/, "", s); return s }
    function bad(n, why) { printf "E\037%d\037%s\n", n, why; err = 1; exit }
    function flush() {
      if (have) printf "I\037%s\037%d\037%d\037%s\037%d\037%s\n", sect, istart, iend, itext, hasd, dtext
      have = 0
    }
    BEGIN { st = "pre" }
    {
      line = rtrim($0)
      if (st == "open") {
        if (line == "inputs:" || line == "assumptions:" || line == "limitations:") st = "hdr"
        # A bare lowercase key opens a header section this helper does not know: fail closed, never skip it.
        else if (line ~ /^[a-z][a-z0-9_]*:$/) bad(NR, "unknown section: a notes header starts with inputs:, assumptions: or limitations:")
        else st = "other"
      }
      if (st == "other") {        # a block comment that is not the header (e.g. a licence banner)
        p = index(line, "*/")
        if (p) { st = "pre"; if (substr(line, p + 2) ~ /[^ \t]/) exit }
        next
      }
      if (st == "hdr") {
        if (line == "*/") {
          if (!nitems) bad(sline, sect ": section is empty")
          flush(); printf "H\037%d\037%d\n", hstart, NR; st = "done"; exit
        }
        if (line == "") next
        if (line == "inputs:" || line == "assumptions:" || line == "limitations:") {
          name = substr(line, 1, length(line) - 1)
          if (sect != "" && !nitems) bad(sline, sect ": section is empty")
          if (name == "inputs" && sect != "") bad(NR, "inputs: must come first and appear once")
          if (name == "assumptions" && (seen_a || seen_l)) bad(NR, "assumptions: must come before limitations: and appear once")
          if (name == "limitations" && seen_l) bad(NR, "limitations: must appear once")
          flush(); sect = name; sline = NR; nitems = 0
          if (name == "assumptions") seen_a = 1; else if (name == "limitations") seen_l = 1
          next
        }
        if (line == "  -" || line ~ /^  - [ \t]*$/) bad(NR, "empty item text")
        if (substr(line, 1, 4) == "  - ") {
          flush(); have = 1; istart = NR; iend = NR; itext = substr(line, 5); hasd = 0; dtext = ""; nitems++
          next
        }
        # An input has any number of "label: value" details (file, table, key, columns). They are not review items.
        if (sect == "inputs" && line ~ /^    [a-z][a-z0-9_]*:/) {
          if (!have) bad(NR, "input detail without an item above it")
          iend = NR
          next
        }
        if (line ~ /^    (rationale|consequence):/) {
          key = substr(line, 5); sub(/:.*/, "", key)
          want = (sect == "assumptions") ? "rationale" : "consequence"
          if (!have) bad(NR, key ": without an item above it")
          if (key != want) bad(NR, key ": is not valid under " sect ": (expected " want ":)")
          if (hasd) bad(NR, "second " key ": for one item")
          dtext = substr(line, 6 + length(key)); sub(/^[ \t]+/, "", dtext)
          if (dtext == "") bad(NR, "empty " key ":")
          hasd = 1; iend = NR
          next
        }
        bad(NR, "unexpected line in notes header")
      }
      t = line; sub(/^[ \t]+/, "", t)
      if (t == "") next
      if (substr(t, 1, 2) == "--") { if (t ~ /^--[ \t]*@extract:/) exit; next }
      if (line == "/*") { st = "open"; hstart = NR; next }
      if (substr(t, 1, 2) == "/*") {
        p = index(substr(t, 3), "*/")
        if (!p) { st = "other"; next }
        if (substr(t, p + 4) ~ /[^ \t]/) exit
        next
      }
      if (tolower(t) ~ /^(set|use)[ \t]/) next
      exit                        # GO or executable SQL: the header can only precede them
    }
    END { if (!err && st == "hdr") printf "E\037%d\037%s\n", hstart, "unterminated notes header: no closing */ line" }
  ' "$1"
}

# Whether the parsed notes header (the JSON of cmd_notes) says that a header is present.
_notes_present() { # <parsed JSON>
  printf '%s' "$1" | jq -r .present
}

cmd_notes() {
  local sql="" against="" questions="" confirmer="" recs errs parsed
  while [ $# -gt 0 ]; do
    case "$1" in
      --against) [ $# -ge 2 ] || usage; against="$2"; shift ;;
      --questions) [ $# -ge 2 ] || usage; questions="$2"; shift ;;
      --confirmed-by) [ $# -ge 2 ] || usage; confirmer="$2"; shift ;;
      -*) usage ;;
      *) [ -z "$sql" ] || usage; sql="$1" ;;
    esac
    shift
  done
  [ -n "$sql" ] || usage
  sr_need_jq
  # notes reads the file as given (no relpath step), so apply the reviewed-tree rule here (#516).
  sr_guard_input "$sql" helper-render
  [ -f "$sql" ] && [ -r "$sql" ] || sr_die 2 "no such readable file: $sql"
  if [ -n "$against" ]; then
    [ -f "$against" ] && [ -r "$against" ] || sr_die 2 "no such readable file: $against"
    jq -e 'type == "object"' "$against" >/dev/null 2>&1 || sr_die 4 "invalid JSON: $against"
  fi
  [ -z "$questions" ] || { [ -n "$against" ] && [ "$(jq -r .kind "$against")" = scope ]; } || usage
  recs="$(_notes_scan "$sql")" || sr_die 2 "cannot read $sql"
  errs="$(printf '%s\n' "$recs" | awk 'BEGIN { FS = "\037" } $1 == "E" { printf "line %s: %s\n", $2, $3 }')"
  [ -z "$errs" ] || sr_die 4 "malformed analysis-notes header in $sql: $errs"
  parsed="$(printf '%s\n' "$recs" | jq -R -s --slurpfile against "${against:-/dev/null}" '
    (split("\n") | map(select(. != "") | split("\u001f"))) as $recs
    | ($against[0] // null) as $doc
    | ([$recs[] | select(.[0] == "H")][0]) as $h
    | def items($k): [$recs[] | select(.[0] == "I" and .[1] == $k)
        | {text: .[4], rationale: (if .[5] == "1" then .[6] else null end), lines: [(.[2] | tonumber), (.[3] | tonumber)]}
        | if $doc == null then . else . as $i
            | ([($doc[$k] // [] | arrays)[] | select(type == "object" and .text == $i.text)][0]) as $m
            | . + {match: (if $m == null then null else {id: $m.id, rationale_same: ($m.rationale == $i.rationale)} end)}
          end];
    {present: ($h != null), lines: (if $h == null then null else [($h[1] | tonumber), ($h[2] | tonumber)] end),
     assumptions: items("assumptions"), limitations: items("limitations")}')" || sr_die 2 "cannot parse notes"
  if [ -n "$against" ] && [ "$(jq -r .kind "$against")" = scope ]; then
    _scope_notes "$against" "$questions" "$parsed"
  elif [ -n "$against" ] && [ "$(jq -r .kind "$against")" = review ] &&
     { [ -n "$confirmer" ] || [ "$(_notes_present "$parsed")" = true ]; }; then
    _header_decisions "$sql" "$against" "$confirmer" "$parsed"
  else printf '%s\n' "$parsed"; fi
}

# Pre-publish scope evidence (#433). Explicit staged questions support first bootstrap without
# publishing early; resume defaults to the authoritative store, not historical embedded strings.
_scope_notes() { # scope-draft optional-question-draft parsed-notes
  local draft="$1" questions="$2" parsed="$3" qdoc diagnostics published
  if [ -z "$questions" ]; then
    questions="$(dirname "$draft")/questions.json"
    sr_no_symlinks "$(sr_abspath "$questions")" || exit 2
    if [ ! -e "$questions" ]; then
      jq -e 'has("question_store")' "$draft" >/dev/null && sr_die 4 "declared questions.json is missing; supply --questions with the staged question draft"
      questions=""
    fi
  fi
  if [ -n "$questions" ]; then
    sr_no_symlinks "$(sr_abspath "$questions")" || exit 2
    [ -f "$questions" ] && [ -r "$questions" ] || sr_die 2 "no such readable question file: $questions"
    diagnostics="$(cmd_check "$questions")" || sr_die 4 "invalid question store: $questions: $diagnostics"
    jq -e -L "$SR_SCRIPT_DIR" --slurpfile draft "$draft" '
      include "sqlreview-questions";
      .kind == "questions" and .slug == $draft[0].slug and .sql_path == $draft[0].sql_path
      and legacy_covered($draft[0]; null)' "$questions" >/dev/null || sr_die 4 "question store binding mismatch or untracked legacy questions"
    # A staged draft cannot hide identities or closed rows that publish-questions would
    # reject later, after scope publication. Keep notes usable without an initialised project.
    published="$(dirname "$draft")/questions.json"
    sr_no_symlinks "$(sr_abspath "$published")" || exit 2
    if [ -e "$published" ]; then
      [ -f "$published" ] && [ -r "$published" ] || sr_die 2 "no such readable published question store: $published"
      diagnostics="$(cmd_check "$published")" || sr_die 4 "invalid published question store: $published: $diagnostics"
      jq -e -L "$SR_SCRIPT_DIR" --slurpfile old "$published" '
        include "sqlreview-questions"; question_history_retained($old[0])
      ' "$questions" >/dev/null || sr_die 4 "question identity/history changed, removed, or new question already closed"
    fi
    qdoc="$(jq . "$questions")" || sr_die 4 "cannot read question store"
  else
    qdoc="$(jq -L "$SR_SCRIPT_DIR" '
      include "sqlreview-questions"; legacy_questions(.; null; .slug; .sql_path)' "$draft")" || sr_die 4 "cannot project legacy questions"
    printf '%s\n' "$qdoc" | jq -e -L "$SR_SCRIPT_DIR" '
      include "sqlreview-questions"; [question_errors] | length == 0' >/dev/null || sr_die 4 "invalid legacy questions"
  fi
  printf '%s\n' "$parsed" | jq -L "$SR_SCRIPT_DIR" --argjson questions "$qdoc" '
    include "sqlreview-scope-notes"; scope_notes($questions)' || sr_die 2 "cannot compare scope notes"
}

# Header decisions are never confirmations. Read reachable git objects as the dated source;
# inspect every subsequent path revision, including a reverted change. No snapshot or draft
# supplied by the caller establishes history. Relevant merges/renames and shallow history
# fail closed; unrelated PR merges with identical path blobs do not invalidate evidence.
_header_decisions() ( # SQL DRAFT intended-human-confirmer parsed-notes
  local sql="$1" draft="$2" actor="$3" parsed="$4" root rel tmp commit epoch parents start safe=true row_safe path_sha=""
  local project source_rel source_sql
  # Replacement refs/grafts are not evidence of the original object ancestry.
  export GIT_NO_REPLACE_OBJECTS=1
  project="$(sr_find_root)" || project=""
  if [ -n "$project" ]; then
    SR_ROOT="$project"
    tmp="$(sr_source_workspace)" || return 2
  else tmp="$(mktemp -d)" || return 2; fi
  trap 'rm -rf "$tmp"' EXIT
  trap 'exit 2' HUP INT TERM
  : > "$tmp/rows" || return 2
  # Publication supplies temporary authenticated bytes. Resolve their committed
  # path from the draft's project, rather than treating the temporary file as source.
  if [ -n "$project" ]; then
    # The history path comes from the draft, not the given file: publish passes a private render outside the
    # project, which names no path. So the draft path is checked as publish checks it (structure, no symlink),
    # and a missing or null one is refused with a fixed line, never read as the path "null".
    rel="$(jq -r '.sql_path // "" | strings' "$draft" 2>/dev/null)" || rel=""
    [ -n "$rel" ] || sr_die 2 "the review draft has no sql_path, so the header history cannot be read"
    sr_safe_path "$rel"
    source_sql="$project/$rel"
  else source_sql="$sql"; fi
  if root="$(git -C "${project:-$(dirname "$source_sql")}" rev-parse --show-toplevel 2>/dev/null)"; then
    source_rel="$(sr_abspath "$source_sql")"
    source_rel="${source_rel#"$root"/}"
    [ -n "$project" ] || rel="$source_rel"
    case "$(cd "$tmp" && pwd -P)" in "$root"|"$root"/*) sr_die 2 "temporary header evidence must be outside the git tree" ;; esac
    path_sha="$(sr_sha256 "$sql")"
    git -C "$root" log --full-history --topo-order --reverse --format='%H %ct %P' HEAD -- ":(literal)$source_rel" > "$tmp/history" 2>/dev/null || safe=false
    [ "$(git -C "$root" rev-parse --is-shallow-repository 2>/dev/null)" = false ] || safe=false
    local grafts blob parent parent_blob changes
    grafts="$(git -C "$root" rev-parse --git-path info/grafts)"
    case "$grafts" in /*) ;; *) grafts="$root/$grafts" ;; esac
    [ ! -s "$grafts" ] || safe=false
    [ -s "$tmp/history" ] || safe=false
    while read -r commit epoch parents; do
      [ -n "$commit" ] || continue
      row_safe=true
      # Git simplification must not hide an alternate-parent edit or a path move.
      changes="$(git -C "$root" diff-tree --root --no-commit-id -r -M -m "$commit" 2>/dev/null)" || row_safe=false
      if printf '%s\n' "$changes" | awk -F '\t' -v path="$source_rel" '$1 ~ / R[0-9]+$/ && ($2 == path || $3 == path) { found=1 } END { exit !found }'; then row_safe=false; fi
      case "$parents" in
        *" "*)
          blob="$(git -C "$root" rev-parse "$commit:$source_rel" 2>/dev/null)" || blob=absent
          for parent in $parents; do
            parent_blob="$(git -C "$root" rev-parse "$parent:$source_rel" 2>/dev/null)" || parent_blob=absent
            [ "$parent_blob" = "$blob" ] || row_safe=false
          done ;;
      esac
      if git -C "$root" show "$commit:$source_rel" > "$tmp/sql" 2>/dev/null; then
        # Our own render of a committed blob: mark it so the inner notes accepts it outside the project.
        sr_write_render_marker "$tmp/sql" || row_safe=false
        bash "$SR_SCRIPT_DIR/sqlreview.sh" notes "$tmp/sql" > "$tmp/notes" 2>/dev/null || { printf 'null\n' > "$tmp/notes"; row_safe=false; }
        start="$(sr_body_start "$tmp/sql")" || { start=0; row_safe=false; }
      else
        printf 'null\n' > "$tmp/notes"; start=0; row_safe=false
        # An absent path can precede a new source; an unreadable existing object can
        # hide an earlier source and invalidates ancestry availability globally.
        git -C "$root" ls-tree -r "$commit" -- "$source_rel" > "$tmp/path-tree" 2>/dev/null || safe=false
        [ ! -s "$tmp/path-tree" ] || safe=false
      fi
      # Append one file-backed JSON row per revision; SQL/history never enter argv.
      jq -nc --arg commit "$commit" --argjson at "$epoch" --slurpfile notes "$tmp/notes" \
        --argjson start "$start" --argjson safe "$row_safe" --rawfile sql "$tmp/sql" '
        {commit:$commit, at:$at, safe:$safe, notes:$notes[0], body_start:$start,
         sql:($sql | rtrimstr("\n") | split("\n"))}' >> "$tmp/rows" || safe=false
    done < "$tmp/history"
  else root=""; rel=""; safe=false; fi
  start="$(sr_body_start "$sql")" || start=0
  printf '%s\n' "$parsed" | jq -L "$SR_SCRIPT_DIR" --slurpfile draft "$draft" --rawfile sql "$sql" \
    --arg actor "$actor" --arg path "$rel" --arg sha "$path_sha" --argjson safe "$safe" --argjson start "$start" --slurpfile history "$tmp/rows" \
    'include "sqlreview-header"; header_candidates($draft[0]; $sql; $actor; $path; $sha; $safe; $start; $history)'
)

# ---------------------------------------------------------------------------------------------
# Before move renames the directory or rewrites slug and sql_path, archive the current scope/review document unchanged as
# history/<kind>/<revision>.json: its git_commit holds the SQL at the old path. History entries
# are kept as they were recorded; the directory, not the slug inside, now identifies them.
_move_archive_history() { # <slug of the directory to archive in>
  local d="$SR_REVIEWS/$1" kind doc archive
  for kind in scope review; do
    doc="$d/$kind.json"
    [ -f "$doc" ] || continue
    jq -e '.git_commit | type == "string"' "$doc" >/dev/null 2>&1 || continue
    archive="$d/history/$kind/$(jq -r '.revision | tostring' "$doc").json"
    sr_no_symlinks "$archive" || return 2
    [ ! -d "$archive" ] || return 2
    # An earlier move already archived this revision with its original path: keep that one.
    [ ! -e "$archive" ] || continue
    mkdir -p "$(dirname "$archive")" || return 2
    cp "$doc" "$archive" || return 2
  done
}

# How the new file compares with every recorded sql_sha256 of the review: identical, changed (a
# mismatch or no regular file) or unbound (no record names a hash). Only the bytes are compared here.
# Every later carry still reads the old SQL from git at the recorded commit and checks its SHA.
_move_bytes() { # <old slug> <new path>
  local f want have="" bound=false
  for f in scope.json review.json; do
    [ -f "$SR_REVIEWS/$1/$f" ] || continue
    want="$(jq -r '.sql_sha256 // "" | strings' "$SR_REVIEWS/$1/$f" 2>/dev/null)" || want=changed
    [ -n "$want" ] || continue
    bound=true
    if [ -z "$have" ]; then
      if [ -f "$SR_ROOT/$2" ] && [ ! -L "$SR_ROOT/$2" ]; then have="$(sr_sha256 "$SR_ROOT/$2")" || have=none
      else have=none; fi
    fi
    [ "$have" = "$want" ] || { printf 'changed\n'; return 0; }
  done
  if [ "$bound" = true ]; then printf 'identical\n'; else printf 'unbound\n'; fi
}

cmd_move() {
  sr_need_jq
  sr_require_root
  local oldrel="" newrel oldslug newslug f tmp rebind=1 bytes="" kind renders=""
  if [ "${1:-}" = "--slug" ]; then
    # Legacy reviews (e.g. schema 1 with a hand-chosen slug) are named by no current path.
    [ $# -eq 3 ] || usage
    oldslug="$2"
    newrel="$(sr_relpath "$3")" || exit $?
  else
    [ $# -eq 2 ] || usage
    # The old path is only the key of an existing record, never read, so a record bound to a
    # path the guard now refuses can still be moved into a reviewed sql/v<N>/ directory (#516).
    oldrel="$(sr_relpath "$1" nopolicy)" || exit $?; newrel="$(sr_relpath "$2")" || exit $?
    sr_safe_path "$oldrel"
    oldslug="$(sr_slug "$oldrel")"
  fi
  newslug="$(sr_slug_new "$newrel")"
  sr_safe_slug "$oldslug"
  sr_safe_slug "$newslug"
  [ -d "$SR_REVIEWS/$oldslug" ] || sr_die 2 "no review directory for '${oldrel:-$oldslug}' (slug $oldslug)"
  if [ "$oldrel" = "$newrel" ] && [ "$oldslug" = "$newslug" ]; then
    printf 'unchanged\t%s\t%s\n' "$newslug" "$newrel"
    printf 'sqlreview: reviews/%s/ already uses the readable slug for %s; nothing to move\n' "$newslug" "$newrel" >&2
    return 0
  fi
  [ "$oldslug" = "$newslug" ] || [ ! -e "$SR_REVIEWS/$newslug" ] || sr_die 2 "reviews/$newslug/ already exists"
  for f in review.json scope.json lifts.json questions.json rebind-required; do
    sr_no_symlinks "$SR_REVIEWS/$oldslug/$f" || exit 2
    [ ! -d "$SR_REVIEWS/$oldslug/$f" ] || sr_die 2 "unexpected directory: $f"
  done
  # Migrating a legacy-encoded slug to the readable one for the same path (#353) leaves the SQL
  # binding unchanged, so it does not force a re-analysis: no rebind-required marker.
  if [ "$oldslug" != "$newslug" ] && [ "$oldslug" = "$(sr_slug_pair "$newrel" | sed -n 2p)" ]; then
    rebind=0
    for f in review.json scope.json lifts.json; do
      [ -f "$SR_REVIEWS/$oldslug/$f" ] || continue
      [ "$(jq -r '.sql_path // "" | strings' "$SR_REVIEWS/$oldslug/$f" 2>/dev/null)" = "$newrel" ] || rebind=1
    done
  fi
  # A move to a file with the recorded bytes keeps carried evidence: the marker says so, and delta, remap
  # and carryforward still compare. Changed or missing bytes, or an earlier changed move, force reassessment.
  [ "$rebind" = 0 ] || bytes="$(_move_bytes "$oldslug" "$newrel")"
  # A render of changed SQL would read as a current report on bytes it never described, so only a
  # move that keeps the recorded bytes (or a legacy slug rename) renders again.
  if [ "$bytes" != changed ]; then
    for kind in review scope lifts; do
      [ ! -f "$SR_REVIEWS/$oldslug/$kind.md" ] || renders="$renders $kind"
    done
  fi
  # Archive first (#563): a failure here leaves the directory, marker and JSON as they were.
  _move_archive_history "$oldslug" || sr_die 2 "cannot archive the pre-move source binding; nothing was moved"
  [ "$oldslug" = "$newslug" ] || mv "$SR_REVIEWS/$oldslug" "$SR_REVIEWS/$newslug" || sr_die 2 "move failed"
  case "$bytes" in
    changed) printf 'sql-changed\n' > "$SR_REVIEWS/$newslug/rebind-required" || sr_die 2 "cannot mark stale"
      printf 'sqlreview: SQL bytes changed or missing at the new path. Reassess the review before any comparison.\n' >&2 ;;
    identical)
      [ -e "$SR_REVIEWS/$newslug/rebind-required" ] ||
        printf 'sql-identical\n' > "$SR_REVIEWS/$newslug/rebind-required" || sr_die 2 "cannot mark stale"
      if _rebind_blocks "$newslug"; then
        printf 'sqlreview: SQL bytes unchanged, but an earlier move still requires reassessment\n' >&2
      else
        printf 'sqlreview: SQL bytes unchanged at the new path. Carried evidence still compares with the recorded commit. Publish a new revision at the new path.\n' >&2
      fi ;;
  esac
  # Renders are rebuilt from the rebound JSON below; only these three fixed names in the slug directory go.
  (
    cd "$SR_REVIEWS/$newslug" || exit 2
    rm -f -- review.md scope.md lifts.md
  ) || sr_die 2 "cannot remove stale renders"
  for f in review.json scope.json lifts.json questions.json; do
    [ -f "$SR_REVIEWS/$newslug/$f" ] || continue
    tmp="$(mktemp "$SR_REVIEWS/$newslug/.move.XXXXXX")" || sr_die 2 "mktemp failed"
    jq --arg p "$newrel" --arg s "$newslug" '.sql_path = $p | .slug = $s' "$SR_REVIEWS/$newslug/$f" > "$tmp" && mv "$tmp" "$SR_REVIEWS/$newslug/$f" || { rm -f "$tmp"; sr_die 2 "rebind failed; review needs repair"; }
  done
  # Re-render only what the move removed. A render that fails does not undo the move: name the command.
  for kind in $renders; do
    [ -f "$SR_REVIEWS/$newslug/$kind.json" ] || continue
    ( cmd_render "$newslug" "$kind" ) >/dev/null 2>&1 ||
      printf 'sqlreview: render required: run sqlreview.sh render %s %s\n' "$newslug" "$kind" >&2
  done
  printf 'moved\t%s\t%s\t%s\n' "$oldslug" "$newslug" "$newrel"
}

# ---------------------------------------------------------------------------------------------
# Install the bundled templates/<kind>.md when the project lacks it (#349): never replaces an
# existing file, refuses symlink components, stages beside the target. Returns 1 when not bundled.
_render_install_template() { # <kind>
  local dir="$SR_ROOT/$SR_DIR/templates" src="$SR_ASSETS/templates/$1.md" tmp
  [ -f "$src" ] || return 1
  sr_no_symlinks "$dir/$1.md" || exit 2
  [ ! -e "$dir/$1.md" ] || sr_die 2 "template is not a regular file: $SR_DIR/templates/$1.md"
  mkdir -p "$dir" || sr_die 2 "cannot create $SR_DIR/templates"
  tmp="$(mktemp "$dir/.install.XXXXXX")" || sr_die 2 "mktemp failed"
  cp "$src" "$tmp" || { rm -f "$tmp"; sr_die 2 "cannot stage templates/$1.md"; }
  chmod u=rw,go=r "$tmp" || { rm -f "$tmp"; sr_die 2 "cannot stage templates/$1.md"; }  # mktemp makes 0600; match init's copies
  # ln refuses an existing target, so a template that appeared meanwhile is kept; mv covers
  # filesystems without hard links.
  if ln "$tmp" "$dir/$1.md" 2>/dev/null || { [ ! -e "$dir/$1.md" ] && mv "$tmp" "$dir/$1.md"; }; then
    printf 'sqlreview: installed missing template %s/templates/%s.md from the bundled default\n' "$SR_DIR" "$1" >&2
  fi
  rm -f "$tmp"
  [ -f "$dir/$1.md" ] || sr_die 2 "cannot install $SR_DIR/templates/$1.md; run: sqlreview.sh init --apply templates/$1.md"
}

cmd_render() {
  [ $# -eq 2 ] || usage
  sr_need_jq
  sr_require_root
  local slug="$1" kind="$2" doc tpl cfg out rendered unknown unknown_list
  case "$kind" in scope|review|lifts) ;; *) sr_die 2 "kind must be scope or review (got '$kind')" ;; esac
  sr_safe_slug "$slug"
  doc="$SR_REVIEWS/$slug/$kind.json"
  [ -f "$doc" ] || sr_die 2 "no such document: reviews/$slug/$kind.json"
  cfg="$SR_ROOT/$SR_DIR/config.json"
  [ -f "$cfg" ] || sr_die 2 "config missing: $SR_DIR/config.json ($SR_SETUP_HINT)"
  tpl="$SR_ROOT/$SR_DIR/templates/$kind.md"
  [ -f "$tpl" ] || _render_install_template "$kind" || sr_die 2 "template missing: $SR_DIR/templates/$kind.md ($SR_SETUP_HINT)"
  sr_no_symlinks "$doc" || exit 2
  cmd_check "$doc" >/dev/null || sr_die 4 "invalid document"
  out="$SR_REVIEWS/$slug/$kind.md"
  sr_no_symlinks "$out" || exit 2
  local vars
  local question_rows='[]' question_doc
  if [ "$kind" != lifts ]; then
    question_doc="$(cmd_questions "$slug" "$kind")" || return $?
    question_rows="$(printf '%s' "$question_doc" | jq -c .questions)"
  fi
  vars="$(jq -c -L "$SR_SCRIPT_DIR" --argjson question_rows "$question_rows" --slurpfile cfgs "$cfg" -f "$SR_SCRIPT_DIR/sqlreview-render.jq" "$doc" 2>/dev/null)" || sr_die 2 "render failed for reviews/$slug/$kind.json"
  rendered="$(jq -r -n --rawfile tpl "$tpl" --argjson vars "$vars" \
    'reduce ($vars | keys[]) as $k ($tpl; gsub("\\{\\{\($k)\\}\\}"; $vars[$k]))' 2>/dev/null)" || sr_die 2 "render failed for reviews/$slug/$kind.json"
  if jq -e '(.header_revisions // []) | length > 0' "$doc" >/dev/null 2>&1; then
    rendered="$rendered

Header revision history: metadata changed without changing its corresponding SQL body; full-file header hashes and timestamps are recorded in $kind.json. Changed assumption text still requires confirmation."
  fi
  if jq -e '(.layout_rebinds // []) | length > 0' "$doc" >/dev/null 2>&1; then
    rendered="$rendered

Layout re-bind history: the SQL layout changed with the same normalised fingerprint, and the engineer re-bound this record. Every confirmation is unchanged. The old and new fingerprints and library versions are recorded in $kind.json."
  fi
  printf '%s\n' "$rendered" > "$out" || sr_die 2 "cannot write rendered report"
  unknown="$(grep -o '{{[A-Za-z0-9_]*}}' "$out" | sort -u || true)"
  if [ -n "$unknown" ]; then
    unknown_list="$(printf '%s' "$unknown" | tr '\n' ' ')"
    printf 'sqlreview: unknown placeholder(s) left in place: %s\n' "$unknown_list" >&2
  fi
  printf 'rendered\t%s\n' "${out#"$SR_ROOT"/}"
}

# The input class of every subcommand, declared once here (#516). An arm with a body guards the file
# arguments it names through sr_guard_input. An arm marked "input: in-command" reads a file that its
# command guards itself. An arm marked "input: none" takes only slugs, project-relative SQL paths
# (resolved by sr_relpath/sr_safe_sql) or a path it writes. A new subcommand adds its own arm here:
# an undeclared command is refused as unknown, and tests/test_sql_review_path_guard.py reads these
# arms to drive its walk.
_sr_guard_command_inputs() { # COMMAND ARGS...
  local c="$1" a prev="" last=""; shift
  case "$c" in
    check) [ $# -lt 1 ] || [ "$1" = --stdin ] || sr_guard_input "$1" ;;
    # The sidecar and the optional drafts file are both read, and the sidecar's content is copied into
    # drafts. Guarded here, not in cmd_intake, because criteria reads the sidecar at the git top level.
    intake-draft) [ $# -lt 1 ] || sr_guard_input "$1" ;;
    intake) [ $# -lt 1 ] || sr_guard_input "$1" helper-render; [ $# -lt 3 ] || sr_guard_input "$3" ;;
    # A scope draft given by path is read like any other file argument. A bare slug is not a file.
    criteria) case "${1:-}" in */*|*.json) sr_guard_input "$1" ;; esac ;;
    lint) for a in "$@"; do last="$a"; done; [ -z "$last" ] || [ "${1:-}" = --notes ] || sr_guard_input "$last" ;;
    carryover|remap|publish-questions) [ $# -lt 2 ] || sr_guard_input "$2" ;;
    carryforward|carry-list) [ $# -lt 3 ] || sr_guard_input "$3" ;;
    notes) for a in "$@"; do case "$prev" in --against|--questions) sr_guard_input "$a" ;; esac; prev="$a"; done ;;
    ledger)
      [ "${1:-}" != --session ] || shift
      case "${1:-}" in
        check) [ $# -lt 2 ] || sr_guard_input "$2" ;;
        # The documented staging files live outside the project (and --session works outside any repository),
        # so only data/ and unreviewed sql/ inside the project are refused for these two arguments.
        set) [ $# -lt 3 ] || sr_guard_input "$3" outside-ok ;;
        get) [ "${3:-}" != --against ] || [ $# -lt 4 ] || sr_guard_input "$4" outside-ok ;;
      esac ;;
    delta) ;;              # input: none
    discard-draft) ;;      # input: none
    fingerprint) ;;        # input: in-command
    guard) ;;              # input: none
    impact) ;;             # input: none
    init) ;;               # input: none
    lifts-stale) ;;        # input: none
    lifts-uncovered) ;;    # input: none
    materialize) ;;        # input: none
    rebind) ;;             # input: none
    migrate-questions) ;;  # input: none
    move) ;;               # input: in-command
    next-id) ;;            # input: none
    now) ;;                # input: none
    publish) ;;            # input: in-command
    pr-replies) ;;         # input: none
    questions) ;;          # input: none
    render) ;;             # input: none
    roles) ;;              # input: none
    slug) ;;               # input: in-command
    snapshot) ;;           # input: in-command
    public-check) [ $# -lt 1 ] || [ "$1" = --stdin ] || sr_guard_input "$1" outside-ok ;;
    status) ;;             # input: none
    supplied) ;;           # input: in-command
    version) ;;            # input: none
    -h|--help|help) ;;     # input: none
    *) printf 'sqlreview: unknown command: %s\n' "$c" >&2; usage ;;
  esac
}

# ---------------------------------------------------------------------------------------------
[ $# -ge 1 ] || usage
cmd="$1"; shift
_sr_guard_command_inputs "$cmd" "$@"
case "$cmd" in
  init) cmd_init "$@" ;;
  status) cmd_status "$@" ;;
  version) cmd_version "$@" ;;
  slug) cmd_slug "$@" ;;
  check) cmd_check "$@" ;;
  ledger) . "$SR_SCRIPT_DIR/sqlreview-ledger.sh"; cmd_ledger "$@" ;;
  lint) cmd_lint "$@" ;;
  criteria) cmd_criteria "$@" ;;
  publish) cmd_publish "$@" ;;
  discard-draft) cmd_discard_draft "$@" ;;
  roles) cmd_roles "$@" ;;
  guard) cmd_guard "$@" ;;
  lifts-stale) cmd_lifts_stale "$@" ;;
  lifts-uncovered) cmd_lifts_uncovered "$@" ;;
  fingerprint) cmd_fingerprint "$@" ;;
  materialize) cmd_materialize "$@" ;;
  rebind) cmd_rebind "$@" ;;
  snapshot) cmd_snapshot "$@" ;;
  delta) cmd_delta "$@" ;;
  impact) cmd_impact "$@" ;;
  next-id) cmd_next_id "$@" ;;
  carryover) cmd_carryover "$@" ;;
  intake) cmd_intake "$@" ;;
  intake-draft) cmd_intake_draft "$@" ;;
  now) cmd_now "$@" ;;
  carryforward) cmd_carryforward "$@" ;;
  carry-list) cmd_carry_list "$@" ;;
  remap) cmd_remap "$@" ;;
  notes) cmd_notes "$@" ;;
  supplied) cmd_supplied "$@" ;;
  public-check) cmd_public_check "$@" ;;
  move) cmd_move "$@" ;;
  questions) cmd_questions "$@" ;;
  migrate-questions) cmd_migrate_questions "$@" ;;
  publish-questions) cmd_publish_questions "$@" ;;
  pr-replies) cmd_pr_replies "$@" ;;
  render) cmd_render "$@" ;;
  -h|--help|help) usage ;;
  *) printf 'sqlreview: unknown command: %s\n' "$cmd" >&2; usage ;;
esac
