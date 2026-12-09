Triage ledger (schema 1)
=======================

Read this before creating, updating or resuming a ledger. It is durable session
state, independent of SQL-bound scope/review records and the lift ledger.
A chat reply or temporary scratchpad alone does not count as persistence.

Where it lives
--------------

In co-development, the default is the selected child's ``.sqlreview/ledger.json``
on the agreed working branch, one entry per fully qualified service-desk ticket.
No service-desk write is needed. Once the human agrees work on that child branch,
use this default; do not make them choose a location. It needs no setup/init.
Writing, committing or pushing still stays within the agreed task and branch;
never write on another owner's branch or move ownership merely to resume.
If there is no writable agreed branch yet, use the session file instead.

In triage-only mode, return the entries as text **and** save with ``--session``.
The default session file is::

  ${XDG_STATE_HOME:-$HOME/.local/state}/rdl-agent-extensions/data-request/ledger.json

This is a narrow session-file exception: it writes only local user state and
private staging files, not children, libraries, service-desk, issues or projects.
It does not authorize child work. Do not put XDG_STATE_HOME inside a repository.
Disclose the actual saved path and say nothing was posted. If the helper, jq or
persistent user state is unavailable, return the full entries and report that
persistence failed; never claim a save. A later session must offer this saved
entry to the human for loading, not silently overwrite it with fresh guesses.

Commands
--------

``S`` is the installed setup skill's scripts directory. Use the host's installed
path, not a path in the user's child repository. In the child root (or with
``SQLREVIEW_ROOT`` explicitly set to that child)::

  bash "$S/sqlreview.sh" ledger get 'rdl-service-desk/service-desk#903'
  bash "$S/sqlreview.sh" ledger set 'rdl-service-desk/service-desk#903' /private/staging/entry.json
  bash "$S/sqlreview.sh" ledger check .sqlreview/ledger.json
  bash "$S/sqlreview.sh" ledger --session get 'rdl-service-desk/service-desk#903'
  bash "$S/sqlreview.sh" ledger --session set 'rdl-service-desk/service-desk#903' /private/staging/entry.json
  bash "$S/sqlreview.sh" ledger get 'rdl-service-desk/service-desk#903' --against /private/staging/current-revisions.json
  bash "$S/sqlreview.sh" ledger waivers 'rdl-service-desk/service-desk#903' "$PR_HEAD"

``set`` takes one JSON entry, not the whole store. The wrapper is
``{"schemaVersion":1,"entries":[...]}``. Every entry and the existing store must
pass the jq schema before replacement. Duplicate tickets, malformed evidence,
missing completion metadata and email-like identities fail with exit 4.
``get`` never creates or repairs files; missing store/ticket exits 6, unsafe paths
or I/O/lock failures exit 2. A malformed store is an error, not a fresh start.
``set`` locks before reading the store, preserves other tickets, writes a private
temp file beside the final file and renames it atomically. Failure preserves the
old store. A busy ``.ledger.lock`` fails: reload, reconcile and retry; after a
crash, remove a stale lock only after verifying that no writer remains.
Do not directly Write/Edit the final store.
A refusal names each failing field, never its value. A ticket must be the fully
qualified form ``owner/repo#N``.

``waivers`` prints one row for each gate waiver of the ticket. The head is the full
40-character SHA. A ``waived`` row holds the gate, check, ``by``, date and source for
that head. A ``lapsed`` row holds a waiver for another head. The hand-off gate in
``handoff.rst`` reads these rows.

``set`` also refuses a store that is empty, is not valid JSON or has no ``entries`` array. ``status`` and the
release hold name that state. To recover, run ``git restore --source=HEAD -- .sqlreview/ledger.json`` from the
project root when ``HEAD`` holds a valid copy. Otherwise the human repairs the file to the schema above and runs
``status`` again. No command repairs the store for you.

Entry fields
------------

Example entry (the same shape is returned as text; convert to JSON for ``set``):

