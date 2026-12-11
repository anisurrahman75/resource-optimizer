"""Input-only eligibility and measurement accounting for every exported job."""
from collections import Counter
import json
from pathlib import Path
import pickle
from types import SimpleNamespace

from resources import PROFILE
from policies import Forecast, GRID, ZONES
from trace import ORIGIN, frequency_hours, identities, initial, matured_outcome, time_at, week


def scaling(job, cutoff):
    values = [(r[0], r[4]) for r in job.meta if r[0] <= cutoff and r[4] is not None]
    if values:
        latest = max(t for t, _ in values)
        modes = {v for t, v in values if t == latest}
        if len(modes) == 1:
            return modes.pop()
    return None


def outside_closes(job):
    counts = Counter()
    for instance in job.instances():
        for after, through in ((-2**63, ORIGIN-1), (time_at(4), 2**63-1)):
            for window in job.readings(instance, after, through):
                start, end = window[:2]
                copies = job.multiplicities.get((instance, window), 1)
                counts["input_rows"] += copies
                counts["input_us"] += copies * max(0, end-start)
                if start < time_at(4) < end:
                    counts["before_final_close_us"] += time_at(4)-start
    return dict(counts)


def inspect_job(job, development, zone, shorter, full_hours):
    # Object lifetimes (Codex, .state/codex/b-chain-replan.out, 2026-12-11): the closed week, its forecast and the
    # matured week are never held together, and nothing is carried into the next iteration. Each object is reduced
    # to the scalars the record needs and released before the next is built. Same values and arithmetic as before:
    # matured_outcome reads only the closed week's start, and the issue block needs only this week and `closed`.
    issues = {}
    weeks = []
    closed = paired = dev_closed = False
    for t in range(4):
        w = week(job, t, shorter=shorter)
        hours = len(frequency_hours(w)) if full_hours else len(w.peaks)
        feedback_eligible = w.covered and hours > 0
        if t == 2 and t in issues:
            closed = issues[t]["eligible"] and feedback_eligible
        closed_fields = dict(running_us=w.running_us, observed_us=w.observed_us, instance_hours=len(w.peaks),
                             frequency_hours=hours)
        audit = dict(w.audit)
        issue = t+1
        if issue in ((1,) if development else (2, 3)):
            cutoff = time_at(issue)
            eligible = w.usable and (closed if issue == 3 else initial(job, cutoff) is not None)
            distinct = 0
            if eligible:
                forecast = Forecast(w, cutoff, zone)
                distinct = len({forecast.schedule(p) for p in GRID})
                del forecast
            next_issue = dict(eligible=eligible, distinct=distinct, vertical_scaling=scaling(job, cutoff))
        else:
            next_issue = None
        if t >= 2 and not development:
            start = SimpleNamespace(start=w.start)
            del w
            primary = matured_outcome(job, start, shorter)
            primary_hours = len(frequency_hours(primary)) if full_hours else len(primary.peaks)
        else:
            primary, primary_hours = w, hours
            del w
        evaluable = primary.covered and primary_hours > 0
        outcome_observed_us = primary.observed_us
        exposure = sum(float(x)*d for _,_,x,d in primary.pieces)
        del primary
        disposition = "lookback"
        if t in issues:
            eligible = issues[t]["eligible"]
            disposition = "closed" if eligible and evaluable else "lost" if eligible else "abstained"
            if t == 1:
                dev_closed = eligible and evaluable
            elif t == 3:
                paired = eligible and evaluable
        weeks.append(dict(running_us=closed_fields["running_us"], observed_us=closed_fields["observed_us"],
                          instance_hours=closed_fields["instance_hours"],
                          frequency_hours=closed_fields["frequency_hours"],
                          outcome_observed_us=outcome_observed_us,
                          excluded_at_close_us=outcome_observed_us-closed_fields["observed_us"],
                          **{f'{PROFILE.exposure_metric}_hours':exposure},
                          disposition=disposition, audit=audit))
        if next_issue is not None:
            issues[issue] = next_issue
    return dict(development=development, development_closed=dev_closed, closed=closed,
                update=issues.get(3, {}).get("eligible", False), paired=paired,
                outside_closes=outside_closes(job), weeks=weeks, issues=issues)


def _records(path):
    with open(path, "rb") as f:
        while True:
            try:
                yield pickle.load(f)
            except EOFError:
                return


class SpilledJobs:
    """Per-job diagnostics kept in a file rather than in memory, read back in id order.

    A full cell has about 4.4 million job ids; holding all their records as dicts passed the 34 GB
    memory cap of the cell a pilot. Iterating yields (id, record) with related/unrelated filled in,
    the same values the in-memory path stores."""
    def __init__(self, path, ids, logical, families, known):
        self.path, self.ids, self.logical, self.families, self.known = path, ids, logical, families, known
        self.count = 0

    def __len__(self):
        return self.count

    def __iter__(self):
        with open(self.path, "rb") as f:
            for _ in range(self.count):
                i, r = pickle.load(f)
                _relate(r, self.ids[i], self.logical, self.families, self.known)
                yield i, r


