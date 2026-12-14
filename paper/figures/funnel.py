"""Emit the per-cell CPU planning-funnel table from a pinned evidence generation (event-only funnels).

Inputs are explicit: a generation file (figures/data/funnel-generation.json) names the evidence generation
and pins, per cell, the SHA-256 of the generation's candidate-binding.json and of its cpu/funnel.csv; each
cell's generation directory is passed as CELL=DIR. For every cell the script checks that DIR's
candidate-binding.json has the pinned digest and names the cell, that its outputs bind cpu/funnel.csv, and
that DIR/cpu/funnel.csv has that digest. There is no fallback to the old flat layout (CELL/funnel.csv): a
directory without the pinned per-resource funnel is refused (exit 3).

TODO(d-h): the d-h planning funnels are being regenerated. Until they are pinned in the generation file the
table lists only a-c, and this script refuses d-h directories without --allow-sealed.

Usage: funnel.py --generation figures/data/funnel-generation.json a=DIR b=DIR c=DIR
"""
import argparse
import csv
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys

SEALED = set("defgh")
REFUSED = 3


class Refused(Exception):
    pass


rows = [
    ("Job collections", "collection_type_0"),
    (r"Finite event span $\geq 28$ days", "observed_event_span_ge28d"),
    ("Left censored", "left_censored_jobs"),
    ("Right censored", "right_censored_jobs"),
    ("Common active request, day 14", "day14_known_common_request"),
    ("Issuable, day 7", "proxy_day7_issuable"),
    ("Issuable, day 14", "proxy_day14_issuable"),
    ("Closed reports, day 21", "proxy_day21_closed_reports"),
    ("Eligible through day 28", "proxy_eligible_days7_28"),
    ("Identifiable families, day 21", "proxy_day21_independent_known_families"),
    ("Unknown-family jobs, day 21", "proxy_day21_unknown_family_jobs"),
    ("OFF", "proxy_day21_vertical_1"),
    ("CONSTRAINED", "proxy_day21_vertical_2"),
    ("FULLY AUTOMATED", "proxy_day21_vertical_3"),
    ("UNKNOWN", "proxy_day21_vertical_0"),
    ("Scaling changed by day 21", "proxy_day21_vertical_changed"),
    (r"Free ($<100$)", "proxy_day21_priority_lt100"),
    ("Best-effort batch (100--115)", "proxy_day21_priority_100_115"),
    ("Mid (116--119)", "proxy_day21_priority_116_119"),
    ("Production (120--359)", "proxy_day21_priority_120_359"),
    (r"Monitoring ($\geq360$)", "proxy_day21_priority_ge360"),
    ("Priority unknown", "proxy_day21_priority_unknown"),
]
wanted = {key for _, key in rows}
sections = {
    "proxy_day7_issuable": "Running-interval upper bounds",
    "proxy_day21_vertical_1": "Scaling mode of day-21 proxy reports",
    "proxy_day21_priority_lt100": "Priority of day-21 proxy reports",
}


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def funnel_path(cell, directory, pinned):
    """DIR/cpu/funnel.csv after checking it against the pinned generation."""
    directory = Path(directory)
    binding_path = directory / "candidate-binding.json"
    if not binding_path.is_file():
        raise Refused(f"{directory}: no candidate-binding.json (not a funnel generation directory)")
    if digest(binding_path) != pinned["binding_sha256"]:
        raise Refused(f"{binding_path}: not the pinned generation's binding")
    binding = json.loads(binding_path.read_text())
    path = directory / "cpu" / "funnel.csv"
    if binding.get("cell") != cell or binding.get("outputs", {}).get("cpu/funnel.csv") != pinned["funnel_sha256"]:
        raise Refused(f"{binding_path}: names cell {binding.get('cell')!r} or a different cpu/funnel.csv")
    if not path.is_file() or digest(path) != pinned["funnel_sha256"]:
        raise Refused(f"{path}: missing or differs from the pinned funnel (no flat-layout fallback)")
    return path


def read_counts(cell, path):
    counts = {}
    with path.open() as stream:
        for row in csv.DictReader(stream):
            key = row["stage"]
            if key in wanted:
                value = Decimal(row["count"])
                if row["cell"] != cell or key in counts or value != int(value) or value < 0:
                    raise ValueError(f"Invalid {cell} count for {key}")
                counts[key] = int(value)
    missing = wanted - counts.keys()
    if missing:
        raise ValueError(f"{path}: missing stages {sorted(missing)}")
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--generation", required=True, help="pinned generation file")
    parser.add_argument("inputs", nargs="+", metavar="CELL=DIR", help="each cell's funnel generation directory")
    parser.add_argument("--allow-sealed", action="store_true",
                        help="read d-h planning funnels (only once the regenerated d-h funnels are pinned)")
    args = parser.parse_args(argv)
    try:
        inputs = dict(item.split("=", 1) for item in args.inputs)
        cells = list(inputs)
        if any(len(c) != 1 for c in cells):
            raise Refused(f"inputs must be CELL=DIR, got {args.inputs}")
        if SEALED & set(cells) and not args.allow_sealed:
            raise Refused("d-h funnels are being regenerated; pin them and pass --allow-sealed")
        generation = json.loads(Path(args.generation).read_text())
        if sorted(generation["cells"]) != sorted(cells):
            raise Refused(f"generation {generation['generation']} pins cells {sorted(generation['cells'])}, "
                          f"inputs give {sorted(cells)}")
        out = [f"% funnel generation {generation['generation']} ({Path(args.generation).name} sha256 "
               f"{digest(args.generation)})"]
        table = []
        for cell in cells:
            path = funnel_path(cell, inputs[cell], generation["cells"][cell])
            out.append(f"% {cell}: cpu/funnel.csv sha256 {generation['cells'][cell]['funnel_sha256']}")
            table.append(read_counts(cell, path))
    except (Refused, OSError, ValueError, KeyError) as error:
        print(f"funnel.py: refused: {error}", file=sys.stderr)
        return REFUSED
    n = len(cells)
    out.append(r"\begin{tabular*}{\linewidth}{@{}l@{\extracolsep{\fill}}" + "r" * n + "@{}}\\toprule")
    out.append("Input diagnostic & " + " & ".join(cells) + r" \\ \midrule")
    for label, key in rows:
        if key in sections:
            out.append(r"\midrule\multicolumn{" + str(n + 1) + r"}{l}{\emph{" + sections[key] + r"}} \\")
        out.append(" & ".join([label, *(f"{counts[key]:,}" for counts in table)]) + r" \\")
    out.append(r"\bottomrule\end{tabular*}")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
