"""Project paired ratio estimators from the cell-a pilot to the fixed confirmation cells d-h.

Two projections:
  projection          LEGACY: grid E versus P, the protected protocol.py pilot report (precision.md). Descriptive
                      since the amendment (research/design/amendment-autopilot-primary.md); not the confirmatory test.
  primary_projection  The sole confirmatory contrast, CPU E-class versus shared Autopilot-style, on the amended
                      evaluator's matured cohort (amended_eval.load: issue week 3, closed) with the 10% point
                      criterion and the CPU harm limits. cpu_protocol.py writes it and binds it in the freeze.
"""
import csv
import json
from decimal import Decimal
from math import ceil, hypot, sqrt
from statistics import NormalDist, mean, stdev

from fractions import Fraction
from pathlib import Path
from resources import PROFILE, PROFILES
from trace import HOUR, time_at

ENDPOINTS = ("Capacity reduction", "Excess shortfall frequency",
             "Volume (E − 1.10 P) / observed time", "Additional changes")


def dispersion(ledger):
    pairs = []
    with ledger.open() as stream:
        for line in stream:
            row = json.loads(line)
            if row.get("resource",PROFILE.name)!=PROFILE.name or row.get("unit",PROFILE.unit)!=PROFILE.unit:
                raise ValueError("pilot ledger resource differs")
            if row["cell"] != "a":
                raise ValueError("dispersion requires the isolated pilot")
            if row["issue"] != time_at(3) or row["disposition"] != "closed":
                continue
            e, p = (row["issued_scores"][method] for method in ("E", "P"))
            def volume(s):
                if s.get("volume_cpu_us") is not None:
                    return Fraction(s["volume_cpu_us"])/HOUR
                return Fraction(str(s["v"]))
            observed = (Fraction(p["observed_us"],HOUR) if p.get("observed_us") is not None
                        else Fraction(str(p["time"])))
            excess = (10*volume(e)-11*volume(p))/10
            def reserved(s):
                return Fraction(s["reservation_us"])/HOUR if s.get("reservation_us") is not None else Fraction(str(s["r"]))
            values = ((reserved(p) - reserved(e), reserved(p)), (e["hits"] - p["hits"], p["count"]),
                      (excess, observed), (e["changes"] - p["changes"], 1))
            pairs.append((-row["audit"]["prior_exposure"], row["id"], values))
    if not pairs:
        raise ValueError("no paired pilot closures at day 28")
    pairs.sort()
    trimmed = pairs[ceil(.1*len(pairs)):]
    return dict(resource=PROFILE.name,unit=PROFILE.unit,collections=len(pairs), endpoints=ratio_dispersion(pairs),
                trimmed_collections=len(trimmed), trimmed_endpoints=ratio_dispersion(trimmed))


def ratio_dispersion(pairs, names=ENDPOINTS):
    estimates = {}
    for index, name in enumerate(names):
        terms = [values[index] for _, _, values in pairs]
        denom = mean(y for _, y in terms) if terms else 0
        point = mean(x for x, _ in terms)/denom if denom else None
        # Paired ratio influence, in endpoint units per sampled collection.
        sd = stdev((a-point*b)/denom for a,b in terms) if denom and len(terms)>1 else None
        estimates[name] = dict(point=float(point) if point is not None else None, sd=sd)
    return estimates


def planned_sizes(funnels, resource=''):
    """The day-28 proxy-eligible count of each confirmation cell, from the planning funnels."""
    sizes = {}
    for cell in "defgh":
        with (funnels/cell/resource/"funnel.csv").open() as f:
            counts = [Decimal(row["count"]) for row in csv.DictReader(f)
                      if row["stage"] == "proxy_eligible_days7_28" and row["cell"] == cell]
        if len(counts)!=1 or counts[0]<=0 or counts[0]!=int(counts[0]):
            raise ValueError(f"missing or invalid day-28 proxy count for {cell}")
        sizes[cell] = int(counts[0])
    return sizes


