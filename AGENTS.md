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

Keep storage lean, without waiting to be asked. Delete or compress data as soon as nothing still needs it. This includes checkpoints and interrupted copies of accepted runs, superseded outputs, test leftovers, rebuildable caches whose consumers are done, and cold results (compress with `.state/compress-cold.sh`). Before deleting, check that no job, script, document or later protocol stage still reads the data, and that it can be restored if needed. Log each deletion in `.state/deletions.log` with its size and reason. Ask Codex before removing anything a later stage might need. See [keeping storage lean](.agents/machine.md#keeping-storage-lean).

## Working with Codex

Codex is this project's research partner. Decide research questions together with Codex before acting on them:
- the paper's algorithm design;
- method and evaluation choices;
- experiment, tuning and data plans;
- what results mean and what to do next;
- how the paper frames its claims;
- any large change.

Use GPT-6.2-Sol at medium effort, and always continue the same Codex session. Verify Codex's claims against the data before accepting them.

The research is autonomous (maintainer, 2026-12-13): the agent owns finishing the R&D, the freeze, the manuscript and the publication roadmap. While Codex has quota, send it every review, design and planning task (maintainer, 2026-12-14), including the freeze, unsealing d–h, the paper's claims, the venue and large risky changes. The agent does the execution. Bring the maintainer only what needs them: machine limits, spending, author details and the submission under their name. See [working with Codex](.agents/codex.md).

## Hard rules

- Never read, tune on or report sealed cells d–h before the freeze. The maintainer delegated the freeze to the agent
  on 2026-12-13. Run it only after a freeze review (by Codex when it has quota), with the frozen configuration
  committed with its digest before any d–h result is read. Run the confirmation once.
- Never change experiment code that a pinned job's checkpoint depends on. Promote only through `.state/jobs/promote.sh`.
- Never edit the protected extraction and provenance code: `usage_provenance.py`, `fetch_usage.sh`, `verify_provenance`, `fetch.sh`, `droplist.sh`, `sql/duckdb/*`, `protocol.py`, `local_rows.py`, `spool.py`, `trace.py`, `resources.py`.
- Never delete data that is still needed before its replacement, receipt or archive is verified. Delete unneeded data promptly (see Machine limits).
- Record every result with its input checksum, parameters and code revision. Never state a claim or citation that cannot be traced to a source.
- Make every long step restart-proof: idempotent, written atomically, and never taking partial output as complete. A refused check exits 3 and does not retry.
- Rehearse on a small slice of real data before any full run.
- Keep credentials, addresses, emails and other personal details out of tracked files. Commit with `git commit -s` and no AI-attribution lines.
