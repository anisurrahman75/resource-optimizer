# Weekly CPU Rightsizing in Borg: An Audited Replay Against Autopilot-Style Adaptation

Markdown summary of the LaTeX manuscript in [manuscript/](manuscript/main.tex). Scope is CPU only; memory is a
separately registered follow-up study ([publication roadmap](../research/design/publication-roadmap.md#decisions)).
The confirmatory test, comparators, margins and harm bounds follow the
[amendment](../research/design/amendment-autopilot-primary.md), including its 2026-12-13 sole-confirmatory section.
Every development number comes from the [development record](../research/design/development-record.md) or the
analysis outputs it names. The 2026-12-14 revision applies Codex's manuscript review (`.state/codex/ms-review.out`).

## Question

If a weekly baseline recommender is already available, what does a rule that also reads one closed job report gain
over it? The paper measures the locked rule against the baseline; the report's separate contribution would need an
ablation, which was not run.

## Abstract

We evaluate week-ahead CPU rightsizing in an audited replay of the public 2019 Borg trace. Each method issues one
CPU request per job for the next week, and we score reserved CPU-unit-hours, shortfall frequency, shortfall volume
and resizes on the same paired job-weeks. On two development cells, weekly Autopilot-style adaptation reserved
25.3% and 39.8% less than carrying forward the initial request, with different shortfall trade-offs: shortfall
frequency fell by 16.3 percentage points on one cell and rose by 2.55 points on the other. The locked E-class
rule, which also reads one closed job report, saved −0.073% and +0.396% relative to weekly Autopilot-style, far
below our 10% target; no equivalence test was run. On five held-out cells, the frozen test yields **TODO (effect, interval
and harm disposition; pending confirmation)**. A development-only hindsight analysis finds feasible allocations
that save 12.33% and 14.79% in a wider menu with selective daily profiles, under pooled point constraints, but a
tested issue-time selector did not clear its predeclared advancement rule.

## Contributions

1. An audited weekly replay and exposure-accounting method for CPU rightsizing on Borg.
2. A held-out estimate of the saving of the locked E-class rule (which reads one closed job report) relative to a
   weekly Autopilot-style baseline,
   with both weekly rules' savings against the carried-forward request reported beside their harms (pending).
3. A menu-by-menu hindsight analysis that separates feasible allocations from upper bounds and shows where the
   remaining opportunity is concentrated.

## Comparators and method

- **Request.** The initial request carried forward for the week. A counterfactual descriptive baseline, not a
  test: comparing with it changes the request-setting rule as well as whether the request is updated.
- **Autopilot-style (weekly Autopilot-style adaptation).** One serving moving-window p95 rule of Rządca et al.
  (EuroSys 2020) at a weekly cadence: pooled five-minute means weighted by exposure, load and 12-hour decay, the
  largest of twelve estimates in the final hour, ×1.15, rounded up to 0.0001 units, held one week. Not a
  reproduction of production Autopilot; the paper lists the deviations.
- **E-class (locked rule).** Five flat levels (Autopilot-style and four near variants). A class from two issue-time
  features (size proxy, mean observed instances; 13 classes) nominates one. At k = 1 the job's last report is shrunk
  toward the class prior with n0 = 2, and the nominee is issued only if the shrunken combination reserves less, adds
  at most 0.5 pt of shortfall hits and keeps volume within 1.05× Autopilot-style. The prior and the own report need
  not each favour the nominee. Otherwise Autopilot-style. The three priors are rates against Autopilot-style:
  reservation and volume gap per observed instance-hour of duration, hits per counted observed instance-hour. The
  library, class edges and n0 = 2 were fixed; five-fold family-grouped CV on cell a's week-2 reports selected the
  caps; the class table was then refit on all week-2 training data (`.state/analysis/apfamily/freezecand.py`) and
  locked (`experiments/one-report-google2019/frozen/freezecand.json`, `run.py` `class_choice`) before cells b and c
  were opened.
- **Legacy grid controls (descriptive).** Grid E, the fixed pooled rule P, pooled-refresh and matched-other choose
  among twelve grid schedules, E-class among five, so they cannot isolate the value of E-class's own report.
- **Descriptive references.** VPA-style, static p95/p99, the four library variants.

## Confirmatory design

Cells d–h, issue at day 21 with one closed report (k = 1), scored days 21–28 on matured outcomes. Equal-cell ratio of
reserved CPU-unit-hours; 10,000 paired bootstrap draws, seed 20261124. The freeze will be committed and hashed before
d–h are opened.

- **Sole confirmatory test: E-class vs Autopilot-style.** Point reduction ≥ 10%, lower 95% endpoint > 0, and
  one-sided 95% upper bounds of excess shortfall frequency ≤ 1 pt, W_E − 1.10 W_AP ≤ 0, excess resize epochs ≤ 1
  per job-week. Intersection–union within the contrast; no across-contrast error control is needed.
- **Descriptive rows, same cohort, no test:** E-class vs Request, Autopilot-style vs Request, E-class vs VPA-style,
  E-class vs pooled-refresh, E-class vs matched-other.
- **Legacy:** grid E vs P from the legacy replay report, a separate descriptive result, reported in the artifact.
- **Frontier:** descriptive, over the fixed shared rules the replay scores (Autopilot-style, the four library rules
  and E-class), reported in the artifact. The Autopilot-style margin sweep was dropped before the freeze
  ([2026-12-14 amendment](../research/design/amendment-autopilot-primary.md#pre-freeze-amendment-2026-12-14-drop-the-autopilot-style-margin-sweep)).
- Per-instance Autopilot-style and memory are `not_applicable`.
- **Planning power:** with a five-point standard error a true 10% saving passes the capacity criteria about half
  the time, a true 14.2% about 80%. The joint pass probability will come from the separate E-class vs
  Autopilot-style precision report on the formal cell-a pilot (`cpu_protocol.py precision`); the pilot's grid E vs P
  precision report is labelled legacy.

## Development evidence (cells a and b; descriptive, not confirmatory)

| | Cell a | Cell b |
|---|---|---|
| Autopilot-style vs Request, reduction | 25.3% [5.3, 42.9] | 39.8% [33.3, 48.8] |
| … shortfall frequency (pt, upper bound) | −16.30 [−5.92] | +2.55 [3.52] |
| … volume gap W_AP − 1.10 W_Req (upper bound) | −1.77e-4 [−8.27e-5] | +8.84e-6 [+2.69e-5] |
| … extra resizes per job-week (upper bound) | +0.58 [0.60] | +0.77 [0.79] |
| E-class vs Request, reduction | 25.2% [5.3, 42.9] | 40.1% [33.5, 49.0] |
| E-class vs Autopilot-style | −0.073% [−1.275, +0.875], volume gate fails | +0.396% [+0.189, +0.691], harm gates pass |
| Hindsight, E-class's five choices (feasible / bound) | 6.65% / 6.67% | 5.52% / 5.56% |
| Hindsight, wide flat menu | 10.73% / 10.82% | 9.72% / 9.96% |
| Hindsight, wide menu + selective profiles | 12.33% / 12.56% | 14.79% / 14.95% |
| E1 forward check, flat | +2.10%; frequency +1.03 pt exceeds 1 pt | +1.27%; only 0.87 pt over E-class |

Sources: development record sections *Request contrasts*, *Pre-freeze amendment verification*, *Request-row harms
(2026-12-14)* and *Final CPU tuning round*; hindsight from the `+resize` entries of
`.state/analysis/gapdecomp/ceiling/{,b/}ceilings-wide.json`; E1 from `.state/analysis/gapdecomp/ceiling/e1-results.json`
and `E1-DESIGN.md`.

- Both E-class vs Autopilot-style estimates are far below the 10% point target. No equivalence test was run.
- Hindsight budgets are pooled point constraints (hits +1 pt, volume 1.10×, +1 resize epoch per job-week on
  average), not the confirmatory gates. Feasible is one allocation; bound is the Lagrangian dual. These are
  optimization results with hindsight access, not achieved savings.
- Top-20 jobs carry 57–61% of the feasible saving on a in every menu; on b 75% and 81% for the wider menus and about
  68% for the five-choice menu. Profiles are used by 134 of 2,402 (a) and 85 of 1,515 (b) jobs.
- The cell-a gap decomposition (13.77 points: 2.48 per-instance options, 4.57 menu narrowing, 6.72 issue-time
  choice) is a separate solve with its own menus and the hit and volume constraints only.
- E1: no variant cleared the predeclared advancement rule (in each cell, in CV and forward: ≥ 2 pt over E-class,
  > 0 vs Autopilot-style, point harms within 1 pt, 1.10× and +1 resize; bootstrap bounds reported, not gated).
  Selection used fixed tightened constraints (+0.8 pt, 1.08×, +0.8 resizes).
- E-class issue tally (TODO: bind the issue journal to the replay before citing): at day 21, E-class issued a
  different request from Autopilot-style for 338 of 2,402 jobs (a) and 552 of 1,515 (b); these carried 29% and 37%
  of Autopilot-style's reservation, and reservation increases offset part of the savings within each group
  (`.state/analysis/eclass-tally/tally-{a,b}.json`).
- Cell c's transfer check: **TODO (pending)**.

## Open items

- Confirmatory table (primary decision and harms, five descriptive rows, legacy grid E vs P) and per-cell figure:
  TODO.
- Cell c transfer result: TODO.
- Figures `.build/ladder.tex` and `.build/cells.tex` (figure build); detailed funnel, per-cell totals, frontier and
  sensitivity tables in the artifact.
- Bind the E-class tally's issue journal to the replay.
- Submission number in the subtitle; human authors' confirmation sentence in Generative AI Usage.
