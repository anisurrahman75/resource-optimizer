# Artifact appendix: weekly CPU request replay

**Status (2026-12-14).** The offline fixture, the development evidence for cells a and b, and the figure
generators can be checked now. The held-out confirmation on cells d–h has not been run: the protocol is not frozen
and no d–h outcome exists. Every d–h display renders as a marked placeholder in the draft build and fails the release
build. The compact paired-vector exporter (path 2) and the claim manifest are not built yet. These are evaluation
instructions. They do not claim awarded badges or reproduced outcomes. Items marked **TODO-measure** have not been
measured. Do not quote sizes or times for them until a clean-checkout rehearsal has measured them.

The artifact offers three paths. Each has its own commands and expected outputs.

| Path | What it shows | Budget |
|---|---|---|
| 1. Offline smoke test | The code runs: from the extraction recipe through scoring to rendered TeX, on a synthetic fixture | Target under 50 MB compressed, 5 min and 2 GiB RAM, after dependencies. **TODO-measure** |
| 2. Rendering from released aggregates | The figures and tables, rendered from the sealed decision record, the per-cell interval sidecar, the development summaries and the pinned funnel generation. Recomputing estimates from compact paired vectors is planned, not built | **TODO-measure** |
| 3. Full public-source replay | The whole study, rebuilt from the public 2019 Borg trace with the staged CPU runbook | Multi-terabyte transfer and several days. Wall time, bytes, peak RAM and peak disk per phase: **TODO-measure** |

## Tested environment

| Component | Tested version | Note |
|---|---|---|
| OS | Linux x86-64 | Bash, GNU coreutils and findutils, util-linux `flock`, curl, OpenSSL, zstd, Git, Make |
| Python | 3.12.3 | Standard library only (with `sqlite3` and `zoneinfo`) plus IANA timezone data. **3.10 or later is required**: `run.py` uses `@dataclass(slots=True)`, which Python 3.9 rejects. Only 3.12.3 has been tested. |
| DuckDB CLI | v1.2.2 (7c039464e4) | With Parquet, JSON and timezone support. The funnel and extraction use six threads and a 12 GB memory limit. |
| LaTeX | not tested | Needs acmart, its fonts, BibTeX, and pdflatex or latexmk. The development host has no LaTeX. There, `figures/check_tex.py` checks the generated TeX statically: balanced groups, matched environments, picture commands with drawable slopes and in-bounds coordinates, and tabular column counts. |

Pin the Python version and the DuckDB binary digest in the release's `SHA256SUMS`. Record the evaluating machine's
CPU, RAM, free disk and tool versions with the results.

```bash
python3 --version; "$DUCKDB" --version; lscpu; free -h; df -h .
```

## Path 1: offline smoke test

From the artifact root:

```bash
make test-one-report                          # experiment unit tests (synthetic fixtures only)
make one-report-synthetic                     # synthetic replay -> experiments/one-report-google2019/results/synthetic/
python3 -B experiments/one-report-google2019/test_fetch_next.py -v   # downloader fault injection on a private file:// listing
make -C paper test                            # figure generators and the TeX checker
make -C paper figures-dev check-tex           # development figures for cells a and b, statically checked
cd experiments/one-report-google2019 && python3 -B -m unittest -v analysis/test_analysis.py
```

Expected: all tests pass. The synthetic replay writes an illustrative ledger, issue and close journals,
diagnostics, report and summary. All of them are labelled `SYNTHETIC — not evidence`. `figures-dev` writes
`paper/manuscript/.build/cells.tex` and `ladder.tex`, and the checker prints `ok` for each.

TODO: add one end-to-end fixture check from extraction to the rendered table. It should include expected candidate
counts, audit totals, policy scores and one bad-checksum case that must fail. Also add a dependency lock.

## Path 2: rendering from released aggregates

This path renders; it does not recompute. Until the vector exporter below exists, recomputing intervals needs the
full replay (path 3).

**Planned extension: compact paired vectors (not built).** The release will hold compact, de-identified paired score vectors for cells a, b and
d–h. Each row holds:

- the cell;
- a stable within-cell job key, which is not the trace's job identifier;
- the exposure;
- each method's score components: reservation, shortfall hits and count, shortfall volume, observed time and
  changes.

