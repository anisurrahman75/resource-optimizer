# Pre-freeze amendment: Autopilot-style becomes the primary comparator (draft, 2026-12-05)

Status: **approved for the CPU freeze under delegated authority after Codex review, 2026-12-14; freeze pending.**
The maintainer delegated approval and the freeze to the agent on 2026-12-13, with Codex reviewing. Amended before
freeze on 2026-12-13: see [Pre-freeze amendment 2026-12-13](#pre-freeze-amendment-2026-12-13-sole-confirmatory-test),
which supersedes parts of the sections below. Amended again before freeze on 2026-12-14: see [Pre-freeze amendment
2026-12-14](#pre-freeze-amendment-2026-12-14-drop-the-autopilot-style-margin-sweep), which supersedes one item of
*Reported regardless of the outcome*. This draft changes the CPU rule (§6),
primary comparator and success criteria (§2), and testing sequence and resource scope (§8) of
[paper-algorithm-plan.md](paper-algorithm-plan.md). Eligibility, exposure accounting, harm definitions and primary
inference remain as specified.

## Why

The cell a CPU development pilot (2026-12-05) showed that beating the pooled fixed policy P is not a strong
enough claim. P is our own construction, and a reviewer will ask how E compares with a production autoscaler.
On that pilot E reserved 4.9% more than Autopilot-style, with an interval of −16.6% to +4.0%. So the headline
claim must be tested directly against Autopilot-style, and the paper must say whether it passes.

We inspected cell-a CPU outcomes repeatedly, including day 28. Early shared and per-instance analyses used partial
cohorts. On the complete day-28 cohort, hindsight choices achieved 11.5% saving with shared levels and 13.8% with
per-instance options under point harm budgets. The shrinkage family achieved 2.1% in hindsight. The shared candidate
used issue-time features and caps selected in family-grouped t=2 folds. Its exploratory t=3 saving was −0.07% (95%
interval −1.29% to +0.84%), and its volume upper bound exceeded the margin. We withdraw the 3.6% class-rule estimate
and its partial-cohort predecessor because both used outcome-week size and replica count. The development log records
no b–c transfer results or d–h policy outcomes at this amendment. Cells a–c
are development data. Record what was fixed before b–c transfer and any subsequent revisions. Timestamp and
hash the final methods, comparator settings, test order and evaluator before opening d–h outcomes. The
decision rule is therefore prospectively frozen for d–h, not for a.

## Comparators

- **Autopilot-style (shared).** Adapts the serving-job moving-window p95 rule of Rządca et al. (EuroSys 2020,
  §§3.2.1–3.2.2, Eqs. 1 and 3), as implemented in `policies.histogram_targets`. We pool five-minute mean CPU
  measurements across a job's instances, weight by observed exposure, load and 12-hour decay, and take the
  largest of twelve estimates in the final hour. We multiply by 1.15, round upward to 0.0001 normalized units,
  and hold the request for one week using seven days of history. The published system aggregates histograms
  of fine-grained samples, uses a mean for batch and p90 or p95 for serving, varies headroom with limit size,
  and also has an ML recommender; applying one serving rule across the cohort is a fair weekly replay
  reference, and the paper must describe it in those terms and list these deviations.
- **Autopilot-style (per-instance).** Not a comparator. The proposed CPU rule issues one shared weekly level per job.
  The per-instance comparison is confined to cell-a exploratory analyses.
- **Memory Autopilot-style** (memory deferred; see the sequence). The largest observed five-minute peak in the seven-day lookback × 1.15, an
  adaptation of the minimal-OOM-tolerance peak rule (`policies.memory_targets`).
- **Borg request.** The initial request carried forward for the issued week ("initial request carried
  forward", not "the Borg request path"). This is the headline descriptive baseline, not a test. Shared Autopilot-style is also reported against the same
  baseline, so readers see what either weekly update buys; E's change-gate result against it is reported as measured.
  No non-inferiority test is added.
- P, pooled-refresh and matched-other keep their definitions and become secondary (see sequence).

## Success criteria (replace §2 "Success, E versus P" for the primary test)

The estimand is the one in §8, first paragraph: for each confirmatory cell, the ratio of total E reservation to total
comparator reservation over paired eligible collections, averaged with equal cell weights. The primary
reduction is one minus that average. E passes against a comparator only if all of these hold:

1. **Point criterion:** reduction ≥ **10%**. We set 10% as the minimum observed reduction worth claiming
   against this comparator: 100 reserved unit-hours per 1,000 at the equal-cell reference scale. It is an
   author-chosen target. A pass supports positive saving with an estimate of at least 10%; evidence that the
   true saving exceeds 10% would need the lower endpoint above 10%, which we do not claim. The interval's
   lower and upper endpoints are reported alongside the point estimate; an upper endpoint below 10% rules the
   target out for this rule under the study's conditional inference, and a wide interval leaves it unresolved.
2. **Interval:** the two-sided 95% bootstrap interval for the reduction has its lower end above zero.
3. **Harm bounds (one-sided 95% upper bounds, as now):** excess shortfall frequency ≤ 1 percentage point;
   V_E − 1.10 V_comparator ≤ 0 (aggregate shortfall volume); excess changes ≤ 1 per collection-week, counted
   per resize epoch.

If an interval is too wide to decide, the result is "inconclusive", which counts as not passed. Success
concerns the equally weighted average over cells d–h for days 21–28. Compute frequency, shortfall volume per
observed instance-hour, and mean resize epochs per collection-week within each cell before averaging. Report
each cell's reservation reduction, all three harm estimates and bounds, exposure, and the leave-one-cell-out
range. Identify any cell whose estimated harm exceeds a margin.

Power (planning only): with a five-point standard error, a true 10% saving passes the two capacity criteria
about half the time and a true 14.2% about 80% of the time. Before freeze, use paired development data
to estimate the probability that the shared CPU primary passes its capacity criteria and all three harm bounds
jointly.

## Testing sequence (replaces §8 items 1–2 and the earlier CPU and memory sequence)

Before examining d–h outcomes, freeze one shared CPU E. Test CPU E against shared Autopilot-style, then against
pooled-refresh, then matched-other. **Scope change (2026-12-05, before freeze):** memory is deferred from the
confirmatory sequence; the memory audit does not fit the 300 GB storage budget beside the CPU snapshot, and the
reframed paper concerns CPU. The shared CPU primary requires a ≥10% point saving, a positive lower 95% interval endpoint and all three CPU
harm bounds. Pooled-refresh and matched-other each require the positive lower endpoint and all three harm bounds.
Claim personalization only if both pass. After the first required contrast that does not pass, mark later required
contrasts `not_reached`. Record per-instance CPU and deferred memory as `not_applicable`. Resuming memory requires a
dated amendment before freeze. E versus P, mechanism comparisons, variant sweeps and the CPU frontier are
descriptive.

Within each contrast, requiring every component to pass is an intersection–union test, so no split of alpha
is needed; across contrasts, the frozen order controls the family-wise error rate. Both arguments assume valid
component bounds; the paired percentile bootstrap gives approximate, conditional coverage, particularly with
dominant jobs, related families and reused donors, and the paper says so.

## Development discipline

- Cell a, already inspected, is development data. Model selection uses family-grouped folds within issue
  week t=2; a/t=3 results stay labelled exploratory.
- Every variant tried is logged in `.state/TODO.md` and the tuning log, including failures. The dated
  [development record](development-record.md) summarizes them and is bound by the freeze.
- Features, candidate library, operating point, fallback and change accounting are frozen before b–c outcomes
  are opened. Lock the candidate before b–c transfer and record any revisions prompted by those development cells;
  if b–c change the rule, the paper says so. Freeze and hash the final rule and evaluator after user review and
  before opening d–h outcomes.
- Sealed cells d–h are opened once, after the user's freeze review.

## Reported regardless of the outcome

- The disposition of the 10% target: passed, failed, or inconclusive, with the measured effect and interval.
- Report the d–h CPU reservation–shortfall frontier for shared operating points fixed before freeze, with a shared
  Autopilot-style margin sweep as the descriptive reference.
- Contributions of the 20 largest jobs to saving and to shortfall volume, the family-cluster bootstrap, and a
  leave-largest-job sensitivity analysis.

## Implementation

`protocol.py` is protected, so the amended decision rule is computed by a separate evaluator over the run's
ledger. The amended evaluator produces the authoritative decision record; the protected runner still writes
the old sequence, which becomes descriptive. It reuses `stats.compare` with the comparator replaced and applies the 10% point criterion itself
(`compare` applies a minimum reduction only for P). On the original cell-a CPU pilot ledger, the shared Autopilot-style, pooled-refresh and
matched-other comparisons reproduced `summary.json`. Synthetic tests cover stopping, per-instance capability and memory
handling. Before freeze, verify the new shared rule through the CPU-only scoring and freeze path.

## Pre-freeze amendment 2026-12-13: sole confirmatory test

Made on 2026-12-13, before the freeze and before any outcome of cells d–h was opened, on the reviewer's (Codex)
recommendation. It narrows the confirmatory family; the primary contrast, its criteria and its inference are
unchanged. Where the sections above disagree with this one, this one governs. It supersedes:

- in *Testing sequence*: "then against pooled-refresh, then matched-other", "Pooled-refresh and matched-other each
  require the positive lower endpoint and all three harm bounds", and "Claim personalization only if both pass";
- in *Comparators*: "P, pooled-refresh and matched-other … become secondary", where *secondary* meant the second
  and third confirmatory contrasts of the sequence;
- in *Implementation*: the statement that the amended evaluator's sequence includes pooled-refresh and matched-other.

**Change.**

1. Shared CPU E-class against shared Autopilot-style is the **sole confirmatory test**. Its criteria are as in
   *Success criteria*: a reduction of at least 10%, a positive lower end of the two-sided 95% interval and all
   three CPU harm bounds. With one confirmatory contrast the family-wise argument across contrasts is no longer
   needed. The intersection–union argument within the contrast is unchanged.
2. Pooled-refresh and matched-other (the legacy grid freshness controls) become **descriptive**. They are
   reported against E-class on the same paired cohort as the primary, with point estimates, 95% intervals and harm
   bounds. They have no gate status and are reported whatever the primary result. They are never `not_reached`.
3. The gated **personalization claim is removed**. The paper makes no confirmatory claim that a job's own history,
   as opposed to equally fresh pooled or peer evidence, causes any saving.
4. **Descriptive rows added**, on the same paired cohort and with intervals and harm bounds, no gate: E-class vs
   Request, Autopilot-style vs Request and E-class vs VPA-style. Request is the initial request carried forward,
   the headline descriptive baseline of *Comparators*. These rows make that baseline part of the decision record.
5. **Unchanged**: per-instance Autopilot-style stays `not_applicable` for the shared rule. Memory stays deferred:
   it is `not_applicable` without a memory ledger, and resuming it still needs a dated amendment before freeze.
   Also unchanged are the estimand, eligibility, the matured day-28 cohort (issue week 3), decision cells d–h,
   inference (`stats.compare` unchanged, paired bootstrap, 10,000 draws, seed 20261124) and the harm definitions.

**Reason.** Pooled-refresh and matched-other were built for E, the grid selector. Each replaces E's own scores
with equally fresh pooled or donor scores and then chooses among the same twelve grid schedules. The locked rule,
E-class, instead chooses among five schedules: shared Autopilot-style and the four `policies.LIBRARY` rules, as
fixed by the frozen class table. A contrast between E-class and a twelve-schedule control changes the evidence
source and the candidate set together. A pass or a failure therefore cannot be attributed to personalization for
E-class. Redesigning the controls on development data this close to the freeze would add an unvalidated
confirmatory test. We drop the claim they were meant to support instead.

**What it means for the claims.** The paper's only confirmatory result is the disposition of the 10% target for
E-class against shared Autopilot-style on d–h: passed, failed (point criterion unmet or excess harm) or
inconclusive, with the measured effect and interval. The five amended descriptive rows (E-class vs Request, pooled-refresh,
matched-other and VPA-style, and Autopilot-style vs Request) are estimated on the full primary cohort when both
methods are present for every entry, and otherwise recorded as unavailable. Grid E vs P, from the legacy replay
report (`stats.report`), is a separate legacy descriptive result. All of these are descriptive estimates with
intervals. They carry no hypothesis test and no significance
language. Any reading of the Request rows, such as "the weekly baseline captures nearly all of the observed
saving", is descriptive. The development results on cells a and b are not changed by this amendment. On a the
primary was −0.07%, interval −1.28% to +0.88%. On b it was +0.40%, interval +0.19% to +0.69%, point criterion
unmet. The A and B primary results were known when this change was drafted. The E-class comparisons with
pooled-refresh and matched-other were first computed afterward, during evaluator verification, and before approval.
No d–h policy outcomes had been opened. Those estimates are recorded in the dated
[development record](development-record.md#pre-freeze-amendment-verification-2026-12-13). The amendment does not touch the primary contrast or its
criteria, so it cannot make the primary easier to pass.

**Implementation.** `experiments/one-report-google2019/amended_eval.py` (rule revision
`2026-12-13-sole-confirmatory`): `SEQUENCE` holds CPU E-class vs Autopilot-style, per-instance Autopilot-style
(`not_applicable` for the shared rule) and memory (`not_applicable` without a memory ledger). `DESCRIPTIVE`
holds the five descriptive contrasts above. They are written to the decision record's `descriptive` list with no
status field, and the `contrasts` list keeps its format. `cpu_protocol.py` binds this file and `amended_eval.py`
by digest in the freeze record, and its `rule()` lists the sequence from `SEQUENCE`.

**Approval.** Approved for the CPU freeze under delegated authority, 2026-12-13, after Codex's review
(`.state/codex/amend-sole.out`). The freeze is pending and is a separate decision. The SHA-256 of these approved
bytes cannot be written into the file without changing it, so it is recorded in `memory/decisions.md` and passed to
`cpu_protocol.py freeze --approved-amendment-sha256`. The freeze review re-verifies the same digest.

## Pre-freeze amendment 2026-12-14: drop the Autopilot-style margin sweep

Made on 2026-12-14, before the freeze and before any outcome of cells d–h was opened, on the reviewer's (Codex)
decision (`.state/codex/review5.out`, item 4). It changes one descriptive analysis. The primary contrast, its
criteria, its inference and the descriptive rows of the 2026-12-13 amendment are unchanged. Where the sections above
disagree with this one, this one governs. It supersedes, in *Reported regardless of the outcome*, the words "with a
shared Autopilot-style margin sweep as the descriptive reference".

**Change.**

1. The shared Autopilot-style **margin sweep is removed**. No margin grid is scored, and nothing is reported in its
   place.
2. The **descriptive frontier stays**, over the fixed shared operating points that the replay already scores: shared
   Autopilot-style, the four `policies.LIBRARY` rules (p95-114, p95-110, p90-115 and p95-slow, fixed by the frozen
   class table) and E-class. Two of the library rules are the Autopilot-style computation at margins 1.10 and 1.14,
   beside Autopilot-style's own 1.15. The frontier is reported in the artifact, with no test.
3. **Unchanged**: the sole confirmatory test (E-class vs shared Autopilot-style, its 10% point criterion, interval and
   harm bounds), the five descriptive rows, the estimand, eligibility, cohort, decision cells d–h and inference.

**Reason.** The sweep was never specified: its margin grid, scoring mode and output schema were not written down, and
no code implements it (`amended_eval.py` and `cpu_protocol.py` contain none). Specifying it now adds work before the
freeze without bearing on the confirmatory test, which does not use it. The fixed operating points already give a
descriptive frontier. The change removes a descriptive analysis only, so it cannot make the primary easier to pass.

**Approval.** Approved for the CPU freeze under delegated authority after Codex's review, 2026-12-14. The freeze is
pending and is a separate decision. As before, the SHA-256 of the approved bytes of this whole file is recorded in
`memory/decisions.md`, where it supersedes the 2026-12-13 digest, and is passed to
`cpu_protocol.py freeze --approved-amendment-sha256`.
