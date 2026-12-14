# Development record before the freeze

Status: **append-only log**, started 2026-12-05. The CPU-scope freeze (`cpu_protocol.py freeze`) binds this file
by SHA-256, so it records everything done with development data before the freeze. Entries are dated (UTC).
Detailed working notes, including every configuration tried, are in `.state/TODO.md` and the analysis scripts under
`.state/analysis/`. The decision rule this record supports is in
[amendment-autopilot-primary.md](amendment-autopilot-primary.md).

## What each cell has been used for

Historical snapshot as of 2026-12-05, kept unchanged. Later uses are in the dated sections below: cell b ran the
locked E-class transfer check (2026-12-12) and then the final CPU tuning round (2026-12-12 to 2026-12-13); cell c's
transfer check is pending; d–h stay sealed. (Note added 2026-12-14.)

| Cells | Use as of 2026-12-05 | Outcomes inspected |
|---|---|---|
| a | Pilot, diagnosis, method development, model selection | Yes, repeatedly, including day 28 (t=3). Development data. |
| b, c | Eligibility funnels (candidate counts) only | No policy outcomes. |
| d–h | Planning funnels from 2026-11-28 (eligibility counts, before the droplist v3 event recovery) | None. Sealed. |

## Cell a, CPU (2026-12-05)

- **Formal-cohort pilot** (`results/cpu/dev-pilot-a`, finished 08:44 UTC; 2,402 jobs scored at day 28). Grid E
  against the initial request carried forward: 21.7% less reservation [3.3, 40.7]. Against Autopilot-style: 4.9% more
  [−16.6, +4.0], with more shortfall hours. Every gate failed on extra request changes (about 3 per job against a
  limit of +1).
- **Grid oracle** (09:00). Choosing each job's best grid point in hindsight at Autopilot-style's hit rate still
  reserved 2.8% more than Autopilot-style. The registered grid cannot reach the 10% target through selection.
- **Flat and per-instance hindsight** (09:00–17:30, complete cohort at 17:21). With hit and volume budgets pooled
  within the cell, the best hindsight choices reach 11.5% below Autopilot-style with shared weekly levels and 13.8%
  with per-instance options (day 28, inside the point harm budgets).
