"""Descriptive tally of E-class issue-time decisions on development cells (never d-h).

From an issue journal (issues.ndjson or issues.ndjson.zst, written by run.py's issue_archive) it counts, at
the confirmatory issue week, how often E-class nominates a variant other than Autopilot-style, why each
nomination was accepted or vetoed (run.class_choice reasons), and in how many jobs the issued E-class
schedule differs from Autopilot-style's. Joined with the closed ledger through amended_eval.load (the
evaluator's matured cohort), it decomposes the aggregate reservation difference R_AP - R_E-class into the
jobs whose issued schedule differs and the jobs whose schedule is identical, and checks that the per-cell
reduction equals the evaluator's point when a decision record is given.

Binding: before counting, the journal is bound to the ledger's replay (replay_evidence, read_journal). It must
be the issues journal named by the replay's summary.json in the ledger's directory (or that file compressed by
compress-cold.sh), the summary must describe this ledger, and every issue record must match a ledger record's
issued schedules and class_rule, one for one. With --cold-digests, a .zst journal's decompressed sha256 must equal
the digest recorded before compression. Any mismatch exits 3 without output.

Development only, descriptive: it reopens no tuning and makes no causal claim. Job identifiers are not
written to the output.

Usage (from experiments/one-report-google2019):
    python3 -B analysis/eclass_tally.py --journal ISSUES --ledger LEDGER [--decisions DECISIONS.json]
        [--cold-digests .state/cold-files.sha256] --cell a --out TALLY.json
"""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
EXPERIMENT = HERE.parent
sys.path.insert(0, str(EXPERIMENT))

import amended_eval  # noqa: E402
import stats  # noqa: E402
from trace import time_at  # noqa: E402

from cell_intervals import REFUSED, Refused, revision, same, write_atomic  # noqa: E402

AP = "Autopilot-style"
METHOD = amended_eval.METHOD["cpu"]
SEALED = set("defgh")


def journal_lines(path, hasher):
    """Raw lines of a (possibly zstd-compressed) journal; hasher sees the decompressed bytes."""
    if str(path).endswith(".zst"):
        proc = subprocess.Popen(["zstd", "-dc", str(path)], stdout=subprocess.PIPE)
        try:
            for raw in proc.stdout:
                hasher.update(raw)
                yield raw
        finally:
            proc.stdout.close()
            if proc.wait() != 0:
                raise Refused(f"zstd failed on {path}")
    else:
        with open(path, "rb") as handle:
            for raw in handle:
                hasher.update(raw)
                yield raw


def fingerprint(issued, class_rule):
    """Per-record binding: the issued schedules and the E-class decision, as both files record them."""
    return sha256(json.dumps(dict(issued=issued, class_rule=class_rule), sort_keys=True,
                             separators=(",", ":")).encode()).digest()


def replay_evidence(journal, ledger, cell):
    """The replay's completion evidence: its summary.json, which names the journals run.py wrote beside the ledger.

    No journal digest was recorded when the development replays ran, so the binding is (1) by location and name
    (the journal is the summary's issues journal in the ledger's directory, or that file compressed losslessly by
    .state/compress-cold.sh as NAME.zst) and (2) by content, record for record, in read_journal. The summary must
    describe this ledger: CPU, this one cell, and its scored jobs equal the ledger's closed jobs at its last issue
    (the rule of .state/audit-launch/replay-complete.py)."""
    ledger, journal = Path(ledger).resolve(), Path(journal).resolve()
    summary_path = ledger.parent / "summary.json"
    if not summary_path.is_file():
        raise Refused(f"{ledger.parent}: no summary.json (replay completion evidence)")
    summary = json.loads(summary_path.read_text())
    name = (summary.get("journals") or {}).get("issues")
    if not name or Path(name).name != name:
        raise Refused(f"{summary_path}: names no issues journal")
    if journal not in (ledger.parent / name, ledger.parent / (name + ".zst")):
        raise Refused(f"{journal} is not the issues journal {name} of the replay that wrote {ledger}")
    if summary.get("resource") != "cpu":
        raise Refused(f"{summary_path}: resource {summary.get('resource')}, not cpu")
    for key in ("input_audit", "cell_exposure_share"):
        if set(summary.get(key) or {}) != {cell}:
            raise Refused(f"{summary_path}: {key} cells {sorted(summary.get(key) or {})}, not [{cell}]")
    records, closed, label, last = {}, set(), None, None
    with open(ledger) as handle:
        for line in handle:
            entry = json.loads(line)
            key = (entry["cell"], entry["id"], entry["issue"])
            if entry["cell"] != cell or key in records:
                raise Refused(f"{ledger}: record of another cell or repeated key")
            if label is None:
                label = entry["label"]
            elif entry["label"] != label:
                raise Refused(f"{ledger}: mixed labels")
            records[key] = fingerprint(entry["issued"], (entry.get("audit") or {}).get("class_rule"))
            if entry["disposition"] == "closed":
                closed.add(key)
            last = entry["issue"] if last is None else max(last, entry["issue"])
    scored = {(c, i) for c, i, issue in closed if issue == last}
    if scored != {(r["cell"], r["id"]) for r in summary.get("metrics") or []}:
        raise Refused(f"{summary_path}: scored jobs differ from the ledger's closed jobs at its last issue")
    evidence = dict(summary=dict(path=str(summary_path), sha256=amended_eval.digest(summary_path)),
                    summary_input_sha256=summary.get("input_sha256"), label=label, ledger_records=len(records),
                    summary_scored_jobs=len(scored), journal_name=name)
    return evidence, records, label


