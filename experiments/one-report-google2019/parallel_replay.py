"""Ordered, bounded fork passes over independent collection IDs."""
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from multiprocessing.reduction import ForkingPickler
from pathlib import Path
import sqlite3
from types import MappingProxyType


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
    with ProcessPoolExecutor(workers, mp_context=get_context("fork"), initializer=_initialize,
                             initargs=(task, list(databases.values()))) as pool:
        futures = {n: pool.submit(_execute, keys[n]) for n in schedule}
        for n in range(len(keys)):
            yield futures.pop(n).result()
