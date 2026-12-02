"""Ordered, bounded fork passes over independent collection IDs."""
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from multiprocessing.reduction import ForkingPickler
import os
from pathlib import Path
import sqlite3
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


def _budgeted(workers, task, keys, databases, schedule, weight, budget):
    """Run heavy jobs (at least ONE_REPORT_HEAVY_ROWS usage rows) one per fresh forked process,
    largest first, while their estimated memory fits the budget. Light jobs run in chunks on
    reused workers; each light worker is charged for the largest light job it could hold.
    An idle pool always admits the next unit. Results are yielded in key order."""
    per_row = float(os.environ.get("ONE_REPORT_BYTES_PER_ROW", 450))
    heavy_rows = float(os.environ.get("ONE_REPORT_HEAVY_ROWS", 1_000_000))
    rows = [weight(key) if weight else 0 for key in keys]
    heavy = [n for n in schedule if rows[n] >= heavy_rows]
    light = [n for n in range(len(keys)) if rows[n] < heavy_rows]
    chunks = deque(light[i:i+64] for i in range(0, len(light), 64))
    light_cost = BASE_BYTES + per_row * heavy_rows
    running, done, following, serial = {}, {}, 0, 0
    initargs = (task, databases)
    with get_context("fork").Pool(workers, _initialize, initargs, maxtasksperchild=1) as fresh, \
         get_context("fork").Pool(workers, _initialize, initargs) as reuse:
        while following < len(keys):
            used = sum(cost for _, cost, _ in running.values())
            while len(running) < workers and (heavy or chunks):
                pick = next((k for k, n in enumerate(heavy) if used + BASE_BYTES + per_row * rows[n] <= budget), None)
                if pick is not None or (heavy and not running and not chunks):
                    unit, pool = [heavy.pop(pick or 0)], fresh
                    cost = BASE_BYTES + per_row * rows[unit[0]]
                elif chunks and (used + light_cost <= budget or not running):
                    unit, pool, cost = chunks.popleft(), reuse, light_cost
                elif heavy and not running:
                    unit, pool = [heavy.pop(0)], fresh
                    cost = BASE_BYTES + per_row * rows[unit[0]]
                else:
                    break
                serial += 1
                running[serial] = unit, cost, pool.apply_async(_execute_many, ([keys[n] for n in unit],))
                used += cost
            ready = [k for k, (_, _, result) in running.items() if result.ready()]
            for k in ready:
                unit, _, result = running.pop(k)
                done.update(zip(unit, result.get()))
            while following in done:
                yield done.pop(following)
                following += 1
            if not ready:
                time.sleep(0.01)
