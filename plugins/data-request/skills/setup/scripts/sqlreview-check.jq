# Validation rules for a .sqlreview/reviews/<slug>/{review,scope}.json document.
# Emits one violation per line; no output means the document is valid. Used by
# `sqlreview.sh check` and, through it, by the PreToolUse guard hook.
# Run with `jq -L <this directory>`: path_slug/legacy_path_slug live in sqlreview-slug.jq,
# identity_violations in sqlreview-identity.jq, the research-criteria vocabulary in sqlreview-criteria.jq.
include "sqlreview-slug";
include "sqlreview-identity";
include "sqlreview-criteria";
include "sqlreview-noecho";
def nonempty: type == "string" and length > 0;
def integer: type == "number" and . >= 1 and . == floor;
def line_range: type == "array" and length == 2 and all(.[]; integer) and .[0] <= .[1];
def path_ok: nonempty and (startswith("/") | not) and (split("/") | all(.[]; . != "" and . != "." and . != ".."));
# sql_path is free text. Check refuses the characters that can build a command or break a line: quotes, backtick,
# $ ; | & < >, backslash and control characters. A space stays valid. Status prints a path only when it holds
# letters, digits and _ . / - (sr_path_printable), otherwise a fixed text.
def sql_path_chars_ok: test("[\"'`$;|&<>\\\\\\x00-\\x1f\\x7f]") | not;
def sql_path_ok: path_ok and sql_path_chars_ok;
def release_tag: type == "string" and test("^v?(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$");
def req($k): if has($k) then empty else "missing key: \($k)" end;

