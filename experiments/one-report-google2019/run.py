#!/usr/bin/env python3
"""Replay P and all selectable baselines. JSON schedules remain untouched after issue."""
import argparse
from collections import defaultdict
from dataclasses import dataclass, field, replace
from contextlib import closing, contextmanager
from tempfile import TemporaryDirectory
from spool import Spool
from parallel_replay import Callback, Checkpoint, ordered, use_checkpoint
from diagnostics import diagnostics, scaling, write_diagnostics
from stats import transitions
from fractions import Fraction
from functools import cache
from math import log
from hashlib import sha256
import json
import os
import sys
from statistics import pstdev
from bisect import bisect_right
from pathlib import Path
from types import MappingProxyType

from policies import (LIBRARY, ZONES, Forecast, InstanceLevels, average, choose, external, score, shrink,
                      snap, track)
from resources import PROFILE, PROFILES, Profile
from trace import HOUR, frequency_hours, identities, initial, load_rows, time_at, week, matured_outcome

METHODS = ("P","E","E-fixedK","last-winner","refresh","matched","related","peer3",
           "matched-next","Q-grid","Q-cont","p95","p99","last-hour","Autopilot-style","VPA-style","Request")


TUNING_METHODS = ("P","E","refresh","matched")

# Locked shared CPU rule (amendment-autopilot-primary.md): a class choice from the frozen cell-a/t=2
# table, checked against the job's last closed report; shared Autopilot-style otherwise. The four
# library rules are also scored, as fixed frontier points.
AP = "Autopilot-style"
CLASS_METHOD = "E-class"
FROZEN = Path(__file__).resolve().with_name("frozen")/"freezecand.json"
FROZEN_SHA256 = "9f50101da3e9cc94410aa6d03f007b91247e4980bbc30279fc7fc241f922df41"


def methods(profile):
    return METHODS + tuple(LIBRARY) + (CLASS_METHOD,) if profile.name == "cpu" else METHODS


@cache
def frozen_rule():
    data = FROZEN.read_bytes()
    if sha256(data).hexdigest() != FROZEN_SHA256:
        raise ValueError(f"{FROZEN} differs from the locked rule")
    rule = json.loads(data)
    if rule["library"].keys() - {AP} != LIBRARY.keys():
        raise ValueError("frozen library differs from policies.LIBRARY")
    return rule, {(c["size"], c["replicas"]): c for c in rule["classes"]}


def class_choice(fc, history, previous):
    """E-class decision at issue: (method whose schedule is issued, reason, class, nominee)."""
    rule, table = frozen_rule()
    level = fc.external[AP][0]
    group = (bisect_right(rule["size_edges"], level*history.exposure),
             bisect_right(rule["replica_edges"], history.exposure/168))
    entry = table.get(group)
    nominee = entry["choice"] if entry else AP
    if previous is None:
        return AP, "first report", group, nominee
    if nominee == AP or rule["selected_caps"] is None:
        return AP, "class AP", group, nominee
    if nominee not in fc.external:
        return AP, "missing estimator", group, nominee
    scores = previous.close_scores
    if not scores or nominee not in scores or AP not in scores or not scores[AP].time or not scores[AP].count:
        return AP, "no usable closed report", group, nominee
    a, s = scores[AP], scores[nominee]
    hcap, vcap = rule["selected_caps"]
    own = ((s.r - a.r)/a.time, (s.hits - a.hits)/a.count, (s.v - vcap*a.v)/a.time)
    n0 = rule["own_report_n0"]
    dr, dh, vgap = [(n0*p + x)/(n0 + 1) for p, x in zip(entry["prior"], own)]
    if dr < 0 and dh <= hcap and vgap <= 0:
        return nominee, "own accepted", group, nominee
    return AP, "own veto", group, nominee


@dataclass(slots=True)
class FinalScores:
    result: dict


@dataclass
class Closed:
    start: float
    feature: tuple
    policy: dict
    sched: dict
    result: dict
    vector: dict
    forecast: Forecast
    actual: object
    metrics: dict
    close_scores: dict = field(default_factory=dict)
    outcome_vector: dict = field(default_factory=dict)
    excluded_us: int = 0
    ends: dict = field(default_factory=dict)
    grid_ends: dict = field(default_factory=dict)
    differs: dict = field(default_factory=dict)
    used: float = 0.


def evaluator(fc, truth, joint=False):
    @cache
    def base(schedule, start):
        return score(schedule, start, truth, fc.scale)

    @cache
    def evaluate(schedule, start, gamma):
        result = base(schedule, start)
        if joint:
            return replace(result, cost=result.r + gamma * result.changes)
        if gamma == PROFILE.gamma:
            return result
        cost = result.r / (float(fc.scale) * truth.exposure) + gamma * result.changes
        return replace(result, cost=cost)

    return lambda schedule, start, profile: evaluate(schedule, start, profile.gamma)


def issued_scores(truth, fc, schedules, starts, profile, evaluate):
    if not truth.covered or not truth.peaks:
        return {}, {}
    return ({p:evaluate(fc.schedule(p), starts["E"], profile).pair for p in profile.grid},
            {m:evaluate(schedules[m], starts[m], profile) for m in schedules})


def three_peers(candidates, families):
    seen = set()
    chosen = []
    for dist,j in candidates:
        fam = families[j][1]
        if fam not in seen:
            chosen.append((dist,j))
            seen.add(fam)
        if len(chosen)==3:
            break
    return chosen


