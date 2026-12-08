#!/usr/bin/env bash
# PreToolUse guard (data-request plugin), matchers Write|Edit|NotebookEdit and Read|Grep|Glob. Read, Grep and Glob are denied
# for paths under data/00_raw/ (researcher-supplied cohort files; a Read of *.dvc and .gitignore passes), for a Grep or Glob
# rooted at or above it (no path means the cwd) and for a glob or pattern that could name it. They pass everywhere else.
# Write, Edit and NotebookEdit are denied under data/00_raw/ with no exception (#647). NotebookEdit takes its path in
# notebook_path and is checked as an Edit. Elsewhere the write tools fire only for paths under a .sqlreview/ directory;
# everything else passes silently. Decisions via
# permissionDecision JSON:
#   reviews/*/review.json, scope.json   Write → content run through `sqlreview.sh check`:
#                                        every assumption/limitation must carry a complete
#                                        confirmation record for the current revision, else deny
#                                        (the violations and the AskUserQuestion step are named);
#                                        carried confirmations, on assumptions, limitations or criteria_status rows → deny
#                                        (only publish can prove them)
#                                       Edit or NotebookEdit → deny (a fragment cannot be validated; Write the whole file)
#   reviews/*/review.md, scope.md       deny  (rendered from the JSON by `sqlreview.sh render`)
#   ledger.json                         deny  (triage entries use validated atomic ledger set)
#   config.json                         ask   (config changes go through /data-request:setup)
#   releases/*/release.json             Write → content run through `release.sh check`; a write that makes it approved must
#                                        name HEAD as its commit; Edit → deny
#   releases/*/release.md               deny  (rendered from the record by `release.sh render`)
#   reviews/*/explain.json              Write → its `by` must be a handle, not an email (#419); Edit → deny
#   amendments/<request>.json           Write → content run through `release.sh amend-check`; Edit → deny
#   reviews/*/*.draft.json, templates/*   pass
#   any name ending .sql .csv .tsv .parquet .xlsx .xls (case and trailing blanks or dots ignored), except under templates/   deny
#                                       (the store holds JSON, hashes and commits only, #505)
# This is an invariant check, not proof that a human answered: it makes "forgot to ask" a denied
# tool call with the offending ids named, and leaves a fabricated confirmation auditable in the
# recorded document. Bash heredocs into .sqlreview/ are out of its reach by design (guardrail, not sandbox).
# The checker is resolved via CLAUDE_PLUGIN_ROOT, then relative to this hook's own plugin copy,
# then the canonical skills/ tree; when none is found the guard DENIES — a missing guardrail must
# not silently pass. JSON in/out via jq, falling back to python3 for the event; neither present → deny. Empty or
# malformed stdin, or a parser that fails on it → deny (#626).
# A file path or search root with a blank at its start or end (the characters JavaScript trim removes) → deny (#626).
# A file path or search root that NFC normalization changes (the client NFC-normalizes, the guard compares bytes)
# → deny. Without python3, any code point above 127 → deny (#626).
# A file path or search root that starts with ~ → deny (#626). A field read that fails, a tool_name that is missing or
# is not a string, a Read, Write or Edit whose file_path is missing, empty or not a string, and a NotebookEdit whose
# notebook_path is missing, empty or not a string → deny. Only a tool other
# than the file tools passes without a path (#626).
set -u
# Fail closed (#626). Claude Code stops this hook after 10 seconds. Without "onFailure": "block" on the hook entry
# (Claude Code v2.1.295 or later), a timeout or an exit status other than 0 or 2 lets the tool call run. Three layers
# keep the guard from failing open:
#   1. hooks.json sets "onFailure": "block" on both PreToolUse entries, for clients that read it.
#   2. This supervisor. It runs the check below as a separate worker (this script with --guard-check) in its own
#      process group, and it alone writes to the hook's stdout. When the worker has not decided within the deadline
#      (SQLREVIEW_GUARD_DEADLINE seconds, default and maximum 8, digits only), it prints a deny and stops the worker's
#      process group. A worker that hangs in a filesystem call (cd -P, [ -e ], [ -d ], [ -L ], readlink on a hung
#      network mount) cannot hold the hook: the supervisor makes no filesystem call after the start, and the worker
#      holds none of the hook's output pipes.
#   3. Error trap. The supervisor prints the worker's decision only when the worker exited with status 0 and printed
#      nothing (allow) or one JSON line. A crash, a kill, a non-zero status, extra output or a missing exit record
#      denies, and an EXIT trap denies when the supervisor itself stops before it decided. The worker's own
#      deliberate early exits (status 0, no output) still allow; they are listed in docs/data-request-permissions.md.
# The deny text is fixed, so the supervisor needs no jq.
if [ "${1:-}" != --guard-check ]; then
  wd_deadline="${SQLREVIEW_GUARD_DEADLINE:-8}"
  case "$wd_deadline" in ''|*[!0-9]*) wd_deadline=8 ;; esac
  [ "${#wd_deadline}" -le 2 ] || wd_deadline=8
  wd_deadline=$((10#$wd_deadline))
  if [ "$wd_deadline" -lt 1 ] || [ "$wd_deadline" -gt 8 ]; then wd_deadline=8; fi
  wd_said=""
  wd_deny() { # <reason>: prints the deny once. A reason holds no quote or backslash.
    [ -z "$wd_said" ] || return 0
    wd_said=deny
    printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' "$1"
  }
  wd_late="The data-request guard did not finish its checks within $wd_deadline seconds, so it denies this call. A slow or hung file system can hide data/00_raw/. For a Grep or Glob, pass a narrower path inside the project, such as src/, sql/ or skills/. Otherwise try again later."
  wd_error="The data-request guard stopped with an internal error, so it denies this call. For a Grep or Glob, pass a narrower path inside the project, such as src/, sql/ or skills/. Otherwise try again, and report the error if it continues."
  trap 'wd_deny "$wd_error"' EXIT
  SECONDS=0
  # The worker reads the hook's stdin through fd 5. set -m gives the worker its own process group, so a kill of that
  # group reaches the processes it started (find, readlink, sleep in a stub) and never this hook's own group. The
  # subshell reports the worker's PID first and its exit status last, as the record :rc:<status>.
  exec 5<&0
  exec 3< <(exec 2>/dev/null; set -m; "${BASH:-bash}" "$0" --guard-check <&5 5<&- & printf '%s\n' "$!"; wait "$!"
            printf ':rc:%s\n' "$?") 5<&-
  wd_pid=""; IFS= read -r -t "$wd_deadline" wd_pid <&3 || wd_pid=""
  case "$wd_pid" in ''|*[!0-9]*) exit 0 ;; esac  # the EXIT trap denies
  wd_out=""; wd_lines=0; wd_rc=""
  while :; do
    wd_rem=$((wd_deadline - SECONDS))
    [ "$wd_rem" -gt 0 ] || break
    IFS= read -r -t "$wd_rem" wd_line <&3 || break
    case "$wd_line" in :rc:*) wd_rc="${wd_line#:rc:}"; break ;; esac
    wd_lines=$((wd_lines + 1)); wd_out="$wd_line"
  done
  exec 3<&-
  if [ -z "$wd_rc" ]; then
    # No exit record: the deadline passed, or the subshell died. Stop the worker's group (and the worker, in case set -m
    # gave it no group of its own), then deny. A deny the worker printed in time is kept: it is the decision.
    kill -KILL -- "-$wd_pid" 2>/dev/null || kill -KILL "$wd_pid" 2>/dev/null
    case "$wd_lines:$wd_out" in
      1:\{*'"permissionDecision":"deny"'*\}|1:\{*'"permissionDecision": "deny"'*\}) wd_said=deny; printf '%s\n' "$wd_out" ;;
      *) if [ "$SECONDS" -ge "$wd_deadline" ]; then wd_deny "$wd_late"; fi ;;
    esac
    exit 0  # the EXIT trap denies when nothing was printed
  fi
  [ "$wd_rc" = 0 ] || exit 0  # the EXIT trap denies
  case "$wd_lines:$wd_out" in
    0:) wd_said=allow ;;
    1:\{*\}) wd_said=worker; printf '%s\n' "$wd_out" ;;
  esac
  exit 0  # anything else: the EXIT trap denies
