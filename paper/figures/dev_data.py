"""Copy the development-figure inputs (cells a and b only) into small tracked data files.

The sources live in untracked directories (experiments/.../results/cpu and .state/analysis), so the
figures read these copies instead. Every copied block records its source path (relative to the
repository root) and SHA-256. Cohort checks run before anything is written:
  - each per-cell sidecar was computed from the decision record's ledger, with the same draws and
    seed, and its point and interval equal the one-cell decision's;
  - each ceiling solve covers the decision's cohort: the same job count and the same total
    Autopilot-style reservation (decision totals baseline_R) to 1e-9 relative;
  - each ladder rung is the exact "MENU +resize" solve with resize_budget true; an absent budgeted
    solve is refused, never replaced by the unbudgeted one.

Usage (from paper/):
    python3 -B figures/dev_data.py --root REPO --decisions-dir DIR --sidecar-dir DIR --ceiling-dir DIR
        --out-dir figures/data
Outputs: dev-cells.json and dev-ladder.json. Exits 3 on a failed check, writing nothing.
"""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
import tempfile

CONTRAST = "cpu/E-class-Autopilot-style"
CELLS = ("a", "b")
MENUS = (("S0 (five)", "S0, five choices"), ("S1 wide (flat)", "S1 wide, flat"),
         ("S1xS2 wide", r"S1$\times$S2 wide"))
CEILING_FILE = {"a": "ceilings-wide.json", "b": "b/ceilings-wide.json"}
SIDECAR_FILE = "dev-{}.json"
DECISION_FILE = "amended-{}.json"
REFUSED = 3


class Refused(Exception):
    pass


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def close(a, b, tol=1e-9):
    if a is None or b is None:
        return a is b
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(map(close, a, b))
    return math.isclose(a, b, rel_tol=tol, abs_tol=1e-12)


def source(path, root):
    path = Path(path).resolve()
    try:
        shown = str(path.relative_to(root))
    except ValueError:
        raise Refused(f"{path} is outside the repository root {root}")
    return dict(path=shown, sha256=digest(path))


def primary(decision_path):
    record = json.loads(Path(decision_path).read_text())
    rows = [c for c in record["contrasts"] if c["contrast"] == CONTRAST]
    if len(rows) != 1 or "per_cell" not in rows[0]:
        raise Refused(f"{decision_path}: no evaluated {CONTRAST} contrast")
    return record, rows[0]


def build(root, decisions_dir, sidecar_dir, ceiling_dir):
    cells_out, ladder_out = {}, {}
    for cell in CELLS:
        decision_path = Path(decisions_dir) / DECISION_FILE.format(cell)
        record, row = primary(decision_path)
        if record.get("cells") != [cell]:
            raise Refused(f"{decision_path}: cells {record.get('cells')} are not [{cell!r}]")
        ledger_sha = record["inputs"]["cpu"]["sha256"]
        sidecar_path = Path(sidecar_dir) / SIDECAR_FILE.format(cell)
        sidecar = json.loads(sidecar_path.read_text())
        side = sidecar["cells"].get(cell)
        if (sidecar["contrast"] != CONTRAST or sidecar["input"]["sha256"] != ledger_sha or side is None
                or sidecar["draws"] != record["draws"] or sidecar["seed"] != record["seed"]):
            raise Refused(f"{sidecar_path}: contrast, ledger, draws or seed differ from {decision_path}")
        for key in ("point", "reduction_interval", "upper", "lower_harm"):
            if not close(side[key], row[key]):
                raise Refused(f"cell {cell}: sidecar {key} differs from the one-cell decision")
        cells_out[cell] = dict(
            point=row["per_cell"][cell], reduction_interval=side["reduction_interval"], upper=side["upper"],
            lower_harm=side["lower_harm"], status=row["status"], collections=row["collections"],
            undefined_draws=side["undefined_draws"], ledger_sha256=ledger_sha, draws=record["draws"],
            seed=record["seed"], decision=source(decision_path, root), sidecar=source(sidecar_path, root))

        ceiling_path = Path(ceiling_dir) / CEILING_FILE[cell]
        menus = json.loads(ceiling_path.read_text())["menus"]
        baseline_r = row["totals"][cell]["baseline_R"]
        rungs = []
        for name, label in MENUS:
            key = name + " +resize"  # the resize-budgeted solve; never fall back to the unbudgeted one
            menu = menus.get(key)
            if menu is None or menu.get("resize_budget") is not True or menu.get("menu") != name:
                raise Refused(f"{ceiling_path}: resize-budgeted menu {key!r} missing or not budgeted")
            if menu["jobs"] != row["collections"] or not close(menu["apR"], baseline_r):
                raise Refused(f"{ceiling_path} {key}: cohort ({menu['jobs']} jobs, AP {menu['apR']}) differs "
                              f"from the decision ({row['collections']} jobs, AP {baseline_r})")
            rungs.append(dict(menu=key, label=label, saving=menu["saving"], dual_bound=menu["dual_bound"],
                              resize_budget=menu["resize_budget"], hits_pt=menu["hits_pt"],
                              vol_ratio=menu["vol_ratio"], extra_resizes_per_job=menu["extra_resizes_per_job"]))
        ladder_out[cell] = dict(
            jobs=row["collections"], achieved=dict(point=row["per_cell"][cell][0],
                                                    reduction_interval=row["reduction_interval"],
                                                    status=row["status"], decision=source(decision_path, root)),
            ceiling=dict(source=source(ceiling_path, root), rungs=rungs))
    note = "Development cells only (a, b); never d-h. Generated by paper/figures/dev_data.py; do not edit."
    cells = dict(kind="development per-cell E-class vs Autopilot-style", contrast=CONTRAST, note=note,
                 cells=cells_out)
    ladder = dict(kind="development hindsight ladder", contrast=CONTRAST, note=note,
                  axis="reservation saving relative to Autopilot-style, fraction", cells=ladder_out)
    return cells, ladder


def write_atomic(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=path.name + ".", suffix=".tmp",
                                     delete=False) as handle:
        handle.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
    os.replace(handle.name, path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("root", "decisions-dir", "sidecar-dir", "ceiling-dir", "out-dir"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args(argv)
    try:
        cells, ladder = build(Path(args.root).resolve(), args.decisions_dir, args.sidecar_dir, args.ceiling_dir)
    except (Refused, FileNotFoundError, KeyError) as error:
        print(f"refused: {error!r}", file=sys.stderr)
        return REFUSED
    write_atomic(Path(args.out_dir) / "dev-cells.json", cells)
    write_atomic(Path(args.out_dir) / "dev-ladder.json", ladder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