def decide(i, prev, prior, p, pool, ids, spread, priors, profile=PROFILE):
    policy = dict.fromkeys(METHODS, p)
    info = {"refresh_frequency":{str(a):float(pool[a][0]) for a in profile.grid},
            "refresh_reports":len(prev)}
    rec = prev[i]
    xy = rec.feature
    source = {m:rec.vector for m in ("E","E-fixedK","last-winner")}
    source["refresh"] = pool
    matches = []
    if ids[i][0]:
        for j in prev:
            if i==j or not ids[j][0]:
                continue
            d = sum(((a-b)/s)**2 for a,b,s in zip(xy,prev[j].feature,spread) if s)
            matches.append((d,j))
    matches.sort()
    unrelated = [v for v in matches if ids[i][1]!=ids[v[1]][1]]
    peers = three_peers(unrelated,ids)
    relatives = [v for v in matches if ids[i][0]==ids[v[1]][0]]
    for m, chosen in (("matched",unrelated[:1]),("matched-next",unrelated[1:2]),("peer3",peers),("related",relatives[:1])):
        info[m] = [(j,d) for d,j in chosen]
        if chosen:
            source[m] = average([prev[j].vector for _,j in chosen])
        else:
            info[m+"_fallback"] = True
    info.update(family=ids[i][1], unrelated_count=len(unrelated), related_count=len(relatives),
                donor_age_hours={m:0 for m in ("matched","matched-next","related","peer3") if info[m]})
    for m,v in source.items():
        scorevec = shrink(prior,v,0 if m=="last-winner" else profile.n0)
        grid = tuple(a for a in profile.grid if m!="E-fixedK" or a[1]==p[1])
        policy[m],info[m+"_fallback"] = choose(scorevec,p,grid,profile)
        if m=="E":
            info["crossings"] = sum((scorevec[a][0]<=profile.eps)!=(prior[a][0]<=profile.eps) for a in profile.grid)
            info["rank_reversals"] = sum((prior[a][1]-prior[b][1])*(scorevec[a][1]-scorevec[b][1])<0
                                          for idx,a in enumerate(profile.grid) for b in profile.grid[:idx])
    for m in ("Q-grid","Q-cont"):
        q = track(priors[m],rec.close_scores[m].pair[0],profile)
        priors[m] = q
        policy[m] = (snap(q,profile) if m=="Q-grid" else q,p[1])
    return policy,info


def score_hindsight(rec, prevrec, profile, closed_score, matured_score):
    """The readout has access to outcomes. It owns no request history."""
    for evaluate, old_vector, results in (
            (matured_score, prevrec.outcome_vector, rec.result),
            (closed_score, prevrec.vector, rec.close_scores)):
        if not results or not old_vector:
            continue
        # Reservation and shortfall do not depend on the start, but changes do.
        candidates = {p:evaluate(rec.forecast.schedule(p),prevrec.grid_ends[p],profile)
                      for p in profile.grid}
        costs = {p:tuple((a+b)/2 for a,b in zip(old_vector[p],s.pair))
                 for p,s in candidates.items()}
        best,_ = choose(costs, profile=profile)
        results["O"] = candidates[best]
        if results is rec.result:
            rec.policy["O"] = best
            rec.metrics["O_start"] = prevrec.grid_ends[best]
            rec.metrics["O_path_starts"] = [prevrec.start, prevrec.grid_ends[best]]


def replay(jobs, pilot=True, archive=None, issue_archive=None, manifest=None,
           development=None, pdt=False, shorter=False, full_hours=False, cell="a"):
    """pilot: train on one development cell's even IDs and score its odd IDs (cell a; b or c for the
    pre-freeze transfer check). Otherwise the registered confirmation: fit b-c, score d-h."""
    if pilot and cell not in ("a", "b", "c") or not pilot and cell != "a":
        raise ValueError(f"replay does not take cell {cell}")
    if not pilot and not isinstance(jobs, Spool):
        raise ValueError("confirmation requires a verified export manifest")
    if not pilot:
        jobs.verify(manifest)
    return _replay_cohort(jobs, [PROFILE], cell if pilot else "bc", cell if pilot else "defgh",
                         1 if pilot else None, archive, issue_archive, development,
                         pdt, shorter, full_hours, split_cell=cell)[0]


@dataclass
class PolicyRun:
    profile: Profile
    compact: bool = False
    dev: list = field(default_factory=list)
    prior: dict = field(default_factory=dict)
    groups: dict = field(default_factory=lambda: defaultdict(list))
    pooled: tuple = ()
    prev: dict = field(default_factory=dict)
    pool: dict = field(default_factory=dict)
    today: dict = field(default_factory=dict)
    records: list = field(default_factory=list)
    coverage: list = field(default_factory=list)


def prior_group(job, mode, cutoff):
    column = {"user":1, "logical_name":2}.get(mode)
    if column is not None:
        values = {row[column] for row in job.meta if row[0] <= cutoff and row[column]}
        if len(values) == 1:
            return values.pop()


def last_level(schedule):
    return schedule.last() if isinstance(schedule, InstanceLevels) else schedule[-1]


def job_weight(banks):
    event_weight = float(os.environ.get("ONE_REPORT_EVENT_WEIGHT", 0.5))
    def weight(key):
        # Memory of a job in usage-row equivalents, when the bank knows its sizes: usage rows plus its
        # events, which Spool.job also holds in memory, to schedule large jobs first within the budget.
        return sum(getattr(bank, "sizes", {}).get(key, 0) + event_weight*getattr(bank, "events", {}).get(key, 0)
                   for bank in banks if bank is not None)
    return weight


def inspect_each(jobs):
    """Run the per-job diagnostics inspection on ONE_REPORT_WORKERS processes, in key order."""
    workers = int(os.environ.get("ONE_REPORT_WORKERS", "1"))
    if workers == 1:
        return None
    def each(cell, inspect):
        keys = sorted(key for key in jobs.ids if key[0] == cell)
        return ordered(workers, lambda key: (key[1], inspect(key[1], jobs.job(*key))), keys, (jobs,),
                       job_weight((jobs,)))
    return each


def encode_vectors(vectors, profile):
    """Exact, JSON-safe form of grid vectors: [numerator, denominator, cost] in grid order. Numerator and
    denominator are hexadecimal strings: exact pooled sums can pass Python's 4,300-digit decimal limit for
    integers, which json.dumps hits; base-16 conversion has no such limit."""
    out = []
    for v in vectors:
        row = []
        for p in profile.grid:
            f, cost = v[p]
            if type(f) is not Fraction or type(cost) is not float:
                raise TypeError(f"unexpected vector types {type(f).__name__}, {type(cost).__name__}")
            row.append([hex(f.numerator), hex(f.denominator), cost])
        out.append(row)
    return out


def decode_vectors(rows, profile):
    def exact(x):  # hexadecimal strings; plain JSON integers in contributions saved before the hex encoding
        return x if type(x) is int else int(x, 16)
    return [{p: (Fraction(exact(n), exact(d)), float(c)) for p, (n, d, c) in zip(profile.grid, row, strict=True)}
            for row in rows]


