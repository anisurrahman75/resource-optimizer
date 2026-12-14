"""Figure: CPU E-class vs Autopilot-style reservation saving by cell, plus the equal-cell estimate.

Confirmation (default): reads the amended decision record (contrasts[] with contrast
"cpu/E-class-Autopilot-style": per_cell[cell][0] for d-h, point[0] and reduction_interval for the
equal-cell row) and the per-cell interval sidecar written by
experiments/one-report-google2019/analysis/cell_intervals.py. Checks: the five cells are exactly d-h;
the sidecar used the decision's ledger, draws and seed, and its points equal the decision's.

  Draft build (default): a missing decision record gives a marked placeholder; a missing sidecar
  draws the points without per-cell intervals and says so.
  Release build (--release): any missing input fails, and the decision record must match the sealed
  confirmation beside it (check_seal): confirmation.json in the same directory must list decisions.json
  and cpu/ledger.ndjson with their current digests, the same primary status and test sequence, and the
  freeze digest of results/protocol-freeze.json, recomputed from its record with the protocol's canonical
  checksum (protocol.checksum, as cpu_protocol uses it), not read from the stored sha256 field.
  A wrong cohort or mismatched sidecar fails in both builds.
  A primary with no estimates (status unevaluable, for example) is a legitimate sealed outcome: it is
  drawn as an explicit status display, never as a placeholder.

Development (--dev DATA): renders cells a and b from paper/figures/data/dev-cells.json (made by
dev_data.py). Development output is labelled as such and is never confirmatory.

Usage: cells.py [--release] --decisions DECISIONS.json --sidecar SIDECAR.json
       cells.py --dev figures/data/dev-cells.json
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

from interval_plot import placeholder, plot

EXPERIMENT = Path(__file__).resolve().parents[2] / "experiments" / "one-report-google2019"
CONTRAST = "cpu/E-class-Autopilot-style"
CONFIRM_CELLS = tuple("defgh")
TITLE = r"Reservation saving vs.\ Autopilot-style (\%)"
REFERENCES = [(0.0, r"0\%", "solid"), (0.10, r"10\% point criterion", "dashed")]


class InputError(Exception):
    pass


def close(a, b, tol=1e-12):
    if a is None or b is None:
        return a is b
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(map(close, a, b))
    return math.isclose(a, b, rel_tol=tol, abs_tol=tol)


def cell_row(cell, point, interval):
    row = dict(label=f"Cell {cell}", indent=True)
    if point is None:
        row["undefined"] = "empty denominator"
    else:
        row["marks"] = [("dot", point)]
        row["interval"] = interval
    return row


def pooled_row(label, point, interval):
    if point is None:
        return dict(label=label, undefined="a cell estimate is undefined")
    if interval is None:  # point defined, but some bootstrap draw was undefined
        return dict(label=label + r" \textit{(no interval)}", marks=[("square", point)])
    return dict(label=label, marks=[("square", point)], interval=interval, pooled=True)


def primary(record, path):
    rows = [c for c in record.get("contrasts", []) if c.get("contrast") == CONTRAST]
    if len(rows) != 1:
        raise InputError(f"{path}: expected one {CONTRAST} contrast, found {len(rows)}")
    return rows[0]


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def canonical_checksum(record):
    """The freeze record's canonical digest, computed by the protocol's own function (protocol.checksum, which
    cpu_protocol uses to write and verify the freeze). Imported lazily, for release builds only. The experiment
    directory goes first on the path because its trace.py shadows the standard library module."""
    if str(EXPERIMENT) not in sys.path:
        sys.path.insert(0, str(EXPERIMENT))
    from protocol import checksum
    return checksum(record)


def freeze_digest(freeze_path):
    """The recomputed digest of a well-formed freeze envelope whose stored sha256 matches; else InputError."""
    if not freeze_path.is_file():
        raise InputError(f"release build: no protocol freeze {freeze_path}")
    envelope = json.loads(freeze_path.read_text())
    record = envelope.get("record") if isinstance(envelope, dict) else None
    if not isinstance(record, dict) or not record:
        raise InputError(f"{freeze_path}: no freeze record")
    if record.get("scope") != "cpu":
        raise InputError(f"{freeze_path}: scope {record.get('scope')!r} is not a CPU-scope freeze")
    computed = canonical_checksum(record)
    if envelope.get("sha256") != computed:
        raise InputError(f"{freeze_path}: stored sha256 differs from the record's canonical digest")
    return computed


def check_seal(path, record):
    """The decision record must be the one the sealed confirmation (cpu_protocol confirm/finalize) published."""
    seal_path = path.parent / "confirmation.json"
    if not seal_path.exists():
        raise InputError(f"release build: no sealed confirmation record {seal_path}")
    seal = json.loads(seal_path.read_text())
    if seal.get("scope") not in ("cpu", "cpu-staged"):
        raise InputError(f"{seal_path}: scope {seal.get('scope')!r} is not a CPU confirmation")
    files = seal.get("files") or {}
    if files.get(path.name) != digest(path):
        raise InputError(f"{path} differs from the sealed {path.name} in {seal_path}")
    ledger = record.get("inputs", {}).get("cpu", {})
    ledger_path = path.parent / ledger.get("path", "")
    if (files.get("cpu/ledger.ndjson") != ledger.get("sha256") or not ledger_path.is_file()
            or digest(ledger_path) != ledger.get("sha256")):
        raise InputError(f"{path}: its ledger is not the sealed cpu/ledger.ndjson")
    sequence = [[c["contrast"], c["status"]] for c in record["contrasts"]]
    if seal.get("primary") != record.get("primary") or [list(x) for x in seal.get("sequence", [])] != sequence:
        raise InputError(f"{path}: primary status or test sequence differs from {seal_path}")
    freeze_path = path.parent.parent / "protocol-freeze.json"
    if freeze_digest(freeze_path) != seal.get("freeze_sha256"):
        raise InputError(f"{seal_path}: freeze digest does not match {freeze_path}")
    return digest(seal_path)


def status_display(row, record):
    """A sealed primary without estimates: an explicit status, never a placeholder."""
    status = str(row.get("status", "unknown")).replace("_", r"\_")
    reason = str(row.get("reason", "no estimates")).replace("_", r"\_")
    return [f"% sealed primary status {row.get('status')}: no estimates to plot",
            r"\fbox{\parbox{0.95\linewidth}{\centering\scriptsize E-class vs.\ Autopilot-style, cells d--h: "
            r"\textbf{" + status + r"} (" + reason + r"). No reservation estimate is defined.}}"]


def confirmation(decisions, sidecar, release):
    path = Path(decisions)
    if not path.exists():
        if release:
            raise InputError(f"release build: decision record {path} is missing")
        return placeholder(r"E-class vs.\ Autopilot-style, cells d--h"), None
    record = json.loads(path.read_text())
    if record.get("rule") != "amendment-autopilot-primary":
        raise InputError(f"{path}: not an amended decision record")
    if record.get("cells") != list(CONFIRM_CELLS):
        raise InputError(f"{path}: cells {record.get('cells')} are not the confirmatory cells d-h")
    seal = check_seal(path, record) if release else None
    row = primary(record, path)
    if "per_cell" not in row:
        lines = status_display(row, record)
        if seal:
            lines.insert(0, f"% sealed confirmation.json sha256 {seal}")
        return lines, row
    if tuple(sorted(row["per_cell"])) != CONFIRM_CELLS:
        raise InputError(f"{path}: cells {sorted(row['per_cell'])} are not the confirmatory cells d-h")
    intervals, note = {}, None
    side_path = Path(sidecar)
    if side_path.exists():
        side = json.loads(side_path.read_text())
        ledger = record.get("inputs", {}).get("cpu", {}).get("sha256")
        if side.get("contrast") != CONTRAST or side["input"]["sha256"] != ledger:
            raise InputError(f"{side_path}: computed from a different ledger or contrast than {path}")
        if side["draws"] != record["draws"] or side["seed"] != record["seed"]:
            raise InputError(f"{side_path}: draws/seed differ from {path}")
        if tuple(sorted(side["cells"])) != CONFIRM_CELLS:
            raise InputError(f"{side_path}: cells {sorted(side['cells'])} are not d-h")
        for cell in CONFIRM_CELLS:
            if not close(side["cells"][cell]["point"], row["per_cell"][cell]):
                raise InputError(f"{side_path}: cell {cell} point differs from {path}")
            intervals[cell] = side["cells"][cell]["reduction_interval"]
        if release:
            checked = side.get("decisions") or {}
            if checked.get("sha256") != digest(path):
                raise InputError(f"release build: {side_path} was not verified against {path}")
    elif release:
        raise InputError(f"release build: per-cell interval sidecar {side_path} is missing")
    else:
        note = r"\par\textit{Draft: per-cell intervals pending (sidecar missing).}"
    rows = [cell_row(c, row["per_cell"][c][0], intervals.get(c)) for c in CONFIRM_CELLS]
    rows.append(pooled_row("Equal-cell (d--h)", row["point"][0], row["reduction_interval"]))
    lines = [f"% cells d-h from {path.name} sha256 {digest(path)}"
             + (f"; sealed confirmation.json sha256 {seal}" if seal else ""),
             f"% primary status: {row.get('status')}; harm upper bounds {row.get('upper')}"]
    lines += plot(rows, REFERENCES, TITLE, legend=LEGEND)
    if note:
        lines.append(note)
    return lines, row


def development(data_path):
    data = json.loads(Path(data_path).read_text())
    if data.get("contrast") != CONTRAST or set(data["cells"]) - {"a", "b", "c"}:
        raise InputError(f"{data_path}: not development E-class vs Autopilot-style data for cells a-c")
    rows = []
    for cell in sorted(data["cells"]):
        values = data["cells"][cell]
        rows.append(cell_row(cell, values["point"][0], values["reduction_interval"]))
        rows[-1]["label"] += r" (dev.)"
    # The development cells are separate generations; no pooled development estimate is defined.
    rows.append(dict(label="Equal-cell", undefined="not pooled in development"))
    lines = ["% DEVELOPMENT FIGURE (cells " + ", ".join(sorted(data["cells"])) + "): not for the release build",
             *(f"% cell {c}: decision {v['decision']['sha256']} sidecar {v['sidecar']['sha256']}"
               for c, v in sorted(data["cells"].items()))]
    return lines + plot(rows, REFERENCES, TITLE, legend=LEGEND)


LEGEND = [("interval", r"cell, 95\% interval (descriptive)"), ("square", "equal-cell")]

# Suggested caption (for the manuscript author):
#   Reservation saving of E-class relative to weekly Autopilot-style on each held-out cell (dots, with
#   descriptive per-cell 95% paired-bootstrap intervals) and the equal-cell estimate with its
#   confirmatory 95% interval (square). The dashed line marks the 10% point criterion; the decision
#   also requires the interval's lower end above 0 and the three harm bounds (Table X).


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--decisions")
    parser.add_argument("--sidecar")
    parser.add_argument("--release", action="store_true")
    parser.add_argument("--dev", help="development data file (cells a, b)")
    args = parser.parse_args(argv)
    try:
        if args.dev:
            if args.release:
                raise InputError("a development figure cannot be part of a release build")
            lines = development(args.dev)
        else:
            if not args.decisions or not args.sidecar:
                parser.error("--decisions and --sidecar are required without --dev")
            lines, _ = confirmation(args.decisions, args.sidecar, args.release)
    except InputError as error:
        print(f"cells.py: {error}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