def _relate(r, ident, logical, families, known):
    key, family = ident
    r.update(related=logical[key]-int(r["closed"]) if key else 0,
             unrelated=known-families[family] if key else 0)


def write_diagnostics(path, obj):
    """The bytes stats.writejson would write for obj, with SpilledJobs values streamed record by record."""
    def dumps(value):
        return json.dumps(value, indent=2, sort_keys=True, default=float)
    def spilled(value):
        return isinstance(value, dict) and any(isinstance(v, SpilledJobs) or spilled(v) for v in value.values())
    def write(f, value, depth):
        if isinstance(value, SpilledJobs):
            entries = iter(value)
        elif spilled(value):
            entries = iter(sorted(value.items()))
        else:
            f.write(dumps(value).replace("\n", "\n" + "  "*depth))
            return
        first = True
        for key, item in entries:
            f.write(("{\n" if first else ",\n") + "  "*(depth+1) + dumps(key if isinstance(key, str) else str(key)) + ": ")
            write(f, item, depth+1)
            first = False
        f.write("{}" if first else "\n" + "  "*depth + "}")
    with open(path, "w") as f:
        write(f, obj, 0)
        f.write("\n")


def diagnostics(items, cells, pilot=False, shorter=False, full_hours=False, pdt=False, each=None, spill=None):
    """each(cell, inspect), when given, yields (id, inspect(id, job)) for every job of the cell in
    items() order, for example on several processes. With spill (a directory), the per-job records
    go to a file there and output[cell]["jobs"] is a SpilledJobs; write it with write_diagnostics."""
    output = {}
    for cell in cells:
        ids = identities(items(cell, metadata=True), cell, time_at(3))
        zone = "America/Los_Angeles" if pdt else ZONES[cell]
        def inspect(i, job):
            # development (training) jobs: even IDs in a pilot (cell a, or one b/c cell in a transfer check);
            # otherwise all of b and c (unchanged for every earlier caller: their pilots replay only cell a)
            return inspect_job(job, i%2 == 0 if pilot else cell in "bc", zone, shorter, full_hours)
        source = (((i, inspect(i, job)) for (_, i), job in items(cell)) if each is None
                  else each(cell, inspect))
        metric = PROFILE.exposure_metric
        families, logical, known = Counter(), Counter(), 0
        exposure_terms, used_terms = [], []
        paired = population = eligible = development_eligible = 0
        totals = [Counter() for t in range(4)]
        jobs = {} if spill is None else None
        if spill is not None:
            path = Path(spill)/f"diagnostics-{cell}.pickle"
            out = open(path, "wb")
            last = None
        for i, r in source:
            if r["closed"] and ids[i][0]:
                known += 1
                families[ids[i][1]] += 1
                logical[ids[i][0]] += 1
            if not r["development"]:
                population += 1
                exposure_terms.append(r["weeks"][3][f"{metric}_hours"])
                if r["paired"]:
                    used_terms.append(r["weeks"][3][f"{metric}_hours"])
                paired += r["paired"]
                eligible += r['issues'].get(2,{}).get('eligible',False)
            development_eligible += r["development_closed"]
            for t in range(4):
                totals[t].update(r["weeks"][t]["audit"])
            if spill is None:
                jobs[i] = r
            else:
                if last is not None and not i > last:
                    raise ValueError("spilled diagnostics need job ids in increasing order")
                pickle.dump((i, r), out, protocol=pickle.HIGHEST_PROTOCOL)
                last = i
        if spill is None:
            for i, r in jobs.items():
                _relate(r, ids[i], logical, families, known)
        else:
            out.close()
            count = sum(1 for _ in _records(path))
            jobs = SpilledJobs(path, ids, logical, families, known)
            jobs.count = count
        exposure = sum(exposure_terms)
        used = sum(used_terms)
        totals = [dict(counts) for counts in totals]
        output[cell] = dict(resource=PROFILE.name, unit=PROFILE.unit, jobs=jobs, audit_by_week=totals,
                            development_eligible=development_eligible,
                            paired_jobs=paired, total_jobs=population, eligible_jobs=eligible,
                             paired_job_share=paired/population if population else None,
                            **{f"paired_{metric}_hours":used, f"total_{metric}_hours":exposure,
                               f"candidate_paired_{metric}_share":used/exposure if exposure else None,
                               f"paired_{metric}_share":None})
    return output
