"""Figure: development hindsight ladder for cells a and b on one percent axis vs Autopilot-style.

Per cell, aligned rows:
  E-class, achieved   issue-time choices: amended evaluator point with its 95% interval
  S0, five choices    hindsight optimum over the five-choice menu: feasible saving (dot), dual bound (tick)
  S1 wide, flat       the same over 733 flat specs (margins 0.70-1.60)
  S1xS2 wide          the same with 2- and 4-block profiles
The menu entries are the "+resize" solves (one extra resize per job budget) where present. The menu
savings are optimization bounds under pooled point constraints with hindsight access, not achieved
results. Input: paper/figures/data/dev-ladder.json (made by dev_data.py from the amended a/b records and
.state/analysis/gapdecomp/ceiling/{,b/}ceilings-wide.json; digests inside).

Usage: ladder.py [--release] DATA
A missing data file gives a marked placeholder in a draft build and fails a release build.
"""
import argparse
import json
from pathlib import Path
import sys

from interval_plot import placeholder, plot

CONTRAST = "cpu/E-class-Autopilot-style"
TITLE = r"Reservation saving vs.\ Autopilot-style (\%)"
REFERENCES = [(0.0, r"0\%", "solid"), (0.10, r"10\%", "dashed")]
LEGEND = [("interval", r"achieved, 95\% CI"), ("dot", "hindsight feasible"), ("tick", "dual bound")]

# Suggested caption (for the manuscript author):
#   Development hindsight ladder (cells a and b, not confirmatory). Top row of each cell: E-class's
#   achieved saving over weekly Autopilot-style with issue-time choices, with its 95% paired-bootstrap
#   interval. Other rows: hindsight optimization bounds over three request menus (five library choices;
#   733 flat percentile-margin specs; the same with 2- and 4-block weekly profiles), each with one extra
#   resize per job allowed. Dots are feasible hindsight allocations; ticks are Lagrangian dual upper
#   bounds. Both are solved with hindsight under pooled point budgets against Autopilot-style (excess
#   shortfall frequency at most 1 point, shortfall volume at most 1.10x, at most one extra resize per
#   job-week), which differ from the confirmatory interval and harm-bound gates.


def rows_for(cell, values):
    achieved = values["achieved"]
    rows = [dict(label=rf"Cell {cell} ({values['jobs']:,} job-weeks)", header=True)]
    if achieved["point"] is None:
        rows.append(dict(label="E-class, achieved", indent=True, undefined="empty denominator"))
    else:
        rows.append(dict(label="E-class, achieved", indent=True, marks=[("dot", achieved["point"])],
                         interval=achieved["reduction_interval"]))
    for rung in values["ceiling"]["rungs"]:
        if rung["saving"] > rung["dual_bound"] + 1e-9:
            raise ValueError(f"cell {cell} {rung['menu']}: feasible saving exceeds its dual bound")
        rows.append(dict(label=rung["label"], indent=True,
                         marks=[("tick", rung["dual_bound"]), ("dot", rung["saving"])]))
    return rows


def render(path, release):
    path = Path(path)
    if not path.exists():
        if release:
            raise FileNotFoundError(f"release build: ladder data {path} is missing")
        return placeholder("Development hindsight ladder")
    data = json.loads(path.read_text())
    if data.get("contrast") != CONTRAST or set(data["cells"]) - {"a", "b", "c"}:
        raise ValueError(f"{path}: not development ladder data for cells a-c")
    rows = []
    for cell in sorted(data["cells"]):
        rows.extend(rows_for(cell, data["cells"][cell]))
    lines = [f"% development hindsight ladder, cells {', '.join(sorted(data['cells']))}"]
    for cell, values in sorted(data["cells"].items()):
        lines.append(f"% cell {cell}: decision {values['achieved']['decision']['sha256']} "
                     f"ceiling {values['ceiling']['source']['sha256']}")
        for rung in values["ceiling"]["rungs"]:
            lines.append(f"%   {rung['menu']}: feasible {100*rung['saving']:.2f}% bound {100*rung['dual_bound']:.2f}%")
    return lines + plot(rows, REFERENCES, TITLE, legend=LEGEND)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data")
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args(argv)
    try:
        lines = render(args.data, args.release)
    except (OSError, ValueError, KeyError) as error:
        print(f"ladder.py: {error!r}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