fi
# The worker: the check itself. Its stdout goes to the supervisor above, never to Claude Code.
# The Grep and Glob root walk has its own time budget (SQLREVIEW_GUARD_BUDGET seconds, default 3, digits only, at
# most 7). When the walk or a link resolution runs past it, the guard denies. SECONDS is a shell builtin, so the count
# costs no process. It counts whole wall-clock seconds, so real time can be up to 1 s more, and the late read after
# the walk adds 1 s: the worst case is the budget + 2 s, about 9 s at the cap of 7. The supervisor's deadline of 8 s
# comes first in that worst case, and it denies.
SECONDS=0
budget="${SQLREVIEW_GUARD_BUDGET:-3}"
case "$budget" in ''|*[!0-9]*) budget=3 ;; esac
[ "${#budget}" -le 4 ] || budget=7
budget=$((10#$budget)); [ "$budget" -le 7 ] || budget=7
command -v jq >/dev/null 2>&1 || command -v python3 >/dev/null 2>&1 || {
  printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"SQL Review guard requires jq; no event parser is available. Install jq before writing."}}'
  exit 0
}
# An event that is empty or is not one JSON object names no tool and no path, so the guard cannot check it. Deny it: the
# hook runs only for the file tools, and a broken parser must not turn every call into an allow (#626).
input="$(cat 2>/dev/null)" || input=""
event_denied="The data-request guard could not read this tool call as a JSON object (or its JSON parser failed), so it cannot check the path and denies the call. Check that jq (1.6 or later) works, then try again."

# <.dotted.path>: the string value from $input. A value that is absent or null gives an empty string and status 0. A
# parser failure, a step through a value that is not an object, or a value that is not a string gives a non-zero status,
# so a caller can deny. Without that status, a failed read looked like an absent field and ended in an early allow
# (#626).
field() {
  if command -v jq >/dev/null 2>&1; then
    printf '%s' "$input" | jq -r "$1 | if . == null then empty elif type == \"string\" then . else error(\"not a string\") end" 2>/dev/null
  else
    printf '%s' "$input" | python3 -c 'import json,sys
try: d = json.load(sys.stdin)
except Exception: sys.exit(1)
for k in sys.argv[1].strip(".").split("."):
    if d is None: break
    if not isinstance(d, dict): sys.exit(1)
    d = d.get(k)
if d is None: sys.exit(0)
if not isinstance(d, str): sys.exit(1)
sys.stdout.write(d)' "$1" 2>/dev/null
  fi
}
field_denied="The data-request guard could not read a field of this tool call (its parser failed, or the field is missing or is not a string where one is needed), so it cannot check the path and denies the call. Check that jq (1.6 or later) works, then try again."
blank_denied="A path or search root with a blank at its start or end cannot be checked safely, because the client trims it before it uses it. Give a path with no leading or trailing blank."
mark_denied="A path or search root with a character that NFC normalization changes (a letter and a separate accent, Hangul jamo, or a compatibility character) cannot be checked safely, because the client rewrites it before it uses the path. Without python3 the guard cannot check any non-ASCII path. Give the path in composed (NFC) form."
decide() { # <allow|deny|ask> <reason>
  # A decision that jq and python3 both fail to print would end in silence, which allows the call. Print a fixed deny
  # then (#626).
  if command -v jq >/dev/null 2>&1 &&
     jq -nc --arg d "$1" --arg r "$2" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:$d,permissionDecisionReason:$r}}' 2>/dev/null; then :
  elif command -v python3 >/dev/null 2>&1 &&
     python3 -c 'import json,sys; print(json.dumps({"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":sys.argv[1],"permissionDecisionReason":sys.argv[2]}}))' "$1" "$2" 2>/dev/null; then :
  else
    printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"The data-request guard could not print its decision, so it denies this call. Check that jq (1.6 or later) works, then try again."}}'
  fi
  exit 0
}
if command -v jq >/dev/null 2>&1; then
  printf '%s' "$input" | jq -se 'length == 1 and (.[0] | type == "object")' >/dev/null 2>&1 || decide deny "$event_denied"
else
  printf '%s' "$input" | python3 -c 'import json,sys
sys.exit(0 if isinstance(json.load(sys.stdin), dict) else 1)' >/dev/null 2>&1 || decide deny "$event_denied"
fi

check_error_denied="The data-request guard could not run its check on this path (a parser or interpreter failed), so it cannot check the path and denies the call. Check that jq (1.6 or later) and python3 work, then try again."
# <status> <clean status> <reason>: the result of a pre-check. Status 0 means the check found a problem, so the call is
# denied with the check's reason. The clean status means no problem. Any other status is an error (a crash, a broken
# interpreter, a parse failure), which is never read as clean (#626). The jq checks use 1 as clean. The python3 checks
# use 10, because a python3 that fails to start exits with 1.
verdict() {
  case "$1" in
    0) decide deny "$3" ;;
    "$2") return 0 ;;
    *) decide deny "$check_error_denied" ;;
  esac
}

tool="$(field .tool_name)" || decide deny "$field_denied"
[ -n "$tool" ] || decide deny "$field_denied"
# A shell command substitution trims trailing newlines and a later step can split on blanks, so a control
# character in a path-like field could change what the checks below see. Test the raw JSON values first,
# for every field that names a path or a glob (a Grep pattern is a regex and may hold a tab or newline), and fail closed.
# The content fields are not tested.
case "$tool" in Write|Edit|Read|Grep|Glob|NotebookEdit)
  if command -v jq >/dev/null 2>&1; then
    rc=0
    printf '%s' "$input" | jq -e '(if (.tool_input | type) == "object" then . else .tool_input = {} end) | [.cwd, .tool_input.file_path, .tool_input.path, .tool_input.glob, (if .tool_name == "Glob" then .tool_input.pattern else null end), .tool_input.notebook_path] | any(.[]; type == "string" and any(explode[]; . < 32 or . == 127))' >/dev/null 2>&1 || rc=$?
    clean=1
  else
    rc=0
    printf '%s' "$input" | python3 -c 'import json,re,sys
try: d = json.load(sys.stdin)
except Exception: sys.exit(2)
t = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
v = [d.get("cwd")] + [t.get(k) for k in ("file_path", "path", "glob", "notebook_path")] + ([t.get("pattern")] if d.get("tool_name") == "Glob" else [])
sys.exit(0 if any(isinstance(x, str) and re.search("[\\x00-\\x1f\\x7f]", x) for x in v) else 10)' >/dev/null 2>&1 || rc=$?
    clean=10
  fi
  verdict "$rc" "$clean" "A path, search root or search filter in this call contains a control character (a newline, tab or similar), so the guard cannot check it safely. Use a path without control characters."
  # The client trims the path string (JavaScript trim) before it expands ~ and opens the file, but the guard checks the
  # string as sent. A blank at either end would make the two read different paths, so the guard denies it. The blanks
  # are those trim removes: U+0020, U+00A0, U+1680, U+2000-U+200A, U+2028, U+2029, U+202F, U+205F, U+3000 and U+FEFF.
  # The test reads the raw JSON, so the shell never handles these characters (#626).
  rc=0
  if command -v jq >/dev/null 2>&1; then
    printf '%s' "$input" | jq -e 'def blank: . == 32 or . == 160 or . == 5760 or (. >= 8192 and . <= 8202) or . == 8232 or . == 8233 or . == 8239 or . == 8287 or . == 12288 or . == 65279;
      (if (.tool_input | type) == "object" then . else .tool_input = {} end) | (if .tool_name == "Grep" or .tool_name == "Glob" then .tool_input.path elif .tool_name == "Read" or .tool_name == "Write" or .tool_name == "Edit" then .tool_input.file_path elif .tool_name == "NotebookEdit" then .tool_input.notebook_path else null end)
      | type == "string" and length > 0 and (explode | ((.[0] | blank) or (.[-1] | blank)))' >/dev/null 2>&1 || rc=$?
    clean=1
  else
    printf '%s' "$input" | python3 -c 'import json,sys
try: d = json.load(sys.stdin)
except Exception: sys.exit(2)
t = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
k = "path" if d.get("tool_name") in ("Grep", "Glob") else "file_path" if d.get("tool_name") in ("Read", "Write", "Edit") else "notebook_path" if d.get("tool_name") == "NotebookEdit" else None
v = t.get(k) if k else None
blank = "\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
sys.exit(0 if isinstance(v, str) and v and (v[0] in blank or v[-1] in blank) else 10)' >/dev/null 2>&1 || rc=$?
    clean=10
  fi
  verdict "$rc" "$clean" "$blank_denied"
  # The client NFC-normalizes a path, and the guard compares bytes. A decomposed name can open a directory whose name is
  # composed: a letter and a combining mark, Hangul jamo, or a singleton such as U+212B. So the guard denies a path that
  # NFC would change. Without python3 it cannot check, so it denies any code point above 127. The cwd is not tested: the
  # guard reads it from the event as given.
  rc=0
  if command -v python3 >/dev/null 2>&1; then
    printf '%s' "$input" | python3 -c 'import json,sys,unicodedata
