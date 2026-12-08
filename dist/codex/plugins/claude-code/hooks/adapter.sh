#!/usr/bin/env bash
# Native Codex event adapter for canonical command hooks. No network/model calls.
mode="${1:?hook mode required}"
# Fail closed for the guard modes (#631). Codex before 0.173.0 has no onFailure setting, and on any version without
# "onFailure": "block" a hook that times out, exits with a status other than 0 or 2, or prints invalid output lets the
# tool call run. So for a guard mode this supervisor runs the adapter below as a worker (this script with the
# --adapter-worker flag) in its own process group, and it alone writes to the hook's stdout. It prints a fixed deny,
# with no jq, when the worker does not finish within the deadline (9 s, inside the 10 s hook timeout), exits with a
# status other than 0, or stops before it reports. The worker's own output passes on only after it exits with status 0.
# The guard's own watchdog (8 s) normally decides first.
if [ "${2:-}" != --adapter-worker ]; then
  case "$mode" in
    redhat-docs-guard|data-request-guard)
      ad_said=""
      ad_deny() { # <reason>: prints the deny once. A reason holds no quote or backslash.
        [ -z "$ad_said" ] || return 0
        ad_said=deny
        printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' "$1"
      }
      ad_late="The Codex hook adapter did not finish its checks within 9 seconds, so it denies this call. Try again, or use a narrower path inside the project."
      ad_error="The Codex hook adapter stopped with an internal error, so it denies this call. Check that bash and jq work, then try again."
      trap 'ad_deny "$ad_error"' EXIT
      SECONDS=0
      exec 5<&0
      exec 3< <(exec 2>/dev/null; set -m; "${BASH:-bash}" "$0" "$mode" --adapter-worker <&5 5<&- & printf '%s\n' "$!"
                wait "$!"; printf ':rc:%s\n' "$?") 5<&-
      ad_pid=""; IFS= read -r -t 9 ad_pid <&3 || ad_pid=""
      case "$ad_pid" in ''|*[!0-9]*) exit 0 ;; esac  # the EXIT trap denies
      ad_out=""; ad_rc=""
      while :; do
        ad_rem=$((9 - SECONDS))
        [ "$ad_rem" -gt 0 ] || break
        IFS= read -r -t "$ad_rem" ad_line <&3 || break
        case "$ad_line" in :rc:*) ad_rc="${ad_line#:rc:}"; break ;; esac
        ad_out="$ad_out$ad_line
"
      done
      exec 3<&-
      if [ -z "$ad_rc" ]; then
        kill -KILL -- "-$ad_pid" 2>/dev/null || kill -KILL "$ad_pid" 2>/dev/null
        [ "$SECONDS" -lt 9 ] || ad_deny "$ad_late"
        exit 0  # the EXIT trap denies when nothing was printed
      fi
      [ "$ad_rc" = 0 ] || exit 0  # the EXIT trap denies
      ad_said=worker
      [ -z "$ad_out" ] || printf '%s' "$ad_out"
      exit 0 ;;
  esac
fi
set -euo pipefail
root="${PLUGIN_ROOT:-$(cd "$(dirname "$0")/.." && pwd -P)}"
# Only the adapter translates the legacy implementation's private environment.
export CLAUDE_PLUGIN_ROOT="$root"
if ! command -v jq >/dev/null 2>&1; then
  case "$mode" in
    redhat-docs-guard|data-request-guard)
      printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"This guard requires jq >=1.6. Install jq before retrying."}}' ;;
  esac
  exit 0
fi
input="$(cat)"
if ! printf '%s' "$input" | jq -e 'type == "object"' >/dev/null 2>&1; then
  # A guard mode denies an event that is empty, is not JSON or is not a JSON object (#631). An advisory mode ignores it.
  case "$mode" in
    redhat-docs-guard|data-request-guard)
      printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"The Codex hook event is empty or is not a JSON object, so the guard cannot check it and denies this call."}}' ;;
  esac
  exit 0
fi
event="$(jq -r '.hook_event_name // empty' <<<"$input")"
tool="$(jq -r '.tool_name // empty' <<<"$input")"
context() {
  jq -nc --arg e "$event" --arg c "$1" '{hookSpecificOutput:{hookEventName:$e,additionalContext:$c}}'
}
deny() {
  jq -nc --arg r "$1" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$r}}'
}
case "$tool" in
  exec_command|shell_command|shell)
    input="$(jq '.tool_name="Bash" | .tool_input.command=(.tool_input.command // .tool_input.cmd // "")' <<<"$input")" ;;
