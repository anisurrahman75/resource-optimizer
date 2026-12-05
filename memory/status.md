# Research status

The [paper draft](../paper/draft.md) motivates the one-report CPU comparison. The custom collector and retrospective analyzer exist. The analyzer groups container samples by immediate controller and summarizes pod RX/TX deltas; the six-hour evidence refresh can screen requests. The predictor for weekly and monthly reports, stable workload-level feature table, report archive and error-feedback comparison remain to be implemented. Historical deployment notes are not a live health check.

**Next executable tasks** (2026-12-05; see the [amendment draft](../research/design/amendment-autopilot-primary.md), the live list is `.state/TODO.md`):

1. Finish the cell-a acceptance check of the locked shared CPU rule, E-class (`run.py`, frozen table `frozen/freezecand.json`); add a small set of frontier operating points.
2. CPU-only freeze and confirmation (`cpu_protocol.py`) is implemented for both the single pass and the staged one-cell-at-a-time path; on the fixture, the staged result equals the single pass. Next, plan storage for the remaining steps within 300 GB, then measure a full staged cell on real data.
3. Run the b–c transfer check, one cell at a time within the 300 GB budget, and append it to the [development record](../research/design/development-record.md).
4. Decompose the hindsight-versus-predictable gap, then run the matched Kubernetes replay.
5. Regenerate the d–h funnels, then hold the freeze review with the maintainer before opening d–h once. Memory is deferred.

The [CODEF result](../experiments/codef-cpu/results/codef-19005332/result.md) is a short worker-CPU baseline. The routing experiment is a network fixture. The [VM survey](../research/surveys/vm-and-server-datasets/review.md) preserves a possible Materna transfer experiment.
