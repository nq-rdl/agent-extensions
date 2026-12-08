#!/usr/bin/env bash
# The source check of the human rule (#570): a gate waiver or an environment acceptance counts only when its source
# comment exists on GitHub, its author is the login in by, and its body holds the decision. A waiver body names the
# check and its head and holds a form of "waive". An acceptance body names the run and holds a form of "accept". The
# decision words are whole words. The comment must be on the request's deliverable PR or its ticket, and must not be
# edited after the record's `at`. Sourced by sqlreview.sh
# (ledger waivers) and release.sh (environment). Bash 3.2 + jq 1.6.
#
# This is the one network read of the data-request helpers. It uses the GitHub REST API through gh api only. There is
# no curl fallback, so a token never goes to another command. Without an authenticated gh, offline or on any API error,
# the result is "unverified", and the gate holds. It is never treated as verified.
#
# Residual risk: agents post under a human account, so this check cannot tell an agent from a human. It proves that
# the login in by wrote a comment that names the decision, nothing more.

# sr_gh_api PATH: GET one REST path. Sets SR_GH_JSON on success (status 0). Status 3: the object does not exist
# (HTTP 404). Status 1: it cannot be read, and SR_GH_REASON says why with a fixed text.
sr_gh_api() {
  local path="$1" tmp out rc=0
  SR_GH_JSON="" SR_GH_REASON=""
  if ! command -v gh >/dev/null 2>&1; then SR_GH_REASON="the gh command is not installed"; return 1; fi
  tmp="$(mktemp)" || { SR_GH_REASON="cannot create a temporary file"; return 1; }
  if command -v timeout >/dev/null 2>&1; then
    out="$(timeout 30 gh api --hostname github.com -H 'Accept: application/vnd.github+json' "$path" </dev/null 2>"$tmp")" || rc=$?
  else
    out="$(gh api --hostname github.com -H 'Accept: application/vnd.github+json' "$path" </dev/null 2>"$tmp")" || rc=$?
  fi
  if [ "$rc" = 0 ]; then rm -f "$tmp"; SR_GH_JSON="$out"; return 0; fi
  if grep -q 'HTTP 404' "$tmp" 2>/dev/null; then rm -f "$tmp"; return 3; fi
  # A bad or expired token makes gh exit 1 with HTTP 401 or 403, so the exit code alone cannot name it.
  if grep -Eq 'HTTP 40[13]' "$tmp" 2>/dev/null; then rm -f "$tmp"; SR_GH_REASON="gh credentials were refused"; return 1; fi
  rm -f "$tmp"
  case "$rc" in
    4) SR_GH_REASON="gh is not authenticated" ;;
    124) SR_GH_REASON="the GitHub API did not answer in time" ;;
    *) SR_GH_REASON="the GitHub API request failed" ;;
  esac
  return 1
}

# The places a source comment may be: the request's own deliverable pull requests (handoff.pr and each
# handoff_history pr) and the issue the ledger names (ticket). sr_source_targets reads one ledger entry on stdin and
# prints them as lowercase owner/repo#N words on one line. The ledger author writes these fields, so the rule stops a
# source copied from another request, not a ledger author. A value that is not one whole owner/repo#N is dropped.
sr_source_targets() {
  jq -r '[.ticket, (.handoff | objects | .pr), ((.handoff_history // []) | arrays | .[] | objects | .pr)]
    | map(strings | select(test("\\A[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[1-9][0-9]*\\z")) | ascii_downcase)
    | unique | join(" ")'
}

