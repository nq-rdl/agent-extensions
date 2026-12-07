#!/usr/bin/env bash
# pr-replies, sourced by sqlreview.sh (Bash 3.2 + jq). Read-only: three GitHub GETs through gh, no writes.
# The output holds no comment body: the agent opens each link to read the comment.
# A row shows the later of the created and edited time and is kept when that time is at or after the start time,
# so an edited answer and a reply in the same second are listed. A row listed twice is safe. A missed row is not.
# The default start time is the earlier of the scope and review recorded_at, so a reply between them is listed.
# A review has no updated_at, so an edit to the body of an earlier review is not detected.
# The gh calls are pinned to github.com. Without the `timeout` command the gh call has no time limit.

# One gh read. The caller's stdin is never passed on, so a read loop around this helper keeps its lines.
_prr_get() { # <endpoint path with query>: JSON array on stdout, exit 1 when gh cannot read it
  local out
  if command -v timeout >/dev/null 2>&1; then
    out="$(GH_HOST=github.com timeout 60 gh api --hostname github.com --paginate "$1" </dev/null 2>/dev/null)" || return 1
  else
    out="$(GH_HOST=github.com gh api --hostname github.com --paginate "$1" </dev/null 2>/dev/null)" || return 1
  fi
  # --paginate prints one array for each page. No array, or anything but arrays, is unreadable, never empty.
  printf '%s' "$out" | jq -c -s 'if length > 0 and all(.[]; type == "array") then add else error("not an array") end' 2>/dev/null
}

_prr_pr_ok() { # <owner/repo#N>: succeeds for the PR form, and refuses . and .. as the owner or the repo
  printf '%s' "$1" | grep -Eq '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[1-9][0-9]*$' || return 1
  local owner="${1%%/*}" repo="${1#*/}"
  repo="${repo%%#*}"
  [ "$owner" != "." ] && [ "$owner" != ".." ] && [ "$repo" != "." ] && [ "$repo" != ".." ]
}

_prr_unverified() { # <fixed reason>
  printf 'pr-replies: unverified: %s\n' "$1" >&2
  exit 5
}

cmd_pr_replies() (
  local slug="" pr="" since="" ledger entries owners epoch=null
  while [ $# -gt 0 ]; do
    case "$1" in
      --pr) [ $# -ge 2 ] || usage; pr="$2"; shift ;;
      --since) [ $# -ge 2 ] || usage; since="$2"; shift ;;
      -*) usage ;;
      *) [ -z "$slug" ] || usage; slug="$1" ;;
    esac
    shift
  done
  [ -n "$slug" ] || usage
  sr_need_jq; sr_require_root; sr_safe_slug "$slug"
  if [ -n "$pr" ]; then
    _prr_pr_ok "$pr" || sr_die 4 "invalid --pr (rule: owner/repo#N)"
  else
    ledger="$SR_ROOT/$SR_DIR/ledger.json"
    sr_no_symlinks "$ledger" || exit 2
    if [ -f "$ledger" ]; then
      entries="$(jq -c '[.entries[]? | select(type == "object")]' "$ledger" 2>/dev/null)" || sr_die 4 "invalid ledger.json"
    else
      entries='[]'
    fi
    [ "$(printf '%s' "$entries" | jq 'length')" -le 1 ] || sr_die 6 "several ledger entries: pass --pr"
    # An entry that lists its reviews must list this slug, else the PR belongs to another request.
    if [ "$(printf '%s' "$entries" | jq --arg s "$slug" '(.[0].handoff.reviews? // null) as $r | if ($r | type) == "array" then ([$r[]? | objects | .slug] | index($s)) == null else false end' 2>/dev/null)" = true ]; then
      sr_die 6 "the ledger entry does not list this review: pass --pr"
    fi
    pr="$(printf '%s' "$entries" | jq -r '.[0].handoff.pr? // empty | strings' 2>/dev/null)" || pr=""
    _prr_pr_ok "$pr" || sr_die 6 "no deliverable PR: pass --pr"
  fi
  if [ -n "$since" ]; then
    printf '%s' "$since" | jq -R -e 'capture("^(?<d>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(\\.[0-9]+)?(?<z>Z|[+-][0-9]{2}:[0-9]{2})$")
      | (.d + "Z") as $d | (try ($d | fromdateiso8601 | todateiso8601) catch "") == $d' >/dev/null 2>&1 \
      || sr_die 4 "invalid --since (rule: ISO 8601 date and time with Z or an offset)"
  fi
  local Q_DOC
  _q_context "$slug"
  owners="$(printf '%s\n' "$Q_DOC" | jq -c '[.questions[] | select(.status == "open" and (.owner | type) == "string") | .owner | ascii_downcase]')" \
    || sr_die 4 "cannot read questions"
  # The published scope and review carry recorded_at: the earlier of the two is the default.
  if [ -z "$since" ]; then
    local f recorded=""
    for f in scope review; do
      [ -f "$SR_REVIEWS/$slug/$f.json" ] || continue
      recorded="$recorded$(jq -r '.recorded_at // empty' "$SR_REVIEWS/$slug/$f.json" 2>/dev/null)
