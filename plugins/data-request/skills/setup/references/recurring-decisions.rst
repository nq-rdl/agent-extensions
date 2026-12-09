Recurring scope decisions
=========================

Some assumptions and limitations get the same answer in every enquiry. Examples are the raw
ieMR date of death and the ieMR result validity bundle. Each repeat is a signal that the
library should answer the decision once. This is a different signal from the lift ledger
(``lifts.rst``): the ledger records hand SQL, and a recurring decision can occur with no hand
SQL at all.

One home
--------

The list lives in one file: ``assets/recurring-decisions.json`` in this skill (canonical source
``skills/data-request-setup/assets/recurring-decisions.json`` in ``nq-rdl/agent-extensions``).
Do not copy the list into a skill, a project or ``.sqlreview/``; records contain only
applicable items. Read it through
the helper beside ``sqlreview.sh`` (the shell variable ``S`` holds the path of the ``scripts`` directory of this skill; set it as
the setup skill shows):

::

  bash "$S/recurring-decisions.sh" list              # the whole list
  bash "$S/recurring-decisions.sh" match DRAFT       # HINTS ONLY: draft items that match a listed decision
  bash "$S/recurring-decisions.sh" marked RECORD...  # items with an upstream marker (for lift)

nq-rdl/query-builder#172 is the tracking epic and the evidence log. Each entry names the
library issue that would retire it. Treat the epic and every library issue as public text
(see *Public evidence* below). Each entry has these fields:

* ``id``, ``title``, ``kind`` (``assumption`` or ``limitation``) and ``status`` (``open`` or
  ``retired``).
* ``proposal``: the ``text`` and ``rationale`` to offer. This is the prior wording.
* ``match``: lowercase term groups. An item matches when its text or rationale contains one
  term of every group as a whole word or phrase (case-insensitive). ``match`` checks only the
  list of the same kind (assumptions or limitations); ``--any-kind`` checks both.
* ``evidence``: links to the library issue rows or a recorded house-default ruling.
  The list never names an enquiry, whatever the visibility of the repository that holds it: its
  wording is copied into public library issues. Per-enquiry evidence
  stays in the private request record; a library issue is not private merely because it is
  a library issue. A ``house_default`` also records the original ``confirmed_by`` /
  ``confirmed_at`` and an independent ``decided`` object with ``by``, ``role``, ``at`` and ``source``. Only ``tuh-facility``
  also records the string ``facility_code``; the list helper requires it there and nowhere else.
  A ``house_default`` is the recorded ruling for its own
  entry only. It never replaces the confirmation of any other item.
* ``library_issue`` (URL or null), ``related_issues``, and ``retired_by`` (an object with
  ``unit`` and ``version`` when retired).

Upstream marker schema
----------------------

Every helper reads one ``upstream`` object with these keys:

* ``source`` tells where the item came from: ``analyst-intake``, ``house-default`` or
  ``recurring-decision``.
* ``decision`` names the listed decision of a scope or review item.
* ``id`` names the listed decision of a ``criteria_status`` row.

An item that states a listed decision has ``decision``. An imported house default, such as
``tuh-facility``, has ``decision`` and the source ``house-default``. A ``criteria_status`` row,
such as ``broad-first-pass``, has the source ``recurring-decision`` and ``id``. An item that the
intake helper imported has the source ``analyst-intake``, ``file`` and ``intake_id``. It has no
``decision``.

``match`` and ``marked`` skip an item whose marker has no ``decision``. They still score
every other item. They refuse a marker that is not an object, a ``decision`` that is not a
nonempty string, and a marker with neither ``decision`` nor ``source``.

Recorded house default
----------------------

``tuh-facility`` is a human ruling that is already recorded. You import it and you do not
decide it. Import it when cohort facility scope is unstated or explicitly TUH. Import it without a
fresh question to the engineer or analyst. Telling the engineer is not a question. Read ``list``
and use the exact listed wording and rationale as **one item**, with ``upstream: {decision:
"tuh-facility", source: "house-default"}``. Reuse that item by id through map, bootstrap, draft
and review, not a separate assumption for each source system or stage. Do not copy the list into
projects. Only the applicable assumption goes into scope/SQL.

Tell the engineer which item you imported, with its recorded decider and date. Both come from
``confirmed_by`` and ``confirmed_at`` in the ``house_default``. These two fields also gate the
import. The engineer may override it before publish. An override gets a normal item and a fresh
confirmation.

``list`` checks every ``house_default`` before it prints anything. It exits 4 for the whole list
when any ``house_default`` lacks a recorded ``confirmed_by``, ``confirmed_at`` or ``decided``
origin, and it names that entry on stderr. This refusal applies to every house default, not
only ``tuh-facility``. ``broad-first-pass`` follows the same path. On exit 4 the skill stops and
imports nothing. It reports the entry id and the failing field, never the values. It asks the engineer to repair the
recurring-decisions record and run ``list`` again. If ``tuh-facility`` has no ``house_default`` at
all, ``list`` still succeeds, but no human ruling is recorded. Import nothing, tell the engineer
that no recorded ruling exists, and put one facility-scope question.