# A source comment must not be created or edited after the time in the record's `at`. A full time with a zone counts
# from that time. A date counts to the end of that day in every time zone, which is 12:00 UTC the next day. Both
# allow SR_SOURCE_SKEW seconds for clock skew. It is fixed here and not read from the environment. A zone offset must
# be a real one (-12:00 to +14:00), and `at` may not be later than now, because a future `at` turns the rule off.
# record_window gives [earliest start, deadline] in epoch seconds, or null when `at` has no valid form.
SR_SOURCE_SKEW=600
SR_SOURCE_TIME_JQ='
  def utc_epoch: (try fromdateiso8601 catch null) as $e | if $e != null and ($e | todate) == . then $e else null end;
  def offset_ok($s; $h; $m): $m <= 59 and (if $s == "+" then $h < 14 or ($h == 14 and $m == 0)
                                            else $h < 12 or ($h == 12 and $m == 0) end);
  def record_window($at; $skew):
    if ($at | test("\\A[0-9]{4}-[0-9]{2}-[0-9]{2}\\z")) then
      (($at + "T00:00:00Z") | utc_epoch) | if . == null then null else [. - 50400, . + 129600 + $skew] end
    elif ($at | test("\\A[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})\\z")) then
      ($at | capture("^(?<t>.{19})([.][0-9]+)?(?<z>Z|(?<s>[+-])(?<h>[0-9]{2}):(?<m>[0-9]{2}))$")) as $c
      | (($c.t + "Z") | utc_epoch) as $e
      | if $e == null then null
        elif $c.z == "Z" then [$e, $e + $skew]
        elif (offset_ok($c.s; $c.h | tonumber; $c.m | tonumber) | not) then null
        else ($e - (if $c.s == "+" then 1 else -1 end) * (($c.h | tonumber) * 3600 + ($c.m | tonumber) * 60))
          | [., . + $skew]
        end
    else null end;'

