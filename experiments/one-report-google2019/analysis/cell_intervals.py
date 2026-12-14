"""Descriptive per-cell intervals for the sole confirmatory contrast (CPU E-class vs Autopilot-style).

The amended evaluator (amended_eval.py) reports per-cell point estimates but an interval only for the
equal-cell average. This sidecar reads the same closed ledger through amended_eval.load and runs
stats.compare, unchanged, on ONE CELL AT A TIME with the evaluator's estimator, draw count and seed. The
per-cell intervals are descriptive: they are not part of the confirmatory decision and are not adjusted
for multiplicity. Each cell's bootstrap is a fresh stream seeded with stats.SEED, so a cell's interval
equals the evaluator's pooled interval only when the ledger holds that one cell.

With --decisions, every per-cell point must equal the evaluator's contrasts[...].per_cell value, the
decision's ledger digest must match the input, and for a one-cell decision the interval and harm bounds
must equal the evaluator's. Any mismatch exits 3 without writing output.

This is descriptive tooling only: it imports amended_eval and stats and is never imported by them.

Usage (from experiments/one-report-google2019):
    ONE_REPORT_WORKERS=4 python3 -B analysis/cell_intervals.py --cpu LEDGER [--cells a,b]
        [--decisions DECISIONS.json] [--draws 10000] --out SIDECAR.json
"""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
EXPERIMENT = HERE.parent
sys.path.insert(0, str(EXPERIMENT))

import amended_eval  # noqa: E402  (unchanged evaluator: load(), METHOD, digest())
import stats  # noqa: E402
from resources import PROFILES  # noqa: E402

COMPARATOR = "Autopilot-style"
METHOD = amended_eval.METHOD["cpu"]
CONTRAST = f"cpu/{METHOD}-{COMPARATOR}"
FIELDS = ("point", "reduction_interval", "upper", "lower_harm", "undefined_draws", "totals")
CODE = ("amended_eval.py", "stats.py", "policies.py", "resources.py", "trace.py")
REFUSED = 3


class Refused(Exception):
    pass


def as_float(value):
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return [as_float(v) for v in value]
    if isinstance(value, dict):
        return {k: as_float(v) for k, v in value.items()}
    return float(value)


def same(a, b, tol=1e-12):
    """Numeric equality after the evaluator's JSON round trip (Fractions written as floats)."""
    a, b = as_float(a), as_float(b)
    if a is None or b is None:
        return a is b
    if isinstance(a, list) or isinstance(b, list):
        return isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and all(map(same, a, b))
    return math.isclose(a, b, rel_tol=tol, abs_tol=tol)


def per_cell(data, draws):
    profile = PROFILES["cpu"]
    out = {}
    for cell in sorted({c for c, _, _ in data}):
        subset = [entry for entry in data if entry[0] == cell]
        missing = [i for _, i, rec in subset if METHOD not in rec.result or COMPARATOR not in rec.result]
        if missing:
            raise Refused(f"cell {cell}: {len(missing)} entries lack {METHOD} or {COMPARATOR}")
        result = stats.compare(subset, COMPARATOR, draws, method=METHOD, profile=profile)
        row = {k: result[k] for k in FIELDS}
        row["totals"] = row["totals"][cell]
        row["undefined_draws"] = row["undefined_draws"][cell]
        row["collections"] = len(subset)
        out[cell] = as_float(row)
    return out


def check(cells, decisions_path, ledger_digest, draws):
    record = json.loads(Path(decisions_path).read_text())
    rows = [c for c in record.get("contrasts", []) if c.get("contrast") == CONTRAST]
    if len(rows) != 1:
        raise Refused(f"{decisions_path}: expected one {CONTRAST} contrast, found {len(rows)}")
    row = rows[0]
    if "per_cell" not in row:
        raise Refused(f"{decisions_path}: {CONTRAST} has status {row.get('status')} and no per_cell")
    recorded = record.get("inputs", {}).get("cpu", {}).get("sha256")
    if recorded != ledger_digest:
        raise Refused(f"{decisions_path}: ledger digest {recorded} differs from input {ledger_digest}")
    if record.get("draws") != draws or record.get("seed") != stats.SEED:
        raise Refused(f"{decisions_path}: draws/seed {record.get('draws')}/{record.get('seed')} "
                      f"differ from {draws}/{stats.SEED}")
    if set(row["per_cell"]) != set(cells):
        raise Refused(f"cells {sorted(cells)} differ from the decision's {sorted(row['per_cell'])}")
    for cell, values in cells.items():
        if not same(values["point"], row["per_cell"][cell]):
            raise Refused(f"cell {cell}: point {values['point']} differs from decision {row['per_cell'][cell]}")
    single = len(cells) == 1
    if single:
        (values,) = cells.values()
        for key in ("reduction_interval", "upper", "lower_harm"):
            if not same(values[key], row[key]):
                raise Refused(f"one-cell decision: {key} {values[key]} differs from decision {row[key]}")
    return dict(path=str(decisions_path), sha256=amended_eval.digest(decisions_path),
                status=row.get("status"), points_match=True, one_cell_interval_match=single or None)


def revision():
    try:
        head = subprocess.run(["git", "-C", str(HERE), "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(HERE), "status", "--porcelain", "--", str(EXPERIMENT)],
                               capture_output=True, text=True, check=True).stdout.strip()
        return dict(head=head, experiment_dirty=bool(dirty))
    except (OSError, subprocess.CalledProcessError):
        return None


def write_atomic(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=path.name + ".", suffix=".tmp",
                                     delete=False) as handle:
        handle.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
        tmp = Path(handle.name)
    os.replace(tmp, path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cpu", required=True, help="closed CPU ledger.ndjson")
    parser.add_argument("--cells", help="comma-separated cells (default: all in the ledger)")
    parser.add_argument("--decisions", help="amended decision record to check the per-cell points against")
    parser.add_argument("--draws", type=int, default=10000)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    wanted = set(args.cells.split(",")) if args.cells else None
    try:
        data = amended_eval.load(args.cpu, "cpu", cells=wanted)
        if wanted is not None and wanted - {c for c, _, _ in data}:
            raise Refused(f"no scored entries for cells {sorted(wanted - {c for c, _, _ in data})}")
        if not data:
            raise Refused(f"{args.cpu}: no closed entries at issue week {amended_eval.ISSUE_WEEK}")
        ledger_digest = amended_eval.digest(args.cpu)
        cells = per_cell(data, args.draws)
        verified = check(cells, args.decisions, ledger_digest, args.draws) if args.decisions else None
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return REFUSED
    record = dict(
        kind="per-cell descriptive intervals", contrast=CONTRAST, method=METHOD, comparator=COMPARATOR,
        note="Each cell bootstrapped alone with stats.compare; descriptive, not part of the decision.",
        issue_week=amended_eval.ISSUE_WEEK, draws=args.draws, seed=stats.SEED,
        input=dict(path=str(args.cpu), sha256=ledger_digest), cells=cells, decisions=verified,
        code_sha256={f: amended_eval.digest(EXPERIMENT / f) for f in CODE}
        | {"analysis/cell_intervals.py": amended_eval.digest(Path(__file__).resolve())},
        revision=revision())
    write_atomic(Path(args.out), record)
    for cell, row in cells.items():
        ci = row["reduction_interval"]
        print(cell, f"{100*row['point'][0]:+.3f}%" if row["point"][0] is not None else "undefined",
              f"[{100*ci[0]:+.3f}, {100*ci[1]:+.3f}]" if ci else "interval undefined",
              "harm upper", row["upper"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