The ``house_default`` preserves JoshKgh's recorded human confirmation from #436.
Copy its ``confirmed_by``, ``confirmed_at`` and ``decided`` verbatim. Keep the
date-only ``2026-09-29`` precision: this is not a new engineer confirmation.
Set ``status: confirmed`` and ``confirmed_revision`` to the first scope revision
that imports the house confirmation, with no carried_from_revision. Use null scope
location until SQL exists. This import is not a fabricated answer to a new interview;
Never invent a confirmer, timestamp or confirmation for another listed proposal.
Later revisions use normal ``carryforward`` / ``carryover`` and preserve provenance;
copy ``upstream`` from the prior or scope item when a tool omits it. Analyse still
checks that the governed SQL actually implements the recorded facility scope.

Only when the request explicitly changes the cohort's facility set to another facility,
the whole HHS or a network-wide cohort, do not insert or carry this TUH assumption.
If it excludes transfers from another hospital or asks for admission-from or discharge-to
facility fields, keep the TUH default; context-only mentions are not exceptions.
Put one facility-set clarification for the analyst in the shared ``questions.draft.json``
store (``Analyst question:``; scope applicability, analyst owner), following ``questions.rst``;
use ``open_questions`` only for legacy embedded arrays. Reuse an already recorded intake/prior-scope
answer rather than asking again. Remove any inherited TUH
candidate and mark dependent facility work unresolved, not runnable with the default.
An explicit answered exception replaces, never intersects with, TUH. Do not retain
the marker or house confirmation for changed wording, code or rationale: that is a
request-specific decision with normal confirmation. A source mapping gap is evidence
work, not a question about the already decided default. Formal SQL review keeps its
normal implementation/confirmation gates: a generated header alone confirms nothing.

Recorded house default: first pass
----------------------------------

``broad-first-pass`` is the second recorded house default: on a first pass, exclusion
criteria are not applied, to keep the cohort broad. It states a rule about criteria, not a
fact about the cohort, so it carries no ``facility_code`` and bootstrap does not offer it
as an ``A-`` assumption. Its ``house_default`` preserves JoshKgh's recorded decision. The
``decided.source`` link points to the public record of it.

House-default import therefore covers ``broad-first-pass``. Bootstrap applies it to the
exclusion criteria of the intake sidecar that the request does not override. Each becomes
a ``criteria_status`` row with state ``not-applied``, the listed ``proposal.text`` as its
``reason`` and ``upstream: {source: "recurring-decision", id: "broad-first-pass"}``. The
row takes ``confirmed_by`` and ``confirmed_at`` from the entry's ``house_default``, and its
``confirmed_revision`` is the import revision. It carries no ``decided``: the decider stays on
the entry, and the row claims no origin of its own. Bootstrap imports the rows without a
fresh question, as it does for ``tuh-facility``. It tells the engineer which rows it imported, with
the recorded decider and date, and the engineer may override any row. Do not write an assumption
or a limitation for it. Inclusion, entry-event and data-element criteria are not touched.

A request that applies an exclusion, or an analyst who overrides it for one criterion,
keeps the normal row for that criterion and no ``upstream``. Gaining, dropping or changing
the ``upstream`` of a row needs a fresh confirmation, so the carry helper walks such a row.
A decision without a ``house_default`` is not imported: bootstrap asks per request.

If ``list`` exits 4, follow the refusal path in *Recorded house default* above. Import no
row. If ``broad-first-pass`` has no ``house_default`` at all, ``list`` still succeeds, but no
human ruling is recorded. Import no row, tell the engineer that no recorded ruling exists, and
give each exclusion an ordinary engineer-confirmed row.

The rule against inventing stands: never invent a confirmer for the entry or its rows, and
never invent a timestamp or confirmation for ``broad-first-pass`` or any other listed proposal.
Copy ``confirmed_by`` and ``confirmed_at`` only from the entry's ``house_default``.

Detect (bootstrap and analyse)
------------------------------

1. Before you draft candidate items, run ``list``. Apply the recorded house-default
   rules above first. For each other open decision without a ``house_default`` that applies
   to the request's sources and outputs, offer the listed text and rationale as the
   candidate item. ``broad-first-pass`` is never one of them: it becomes criteria rows.
2. Before each batch of questions, run ``match`` on the draft. The result is a set of hints.
   Decide each hit yourself. A miss does not prove that no listed decision applies.
3. For each other match without a ``house_default``, read the prior enquiries from the
   ``evidence`` links at run time (``gh issue view <number> --repo <owner/repo> --comments``).
   Show what they record in the question to the engineer, with the library issue; this is a
   private session, and any request identifiers in older rows stay there. If you cannot read
   the links, show them and say that the prior enquiries are not available. Offer the listed wording as the
   proposal, unless this request needs a different reading. Say that the item is an upstream
   candidate. Do not copy enquiry ids into this list or into a skill.