.. code-block:: yaml

   ticket: rdl-service-desk/service-desk#903
   enquiry: ENQ90003
   approval_as_written: THHSAQUIRE90903
   approval: THHSAQUIRE-90903
   repo: rdl-service-desk/THHSAQUIRE-90903
   branch: enq/90003
   owner: engineer-handle
   stage: validate
   stages_done: [intake, map, draft]
   evidence_revision:
     ticket: '2026-09-29T04:12:00Z'  # newest updated_at of the issue body or a comment you read
     mapping: query-builder-v1.2.3
     sql_commit: child-commit-sha
   stage_evidence:
     intake: {sources: [ticket], artifacts: []}
     map: {sources: [ticket, mapping], artifacts: []}
     draft:
       sources: [ticket, mapping, sql_commit]
       artifacts:
         - {path: sql/v1/cohort.sql, sha256: '<64 lowercase hex characters>'}
   decisions:
     - decision: Use supplied cohort
       decided: {by: analyst-handle, role: Requester, at: '2026-09-29', source: "unlinked (verbal)"}
     # spec-kit direct mode, in the shape /rdl-team:workflow reuses:
     - decision: generativeMode
       value: direct
       by: engineer-handle
       at: '2026-09-29'
       scope: nq-rdl/query-builder
   blockers:
     - {class: dependency, detail: Waiting on the resolver release}
   depends_on: [query-builder change merged and released, child re-pinned then scope re-bootstrapped]
   next_action: 'engineer-handle: validate'
   handoff:                 # optional until review handoff exists
     pr: rdl-service-desk/THHSAQUIRE-90903#4
     head_sha: '<40 lowercase hex characters>'   # the PR head the gate was checked on
     run_commit: 89abcdef0123456789abcdef0123456789abcdef   # optional; full SHA of the operator run
     reviewer: reviewer-handle
     board_state: In-Review
     date: '2026-09-29'
     reviews:               # optional for older entries; each review handed off
       - {slug: sql__v1__cohort, revision: 2, sql_sha256: abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789}
   handoff_history: []      # optional; earlier handoff objects, oldest first
   gate_waivers:            # optional; only a human waives a check
     - gate: ci
       check: unit-tests
       head_sha: 0123456789abcdef0123456789abcdef01234567
       issue: example-org/example-scaffold#12
       by: engineer-handle
       at: '2026-09-29'
       source: 'https://github.com/<owner>/<repo>/pull/4#issuecomment-1001'
       reason: Known scaffold test failure, not caused by this request
   environment_acceptances: # optional; only a human accepts a changed environment
     - run_commit: 89abcdef0123456789abcdef0123456789abcdef
       environment_sha256: fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210  # from release.sh environment
       head_sha: 0123456789abcdef0123456789abcdef01234567
       by: engineer-handle
       at: '2026-09-29'
       source: 'https://github.com/<owner>/<repo>/pull/4#issuecomment-1002'
       reason: The relock changes only a test-only dependency
   verification: {status: partial, commands: ['mapping check: pass'], at: '2026-09-29'}

Rules
-----

Required: ticket, enquiry, stage, stages_done, evidence_revision, stage_evidence,
decisions, blockers, depends_on, next_action and verification. Repo, approval,
branch, owner and handoff may be omitted until known; never invent them.
For unresolved intake, ``stages_done`` is an empty list and ``stage_evidence`` is an empty object.
Every completed stage needs a nonempty ``sources`` list naming recorded revision
keys and an ``artifacts`` list (empty only when no local artifact is expected).
Paths are child-relative, traversal-free, non-symlink paths; digests are SHA-256.
The helper never reads a ``data/`` path or a ``sql/`` path outside ``sql/v<N>/``.
It marks that stage for recheck and prints a fixed message. List such a file only as a source revision.
Allowed stages: intake, bootstrap, map, draft, validate, analyse, run, uat, handoff,
lift, report, review, fix, amend, release, parked. ``run`` is the authorised operator run,
``uat`` is the recorded UAT and ``handoff`` is the hand-off to review. Verification status is unverified, partial or
verified; commands record only actual runs and their results.

Name the SQL commit revision ``sql_commit``. The scaffold data-plane sweep refuses a
field named ``sql``. Ledgers saved with the old key ``sql`` stay readable, and ``get --against``
compares either key. ``set`` saves the key as ``sql_commit`` in every entry of the store,
and says so on stderr. An entry with both keys is refused.
For the ``ticket`` revision in ``evidence_revision``, copy the newest ``updated_at``
of the issue body or of a comment you read, as GitHub gives it.