A consistent family key is kept only for the family-bootstrap sensitivity. The release also holds the hindsight
ceiling summaries, the exporters, and an analysis entry point. The entry point reproduces the estimates, draws, harm
bounds, tables and figure inputs from those vectors, with the expected outputs and their checksums. The vectors are
derived result data. Release only the fields the paper needs, after checking that their release complies with the
trace's terms. **TODO**: build the exporter and the entry point, and check the terms.

**What ships now.** The figures and the funnel table render from the decision record, the per-cell interval sidecar
and small tracked data files:

```bash
make -C paper figures                                  # draft: placeholders for missing d–h inputs
make -C paper RELEASE=1 funnel figures                 # release mode: a missing, unsealed or mismatched input fails
make -C paper check-release                            # fails on \pending, \todo, unmet .build guards, draft/dev figures
make -C paper release                                  # both of the above, then the PDF
make -C paper figures DECISIONS=/path/decisions.json SIDECAR=/path/cell-intervals.json
make -C paper sidecar     # per-cell intervals -> results/confirmation-figures/cell-intervals.json (outside the sealed dir)
```

`cells.py` reads `contrasts[]` where `contrast == "cpu/E-class-Autopilot-style"`. It uses `per_cell[cell][0]` for
the five cell points and `point[0]` with `reduction_interval` for the equal-cell row. It takes each cell's interval
from the sidecar written by `experiments/one-report-google2019/analysis/cell_intervals.py`. The sidecar applies
`stats.compare`, unchanged, to one cell at a time, with the evaluator's draws and seed. Its intervals are
descriptive and not adjusted for multiplicity. The sidecar refuses to write (exit 3) unless its per-cell points
equal the decision record's and the record names the same ledger digest. The figure refuses a cohort other than
d–h. In a release build it also requires the sealed confirmation beside the decision record: `confirmation.json`
(written by `cpu_protocol.py confirm` or `finalize`) must list `decisions.json` and `cpu/ledger.ndjson` with their
current digests, the same primary status and test sequence, and the freeze digest of `results/protocol-freeze.json`.
A sealed primary without estimates (for example `unevaluable`) renders as an explicit status display. `ladder.py` reads `paper/figures/data/dev-ladder.json`. `make -C paper dev-data` regenerates that file, and
`dev-cells.json`, from the development outputs, after checking that the ceiling solves cover the evaluator's cohort and that each
rung is the exact `MENU +resize` solve (no fallback to an unbudgeted solve). Both files record their source digests.

`funnel.py` reads one pinned evidence generation, `paper/figures/data/funnel-generation.json`
(`cpu-planning-funnels-a-c-2026-12-14`). It pins, per cell, the SHA-256 of the generation's `candidate-binding.json`
and of its `cpu/funnel.csv`, and takes each cell's generation directory explicitly (`FUNNEL_DIR_a`, `_b`, `_c` in
the Makefile). Cell c is the reacquired CPU funnel (2026-12-13). There is no fallback to the old flat layout.

**Development cells a and b.** Reproduce the two published development generations separately. Do not reproduce
them from the formal pilot, which is a different output. Rebuild each from the execution revision and acquisition
recipe recorded in the [development record](../research/design/development-record.md). Then apply the common
amended evaluator:

```bash
cd experiments/one-report-google2019
ONE_REPORT_WORKERS=4 python3 -B amended_eval.py --cpu LEDGER --cells a --draws 10000 --out amended-a.json
ONE_REPORT_WORKERS=4 python3 -B analysis/cell_intervals.py --cpu LEDGER --cells a \
    --decisions amended-a.json --out cell-intervals-a.json
```

| Cell | Replay | Ledger SHA-256 | Jobs | E-class vs Autopilot-style, 95% interval |
|---|---|---|---|---|
| a | `dev-eclass-a3` | `805a9ef6e38628b76f78283f2e0a2103569139a3dd84571e6b418fa66ce2c5f0` | 2,402 | −0.073% [−1.275, +0.875] |
| b | `dev-transfer-b` | `bbcd77f6356d6f863ea9399dbafaa29db0c9ba4981376a24ecf6749034cc64bf` | 1,515 | +0.396% [+0.189, +0.691] |

