# Beating Autopilot-style: the final round before the freeze

**Status.** Draft, 2026-12-12. Written after the maintainer asked for a design and to-do list to beat the rival recommenders "at any cost". It builds on Codex's tuning-round answer (`.state/codex/tuning-round.out`) and widens it to the larger levers in [tuning-before-the-freeze §4a](tuning-plan.md#4a-method-changes-that-can-save-more). It needs Codex's review before any run.

## Where we stand

| Comparison (cell a, CPU reservation) | Result |
|---|---|
| Weekly report vs the original Borg requests | about 22% less reservation |
| Locked E-class rule vs Autopilot-style | −0.07% (interval −1.29% to +0.84%) |
| Best honest tuned rules vs Autopilot-style | about 0–2%, and the better ones break the harm bounds |
| Hindsight, the locked rule's five choices | 6.67% at most |
| Hindsight, shared weekly levels | 11.5% |
| Hindsight, shared levels plus per-instance options | 13.8% |

The registered target is at least 10% less reservation than Autopilot-style, with all three harm bounds (shortfall frequency, shortfall volume, changes) no worse. Two things block it.

1. **The choice set is too small.** Even perfect foresight over the current five choices stops at 6.67%.
2. **Past usage alone does not say which choice to make.** Tuning on history features recovered under 1% held out.

More tuning of the same knobs cannot clear 10%. We need choices with a higher ceiling and information that predicts which choice to make.

## What does not change

- Tune only on development cells a–c. Cells d–h stay sealed until the freeze record is written.
- Autopilot-style stays a faithful reimplementation of the published moving-window recommender. It is never weakened.
- The harm bounds stay as registered. Any loosening is declared before the freeze, and the extra harm is reported.
- Each candidate is scored by the same scorer and gates as E-class.
- Every configuration tried is logged in the development record, including failures.
- The final sealed run is reported as observed.

## The approach: ceiling first, then prediction

Every lever has a **hindsight ceiling**: the saving with perfect knowledge of the outcome week, inside the pooled budgets (Σ(H−H_AP) ≤ 0.01ΣN, ΣV ≤ 1.10ΣV_AP). The solver in `.state/analysis/gapdecomp/pooled_refined.py` computes this ceiling for any choice set, with a dual upper bound. A lever whose ceiling is below about 12% cannot reach 10% once prediction error is added, so it is dropped before any predictor is built.

### Phase 0: ceiling scan on cell a

This uses the verified cell-a export (`.state/analysis/gapdecomp/export`, 1.2 GiB of hour-by-instance usage for every scored job-week). It needs no reader and no new extraction, so it can run now with one worker beside cell b's replay.

| Choice set | What one weekly report would say | Ceiling |
|---|---|---|
| S0, current | one of five flat levels | 6.67% (known) |
| S1, wider flat menu | one flat level from a grid of quantiles (p80–p99) × margins (0.90–1.25) | to measure |
| S2, daily profile | a level per hour of day (K = 2, 4, 24 blocks), from the same quantile family | to measure |
| S3, per-instance | the shared level, or each instance's own level | 13.8% (known) |
| S1 × S2 | wider menu with a daily profile | to measure |

Output: the ceiling and the dual bound per choice set, plus how much of each ceiling sits in the top 20 jobs (concentration hurts generalization). Choice sets whose ceiling is at least 12% go to phase 1.

The profile sets must be scored with the replay's own hourly accounting (reservation, hits and volume per instance-hour, one change per changed block). The scan checks itself by reproducing the known 6.67% and 11.5% figures before reporting anything new.

### Phase 1: predictors, chosen on cell a

Each predictor makes its choice from information available at issue time only. Choices are made with family-grouped cross-validation on cell a (2,630 families, 5 folds). Budget multipliers (λ, μ) are calibrated on the training folds.

| Variant | Idea | Why it may work |
|---|---|---|
| E1 (Codex) | wider flat menu plus a margin set by how stable and complete the job's history is, optionally the vertical-scaling setting | simple; uses the one metadata field the replay already records at issue time |
| E2 | learned quantile forecaster: gradient-boosted quantile regression predicts the outcome week's level from history quantiles, trend, burstiness, completeness, instance count, job age, priority, scheduling class and vertical scaling; the level is calibrated to the budgets | a model can combine weak signals that single rules miss; Autopilot's paper also describes an ML recommender beside its moving-window ones (check its reported comparison before citing it) |
| E3 | daily profile: E1 or E2 applied per hour-of-day block | only if S2's ceiling clears 12%; off-peak hours are where flat levels waste the most |

The issue-time metadata comes from cell a's reader (kept through the freeze) and is joined to the export by (cell, id, issue). No outcome-week field may enter a feature. A leakage test re-derives every feature from data before the issue time and fails on any mismatch.

### Phase 2: add cell b

After cell b's amended evaluation:

1. Preserve E-class's cell-b result as the transfer result. It is recorded before any tuning that uses cell b.
2. Export cell b's issue-time features and hour-by-instance usage from cell b's reader, using the cell-a exporter adapted to cell b's cache key. Verify it the same way.
3. Retire cell b's reader only after the export verifies.
4. Re-choose among the variants on a + b with family-grouped cross-validation.

### Phase 3: lock, then check once on cell c

Lock the chosen rule (configuration and code digest) in the development record **before** anyone reads cell c's outcomes. Run it once on cell c alongside E-class. The rule replaces E-class only if, on cell c:

- it is at least 2 percentage points better than E-class (Codex's switching threshold);
- it saves more than zero versus Autopilot-style;
- all three harm bounds pass.

Otherwise E-class stays. The paper then reports the transfer results, the failed tuning check and the hindsight gap. There is no second round on cell c.

### Memory track (ceilings only)

Codex advised leaving memory tuning out of this round. Memory may still have more headroom than CPU, because requests often far exceed use. So phase 0 also measures memory's hindsight ceiling on cell a (peak, and peak without page cache), where the extension's paired data allows it. No memory predictor is built until the CPU round is decided.

## Cost and machine use

- **Phase 0:** a few hours, one worker, under 8 GiB, no new disk beyond small result files.
- **Phase 1:** about 2–4 days of work. The models are small (thousands of families), so the cost is in scoring, run one job-week at a time with one or two workers.
- **Phase 2:** the export of cell b needs its reader (kept on the loop disk) and about 1 GiB on /data.
- **Phase 3:** cell c's replay plus scoring for the locked variant.

The disk plan for cell c is unchanged.

## What we report if it still fails

The full development record: the ceilings per choice set, each predictor's held-out recovery, the locked rule's cell-c check, and the sealed d–h result of whichever rule is frozen. The paper still stands on the 22% saving against the original requests, the measured hindsight gap (how much is possible versus how much is predictable), and the faithful Autopilot-style comparison.
