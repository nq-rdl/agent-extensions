#!/usr/bin/env bash
# The source check of the human rule (#570): a gate waiver or an environment acceptance counts only when its source
# comment exists on GitHub, its author is the login in by, and its body holds the decision. A waiver body names the
# check and its head and holds a form of "waive". An acceptance body names the run and holds a form of "accept". The
# decision words are whole words. Sourced by sqlreview.sh
# (ledger waivers) and release.sh (environment). Bash 3.2 + jq 1.6.
#
# This is the one network read of the data-request helpers. It uses the GitHub REST API through gh api, or through
# curl with GH_TOKEN or GITHUB_TOKEN when gh is not installed. Offline, without credentials or on any API error, the
# result is "unverified", and the gate holds. It is never treated as verified.
#
# Residual risk: agents post under a human account, so this check cannot tell an agent from a human. It proves that
# the login in by wrote a comment that names the decision, nothing more.

# sr_gh_api PATH: GET one REST path. Sets SR_GH_JSON on success (status 0). Status 3: the object does not exist
# (HTTP 404). Status 1: it cannot be read, and SR_GH_REASON says why with a fixed text.
sr_gh_api() {
  local path="$1" tmp out code rc=0 token
  SR_GH_JSON="" SR_GH_REASON=""
  tmp="$(mktemp)" || { SR_GH_REASON="cannot create a temporary file"; return 1; }
  if command -v gh >/dev/null 2>&1; then
    if command -v timeout >/dev/null 2>&1; then
      out="$(timeout 30 gh api --hostname github.com -H 'Accept: application/vnd.github+json' "$path" </dev/null 2>"$tmp")" || rc=$?
    else
      out="$(gh api --hostname github.com -H 'Accept: application/vnd.github+json' "$path" </dev/null 2>"$tmp")" || rc=$?
    fi
    if [ "$rc" = 0 ]; then rm -f "$tmp"; SR_GH_JSON="$out"; return 0; fi
    if grep -q 'HTTP 404' "$tmp" 2>/dev/null; then rm -f "$tmp"; return 3; fi
    rm -f "$tmp"
    case "$rc" in
      4) SR_GH_REASON="gh is not authenticated" ;;
      124) SR_GH_REASON="the GitHub API did not answer in time" ;;
      *) SR_GH_REASON="the GitHub API request failed" ;;
    esac
    return 1
  fi
  token="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
  if [ -z "$token" ] || ! command -v curl >/dev/null 2>&1; then
    rm -f "$tmp"; SR_GH_REASON="no gh command, and no GH_TOKEN or GITHUB_TOKEN with curl"; return 1
  fi
  # The token goes to curl on standard input, never on the command line.
  code="$(printf 'Authorization: Bearer %s\n' "$token" |
    curl -sS --max-time 30 -o "$tmp" -w '%{http_code}' -H @- -H 'Accept: application/vnd.github+json' \
      "https://api.github.com/$path" 2>/dev/null)" || code=000
  case "$code" in
    200) SR_GH_JSON="$(cat "$tmp")"; rm -f "$tmp"; return 0 ;;
    404) rm -f "$tmp"; return 3 ;;
    401|403) rm -f "$tmp"; SR_GH_REASON="the GitHub token was refused"; return 1 ;;
    *) rm -f "$tmp"; SR_GH_REASON="the GitHub API request failed"; return 1 ;;
  esac
}

# sr_gh_source_check URL BY KIND NAME [HEAD]: one line on stdout, never a comment body.
#   verified
#   unverified<TAB><reason>   the comment could not be read (offline, no credentials, API error): hold
#   refuted<TAB><reason>      the comment was read, or does not exist, and it fails a rule: hold
# KIND waiver: NAME is the check name and HEAD is the head of the waiver. The body must name the check as a whole
# token, hold its head as a whole commit-id token (7 characters or more, any case, a prefix of the head) and hold waive, waived, waives, waiving or waiver as a whole
# word. KIND acceptance: NAME is the full run commit. The body must hold a whole commit-id token of 7 characters or more that is a prefix of it, and accept,
# accepted, accepts or accepting as a whole word. Any other KIND is unverified. The comment must belong to the PR or issue that the link names, and its author login must equal BY
# (GitHub logins ignore case).
sr_gh_source_check() {
  local url="$1" by="$2" kind="$3" name="$4" head="${5:-}" re owner repo type num frag id path bind rc=0 verdict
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
    --arg bind "$bind" \
    --arg thread "repos/$owner/$repo/$( [ "$bind" = issue ] && printf issues || printf pulls )/$num" '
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
