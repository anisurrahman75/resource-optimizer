# Working on this research

1. Read the [paper algorithm plan](research/design/paper-algorithm-plan.md) for the method, evidence gates and comparisons.
2. Read the [manuscript draft](paper/draft.md) for the motivation and research question.
3. Read the [research status](memory/status.md) for the next executable task.

The [weekly prediction design](research/design/weekly-prediction-algorithm.md) is forecaster background only.

Consult the [accepted decisions](memory/decisions.md) and the relevant experiment README before editing. Run `make help` from this directory. Verify live state against the named lab context or release manifest.

Project workflows live under skills/ (also reachable as .agents/skills and .claude/skills). Choose onboard-dataset for new traces, run-backtest for a held-out comparison, and prepare-manuscript for drafting. Record selected results under the owning experiment with the input checksum, parameters and code revision or source digest. Update memory/status.md when the next executable task changes. Keep machine credentials and runtime outputs in .state/.

Find surveys, prior work and historical proposals in the [research index](research/README.md). Keep source notes with their review and link new investigations from the index. The six-hour evidence refresh, weekly and monthly operator reports and Paper Orchestra manuscript serve different purposes.

## Machine limits

Before any heavy work (replays, DuckDB builds, downloads, copies, starting jobs) run `.agents/check-limits.sh`. Start only if it exits 0, and only if the work will keep the machine within its limits while it runs. The limits and the machine spec live in `.agents/hosts/<hostname -s>.env`, and their meaning in [machine limits](.agents/machine.md). Never edit a limit without the user's say-so. If a check fails, free space or memory or ask the user. Do not work around the check.