def projection(pilot, funnels, resource=''):
    sizes = planned_sizes(funnels, resource)
    scale = sqrt(sum(1/n for n in sizes.values())) / len(sizes)
    kept = [n-ceil(.1*n) for n in sizes.values()]
    trimmed_scale = sqrt(sum(1/n for n in kept))/len(kept) if all(kept) else None
    z = NormalDist().inv_cdf
    table = ["# LEGACY: projected day-28 precision for grid E versus P", "",
             "Legacy descriptive report from the protected pilot. It is not the confirmatory contrast: the planning "
             "projection for CPU E-class versus shared Autopilot-style is cpu_protocol.py precision "
             "(results/cpu/pilot-a-primary/precision.md), bound in the CPU-scope freeze.", "",
             f"Pilot paired collections: {pilot['collections']}. Planned proxy counts: " +
             ", ".join(f"{c}={n}" for c,n in sizes.items()) + ".", "",
             "| Endpoint | Quantity | All pairs | Largest decile removed | Shared shock scenario | Registered margin |",
             "|---|---|---:|---:|---:|---:|"]
    for index, name in enumerate(ENDPOINTS):
        sd = pilot["endpoints"][name]["sd"]
        capacity = index == 0
        factor = z(.975)+z(.8) if capacity else z(.95)
        unit = (" pp", " pp", f" {PROFILE.unit}", " changes/week")[index]
        def width(influence_sd, multiplier):
            if influence_sd is None or multiplier is None:
                return "unavailable"
            return f"{factor*multiplier*influence_sd*(100 if index<2 else 1):.5g}{unit}"
        trimmed_sd = pilot["trimmed_endpoints"][name]["sd"]
        trimmed = width(trimmed_sd, trimmed_scale)
        margin = (f"{100*PROFILE.min_reduction:g} pp", f"{100*PROFILE.harm_limits[0]:g} pp", f"0 {PROFILE.unit}", "1 change/week")[index]
        quantity = "80% power MDE" if capacity else "One-sided 95% half-width"
        table.append(f"| {name} | {quantity} | {width(sd, scale)} | {trimmed} | {width(sd, hypot(scale,.1))} | {margin} |")
    table += ["", "Normal approximation using pilot paired ratio influence SDs and equal cell weights. "
              "Capacity uses a two-sided 5% test against zero. The registered point threshold applies separately. "
              "The projection assumes independent collections, pilot-like dispersion and all proxy jobs surviving. "
              "The trimmed projection drops the top 10% by prior exposure. The illustrative shock adds an independent "
              "common-week shift with SD equal to 10% of the full pilot influence SD across all cells. "
              "Attrition can widen the intervals. Shared week shocks and between-cell variation cannot be estimated "
              "from cell a. Zero empirical spread indicates no observed pilot variation."]
    return "\n".join(table)+"\n"


# ---------------------------------------------------------------------------------------------------------------
# The sole confirmatory contrast (amendment 2026-12-13): CPU E-class versus shared Autopilot-style.

PRIMARY_RESOURCE = "cpu"
# Assumed, not estimated: the SD of a common-week shift shared by all cells, as a fraction of the full pilot
# influence SD. Cell a cannot estimate shared week shocks, so this is a stress scenario only.
SHOCK_FRACTION = .1


def primary_endpoints(method, comparator):
    return ("Capacity reduction", "Excess shortfall frequency",
            f"Volume ({method} − 1.10 {comparator}) / observed time", "Additional changes")