Both use 10,000 draws and seed 20261124. The sidecar reproduced these values exactly from the saved ledgers, in
45 s (a) and 27 s (b) with four workers. Check the regenerated cohorts, paired totals, intervals and decisions
against the dated record.

## Path 3: full public-source replay (staged CPU runbook)

The release ships:

- source inventories with bucket, object, size and MD5;
- the expected manifest and cohort digests;
- the downloader and its recovery recipes;
- the audit checks;
- the locked E-class table (`frozen/freezecand.json`, digest pinned in `run.py`);
- the dated development record;
- the freeze and campaign evidence;
- `SHA256SUMS`, tool versions and environment settings.

Fetch the public trace into a separate data directory. Run the steps below in order, from the project root, in one
Bash session.

```bash
set -euo pipefail
ROOT=$PWD D=$ROOT/data/google-clusterdata-2019/v3 E=$ROOT/experiments/one-report-google2019 S=$ROOT/.state
export DUCKDB=$S/bin/duckdb ONE_REPORT_RESOURCE=cpu PYTHONDONTWRITEBYTECODE=1
```

1. **Inventory and events.** For each cell a–h, list the public buckets independently of the downloader. List
   `collection_events`, `instance_events` and `instance_usage` objects with their MD5 and size, and compare the
   listing with the shipped inventory. Then run
   `"$D/fetch.sh.next" collection_events CELLS 4`, `"$D/droplist.sh" CELLS` and
   `"$D/fetch.sh.next" instance_events CELLS 4`.
   **Event recovery:** a cell whose events were first projected with the legacy v1 droplist also needs
   `RECOVER=1 "$D/fetch.sh.next" instance_events CELL 4`, with a log that ends in `recover exit=0`. The funnel
   reconciles original and recovered shard names, MD5s, sizes and row counts. **TODO**: list each cell's recipe
   explicitly (clean v2 or legacy with recovery), so that the evaluator can tell an expected historical encoding
   from a provenance failure.
2. **Funnels.** `python3 -B "$E/sql/duckdb/run.py" a b c d e f g h` writes each cell's
   `results/funnel-local/CELL/{candidates.parquet,candidate-binding.json}` and the per-resource
   `CELL/cpu/{funnel.csv,candidates.parquet,candidate-exposure.csv,provenance.txt}`. Run it sequentially. The d–h
   funnels are event-only planning inputs, and their outcomes stay sealed.
3. **Usage and audit for cells a, b and c.** Run
   `"$D/fetch_usage.sh" CELL CANDIDATES INVENTORY`, then `"$D/verify_provenance" CELL CANDIDATES INVENTORY`,
   then `python3 -B "$E/protocol.py" full-audit CELL --completion-log LOG`. The audit receipt names the permanent
   snapshot. Follow the [first-cell checks](../experiments/one-report-google2019/first-cell-checklist.md). A
   completion log line alone cannot pass the audit.
4. **Pilot and precision.** Run `python3 -B "$E/protocol.py" pilot a`, then
   `python3 -B "$E/cpu_protocol.py" precision`. The precision step writes the planning projection of the
   confirmatory contrast (`results/cpu/pilot-a-primary`).
5. **Freeze.** Before the execution commit, pin the operator tools from the runner worktree and commit the list
   with it: `bash "$E/ops/cpu-confirm.sh" pin-tools`, then
   `git add "$E/ops/cpu-confirm-tools.sha256"`. At that commit (`EXEC`), run
   `python3 -B "$E/cpu_protocol.py" freeze --approved-amendment-sha256 HEX --development-record PATH`, then
   `python3 -B "$E/cpu_protocol.py" verify`. The envelope `results/protocol-freeze.json` binds the amendment, the
   locked E-class table, the amended evaluator, the development record, the precision projection, the five d–h
   source identities and the live Git revision. It allows only staged confirmation. Commit the freeze packet
   `research/evidence/cpu-freeze-ID/` on the branch `evidence/cpu-freeze-ID` as a descendant of `EXEC` (`EVID`).
   The review is a later commit that only adds `review.json` to that packet (`REVIEW`). Run every remaining step
   with `ops/cpu-confirm.sh` at `EXEC`. It refuses another `HEAD`, a changed tracked file or a changed operator
   tool. A refusal exits 3 and is never retried automatically.
