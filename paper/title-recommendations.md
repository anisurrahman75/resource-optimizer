# Paper title

**Chosen title (2026-12-14, final):** Weekly CPU Rightsizing in Borg: An Audited Replay Against Autopilot-Style
Adaptation

Decided in Codex's review (`.state/codex/review5.out`, item 4). It names the comparator of the sole confirmatory
test (shared Autopilot-style) and the evaluation (an audited trace replay), and promises no report ablation. It fits
a bounded negative, inconclusive or positive held-out result.

**Previous title (2026-12-14, superseded the same day):** Weekly CPU Rightsizing in Borg: Baseline Savings and the
Value of One Closed Report. Suggested in Codex's manuscript review (`.state/codex/ms-review.out`, item 2). It was
dropped because no ablation separates the report: the E-class vs Autopilot-style contrast also changes the class
prior and the choice rule, so the paper cannot attribute a value to the closed report itself
(`.state/codex/review-ms2.out`, item 1; `.state/codex/review5.out`, item 4).

**Earlier title (2026-12-13 to 2026-12-14):** How Much CPU Can One Weekly Report Save? A Trace Replay of
Rightsizing in Borg. It replaced "History-Aware CPU and Memory Cost Optimization for Cloud Workloads" (2026-11-30)
when the paper became CPU-only. It was the working title recorded in the [cell-a reframe
decision](../memory/decisions.md).

Define reserved CPU-unit-hours once in the abstract. A billing claim would require a replay that converts
reservations to billed node-hours and applies prices.

Middleware 2027 allows an arXiv preprint during review, but the submission must use a different system name than any
version posted online. Keep "Borg" (the trace) and add no system name to the title.

## Alternatives

| Alternative | Best fit |
| --- | --- |
| Weekly CPU Rightsizing in Borg: Baseline Savings and the Value of One Closed Report | Previous title (2026-12-14); would need a report ablation |
| How Much CPU Can One Weekly Report Save? A Trace Replay of Rightsizing in Borg | Earlier title (2026-12-13) |
| Weekly Updates Save the CPU, Learning Adds Little: A Frozen Test Against Autopilot-Style Rightsizing on Borg | If the primary 10% test fails, as development predicts |
| What Is a Weekly CPU Review Worth? Request, Autopilot-Style and a Learned Rule on the Borg Trace | Any outcome; names all three comparators |
| How Much CPU Can One Weekly Report Save? Hindsight Headroom and Issue-Time Reality in Borg | If the hindsight ceilings become the main discussion |
| Your History or the Fleet's? Optimizing CPU Request Cost After One Week of Evidence | Any outcome (earlier candidate; framed around the old fleet-rule comparison) |
| Trust Your Own History? Cutting CPU Cost After Just One Week | Any outcome (earlier candidate) |

The earlier titles about pod traffic, memory, monthly schedules and the fixed fleet rule P as the main comparator
("Fleet Priors Are Hard to Beat", "Personalization or Just Fresher Data?") described designs that are no longer the
paper's primary test.