try: d = json.load(sys.stdin)
except Exception: sys.exit(2)
t = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
k = "path" if d.get("tool_name") in ("Grep", "Glob") else "file_path" if d.get("tool_name") in ("Read", "Write", "Edit") else "notebook_path" if d.get("tool_name") == "NotebookEdit" else None
v = t.get(k) if k else None
sys.exit(0 if isinstance(v, str) and unicodedata.normalize("NFC", v) != v else 10)' >/dev/null 2>&1 || rc=$?
    clean=10
  else
    printf '%s' "$input" | jq -e '(if (.tool_input | type) == "object" then . else .tool_input = {} end) | (if .tool_name == "Grep" or .tool_name == "Glob" then .tool_input.path elif .tool_name == "Read" or .tool_name == "Write" or .tool_name == "Edit" then .tool_input.file_path elif .tool_name == "NotebookEdit" then .tool_input.notebook_path else null end)
      | type == "string" and any(explode[]; . > 127)' >/dev/null 2>&1 || rc=$?
    clean=1
  fi
  verdict "$rc" "$clean" "$mark_denied"
esac
case "$tool" in
  Write|Edit|Read)
    path="$(field .tool_input.file_path)" || decide deny "$field_denied"
    [ -n "$path" ] || decide deny "$field_denied" ;;  # a file tool with no file path has nothing the guard can check
  NotebookEdit)  # the notebook path is its file path (#647)
    path="$(field .tool_input.notebook_path)" || decide deny "$field_denied"
    [ -n "$path" ] || decide deny "$field_denied" ;;
  Grep|Glob) path="$(field .tool_input.path)" || decide deny "$field_denied" ;;  # the search root; no path means the cwd
  *) exit 0 ;;
esac
raw_write_denied="Writing or editing data/00_raw/ is denied: a researcher-supplied cohort file holds identifiers, an Edit shows lines of the file, and a NotebookEdit changes a supplied file and needs a prior Read, which is denied there. The file must stay as the researcher supplied it. Never write, edit or create a file there, and never copy a value from it. Ask the human to replace a supplied file. For its shape read conf/base/supplied/<name>.template.csv (header only)."
raw_denied="Reading or searching data/00_raw/ is denied: a researcher-supplied cohort file holds identifiers, and the runner loads it into a temp table at run time. Never read or search it, copy a value from it, or print one. For its shape read conf/base/supplied/<name>.template.csv (header only); for a load problem use the reason codes, row numbers and column names the runner reports (no value appears in them). Only a genuine small DVC pointer (*.dvc) or .gitignore file can be Read."
above_denied="A Grep or Glob rooted at or above data/00_raw/ (or above a project that holds it, or holding a link into it) can reach researcher-supplied identifiers, so it is denied. Pass a path inside one project that excludes data/, such as skills/ or src/. Never search data/00_raw/."
budget_denied="The raw-data check for this Grep or Glob root did not finish inside its time budget or hit a size cap, so the guard cannot rule out data/00_raw/. Pass a narrower path inside the project, such as skills/ or src/."
walk_error_denied="The raw-data check for this Grep or Glob root could not read every directory beneath it (find reported an error, such as an unreadable directory), so the guard cannot rule out data/00_raw/. Pass a narrower path inside the project that you can read, such as skills/ or src/."
newline_denied="A path below this Grep or Glob root contains a newline, so the guard cannot rule out data/00_raw/. Pass a narrower path inside the project, such as skills/ or src/."
pruned_denied="A Grep or Glob rooted at or inside a .git or node_modules directory is denied: the raw-data check skips those directories, so it cannot rule out data/00_raw/ beneath this root. Pass a narrower path inside the project, such as src/, sql/ or skills/."
pruned_link_denied="A link below this Grep or Glob root leads into a .git or node_modules directory, which the raw-data check skips, so the guard cannot rule out data/00_raw/ there. Pass a narrower path inside the project that holds no such link, such as src/, sql/ or skills/."
deep_denied="A Grep glob or Glob pattern made only of wildcards, such as **/*, could reach data/00_raw/ here, because this root is deeper than the guard searches. Pass a narrower path inside the project, or a plain filter such as *.py."
tilde_denied="A path that starts with ~ cannot be checked safely, because the guard would read it as a name below the project and not as the home directory. Use an absolute path, or a path relative to the project."
lc() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }
# A tool that fails inside a command substitution leaves an empty string, and a check of an empty path or filter
# passes. These two wrappers deny instead (#626). Call them in the main shell only, never inside $( ).
tool_denied="The data-request guard could not run one of its own steps (a system tool such as awk or tr failed), so it denies this call. For a Grep or Glob, pass a narrower path inside the project, such as src/, sql/ or skills/. Otherwise try again."
lower() { # <text>: sets LOWER to the text in lower case
  LOWER="$(lc "$1")"
  [ -n "$LOWER" ] || [ -z "$1" ] || decide deny "$tool_denied"
}
NL='
'
# One rule decides every raw-data question. For each governing project, RAW_LEX is <project>/data/00_raw as
# written and RAW_PHYS is its physical path (resolved, even when 00_raw or data is a symlink).
#   Read target, Grep or Glob root  denied when its lexical OR physical path is at or under RAW_LEX or RAW_PHYS.
#   Grep or Glob root               also denied when it is an ancestor of RAW_LEX or RAW_PHYS, when a bounded search
#                                   under it finds a data/00_raw entry of ANY type, or when that search finds a
#                                   symbolic link whose resolved target is at, under or above a RAW_PHYS, holds
#                                   data/00_raw, or is one.
#   Grep or Glob root               is walked at its lexical path as well as its physical one, because the client
#                                   resolves .. lexically (W/lnk/.. means W) (#626).
#   Grep or Glob root               also denied when it has a .git or node_modules component, as written or after links
#                                   are resolved, because the walk prunes those directories (#626). The walk prunes only
#                                   a real directory of that name. A link of that name is resolved, and a link that
#                                   leads into such a directory is denied with its own text (pruned_link_denied).
#                                   A walk link named data (any case) is denied when its target holds 00_raw (#626).
#   Grep glob, Glob pattern         denied when a path segment of it could be 00_raw (GLOB_RAW_AWK below). A segment of
#                                   only wildcards after **/ (as in **/*), or a final **, is denied only when a walk
#                                   was cut short or found an entry at depth 7.
# Any check that fails or runs out of time denies: the supervisor at the top holds the deadline and the error trap.
# A path that starts with ~ is denied before any of this, because it cannot be resolved without the tool's own expansion
# (#626). A governing project is any directory, from the target's lexical and physical path and from the cwd up, that
# holds a data/00_raw entry of any type (a dangling link counts). A glob is checked as text because it can reach the
# directory from a root above it. It is expanded (braces), split into segments and matched against the name 00_raw,
# ignoring case and trailing blanks and dots. It is denied only when a segment after a data/ or **/ boundary, or a
# segment with a literal character at the start, could match that name. So *draw*.py and Drawing*.md pass;
# data/00_r[a]w/*, data/0?_raw/* and **/00_RAW/** do not. A final segment of only wildcards after **/ (as in **/*), or a
# final ** (as in ** or src/**), reaches every depth. It is held back (SOFT) for the depth-7 check below.
GLOB_RAW_AWK='
function gm(p, pi, s, si,   c, ch, k, e, start, cl, neg, hit, lo, hi) {
  while (pi <= length(p)) {
    c = substr(p, pi, 1)
    if (c == "*") {
      while (substr(p, pi + 1, 1) == "*") pi++
      pi++
      if (pi > length(p)) return 1
      for (k = si; k <= length(s) + 1; k++) if (gm(p, pi, s, k)) return 1
      return 0
    }
    if (si > length(s)) return 0
    ch = substr(s, si, 1)
    if (c == "?") { pi++; si++; continue }
    if (c == "\\") { c = substr(p, pi + 1, 1); pi += 2; if (c != ch) return 0; si++; continue }
    if (c == "[") {
      e = pi + 1; neg = 0
      if (substr(p, e, 1) == "!" || substr(p, e, 1) == "^") { neg = 1; e++ }
      start = e; cl = 0
      for (k = start + 1; k <= length(p); k++) if (substr(p, k, 1) == "]") { cl = k; break }
      if (cl == 0) { if (c != ch) return 0; pi++; si++; continue }
      hit = 0; k = start
      while (k < cl) {
        lo = substr(p, k, 1)
        if (substr(p, k + 1, 1) == "-" && k + 2 < cl) { hi = substr(p, k + 2, 1); if (ch >= lo && ch <= hi) hit = 1; k += 3 }
        else { if (ch == lo) hit = 1; k++ }
      }
      if (hit == neg) return 0
      pi = cl + 1; si++; continue
    }
    if (c != ch) return 0
    pi++; si++
  }
  return si > length(s)
}
function names(seg, target,   t) { t = seg; sub(/[ .]+$/, "", t); return gm(seg, 1, target, 1) || gm(t, 1, target, 1) }
function add(str) { if (++nout > 256) { over = 1; return } OUT[nout] = str }
function expand(str,   i, c, d, s, e, pre, inner, post, cur) {
  if (over) return
  s = index(str, "{")
  if (s == 0) { add(str); return }
  d = 0; e = 0
  for (i = s; i <= length(str); i++) { c = substr(str, i, 1); if (c == "{") d++; else if (c == "}") { d--; if (d == 0) { e = i; break } } }
  if (e == 0) { gsub(/[{}]/, "", str); add(str); return }
  pre = substr(str, 1, s - 1); inner = substr(str, s + 1, e - s - 1); post = substr(str, e + 1)
  d = 0; cur = ""
  for (i = 1; i <= length(inner); i++) {
    c = substr(inner, i, 1)
    if (c == "{") d++; else if (c == "}") d--
    if (c == "," && d == 0) { expand(pre cur post); cur = "" } else cur = cur c
  }
  expand(pre cur post)
}
function wild(x) { return x ~ /^\*+$/ }
function haslit(x,   i) { for (i = 1; i <= length(x); i++) if (index("*?[]{}!^,\\", substr(x, i, 1)) == 0) return 1; return 0 }
BEGIN {
  soft = 0
  f = tolower(ENVIRON["GLOB_TEXT"])
  if (index(f, "[:") || index(f, "[.") || index(f, "[=")) { print "DENY"; exit }
  g = f; gsub(/\\/, "", g)  # a backslash can hide the class opener (#626)
  if (index(g, "[:") || index(g, "[.") || index(g, "[=")) { print "DENY"; exit }
  sub(/^!+/, "", f)
  expand(f)
  if (over) { print "DENY"; exit }
  for (a = 1; a <= nout; a++) {
    n = split(OUT[a], parts, "/"); m = 0
    for (i = 1; i <= n; i++) if (parts[i] != "" && parts[i] != ".") seg[++m] = parts[i]
    for (i = 1; i <= m; i++) {
      sg = seg[i]; gsub(/\\/, "", sg)  # .\. is .. to a glob engine that reads a backslash as an escape (#626)
      # A brace can build .. from parts the text check cannot see (#626).
      if (seg[i] == ".." || sg == "..") { print "DENY"; exit }
      if (i == m && seg[i] ~ /^\*\*+$/) soft = 1  # a final ** reaches every depth, like **/* (#626)
      if (!names(seg[i], "00_raw")) continue
      if (i > 1) {
        if (seg[i - 1] == "**") { if (wild(seg[i])) soft = 1; else { print "DENY"; exit } }
        else if (names(seg[i - 1], "data")) { print "DENY"; exit }
      }
      else if (haslit(seg[i])) { print "DENY"; exit }
    }
    split("", seg)
  }
  print (soft ? "SOFT" : "OK")
}'
case "$tool" in
  Grep) filter="$(field .tool_input.glob)" || decide deny "$field_denied" ;;
  Glob) filter="$(field .tool_input.pattern)" || decide deny "$field_denied" ;;
  *) filter="" ;;