def primary_dispersion(ledger, prior_exposure=None, cell="a"):
    """Paired ratio influence SDs of the four primary endpoints on cell a's matured cohort.

    The cohort and the paired vectors are those of the amended evaluator (amended_eval.load, stats.paired_vector),
    so each point equals stats.compare's single-cell point for the primary contrast. The trimmed variant removes
    the top decile by prior exposure, as the legacy dispersion does; it changes the estimand and the sample size."""
    import amended_eval
    from stats import paired_vector
    method, comparator = amended_eval.METHOD[PRIMARY_RESOURCE], amended_eval.SEQUENCE[0][1]
    if amended_eval.SEQUENCE[0][0] != PRIMARY_RESOURCE:
        raise ValueError("the confirmatory contrast is no longer CPU")
    if prior_exposure is None:
        prior_exposure = {}
        with Path(ledger).open() as stream:
            for line in stream:
                row = json.loads(line)
                if row["issue"] == time_at(amended_eval.ISSUE_WEEK) and row["disposition"] == "closed":
                    prior_exposure[(row["cell"], row["id"])] = row["audit"]["prior_exposure"]
    pairs = []
    for where, ident, rec in amended_eval.load(ledger, PRIMARY_RESOURCE):
        if where != cell:  # the formal report uses cell a only; other cells are for development checks
            raise ValueError("dispersion requires the isolated pilot" if cell == "a" else f"ledger holds cell {where}")
        if method not in rec.result or comparator not in rec.result:
            raise ValueError(f"pilot entry {ident} lacks {method} or {comparator}")
        ra, rb, dhits, count, va, vb, observed, dchanges, one = paired_vector(rec.result[method], rec.result[comparator])
        values = ((rb - ra, rb), (Fraction(dhits), Fraction(count)), ((10*va - 11*vb)/10, observed),
                  (Fraction(dchanges), Fraction(one)))
        pairs.append((-prior_exposure[(where, ident)], ident, values))
    if not pairs:
        raise ValueError("no paired pilot closures at day 28")
    pairs.sort()
    trimmed = pairs[ceil(.1*len(pairs)):]
    names = primary_endpoints(method, comparator)
    cpu = PROFILES[PRIMARY_RESOURCE]
    return dict(resource=cpu.name, unit=cpu.unit, cell=cell, contrast=f"{cpu.name}/{method}-{comparator}", method=method,
                comparator=comparator, issue_week=amended_eval.ISSUE_WEEK, rule_revision=amended_eval.RULE_REVISION,
                min_reduction=str(amended_eval.SEQUENCE[0][2]), harm_limits=list(cpu.harm_limits),
                collections=len(pairs), endpoints=ratio_dispersion(pairs, names),
                trimmed_collections=len(trimmed), trimmed_endpoints=ratio_dispersion(trimmed, names))


