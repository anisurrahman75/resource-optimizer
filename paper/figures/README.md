Figure and table generators for the manuscript. All generated TeX goes in `manuscript/.build/`. LaTeX is not
needed to check it: `make check-tex` runs `check_tex.py`, which checks the TeX statically. It checks balanced
groups, matched environments, picture-mode commands with drawable slopes and in-bounds coordinates, and tabular
column counts. `make test` runs `test_figures.py`, which uses synthetic fixtures only.

- `cells.py`: the main result, E-class's CPU reservation saving against Autopilot-style on d–h plus the equal-cell
  estimate. It reads the amended decision record (`results/confirmation/decisions.json`, entry
  `contrasts[contrast == "cpu/E-class-Autopilot-style"]`). It also reads the per-cell interval sidecar
  (`results/confirmation-figures/cell-intervals.json`, from
  `experiments/one-report-google2019/analysis/cell_intervals.py`; run `make sidecar`).
  - Draft build: a missing record gives a marked placeholder, and a missing sidecar drops the cell intervals with a
    note.
  - `make RELEASE=1 ...`: any missing input fails.
  - Both builds fail on a cohort other than d–h, or on a sidecar from a different ledger, draw count, seed or point.
  - Release builds also require the sealed confirmation beside the decision record (`confirmation.json` listing
    `decisions.json` and `cpu/ledger.ndjson` with matching digests, the same primary and sequence, and the freeze
    digest of `results/protocol-freeze.json`).
  - A sealed primary with no estimates (for example `unevaluable`) renders as an explicit status display.
  - `--dev data/dev-cells.json` (`make figures-dev`) renders development cells a and b instead.
- `ladder.py`: the development hindsight ladder for cells a and b. Each cell gets the achieved E-class saving with its
  interval, then the feasible hindsight saving (dot) and its dual bound (tick) for the S0, S1 wide and S1×S2 wide
  `+resize` menus. Input: `data/dev-ladder.json`.
- `funnel.py`: the CPU planning-funnel table from one pinned evidence generation (`data/funnel-generation.json`). It
  pins each cell's `candidate-binding.json` and `cpu/funnel.csv` digests, and each cell's generation directory is
  passed explicitly (`FUNNEL_DIR_a`, `FUNNEL_DIR_b`, `FUNNEL_DIR_c` in the Makefile; c is the reacquired funnel in the
  main checkout). Any mismatch, or a flat-layout directory, is refused (exit 3). Cells a–c only; it refuses d–h
  until their regenerated funnels are pinned (TODO).
- `interval_plot.py`: a shared picture-mode renderer. It draws labelled percent ticks, a solid 0% line, a dashed 10%
  line, capped intervals, dot, square and tick marks, and an explicit undefined marker. It is sized for one sigconf
  column.
- `dev_data.py` (`make dev-data`): copies the development inputs into `data/dev-cells.json` and
  `data/dev-ladder.json`, each with its source path and SHA-256. The inputs are the amended a and b records, the
  per-cell sidecars and `.state/analysis/gapdecomp/ceiling/{,b/}ceilings-wide.json`, none of them tracked. It
  refuses if a sidecar or ceiling solve does not match the evaluator's cohort, or if a menu's exact `+resize`
  (resize-budgeted) solve is missing.
- `check_release.py` (`make check-release`, run by `make release`): fails on `\pending` or `\todo` outside comments,
  on an `\IfFileExists{.build/...}` guard whose file is missing, and on a draft or development `cells.tex`.

Axes are in percent; the inputs are fractions. The suggested captions are comments in `cells.py` and `ladder.py`.
