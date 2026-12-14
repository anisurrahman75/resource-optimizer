# Accepted decisions
- Keep each executable beside its own implementation. The root Makefile exposes the supported commands.
- Compare observation windows against the same future demand and retain missing measurements as unknown.
- Report released capacity, modeled costs and observed billing outcomes separately. Local zones and application bytes provide a routing calibration.
- Keep citation keys shared between paper/references.bib and research/literature/. Store dataset release metadata in Git and large payloads on persistent storage.

## Paper scope

The research contribution is a workload-level predictor using pod traffic, CPU and memory history. The intervention is parallel weekly and calendar-month operator-reviewed schedules of CPU and memory requests. Operators can enable either cadence or both with the same collector. Choose the 7-, 10- or 30-day lookback independently. Freeze each report at its cutoff, evaluate both on overlapping workload-hours, and track realized cost once for the actions actually taken. Treat replica scaling as context or a related baseline, node placement as downstream cost analysis, and VM evaluation as an extension. The [manuscript](../paper/draft.md) owns the evaluation design.

## Single paper (2026-11-24)

Publish one paper. The method, data splits, metrics and decision thresholds are fixed in the [paper algorithm plan](../research/design/paper-algorithm-plan.md). The plan was converged over several review rounds.

**Question.** For a CPU request schedule issued weekly, can a workload-specific update after one closed report beat a pooled request policy? "Beat" means fewer reserved CPU-unit-hours within predeclared non-inferiority margins for shortfall frequency, shortfall volume and changes.

**Main method.** E is a shrinkage selector over a 12-policy (τ, K) grid. It is compared with the pooled policy P, a direct quantile tracker Q, E with fixed K, an Autopilot-style recommender, Hedge, a hindsight-fixed reference and external baselines.

**Data.** Google ClusterData2019, with one pilot, two development and five confirmatory cells. Confirmatory results are at k = 0 and 1. The project's own collector supplies monthly cadence, larger k and the traffic test.

**Ruled out as claims.** Accuracy-vs-cost feedback, because it is equivalent to pinball loss. A regret bound. CPU-per-request drift, because Humas is prior art.

**Out of scope.** Joint request planning, routing measurement, the LLM-agent benchmark, the dataset and a survey. Evidence: [novelty report](../research/reports/Kubernetes%20rightsizing%20paper%20novelty.md), [planner design](../research/reports/Publishable%20joint%20request%20planner%20design.md), [alternative angles](../research/reports/Alternative%20publishable%20paper%20angles.md).

## Weekly outcome accounting (2026-11-26)

Use matured outcomes for the primary replay. A valid 300-second measurement crossing a weekly cutoff contributes its duration on each side to that week's issued schedule. Report close-time-only scores and the excluded duration alongside the primary. All decision inputs and feedback remain frozen at cutoff. See [closed-report scoring](../research/design/paper-algorithm-plan.md#5-closed-report-scoring).

## Cell-a conclusion and reframe (2026-12-05, draft until the freeze review)

On the complete cell-a CPU cohort, no rule using issue-time information beat the weekly Autopilot-style adaptation by more than about 0–2% inside the harm bounds. The shared freeze candidate saved −0.07% at day 28, against hindsight headroom of 11.5% (shared) and 13.8% (per-instance). The paper moves to the Middleware 2027 Experimentation and Deployment track, with the working title *How Much CPU Can One Weekly Report Save? A Trace Replay of Rightsizing in Borg*. The 10% primary test against Autopilot-style is kept and reported whatever the result. The Borg-request comparison is descriptive. Memory is deferred from the confirmatory sequence. Details: [amendment](../research/design/amendment-autopilot-primary.md).

## Event re-acquisition with the staged downloader (2026-12-07)

The maintainer adopted the reviewed staged downloader `data/google-clusterdata-2019/v3/fetch.sh.next` for rebuilding the deleted instance events of cells b and c and for regenerating the d–h planning events. It runs under its own name; `fetch.sh` stays unchanged, so cell a's funnel binding, usage receipts and audit stay valid. Plain `fetch.sh` cannot do this: under the v3 droplist it re-selects the recovered rows (double counting) and re-appends manifest rows. Its SHA-256 at adoption is `fafb218aed8df84f1ee21086fe01b9fd5508d4b9e12a8f124cf164c6b3f9f68a`, recorded with each cell's acquisition record. If a rebuilt cell's event files differ in bytes from its saved funnel binding, the old funnel is archived and the funnel regenerated into a fresh directory; a binding is never edited.

