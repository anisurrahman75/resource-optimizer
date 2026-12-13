# How Much CPU Can One Weekly Report Save? A Trace Replay of Rightsizing in Borg

Markdown summary of the LaTeX manuscript in [manuscript/](manuscript/main.tex). Scope is CPU only; memory is a
separately registered follow-up study ([publication roadmap](../research/design/publication-roadmap.md#decisions)).
The confirmatory test order, comparators, margins and harm bounds follow the
[amendment](../research/design/amendment-autopilot-primary.md). Every development number comes from the
[development record](../research/design/development-record.md).

## Abstract

Many operators review CPU requests once a week. We measure what that weekly update is worth in a paired replay of
the public 2019 Borg trace. Each method issues one CPU request per job for the next week, scored on reserved
CPU-unit-hours, shortfall frequency, shortfall volume and request changes. Against carrying each job's original
request forward (Request), weekly Autopilot-style updates reserved 25% (cell a) and 40% (cell b) less CPU in development.
Against a weekly adaptation of Autopilot's moving-window recommender (Autopilot-style), our locked rule E-class
differed by −0.07% and +0.40%: in practice, no difference. In hindsight, a wider menu with selective daily profiles
could have saved 12–15% within the harm bounds, but an issue-time predictor failed to recover it. The confirmatory
test, frozen before five sealed cells are opened, asks whether E-class saves at least 10% against Autopilot-style
within three harm bounds. **Result: TODO (pending confirmation).**

## Comparators and method

- **Request.** The initial request carried forward for the week. Descriptive baseline, not a test.
- **Autopilot-style.** Adaptation of the serving moving-window p95 rule of Rządca et al. (EuroSys 2020): pooled
  five-minute means weighted by exposure, load and 12-hour decay, the largest of twelve estimates in the final hour,
  ×1.15, rounded up to 0.0001 units, held one week. The paper lists the deviations from production Autopilot.
- **E-class (locked rule).** Five flat levels (Autopilot-style and four near variants). A class from two issue-time
  features (size proxy, mean observed instances; 13 classes) nominates one; at k = 1 the job's last report is shrunk
  toward the class prior with n0 = 2, and the nominee is issued only if it reserves less, adds at most 0.5 pt of
  shortfall hits and keeps volume within 1.05× Autopilot-style. Otherwise Autopilot-style. Locked on cell a
  (`experiments/one-report-google2019/frozen/freezecand.json`) before cells b and c were opened.
- **P, pooled-refresh, matched-other.** The original twelve-schedule fixed fleet rule and its two freshness controls,
  descriptive since the 2026-12-13 pre-freeze amendment (they choose among twelve grid schedules, E-class among five).
- **Descriptive references.** VPA-style, static p95/p99, the four library variants.

## Confirmatory design

Cells d–h, issue at day 21 with one closed report (k = 1), scored days 21–28 on matured outcomes. Equal-cell ratio of
reserved CPU-unit-hours; 10,000 paired bootstrap draws, seed 20261124. Sole confirmatory test:

1. E-class vs Autopilot-style (primary): point reduction ≥ 10%, lower 95% endpoint > 0, and one-sided 95% upper
   bounds of excess shortfall frequency ≤ 1 pt, V_E − 1.10 V_AP ≤ 0, excess resize epochs ≤ 1 per job-week.

Descriptive rows on the same cohort, no test: E-class vs Request, pooled-refresh, matched-other and VPA-style; Autopilot-style vs
Request; grid E vs P (legacy report).

Per-instance Autopilot-style and memory are `not_applicable`. Reported regardless: the disposition of the 10% target; E-class and Autopilot-style against
Request; the frontier with an Autopilot-style margin sweep; the 20 largest jobs; family-cluster bootstrap;
leave-largest-job. Planning power: with a five-point standard error a true 10% saving passes the capacity criteria
about half the time, a true 14.2% about 80%.

## Development evidence (cells a and b; not confirmatory)

| | Cell a | Cell b |
|---|---|---|
| Autopilot-style vs Request | 25.3% [5.3, 42.9] | 39.8% [33.3, 48.8] |
| E-class vs Request | 25.2% [5.3, 42.9] | 40.1% [33.5, 49.0] |
| E-class vs Autopilot-style | −0.07% [−1.27, +0.88], volume bound fails | +0.40% [+0.19, +0.69], harm gates pass |
| Hindsight: E-class's five choices | 6.65% | 5.52% |
| Hindsight: wide flat menu | 10.73% | 9.72% |
| Hindsight: wide menu + selective profiles | 12.33% | 14.79% |
| E1 predictor, forward, flat | +2.10% (frequency fails) | +1.27% (volume fails) |

Hindsight figures are opportunity analysis, not achieved results. The 20 largest jobs carry about 60% (a) and
75–81% (b) of each ceiling. Cell c's transfer check: **TODO (pending)**.

## Open items

- Confirmatory tables (decisions, descriptive comparisons, per-cell totals, frontier, concentration): TODO.
- Cell c transfer result; VPA-style harms: TODO.
- Refresh the eligibility table after the d–h funnels are regenerated; update `figures/cells.py` to E-class vs
  Autopilot-style with the 10% line.
- Generative AI Usage section (after the bibliography): to be written by the authors.
