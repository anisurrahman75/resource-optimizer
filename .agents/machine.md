# Machine limits

Each machine that runs this research has one file in `hosts/`, named after its short hostname
(`hostname -s`). For example, `hosts/sabnaj.env` covers the R&D VM. The file records the machine's
spec and the safety limits. It is the only place these numbers live. Agents, `check-limits.sh` and
`.state/research-guard.sh` all read it.

## Before starting work

Run `.agents/check-limits.sh` before anything that writes large files, uses a lot of memory or starts
a job. Examples are replays, DuckDB builds, downloads, copies and `systemctl --user start`. Exit 0
means the machine is within limits. Exit 3 means it is over a limit or has no limits file: do not
start the work.

Also estimate what the work itself will use. It must not take the machine below a limit while it
runs. Use a small real-data rehearsal to measure this.

## What each limit means

| Setting | Meaning |
|---|---|
| `DATA_MIN_FREE_GB` | Free space to keep on `/data`. Outputs, checkpoints and SQLite temp files go there. |
| `DATA_MAX_USED_GB` | Most the research may occupy on `/data`. The user decides changes. |
| `DATA_EMERGENCY_FREE_GB` | `research-guard` stops every research job below this. |
| `ROOT_MAX_USED_PCT` | The root disk is shared with other accounts. Never push it past this. |
| `MEM_MIN_AVAILABLE_GB` | Memory to keep free, both machine-wide and under our own ceiling. |
| `SLICE_MEMORY_MAX_GB` | Hard memory ceiling for everything we run. A job's `MemoryMax` above it has no effect. |
| `JOB_MEMORY_MAX_GB` | Memory limit of each `research@` job. Design work to fit under it. |

## Enforcement

Instructions alone do not enforce limits, so four layers back them up:

1. Claude Code runs `check-limits.sh hook` before each shell command (`.claude/settings.json`). While a
   limit is breached, it blocks commands that start work. Inspection and cleanup still run:
   `df`, `du`, `ls`, `rm`, `mv`, `git` and `systemctl --user stop`. A command containing
   `LIMITS_OVERRIDE=1` passes and is logged to `.state/limits-override.log`. Use that only for a
   command that frees disk or memory.
2. Each job's `PRECHECK` and disk gates refuse to start the job.
3. systemd caps memory while jobs run.
4. `research-guard` stops jobs when `/data` drops below `DATA_EMERGENCY_FREE_GB`.

## Keeping storage lean

Free space as soon as data stops being needed. Don't wait for a disk gate to refuse.

- **Delete once a run is accepted:** its checkpoint (`.state/checkpoints/NAME.db`), interrupted or crashed
  copies of its output, and test or rehearsal leftovers.
- **Compress cold results** that tools no longer read routinely, such as journals and diagnostics. Use
  `.state/compress-cold.sh FILE...`. It records the original SHA-256 in `.state/cold-files.sha256`, verifies the
  `.zst` before removing the original, and `zstd -d FILE.zst` restores it exactly. Run results compress about 80:1.
- **Retire rebuildable caches** once their consumers are done. A cell's SQLite reader spool, for example, can be
  rebuilt from its audited snapshot.
- **Rotate a cell's heavy inputs out before the next cell needs the space.** Its usage download and snapshot can
  be downloaded again from the public bucket and re-verified against the recorded provenance. Before rotating,
  confirm with the protocol and with Codex which later stage needs them, and plan the restore.
- **Work on one cell at a time.** Download only the usage a cell's candidates need.
- **Log every deletion and compression** in `.state/deletions.log` with its size and reason. Before deleting,
  check that no job, script or document still reads the path.

## A new machine

Copy `hosts/example.env` to `hosts/$(hostname -s).env` and fill it in from real measurements. The
commands are listed in the template. Until the file exists, `check-limits.sh` refuses, and the hook
blocks heavy commands. Keep addresses, ports and credentials out of these files.