"
    done
    since="$(printf '%s' "$recorded" | jq -R -s -r '
      def epoch: capture("^(?<d>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(\\.[0-9]+)?(?<z>Z|[+-][0-9]{2}:[0-9]{2})$")
        | (.d + "Z" | fromdateiso8601) - (if .z == "Z" then 0 else ((.z[0:1] + "1" | tonumber) * ((.z[1:3] | tonumber) * 3600 + (.z[4:6] | tonumber) * 60)) end);
      [split("\n")[] | select(. != "") | try epoch catch empty] | if length == 0 then "" else min | tostring end')" || since=""
    [ -z "$since" ] || epoch="$since"
  fi
  command -v gh >/dev/null 2>&1 || _prr_unverified "gh is not installed"
  local base="repos/${pr%%#*}" n="${pr##*#}" issues pulls reviews
  issues="$(_prr_get "$base/issues/$n/comments?per_page=100")" || _prr_unverified "gh could not read the pull request (offline, not signed in or no access)"
  pulls="$(_prr_get "$base/pulls/$n/comments?per_page=100")" || _prr_unverified "gh could not read the pull request (offline, not signed in or no access)"
  reviews="$(_prr_get "$base/pulls/$n/reviews?per_page=100")" || _prr_unverified "gh could not read the pull request (offline, not signed in or no access)"
  # The responses go to jq through files: a long PR thread would exceed the kernel limit on one argument.
  local out tmpd
  tmpd="$(mktemp -d)" || _prr_unverified "the replies could not be read"
  trap 'rm -rf "$tmpd"' EXIT
  printf '%s' "$issues" >"$tmpd/issues.json"; printf '%s' "$pulls" >"$tmpd/pulls.json"
  printf '%s' "$reviews" >"$tmpd/reviews.json"
  out="$(jq -r -n --slurpfile issues_f "$tmpd/issues.json" --slurpfile pulls_f "$tmpd/pulls.json" \
    --slurpfile reviews_f "$tmpd/reviews.json" \
    --argjson owners "$owners" --arg since "$since" --argjson epoch "$epoch" '
    $issues_f[0] as $issues | $pulls_f[0] as $pulls | $reviews_f[0] as $reviews
    | def epoch: capture("^(?<d>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(\\.[0-9]+)?(?<z>Z|[+-][0-9]{2}:[0-9]{2})$")
      | (.d + "Z" | fromdateiso8601) - (if .z == "Z" then 0 else ((.z[0:1] + "1" | tonumber) * ((.z[1:3] | tonumber) * 3600 + (.z[4:6] | tonumber) * 60)) end);
    def sinceEpoch: if $since == "" then null elif ($epoch | type) == "number" then $epoch else ($since | epoch) end;
    def later: [.created_at, .updated_at] | map(select(type == "string" and test("\\S"))) | if length == 0 then null else max_by(epoch) end;
    def row($at): select(($at | type) == "string")
      | {at: $at, login: (.user.login // "ghost"), url: .html_url};
    [($issues[] | row(later)), ($pulls[] | row(later)),
     ($reviews[] | select((.body // "") | test("\\S")) | row(.submitted_at))]
    | map(. + {t: (.at | epoch)})
    | map(select(sinceEpoch as $s | $s == null or .t >= $s))
    | sort_by([.t, .url])[]
    | (.login | ascii_downcase) as $who
    | [.at, .login, (if ($owners | index($who)) != null then "yes" else "no" end), .url] | join("\t")
  ' 2>/dev/null)" || _prr_unverified "the replies could not be read"
  [ -z "$out" ] || printf '%s\n' "$out"
)