esac
soft_glob=false
if [ -n "$filter" ]; then
  lower "$filter"; filter_lc="$LOWER"
  filter_reason="A Grep glob or Glob pattern with a path segment that could be 00_raw (a literal, or a wildcard that can match it), with .., or starting at an absolute path could reach data/00_raw/, so it is denied. Pass a literal path under skills/ or src/ and a plain filter such as *.py."
  case "$filter_lc" in *..*|/*|'~'*) decide deny "$filter_reason" ;; esac
  # The client glob engine is unknown, and a backslash can build .. (as in .\./00_raw/*). Read the filter without its
  # backslashes too (#626).
  filter_nb="${filter_lc//\\/}"
  case "$filter_nb" in *..*|/*|'~'*) decide deny "$filter_reason" ;; esac
  # A segment made only of wildcards after **/ (as in **/*) names 00_raw only by chance. It is held back (SOFT) and
  # denied below only when the root walk shows data/00_raw is in reach or the walk did not cover the root.
  case "$(GLOB_TEXT="$filter_lc" awk "$GLOB_RAW_AWK" </dev/null 2>/dev/null)" in
    OK) ;;
    SOFT) soft_glob=true ;;
    *) decide deny "$filter_reason" ;;
  esac
fi
case "$tool" in Grep|Glob) [ -n "$path" ] || path="." ;; esac  # no path means the cwd
[ -n "$path" ] || decide deny "$field_denied"
# A file tool may expand a leading ~ to the home directory, but the checks below would read it as cwd/~/..., a name that
# does not exist. Deny it rather than guess (#626).
case "$path" in '~'*) decide deny "$tilde_denied" ;; esac
cwd="$(field .cwd)" || decide deny "$field_denied"
[ -n "$cwd" ] || cwd="$(pwd -P)"
case "$path" in /*) abs="$path" ;; *) abs="$cwd/$path" ;; esac
# Physical directory with every character kept: command substitution trims trailing newlines, so a sentinel
# protects the name. A newline anywhere in a resolved name is refused, because the line-based cleanup below
# could misread it. Sets PHYS.
physdir() {
  local o
  o="$(cd -P -- "$1" 2>/dev/null && pwd -P && printf x)" || return 1
  o="${o%x}"; PHYS="${o%$'\n'}"
  case "$PHYS" in *$'\n'*) decide deny "A resolved directory name contains a newline, so the guard cannot rule out data/00_raw/. Use a path without a newline." ;; esac
}
normalize_path() {
  awk -F/ '{ n=0; for (i=1;i<=NF;i++) { if ($i==""||$i==".") continue; if ($i=="..") { if (n>0) n--; continue }; p[++n]=$i }; o=""; for (i=1;i<=n;i++) o=o "/" p[i]; print (o==""?"/":o) }'
}
norm() { # <absolute path>: sets NORM to the path with . and .. removed. A result that is not absolute is a failed step.
  NORM="$(printf '%s\n' "$1" | normalize_path)"
  case "$NORM" in /*) ;; *) decide deny "$tool_denied" ;; esac
}
# Physical path of an absolute path: the existing parent via cd -P (so a ".." after a symlinked directory is
# followed on disk), then the final component's symlink chain, to its end. A loop or a chain over 20 hops is denied,
# never allowed, and so is a link that readlink cannot read. For a Grep or Glob, the time budget is checked before
# each hop, so a slow chain cannot run on past it (#626). A name that does not exist yet keeps its absent suffix.
# Sets RPHYS.
resolve_phys() {
  local p="$1" hops=0 parent suffix target
  while :; do
    parent="$(dirname "$p")"; suffix="$(basename "$p")"
    while [ ! -d "$parent" ] && [ "$parent" != / ]; do suffix="$(basename "$parent")/$suffix"; parent="$(dirname "$parent")"; done
    if physdir "$parent"; then p="$PHYS/$suffix"; else break; fi
    norm "$p"; p="$NORM"
    [ -L "$p" ] || break
    hops=$((hops + 1))
    [ "$hops" -le 20 ] || decide deny "Read guard could not resolve a symlink chain (loop or over 20 links), so it cannot rule out data/00_raw/. Read the non-symlink path."
    case "$tool" in Grep|Glob) [ "$SECONDS" -lt "$budget" ] || decide deny "$budget_denied" ;; esac
    target="$(readlink -- "$p" 2>/dev/null; printf x)"; target="${target%x}"; target="${target%$'\n'}"
    case "$target" in *$'\n'*) decide deny "A symlink target contains a newline, so the guard cannot rule out data/00_raw/. Read the non-symlink path." ;; esac
    # A link always has a target, so an empty answer means readlink failed. An unread link could lead anywhere.
    [ -n "$target" ] || decide deny "The guard could not read a symbolic link on this path, so it cannot rule out data/00_raw/. Use the non-symlink path."
    case "$target" in /*) p="$target" ;; *) p="$(dirname "$p")/$target" ;; esac
  done
  RPHYS="$p"
}
# <find arguments>: runs find inside what is left of the time budget and prints its NUL-separated entries. Then it
# prints the record :end when find exited with status 0, :budget when the time ran out (status 124 or above), or
# :error for any other status. find exits 1 when it cannot read a directory and skips that subtree, so only status 0
# proves that the walk read every directory. A name from find starts with the root, so it can never equal a record.
# The reader finishes a walk only on :end, because an old Bash may return the same status for a read timeout and for
# the end of the file. A timeout command, when it works, stops find itself. Without one the reader gives up on its
# own, and find ends on the closed pipe or finishes unseen. Call it only inside a process substitution: it drops
# stdin and stderr for good, so a straggler holds no pipe of the hook open.
bounded_find() {
  local rem=$((budget - SECONDS)) rc
  exec 2>/dev/null </dev/null
  [ "$rem" -gt 0 ] || { printf ':budget\0'; return 0; }
  if command -v timeout >/dev/null 2>&1 && timeout 1 true >/dev/null 2>&1; then
    timeout "$rem" find "$@"
  else
    find "$@"
  fi
  rc=$?
  if [ "$rc" -eq 0 ]; then printf ':end\0'; elif [ "$rc" -ge 124 ]; then printf ':budget\0'; else printf ':error\0'; fi
}
# <path>: the path has a component .git or node_modules, in any case (a case-insensitive volume finds the directory).
pruned_name() { lower "$1"; case "/$LOWER/" in */.git/*|*/node_modules/*) return 0 ;; esac; return 1; }
# <dir>: one bounded walk below dir. Denies on a data/00_raw entry, on a link that leads to, into, above or next to
# raw data, and on an unfinished walk. A link that leads to a directory queues that directory (queue_dir).
walk_dir() {
  local walk_done=false rem late entry read_rc target
  while :; do
    rem=$((budget - SECONDS)); late=false
    # Budget spent: one last 1 s read (whole seconds only, for Bash 3.2) to see an end of list that already
    # arrived. SECONDS has whole-second steps, so the last ordinary read can end up to 1 s after the budget and
    # this read adds 1 s: budget + 2 s at worst. The budget cap of 7 keeps that at about 9 s, inside the 10 s
    # hook timeout. Only the record :end then means the walk is done.
    if [ "$rem" -le 0 ]; then rem=1; late=true; fi
    IFS= read -r -d '' -t "$rem" entry; read_rc=$?
    # The walk is finished only by the record :end, read with status 0. Any other way out leaves walk_done false:
    # a failed read (end of file or timeout, which an old Bash cannot tell apart), a half record, or a late read
    # that returns anything else.
    if [ "$read_rc" -ne 0 ]; then break; fi
    if [ "$entry" = :end ]; then walk_done=true; break; fi
    case "$entry" in :budget) decide deny "$budget_denied" ;; :error) decide deny "$walk_error_denied" ;; esac
    if [ "$late" = true ]; then break; fi
    # resolve_phys and normalize_path work line by line, so a name with a newline cannot be resolved. Fail closed.
    case "$entry" in *$'\n'*) decide deny "$newline_denied" ;; esac
    case "$entry" in */[dD][aA][tT][aA]/00_[rR][aA][wW]) decide deny "$above_denied" ;; esac
    links=$((links + 1))
    [ "$links" -le 200 ] || decide deny "$budget_denied"
    resolve_phys "$entry"; target="$RPHYS"
    case "$target" in */[dD][aA][tT][aA]/00_[rR][aA][wW]|*/[dD][aA][tT][aA]/00_[rR][aA][wW]/*) decide deny "$above_denied" ;; esac
    if [ -d "$target" ]; then
      if [ -e "$target/data/00_raw" ] || [ -L "$target/data/00_raw" ]; then decide deny "$above_denied"; fi
      case "$target" in */[dD][aA][tT][aA]) if [ -e "$target/00_raw" ] || [ -L "$target/00_raw" ]; then decide deny "$above_denied"; fi ;; esac
      # A link that is itself named data (any case) acts as the data directory of its project, whatever its target is
      # called.
      case "${entry##*/}" in
        [dD][aA][tT][aA])
          for raw_name in "$target"/00_[rR][aA][wW]; do
            if [ -e "$raw_name" ] || [ -L "$raw_name" ]; then decide deny "$above_denied"; fi
          done ;;
      esac
    fi
    while IFS= read -r r; do
      [ -n "$r" ] || continue
      if under "$target" "$r" || under "$r" "$target"; then decide deny "$above_denied"; fi
    done <<EOF
