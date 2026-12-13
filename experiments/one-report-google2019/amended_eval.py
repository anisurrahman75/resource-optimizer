"""Amended decision rule (research/design/amendment-autopilot-primary.md).

protocol.py is protected, so this evaluator reads the closed ledgers it writes and produces the
authoritative decision record for the amended test sequence. Since the pre-freeze amendment of
2026-12-13 ("sole confirmatory test") the confirmatory sequence is:

    CPU E-class vs shared Autopilot-style  >=10% point, interval lower end > 0, three harm bounds (sole test)
    CPU E-class vs per-instance Autopilot  not_applicable: the locked E-class issues one shared level per job
    memory E vs memory Autopilot-style     >=10% point, interval lower end > 0, three harm bounds; only if memory
                                           is resumed (deferred 2026-12-05; without --memory it is not_applicable)

After the first applicable contrast that does not pass, every later applicable contrast is
not_reached. Disabled contrasts are not_applicable regardless of earlier results. Inference is
stats.compare unchanged (equal-cell average, paired bootstrap); only the gate differs, because
stats.gate_decision applies a minimum reduction only against P.

Descriptive contrasts (DESCRIPTIVE) are computed by stats.compare unchanged on the same paired cohort as the
primary (every closed, matured CPU entry of the requested cells), whatever the confirmatory result. They carry
estimates, intervals and harm bounds only: no gate status, no minimum, never not_reached.

    CPU E-class vs pooled-refresh, E-class vs matched-other  (the legacy grid freshness controls)
    CPU E-class vs Request, Autopilot-style vs Request       (initial request carried forward)
    CPU E-class vs VPA-style

Changes on 2026-12-13 (pre-freeze amendment "sole confirmatory test"):
  - SEQUENCE drops cpu refresh and cpu matched; they were secondary confirmatory contrasts reached only after
    the primary passed. They move to DESCRIPTIVE, with E-class vs Request, Autopilot-style vs Request and
    E-class vs VPA-style added there.
  - The record gains "descriptive" (a list, same per-contrast estimate fields as "contrasts" minus status,
    min_reduction and protected_gate_status) and "rule_revision". A descriptive contrast whose method or
    comparator is missing from any cohort entry is recorded with available=false and a reason, never computed
    on a smaller cohort. "contrasts" keeps its format and now lists only SEQUENCE (three entries instead of
    five); "primary", "rule", "cells", "inputs", "code_sha256" and "amendment_sha256" are unchanged.
  - stdout prints the descriptive rows after the sequence, labelled "descriptive".

Usage: python3 -B amended_eval.py --cpu LEDGER [--memory LEDGER] [--per-instance] [--cells a,b] --out FILE
"""
import argparse
from collections import defaultdict
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import stats
from policies import Score
from resources import PROFILES
from trace import time_at

HERE = Path(__file__).resolve().parent
AMENDMENT = HERE.parents[1]/"research"/"design"/"amendment-autopilot-primary.md"
AUTOPILOT_REDUCTION = Fraction(1, 10)
ISSUE_WEEK = 3          # issued at day 21, scored through day 28
PER_INSTANCE = "Autopilot-style-instance"
# The method under test: the locked shared CPU rule (run.CLASS_METHOD); memory keeps E.
METHOD = {"cpu": "E-class", "memory": "E"}
# Methods that issue one shared level per job: the per-instance contrast never applies to them.
SHARED_METHODS = frozenset({"E-class"})

RULE_REVISION = "2026-12-13-sole-confirmatory"

# Confirmatory. (resource, comparator, minimum point reduction, requires per-instance capability)
SEQUENCE = (
    ("cpu", "Autopilot-style", AUTOPILOT_REDUCTION, False),
    ("cpu", PER_INSTANCE, AUTOPILOT_REDUCTION, True),
    ("memory", "Autopilot-style", AUTOPILOT_REDUCTION, False),
)

