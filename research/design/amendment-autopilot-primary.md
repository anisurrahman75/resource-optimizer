# Pre-freeze amendment: Autopilot-style becomes the primary comparator (draft, 2026-12-05)

Status: **draft**, for Codex review and the user's freeze review. Nothing here is frozen. It amends §2 (success
criteria) and §8 (testing sequence) of [paper-algorithm-plan.md](paper-algorithm-plan.md). Every other rule
there (eligibility, coverage, weekly cutoff, maturation, exposure accounting, harm definitions, bootstrap
design) is unchanged.

## Why

The cell a CPU development pilot (2026-12-05) showed that beating the pooled fixed policy P is not a strong
enough claim. P is our own construction, and a reviewer will ask how E compares with a production autoscaler.
On that pilot E reserved 4.9% more than Autopilot-style, with an interval of −16.6% to +4.0%. So the headline
claim must be tested directly against Autopilot-style, and the paper must say whether it passes.

This amendment follows inspection of cell-a CPU outcomes, including the original −4.9% saving estimate,
approximately 2–6% savings from exploratory shared-flat rules, and incomplete per-instance results. Later the same day
(complete cohort): hindsight choices saved 11.5% (shared) and 13.8% (with per-instance options) under the point harm
budgets; a per-instance shrinkage rule saved at most 2.1% even in hindsight within its family; and a shared rule using
only issue-time information, selected by family-grouped cross-validation within t=2, saved −0.07% at t=3 (95%
interval −1.29% to +0.84%) and missed the volume bound. An earlier 3.6% class-rule estimate used outcome-week size
and replica count and is withdrawn as contaminated. Cells a–c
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
- **Autopilot-style (per-instance).** Not used: the frozen CPU E issues one shared level per job (decided
  2026-12-05 after the cell-a trial above). The definition is kept for reference only. Originally: required only if the frozen E can issue per-instance levels. Apply the
  same estimator and 1.15 margin per instance. Freeze the minimum usable history and shared fallback, and use
  identical cutoffs, exposure, rounding and resize-epoch accounting. Report pods changed per epoch. Show shared
  and per-instance versions of both methods, with the same information and actuation options for E and its
  freshness controls. (On partial cell-a data the raw per-instance estimator needed 7–12% MORE reservation
  than shared at matched hits, so a win against it can reflect shrinkage, fallback or selection; the paper
  must separate these.)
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
about half the time and a true 14.2% about 80% of the time. Before freeze, estimate the JOINT pass
probability (capacity and harms) from paired development data that preserve their dependence, especially for
volume, and report the chance of reaching the memory test separately.

## Testing sequence (replaces §8 items 1–2 and the earlier CPU and memory sequence)

Before examining d–h outcomes, freeze one shared CPU E. Test CPU E against shared Autopilot-style, then against
pooled-refresh, then matched-other. **Scope change (2026-12-05, before freeze):** memory is deferred from the
confirmatory sequence; the memory audit does not fit the 300 GB storage budget beside the CPU snapshot, and the
reframed paper concerns CPU. If memory is resumed before the freeze, its test follows matched-other against the
shared memory adaptation; otherwise the paper reports no memory claim. The per-instance contrast is not applicable. The Autopilot-style contrasts require a ≥10% point reduction, a positive lower
endpoint of the two-sided 95% reduction interval, and all three resource-specific harm bounds. The two
freshness contrasts require the positive lower endpoint and all three harm bounds. Claim personalization only
if both pass. At the first failed, inconclusive, or unevaluable required contrast, mark every later test
`not_reached`. This order supersedes the previous CPU and memory sequence. E versus P, memory
personalization, the mechanism comparisons, variant sweeps and the cost–harm frontier are descriptive.

Within each contrast, requiring every component to pass is an intersection–union test, so no split of alpha
is needed; across contrasts, the frozen order controls the family-wise error rate. Both arguments assume valid
component bounds; the paired percentile bootstrap gives approximate, conditional coverage, particularly with
dominant jobs, related families and reused donors, and the paper says so.

## Development discipline

- Cell a, already inspected, is development data. Model selection uses family-grouped folds within issue
  week t=2; a/t=3 results stay labelled exploratory.
- Every variant tried is logged in `.state/TODO.md` and the tuning log, including failures.
- Features, candidate library, operating point, fallback and change accounting are frozen before b–c outcomes
  are opened. b and c are then a transfer check. If b–c change the rule, they become development data too, and
  the paper says so.
- Sealed cells d–h are opened once, after the user's freeze review.

## Reported regardless of the outcome

- The disposition of the 10% target: passed, failed, or inconclusive, with the measured effect and interval.
- The measured cost–harm frontier on d–h for a small set of deployable operating points frozen beforehand,
  with the shared and per-instance Autopilot-style curves (margin sweep) as references.
- Contributions of the 20 largest jobs to saving and to shortfall volume, the family-cluster bootstrap, and a
  leave-largest-job sensitivity analysis.

## Implementation

`protocol.py` is protected, so the amended decision rule is computed by a separate evaluator over the run's
ledger. The amended evaluator produces the authoritative decision record; the protected runner still writes
the old sequence, which becomes descriptive. It reuses `stats.compare` with the comparator replaced and applies the 10% point criterion itself
(`compare` applies a minimum reduction only for P). Before the freeze, the evaluator is checked against
`stats.compare` on the cell a pilot ledger. The Autopilot-style contrast rebuilt from the ledger already
matches `summary.json` exactly (2026-12-05). That check covers only the shared CPU contrast; the evaluator must
also be tested on the per-instance branch, memory limits and stopping behaviour before the freeze.