- **Causal selectors** (09:50–17:30). Rules trained on t=2 and scored on t=3:
  - per-job winner selection is 33–39% worse than Autopilot-style (winner's curse);
  - one shared variant learned on t=2 gives +2.9%;
  - a size × replica class rule gives 3.6%. This estimate is **withdrawn**: its classes used the outcome week's size
    and replica count.
- **Per-instance shrinkage trial** (18:40–19:50). Learned on t=2, the trial scores 1.87% [1.33, 2.40] on t=3 and
  fails the hit and volume upper bounds. Its hindsight best on t=3 is 2.1%. Per-instance CPU tuning was stopped.
- **Model selection for the locked rule** (20:10–20:45). Classes now use issue-time features only: the issued
  Autopilot-style level × prior exposure, and prior exposure / 168.
  - Library: Autopilot-style plus four near-Autopilot variants.
  - Caps were chosen in 5-fold, family-grouped cross-validation inside t=2 (2,630 families).
  - Locked: hit cap +0.5 pt, volume cap 1.05×, own-report prior strength n0 = 2, 13 classes
    (`frozen/freezecand.json`, SHA-256 9f50101d…).
  - Exploratory t=3 result: −0.07% [−1.29, +0.84]; its volume upper bound fails.
- **Conclusion and reframe** (21:00). With issue-time information, no shared or per-instance rule we tried beats
  Autopilot-style by more than about 0–2% inside the harm bounds. The hindsight headroom is 11.5–13.8%. The 10%
  primary test is kept and will be reported whatever it shows. Memory is deferred, and all cell-a CPU tuning has
  stopped.
- **Locked rule implemented** as the replay method E-class (commit 5fb8013; review fixes 169a517). A full cell-a
  replay with E-class started at 20:08 UTC as an acceptance check against the analysis reference
  (`.state/analysis/apfamily/acceptcheck.py`).

- **Cell-a acceptance passed** (replay `results/cpu/dev-eclass-a3`, finished 2026-12-10 01:10 UTC; checks in
  `results/cpu/dev-eclass-a3-acceptance/`). The replay's E-class decisions match the analysis reference for all 2,402
  reference jobs at t=3, with no mismatches. The replay also scores 69 jobs outside the reference cohort. The amended
  evaluation reproduces the exploratory result: E-class vs Autopilot-style reduction −0.07% (95% interval
  [−1.27, +0.88]). The 10% point criterion is unmet. Harm upper bounds: frequency 0.0011 (limit 0.01), changes
  0.0062 (limit 1), volume +0.0000016 (limit 0, so it fails). Reserved CPU-unit-hours 57,842 vs 57,800, shortfall
  volume 61.1 vs 66.1. On cell a the locked rule is practically Autopilot-style.

- **Where the hindsight headroom goes** (2026-12-11; plan and review with Codex; scripts and outputs in
  `.state/analysis/gapdecomp/`, inputs and outputs listed in `MANIFEST.sha256`, SHA-256 1abd56c1…). The same 2,402
  day-28 jobs, pooled point budgets (hits +1 pt of observed instance-hours, volume 1.10× Autopilot-style), savings
  against Autopilot-style's total reservation. Each hindsight figure is a feasible allocation followed by the
  Lagrangian upper bound on what any allocation from that menu can reach.

  | Arm | Saving |
  |---|---|
  | Hindsight, shared levels plus the saved per-instance options | 13.70% (bound 13.89%) |
  | Hindsight, shared levels only | 11.21% (bound 11.49%) |
  | Hindsight, the locked rule's five choices | 6.65% (bound 6.67%) |
  | Locked rule E-class, chosen at issue time | −0.07% (hits +0.04 pt, volume 0.92×) |

  These reproduce the earlier 11.5% and 13.8% within their bounds. Of the 13.77-point gap, 2.48 points come from
  adding the per-instance options, 4.57 from narrowing the shared menu to five choices, and 6.72 from choosing
  before the week with this rule. The last figure is the gap for the locked rule, not for every possible learner.
  - **Main reading:** even with hindsight, the five-choice menu cannot reach the 10% target on cell a.
  - **Concentration:** the 20 largest contributors carry 1.31, 3.07 and 4.02 of those points. One job
    (198698799717, its own family) gives 1.38 of the menu step. Re-solving both menus without it gives shared
    10.19% and five-choice 6.50% (bounds 10.21% and 6.52%), so the menu step becomes 3.69 points.
    Family-grouped bootstrap with choices held fixed, 95%: [1.36, 3.74], [2.02, 8.19] and [5.49, 8.22] points.
  - **Carrying last week's choice forward:** each job's best week-2 choice (solved on the 2,771 jobs known at
    day 21) was applied unchanged in week 3. Week-2 inputs are close-time: all 2,771 exported close-time records
    equal their matured records. Shared menu: 4.72% saving, but hits +3.10 pt and volume 1.87×. Five-choice menu:
    4.75%, +1.99 pt and 1.35×. Both break the budgets. Shifting every carried choice up by a fixed number of
    margin steps, a sensitivity chosen on day-28 outcomes, first fits the budgets at +14 steps, at −6.24%
    (volume decides). The tested carry rules are not a route to 10% on cell a.
  - Hourly hindsight was not computed; the exported histograms support it if the paper makes a claim about how
    often requests should change.

## Cell b transfer, CPU (2026-12-12)

The locked E-class rule ran on cell b once, unchanged, through the published extraction audit
(`results/cpu/extraction-audit-b`), the transfer replay (`results/cpu/dev-transfer-b`) and the amended evaluator
(`amended-b`, exit 0). This result is recorded before any tuning that uses cell b.

| Cell b, 1,515 matured jobs at day 28 | Value |
|---|---|
| E-class vs Autopilot-style, reservation reduction | +0.40%, 95% interval +0.19% to +0.69% |
| Shortfall frequency difference (upper bound, limit 1 pt) | +0.10 pt (+0.17 pt) |
| Excess volume vs 1.10 × Autopilot-style (upper bound, limit 0) | below the limit (upper bound negative) |
| Extra resizes per job (upper bound, limit 1) | 0.0007 (0.0066) |
| Harm gates | passed |
| Primary criterion (at least 10%) | not met |
| Leave the largest job out | +0.47% |
| E (the grid selector, not E-class) vs the original requests (descriptive) | 39.6% less reservation, 95% interval 32.5% to 48.9% |
| E (the grid selector, not E-class) vs VPA-style (descriptive) | −16.8%, 95% interval −24.8% to −9.9% |

The rule transferred as cell a predicted: harm-safe and indistinguishable in practice from Autopilot-style (cell a:
−0.07%, interval −1.29% to +0.84%), far below the 10% target. The replay report's descriptive rows
above are for E, the grid selector; for the locked rule E-class see the next section.

## Request contrasts for the locked rule (2026-12-13)

The replay reports' descriptive "vs Request" and "vs VPA-style" rows (stats.report, `industry`) use method E, the
twelve-schedule grid selector, not the locked E-class. Earlier summaries quoted them as the saving of the locked
rule (cell a "about 22%", cell b 39.6%). That was wrong. Recomputed with stats.compare unchanged on the same closed
ledgers (amended_eval.load, issue week 3, matured scores, 10,000 draws, seed 20261124) at code revision 8e2a760:

| Reservation reduction (95% interval) | Cell a (2,402 jobs) | Cell b (1,515 jobs) |
|---|---|---|
| E-class vs Request | 25.2% [5.3, 42.9] | 40.1% [33.5, 49.0] |
| Autopilot-style vs Request | 25.3% [5.3, 42.9] | 39.8% [33.3, 48.8] |
| E (grid selector) vs Request | 21.6% [3.3, 40.7] | 39.6% [32.5, 48.9] |
| E-class vs Autopilot-style (reproduction check) | −0.07% [−1.27, 0.88] | +0.40% [0.19, 0.69] |
| E-class vs VPA-style | −27.4% [−37.2, −20.6] | −15.9% [−22.3, −10.8] |

The E and E-class vs Autopilot-style rows reproduce the recorded results exactly. Weekly Autopilot-style
adaptation captures nearly all of the saving against Request, and E-class adds almost nothing on top. Inputs:
`results/cpu/dev-eclass-a3/ledger.ndjson` (sha256 805a9ef6e38628b7…) and `results/cpu/dev-transfer-b/ledger.ndjson`
(bbcd77f6356d6f86…). Output: `results/cpu/request-contrast-ab/request-contrast.json` (sha256 f720063f…), with the
script and log. Codex (`.state/codex/c-space.out`, item 3) asked for these two rows to be added to the amended
evaluator's descriptive section before the freeze.

## Pre-freeze amendment verification (2026-12-13)

The [pre-freeze amendment](amendment-autopilot-primary.md#pre-freeze-amendment-2026-12-13-sole-confirmatory-test)
makes E-class vs shared Autopilot-style the sole confirmatory test and moves the legacy grid controls to descriptive
rows. The amended evaluator (rule revision `2026-12-13-sole-confirmatory`) was run on the development ledgers
(10,000 draws, seed 20261124, per cell; outputs `results/cpu/amend-sole-ab/`, amended-a.json sha256 21a05899…,
amended-b.json 4fd23b9b…; ledger digests as in the Request-contrasts section above).

| Reduction (95% interval) | Cell a | Cell b |
|---|---|---|
| E-class vs Autopilot-style (primary, unchanged) | −0.073% [−1.275, 0.875] | +0.396% [0.189, 0.691] |
| E-class vs pooled-refresh (descriptive) | −2.62% [−10.46, 5.21] | +1.58% [−0.65, 4.02] |
| E-class vs matched-other (descriptive) | +4.89% [−3.78, 14.28] | −2.01% [−5.37, 1.57] |

The primary fields equal the recorded b result and the a reproduction. The Request and VPA-style rows equal the
Request-contrasts table above to float precision. The E-class comparisons with pooled-refresh and matched-other
were first computed in this run, after the amendment text was drafted and before its approval. No d–h policy
outcomes had been opened.

## Final CPU tuning round on cells a and b (2026-12-12 to 2026-12-13)

Following [the final-round plan](beating-autopilot-plan.md), reviewed by Codex at each step. Analysis files are in
`.state/analysis/gapdecomp/ceiling/`; all exports were verified against the ledgers with zero mismatches.

**Hindsight ceilings** (perfect choice, inside the frequency, volume and resize budgets; feasible saving vs
Autopilot-style):

| Choice set | Cell a | Cell b |
|---|---|---|
| Locked rule's five choices | 6.65% | 5.52% |
| Wide flat menu (p80–p99 × margins 0.70–1.60) | 10.73% | 9.72% |
| Wide menu plus selective 2/4-block daily profiles | 12.33% | 14.79% |

Profiles add 1.6 points on a and 5.1 on b, used by 134 of 2,402 and 85 of 1,515 jobs. The top 20 jobs carry about
60% (a) and 75–81% (b) of each ceiling.

**E1, the predictor** (issue-time stability rule, then one profile switch; family-grouped five-fold CV on a+b with
multipliers calibrated inside the folds, plus a forward check trained on close-time week 2): no stage cleared the
pre-declared bar (at least 2 points over E-class, positive saving vs Autopilot-style, all harm bounds per cell).

| Held out, vs Autopilot-style | Cell a | Cell b | Harm bounds |
|---|---|---|---|
| CV, flat | +0.06% | +2.17% | volume fails |
| Forward, flat | +2.10% | +1.27% | frequency fails on a; on b point harms pass but the gain over E-class is 0.87 pt, below the 2-pt bar (volume upper bound 1.19 reported, not gated) |
| With profiles | about the same | about the same | fail, with more harm |

Leakage tests passed. **Decision (pre-declared stopping rule, confirmed with Codex):** CPU tuning stops and the
locked E-class rule stays. Cell c remains the locked E-class transfer check. Memory tuning is deferred to a separate
study after the CPU freeze.

## Protocol tooling before the freeze (2026-12-05)

- The amended evaluator (`amended_eval.py`) selects the matured day-28 cohort and requires every requested cell.
- The CPU-scope freeze and confirmation (`cpu_protocol.py`) runs as a single pass or staged one cell at a time.
  The staged path equals the single pass byte for byte on the protocol fixture, except the documented
  `input_sha256` definition.
- Technical decisions taken for the staged path, to be listed at the freeze review:
  - each cell's snapshot is rehashed right after it is scored, instead of all cells at once;
  - the d–h source identity is fixed by the freeze chain and bound when the campaign opens;
  - `summary.json`'s `input_sha256` is the SHA-256 of the ordered per-cell row digests.

## Request-row harms (2026-12-14)

The Request and VPA-style sections above give only the reservation reductions. These are the harm estimates of
the same descriptive rows, read from the amended evaluator outputs of the pre-freeze amendment verification
(`results/cpu/amend-sole-ab/amended-a.json`, sha256 21a05899c104df01…, and `amended-b.json`, sha256
4fd23b9b02a4fd43…; `descriptive[]`, fields `point` and one-sided 95% `upper`; 10,000 draws, seed 20261124;
inputs and code digests as in that section). No new computation was run. All rows are descriptive, with no test.
Frequency is the difference in shortfall frequency in percentage points of observed instance-hours. Volume gap is
W_X − 1.10 W_Y in CPU-unit-hours per observed instance-hour. Resizes is the difference in resize epochs per
job-week. Upper bounds are in brackets. No row had undefined bootstrap draws.

| Row, cell | Frequency (pt) | Volume gap | Resizes | Shortfall volume X / Y (unit-h) |
|---|---|---|---|---|
| Autopilot-style vs Request, a | −16.30 [−5.92] | −1.77e-4 [−8.27e-5] | +0.579 [0.595] | 66.10 / 1,156.47 |
| Autopilot-style vs Request, b | +2.55 [3.52] | +8.84e-6 [+2.69e-5] | +0.772 [0.790] | 76.73 / 49.46 |
| E-class vs Request, a | −16.26 [−5.89] | −1.78e-4 [−8.30e-5] | +0.580 [0.596] | 61.05 / 1,156.47 |
| E-class vs Request, b | +2.65 [3.64] | +9.34e-6 [+2.76e-5] | +0.773 [0.791] | 77.99 / 49.46 |
| E-class vs VPA-style, a | −12.30 [−8.74] | −4.48e-5 [−3.07e-5] | +0.093 [0.108] | 61.05 / 332.91 |
| E-class vs VPA-style, b | −6.41 [−5.21] | −5.10e-5 [−3.74e-5] | +0.056 [0.071] | 77.99 / 187.96 |

Reading: the saving of weekly Autopilot-style adaptation against the carried-forward request comes with different
shortfall trade-offs in the two cells. On a it also lowered shortfall frequency and volume. On b it raised
shortfall frequency by 2.55 points and the volume gap is positive, with both upper bounds above zero. On both cells
it added about 0.6–0.8 resize epochs per job-week. VPA-style reserved less than E-class on both cells, with
6–12 points more shortfall frequency and higher shortfall volume.

## Autopilot-style margin sweep dropped (2026-12-14)

The [2026-12-14 pre-freeze amendment](amendment-autopilot-primary.md#pre-freeze-amendment-2026-12-14-drop-the-autopilot-style-margin-sweep)
removes the descriptive Autopilot-style margin sweep, which was never specified or implemented. The descriptive
frontier over the fixed shared operating points the replay already scores stays. No development data were used for
this change and no new results were computed. The approved amendment digest changed from 112bfa17… to 1d86a151…
(`memory/decisions.md`).

## To be appended before the freeze

- The cell-c transfer result for the locked rule, and any revision the b–c results prompt (see [the final round](beating-autopilot-plan.md)).
- The regenerated d–h planning funnels.
- The formal cell-a pilot.
- Any further change to the rule, the comparators, the test order or the evaluator.