# Descriptive, no gate. (resource, method, comparator), on the primary's cohort.
DESCRIPTIVE = (
    ("cpu", "E-class", "refresh"),
    ("cpu", "E-class", "matched"),
    ("cpu", "E-class", "Request"),
    ("cpu", "Autopilot-style", "Request"),
    ("cpu", "E-class", "VPA-style"),
)
ESTIMATES = ("point", "reduction_interval", "upper", "lower_harm", "per_cell", "leave_out", "totals", "undefined_draws")


def load(path, resource, issue_week=ISSUE_WEEK, cells=None):
    """Closed, scored ledger entries issued in the confirmatory week, as stats.compare input."""
    data, seen = [], set()
    with open(path) as handle:
        for line in handle:
            entry = json.loads(line)
            if entry["issue"] != time_at(issue_week):
                continue
            if entry["resource"] != resource:
                raise ValueError(f"{path}: {resource} ledger holds a {entry['resource']} entry")
            key = (entry["cell"], entry["id"])
            if key in seen:
                raise ValueError(f"{path}: duplicate entry {key} at issue week {issue_week}")
            seen.add(key)
            # The cohort is matured eligibility (stats.report: records with a matured result), not the
            # close-time feedback vector "scores": a straddling window can differ in either direction.
            if entry["disposition"] != "closed":
                continue
            if not entry["issued_scores"]:
                raise ValueError(f"{path}: closed entry {key} has no matured scores")
            if cells is not None and entry["cell"] not in cells:
                continue
            result = {m: Score(**s) for m, s in entry["issued_scores"].items()}
            data.append((entry["cell"], entry["id"], SimpleNamespace(result=result)))
    return data


def decide(result, min_reduction, profile):
    """Gate for one contrast. Same order as stats.gate_decision, with an explicit minimum."""
    point, ci = result["point"], result["reduction_interval"]
    lower, upper = result["lower_harm"], result["upper"]
    if point[0] is None or ci is None or None in lower or None in upper:
        return "inconclusive"
    limits = tuple(Fraction(str(x)) for x in profile.harm_limits)
    if any(x > limit for x, limit in zip(lower, limits)):
        return "excess_harm"
    if point[0] <= 0 or point[0] < min_reduction:
        return "point_criterion_unmet"
    if ci[0] <= 0 or any(x > limit for x, limit in zip(upper, limits)):
        return "inconclusive"
    return "passed"


def largest_job_sensitivity(data, comparator, method="E"):
    """Point estimate with the comparator's largest job removed from each cell (descriptive)."""
    groups = defaultdict(list)
    for cell, ident, rec in data:
        groups[cell].append(stats.paired_vector(rec.result[method], rec.result[comparator]))
    trimmed = {c: sorted(rows, key=lambda row: row[1])[:-1] for c, rows in groups.items()}
    emptied = sorted(c for c, rows in trimmed.items() if not rows)
    if emptied:  # a fixed-cell average with a missing cell is undefined, not a smaller average
        return dict(undefined=True, emptied_cells=emptied)
    return stats.estimate(trimmed)