$raws
EOF
    if [ -d "$target" ]; then
      ! pruned_name "$target" || decide deny "$pruned_link_denied"  # its own walk would prune its start
      queue_dir "$target"
    fi
  done < <(bounded_find "$1" -maxdepth 6 \( \( -name .git -o -name node_modules \) ! -type l \) -prune -o \( \( -iname 00_raw -ipath '*/data/00_raw' \) -o -type l \) -print0)
  # The loop also ends on a spent budget or a failed read. Only the :end record counts as a finished walk, so a
  # walk that completed just as the clock ticked over is not denied (SECONDS has whole-second steps).
  [ "$walk_done" = true ] || decide deny "$budget_denied"
}
# <dir>: queues a linked directory for its own walk, unless that exact directory was already walked or queued. A
# directory below one that was walked is not skipped, because a walk covers only 6 levels from its own start, so a link
# into the tree can reach what that walk could not (#626). The cap of 201 walks (the start and one per link) and this
# list bound a loop of links.
queue_dir() {
  local q
  while IFS= read -r q; do
    [ -n "$q" ] || continue
    [ "$1" != "$q" ] || return 0
  done <<EOF
$walk_seen
EOF
  walk_seen="$walk_seen$1$NL"; walk_queue="$walk_queue$1$NL"
}
# <dir>: the depth-7 backstop for a wildcard-only glob. Nothing at depth 7 only if the first record is :end. :budget,
# :error or a failed read (end of file or timeout, which an old Bash cannot tell apart) is unfinished. Any other
# first record is a real path at depth 7. No root at or inside .git or node_modules gets here, so the exclusions
# below only skip those directories when the walk starts above them.
deep_check() {
  local rem read_rc deep
  rem=$((budget - SECONDS))
  [ "$rem" -gt 0 ] || decide deny "$budget_denied"
  IFS= read -r -d '' -t "$rem" deep < <(bounded_find "$1" -mindepth 7 -maxdepth 7 ! -path '*/.git/*' ! -path '*/node_modules/*' -print0); read_rc=$?
  [ "$read_rc" -eq 0 ] || decide deny "$budget_denied"
  case "$deep" in
    :end) ;;
    *:budget) decide deny "$budget_denied" ;;  # also half a path joined to :budget: a deny either way
    :error) decide deny "$walk_error_denied" ;;  # exact: a path that ends in :error is a real path, not a record
    *) decide deny "$deep_denied" ;;
  esac
}
under() { case "$1/" in "${2%/}/"*) return 0 ;; esac; return 1; }  # <path> <dir>: the path is the dir or is below it
case "$tool" in Read|Grep|Glob|Write|Edit|NotebookEdit)
  # Researcher-supplied cohort files live under data/00_raw/ (DVC, gitignored) and hold identifiers. The runner
  # loads them at run time; an agent never reads one. Covers the Read tool and Grep and Glob (root and filter);
  # Bash is the scaffold child's hook. Write, Edit and NotebookEdit are denied there too (#647): an Edit shows lines of the
  # file in its result, a NotebookEdit changes a supplied file and needs a prior Read, which is denied here, and a write
  # replaces a supplied file. Only the target path is checked for them. A write tool outside data/00_raw/ goes on to
  # the SQL Review rules below.
  # The path cleanup reads one line at a time, so a newline inside a path could hide data/00_raw/. Fail closed.
  case "$abs$cwd" in *$'\n'*) decide deny "The path or working directory contains a newline, so the guard cannot rule out data/00_raw/. Use a path without a newline." ;; esac
  norm "$abs"; raw_lexical="$NORM"
  resolve_phys "$abs"; raw_physical="$RPHYS"
  norm "$cwd"; cwd_lexical="$NORM"
  cwd_physical="$cwd_lexical"; ! physdir "$cwd_lexical" || cwd_physical="$PHYS"
  # The governing projects: each directory, from the target and from the cwd up, that holds data/00_raw.
  projects=""
  for start in "$raw_lexical" "$raw_physical" "$cwd_lexical" "$cwd_physical"; do
    d="$start"
    while :; do
      if [ -e "$d/data/00_raw" ] || [ -L "$d/data/00_raw" ]; then
        case "$NL$projects" in *"$NL$d$NL"*) ;; *) projects="$projects$d$NL" ;; esac
      fi
      [ -n "$d" ] && [ "$d" != / ] || break
      d="${d%/*}"; [ -n "$d" ] || d=/
    done
  done
  raws=""  # RAW_LEX and RAW_PHYS of every project, one per line
  while IFS= read -r d; do
    [ -n "$d" ] || continue
    resolve_phys "${d%/}/data/00_raw"
    raws="$raws${d%/}/data/00_raw$NL$RPHYS$NL"
  done <<EOF