6. **Fit.** Run `bash "$E/ops/cpu-confirm.sh" fit b` and `fit c`, in either order, then
   `python3 -B "$E/cpu_protocol.py" reduce-fit`.
7. **Campaign.** Run `bash "$E/ops/cpu-confirm.sh" open EVID REVIEW`. It calls
   `cpu_protocol.py open-campaign --evidence-commit EVID --review-commit REVIEW`, which validates the packet and its
   review, writes `results/staged/campaign.json` once and requires the live d–h source identities to equal the
   frozen ones. Commit `campaign.json`, `campaign.json.sha256` and `staged-digests.json` (left in
   `.state/cpu-confirm/campaign-packet/`) into the same packet, on top of `REVIEW` and changing nothing else. All
   three files are required. `staged-digests.json` is the local `verify-staged` summary taken at opening. That
   commit is `CAMPAIGN_EVID`. Every later step takes `CAMPAIGN_EVID` and passes it as `--campaign-evidence`.
   `cpu_protocol.py` checks that the commit's `campaign.json` is the live one, and that file's SHA-256 is the
   committed campaign digest bound by every stage. It also checks that the committed summary's freeze, campaign,
   fit and b–c part digests are the campaign's, and that its stage-log digest is that of the log up to the first d–h
   entry. Once any evaluation attempt exists, `verify-staged` requires
   `--campaign-evidence`.
8. **Held-out cells, d to h in order, one at a time.**
   - Run `bash "$E/ops/cpu-confirm.sh" prepare CELL CAMPAIGN_EVID`. Before anything else, it checks the committed
     campaign, the cell's order and its source identity. This also holds when an audit is already published and
     the audit launcher is only re-entered for repair. It then copies the frozen union candidates and the pinned inventory to a
     private handoff. It runs `fetch_usage.sh` under admission and live stops, with a new raw log for each attempt,
     then `verify_provenance`, then the audit. It checks the audit against the campaign.
   - Then run `bash "$E/ops/cpu-confirm.sh" evaluate CELL CAMPAIGN_EVID`. That runs
     `cpu_protocol.py stage evaluate CELL --campaign-evidence CAMPAIGN_EVID` under the watchdog. The launcher and
     the scorer both validate the campaign, the fit and the earlier parts before any outcome is opened.
   - Each stage seals its part, and the cell's snapshot may be evicted only after the seal. Retrying a claimed
     stage requires `--retry "INCIDENT: cause"`, which is logged.
9. **Finalize.** Run `bash "$E/ops/cpu-confirm.sh" finalize CAMPAIGN_EVID`, which runs
   `cpu_protocol.py finalize --campaign-evidence CAMPAIGN_EVID` once. It assembles the sealed parts and writes
   `results/confirmation/` with `decisions.json`, `confirmation.json` and `cpu/{ledger,issues,closes}.ndjson`. It
   runs the amended evaluator once. The wrapper reports success only if
   `cpu_protocol.py verify-final --campaign-evidence CAMPAIGN_EVID` passes. That check covers the committed campaign,
   the freeze and campaign digests, all seven part digests, the finalizer's fixed set of output files, and every file
   hash in `confirmation.json`. The same
   check decides whether an existing `results/confirmation/` is complete. This covers a rerun and a crash after
   publication.
10. **Figures and paper.** Run `make -C paper sidecar`, then `make -C paper release`.

Disk: in the staged layout each held-out snapshot is evicted after its part is sealed. Its measured peak is
**TODO-measure**. A simpler single-volume recipe will be documented once it has been tested.

## Double-blind release

- Export an allowlist of files into a fresh repository. Publish it through a neutral, read-only anonymous mirror
  that needs no login, with a stable archive checksum.
- Inspect the export while logged out for names, paths, remotes, Git history, comments, logs, PDF metadata and
  linked pages.
- Keep the original freeze intact in private. The export has a different `HEAD`, so the envelope's live revision
  check (`cpu_protocol.py verify`) cannot pass on it. Verify the export against a file-content manifest of the
  frozen execution inputs instead. Label any envelope regenerated from the export as an independent reproduction.