def items($kind; $rev):
  (.[$kind] // []) as $arr
  # An item that is not an object has no fields to check: one finding, and the checks below read the objects only.
  | ($arr | map(objects)) as $objs
  | (if ($objs | length) != ($arr | length) then "\($kind): every item must be an object" else empty end),
    ($objs | map(.id // "") | group_by(.) | map(select(length > 1) | .[0]) | .[] | "duplicate id in \($kind): \(safe_id)"),
    ($objs[]
      | (if (.id | type) != "string" or .id == "" then "item without id in \($kind)" else empty end),
        (.id | safe_id) as $id
      | (if (.text | nonempty | not) then "\($id): empty text" else empty end),
        (if (.rationale | nonempty | not) then "\($id): rationale must be a nonempty string" else empty end),
        (if .location != null and ((.location | type) != "object" or (.location.lines | line_range | not)) then "\($id): location must be null or an object with a line range" else empty end),
        (if has("sql_status") and .sql_status != "not-implemented" then "\($id): sql_status must be absent or not-implemented" else empty end),
        (if has("decided") then
          if (.decided | type) != "object" then "\($id): decided must be an object"
          else (["by", "role", "at", "source"][] as $key
            | if (.decided[$key] | type) != "string" then "\($id): decided.\($key) must be a nonempty string"
              elif (.decided[$key] | test("\\S") | not) then "\($id): decided.\($key) must be a nonempty string"
              else empty end)
          end else empty end),
        (if .status != "confirmed" then "\($id): status must be confirmed — every assumption and limitation must be confirmed by the human before it is written" else empty end),
        (if (.confirmed_by | nonempty | not) then "\($id): confirmed_by is empty" else empty end),
        (if (.confirmed_at | nonempty | not) then "\($id): confirmed_at is empty" else empty end),
        # Fresh: confirmed_revision == revision, no carried_from_revision. Carried (#348): an earlier
        # confirmed_revision with carried_from_revision == revision - 1; publish proves the claim
        # against the previous published document, this stateless check validates only the fields.
        # An invalid revision is reported once, for the document, so it never blames the item.
        (.confirmed_revision as $cr | .carried_from_revision as $cf
         | if ($cr | integer | not) then "\($id): confirmed_revision must be an integer >= 1 — re-confirm for this revision"
           elif ($rev | integer | not) then empty
           # Carried from another version directory (#586): the predecessor's revision is its own number. A later revision of
           # the slug carries it on with carried_from_revision == revision - 1, the confirmation keeping the predecessor's number.
           elif .carried_from_slug != null then
             (if (.carried_from_slug | type) != "string" or (.carried_from_slug | test("^[A-Za-z0-9_%.-]+$") | not) or .carried_from_slug == "." or .carried_from_slug == ".."
              then "\($id): carried_from_slug must be a review slug"
              # At revision 1 both numbers are the predecessor's own, and a confirmation that has crossed several version
              # directories keeps the number it was made under, so confirmed_revision may exceed the predecessor's revision.
              elif ($cf | integer | not) or $cf < 1 then "\($id): carried_from_revision must be an integer >= 1"
              elif $rev > 1 and $cf != $rev - 1 then "\($id): carried_from_revision must be revision - 1 (\($rev - 1)) when a later revision carries a cross-directory item on"
              else empty end)
           elif $cr > $rev then "\($id): confirmed_revision \($cr) != revision \($rev) — re-confirm for this revision"
           elif $cr == $rev then (if $cf != null then "\($id): carried_from_revision on an item confirmed at revision \($rev) — remove it, or re-confirm for this revision" else empty end)
           elif $cf == null then "\($id): confirmed_revision \($cr) != revision \($rev) — re-confirm for this revision, or carry it forward with carried_from_revision (sqlreview.sh carryforward)"
           elif ($cf | integer | not) or $cf != $rev - 1 or $cf < $cr then "\($id): carried_from_revision must be revision - 1 (\($rev - 1)) and >= confirmed_revision \($cr) — re-confirm for this revision"
           else empty end),
        # carried_basis (#366) records why publish accepted a carried item; only carried items have one.
        (.carried_basis as $cb
         | if $cb == null then empty
           elif $cb == "header-decision" then
             if .carried_from_revision != null or .confirmed_revision != $rev then "\($id): header-decision requires a fresh answered confirmation for this revision" else empty end
           elif .carried_from_revision == null then "\($id): carried_basis on an item that is not carried — remove it"
           elif (["sql-unchanged", "sql-absent", "sql-body-unchanged", "intent-unchanged", "lines-unchanged", "sql-normalised-unchanged"] | index([$cb])) == null
           then "\($id): unknown carried_basis"
           else empty end)
    );

# Scope criteria_status (the criteria design of the scaffold): the shape of the one state that the engineer records for each research criterion.
# Kind-independent, because this check runs on every write and cannot see the sidecar of the analyst:
# states allowed by kind, coverage and the researcher-applies basis are `sqlreview.sh criteria`.
# Findings are "<id>\t<field>\t<rule>" ("-" when no well-formed id); never a value.
def criteria_status_findings($rev):
  def ine: type == "string" and test("\\S");
  def cid: if (.criterion | type) == "string" and (.criterion | test("^[NIED][1-9][0-9]*\\z")) then .criterion else "-" end;
  if has("criteria_status") | not then empty
  elif (.criteria_status | type) != "array" then "-\tcriteria_status\tnot-array"
  else
    .criteria_status as $rows
    | ([$rows[] | select(type == "object") | cid | select(. != "-")]
       | group_by(.)[] | select(length > 1) | "\(.[0])\tcriterion\tduplicate"),
    ($rows[] |
      if type != "object" then "-\tcriteria_status\tnot-object" else
      cid as $id
      | (if $id == "-" then "-\tcriterion\tinvalid" else empty end),
        (.state as $s | if ($s | type) != "string" or (crit_all_states | index([$s])) == null then "\($id)\tstate\tunknown"
         else
           (if (crit_reason_required | index([$s])) != null and (.reason | ine | not) then "\($id)\treason\trequired" else empty end),
           (if $s == "flagged" then
              (.flag | if type == "object" then . else {} end) as $f
              | (if ($f.output | ine) then empty else "\($id)\tflag.output\trequired" end),
                (if ($f.column | ine) then empty else "\($id)\tflag.column\trequired" end)
            else empty end)
         end),
        (if has("upstream") and ((.upstream | type) != "object" or (.upstream.source | ine | not) or (.upstream.id | ine | not))
         then "\($id)\tupstream\tinvalid" else empty end),
        # Confirmation as for scope assumptions (items above); the basis of a carried row is criteria-unchanged or criteria-lines-unchanged.
        (if (.confirmed_by | nonempty | not) then "\($id)\tconfirmed_by\trequired" else empty end),
        (if (.confirmed_at | nonempty | not) then "\($id)\tconfirmed_at\trequired" else empty end),
        (.confirmed_revision as $cr | .carried_from_revision as $cf
         | if ($cr | integer | not) then "\($id)\tconfirmed_revision\trequired"
           elif ($rev | integer | not) then empty
           elif $cr > $rev or ($cr < $rev and $cf == null) then "\($id)\tconfirmed_revision\tstale"
           elif $cr == $rev then (if $cf != null then "\($id)\tcarried_from_revision\tinvalid" else empty end)
           elif ($cf | integer | not) or $cf != $rev - 1 or $cf < $cr then "\($id)\tcarried_from_revision\tinvalid"
           else empty end),
        # A row may record the SQL lines that apply it, so a body change walks only the rows it touches.
        (if .location != null and ((.location | type) != "object" or (.location.lines | line_range | not))
         then "\($id)\tlocation\tinvalid" else empty end),
        (.carried_basis as $cb | if $cb == null then empty
         elif .carried_from_revision == null or (["criteria-unchanged", "criteria-lines-unchanged"] | index([$cb])) == null
         then "\($id)\tcarried_basis\tinvalid"
         else empty end)
      end)
  end;


def lift_document($rev):
  (if .schemaVersion != 2 then "lifts requires schemaVersion 2" else empty end),
  (if (.recurring | type) != "boolean" then "recurring must be a boolean" else empty end),
  (if (.lifts | type) != "array" then "lifts must be an array" else
    (.lifts | map(objects | .id) | group_by(.)[] | select(length > 1) | "duplicate lift id: \(.[0] | safe_id)"),
    (.lifts[] |
      if type != "object" then "lift must be an object" else
      (.id | safe_id) as $id |
      (["id", "revision", "need", "library", "pinned_version", "looked_in", "shortfall", "workaround", "classification", "status", "issue_url", "confirmed_by", "confirmed_at", "confirmed_revision"][] as $k | req($k)),
      (if .library != "nq-rdl/query-builder" and .library != "nq-rdl/query-builder-plugins" then "\($id): unknown library" else empty end),
      (if (.revision | integer | not) then "\($id): entry revision must be an integer >= 1" else empty end),
      (if (.id | type) != "string" or (.id | test("^LIFT-[1-9][0-9]*$") | not) then "invalid lift id" else empty end),
      (["need", "library", "pinned_version", "shortfall"][] as $k |
        if (.[$k] | nonempty | not) then "\($id): \($k) must be nonempty" else empty end),
      (if (.looked_in | type) != "array" or (.looked_in | length) == 0 or
        (.looked_in | all(.[]; type == "object" and (.path | nonempty) and (.revision | nonempty)) | not)
        then "\($id): looked_in requires paths and revisions" else empty end),
      (if has("units") then
        if (.units | type) != "array" then "\($id): units must be a nonempty array"
        elif (.units | length) == 0 then "\($id): units must be a nonempty array"
        else (.units[] | if type != "object" then "\($id): unit must be an object"
          elif (.path | path_ok | not) or (.symbol | type) != "string" then "\($id): unit requires a normalized path and identifier symbol"
          elif (.symbol | test("^[A-Za-z_][A-Za-z0-9_]*$") | not) then "\($id): unit requires an identifier symbol"
          elif (.absent_tag | release_tag | not) then "\($id): unit absent_tag must be a stable X.Y.Z tag"
          else empty end) end
       else empty end),
      (if (.workaround | type) != "object" or (.workaround.file | path_ok | not) or
          (.workaround.lines | line_range | not) then "\($id): workaround requires file and lines" else empty end),
      (if (.workaround | type) == "object" and (.workaround | has("extra_lines")) and
          ((.workaround.extra_lines | type) != "array" or (.workaround.extra_lines | length) == 0 or
           (.workaround.extra_lines | all(.[]; line_range) | not))
        then "\($id): workaround extra_lines must be a nonempty array of line ranges" else empty end),
      (if (.workaround | type) == "object" and (.workaround | has("anchor")) and (.workaround.anchor | nonempty | not)
        then "\($id): workaround anchor must be a nonempty string" else empty end),
      (if has("local_units") and ((.local_units | type) != "array" or (.local_units | length) == 0 or
          (.local_units | all(.[]; type == "string" and test("^[A-Za-z_][A-Za-z0-9_]*$")) | not))
        then "\($id): local_units must be a nonempty array of identifiers" else empty end),
      (.classification as $c | if $c != null and (["new-capability", "existing-unit-gap", "request-specific"] | index($c)) == null then "\($id): invalid classification" else empty end),
      (.status as $s | if (["candidate", "confirmed", "filed", "released", "recomposed"] | index($s)) == null then "\($id): invalid status" else empty end),
      (if .status == "candidate" then
        if .confirmed_by != null or .confirmed_at != null or .confirmed_revision != null then "\($id): candidate must not carry confirmation" else empty end
       else
        (if .classification == null then "\($id): classify before confirmation" else empty end),
        (if (.confirmed_by | nonempty | not) or (.confirmed_at | nonempty | not) or .confirmed_revision != .revision then "\($id): confirmation required for current entry revision" else empty end)
       end),
      (. as $entry | if .issue_url != null and (.issue_url | type) == "string" and
        (.issue_url | startswith("https://github.com/" + $entry.library + "/issues/") | not)
        then "\($id): issue owner must match library" else empty end),
      (if .status == "released" or .status == "recomposed" then
        if (.release_evidence | type) != "object" or (.release_evidence.version | nonempty | not) or
           (.release_evidence.url | nonempty | not) then "\($id): released status requires release version and evidence URL" else empty end
       else empty end),
      (if .status == "recomposed" and ((.recomposition_evidence | type) != "object" or
          (.recomposition_evidence.pin | nonempty | not) or (.recomposition_evidence.review_revision | integer | not) or
          (.recomposition_evidence.sql_sha256 | nonempty | not)) then "\($id): recomposed status requires pin, SHA and confirmed review revision" else empty end),
      (if .status == "filed" or .status == "released" or .status == "recomposed" then
        if .classification == "request-specific" or (.issue_url | type) != "string" or
          (.issue_url | test("^https://github.com/nq-rdl/(query-builder|query-builder-plugins)/issues/[1-9][0-9]*$") | not)
        then "\($id): library lifecycle requires an owning library issue" else empty end
       elif .issue_url != null then "\($id): issue_url requires filed or later status" else empty end)
      end)
   end);

if type != "object" then "document is not a JSON object"
else
  .revision as $rev
  | identity_violations,
    (if (.sql_path | path_ok | not) then "sql_path must be a normalized project-relative path"
     elif (.sql_path | sql_path_chars_ok | not) then "sql_path must not contain quotes, backtick, $, ;, |, &, <, >, backslash or control characters"
     else empty end),
    (if (.slug | nonempty | not) or (.slug | test("^[A-Za-z0-9_%.-]+$") | not) or .slug == "." or .slug == ".." then "unsafe slug" else empty end),
    (if (.sql_path | sql_path_ok) and .slug != (.sql_path | path_slug) and .slug != (.sql_path | legacy_path_slug) then "slug/sql_path binding mismatch" else empty end),
    ((if .kind == "lifts" then [] else ["inputs", "outputs"] end)[] as $key | if (.[$key] | type) != "array" or (.[$key] | all(.[]; type == "object" and (.name | nonempty) and (.description | type == "string")) | not) then "\($key) must be an array of named descriptions" else empty end),
    (if has("logic") and ((.logic | type) != "array" or (.logic | all(.[]; type == "object" and (.step | integer) and (.title | type == "string") and (.description | type == "string") and (.lines | line_range)) | not)) then "logic must be an array of numbered steps with line ranges" else empty end),
    (if has("question_store") and (.question_store != "questions.json" or has("open_questions")) then "question_store must be questions.json, without embedded open_questions" else empty end),
    (if has("open_questions") and ((.open_questions | type) != "array" or (.open_questions | all(.[]; type == "string") | not)) then "open_questions must be an array of strings" else empty end),
    (if has("changes") and ((.changes | type) != "array" or (.changes | all(.[]; type == "object" and (.revision | integer) and (.at | nonempty) and (.by | nonempty) and (.summary | nonempty)) | not)) then "changes must be an array of revision records" else empty end),
    (if .kind == "review" and ((.purpose | nonempty | not) or (.sql_sha256 | (type == "string" and test("^[0-9a-f]{64}$")) | not)) then "review requires purpose and SHA256" else empty end),
    (if .kind == "scope" and (.intent | nonempty | not) then "scope requires intent" else empty end),
    (if .kind == "scope" and .sql_sha256 != null and (.sql_sha256 | (type == "string" and test("^[0-9a-f]{64}$")) | not) then "scope sql_sha256 must be null or a SHA256" else empty end),
    (("sql_body_sha256") as $key | if has($key) and .[$key] != null and (.[$key] | (type == "string" and test("^[0-9a-f]{64}$")) | not) then "\($key) must be null or a SHA256" else empty end),
    (if has("header_revisions") and ((.header_revisions | type) != "array" or (.header_revisions | all(.[]; type == "object" and (.sql_sha256 | type == "string" and test("^[0-9a-f]{64}$")) and (.at | nonempty)) | not)) then "header_revisions must contain full SHA256 and timestamp" else empty end),
    (if has("sql_normalised_sha256") and .sql_normalised_sha256 != null and (.sql_normalised_sha256 | (type == "string" and test("^[0-9a-f]{64}$")) | not) then "sql_normalised_sha256 must be null or a SHA256" else empty end),
    (if has("fingerprint_library_version") and .fingerprint_library_version != null and (.fingerprint_library_version | (type == "string" and test("^[0-9A-Za-z.+_-]{1,40}$")) | not) then "fingerprint_library_version must be null or a version string" else empty end),
    (if has("layout_rebinds") and ((.layout_rebinds | type) != "array" or (.layout_rebinds | all(.[]; type == "object" and (.at | nonempty) and (.confirmed_by | nonempty)
        and (.from | type == "object" and (.sql_sha256 | type == "string" and test("^[0-9a-f]{64}$")))
        and (.to | type == "object" and (.sql_sha256 | type == "string" and test("^[0-9a-f]{64}$")))) | not)) then "layout_rebinds must hold the confirming engineer, a timestamp and the old and new SHA256" else empty end),
    (.revision as $rev
  | req("schemaVersion"), req("kind"), req("slug"), req("sql_path"), req("revision"),
    (if .kind != "lifts" then req("assumptions"), req("limitations") else empty end),
    (if has("schemaVersion") and .schemaVersion != 1 and .schemaVersion != 2 then "schemaVersion must be 1 or 2" else empty end),
    (if .kind == "review" then (req("purpose"), req("inputs"), req("outputs"), req("logic"), req("sql_sha256"))
     elif .kind == "scope" then (req("intent"), req("inputs"), req("outputs"), (if has("question_store") then empty else req("open_questions") end))
     elif .kind == "lifts" then lift_document($rev)
     else "kind must be \"review\" or \"scope\" or \"lifts\"" end),
    (if (.revision | integer | not) then "revision must be an integer >= 1" else empty end),
    (if has("assumptions") and (.assumptions | type) != "array" then "assumptions must be an array" else items("assumptions"; $rev) end),
    (if has("limitations") and (.limitations | type) != "array" then "limitations must be an array" else items("limitations"; $rev) end),
    criteria_status_findings($rev)
    )
end