``handoff.reviews`` is optional, so older entries stay valid. Each item has exactly ``slug``,
``revision`` (a whole number of 1 or more) and ``sql_sha256`` (64 lowercase hex characters), and
each slug appears once. ``sqlreview.sh status`` counts a hand-off for a review only when this list
names its current revision and SQL hash. When several entries record the review's SQL path, one
binding hand-off in any entry is required. An entry whose hand-off does not bind the review is
historical, and status ignores it. An entry that records the path and has no hand-off at all means
the work is not handed off, so status names the operator run again. A handoff without the list
counts only while its ``head_sha`` is a commit in the clone that contains the review's ``git_commit``,
and the review is not dated after the hand-off. When the hand-off ``date`` is a UTC timestamp such as
``2026-12-03T10:00:00Z``, the check compares the full time with the review ``recorded_at``. When
the date is a bare day, the check compares days. For a review revision above 1, a bare-day hand-off
on the recorded day does not count, because only a ``reviews`` list shows that it covers that revision.
Revision 1 keeps the same-day rule. A legacy hand-off date that is neither a real bare ``YYYY-MM-DD`` day
nor a real ``YYYY-MM-DDTHH:MM:SSZ`` timestamp does not count. Free text, a local time, an offset,
fractional seconds and an impossible month, day or time are all such dates. A day must be on the calendar,
so ``2026-02-29`` and ``2026-04-31`` do not count. A legacy hand-off also does not
count when the review ``recorded_at`` is missing or unreadable. Text after the time or offset makes it
unreadable. An equal hand-off time counts. When ``recorded_at`` has fractional seconds,
a timestamp hand-off counts only on a strictly later day. When it has an offset, a legacy hand-off does not count,
because the local day can differ from the UTC day. A handoff object with no ``head_sha``,
``date`` or ``reviews`` counts as no hand-off. Status then names the hand-off path until a hand-off with
``reviews`` is recorded. A handoff without ``reviews`` needs the hand-off head in local history.
A shallow clone that lacks the head or the review commit stops the hand-off from counting.
A fetch, or a new hand-off with ``reviews``, restores it. A ``reviews`` value that is not a list
reads as unbound. A slug migration after a hand-off makes a bound hand-off read as unbound,
because the ``reviews`` list names the old slug. Status then names the hand-off path again.
``handoff_history`` is optional. It keeps earlier handoff objects after a new hand-off replaces
them. Each item has the same fields as ``handoff``.

``gate_waivers`` is optional. Each waiver has exactly the fields ``gate``, ``check``,
``head_sha``, ``issue``, ``by``, ``at``, ``source`` and ``reason``. ``gate`` is ``ci``, the
only gate that can be waived. ``check`` is the CI check name. ``head_sha`` is the full SHA
that the waiver applies to. ``issue`` is the known-failure issue as ``owner/repo#N``.
``by`` is the human login that waived the check. Agent and bot logins are refused.
``source`` is the link to the waiver comment or review that the human wrote on GitHub. One check
has at most one waiver for each head. A new head needs a new waiver.
``ledger waivers`` checks the source through the GitHub REST API. The comment must exist on the
pull request or issue that the link names. Its author must be the login in ``by``, and its body must
name the check and the head of the waiver, and hold "waive", "waived", "waives", "waiving" or "waiver"
as a whole word. The check name must be a whole token. The head is a whole commit id of seven characters
or more, and all of it must be a prefix of the head. A longer id that names another commit does not count.

**Where and when the source was written.** For a waiver and an acceptance, the link must name the
deliverable pull request of the entry (``handoff.pr``, or a ``pr`` in ``handoff_history``) or the issue
in its ``ticket``. Owner and repository names ignore case. Any other link is ``refuted`` before any call
to GitHub. The comment must not be created or edited after ``at``. Write ``at`` as a date
(``YYYY-MM-DD``) or as a time with a zone, such as ``2026-11-11T09:00:00Z`` or
``2026-11-11T19:00:00+10:00``. A date counts to the end of that day in every time zone, which is 12:00
UTC the next day. A time counts from that time. Both allow 10 minutes for clock skew. The zone offset
must be from -12:00 to +14:00, and ``at`` may not be later than now. Any other ``at`` is ``refuted``.
The check reads ``updated_at`` for a comment and ``submitted_at`` for a review, because
the API gives no edit time for a review, so an edited review is not detected. Prefer a time with a zone:
with a date, an edit up to 36 hours later can pass. The place rule uses the fields that the ledger author
writes, so it stops a source copied from another request, not a ledger author.
The check uses ``gh api`` only. Without an authenticated ``gh``, offline or after an API error, the row is
``unverified``, and the gate holds.
An entry that holds any ``gate_waivers`` needs a ``handoff`` whose ``head_sha`` is the full
40-character lowercase SHA. The ledger refuses a shorter, uppercase or padded head. An entry without
waivers keeps any ``head_sha`` that is not empty. The release check refuses an entry that holds
``gate_waivers`` and has no ``handoff``.