## Final CPU tuning round closed (2026-12-13)

The maintainer asked for every legitimate effort to beat the rival recommenders before the freeze. Agreed with Codex:
measure hindsight ceilings first, then try one bounded issue-time predictor chosen on cells a and b, locked before
cell c. The wider menu with selective daily profiles reaches 12.33% (a) and 14.79% (b) in hindsight, but the E1
predictor did not clear the predeclared advancement rule in any stage (corrected 2026-12-14: on b's forward check it missed the 2-point bar, not a harm bound). The pre-declared stopping rule keeps the locked E-class rule;
cell c stays its transfer check; the 10% confirmatory target is unchanged. The paper reports the saving against the
original requests, the near-zero difference from Autopilot-style, and the hindsight ceilings as opportunities. Memory
tuning is deferred to a separate study after the CPU freeze. Evidence: [development record](../research/design/development-record.md#final-cpu-tuning-round-on-cells-a-and-b-2026-12-12-to-2026-12-13).

## Autonomy, CPU-only scope and publication route (2026-12-13)

The maintainer made the research autonomous, including the freeze, the manuscript and publication. Codex reviews
critical moments when it has quota. Agreed with Codex: no further tuning round before the freeze (E1's stopping rule
stands). The paper is CPU-only, and memory becomes a separately registered follow-up with d–h memory outcomes sealed
until it freezes. The story leads with the saving of a weekly update over the original requests, then the small gain
over weekly Autopilot-style; the 10% test against Autopilot-style stays primary. Route: an arXiv cs.DC preprint, then
ACM Middleware 2027 (Experimentation and Deployment, Summer cycle), with SoCC 2027 as the fallback. The freeze envelope
is committed on a separate evidence branch, so the confirmation runs at the frozen code commit. Evidence and dates:
[publication roadmap](../research/design/publication-roadmap.md).

## Sole confirmatory test; amendment approved under delegated authority (2026-12-13)

On Codex's recommendation (`.state/codex/c-space.out` item 4, reviewed in `amend-sole.out`), a dated pre-freeze
amendment makes CPU E-class vs shared Autopilot-style the sole confirmatory test, with unchanged criteria. Pooled-
refresh and matched-other become descriptive, because they choose among the twelve grid schedules while E-class
chooses among five. The gated personalization claim is removed. E-class vs Request, Autopilot-style vs Request and
E-class vs VPA-style are added as descriptive rows. The a and b primaries are unchanged by the new evaluator.
The amendment is approved for the CPU freeze under the maintainer's delegated authority. Approved bytes:
`research/design/amendment-autopilot-primary.md` sha256
`112bfa17de6906035ea1b4cf38b023209e532972c5eac61c707f81ceb5bf7fa2` (superseded 2026-12-14; see below). The freeze
itself is a separate, later decision.

## Autopilot-style margin sweep dropped; amendment digest superseded (2026-12-14)

On Codex's decision (`.state/codex/review5.out`, item 4), a second dated pre-freeze amendment removes the shared
Autopilot-style margin sweep, which was never specified and has no implementation. The descriptive frontier over the
fixed shared operating points already scored (Autopilot-style, the four library rules and E-class) stays, in the
artifact. The sole confirmatory test and the descriptive rows are unchanged. Approved for the CPU freeze under
delegated authority after Codex review. Approved bytes: `research/design/amendment-autopilot-primary.md` sha256
`1d86a151b5519053753e7a313ccd50150a1eaa0b00a438b4e74bd37383cb4d73`. It supersedes
`112bfa17de6906035ea1b4cf38b023209e532972c5eac61c707f81ceb5bf7fa2` (2026-12-13), because the file gained the
2026-12-14 section. Pass the new digest to `cpu_protocol.py freeze --approved-amendment-sha256`. The paper's title
became *Weekly CPU Rightsizing in Borg: An Audited Replay Against Autopilot-Style Adaptation* in the same review,
replacing one that implied a value for the closed report that no ablation separates
([title record](../paper/title-recommendations.md)).