def read_journal(path, cell, records, label, cold_digest=None):
    """{job id: decision} for E-class issues at the confirmatory week, plus abstain count, after binding the
    journal to the ledger record for record: exactly one issue record per ledger key (any week), whose issued
    schedules and class_rule equal the ledger's; abstains only on keys without a ledger record; same label."""
    week = time_at(amended_eval.ISSUE_WEEK)
    decisions, abstains, other_cells = {}, 0, Counter()
    issued_keys = set()
    hasher = sha256()
    for raw in journal_lines(path, hasher):
        entry = json.loads(raw)
        if entry["cell"] != cell:
            other_cells[entry["cell"]] += 1
            continue
        key = (entry["cell"], entry["id"], entry["issue"])
        if entry.get("label") != label:
            raise Refused(f"{path}: journal label {entry.get('label')!r} differs from the ledger's {label!r}")
        if entry["action"] == "abstain":
            if key in records:
                raise Refused(f"{path}: abstains on a key the ledger scores")
            if entry["issue"] == week:
                abstains += 1
            continue
        if entry["action"] != "issue":
            raise Refused(f"{path}: unexpected action {entry['action']!r}")
        if key not in records or key in issued_keys:
            raise Refused(f"{path}: issue record without a ledger record, or repeated")
        issued_keys.add(key)
        if fingerprint(entry["issued"], entry.get("class_rule")) != records[key]:
            raise Refused(f"{path}: issued schedules or class_rule differ from the ledger record")
        if entry["issue"] != week:
            continue
        rule = entry.get("class_rule")
        if rule is None:
            raise Refused(f"{path}: issue entry without class_rule (not an E-class journal)")
        issued = entry["issued"]
        decisions[entry["id"]] = dict(nominee=rule["nominee"], choice=rule["choice"], reason=rule["reason"],
                                      differs=issued[METHOD] != issued[AP])
    if other_cells:
        raise Refused(f"{path}: holds records of other cells {sorted(other_cells)}")
    if issued_keys != set(records):
        raise Refused(f"{path}: lacks the issue record of {len(set(records) - issued_keys)} ledger records")
    digest = hasher.hexdigest()
    if cold_digest is not None and digest != cold_digest:
        raise Refused(f"{path}: decompressed sha256 {digest} differs from the recorded {cold_digest}")
    return decisions, abstains, dict(journal_sha256_uncompressed=digest, issue_records=len(issued_keys),
                                     cold_digest_checked=cold_digest is not None)


def cold_digest(journal, cold_file):
    """The pre-compression sha256 that .state/compress-cold.sh recorded for JOURNAL (NAME.zst -> NAME)."""
    if cold_file is None or not str(journal).endswith(".zst"):
        return None
    original = Path(str(Path(journal).resolve())[:-len(".zst")])
    found = []
    for line in Path(cold_file).read_text().splitlines():
        digest, _, name = line.partition("  ")
        if name and Path(name).resolve() == original:
            found.append(digest)
    if len(found) != 1:
        raise Refused(f"{cold_file}: {len(found)} records for {original}")
    return found[0]