# sr_gh_source_check URL BY KIND NAME HEAD AT TARGETS: one line on stdout, never a comment body.
#   verified
#   unverified<TAB><reason>   the comment could not be read (no authenticated gh, offline, API error): hold
#   refuted<TAB><reason>      the comment was read, or does not exist, and it fails a rule: hold
# KIND waiver: NAME is the check name and HEAD is the head of the waiver. The body must name the check as a whole
# token, hold its head as a whole commit-id token (7 characters or more, any case, a prefix of the head) and hold
# waive, waived, waives, waiving or waiver as a whole word. KIND acceptance: NAME is the full run commit and HEAD is
# empty. The body must hold a whole commit-id token of 7 characters or more that is a prefix of it, and accept,
# accepted, accepts or accepting as a whole word. Any other KIND is unverified. AT is the record's `at`. TARGETS is
# the line from sr_source_targets. The link must name one of TARGETS, and AT must be a date or a time with a zone,
# or the result is refuted with no call. The comment must belong to the PR or issue that the link names, its author
# login must equal BY (GitHub logins ignore case), and its updated_at (submitted_at for a review) must not be later
# than AT allows.
sr_gh_source_check() {
  local url="$1" by="$2" kind="$3" name="$4" head="${5:-}" at="${6:-}" targets="${7:-}" re owner repo type num frag id
  local path bind rc=0 verdict key window start deadline
  re='^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/(pull|issues)/([1-9][0-9]*)#(issuecomment-|pullrequestreview-|discussion_r)([0-9]+)$'
  case "$kind" in
    waiver|acceptance) ;;
    *) printf 'unverified\tunknown source kind\n'; return 0 ;;
  esac
  if ! [[ "$url" =~ $re ]]; then
    printf 'refuted\tthe source is not a link to a GitHub comment, review or review-line comment\n'; return 0
  fi
  owner="${BASH_REMATCH[1]}" repo="${BASH_REMATCH[2]}" type="${BASH_REMATCH[3]}" num="${BASH_REMATCH[4]}"
  frag="${BASH_REMATCH[5]}" id="${BASH_REMATCH[6]}"
  # Both rules below need only the record, so they refute before any call to GitHub.
  key="$(printf '%s/%s#%s' "$owner" "$repo" "$num" | tr '[:upper:]' '[:lower:]')"
  case " $targets " in
    *" $key "*) ;;
    *) printf 'refuted\tthe source comment is not on the hand-off pull request or the ticket of this request\n'; return 0 ;;
  esac
  window="$(jq -rn --arg at "$at" --argjson skew "$SR_SOURCE_SKEW" "$SR_SOURCE_TIME_JQ"' record_window($at; $skew)
    | if . == null then empty else map(tostring) | join(" ") end' 2>/dev/null)" || window=""
  start="${window%% *}" deadline="${window#* }"
  case "$start $deadline" in
    " "*|*" "|*[!0-9\ ]*) printf 'refuted\tthe at of the record is not a date (YYYY-MM-DD) or a time with a zone\n'; return 0 ;;
  esac
  if [ "$start" -gt "$(( $(date -u +%s) + SR_SOURCE_SKEW ))" ]; then
    printf 'refuted\tthe at of the record is later than now\n'; return 0
  fi
  case "$frag" in
    issuecomment-) path="repos/$owner/$repo/issues/comments/$id"; bind=issue ;;
    pullrequestreview-|discussion_r)
      [ "$type" = pull ] || { printf 'refuted\ta review link must name a pull request\n'; return 0; }
      if [ "$frag" = pullrequestreview- ]; then path="repos/$owner/$repo/pulls/$num/reviews/$id"
      else path="repos/$owner/$repo/pulls/comments/$id"; fi
      bind=pull ;;
  esac
  sr_gh_api "$path" || rc=$?
  case "$rc" in
    0) ;;
    3) printf 'refuted\tthe source comment does not exist or is not visible to these credentials\n'; return 0 ;;
    *) printf 'unverified\t%s\n' "$SR_GH_REASON"; return 0 ;;
  esac
  verdict="$(printf '%s' "$SR_GH_JSON" | jq -r --arg by "$by" --arg kind "$kind" --arg name "$name" --arg head "$head" \
    --arg bind "$bind" --argjson deadline "$deadline" --arg frag "$frag" \
    --arg thread "repos/$owner/$repo/$( [ "$bind" = issue ] && printf issues || printf pulls )/$num" \
    "$SR_SOURCE_TIME_JQ"'
    def lc: ascii_downcase;
    def esc: gsub("(?<c>[][\\\\.^$*+?(){}|/-])"; "\\\(.c)");
    def word($w): test("(^|[^A-Za-z0-9_])(" + $w + ")($|[^A-Za-z0-9_])"; "i");
    # A commit id in the body is a whole hexadecimal token of 7 to 64 characters. It counts only when the whole
    # token is a prefix of the expected commit, so a longer id that names another commit never verifies.
    def names_commit($c): ($c | lc) as $c | [scan("(?<![0-9A-Za-z])[0-9A-Fa-f]{7,64}(?![0-9A-Za-z])")]
      | any(.[]; lc as $t | $c | startswith($t));
    def token($n): ($n | esc) as $e | test("(^|[^A-Za-z0-9_.-])" + $e + "($|[^A-Za-z0-9_.-]|[.]($|[ \\t\\r\\n)\"\u0027\\]]))"; "i");
    if type != "object" or (.user.login | type) != "string" then "unverified\tthe GitHub API answer has no author"
    else
      ((if $bind == "issue" then .issue_url else .pull_request_url end) // "") as $u
      | (.body // "") as $body
      | if ($u | lc | endswith("/" + ($thread | lc)) | not) then "refuted\tthe source comment belongs to another pull request or issue"
        elif (.user.login | lc) != ($by | lc) then "refuted\tthe author of the source comment is not the login in by"
        # A review has only submitted_at. A comment and a review-line comment have updated_at, which an edit changes.
        elif ((if $frag == "pullrequestreview-" then .submitted_at else .updated_at end)
              | if type == "string" then utc_epoch else null end) == null
        then "unverified\tthe GitHub API answer has no edit time"
        elif ((if $frag == "pullrequestreview-" then .submitted_at else .updated_at end) | utc_epoch) > $deadline
        then "refuted\tthe source comment was created or edited after the time in at"
        elif $kind == "waiver" and (($body | token($name)) and ($body | word("waive|waived|waives|waiving|waiver")) | not)
        then "refuted\tthe source comment does not waive the named check"
        elif $kind == "waiver" and (($head | length) < 7 or (($body | names_commit($head)) | not))
        then "refuted\tthe source comment does not name the head of the waiver"
        elif $kind == "acceptance" and (($body | names_commit($name)) and ($body | word("accept|accepted|accepts|accepting")) | not)
        then "refuted\tthe source comment does not accept the named run commit"
        else "verified" end
    end' 2>/dev/null)" || verdict="$(printf 'unverified\tthe GitHub API answer is not valid JSON')"
  printf '%s\n' "$verdict"
}
