Release conventions
===================

Read this before delivery, when a skill must settle the release state, and when a request
asks for dates, validation listings, study identifiers, aggregate counts or clinician names. Evidence: two related
enquiries whose builder had to decide each point from first principles (issue #389),
and the governance ruling below (issue #413). Known approval restrictions and the
requester's confirmed scope override these conventions. Record each choice you make
under them as an assumption or a ledger decision.

Approved enquiry: build, then analyst review
-------------------------------------------

The approval of an enquiry is the permission to build, commit and push its request code
(issue #445, JoshKgh decision, 2026-09-29). The engineer does not need a separate
permission step for that in-scope work. During review, the data analyst checks the
delivered elements against the approval before release; do not claim that check is
complete during the build.

* Build every requested element as usual, including identifiers and free text:
  for example ``clinic_notes``, outwards correspondence and URN/MRN keys.
  Do not withhold a requested output or mark it ``internal`` just because the
  approval is unchecked. This does not authorise extra, unrequested elements.
* Unchecked coverage is not a blocker, open question or Ben note item.
  At most one limitation names all approval-sensitive requested elements for the
  analyst's review. Reuse it in the analyst hand-off; do not repeat the question
  at each stage. For example: "Analyst review: check the requested clinic notes,
  correspondence and MRN against the approval before release."
* A known restriction or custodian decision still comes first: cite it, do not
  build the prohibited output, and route the conflict to the approver or custodian.
  Validation listings and study-ID link tables remain undelivered, as below.
* Enquiry approval does not override runtime tool permissions, hooks or the
  selected task's scope. Triage-only stays read-only. Warehouse queries and
  release actions retain their separate authorisation. Agents never write to service-desk.
  If a runtime action is denied, report it and stop; never retry in another form
  or route through another agent to evade the denial. Only the engineer may
  change host permission settings, not the agent.

Release state from evidence
---------------------------

``/data-request:fix``, ``/data-request:amend`` and ``/data-request:release`` work out the
release state from repository evidence before they ask (issue #534). Read these signals.
All reads are read-only:

* ``data/Released/v*/`` versions and release tags (``git tag --list``).
* Published releases and their notes, and ``.sqlreview/releases/*/release.json``.
* ``data/Review/`` pointers.
* The triage ledger and merged release PRs. A ledger stage of ``release`` means that release
  preparation started or finished. It is not delivery, so it never settles Released on its own.
* The deliverable PR and the service-desk issue text. Agents read service-desk but never write to it.

Settle the state from those signals:

* **Released.** A released version, a release tag, a published release or a merged
  release PR settles it. Do not ask.
* **Unreleased.** No released version, tag, published release or merged release PR exists.
  No ``data/Review/`` pointer exists, or the text says that its data stayed inside RDL.
  The human, the deliverable PR, the ledger or the service-desk issue says that nothing
  reached the requester. Do not ask.
* **Unconfirmed.** The signals conflict, or no text says that nothing reached the
  requester. Ask one question that names the gap. Make no edit until it is answered.

A ``data/Review/`` pointer is a release candidate, not a release. When its data could have
reached the requester, the one question is whether it did.

State the result in one line that names what you read. For example: "Not released: no
``data/Released/v*/``, no tag, no ``data/Review/`` pointer, and the PR says not handed
over." When you ask, give the same line first, then the one question. Ask only for what
the evidence cannot show.

Personal information
--------------------

On 2026-09-28 the RDL governance owner ruled that clinician names are not personal
information for RDL work (issue #413). It applies to clinic, clinician and other
resource labels in any source.

* Patient identifiers are personal information: name, URN/MRN, date of birth,
  address, Medicare number and free text.
* A request may select on or deliver clinician and resource labels, for example the
  nurse and doctor names in ``BI-Reporting.dbo.OPD_Appointments.Resource``, and a
  probe may return them (``performance.rst``, "Probe design"). Staff and person keys
  stay out of probe output, and small-cell suppression still applies.
* An approval or de-identification assessment that restricts clinician names
  overrides this ruling.
* The child's pre-push PII scan (Presidio ``PERSON``, data-analysis-scaffold v0.5.0)
  can flag such a label in request SQL. Add that exact label to the child's
  ``.pii-allowlist`` and cite the ruling in the commit or PR. Never allowlist a
  patient's name.

Raw dates or a derived outcome
------------------------------

* Deliver raw dated events by default, with their source. Turning a date into an
  outcome is the researcher's modelling choice ("Leave modelling choices to the
  researcher" in ``SKILL.md``).
* Deliver a derived outcome instead of the raw date only when the approval or the
  confirmed scope names the derived outcome, or when a known approval restriction
  excludes the raw date. For example, an approval can permit "died within 30 days" but not
  the date of death.
* For a derived outcome, record its rule (anchor, window and boundaries) with
  ``record_assumption()``. Keep the raw date for validation outside the delivery
  run.
* Deliver both only when both are requested and no known restriction excludes
  them. Unchecked approval alone does not withhold either requested output; the
  analyst checks coverage during review.

Validation listings stay out of the delivery
--------------------------------------------

Validation listings (row-level checks, samples and cross-source comparisons) stay
inside RDL. By default, keep them out of the delivery run: put them in a separate
run or script whose output is never delivered, and say so in the task output.

Use the ``-- @extract: <name> internal`` marker only when the runtime that the child
selects supports it. Run ``release.sh runtime`` (see "Check the selected runtime first" in
``operator-handover.rst``) and read ``guarantees.internal_extract_marker.state``:

* ``yes``: the packaged runtime (scaffold v0.5.2 and later) supports the flag. The
  batch's parquet is written to ``data/02_extracts/`` and saved as usual, but it gets
  no sheet in the delivered workbook. Any other trailing token refuses the run before
  SQL runs. A run whose every output is internal is refused.
* ``no``: the runner is a legacy ``scripts/run_extract.py`` (scaffold v0.5.1 and
  earlier). It accepts ``-- @extract: <name>`` only. Its marker pattern does not match
  a line with a trailing ``internal``, so the batch falls back to an ``extract_NN``
  name and **lands in the delivered workbook**. Use a separate run instead.
* ``unknown``: do not use the flag. Report the missing facts to the engineer.

Never hand-edit a generated marker (``/data-request:amend``).

Study IDs
---------

This pattern is a default that RDL has not yet confirmed as a house convention. An
approval, the data custodian or the de-identification assessment overrides it.

1. Fix the final delivered cohort first.
2. Give each person one study ID. Draw the order at random (for example
   ``ORDER BY NEWID()``), then number with ``ROW_NUMBER()``. Never derive the ID
   from a URN, MRN, ``PERSON_ID``, date of birth or a hash of them, and never
   number in source or date order.
3. The link table (study ID to source person key) is a re-identification key. It
   never goes in any extract of the delivery run. Store it only in a separate,
   undelivered run or RDL-only store. Use an ``internal`` marker for it only when
   the pinned runner supports the flag, as above.
4. Reuse that link table for every amendment of the same enquiry, so the IDs stay
   stable. A random draw is not reproducible, so never regenerate it.
5. Record the method with ``record_assumption()``.

Small-cell suppression
----------------------

For delivered aggregates, these skills set no organisation-wide threshold.
Probe and handover/open output use the probe floor below. The governing delivery
threshold is the
"Cell suppression threshold" field of the request's de-identification assessment
(``nq-rdl/documentation``,
``zensical/governance/docs/governance/deidentification-assessment.md``), or a
threshold stated in the approval. If neither states one, ask the approver or
requester, and record the answer as a decision before release. Do not choose a
number yourself.

Suppression applies to every aggregate that leaves RDL: delivered counts,
cross-tabulations and summary tables, and aggregates quoted in handover/open
channels such as task output, PR bodies, release notes and comments. Apply the
assessment's delivery threshold to delivered aggregates and the controls below
to quoted evidence, with complementary controls in both cases.
A row-level extract delivered under an approval is governed by that approval,
not by cell suppression. Probe output uses the stricter controls below.

Default and count exception
---------------------------

Decided by the Data Engineer: a probe, a plausibility check and a UAT checklist
return a verdict, ``PASS`` or ``FAIL``, by default. The verdict probe in
``performance.rst`` is the default route. No count reaches the agent unless the
Data Engineer approves a **count exception** for that specific probe or check
before it runs.

* **Record.** Write the approval in the header of the saved probe file, or in the
  results file of that check, in the field ``count_exception``. The value holds the
  approver handle, the date and the probe identifier. A later session checks that field.
  The agent never writes this field. The Data Engineer or the operator adds it, copied
  from the Data Engineer's written approval. A field that the agent wrote is not an approval.
* **No self-approval.** The agent never grants, assumes or infers a count exception.
  A plan-level or general go-ahead is not an exception. A count exception for one probe
  does not cover another probe or a rerun with changed SQL.
* **Controls.** The floor, rounding, suppression and perimeter rules below apply in
  full to every count that an approved exception allows.
* **No field, no counts.** Without the field, ask the operator for the verdict
  form only. If counts arrive anyway, treat them as exact counts that reached you
  and follow the paragraph below.
* **Lookup discovery grid.** A lookup that a verdict cannot answer may return a discovery
  grid with codes, labels and matched-term provenance only. The grid holds no count, row
  total, frequency, rank by frequency or other column that comes from the population.
  A grid with a count needs a recorded ``count_exception``. Plausibility checks stay verdict-only.

Probe disclosure control
------------------------

Authority: Queensland Health *De-identification and anonymisation of data
guideline* v2.0 (March 2026). Verify against that canonical guideline and the
request's assessment before sharing; an inaccessible private ``nq-rdl/pynon``
copy is not required reading. The guideline describes k-anonymity with k = 5,
small-cell wording of both "less than 5" and "no cell may be ≤ 5", random
rounding (base 3 as an example), open-ended banding and primary/secondary
suppression; it warns that suppression does not protect against differencing.
The following are RDL probe conventions decided by JoshKgh on 2026-09-30,
not claims that the guideline mandates these particular tiers.

Perimeter and fact kinds
~~~~~~~~~~~~~~~~~~~~~~~~

* **RDL-only:** the results file may retain unrounded evidence in an
  access-controlled RDL store, subject to the floor below. Runbooks reference
  that file rather than embedding exact counts. A committed file is not
  automatically RDL-only; review the repository's history before handover.
* **Handover:** SQL headers, scope and review files use these controls.
* **Open channels:** issues, PR bodies and chat (including AI-agent output) use
  these controls too. Restrict the audience as well; rounding is not approval.

A runbook or results file not excluded from the handover set is handover tier.
If exact counts reach you, do not repeat them: apply these controls before
writing any handover or open-channel text, and ask the operator for formatted
output. Reading existing exact evidence does not authorise echoing it.

Counts of people, episodes, admissions and events use the floor at **every tier**:
every probe grid and temp-table fill count, including RDL-only results, applies
it in the probe SQL through ``@min_cell``. Only rounding is relaxed for RDL-only
exact evidence; handover/open output uses the formatter below. Structural
counts of distinct codes, labels, fields, tables and columns remain exact, as do
run metadata (timings, run dates and versions). Exception: a grid folding rare
labels into "other" must omit the distinct-label total, which reveals how many
labels were folded. A patient duration or event date is not run metadata.
Ask the assessment owner whether facts about the delivered cohort, which an
analyst can recompute from the extract, need rounding in the handover tier;
pending that decision, keep these controls. An approved extract is not changed.

Floor and rounding
~~~~~~~~~~~~~~~~~~

Start with F = max(7, assessment/approval threshold), interpreting any inclusive
suppression boundary before taking that maximum. If 7 < F <= 14, raise F to 15
for this release. This final F is the display floor and SQL ``@min_cell``:
counts from 1 through F-1 use **one token**, ``<F``, throughout handover/open
text, including coverage wording (``all but fewer than F``); never mix those
tokens. Delivered extracts use the assessment's tokens. Thus an assessment floor of 10 gives ``<15`` for every count from 1–14.
An assessment may raise this floor, never lower it. If its threshold is unknown,
ask and record the answer before sharing; do not assume that 7 is sufficient.
Zero may show as ``about 0`` only after the differencing check below; if that
check fails, show the same ``<F`` token, not a separate zero disclosure.

For unsuppressed counts, select the step from the **exact integer**:

* 7–14 (only when F = 7): ``between 7 and 14``.
* 15–99: nearest 5.
* 100–999: nearest 10.
* 1,000 and above: two significant figures, step = 10 ** (digits(n) - 2),
  where digits(n) is the decimal digit count.

Use decimal half-up, never binary floats or ties-to-even: for nonnegative n and
step s, rounded = s * floor((2*n + s) / (2*s)), using integer arithmetic.
For F >= 15, pool an initial interval: **every** n from F through Y shows
``between F and Y``; counts above Y round normally. Derive Y from the exact
preimages of the rounding function, using each input's own tier, not a step
selected solely from F. For a displayed rounded value r, use S = the larger
of its displayed-value step and the steps of its exact preimages when checking
whether its implied interval lies above F: require 2*r - S >= 2*F.
Start with the first qualifying rounded value r* at/above the floor and set Y
to the greatest exact integer that rounds to r*. Within one tier that top is
r* + ceil(s/2) - 1; verify the actual preimage across tier boundaries rather
than applying that formula with the wrong step. If a later tier/unit transition
would again imply a value below F, extend Y through that unsafe interval and
the next qualifying interval; repeat until every display above Y is safe.
Every shown positive count must have at least **three exact preimages** under
this formatter for the same F; a singleton band is not safe. Check both this
minimum and the implied interval, not just the displayed centre. Band bounds
are full ungrouped integers, never k/M suffixes, even when F >= 1,000.
Every displayed rounded count carries ``about``, even when rounding leaves it
unchanged. Suppression tokens and explicit count ranges are exceptions,
not exact-count disclosures. The same qualifier applies to shown rounded shares
and derived values, not to structural counts, metadata or band boundaries.
Choose the display unit **after rounding**: below 1,000 use an integer; from
1,000 use k, from 1,000,000 use M, then B at 1,000,000,000 and T at
1,000,000,000,000; larger values are out of scope, so omit them pending review.
Preserve two significant figures for unit displays, including a trailing decimal
zero, except when rounding carries to a new power of ten.
The unit switch follows rounding, with no separate threshold: 995 at step 10
already rounds to 1,000, and 995,000 at step 10,000 already rounds to 1,000,000.

Boundary test table (F = 7; exact inputs are synthetic, not probe evidence)::

  Exact | Shown
  0 | about 0
  1 | <7
  6 | <7
  7 | between 7 and 14
  14 | between 7 and 14
  15 | about 15
  17 | about 15
  18 | about 20
  99 | about 100
  100 | about 100
  104 | about 100
  105 | about 110
  994 | about 990
  995 | about 1.0k
  996 | about 1.0k
  999 | about 1.0k
  1000 | about 1.0k
  1049 | about 1.0k
  1050 | about 1.1k
  9999 | about 10k
  10000 | about 10k
  99949 | about 100k
  99999 | about 100k
  100000 | about 100k
  994999 | about 990k
  995000 | about 1.0M
  999499 | about 1.0M
  999500 | about 1.0M
  999999 | about 1.0M
  1000000 | about 1.0M

Raised-floor boundary table (assessment floor | exact | shown; synthetic)::

  10 | 1 | <15
  10 | 9 | <15
  10 | 10 | <15
  10 | 14 | <15
  10 | 15 | between 15 and 22
  10 | 22 | between 15 and 22
  10 | 23 | about 25
  16 | 1 | <16
  16 | 15 | <16
  16 | 16 | between 16 and 22
  16 | 22 | between 16 and 22
  16 | 23 | about 25
  17 | 16 | <17
  17 | 17 | between 17 and 22
  17 | 22 | between 17 and 22
  17 | 23 | about 25
  21 | 20 | <21
  21 | 21 | between 21 and 27
  22 | 21 | <22
  22 | 22 | between 22 and 27
  22 | 27 | between 22 and 27
  22 | 28 | about 30
  24 | 24 | between 24 and 32
  97 | 96 | <97
  97 | 97 | between 97 and 114
  97 | 99 | between 97 and 114
  97 | 114 | between 97 and 114
  97 | 115 | about 120
  951 | 951 | between 951 and 1149
  951 | 995 | between 951 and 1149
  951 | 1149 | between 951 and 1149
  951 | 1150 | about 1.2k
  1000 | 999 | <1000
  1000 | 1000 | between 1000 and 1149
  1000 | 1149 | between 1000 and 1149
  1000 | 1150 | about 1.2k

Unlike the guideline's random-rounding example, this rule is deterministic for
reproducible header builds and provenance hashes. It is not differential privacy:
rebuilding for a changed cohort, overlapping grids or old exact text can expose
a change despite rounding. Review the combined releases, not just one output.

Coverage, equality and derived evidence
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Never write unquantified "almost all". Use only these coverage forms:

* "all" only when the runner checked equality on exact counts;
* "all but fewer than F" for a positive remainder below the effective floor;
* "about P% of about N (about R without)", with R using the count formatter
  (substitute ``between 7 and 14`` or ``between F and Y`` where required);
* open end bands such as "more than 97%" or "under 0.05%", built from the exact
  remainder and denominator, only after the combined-disclosure check below.

Preserve a checked equality as a claim in words: "for every cohort case",
"equal to the cohort size" or "the rule removed no case", followed by a safely
shown size. Rounded operands that happen to match are not equality evidence.
Compute differences, ratios and shares from **exact operands**, then round the
result, never subtract displayed operands. If the displayed difference is wrong
by more than one rounding step for the exact difference, print the safely shown
derived value as well; suppress it if small or disclosive. For shares/ratios use
decimal half-up to two significant figures. If a numerator, denominator or
remainder is below F, never show the share/ratio as a number: use "all but fewer
than F" where applicable, or an open band. A band, combined with all shown
evidence, must not narrow that numerator or remainder more precisely than
``<F``; widen it or omit it if it does. A share whose rounding reaches 0% or
100% must use an open band, not a rounded endpoint; a checked equality remains
a claim in words. When the exact denominator N is below 100, coarsen shares
further (for example open bands or whole tens of percent), or omit them:
two-significant-figure shares can pin a count within a shown band. Check the
combined count/share preimages, not just each value alone. These rules also
apply to floor-bounded counts and their ratios, not just the default floor.

Complementary controls
~~~~~~~~~~~~~~~~~~~~~~

Check every total and part in **every file of the handover set**, including
prose and SQL headers, against grids, fill counts, other probes and prior
releases. Never request unsuppressed totals for subtraction; treat NULL/blank
counts as parts. Mask another cell/part, coarsen or omit
values whenever subtraction or combined rounding intervals could recover or
narrow a masked count. Rounding alone is not proof of safety. Old exact text in
git history remains a risk; editing the current header does not erase it.

Band patient durations and date differences with open-ended ends (for example
"91 to 365 days" and "over 365 days"); show patient/event dates by month or
coarser. Fold every code/label occurring on fewer cases than F into one "other"
row; apply the floor to that pooled count too, and omit labels that remain
identifying through rarity even above F. Never show free text. A grid crosses at
most two quasi-identifiers (for example age band, sex, facility or specialty)
besides the measure. Mask MIN and MAX for small cells; take them only from dates,
category codes and numeric ranges, never of an identifier, name or free-text
column, then apply the date/range controls above.

Provenance and lint
~~~~~~~~~~~~~~~~~~~

Engineer rationale cites the stable probe result id and states the conclusion
in words. Analyst-facing limitations add a safely shown value from that result.
Cite its SQL revision and scoped population with the id; if no stable probe
result id exists yet, cite the results file, SQL revision and run date instead.
A rerun must not silently retarget old evidence or force a scope revision merely
to refresh a number.
Use one shared formatter in a request's builder for every displayed value, not
ad hoc hand rounding. Until that formatter exists, apply the integer formula
and boundary tables mechanically (an agent may compute them), and record
``manual/interim formatting`` in the provenance. Ask the operator for formatted
output where possible; this interim computation is permitted when only exact
evidence is available, not permission to echo it. Check new results for changed
conclusions before updating text.

Lint contract for a probe sentence: fail on a bare integer of 7 or more or any
comma-grouped integer. Accept formatted ``about`` values, approved range/band
boundaries, suppression tokens, ``all but fewer than F``, provenance/run-metadata
tokens and fixed workbook format limits (1,048,575; 16,384; 32,767; 31); a local
``[structural-count]`` marker exempts only an explicitly identified structural
count, never a population count or folded-label total. Review exemptions and
coverage/equality claims as well as the numeric check. This lint will not catch
bare population counts of 1–6; reviewers must reject those too. This is an
authored review rule, not an installed lint tool; automated sentence
classification and the shared builder formatter belong in the request/scaffold follow-up.

Do not retrofit released or handed-over repositories. No runner enforces these
controls yet; do not claim it does. Workbook limits: `delivery.rst <delivery.rst>`_.