def reduce_fit(parts, profile):
    """Combine per-cell training contributions (fit cells in order) exactly as _replay_cohort's single pass does
    for a cell-pooled profile: one average over every vector, one choice, one spread over every feature pair."""
    if profile.prior_pool != "cell":
        raise ValueError("staged fitting supports the cell-pooled prior only")
    dev, xs, counts = [], [], {}
    for part in parts:
        if part["profile"] != profile.name or part["grid"] != [list(p) for p in profile.grid]:
            raise ValueError("fit contribution has a different profile or grid")
        counts.update(part["counts"])
        dev.extend(decode_vectors(part["dev"], profile))
        xs.extend(tuple(x) for x in part["xs"])
    if not all(counts.values()):
        raise ValueError(f"Empty required development stratum {counts}; record a protocol decision")
    if not xs:
        raise ValueError("No evaluable monolithic development week")
    prior = average(dev)
    pooled, _ = choose(prior, profile=profile)
    return dict(profile=profile.name, grid=[list(p) for p in profile.grid], counts=counts,
                prior=encode_vectors([prior], profile)[0], pooled=profile.grid.index(pooled),
                spread=[pstdev(a) for a in zip(*xs)])


def _replay_cohort(jobs, profiles, fit_cells, evaluation_cells, parity, archive, issue_archive,
                  development, pdt, shorter, full_hours, compact=False, memory_jobs=None, fixed_score=None,
                  stage=None, fit=None, split_cell="a"):
    """stage="fit-contribution" returns the fit cells' training contributions (for reduce_fit); fit=<reduce_fit
    output> skips training and replays the evaluation cells from that fit. Both need one cell-pooled profile."""
    joint = memory_jobs is not None
    if (stage is not None or fit is not None) and (len(profiles) != 1 or joint or compact or parity is not None
                                                  or profiles[0].prior_pool != "cell"):
        raise ValueError("staged replay supports one cell-pooled profile without splits")
    if stage not in (None, "fit-contribution") or (stage and fit is not None):
        raise ValueError(f"invalid staged replay request {stage!r}")
    @cache
    def forecast_profile(p):
        return replace(PROFILES[p.name],bandwidth=p.bandwidth,recent_shift=p.recent_shift,
                       per_instance=p.per_instance,memory_block_hours=p.memory_block_hours)

    def history(job, t):
        return week(job,t,shorter=shorter)

    # A heavy job holds up to three weeks at once (lookback, close-time and matured outcome). Each drops the
    # per-piece lists the replay never reads as soon as it is built, so the next one is built beside lean
    # copies: forecasting reads peaks, samples and totals; scoring reads pieces, measurements, peaks and totals.
    # Dropped fields become None so that any later reader fails loudly. (Measured on cell a: pieces 40%,
    # samples 30%, measurements 26% of a week's allocation.)
    def lookback(job, t):
        w = history(job,t)
        w.pieces = w.measurements = None
        return w

    def lean_outcome(w):
        if full_hours:
            w.peaks = frequency_hours(w)
        w.samples = None
        return w

    def outcome(job,t):
        return lean_outcome(history(job,t))
    def items(cell, metadata=False, include=None):
        if hasattr(jobs, "items_for"):
            return jobs.items_for(cell, metadata, include)
        return ((key, jobs[key]) for key in sorted(jobs) if key[0] == cell and (include is None or include(key[1])))

    def paired_items(cell, include):
        if not joint:
            for key,job in items(cell,include=include):
                yield key,(job,)
            return
        def common(i):
            return (cell,i) in jobs.ids and (cell,i) in memory_jobs.ids and (include is None or include(i))
        for (key,cpu),(other,mem) in zip(items(cell,include=common),
                memory_jobs.items_for(cell,include=common),strict=True):
            if key != other:
                raise ValueError("joint collection mismatch")
            yield key,(cpu,mem)

    runs = [PolicyRun(profile, compact) for profile in profiles]
    if any(p != PROFILE for p in profiles) and set((*fit_cells,*evaluation_cells)) - set("abc"):
        raise ValueError("non-default configurations require development cells")
    workers = int(os.environ.get("ONE_REPORT_WORKERS", "1"))
    if workers < 1:
        raise ValueError("ONE_REPORT_WORKERS must be positive")

    def pass_keys(cell, include):
        keys = jobs.ids if hasattr(jobs, "ids") else jobs.keys()
        return sorted(key for key in keys if key[0] == cell and
                      (include is None or include(key[1])) and
                      (not joint or key in memory_jobs.ids))

    banks = (jobs, memory_jobs)
    weight = job_weight(banks)

    def load_arms(key):
        return tuple(bank.job(*key) if hasattr(bank, "job") else bank[key]
                     for bank in banks if bank is not None)

    if fit is None:
        xs = []
        counts = {}
        training_cells = dict.fromkeys((*fit_cells, *evaluation_cells)) if any(
            p.prior_pool != "cell" for p in profiles) else fit_cells
        for cell in training_cells:
            counts[cell] = 0
            include = (lambda i:i%2==0) if cell==split_cell else None
            def train(arms, runs, counts, xs):
                histories = [lookback(job,0) for job in arms]
                starts = [initial(job,time_at(1)) for job in arms]
                if None in starts or not all(h.usable for h in histories):
                    return
                truths = [outcome(job,1) for job in arms]
                if not all(t.covered and t.peaks for t in truths):
                    return
                counts[cell] += 1
                @cache
                def training_fit(arm,shape):
                    fc = Forecast(histories[arm],time_at(1),"America/Los_Angeles" if pdt else ZONES[cell],shape)
                    return fc,evaluator(fc,truths[arm],joint)

                for index,run in enumerate(runs):
                    arm = index if joint else 0
                    job,start = arms[arm],starts[arm]
                    profile = run.profile
                    if cell not in fit_cells and profile.prior_pool == "cell":
                        continue
                    f,evaluate = training_fit(arm,forecast_profile(profile))
                    vector = {p:evaluate(f.schedule(p),start,profile).pair for p in profile.grid}
                    if cell in fit_cells:
                        run.dev.append(vector)
                    if profile.prior_pool != "cell":
                        run.groups[cell,None].append(vector)
                        group = prior_group(job,profile.prior_pool,time_at(1))
                        if group is not None:
                            run.groups[cell,group].append(vector)
                if cell in fit_cells:
                    xs.append(tuple(x for h in histories for x in (log(h.scale),log(h.exposure))))
            if workers == 1:
                for _, arms in paired_items(cell, include):
                    train(arms, runs, counts, xs)
            else:
                def train_one(key):
                    partial = [PolicyRun(run.profile) for run in runs]
                    count, features = {cell: 0}, []
                    train(load_arms(key), partial, count, features)
                    return count[cell], features, [(r.dev, r.groups) for r in partial]

                for count, features, updates in ordered(workers, train_one, pass_keys(cell, include), banks, weight):
                    counts[cell] += count
                    xs.extend(features)
                    for run, (dev, groups) in zip(runs, updates):
                        run.dev.extend(dev)
                        for key, vectors in groups.items():
                            run.groups[key].extend(vectors)
        if stage == "fit-contribution":
            run = runs[0]
            return dict(profile=run.profile.name, grid=[list(p) for p in run.profile.grid], counts=counts,
                        dev=encode_vectors(run.dev, run.profile), xs=[list(x) for x in xs])
        if development is not None:
            development.update(counts)
        if compact and not all(counts.values()):
            return [(None,[],[]) for run in runs]
        if fit_cells != "a" and not all(counts.values()):
            raise ValueError(f"Empty required development stratum {counts}; record a protocol decision")
        if not xs:
            raise ValueError("No evaluable monolithic development week")
        for run in runs:
            run.prior = average(run.dev)
            run.groups = {key:average(v) for key,v in run.groups.items()
                          if key[1] is None or len(v) >= run.profile.min_collections}
            run.dev.clear()
            run.pooled, _ = choose(run.prior, profile=run.profile)
        spread = [pstdev(a) for a in zip(*xs)]
    else:
        run = runs[0]
        if fit["profile"] != run.profile.name or fit["grid"] != [list(p) for p in run.profile.grid]:
            raise ValueError("fit has a different profile or grid")
        run.prior = decode_vectors([fit["prior"]], run.profile)[0]
        run.pooled = run.profile.grid[fit["pooled"]]
        run.groups = {}
        spread = list(fit["spread"])
        if development is not None:
            development.update(fit["counts"])
    for cell in evaluation_cells:
        for run in runs:
            run.prev = {}
        for t in (2,3):
            split_ids = (lambda i:i%2==parity) if compact and cell==split_cell and parity is not None else None
            ids = identities(items(cell, metadata=True, include=split_ids),cell,time_at(t)) if t == 3 else {}
            for run in runs:
                run.pool = average([r.vector for r in run.prev.values()]) if run.prev else None
                run.today = {}
            # Feedback eligibility is determined solely by the measured week.
            include = runs[0].prev.__contains__ if t == 3 else (
                lambda i: cell != split_cell or parity is None or i%2 == parity)
            def evaluate_one(i, arms, runs, archive, issue_archive, fixed_score):
                histories = [lookback(job,t-1) for job in arms]
                if joint and (not all(h.usable for h in histories) or
                              t == 2 and any(initial(job,time_at(t)) is None for job in arms)):
                    return
                @cache
                def forecast(arm,profile):
                    return Forecast(histories[arm],time_at(t),"America/Los_Angeles" if pdt else ZONES[cell],profile)
                @cache
                def outcomes(arm):
                    closed = lean_outcome(history(arms[arm],t))
                    f = matured_outcome(arms[arm],closed,shorter)
                    return closed, f if f is closed else lean_outcome(f)
                @cache
                def scorers(arm,shape):
                    closed,f = outcomes(arm)
                    fc = forecast(arm,shape)
                    first = evaluator(fc,closed,joint)
                    return closed,f,first,first if f is closed else evaluator(fc,f,joint)
                choices = [issue_policy(run,arms[index if joint else 0],i,cell,t,ids,spread)
                           for index,run in enumerate(runs)]
                if joint and t == 3:
                    # The feasible set is a Cartesian product. Positive rho leaves
                    # the two component minima unchanged. An empty factor makes
                    # the pair infeasible and activates the common fallback.
                    for m in ("E","E-fixedK","last-winner","refresh","matched","matched-next","peer3","related"):
                        if any(meta.get(m+"_fallback") for _,meta in choices):
                            for run,(selected,meta) in zip(runs,choices):
                                selected[m] = run.pooled
                                meta[m+"_fallback"] = True
                for index,run in enumerate(runs):
                    arm = index if joint else 0
                    score_job(run, arms[arm], i, cell, t, histories[arm], lambda p:forecast(arm,forecast_profile(p)),
                              lambda:scorers(arm,forecast_profile(run.profile)), choices[index], archive, issue_archive, fixed_score)
                if joint and t == 2 and all(i in run.today for run in runs):
                    feature = tuple(x for run in runs for x in run.today[i].feature)
                    for run in runs:
                        run.today[i].feature = feature
            if workers == 1:
                for (_, i), arms in paired_items(cell, include):
                    evaluate_one(i, arms, runs, archive, issue_archive, fixed_score)
            else:
                # Ordinary API callbacks receive a snapshot from the instant of
                # scoring. Production journals and tuning project smaller payloads.
                def archive_args(t, c, ident, rec):
                    return t, c, ident, replace(rec)
                def fixed_args(profile, c, ident, job, rec):
                    arm = next(n for n,r in enumerate(runs) if r.profile is profile)
                    return arm, c, ident, replace(rec)
                def apply_fixed(value):
                    arm, c, ident, rec = value
                    bank = banks[arm if joint else 0]
                    job = bank.job(c, ident) if hasattr(bank, "job") else bank[c, ident]
                    fixed_score(runs[arm].profile, c, ident, job, rec)

                callbacks = [
                    archive if not archive or isinstance(archive, Callback) else
                        Callback(archive_args, lambda args: archive(*args)),
                    Callback(lambda issue: issue, issue_archive) if issue_archive else None,
                    fixed_score if not fixed_score or isinstance(fixed_score, Callback) else
                        Callback(fixed_args, apply_fixed),
                ]
                def evaluate_key(key):
                    # Pass inputs are inherited copy-on-write. Only these output
                    # containers may be mutated by a job.
                    partial = [replace(r, today={}, records=[], coverage=[]) for r in runs]
                    effects = []
                    def recorder(index, callback):
                        if callback:
                            return lambda *args: effects.append((index, callback.prepare(*args)))
                    sinks = [recorder(n, cb) for n, cb in enumerate(callbacks)]
                    evaluate_one(key[1], load_arms(key), partial, *sinks)
                    return effects, [(r.today, r.records, r.coverage) for r in partial]

                extra = tuple(bank for cb in callbacks if cb for bank in cb.banks)
                for effects, updates in ordered(workers, evaluate_key, pass_keys(cell, include), banks + extra, weight):
                    for index, value in effects:
                        callbacks[index].commit(value)
                    for run, (today, records, coverage) in zip(runs, updates):
                        run.today.update(today)
                        run.records.extend(records)
                        run.coverage.extend(coverage)
            for run in runs:
                run.prev = run.today
            if joint and t == 2:
                common = runs[0].prev.keys() & runs[1].prev.keys()
                for run in runs:
                    run.prev = {i:r for i,r in run.prev.items() if i in common}
    return [(r.pooled, r.records, r.coverage) for r in runs]