def tally(decisions, abstains, cohort):
    nominated = {i: d for i, d in decisions.items() if d["nominee"] != AP}
    reasons = Counter(d["reason"] for d in decisions.values())
    reasons_nominated = Counter(d["reason"] for d in nominated.values())
    accepted = reasons_nominated["own accepted"]
    vetoed = reasons_nominated["own veto"]
    issues = dict(
        issued=len(decisions), abstained=abstains,
        nominee_not_ap=len(nominated), nominee_not_ap_share=len(nominated)/len(decisions),
        nominees=dict(Counter(d["nominee"] for d in nominated.values())),
        reasons_all=dict(reasons), reasons_when_nominated=dict(reasons_nominated),
        accepted=accepted, vetoed=vetoed,
        veto_share_of_nominations=vetoed/len(nominated) if nominated else None,
        veto_share_of_tested=vetoed/(accepted + vetoed) if accepted + vetoed else None,
        issued_differs=sum(d["differs"] for d in decisions.values()),
        issued_differs_without_acceptance=sum(d["differs"] and d["reason"] != "own accepted"
                                              for d in decisions.values()),
        accepted_but_identical=sum(not d["differs"] and d["reason"] == "own accepted"
                                   for d in decisions.values()),
    )
    # Reservation decomposition on the evaluator's matured cohort (exact Fractions, reported as floats).
    missing = [i for i, _ in cohort if i not in decisions]
    if missing:
        raise Refused(f"{len(missing)} cohort jobs have no week-{amended_eval.ISSUE_WEEK} journal issue")
    groups = defaultdict(lambda: dict(jobs=0, ap=Fraction(0), delta=Fraction(0), gain=Fraction(0),
                                      loss=Fraction(0)))
    by_nominee = defaultdict(lambda: dict(jobs=0, delta=Fraction(0)))
    deltas = []
    for ident, result in cohort:
        d = decisions[ident]
        r_ap, r_m = stats.reservation(result[AP]), stats.reservation(result[METHOD])
        delta = r_ap - r_m
        key = "differs" if d["differs"] else "identical"
        g = groups[key]
        g["jobs"] += 1
        g["ap"] += r_ap
        g["delta"] += delta
        g["gain" if delta > 0 else "loss"] += delta
        if d["differs"]:
            by_nominee[d["nominee"]]["jobs"] += 1
            by_nominee[d["nominee"]]["delta"] += delta
            deltas.append(delta)
    total_ap = sum(g["ap"] for g in groups.values())
    total_delta = sum(g["delta"] for g in groups.values())
    if groups["identical"]["delta"] != 0:
        raise Refused(f"identical issued schedules differ in reservation by {float(groups['identical']['delta'])}")
    deltas.sort(key=abs, reverse=True)
    top = lambda k: float(sum(deltas[:k])/total_delta) if total_delta else None  # noqa: E731
    reservation = dict(
        cohort_jobs=len(cohort), ap_reservation_cpu_hours=float(total_ap),
        delta_cpu_hours=float(total_delta), reduction=float(total_delta/total_ap) if total_ap else None,
        groups={k: dict(jobs=g["jobs"], ap_reservation_share=float(g["ap"]/total_ap),
                        delta_cpu_hours=float(g["delta"]), gain_cpu_hours=float(g["gain"]),
                        loss_cpu_hours=float(g["loss"]),
                        share_of_delta=float(g["delta"]/total_delta) if total_delta else None)
                for k, g in groups.items()},
        differs_by_nominee={k: dict(jobs=v["jobs"], delta_cpu_hours=float(v["delta"]),
                                    reduction_points=float(100*v["delta"]/total_ap))
                            for k, v in sorted(by_nominee.items())},
        largest_abs_contributions_over_net_delta={f"top{k}": top(k) for k in (1, 5, 10, 20)},
    )
    return dict(issues=issues, reservation=reservation)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--journal", required=True)
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--cell", required=True)
    parser.add_argument("--decisions")
    parser.add_argument("--cold-digests", help="compress-cold.sh digest list, to check a .zst journal's original bytes")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        if args.cell in SEALED:
            raise Refused(f"cell {args.cell} is sealed")
        evidence, records, label = replay_evidence(args.journal, args.ledger, args.cell)
        decisions, abstains, binding = read_journal(args.journal, args.cell, records, label,
                                                    cold_digest(args.journal, args.cold_digests))
        evidence.update(binding)
        data = amended_eval.load(args.ledger, "cpu", cells={args.cell})
        if not data:
            raise Refused(f"{args.ledger}: no closed entries for cell {args.cell}")
        result = tally(decisions, abstains, [(i, rec.result) for _, i, rec in data])
        verified = None
        if args.decisions:
            record = json.loads(Path(args.decisions).read_text())
            (row,) = [c for c in record["contrasts"] if c["contrast"] == f"cpu/{METHOD}-{AP}"]
            if record["inputs"]["cpu"]["sha256"] != amended_eval.digest(args.ledger):
                raise Refused("decision record was computed from a different ledger")
            if not same(result["reservation"]["reduction"], row["per_cell"][args.cell][0]):
                raise Refused(f"reduction {result['reservation']['reduction']} differs from the "
                              f"evaluator's {row['per_cell'][args.cell][0]}")
            verified = dict(path=str(args.decisions), sha256=amended_eval.digest(args.decisions),
                            reduction_matches_per_cell=True)
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return REFUSED
    record = dict(kind="E-class issue-time tally (development, descriptive)", cell=args.cell,
                  issue_week=amended_eval.ISSUE_WEEK, method=METHOD, comparator=AP,
                  inputs=dict(journal=dict(path=str(args.journal), sha256=amended_eval.digest(args.journal)),
                              ledger=dict(path=str(args.ledger), sha256=amended_eval.digest(args.ledger))),
                  replay_binding=evidence, decisions=verified,
                  code_sha256={"analysis/eclass_tally.py": amended_eval.digest(Path(__file__).resolve()),
                               "amended_eval.py": amended_eval.digest(EXPERIMENT/"amended_eval.py"),
                               "stats.py": amended_eval.digest(EXPERIMENT/"stats.py"),
                               "run.py": amended_eval.digest(EXPERIMENT/"run.py")},
                  revision=revision(), **result)
    write_atomic(Path(args.out), record)
    print(json.dumps(dict(cell=args.cell, **result), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