def primary_projection(pilot, sizes, source="planning funnels (day-28 proxy-eligible counts)"):
    """Planning power of the confirmatory contrast on the equal-cell average over `sizes` (normal approximation).

    Capacity passes when the estimate is at least the minimum reduction and the two-sided 95% lower end is above
    zero; each harm passes when its one-sided 95% upper bound is at most its limit."""
    if not sizes or any(not isinstance(n, int) or n <= 0 for n in sizes.values()):
        raise ValueError("projection needs a positive integer count for every cell")
    nd = NormalDist()
    z, phi = nd.inv_cdf, nd.cdf
    k = len(sizes)
    scale = sqrt(sum(1/n for n in sizes.values()))/k
    kept = [n-ceil(.1*n) for n in sizes.values()]
    trimmed_scale = sqrt(sum(1/n for n in kept))/k if all(kept) else None
    minimum = float(Fraction(pilot["min_reduction"]))
    limits = [None, *map(float, pilot["harm_limits"])]
    names = list(pilot["endpoints"])
    unit = pilot["unit"]
    shown = (100, 100, 1, 1)
    units = (" pp", " pp", f" {unit}", " changes/week")
    def fmt(x, i):
        return "unavailable" if x is None else f"{x*shown[i]:.5g}{units[i]}"
    def se(sd, multiplier):
        return None if sd is None or multiplier is None else sd*multiplier
    def capacity_threshold(full):
        return None if full is None else max(minimum, z(.975)*full)
    def capacity_pass(true, full):
        """P(point >= threshold) when the true reduction is `true`; with zero SE the point is the true value."""
        if true is None or full is None:
            return None
        threshold = capacity_threshold(full)
        return float(true >= threshold) if full == 0 else phi((true - threshold)/full)
    def capacity_target(full):
        return None if full is None else capacity_threshold(full) + z(.8)*full
    shock_scale = hypot(scale, SHOCK_FRACTION)
    rows, probability = [], {}
    capacity_mde = shock_mde = None
    for i, name in enumerate(names):
        point, sd = pilot["endpoints"][name]["point"], pilot["endpoints"][name]["sd"]
        full = se(sd, scale)
        if i == 0:
            criterion = f"point ≥ {100*minimum:g}% and 95% lower end > 0"
            capacity_mde = capacity_target(full)
            shock_mde = capacity_target(se(sd, shock_scale))
            power = capacity_pass(point, full)
            target = f"true reduction ≥ {fmt(capacity_mde, i)}"
        else:
            criterion = f"one-sided 95% upper bound ≤ {fmt(limits[i], i)}"
            power = (None if full is None or point is None else
                     (float(point <= limits[i]) if full == 0 else phi((limits[i] - point)/full - z(.95))))
            target = "unavailable" if full is None else f"true excess ≤ {fmt(limits[i] - (z(.95)+z(.8))*full, i)}"
        probability[name] = power
        rows.append(f"| {name} | {fmt(point, i)} | {fmt(full, i)} | "
                    f"{fmt(se(pilot['trimmed_endpoints'][name]['sd'], trimmed_scale), i)} | "
                    f"{fmt(se(sd, shock_scale), i)} | {criterion} | {target} | "
                    f"{'unavailable' if power is None else f'{power:.3f}'} |")
    def joint(ps):
        if None in ps:
            return "unavailable"
        product = 1
        for p in ps:
            product *= p
        return (f"between {max(0., sum(ps) - (len(ps) - 1)):.3f} and {min(ps):.3f} "
                f"(Fréchet bounds; {product:.3f} if the endpoints were independent)")
    harms = [probability[n] for n in names[1:]]
    # The capacity marginal at its own threshold: 0.8 when the SE is positive, 1 when it is zero.
    at_mde = [capacity_pass(capacity_mde, se(pilot["endpoints"][names[0]]["sd"], scale)), *harms]
    table = [f"# Projected day-28 power for the confirmatory contrast: {pilot['contrast']}", "",
             f"Sole confirmatory test ({pilot['rule_revision']}). Pilot paired collections: {pilot['collections']} "
             f"(matured cohort, issue week {pilot['issue_week']}, closed). Projected cells and counts "
             f"({source}): " + ", ".join(f"{c}={n}" for c, n in sizes.items()) + ".", "",
             "| Endpoint | Pilot point | Projected SE: all pairs | Top decile by prior exposure removed "
             f"| Shared shock (assumed {100*SHOCK_FRACTION:g}% multiplier) "
             "| Pass criterion | 80% power at | Pass probability at the pilot point |",
             "|---|---:|---:|---:|---:|---|---|---:|", *rows, "",
             f"Joint pass probability (capacity criteria and all three harm bounds) at the pilot points: "
             f"{joint(list(probability.values()))}.",
             f"At a true reduction equal to the 80% power threshold, with pilot-like harms: {joint(at_mde)}.",
             f"Capacity-only 80% power threshold under the assumed shared shock ({100*SHOCK_FRACTION:g}% multiplier, "
             f"not estimated): true reduction ≥ {fmt(shock_mde, 0)}.", "",
             "Normal approximation using the pilot's paired ratio influence SDs and equal cell weights; planning only, "
             "not a test. The decision itself uses stats.compare's paired bootstrap (10,000 draws). The capacity "
             "threshold is the larger of the minimum reduction and 1.96 projected SEs; each harm passes when its "
             "estimate plus 1.645 projected SEs is within its limit. Pass probabilities treat the pilot point as the "
             "true value. The projection assumes independent collections, pilot-like dispersion and every proxy job "
             "surviving to day 28; attrition widens it. The \"top decile by prior exposure removed\" column drops the "
             "top 10% of collections by prior exposure in the pilot and in each projected cell. It changes the "
             "estimand (the reservation-weighted ratio without that decile) and the sample size, so it answers a "
             "different question and is not a conservative bound. A wider SE there is consistent with the remaining "
             "jobs carrying less information for the ratio; it does not show that the removed jobs are unimportant. "
             "The shared shock column is a stress "
             f"scenario: it adds an independent common-week shift with an assumed SD of {100*SHOCK_FRACTION:g}% of "
             "the full pilot influence SD. The multiplier is assumed, not estimated: shared week shocks and "
             "between-cell variation cannot be estimated from cell a."]
    return "\n".join(table)+"\n"


def main(argv=None):
    """Development use: project the primary contrast from a cell-a ledger with explicit illustrative sizes."""
    import argparse
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--cell", default="a", help="the ledger's single cell (development checks only)")
    parser.add_argument("--sizes", required=True, help="comma-separated cell=count")
    parser.add_argument("--source", default="illustrative sizes")
    parser.add_argument("--out", type=Path, required=True, help="new directory for dispersion.json and precision.md")
    args = parser.parse_args(argv)
    sizes = {c: int(n) for c, n in (item.split("=") for item in args.sizes.split(","))}
    pilot = json.loads(json.dumps(primary_dispersion(args.ledger, cell=args.cell), default=float))
    args.out.mkdir(parents=True)
    (args.out/"dispersion.json").write_text(json.dumps(pilot, indent=2, sort_keys=True)+"\n")
    (args.out/"precision.md").write_text(primary_projection(pilot, sizes, args.source))
    print(args.out)


if __name__ == "__main__":
    main()