def issue_policy(run, job, i, cell, t, ids, spread):
    profile, prev, pooled = run.profile, run.prev, run.pooled
    prior = run.prior
    if profile.prior_pool != "cell":
        group = prior_group(job,profile.prior_pool,time_at(t))
        prior = run.groups.get((cell,group),run.groups.get((cell,None),prior))
    return decide(i,prev,prior,pooled,run.pool,ids,spread,
        dict.fromkeys(("Q-grid","Q-cont"),pooled[0]),profile) if t==3 else (
        dict.fromkeys(METHODS,pooled),{})


def score_job(run, job, i, cell, t, h, forecast, outcomes, choice, archive, issue_archive, fixed_score=None):
    profile, prev, pooled = run.profile, run.prev, run.pooled
    s = initial(job,time_at(t)) if t==2 else prev[i].ends["E"]
    names = methods(profile)
    starts = {m:(s if t==2 else prev[i].ends[m]) for m in names}
    issue = dict(cell=cell,id=i,issue=time_at(t),starts=starts,vertical_scaling=scaling(job,time_at(t)))
    if s is None or not h.usable:
        if issue_archive:
            issue_archive(dict(**issue,action="abstain",retained=starts))
        if not run.compact:
            run.coverage.append((cell,i,t,"abstain",h.running,h.exposure))
        return
    fc = forecast(profile)
    selected,meta = choice
    def issued(m):
        if m in fc.external:
            return external(m,fc,starts[m])
        if m in LIBRARY:  # absent library estimator: issue Autopilot-style; class_choice reports it
            return external(AP,fc,starts[m])
        return fc.schedule(selected[m])
    schedules = {m:issued(m) for m in names if m != CLASS_METHOD}
    decision = None
    if CLASS_METHOD in names:
        decision = dict(zip(("choice","reason","group","nominee"),
                            class_choice(fc, h, prev.get(i) if t==3 else None)))
        schedules[CLASS_METHOD] = external(decision["choice"], fc, starts[CLASS_METHOD])
    if t==2:
        assert schedules["E"]==schedules["P"]
    # No method is passed current outcome: only now can the evaluator open its window.
    if issue_archive:
        issue_archive(dict(**issue,action="issue",
            grid_start=starts["E"],policy={m:p for m,p in selected.items() if m not in fc.external},
            grid={str(p):transitions(fc.schedule(p)) for p in profile.grid},
            issued={m:transitions(v) for m,v in schedules.items()},
            **({"class_rule":decision} if decision else {})))
    closed,f,closed_score,matured_score = outcomes()
    vector, close_scores = issued_scores(closed,fc,schedules,starts,profile,closed_score)
    if f is closed:
        primary, result = vector, close_scores.copy()
    else:
        primary, result = issued_scores(f,fc,schedules,starts,profile,matured_score)
    evaluable = bool(result)
    if not run.compact:
        run.coverage.append((cell,i,t,"closed" if evaluable else "attrition",f.running,f.exposure))
    rec = Closed(s,(log(h.scale),log(h.exposure)),selected,
        MappingProxyType(schedules),result,vector,fc,f,meta,close_scores=close_scores,
        outcome_vector=primary,excluded_us=f.observed_us-closed.observed_us)
    rec.metrics.update(vertical_scaling=issue["vertical_scaling"],starts=starts,issue=time_at(t),
        distinct=len({fc.schedule(a) for a in profile.grid}), prior_exposure=h.exposure)
    if decision:
        rec.metrics["class_rule"] = decision
    # A job can use an alloc without sharing its logical job identity.
    rec.metrics["seen_in_alloc"] = any(row[0] <= time_at(t) and row[5]
                                       for row in job.meta if len(row) > 5)
    for name in fc.external:
        rec.policy.pop(name, None)  # A flat or historical rule is independent of P.
    if t==3 and evaluable and not run.compact:
        score_hindsight(rec, prev[i], profile, closed_score, matured_score)
    if archive:
        archive(t, cell, i, rec)
    if not evaluable and not (t==2 and vector):
        return
    if run.compact and t==3:
        if fixed_score:
            fixed_score(run.profile,cell,i,job,rec)
        run.records.append((t,cell,i,FinalScores({m:result[m] for m in TUNING_METHODS})))
        return
    interned = {}
    def ending(schedule):
        level = last_level(schedule)
        return interned.setdefault(level,level)
    rec.ends = {m:ending(v) for m,v in schedules.items()}
    if not run.compact:
        rec.grid_ends = {p:ending(fc.schedule(p)) for p in profile.grid}
    rec.used = sum(float(x)*d for _,_,x,d in f.pieces)
    rec.differs = {m:v != schedules["E"] for m,v in schedules.items()}
    if archive or run.compact:
        rec.forecast = None
        rec.actual = replace(f, pieces=[], samples=[], measurements=[], peaks={})
        rec.sched = {}
    if run.compact:
        rec.grid_ends = {}
        rec.outcome_vector = {}
        rec.result = {}
        rec.metrics = {}
        rec.actual = None
        # The tuning carry plus what class_choice reads from the previous report.
        keep = ("Q-grid","Q-cont",AP,*LIBRARY)
        rec.close_scores = {m:close_scores[m] for m in keep if m in close_scores} if vector else {}
    if vector and t == 2:
        run.today[i] = rec
    if evaluable and (not run.compact or t == 3):
        run.records.append((t,cell,i,rec))


