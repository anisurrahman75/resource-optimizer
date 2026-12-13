# Paper title

**Chosen title (2026-12-13):** How Much CPU Can One Weekly Report Save? A Trace Replay of Rightsizing in Borg

It replaces "History-Aware CPU and Memory Cost Optimization for Cloud Workloads" (2026-11-30). The paper is now
CPU-only, memory is a separately registered follow-up, and the story leads with the saving of a weekly update over
the carried-forward request, then the gain over weekly Autopilot-style
([publication roadmap](../research/design/publication-roadmap.md#decisions),
[amendment](../research/design/amendment-autopilot-primary.md)). The question form fits any confirmatory outcome:
the answer can be "a lot against Request, little against Autopilot-style". It was the working title recorded in the
[cell-a reframe decision](../memory/decisions.md).

Define reserved CPU-unit-hours once in the abstract. A billing claim would require a replay that converts
reservations to billed node-hours and applies prices.

Middleware 2027 allows an arXiv preprint during review, but the submission must use a different system name than any
version posted online. Keep "Borg" (the trace) and add no system name to the title.

## Alternatives

| Alternative | Best fit |
| --- | --- |
| Weekly Updates Save the CPU, Learning Adds Little: A Frozen Test Against Autopilot-Style Rightsizing on Borg | If the primary 10% test fails, as development predicts |
| What Is a Weekly CPU Review Worth? Request, Autopilot-Style and a Learned Rule on the Borg Trace | Any outcome; names all three comparators |
| How Much CPU Can One Weekly Report Save? Hindsight Headroom and Issue-Time Reality in Borg | If the hindsight ceilings become the main discussion |
| Your History or the Fleet's? Optimizing CPU Request Cost After One Week of Evidence | Any outcome (earlier candidate; framed around the old fleet-rule comparison) |
| Trust Your Own History? Cutting CPU Cost After Just One Week | Any outcome (earlier candidate) |

The earlier titles about pod traffic, memory, monthly schedules and the fixed fleet rule P as the main comparator
("Fleet Priors Are Hard to Beat", "Personalization or Just Fresher Data?") described designs that are no longer the
paper's primary test.