- After review, publish the original execution and evidence revisions alongside the archive.

## Not in the review archive

The archive leaves out:

- raw and projected trace shards;
- snapshots;
- DuckDB reader databases;
- raw ledgers and journals;
- trace job identifiers.

The ceiling figure's optimizer outputs and the audit table's audit evidence ship as summaries with digests.

## Manuscript displays

| Display | Generator and input |
|---|---|
| Per-cell figure (main result) | `figures/cells.py` reads `results/confirmation/decisions.json` (checked against `confirmation.json` in release) and `results/confirmation-figures/cell-intervals.json` → `.build/cells.tex`. Draft: placeholder. Release: required. `make figures-dev` renders cells a and b. |
| Hindsight ladder | `figures/ladder.py` reads `figures/data/dev-ladder.json` → `.build/ladder.tex`. For S0, S1 wide and S1×S2 wide, it shows the feasible saving (dot) and the dual bound (tick), using the `+resize` solves. |
| Planning funnel | `figures/funnel.py` reads the pinned generation (`figures/data/funnel-generation.json`) for cells a–c, including c's reacquired CPU funnel → `.build/funnel.tex`. **TODO(d–h)**: pin d–h after their funnels have been regenerated. |
| Request comparison | `decisions.json` `descriptive[]` rows for E-class vs Request and Autopilot-style vs Request. **TODO**: write a generator for this table; until then it is transcribed. |
| Frontier | Artifact only. A descriptive reservation–shortfall frontier of the fixed shared rules the replay scores: Autopilot-style, the four `policies.LIBRARY` rules and E-class. The Autopilot-style margin sweep was dropped before the freeze ([2026-12-14 amendment](../research/design/amendment-autopilot-primary.md#pre-freeze-amendment-2026-12-14-drop-the-autopilot-style-margin-sweep)). **TODO**: write a `frontier.csv` generator from the paired matured scores. |

TODO: write a claim manifest. For each numerical claim, list the commit, the input and output digests, the method
pair, the cohort, the estimator, the seed and the output field.

## Legacy pilot outputs

The protected `protocol.py pilot a` writes, under `results/cpu/pilot-a/`, the originally registered grid E vs P
outputs. They are kept as emitted and hash-bound in the pilot's `pilot-input.json`. They are **legacy and
descriptive**: no paper claim or planning figure uses them. The paper's confirmatory table comes from the amended
evaluator (`amended_eval.py`, `decisions.json`), and its planning projection from `cpu_protocol.py precision`
(`results/cpu/pilot-a-primary/precision.md`).

| Legacy output | Writer | What it is |
|---|---|---|
| `precision.md` | `precision.projection` | "LEGACY: projected day-28 precision for grid E versus P". Columns *All pairs*, *Largest decile removed*, *Shared shock scenario* and *Registered margin* (the legacy E vs P margins: 5 pp capacity, 1 pp frequency, 0 volume, 1 change/week; not the 10% criterion against Autopilot-style). |
| `report.md`, `summary.json` | `stats.report` | The legacy E vs P table: `comparisons` (fixed sequence P, refresh, matched), `industry` (E vs Request, Autopilot-style and VPA-style), `secondary`, `equivalence` and `largest_decile_excluded`. Every "E" here is grid E, not E-class. |

Old names in these outputs, and the ledger's method keys, map to the paper's names as follows:

| Legacy name | Paper name |
|---|---|
| `E` (endpoint "Volume (E − 1.10 P)", rows "E vs …") | grid E, the legacy twelve-schedule selector. The locked rule is the separate key `E-class`. |
| `P` | P, the fixed pooled rule (legacy comparator) |
| `refresh` | pooled-refresh |
| `matched` | matched-other |
| `Autopilot-style` | shared Autopilot-style, the confirmatory comparator |
| `VPA-style` | VPA-style |
| `Request` | Request, the initial request carried forward |
| `E-fixedK`, `last-winner`, `Q-grid`, `Q-cont`, `related`, `peer3`, `matched-next` | legacy grid-E mechanism comparisons; not in the paper |