@contextmanager
def open_journals(directory):
    # A repeated run keeps earlier issue evidence, including interrupted runs.
    run_number = 1
    while True:
        suffix = "" if run_number==1 else f"-{run_number}"
        try:
            issues = (directory/f"issues{suffix}.ndjson").open("x")
            break
        except FileExistsError:
            run_number += 1
    with issues, (directory/f"closes{suffix}.ndjson").open("x") as closes:
        yield issues, closes


# Settings that change only how work is scheduled, never a result; a resumed run may change them.
SCHEDULING_SETTINGS = {"ONE_REPORT_CHECKPOINT", "ONE_REPORT_WORKERS", "ONE_REPORT_MEMORY_BUDGET_GB",
                       "ONE_REPORT_BYTES_PER_ROW", "ONE_REPORT_HEAVY_ROWS", "ONE_REPORT_MEMORY_GUARD_GB",
                       "ONE_REPORT_EVENT_WEIGHT", "ONE_REPORT_SCRATCH"}


def open_checkpoint(argv):
    """Resume from ONE_REPORT_CHECKPOINT when set: replay results already stored for the same code,
    arguments and result-affecting settings are reused; others are computed and stored."""
    path = os.environ.get("ONE_REPORT_CHECKPOINT")
    if not path:
        return None
    here = Path(__file__).resolve().parent
    code = {f.name: sha256(f.read_bytes()).hexdigest() for f in sorted(here.glob("*.py"))
            if not f.name.startswith("test_")}
    env = {k: v for k, v in sorted(os.environ.items())
           if k.startswith("ONE_REPORT_") and k not in SCHEDULING_SETTINGS}
    # Where the outputs go does not change them, so a resumed run may write somewhere new.
    argv = [str(x) for x in argv]
    kept = [x for i, x in enumerate(argv) if x != "--out" and not x.startswith("--out=")
            and (i == 0 or argv[i-1] != "--out")]
    checkpoint = Checkpoint(path, dict(argv=kept, code=code, env=env, resource=PROFILE.name))
    use_checkpoint(checkpoint)
    return checkpoint


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    checkpoint = open_checkpoint(argv)
    try:
        return _main(argv)
    finally:
        if checkpoint is not None:
            use_checkpoint(None)
            checkpoint.close()