esac
case "$mode" in
  codex-context)
    [ "$event" = SessionStart ] || exit 0
    context 'Codex companion workflows run independent CLI jobs. Use $codex:review or $codex:rescue only when requested. Claude transcript import requires an explicit Claude JSONL source; Codex sessions are not Claude transcripts. The Claude lifecycle/automatic stop-review hooks are not installed in this native package.'
    exit 0 ;;
  stylepedia-reminder)
    [ "$event" = UserPromptSubmit ] || exit 0
    prompt="$(jq -r '.prompt // ""' <<<"$input")"
    [[ "$prompt" =~ (tech-writing:copyedit|tech-writing:author|tech-writing-copyedit) ]] || exit 0
    context 'For technical writing, consult https://stylepedia.net/style/#part-Writing_Style_Guide and the installed house-style references. Review the actual changed prose against the simplified STE profile before completion. This is an advisory reminder; Codex does not execute Claude agent review hooks.'
    exit 0 ;;
  skill-audit-nudge)
    if [ "$tool" = apply_patch ]; then
      patch="$(jq -r '.tool_input.command // .tool_input.patch // ""' <<<"$input")"
      if printf '%s\n' "$patch" | grep -Eq '^\*\*\* (Add|Update|Delete) File: (.*\/)?skills/[^/]+/SKILL\.md$'; then
        context 'A skill entrypoint changed. Consider $claude-code:skill-audit; preserve canonical skills and optional references/subagent.rst. No standalone agents are published.'
      fi
      exit 0
    fi ;;
  data-request-guard)
    # view_image reads a file by its path argument (Codex 0.173.0). The guard checks it as a Read of that path (#631).
    if [ "$tool" = view_image ]; then
      input="$(jq -c '.tool_name = "Read" | .tool_input = {file_path: (if (.tool_input | type) == "object" then .tool_input.path else null end)}' <<<"$input")"
    fi
    if [ "$tool" = apply_patch ]; then
      patch="$(jq -r '.tool_input.command // .tool_input.patch // ""' <<<"$input")"
      # Only paths in patch headers count: prose/content mentioning .sqlreview is inert.
      paths="$(printf '%s\n' "$patch" | sed -nE 's/^\*\*\* (Add File|Update File|Delete File|Move to): //p')"
      while IFS= read -r path; do
        [ -n "$path" ] || continue
        original_path="$path"
        path="$(printf '%s\n' "$path" | awk -F/ '{n=0; for(i=1;i<=NF;i++){if($i==""||$i==".")continue;if($i==".."){if(n>0)n--;continue}p[++n]=$i}for(i=1;i<=n;i++)printf "%s%s",(i>1?"/":""),p[i];print ""}')"
        case "/$path" in
          */.sqlreview/config.json|*/.sqlreview/reviews/*/review.json|*/.sqlreview/reviews/*/scope.json|*/.sqlreview/reviews/*/review.md|*/.sqlreview/reviews/*/scope.md|*/.sqlreview/reviews/*/lifts.json|*/.sqlreview/reviews/*/lifts.md)
            deny 'Authoritative SQL review files require whole-document validation. Write a confirmed draft, then run bash "${PLUGIN_ROOT}/skills/setup/scripts/sqlreview.sh" publish <slug> <scope|review|lifts> <draft-path>; this validates a staged copy before atomic replacement. Run the same helper with render <slug> <scope|review|lifts> for Markdown. Config changes use $data-request:setup. This patch guard does not intercept shell writes.'
            exit 0 ;;
        esac
        # Pass only added lines for this patch file to the opt-in direct-call guard.
        # Deletions and context cannot introduce string-built SQL.
        added="$(printf '%s\n' "$patch" | awk -v target="$original_path" '
          function flush() {if (p==target) printf "%s", lines; lines=""}
          /^\*\*\* (Add|Update|Delete) File: / {flush(); p=$0; sub(/^\*\*\* (Add|Update|Delete) File: /,"",p); next}
          /^\*\*\* Move to: / {p=$0; sub(/^\*\*\* Move to: /,"",p); next}
          /^\*\*\*/ {next}
          /^\+/ {lines=lines substr($0,2) "\n"}
          END {flush()}')"
        result="$(jq -nc --arg cwd "$(jq -r '.cwd // empty' <<<"$input")" --arg path "$original_path" --arg content "$added" \
          '{tool_name:"Edit",cwd:$cwd,tool_input:{file_path:$path,new_string:$content}}' |
          bash "$root/hooks/data-request-guard.sh")"
        if [ -n "$result" ]; then printf '%s\n' "$result"; exit 0; fi
      done <<<"$paths"
      exit 0
    fi ;;
esac
case "$mode" in
  redhat-docs-preflight|redhat-docs-guard|data-request-preflight|data-request-guard|skill-audit-nudge|opencode-doc-review|speckit-publish-target) ;;
  *) printf 'Unknown Codex hook mode: %s\n' "$mode" >&2; exit 1 ;;
esac
output="$(printf '%s' "$input" | bash "$root/hooks/$mode.sh")"
[ -n "$output" ] || exit 0
# Codex parses `ask` but continues the call on failure. Convert it to a denial
# with an actionable sanctioned path, never silently to allow.
if printf '%s' "$output" | jq -e 'type=="object"' >/dev/null 2>&1; then
  printf '%s' "$output" | jq '
    if .hookSpecificOutput.permissionDecision == "ask" then .hookSpecificOutput.permissionDecision="deny" else . end
    | walk(if type=="string" then
        gsub("/(?<plugin>redhat|data-request|claude-code|opencode-dev|speckit-dev):"; "$" + .plugin + ":")
        | gsub("AskUserQuestion"; "the host user-question tool")
      else . end)' 
else
  context "$output"
fi