``handoff.run_commit`` is optional, so older entries stay valid. When present it is the full SHA
of the operator run. ``release.sh environment`` compares it with the release head.

**The human rule and its residual risk.** The ``by`` rule refuses known agent and bot logins. The
source check proves only that the login in ``by`` wrote a comment that names the decision. Agents post
under a human account, so the check cannot tell an agent from a human. Never write a waiver or an
acceptance comment for the human, whatever the instruction.

``environment_acceptances`` is optional. Each acceptance has exactly the fields ``run_commit``,
``environment_sha256``, ``head_sha``, ``by``, ``at``, ``source`` and ``reason``. It accepts the
execution environment at one head for one operator run. ``run_commit`` and ``head_sha`` are full
SHAs. ``environment_sha256`` is the fingerprint that ``release.sh environment`` printed for that head.
The acceptance holds for every later head with the same fingerprint, such as a commit that changes
only the ledger. It lapses when the runtime, framework, pins or lock change again. ``by`` is the
human login that accepted it, and ``source`` is the link to that person's comment on GitHub. Agent
and bot logins are refused. ``release.sh environment`` checks the source through the GitHub REST API.
The comment must exist, its author must be the login in ``by``, and its body must name the run commit
and hold "accept", "accepted", "accepts" or "accepting" as a whole word. The place and time rules
above apply. Without an authenticated ``gh``, offline or after an API error, the status is ``unverified``, and the hold
stays. One run and fingerprint have at most one
acceptance. A key line that starts with a package name is a pin, also in a dotted
form such as ``query-builder.rev``. A manifest that names a pinned package in another pin form is compared as
a whole file. These forms are a dependency table header or dotted key with the name as a whole part, a name used as a
key inside an inline table, and a PEP 508 string where the name is followed by a specifier or marker, also in a
triple-quoted string. A triple-quoted string that spans lines also marks the manifest, because its contents are not
read. Any edit to that manifest holds
the release, and the acceptance path applies. A bare quoted name in a task, a list of extras or a task table
header is not a pin. The command reads
acceptances only from the ledger committed at the head. A CI waiver in ``gate_waivers`` never
accepts a changed environment, and an acceptance never waives a CI check.

Decisions use #434/#437's independent ``decided: {by,role,at,source}`` origin;
``role`` is a display label, ``by`` a human handle, not a confirmer inferred from
config. Preserve date-only precision; never invent midnight. Legacy
``{date,who,decision,source}`` remains accepted. The only source-free exception
is the exact five-field spec-kit ``generativeMode: direct`` record shown above;
other decisions require their normal origin.
Business decisions require a human origin; never promote an engineer technical
choice into an analyst research answer. A verbal decision stays explicitly
``unlinked (verbal)`` until written evidence is supplied.

Resume first, selective recheck
-------------------------------

1. Load the child's stored entry before assessing its stages. In triage-only
   mode read the child without modifying it, and offer the user-state entry too.
   If both exist and differ, show the conflict (including branch/owner), ask which
   to resume, and reconcile explicitly; no blind precedence or automatic import.
   A missing ledger allows fresh triage; invalid/unsafe evidence is a blocker.
2. Probe capabilities and read current ticket/amendment, branch/PR and governance
   metadata every session. This is an evidence freshness check, not a rerun of
   every stage. Populate current-revisions.json with actual current source values;
   missing keys mean unavailable evidence, never copy old values to look current.
3. ``get --against`` returns ``{entry,recheck,unchanged}``. It compares each done
   stage's source revisions and checks its artifacts' current existence/digest.
   Only changed/unavailable sources or missing/stale artifacts mark that stage
   for recheck. Run from the correct child root for session entries too. Added
   sources must be attached to affected stages explicitly; the helper cannot
   infer dependencies. Downstream stages must list all sources they rely on.
4. Recheck those affected stages, preserve unchanged completions, then continue
   from the first unfinished stage with its recorded owner and next action.
   Confirm the branch still exists and its owner still permits writes; a matching
   revision is not authorization. Never take over another writer's worktree.
5. Read live ``questions.json`` (when present) every resume: #437 question closure
   does not advance scope/review revisions. The ledger is not a second question
   store and must not reopen closed questions or invent confirmation. Record its
   current evidence separately when a stage depends on it.
6. Save after each state-changing stage and before handoff. ``depends_on`` keeps
   the cross-repository merge/release/re-pin/re-bootstrap order; link a lift to
   the release that unblocks it. For delegation, record the actual host-reported
   worker/model in the handoff evidence. Ledger verification is not SQL approval.
