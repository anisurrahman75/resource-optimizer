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

## Review guidelines

Discuss algorithm design and large changes with Codex before building them, and get every step reviewed by Codex before it runs. Use GPT-6.2-Sol at medium effort and always the same Codex session. See [working with Codex](.agents/codex.md). Reviews are read-only and cite `file:line`. When there is nothing to report, say "no findings".

Treat these as P0:
- Anything that reads, tunes on or reports sealed cells d–h before the freeze, or that runs the freeze without the user.
- A change to experiment code that a pinned job's checkpoint depends on, or a promotion that bypasses `.state/jobs/promote.sh`.
- Edits to the protected extraction and provenance code: `usage_provenance.py`, `fetch_usage.sh`, `verify_provenance`, `fetch.sh`, `droplist.sh`, `sql/duckdb/*`, `protocol.py`, `local_rows.py`, `spool.py`, `trace.py`, `resources.py`.
- Deleting data before its replacement, receipt or archive is verified.
- Work that can break the [machine limits](.agents/machine.md) or that skips `.agents/check-limits.sh`.
- Results without their input checksum, parameters and code revision, or claims and citations that cannot be traced to a source.

Treat these as P1:
- A step that is not restart-proof: not idempotent, written non-atomically, or taking partial output as complete.
- Wrong exit codes: a refused check that exits 0, or a failure that should stop with exit 3 but retries forever.
- Swallowed errors (`|| true`, unchecked pipelines) and silent fallbacks.
- A new gate or check without a test, or a full run without a small real-data rehearsal first.
- Credentials, addresses, emails or other personal details in tracked files.
- Commits without `git commit -s`, or with AI-attribution lines.