$projects
EOF
  in_raw=false
  while IFS= read -r r; do
    [ -n "$r" ] || continue
    if under "$raw_lexical" "$r" || under "$raw_physical" "$r"; then in_raw=true; fi
  done <<EOF
$raws
EOF
  # The textual rule covers a project the walk cannot see (a directory that does not exist yet). It is
  # case-insensitive, since a case-insensitive volume resolves data/00_RAW to the real directory.
  for candidate in "$raw_lexical" "$raw_physical"; do
    case "$candidate" in */[dD][aA][tT][aA]/00_[rR][aA][wW]|*/[dD][aA][tT][aA]/00_[rR][aA][wW]/*) in_raw=true ;; esac
  done
  if [ "$in_raw" = true ]; then
    case "$tool" in Write|Edit|NotebookEdit) decide deny "$raw_write_denied" ;; esac
    # DVC pointers and ignore rules hold hashes and rules, not values, so a Read of a genuine one passes. The name
    # alone proves nothing: it must be a regular, non-symlink, small file whose content looks like what it
    # claims. Grep and Glob never pass by suffix.
    ok=false
    case "$(lc "$(basename "$raw_lexical")")" in
      *.dvc|.gitignore)
        if [ "$tool" = Read ] && [ -f "$raw_physical" ] && [ ! -L "$abs" ] && [ ! -L "$raw_lexical" ] &&
           [ "$(basename "$raw_lexical")" = "$(basename "$raw_physical")" ]; then
          size="$(wc -c < "$raw_physical" 2>/dev/null | tr -d ' ')"
          if [ -n "$size" ] && [ "$size" -le 65536 ]; then
            case "$raw_physical" in
              */.gitignore) ok=true ;;
              *) if grep -Eq '^outs:[[:space:]]*$' "$raw_physical" &&
                    grep -Eq '^[[:space:]-]*path:' "$raw_physical" &&
                    grep -Eq '^[[:space:]-]*(md5|hash|etag):' "$raw_physical" &&
                    ! grep -Evq '^([[:space:]]*(#.*)?|[A-Za-z_0-9]+:[[:space:]]*[^[:space:]]*|[[:space:]-]+[A-Za-z_0-9]+:[[:space:]]*[^[:space:]].*|[[:space:]]+[A-Za-z_0-9]+:[[:space:]]*)$' "$raw_physical"; then ok=true; fi ;;
            esac
          fi
        fi ;;
    esac
    [ "$ok" = true ] || decide deny "$raw_denied"
    exit 0
  fi
  if [ "$tool" = Grep ] || [ "$tool" = Glob ]; then
    # The walk below prunes .git and node_modules, because walking them would use up the budget. A root at or inside
    # one of them would prune its own start, read nothing and pass, and the depth-7 check skips every path inside
    # them. So a root that has a .git or node_modules component, as written or after links are resolved, is denied.
    for candidate in "$abs" "$raw_lexical" "$raw_physical"; do
      ! pruned_name "$candidate" || decide deny "$pruned_denied"
    done
    # The root is above data/00_raw/: the project root, data/, a parent, or the directory above a symlinked
    # 00_raw's real files.
    while IFS= read -r r; do
      [ -n "$r" ] || continue
      if under "$r" "$raw_lexical" || under "$r" "$raw_physical"; then decide deny "$above_denied"; fi
    done <<EOF
$raws
EOF
    # A root further above a project that is not on the cwd chain would pass the checks above, so look beneath the root,
    # to a fixed depth that keeps the guard fast: 6 levels cover a project up to 4 directories below the root. A root
    # higher than that is not searched deeper, which is the stated limit. One walk lists every data/00_raw entry of any
    # type (a directory, a file, a link) and every symbolic link, and a link is resolved. A link that leads to a
    # directory queues that directory for a walk of its own, to the same depth, unless that exact directory was already
    # walked or queued, so a chain of links is followed to its end. A link into a directory below one already walked is
    # still walked, because a walk reaches only 6 levels (#626). More than 200 links or 201 walks is refused, because
    # the guard cannot check them all quickly. Each walk after the first comes from a link, so the link cap bounds the
    # walks. The walks and the link resolution share the time budget set at the top. When it runs out the guard denies,
    # because a hook that runs past the Claude Code timeout can let the tool call through.
    if [ -d "$raw_physical" ]; then
      links=0; walks=0
      walk_seen="$raw_physical$NL"; walk_queue="$raw_physical$NL"
      # The client resolves .. lexically, so a root such as W/lnk/.. means W, while the physical path is the parent of
      # the link target. The root as written is walked too, so what lies below W is checked (#626).
      if [ "$raw_lexical" != "$raw_physical" ] && [ -d "$raw_lexical" ]; then queue_dir "$raw_lexical"; fi
      while [ -n "$walk_queue" ]; do
        dir="${walk_queue%%"$NL"*}"; walk_queue="${walk_queue#*"$NL"}"
        walks=$((walks + 1))
        [ "$walks" -le 201 ] || decide deny "$budget_denied"
        walk_dir "$dir"
        # A wildcard-only glob such as **/* passes when the walk found no data/00_raw entry or link and reached every
        # level. An entry 7 levels down means the walk stopped short, so the glob is denied.
        [ "$soft_glob" = false ] || deep_check "$dir"
      done
    fi
  fi
  case "$tool" in Write|Edit|NotebookEdit) ;; *) exit 0 ;; esac ;;
esac
# ASCII case fold into FOLD. tr is the only tool used, so Bash 3.2 works. A failed or empty tr would leave FOLD empty and
# every case below would fall to its allow arm, so the result must be non-empty and as long as the input (#563, #632).
fold() { # <value>
  FOLD="$(printf '%s' "$1" | LC_ALL=C tr 'A-Z' 'a-z')" && [ "${#FOLD}" -eq "${#1}" ] ||
    decide deny "SQL Review guard could not fold the destination path case, so it denies this call. Check that tr works, then try again."
}
# Resolve existing parents before lexical cleanup: aliases can lead into .sqlreview,
# and symlink/.. must follow filesystem semantics. Keep absent suffixes for new files.
lexical_abs="$abs"
[ ! -L "$abs" ] || decide deny "SQL Review guard cannot validate a symlink file alias. Use the non-symlink destination path."
parent="$(dirname "$abs")"; suffix="$(basename "$abs")"
while [ ! -d "$parent" ] && [ "$parent" != / ]; do
  suffix="$(basename "$parent")/$suffix"
  parent="$(dirname "$parent")"
done
physdir "$parent" ||
  decide deny "SQL Review guard cannot resolve the destination's existing parent directory."
physical_parent="$PHYS"
abs="$physical_parent/$suffix"
# Collapse absent suffixes. Physical protection wins; retain lexical protection
# too when .sqlreview itself points outside the child.
norm "$abs"; abs="$NORM"
norm "$lexical_abs"; lexical_abs="$NORM"
# The store directory name is matched with ASCII case folded (#563): on a volume that ignores case, .SQLREVIEW is the
# store. A record written there is refused below with a rule message, because the store reads lower-case names only.
fold "$abs"; abs_l="$FOLD"
case "$abs_l" in
  */.sqlreview/*) ;;
  *) fold "$lexical_abs"; lexical_l="$FOLD"
     case "$lexical_l" in */.sqlreview/*) abs="$lexical_abs"; abs_l="$lexical_l" ;; esac ;;
esac
# A store directory name with a trailing dot or blank names the same directory on such a volume, and matches no arm below.
store_alias_re='/[.]sqlreview[ .]+/'
if [[ "$abs_l" =~ $store_alias_re ]]; then
  decide deny "Refused: the store directory name may not end in a dot or blank, which some volumes ignore. Use the plain name."
fi
# Resolve once for both ledger coverage and authoritative record validation.
here="$(cd "$(dirname "$0")" 2>/dev/null && pwd -P)"
checker=""
for c in "${CLAUDE_PLUGIN_ROOT:-/nonexistent}/skills/setup/scripts/sqlreview.sh" \
         "$here/../skills/setup/scripts/sqlreview.sh" \
         "$here/../skills/data-request-setup/scripts/sqlreview.sh"; do
  [ -f "$c" ] && { checker="$c"; break; }
done
# Experimental narrow direct-call detector. Default off, including schema-1 configs.
case "$abs" in
  *.py|*.sql)
    project="$(dirname "$abs")"
    while [ "$project" != / ] && [ ! -d "$project/.sqlreview" ]; do project="$(dirname "$project")"; done
    if command -v jq >/dev/null 2>&1 &&
       jq -e '.guard.require_lift_for_string_sql == true' "$project/.sqlreview/config.json" >/dev/null 2>&1; then
      if [ "$tool" = Write ]; then proposed="$(field .tool_input.content)"; else proposed="$(field .tool_input.new_string)"; fi
      if printf '%s\n' "$proposed" | grep -Ei '(execute|executemany|query|read_sql)[[:space:]]*\(' |
         grep -Ei '(select|with|insert|update|delete|merge)[[:space:]]' |
         grep -Eq "\\([[:space:]]*([fF][rR]?|[rR][fF])[\"']|[\"'][[:space:]]*\\+"; then
        [ -n "$checker" ] || decide deny "Lift guard cannot find sqlreview.sh; reinstall the data-request plugin."
        covered=false
        for ledger in "$project"/.sqlreview/reviews/*/lifts.json; do
          [ -f "$ledger" ] && [ ! -L "$ledger" ] || continue
          bash "$checker" check "$ledger" >/dev/null 2>&1 || continue
          if jq -e --arg slug "$(basename "$(dirname "$ledger")")" --arg p "${abs#"$project"/}" '.slug == $slug and any(.lifts[]; .workaround.file == $p and
            (.status == "candidate" or .status == "confirmed" or .status == "filed" or .status == "released" or .status == "recomposed"))' "$ledger" >/dev/null; then covered=true; break; fi
        done
        [ "$covered" = true ] || decide deny "Record a pinned-library lift candidate for ${abs#"$project"/} before string-built SQL. Publish the pipeline ledger with sqlreview.sh publish <slug> lifts <draft>."
      fi
    fi ;;