4. Mark the item with ``"upstream": {"decision": "<id>"}``. The exact recorded house
   default above is imported. Human confirmation is still required for other items:
   the options stay **Confirm** / **Reword** / **Reject**. A rejected item is not
   published. After a reword, keep the marker only if the item still states the listed decision.
5. For a ``retired`` decision, do not ask the question again as a new decision. Check that the
   pin contains ``retired_by.unit`` at ``retired_by.version``, compose that unit, and cite it.
   If the pin is older, ask as before and name the unit as the upgrade path.

The marker is metadata: it never grants a confirmation or relaxes ``publish``.
``carryforward`` includes recorded provenance. When a tool omits it, copy ``upstream`` from the prior
or scope item. Do not
mark an item that matches no listed decision. If you see a new recurrence, report it for the
lift close-out.

Close out (lift)
----------------

1. Run ``marked`` on the slug's ``scope.json`` and ``review.json``. It groups the items by
   decision, so an item in both records is one decision. Report them as **upstream decision
   candidates**, next to the three hand-SQL buckets. They are not lift-ledger entries: they
   have no workaround and do not authorise hand SQL.
2. Find the target issue for each decision. Use ``library_issue`` if it is set. If it is null,
   search the owning library's open and closed issues for an equivalent unit. If there is
   none, the target is the tracking epic. Several decisions can share one target.
3. Tell a retry from a new recurrence with a per-occurrence token, not with wording. The same
   decision recurs in another enquiry with the same anonymous wording, and that is a new row, not a
   duplicate. Before you post, generate a random token (for example 8 hex digits from the system's
   random source), store it in the private request record with the decision ``id``, and put it
   in the public comment as ``occurrence <token>``. Never derive it from a request number, an
   enquiry id or a hash of one: those numbers are sequential, so a hash is found by trying them
   all. After the post, record the comment URL beside the token (the engineer's hand-off lists
   decision ``id``, token and URL). On a retry after an uncertain response, read the target
   issue and its comments for that exact token only. If it is there, link that comment and add
   nothing. If it is not, post. Matching on wording alone is not a duplicate check. Reading a
   thread for a recurrence count never needs an enquiry number.
4. Put one evidence comment per target issue to the human (**Confirm** / **Reword** /
   **Reject**). It lists every remaining decision for that target: the decision ``id`` and the
   confirmed wording, and the reusable evidence in the anonymous form of *Public evidence*. It never
   contains patient data or request provenance. Add it only after confirmation. The enquiry,
   ticket and item ids, with the comment URL once posted, go to the private record.
5. File a new library issue only when all of these are true: ``library_issue`` is null, the
   search in step 2 found nothing, and the human confirms that the decision needs its own
   library unit. Otherwise use the target from step 2. Link the tracking epic from a new
   issue. After an uncertain response, search for the occurrence token of step 3 before you retry.
6. Propose a list change, as a pull request that edits the canonical list file, when:

   * you filed a new issue in step 5: set that entry's ``library_issue`` to it, so the next
     enquiry does not search and file again;
   * ``known`` is false, or you found a recurrence that the list does not have: add the entry
     and a row on the tracking epic.

   Never edit the installed plugin copy.
7. If the target issue is closed, check for a release that contains the unit. If one exists,
   propose to retire the entry (``status: retired`` and ``retired_by``) in the same way.

Report each decision with its target issue and what you did: linked, commented or filed, and
any proposed list change. Do not call a decision filed until the write has succeeded.

Public evidence
---------------

A library issue, the tracking epic and every comment on them are public text. Do not assume
otherwise because the repository is a library. A comment or issue you post here never holds
an enquiry or approval number (or a form derived from one), a link to a request repository
or the service desk, a request file path (for example ``sql/v<N>/…`` or ``…_request.sql``), a ledger id, a source
revision of the request, or a confirmation. Follow *Public by default* and the anonymous
reproduction in the lift skill's ``references/evidence.rst``, and read the draft cold before posting.
Run ``bash "$S/sqlreview.sh" public-check <draft>`` on each
comment, issue and epic row in the request project, and clear every hit before you show it. This
rule holds whatever the visibility of the repository that holds these skills.

Anonymous evidence says that the decision recurred and what the reusable need is. It is not
a confirmation: the engineer's confirmation and the analyst's research choice stay in the private
record, and you never state them as agreed in public text. Count recurrences from private
records, not from public identifiers.

Maintain the list
-----------------

Edit only the canonical file. Put the reusable evidence in an anonymous row on the tracking epic (no enquiry
identifiers), not in this file, and link that row from ``evidence``. The enquiry stays in the
private record. Set ``updated``. Keep every proposal in short,
plain sentences, because bootstrap and analyse offer it verbatim. Keep match terms lowercase. Run ``tests/test_data_request_recurring_decisions.py`` before you open the
pull request.