def _main(argv):
    from stats import report, ledger_entry, writejson
    from synthetic import rows, large_rows
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--synthetic",action="store_true")
    g.add_argument("--synthetic-large", type=int, metavar="COLLECTIONS")
    g.add_argument("--input", nargs="+",type=Path)
    g.add_argument("--fixture-input", nargs="+",type=Path,help="generated pilot fixture shards")
    g.add_argument("--local-extraction",nargs="+",type=Path,metavar="DIR")
    p.add_argument("--input-smoke",action="store_true",help="load records and reconstruct four weeks, then stop")
    p.add_argument("--smoke-collection",type=int,help="limit a local input smoke test to one collection")
    p.add_argument("--manifest",type=Path,help="source counts by cell and kind for tagged input diagnostics")
    p.add_argument("--diagnostics-only",action="store_true")
    p.add_argument("--pdt",action="store_true")
    p.add_argument("--full-hours",action="store_true")
    p.add_argument("--shorter",action="store_true")
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--configs", type=Path, help="development-only JSON list of policy overrides")
    p.add_argument("--memory-extraction", nargs="+",type=Path,help="audited memory companions for joint CPU sweeps")
    p.add_argument("--memory-fixture", nargs="+",type=Path,help="tagged memory companions for joint fixture sweeps")
    p.add_argument("--tuning-stage", help="stage label for the development journal")
    p.add_argument("--paired-reference", action="store_true", help="retain the mixed search reference during a finalist check")
    p.add_argument("--tuning-log",type=Path,help="append one JSON line per configuration")
    p.add_argument("--split", choices=["even", "odd"], help="cell-a tuning evaluation IDs (default even)")
    p.add_argument("--phase",choices=["pilot","confirm"], default="pilot")
    p.add_argument("--transfer", action="store_true",
                   help="pre-freeze transfer check: replay one development cell (b or c) like the cell-a pilot")
    p.add_argument("--stage", choices=["fit-cell", "evaluate-cell"],
                   help="staged CPU confirmation (cpu_protocol.py): score one audited cell")
    p.add_argument("--fit", type=Path, help="reduced b-c fit for --stage evaluate-cell")
    p.add_argument("--draws",type=int,default=10000)
    from resources import active
    active()
    a = p.parse_args(argv)
    if a.split and not a.configs:
        p.error("--split requires --configs")
    if a.configs and (a.phase != "pilot" or a.input_smoke or a.diagnostics_only or a.manifest):
        p.error("--configs requires development scoring")
    if (a.memory_extraction or a.memory_fixture or a.tuning_log or a.tuning_stage or a.paired_reference) and not a.configs:
        p.error("tuning inputs require --configs")
    if a.configs:
        from tuning import parse_configs, sweep
        configs = json.loads(a.configs.read_text())
        profiles = parse_configs(configs)
        joint = any(len(pair)==2 for pair in profiles)
        if a.paired_reference and PROFILE.name != "cpu":
            p.error("--paired-reference requires a CPU sweep")
        if bool(a.memory_extraction or a.memory_fixture) != (joint or a.paired_reference):
            p.error("joint configs require a companion memory input")
        if a.memory_extraction and not a.local_extraction or a.memory_fixture and not a.fixture_input:
            p.error("pair local snapshots with snapshots or fixture shards with fixture shards")
    if a.draws < 1:
        p.error("--draws must be positive")
    if a.transfer and (a.phase != "pilot" or a.configs or a.stage or a.manifest or not a.local_extraction
                       or len(a.local_extraction) != 1):
        p.error("--transfer replays exactly one audited development snapshot in the pilot phase")
    if a.transfer and (a.input_smoke or a.diagnostics_only or a.pdt or a.shorter or a.full_hours):
        # Load-only modes skip the audit; variants would allow choosing among b/c outcomes (Codex review 2026-12-07).
        p.error("--transfer scores the audited snapshot with the locked rule only: no smoke, diagnostics-only or variants")
    if a.transfer and PROFILE.name != "cpu":
        # The locked E-class rule is a CPU method; a memory replay would carry the transfer label without it.
        p.error("--transfer checks the locked CPU rule: set ONE_REPORT_RESOURCE=cpu")
    synthetic = bool(a.synthetic or a.synthetic_large is not None or a.fixture_input)
    if a.synthetic_large is not None and a.synthetic_large < 16:
        p.error("large fixture requires at least 16 collections")
    if synthetic and a.phase!="pilot":
        p.error("the fixture is pilot-only")
    scoring = not (a.input_smoke or a.diagnostics_only)
    if a.stage and (a.phase != "confirm" or not a.local_extraction or len(a.local_extraction) != 1 or not scoring
                    or a.configs or a.manifest or a.pdt or a.shorter or a.full_hours):
        p.error("--stage scores exactly one audited snapshot in --phase confirm with the registered settings")
    if bool(a.fit) != (a.stage == "evaluate-cell"):
        p.error("--fit goes with --stage evaluate-cell")
    if a.input and scoring and a.phase=="pilot":
        p.error("observed pilot scoring requires a passed audit and --local-extraction")
    freeze_sha256 = freeze_scope = None
    audited_counts = {}
    from protocol import audited
    from cpu_protocol import check_claim, check_stage, mark_opened, mark_stage_opened, verify_freeze  # dispatches on the stored freeze: legacy two-resource or CPU scope
    if a.stage:
        stage_cell = json.loads((a.local_extraction[0]/"snapshot.json").read_text())["cell"]
        if stage_cell not in ("bc" if a.stage == "fit-cell" else "defgh"):
            p.error(f"{a.stage} does not take cell {stage_cell}")
        # The staged campaign authorizes this one stage (CPU-scope freeze, campaign claim, single-use token).
        freeze_sha256, freeze_scope = check_stage(a.stage, stage_cell, a.fit)
    elif a.phase=="confirm" and scoring:
        if not a.local_extraction or a.manifest:
            raise ValueError("confirmation requires audited local snapshots")
        freeze_sha256, freeze_scope = verify_freeze()
        if freeze_scope == "cpu":
            if a.pdt or a.shorter or a.full_hours or os.environ.get("ONE_REPORT_CHECKPOINT"):
                p.error("CPU-scope confirmation scores the registered settings only, without a checkpoint")
            check_claim()
        if a.draws!=10000:
            p.error("confirmation requires the registered 10000 paired draws")
    local_cells = {}
    if a.smoke_collection is not None and not (a.input_smoke and a.local_extraction):
        p.error("--smoke-collection requires --local-extraction and --input-smoke")
    for directory in a.local_extraction or []:
        snapshot = json.loads((directory/"snapshot.json").read_text())
        cell = snapshot["cell"]
        if snapshot.get("resource","cpu")!=PROFILE.name:
            p.error(f"extraction {directory} replays {snapshot.get('resource','cpu')}, not {PROFILE.name}; "
                    "set ONE_REPORT_RESOURCE to match")
        allowed_cells = ("abc" if a.configs else "bc" if a.transfer else "a") if a.phase=="pilot" else "bcdefgh"
        if cell in local_cells or cell not in set(allowed_cells):
            p.error(f"unexpected or repeated local cell {cell}")
        if snapshot["status"]!="complete" and not a.input_smoke:
            p.error("partial snapshots require --input-smoke")
        if scoring or a.diagnostics_only and a.phase=="confirm":
            _, audited_counts[cell] = audited(cell, directory)
        local_cells[cell] = directory
    def source():
        if a.synthetic:
            yield from rows()
        elif a.synthetic_large is not None:
            yield from large_rows(a.synthetic_large)
        elif local_cells:
            from local_rows import local_rows
            for cell, directory in local_cells.items():
                if a.configs and cell=="a" and a.split!="odd":
                    yield from local_rows(directory,cell,scratch,even_only=True,audited_counts=audited_counts[cell])
                else:
                    yield from local_rows(directory,cell,scratch,a.smoke_collection)
        else:
            for path in a.input or a.fixture_input:
                with path.open() as f:
                    for line in f:
                        row = json.loads(line,parse_float=str)
                        if a.phase=="pilot" and row["cell"] not in set("abc" if a.configs else "a"):
                            raise ValueError("unexpected development cell" if a.configs else "pilot input requires only cell a")
                        yield row
    digest = sha256()
    def hashing():
        rows = source()
        if a.configs:
            from tuning import partition
            rows = partition(rows,a.split,audited_counts,filtered_a=bool(local_cells))
        for r in rows:
            digest.update(json.dumps(r,sort_keys=True, separators=(",",":")).encode()+b"\n")
            yield r
    manifest = json.loads(a.manifest.read_text()) if a.manifest and not local_cells else audited_counts
    a.out.mkdir(parents=True, exist_ok=True)
    scratch_root = Path(__file__).resolve().parents[2]/".state" if local_cells else a.out
    # The row spool of a full cell needs about 120 GB, so it may live on another disk.
    scratch_root = Path(os.environ.get("ONE_REPORT_SCRATCH") or scratch_root)
    scratch_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=scratch_root) as scratch:
        scratch = Path(scratch)
        use_cache = local_cells and scoring and a.phase == "pilot" and os.getenv("ONE_REPORT_SPOOL_CACHE")
        if use_cache:
            from spool_cache import open_cache
            split = (a.split or "even") if a.configs else "full"
            jobs, fingerprint = open_cache(local_cells, PROFILE.name, "peak", split, audited_counts, scratch)
        else:
            jobs = Spool(scratch/"rows.db", hashing())
            fingerprint = digest.hexdigest()
        if a.configs:
            with closing(jobs.db):
                sweep(jobs, configs, profiles, audited_counts, a, synthetic, fingerprint,
                      local_cells,scratch,_replay_cohort)
            return
        if a.input_smoke:
            with closing(jobs.db):
                kinds = defaultdict(int)
                for (_, kind), n in jobs.counts.items():
                    kinds[kind] += n
                if set(kinds)!={"collection","instance","usage"}:
                    raise ValueError("smoke input requires records of all three kinds")
                measured = 0
                for cell in sorted({c for c,_ in jobs.counts}):
                    for _,job in jobs.items_for(cell):
                        for index in range(4):
                            measured += week(job,index,shorter=a.shorter).observed_us
                writejson(a.out/"input-smoke.json",dict(resource=PROFILE.name,unit=PROFILE.unit,rows=kinds,observed_us=measured,
                    collection=a.smoke_collection,synthetic=synthetic,input_sha256=digest.hexdigest(),
                    snapshots={c:json.loads((p/"snapshot.json").read_text())["usage_sha256"]
                               for c,p in local_cells.items()}))
            return
        if a.stage:
            # One cell: the loaded counts must equal that cell's audited counts exactly (Spool.verify needs b-h).
            counts = audited_counts[stage_cell]
            if set(counts) != {"collection", "instance", "usage"} or any(type(n) is not int or n < 0
                                                                         for n in counts.values()):
                raise ValueError("invalid audited counts")
            expected = {(stage_cell, k): n for k, n in counts.items() if n}
            if jobs.counts != expected:
                raise ValueError(f"loaded counts differ from the audit: expected {expected}, loaded {jobs.counts}")
            mark_stage_opened(a.stage, stage_cell)
        elif a.phase=="confirm":
            jobs.verify(manifest)
            if freeze_scope == "cpu":
                mark_opened()
        def publish_diagnostics():
            pilot_cell = next(iter(local_cells)) if a.transfer else "a"
            diag=diagnostics(jobs.items_for,stage_cell if a.stage else pilot_cell if a.phase=="pilot" else "bcdefgh",a.phase=="pilot",
                             shorter=a.shorter,full_hours=a.full_hours,pdt=a.pdt,each=inspect_each(jobs),spill=scratch)
            for cell in local_cells:
                if cell not in audited_counts:
                    continue
                import csv
                from protocol import audit_dir
                with (audit_dir(cell, PROFILE.name)/"usage-population.csv").open() as f:
                    population = list(csv.DictReader(f))
                diag[cell]["raw_usage_population"] = population
                metric = PROFILE.exposure_metric
                integral = PROFILE.population_integral
                cpu = sum(float(r[integral] or 0) for r in population
                          if 21<=int(r["day"])<28 and r["allocation"]=="top_level" and r["collection_type"]=="0"
                          and (a.phase!="pilot" or r["odd_id"]=="true"))/HOUR
                diag[cell][f"raw_population_{metric}_hours"] = cpu
                diag[cell][f"paired_{metric}_share"] = diag[cell][f"paired_{metric}_hours"]/cpu if cpu else None
            write_diagnostics(a.out/"diagnostics.json",diag)
            return {cell:values["audit_by_week"] for cell,values in diag.items()}
        if a.diagnostics_only:
            publish_diagnostics()
            jobs.db.close()
            return
        if a.stage == "fit-cell":
            with closing(jobs.db):
                contribution = _replay_cohort(jobs, [PROFILE], stage_cell, "", None, None, None, None,
                                              False, False, False, stage="fit-contribution")
                input_audit = publish_diagnostics()
            writejson(a.out/"fit-contribution.json", contribution)
            writejson(a.out/"part.json", dict(stage=a.stage, cell=stage_cell, resource=PROFILE.name,
                      input_sha256=digest.hexdigest(), counts=audited_counts[stage_cell],
                      audit_by_week=input_audit[stage_cell], freeze_sha256=freeze_sha256))
            return
        development={}
        cohort = "transfer" if a.transfer else a.phase   # ledger and journal label only
        label = "SYNTHETIC — not evidence" if synthetic else f"Observed {cohort} cohort"
        with closing(jobs.db), open_journals(a.out) as (issues,closes), (scratch/"ledger.ndjson").open("w") as ledger:
            journals = dict(issues=Path(issues.name).name,closes=Path(closes.name).name)
            def prepare_close(t, cell, ident, rec):
                return ledger_entry(cell, ident, rec, synthetic, cohort)
            def persist_close(entry):
                key = dict(resource=PROFILE.name,unit=PROFILE.unit,cell=entry["cell"],id=entry["id"],issue=entry["issue"],label=label)
                print(json.dumps(dict(**key,action="close",disposition="closed" if entry["scores"] else "attrition",
                    issued_scores=entry["close_time_scores"],scores=entry["scores"])),file=closes,flush=True)
                print(json.dumps(dict(**key,action="matured",issued_scores=entry["issued_scores"],
                    excluded_at_close_us=entry["excluded_at_close_us"])),file=closes,flush=True)
                if entry["oracle"] is not None:
                    print(json.dumps(dict(**key,action="retrospective",score=entry["oracle"],
                        policy=entry["policy"]["O"],starts=entry["audit"]["O_path_starts"])),file=closes,flush=True)
                print(json.dumps(entry), file=ledger)
            archive = Callback(prepare_close, persist_close)
            def persist_issue(issue):
                print(json.dumps(dict(issue,label=label,resource=PROFILE.name,unit=PROFILE.unit)),file=issues,flush=True)
            try:
                if a.stage:
                    fit = json.loads(a.fit.read_text())
                    pooled, rec, cover = _replay_cohort(jobs, [PROFILE], "bc", stage_cell, None, archive, persist_issue,
                                                        development, False, False, False, fit=fit)[0]
                else:
                    pooled, rec, cover = replay(jobs, a.phase=="pilot", archive, persist_issue,
                                                manifest,development,a.pdt,a.shorter,a.full_hours,
                                                cell=next(iter(local_cells)) if a.transfer else "a")
            finally:
                if development:
                    writejson(a.out/"development.json",dict(resource=PROFILE.name,unit=PROFILE.unit,cells=development))
            input_audit=publish_diagnostics()
        if a.stage:
            # The report needs the whole d-h cohort: keep this cell's records for cpu_protocol's assembly.
            import pickle
            with (a.out/"records.pickle").open("wb") as f:
                pickle.dump(dict(cell=stage_cell, pooled=pooled, records=rec, coverage=cover), f,
                            protocol=pickle.HIGHEST_PROTOCOL)
            move_into(scratch/"ledger.ndjson", a.out/"ledger.ndjson")
            writejson(a.out/"part.json", dict(stage=a.stage, cell=stage_cell, resource=PROFILE.name,
                      input_sha256=digest.hexdigest(), counts=audited_counts[stage_cell],
                      audit_by_week=input_audit[stage_cell], fit_sha256=sha256(a.fit.read_bytes()).hexdigest(),
                      journals=journals, freeze_sha256=freeze_sha256))
            return
        report(scratch, pooled, rec, cover, a.draws, synthetic, fingerprint, cohort,
               input_mode="spool-cache" if use_cache else None, archived=True, development=development,input_audit=input_audit,journals=journals,
               variants=dict(pdt=a.pdt,full_hours=a.full_hours,shorter=a.shorter))
        if freeze_sha256:
            writejson(a.out/"protocol.json", dict(freeze_sha256=freeze_sha256, scope=freeze_scope))
        for name in ("ledger.ndjson", "summary.json", "report.md"):
            move_into(scratch/name, a.out/name)


def move_into(source, target):
    """Move a finished output from scratch into the results directory, durably.

    The scratch may be on another file system (ONE_REPORT_SCRATCH=/srv/rnd/z), where a rename fails with EXDEV:
    then copy into a temporary file beside the target, fsync it, and rename it into place."""
    import errno, shutil
    try:
        os.replace(source, target)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        import tempfile
        with source.open("rb") as f:
            handle, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")  # unique per writer
            try:
                with os.fdopen(handle, "wb") as out:
                    os.fchmod(out.fileno(), os.fstat(f.fileno()).st_mode & 0o7777)  # keep the source's mode
                    shutil.copyfileobj(f, out, 1 << 20)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(tmp, target)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        source.unlink()
    directory = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


if __name__=="__main__":
    main()
