"""Ordered, bounded fork passes over independent collection IDs."""
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from multiprocessing.reduction import ForkingPickler
import os
from pathlib import Path
import sqlite3
import sys
import time
from types import MappingProxyType


BASE_BYTES = 200_000_000


def readonly(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def _proxy(value):
    return MappingProxyType(value)


def _reduce_proxy(proxy):
    return _proxy, (dict(proxy),)


class Callback:
    """Calculate a compact value at score time and commit it in issue order."""
    def __init__(self, prepare, commit, banks=()):
        self.prepare = prepare
        self.commit = commit
        self.banks = banks

    def __call__(self, *args):
        self.commit(self.prepare(*args))


def _initialize(task, databases):
    global _task
    for spool, path in databases:
        spool.db = readonly(path)
    ForkingPickler.register(MappingProxyType, _reduce_proxy)
    _task = task


def _execute(key):
    return _task(key)


def ordered(workers, task, keys, banks, weight=None):
    """Yield task(key) in key order. All keys are queued at once, heaviest first, so one large job
    at the head of the order does not leave the other workers idle. Results that finish early wait
    in the parent until their turn."""
    keys = list(keys)
    databases = {}
    for bank in banks:
        spools = bank.cells.values() if hasattr(bank, "cells") else (bank,)
        for spool in spools:
            if hasattr(spool, "db"):
                databases[id(spool)] = spool, spool.db.execute("pragma database_list").fetchone()[2]
    schedule = sorted(range(len(keys)), key=lambda n: -weight(keys[n])) if weight else range(len(keys))
    budget = float(os.environ.get("ONE_REPORT_MEMORY_BUDGET_GB", 0)) * 1e9
    if budget:
        yield from _budgeted(workers, task, keys, list(databases.values()), schedule, weight, budget)
        return
    with ProcessPoolExecutor(workers, mp_context=get_context("fork"), initializer=_initialize,
                             initargs=(task, list(databases.values()))) as pool:
        futures = {n: pool.submit(_execute, keys[n]) for n in schedule}
        for n in range(len(keys)):
            yield futures.pop(n).result()



def _execute_many(keys):
    return [_task(key) for key in keys]


def _anon_bytes(pid):
    """Proportional anonymous memory of a process (pages shared after fork are split among sharers)."""
    try:
        with open(f"/proc/{pid}/smaps_rollup") as f:
            for line in f:
                if line.startswith("Pss_Anon:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return 0


def _heavy_child(conn, task, databases, keys):
    _initialize(task, databases)
    try:
        message = True, _execute_many(keys)
    except BaseException:
        import traceback
        message = False, traceback.format_exc()
    conn.send(message)
    conn.close()


class _Heavy:
    """One heavy job in its own forked process, so it can be stopped and rerun alone."""
    def __init__(self, context, task, databases, unit, keys, cost):
        self.unit, self.cost, self.peak, self.started = unit, cost, 0, time.time()
        self.conn, child = context.Pipe(duplex=False)
        self.process = context.Process(target=_heavy_child, args=(child, task, databases, keys), daemon=True)
        self.process.start()
        child.close()
        self.message, self.alone = None, False

    def charge(self):
        return max(self.cost, self.peak)

    def ready(self):
        if self.message is None and self.conn.poll():
            self.message = self.conn.recv()
        return self.message is not None or not self.process.is_alive()

    def get(self):
        self.process.join()
        self.conn.close()
        if self.message is None:
            raise RuntimeError(f"heavy job process exited with code {self.process.exitcode}")
        ok, value = self.message
        if not ok:
            raise RuntimeError("heavy job failed:\n" + value)
        return value

    def stop(self):
        self.process.kill()
        self.process.join()
        self.conn.close()


class _Light:
    def __init__(self, unit, result, cost):
        self.unit, self.result, self.cost = unit, result, cost

    def charge(self):
        return self.cost

    def ready(self):
        return self.result.ready()

    def get(self):
        return self.result.get()


def _budgeted(workers, task, keys, databases, schedule, weight, budget):
    """Run heavy jobs (at least ONE_REPORT_HEAVY_ROWS usage rows) one per fresh forked process,
    largest first, while their estimated memory fits the budget. Light jobs run in chunks on
    reused workers; each light worker is charged for the largest light job it could hold.
    An idle pool always admits the next unit. Results are yielded in key order.

    Estimates can be wrong for job shapes they were not fitted on, so the measured memory of the
    workers is also watched: a running heavy job is charged at least its measured peak, and when the
    measured total passes ONE_REPORT_MEMORY_GUARD_GB (default 1.1 x budget) the newest heavy job is
    stopped and rerun later with no other heavy job beside it. Jobs are independent, so a rerun
    gives the same result."""
    per_row = float(os.environ.get("ONE_REPORT_BYTES_PER_ROW", 450))
    heavy_rows = float(os.environ.get("ONE_REPORT_HEAVY_ROWS", 1_000_000))
    guard = float(os.environ.get("ONE_REPORT_MEMORY_GUARD_GB", 0)) * 1e9 or 1.1 * budget
    rows = [weight(key) if weight else 0 for key in keys]
    heavy = [n for n in schedule if rows[n] >= heavy_rows]
    light = [n for n in range(len(keys)) if rows[n] < heavy_rows]
    chunks = deque(light[i:i+64] for i in range(0, len(light), 64))
    light_cost = BASE_BYTES + per_row * heavy_rows
    solo = deque()
    running, done, following, serial = {}, {}, 0, 0
    context = get_context("fork")
    sampled = 0.0
    with context.Pool(workers, _initialize, (task, databases)) as reuse:
        try:
            while following < len(keys):
                if time.time() - sampled >= 0.5:
                    sampled = time.time()
                    heavies = [unit for unit in running.values() if isinstance(unit, _Heavy)]
                    for unit in heavies:
                        unit.peak = max(unit.peak, _anon_bytes(unit.process.pid))
                    measured = (_anon_bytes(os.getpid()) + sum(map(_anon_bytes, (p.pid for p in reuse._pool)))
                                + sum(_anon_bytes(unit.process.pid) for unit in heavies))
                    if measured > guard and len(heavies) > 1:
                        k, newest = max(((k, unit) for k, unit in running.items() if isinstance(unit, _Heavy)),
                                        key=lambda item: item[1].started)
                        newest.stop()
                        del running[k]
                        solo.append((newest.unit, max(newest.cost, newest.peak)))
                        print(f"memory guard: measured {measured/1e9:.1f} GB > {guard/1e9:.1f} GB; "
                              f"rerunning {keys[newest.unit[0]]} alone", file=sys.stderr, flush=True)
                used = sum(unit.charge() for unit in running.values())
                heavy_running = any(isinstance(unit, _Heavy) for unit in running.values())
                alone = any(getattr(unit, "alone", False) for unit in running.values())
                while len(running) < workers and (solo or heavy or chunks):
                    if solo:
                        if heavy_running:
                            break
                        (unit, cost), kind = solo.popleft(), _Heavy
                        solo_start = True
                    else:
                        solo_start = False
                        pick = None if alone else next(
                            (k for k, n in enumerate(heavy) if used + BASE_BYTES + per_row * rows[n] <= budget), None)
                        if pick is not None or (heavy and not running and not chunks):
                            unit, kind = [heavy.pop(pick or 0)], _Heavy
                            cost = BASE_BYTES + per_row * rows[unit[0]]
                        elif chunks and (used + light_cost <= budget or not running):
                            unit, kind, cost = chunks.popleft(), _Light, light_cost
                        elif heavy and not running:
                            unit, kind = [heavy.pop(0)], _Heavy
                            cost = BASE_BYTES + per_row * rows[unit[0]]
                        else:
                            break
                    serial += 1
                    if kind is _Heavy:
                        running[serial] = _Heavy(context, task, databases, unit, [keys[n] for n in unit], cost)
                        running[serial].alone = alone = bool(solo_start)
                        heavy_running = True
                    else:
                        running[serial] = _Light(unit, reuse.apply_async(_execute_many, ([keys[n] for n in unit],)), cost)
                    used += cost
                    if alone or (kind is _Heavy and cost >= budget):
                        break
                ready = [k for k, unit in running.items() if unit.ready()]
                for k in ready:
                    unit = running.pop(k)
                    if isinstance(unit, _Heavy):
                        unit.peak = max(unit.peak, _anon_bytes(unit.process.pid))
                        result = unit.get()
                        print(f"heavy job {keys[unit.unit[0]]} estimate {unit.cost/1e9:.1f} GB "
                              f"measured peak {unit.peak/1e9:.1f} GB {time.time()-unit.started:.0f}s",
                              file=sys.stderr, flush=True)
                    else:
                        result = unit.get()
                    done.update(zip(unit.unit, result))
                while following in done:
                    yield done.pop(following)
                    following += 1
                if not ready:
                    time.sleep(0.01)
        finally:
            for unit in running.values():
                if isinstance(unit, _Heavy):
                    unit.stop()