def evaluate(ledgers, per_instance, draws, cells=None):
    """ledgers: {resource: path or None}. Returns the decision record without file digests."""
    loaded = {r: load(p, r, cells=cells) for r, p in ledgers.items() if p}
    if cells is not None:
        # A requested cell with no scored entry must stop the decision, never shrink the equal-cell average.
        for r, data in loaded.items():
            missing = set(cells) - {c for c, _, _ in data}
            if missing:
                raise ValueError(f"{r} ledger has no scored entries for requested cells {sorted(missing)}")
    contrasts, reached = [], True
    for resource, comparator, minimum, needs_capability in SEQUENCE:
        method = METHOD[resource]
        name = f"{resource}/{method}-{comparator}"
        if needs_capability and per_instance and method in SHARED_METHODS:
            contrasts.append(dict(contrast=name, status="not_applicable",
                                  reason=f"{method} issues one shared level per job"))
            continue
        if (needs_capability and not per_instance) or (resource == "memory" and not ledgers.get("memory")):
            contrasts.append(dict(contrast=name, status="not_applicable"))
            continue
        if not reached:
            contrasts.append(dict(contrast=name, status="not_reached"))
            continue
        data = loaded.get(resource)
        if not data or any(comparator not in rec.result or method not in rec.result for _, _, rec in data):
            contrasts.append(dict(contrast=name, status="unevaluable",
                                  reason="no ledger" if not data else f"{comparator} or {method} missing"))
            reached = False
            continue
        profile = PROFILES[resource]
        result = stats.compare(data, comparator, draws, method=method, profile=profile)
        status = decide(result, minimum, profile)
        contrasts.append(dict(contrast=name, method=method, status=status, min_reduction=minimum,
                              harm_limits=profile.harm_limits, collections=len(data),
                              protected_gate_status=result["gate_status"],
                              leave_largest_job=largest_job_sensitivity(data, comparator, method),
                              **{k: result[k] for k in ESTIMATES}))
        reached = status == "passed"
    return dict(rule="amendment-autopilot-primary", rule_revision=RULE_REVISION, issue_week=ISSUE_WEEK,
                draws=draws, seed=stats.SEED, per_instance_capability=per_instance, contrasts=contrasts,
                primary=contrasts[0]["status"], descriptive=describe(loaded, draws))


def describe(loaded, draws):
    """DESCRIPTIVE contrasts on the full cohort of their resource: estimates, intervals, harm bounds; no gate."""
    rows = []
    for resource, method, comparator in DESCRIPTIVE:
        name = f"{resource}/{method}-{comparator}"
        data = loaded.get(resource)
        if not data or any(comparator not in rec.result or method not in rec.result for _, _, rec in data):
            rows.append(dict(contrast=name, method=method, comparator=comparator, available=False,
                             reason="no ledger" if not data else f"{comparator} or {method} missing"))
            continue
        profile = PROFILES[resource]
        result = stats.compare(data, comparator, draws, method=method, profile=profile)
        rows.append(dict(contrast=name, method=method, comparator=comparator, available=True,
                         harm_limits=profile.harm_limits, collections=len(data),
                         leave_largest_job=largest_job_sensitivity(data, comparator, method),
                         **{k: result[k] for k in ESTIMATES}))
    return rows


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cpu", required=True)
    parser.add_argument("--memory")
    parser.add_argument("--per-instance", action="store_true",
                        help="the frozen CPU E issues per-instance levels")
    parser.add_argument("--draws", type=int, default=10000)
    parser.add_argument("--cells", help="comma-separated cells (default: all in the ledger)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    cells = set(args.cells.split(",")) if args.cells else None
    ledgers = dict(cpu=args.cpu, memory=args.memory)
    record = evaluate(ledgers, args.per_instance, args.draws, cells)
    record["cells"] = sorted(cells) if cells else "all"
    record["inputs"] = {r: dict(path=str(p), sha256=digest(p)) for r, p in ledgers.items() if p}
    record["code_sha256"] = {f: digest(HERE/f) for f in ("amended_eval.py", "stats.py", "policies.py", "resources.py")}
    record["amendment_sha256"] = digest(AMENDMENT) if AMENDMENT.exists() else None
    out = Path(args.out)
    if out.exists():
        raise FileExistsError(out)
    stats.writejson(out, record)
    for c in record["contrasts"]:
        point = c.get("point")
        print(c["contrast"], c["status"], f"reduction {float(point[0]):+.4f}" if point and point[0] is not None else "")
    for c in record["descriptive"]:
        point, ci = c.get("point"), c.get("reduction_interval")
        if not c["available"]:
            print(c["contrast"], "descriptive unavailable:", c["reason"])
            continue
        interval = f" [{float(ci[0]):+.4f}, {float(ci[1]):+.4f}]" if ci else ""
        print(c["contrast"], "descriptive",
              f"reduction {float(point[0]):+.4f}{interval}" if point[0] is not None else "reduction undefined")


if __name__ == "__main__":
    main()
