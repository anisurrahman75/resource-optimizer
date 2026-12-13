# Research status

The [paper draft](../paper/draft.md) motivates the one-report CPU comparison. The custom collector and retrospective analyzer exist. The analyzer groups container samples by immediate controller and summarizes pod RX/TX deltas; the six-hour evidence refresh can screen requests. The predictor for weekly and monthly reports, stable workload-level feature table, report archive and error-feedback comparison remain to be implemented. Historical deployment notes are not a live health check.

**Next executable tasks** (2026-12-13; the live list is `.state/TODO.md`, results in the [development record](../research/design/development-record.md)):

Done: cell-a acceptance of the locked shared CPU rule E-class; the hindsight-gap decomposition; the cell-b transfer
check (E-class vs Autopilot-style +0.40%, interval +0.19% to +0.69%, harm gates passed, 10% not met); the
[final CPU tuning round](../research/design/beating-autopilot-plan.md), which closed with no candidate passing, so
E-class stays locked.

1. Cell c transfer check of the locked E-class rule: `research@c-prep` (funnel, then the cohort review, then the
   whole-chain disk budget before the usage download), then `c-audit` and the amended evaluation. Append the result
   to the development record.
2. Regenerate the d–h planning funnels (events only), one cell at a time within the disk limits.
3. Restore cell a's usage (`.state/jobs/restore-a-usage.env`, about 17 h; see `.state/rotated/a-usage.md`), then run
   the formal cell-a pilot.
4. Hold the freeze review with the maintainer, then the staged d–h confirmation and the manuscript. Memory is
   deferred to a separate study after the CPU freeze.

The [CODEF result](../experiments/codef-cpu/results/codef-19005332/result.md) is a short worker-CPU baseline. The routing experiment is a network fixture. The [VM survey](../research/surveys/vm-and-server-datasets/review.md) preserves a possible Materna transfer experiment.