esac
case "$abs_l" in
  */.sqlreview/*)
    # The folded copy has the same length, so the tail of the original path is the part after the store directory.
    rel_l="${abs_l##*/.sqlreview/}"
    rel="${abs:$((${#abs} - ${#rel_l}))}"
    store_dir="${abs%"$rel"}"
    case "$store_dir" in */.sqlreview/) store_exact=1 ;; *) store_exact=0 ;; esac ;;
  *) exit 0 ;;
esac
# Same for the first directory under the store.
case "$rel" in
  */*) rel_dir="${rel%%/*}"
       case "$rel_dir" in *[" ."]) decide deny "Refused: a directory name under the store may not end in a dot or blank, which some volumes ignore. Use the plain name." ;; esac ;;
esac
# Some volumes ignore trailing blanks and dots, so review.json. and "review.json " name review.json there. Trim them
# from the whole name once, so every check below (the SQL and table files, and each authoritative document) sees the
# same name.
while :; do case "$rel" in *[" ."]) rel="${rel%?}" ;; *) break ;; esac; done

# The store holds JSON records, never SQL or tabular copies (#505). Fold case, then refuse a SQL or table file
# anywhere except under templates/.
fold "${rel##*/}"; rel_name="$FOLD"
case "$rel_name" in
  *.sql|*.csv|*.tsv|*.parquet|*.xlsx|*.xls)
    fold "$rel"
    case "$FOLD" in
      templates/*) ;;
      reviews/*/source.sql|reviews/*/scope.source.sql|reviews/*/history/*.sql)
        decide deny "$rel is a legacy SQL snapshot path. Store hashes and committed source provenance in the review JSON; use sqlreview.sh materialize for temporary SQL outside the repository." ;;
      *) decide deny "$rel is a SQL or table file. The SQL Review store holds JSON records, hashes and commits only. Keep SQL in the request repository, use sqlreview.sh materialize for temporary SQL outside it, and never store extract output here." ;;
    esac ;;
esac
# The store reads lower-case record names only (#563). Switch on a folded copy of the path and keep the original for
# messages and slug extraction. A record-shaped name in another case is denied by rule, not validated, because a
# validated write would be allowed and then ignored by the store. Only the fixed names are folded: a slug, a tag and
# the stem of an amendment record keep their case (the amendment name rule checks the stem).
fold "$rel"; rel_fold="$FOLD"
rel_first="${rel%%/*}"; rel_base="${rel##*/}"
canon_miss=0
[ "$store_exact" = 1 ] || canon_miss=1
fold "$rel_first"; [ "$FOLD" = "$rel_first" ] || canon_miss=1
case "$rel_fold" in
  amendments/*) ;;
  *) fold "$rel_base"; [ "$FOLD" = "$rel_base" ] || canon_miss=1 ;;
esac
if [ "$canon_miss" = 1 ]; then
  # Keep this list in step with the record arms below.
  case "$rel_fold" in
    ledger.json|config.json) canon="$rel_fold" ;;
    reviews/*/review.md|reviews/*/scope.md|reviews/*/lifts.md|reviews/*/questions.json|reviews/*/lifts.json|reviews/*/review.json|reviews/*/scope.json|reviews/*/explain.json)
      canon="reviews/<slug>/${rel_fold##*/}" ;;
    releases/*/release.md|releases/*/release.json) canon="releases/<tag>/${rel_fold##*/}" ;;
    amendments/*.json) canon="amendments/<request>.json" ;;
    *) canon="" ;;
  esac
  [ -z "$canon" ] || decide deny "Refused: record file names are lower case: write $canon. The store reads lower-case names only."
fi

case "$rel_fold" in
  ledger.json)
    decide deny "Triage ledger entries require validated atomic publication. Use sqlreview.sh ledger set <ticket> <entry.json>; direct Write/Edit of .sqlreview/ledger.json can corrupt other tickets." ;;
  config.json)
    decide ask "Editing .sqlreview/config.json directly bypasses the setup flow. Use /data-request:setup — on an initialised project it shows the per-file delta and applies only what the human confirms." ;;
  reviews/*/review.md|reviews/*/scope.md|reviews/*/lifts.md)
    decide deny "$rel is rendered markdown — never hand-write it. Update reviews/<slug>/$(basename "${rel%.md}").json (whole-file Write, so the guard can validate it) and re-render: S=\${CLAUDE_PLUGIN_ROOT}/skills/setup/scripts; bash \"\$S/sqlreview.sh\" render <slug> $(basename "${rel%.md}")" ;;
  reviews/*/questions.json)
    decide deny "Question stores require identity and closure-history checks. Write questions.draft.json, then run sqlreview.sh publish-questions <slug> <draft>." ;;
  reviews/*/lifts.json)
    decide deny "Lift ledgers require publication checks. Write lifts.draft.json, then run sqlreview.sh publish <slug> lifts <draft> to validate evidence revisions and lifecycle transitions." ;;
  reviews/*/review.json|reviews/*/scope.json)
    ;;  # validated below
  reviews/*/explain.json)
    # The walkthrough state marker is committed, so its analyst identity is checked (#419).
    [ "$tool" = "Write" ] || decide deny "$rel records who ran the walkthrough and is checked as a whole. Write the complete file instead of an Edit fragment."
    [ -n "$checker" ] || decide deny "SQL Review guard cannot find sqlreview.sh, so it cannot check $rel. Reinstall data-request@rdl-agent-extensions before writing it."
    command -v jq >/dev/null 2>&1 || decide deny "$rel is checked with jq, which is not installed. Install jq (>= 1.6) before writing it."
    out="$(field .tool_input.content | jq -r -L "$(dirname "$checker")" 'include "sqlreview-identity"; identity_violations' 2>/dev/null)" ||
      decide deny "$rel is not valid JSON, or the identity check could not read it. Write the complete explain.json as one JSON object."
    [ -z "$out" ] || decide deny "$rel rejected: $(printf '%s' "$out" | tr '\n' ';' | sed 's/;$//'). Record the analyst by GitHub login, else git config user.name; never user.email. If neither is available, ask."
    exit 0 ;;
  releases/*/release.md)
    decide deny "$rel is the rendered release body — never hand-write it. Update releases/<tag>/release.json (whole-file Write) and re-render it with release.sh render: S=\${CLAUDE_PLUGIN_ROOT}/skills/setup/scripts; bash \"\$S/release.sh\" render <record> > <body>" ;;
  releases/*/release.json)
    # The analyst's release record (#407): validated whole, like a review.
    [ "$tool" = "Write" ] || decide deny "$rel is the analyst's release record: it is validated as a whole. Write the complete file instead of an Edit fragment."
    [ -n "$checker" ] || decide deny "SQL Review guard cannot find sqlreview.sh, so it cannot find release.sh next to it. Reinstall data-request@rdl-agent-extensions before writing $rel."
    command -v jq >/dev/null 2>&1 || decide deny "Release records are validated with jq, which is not installed. Install jq (>= 1.6) before writing $rel."
    content="$(field .tool_input.content)"
    # Content that is not exactly one JSON value gets a content diagnostic, so a jq parse failure below is a real error.
    printf '%s' "$content" | jq -se 'length == 1' >/dev/null 2>&1 ||
      decide deny "$rel has content that is empty or not valid JSON, so the guard cannot check it. Write the complete record as one JSON object."
    # The check compares each cited review revision with the current records of this record's own project (#589).
    # The root is the part before the FIRST /.sqlreview/, so a nested .sqlreview segment cannot move it.
    release_root="${abs%%/.sqlreview/*}"
    [ -d "$release_root/.sqlreview" ] ||
      decide deny "$rel has no project root: $release_root has no .sqlreview directory, so release.sh cannot compare the claims with the reviews. Write the record under the project that holds .sqlreview/reviews/."
    out="$(printf '%s' "$content" | SQLREVIEW_ROOT="$release_root" bash "$(dirname "$checker")/release.sh" check --stdin 2>&1)" ||
      decide deny "$rel rejected by release.sh check: $(printf '%s' "$out" | tr '\n' ';' | sed 's/;$//'). Put each claim to the analyst via AskUserQuestion and record decided_by and decided_at only from an answered question; keep status draft while any claim is pending or any question is open."
    # A write that makes the record approved must name the release candidate as its commit (#608). release.sh candidate
    # applies the rule: HEAD, the commit of the record's own tag, the upstream tip of the current branch, or the remote
    # default branch tip, each an ancestor of HEAD. The tip of any other remote-tracking branch is refused, because the
    # release skill reads the candidate with git show and never checks it out, and an older commit would compare the
    # claims with older reviews and hide a stale claim. A record that is already approved on disk keeps the ancestor rule
    # only while the write leaves its commit and claims unchanged, so a published record stays valid after later review
    # revisions. A write that changes either one is a new approval and takes the candidate rule.
    head_rule=0
    # Status 0 means approved, 1 means not approved, and any other status is an error, which denies (#626).
    rc=0
    printf '%s' "$content" | jq -e 'type == "object" and .status == "approved"' >/dev/null 2>&1 || rc=$?
    case "$rc" in 0|1) ;; *) decide deny "$check_error_denied" ;; esac
    if [ "$rc" = 0 ]; then
      if [ -f "$abs" ] && jq -e 'type == "object" and .status == "approved"' "$abs" >/dev/null 2>&1; then
        new_id="$(printf '%s' "$content" | jq -S -c '[.commit, .claims]' 2>/dev/null)"
        old_id="$(jq -S -c '[.commit, .claims]' "$abs" 2>/dev/null)"
        [ "$new_id" = "$old_id" ] || head_rule=1
      else
        head_rule=1
      fi
    fi
    if [ "$head_rule" = 1 ]; then
      # Any status other than 0 denies: exit 4 is a refusal, and any other status is an error (#626).
      out="$(printf '%s' "$content" | SQLREVIEW_ROOT="$release_root" bash "$(dirname "$checker")/release.sh" candidate --stdin 2>&1)" ||
        decide deny "$rel rejected by release.sh candidate: $(printf '%s' "$out" | tr '\n' ';' | sed 's/;$//'). Fix the cause it names, or keep status draft."
    fi
    expected_tag="${rel#releases/}"; expected_tag="${expected_tag%/*}"
    printf '%s' "$content" | jq -e --arg t "$expected_tag" '.tag == $t' >/dev/null ||
      decide deny "The record's tag must match its directory: releases/$expected_tag/."
    exit 0 ;;
  amendments/*.json)
    # The amendment part-state record (#534) holds a release while a part is handed off, so it is
    # validated whole, like the other review documents. The reason names fields and rules only, and
    # never the path: the record name is not checked until release.sh amend-check checks it, with the
    # same rule that the release hold and status use (sr_amend_name_ok).
    # The store reads lower-case .json only, and the release hold treats another case as a bad record (#563).
    # The reason names the rule and never the path.
    case "$rel" in *.json) ;; *) decide deny "An amendment record file must end in lower-case .json: the record file extension must be lower-case .json. Write amendments/<request>.json." ;; esac
    [ "$tool" = "Write" ] || decide deny "An amendment part-state record (.sqlreview/amendments/<request>.json) is validated as a whole. Write the complete file instead of an Edit fragment."
    name="${rel#amendments/}"; name="${name%.json}"
    [ -n "$checker" ] || decide deny "SQL Review guard cannot find sqlreview.sh, so it cannot find release.sh next to it. Reinstall data-request@rdl-agent-extensions before writing an amendment record."
    command -v jq >/dev/null 2>&1 || decide deny "Amendment records are validated with jq, which is not installed. Install jq (>= 1.6) before writing an amendment record."
    out="$(field .tool_input.content | bash "$(dirname "$checker")/release.sh" amend-check --stdin --name "$name" 2>/dev/null)" ||
      decide deny "The amendment record (.sqlreview/amendments/<request>.json) was rejected by release.sh amend-check: $(printf '%s' "$out" | tr '\n' ';' | sed 's/;$//'). Write schemaVersion 1, kind amendment (when present) and parts with a unique id P<n> and a status done (with commit), handed off or withdrawn (with reason)."
    exit 0 ;;
  *) exit 0 ;;
esac

if [ "$tool" != "Write" ]; then  # an Edit or a NotebookEdit is a fragment
  decide deny "$rel is an authoritative SQL Review document: it is validated as a whole (every assumption and limitation must carry a confirmation record). Write the complete file instead of an Edit fragment."
fi

[ -n "$checker" ] || decide deny "SQL Review guard cannot find sqlreview.sh (looked under \${CLAUDE_PLUGIN_ROOT}/skills/setup/scripts/ and next to this hook). The plugin install is incomplete — reinstall data-request@rdl-agent-extensions before writing $rel."
command -v jq >/dev/null 2>&1 || decide deny "SQL Review documents are validated with jq, which is not installed. Install jq (>= 1.6) before writing $rel."

content="$(field .tool_input.content)"
# Content that is not exactly one JSON value gets a content diagnostic, so a jq parse failure below is a real error.
printf '%s' "$content" | jq -se 'length == 1' >/dev/null 2>&1 ||
  decide deny "$rel has content that is empty or not valid JSON, so the guard cannot check it. Write the complete record as one JSON object."
# These two jq tests yield true or false for any JSON content, so status 0 is a problem, 1 is clean and any other status
# is an error, which denies (#626).
rc=0
printf '%s' "$content" | jq -e 'type == "object" and .kind == "review" and any((.limitations | arrays | .[]); type == "object" and has("lift_id"))' >/dev/null 2>&1 || rc=$?
verdict "$rc" 1 "Review limitations linked to lifts require ledger consistency checks. Write review.draft.json, then run sqlreview.sh publish <slug> review <draft>."
# A criteria_status row that claims a carry (carried_from_revision or carried_basis) is proven the same way. The shape
# check below cannot see the previous revision or the analyst's sidecar, which publish reads, so a direct Write is denied.
rc=0
printf '%s' "$content" | jq -e 'type == "object" and (any((.assumptions, .limitations | arrays | .[]); type == "object" and .carried_from_revision != null)
    or any(.criteria_status | arrays | .[]; type == "object" and (.carried_from_revision != null or .carried_basis != null)))' >/dev/null 2>&1 || rc=$?
verdict "$rc" 1 "Carried confirmations (carried_from_revision or carried_basis on an assumption, a limitation or a criteria_status row) must be proven against the previous revision and the analyst intake. Write $(basename "${rel%.json}").draft.json, then run sqlreview.sh publish <slug> $(basename "${rel%.json}") <draft>."
out="$(printf '%s' "$content" | bash "$checker" check --stdin 2>&1)"; rc=$?
if [ "$rc" -eq 0 ]; then
  expected_slug="${rel#reviews/}"; expected_slug="${expected_slug%/*}"
  expected_kind="$(basename "${rel%.json}")"
  printf '%s' "$content" | jq -e --arg s "$expected_slug" --arg k "$expected_kind" '.slug == $s and .kind == $k' >/dev/null || decide deny "Document slug/kind must match its destination."
  exit 0
fi
decide deny "$rel rejected by sqlreview.sh check: $(printf '%s' "$out" | tr '\n' ';' | sed 's/;$//'). Every assumption and limitation must be put to the human via AskUserQuestion and written with status=confirmed, confirmed_by, confirmed_at and confirmed_revision equal to the document revision. Keep unconfirmed candidates in reviews/<slug>/$(basename "${rel%.json}").draft.json instead."
