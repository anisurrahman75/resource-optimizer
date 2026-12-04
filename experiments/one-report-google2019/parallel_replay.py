"""Ordered, bounded fork passes over independent collection IDs."""
from collections import deque
from hashlib import sha256
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from multiprocessing.reduction import ForkingPickler
import os
import pickle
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



ForkingPickler.register(MappingProxyType, _reduce_proxy)
_checkpoint = None


class Checkpoint:
    """Results of ordered() passes, kept per key on disk so an interrupted run can resume.

    Each pass is named by its position in the run's sequence of passes, the task's name and a hash of
    its keys. A resumed run replays the same passes in the same order: stored results are read back,
    only missing keys are computed, and the parent applies every result in key order as before, so
    the outputs are the same as an uninterrupted run. The identity (code, arguments, settings that
    affect results) must match the stored one, or the checkpoint is refused."""
    def __init__(self, path, identity):
        self.path = Path(path)
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("pragma synchronous=normal")
        self.db.execute("create table if not exists meta(name text primary key, value text)")
        self.db.execute("create table if not exists results(pass text, key text, value blob, "
                        "primary key(pass, key)) without rowid")
        wanted = json.dumps(identity, sort_keys=True)
        row = self.db.execute("select value from meta where name='identity'").fetchone()
        if row is None:
            self.db.execute("insert into meta values('identity', ?)", (wanted,))
        elif row[0] != wanted:
            stored = json.loads(row[0])
            changed = sorted(k for k in set(stored) | set(identity) if stored.get(k) != identity.get(k))
            self.db.close()
            raise ValueError(f"checkpoint {self.path} belongs to a different run (differs in {changed}); "
                             "move it aside to start over")
        self.calls, self.saved = 0, time.time()
        self.db.execute("begin")

    def name(self, task, keys):
        digest = sha256()
        for key in keys:
            digest.update(repr(key).encode() + b"\n")
        label = getattr(task, "__qualname__", type(task).__qualname__)
        self.calls += 1
        return f"{self.calls - 1}:{label}:{digest.hexdigest()}"

    def stored(self, name):
        return {key for key, in self.db.execute("select key from results where pass=?", (name,))}

    def load(self, name, key):
        value, = self.db.execute("select value from results where pass=? and key=?", (name, repr(key))).fetchone()
        return pickle.loads(value)

    def save(self, name, key, value):
        self.db.execute("insert or replace into results values(?,?,?)",
                        (name, repr(key), bytes(ForkingPickler.dumps(value))))
        if time.time() - self.saved >= 10:
            self.commit()

    def commit(self):
        self.db.execute("commit")
        self.db.execute("begin")
        self.saved = time.time()

    def close(self):
        self.db.execute("commit")
        self.db.close()


def use_checkpoint(checkpoint):
    """Store and reuse the results of every later ordered() pass in checkpoint (None to stop)."""
    global _checkpoint
    _checkpoint = checkpoint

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
    in the parent until their turn. With a checkpoint in use, finished results are stored as they
    arrive and stored results are reused instead of recomputed."""
    keys = list(keys)
    checkpoint = _checkpoint
    if checkpoint is None:
        yield from _ordered(workers, task, keys, banks, weight)
        return
    name = checkpoint.name(task, keys)
    stored = checkpoint.stored(name)
    todo = [key for key in keys if repr(key) not in stored]
    if stored:
        print(f"checkpoint: pass {name.split(':')[0]} {name.split(':')[1]} reuses {len(keys)-len(todo)} "
              f"of {len(keys)} results", file=sys.stderr, flush=True)
    computed = _ordered(workers, task, todo, banks, weight, lambda key, value: checkpoint.save(name, key, value))
    for key in keys:
        yield checkpoint.load(name, key) if repr(key) in stored else next(computed)
    for _ in computed:
        raise RuntimeError("checkpointed pass produced extra results")
    checkpoint.commit()


def _ordered(workers, task, keys, banks, weight=None, save=None):
    databases = {}
    for bank in banks:
        spools = bank.cells.values() if hasattr(bank, "cells") else (bank,)
        for spool in spools:
            if hasattr(spool, "db"):
                databases[id(spool)] = spool, spool.db.execute("pragma database_list").fetchone()[2]
    schedule = sorted(range(len(keys)), key=lambda n: -weight(keys[n])) if weight else range(len(keys))
    budget = float(os.environ.get("ONE_REPORT_MEMORY_BUDGET_GB", 0)) * 1e9
    if budget:
        yield from _budgeted(workers, task, keys, list(databases.values()), schedule, weight, budget, save)
        return
    if not keys:
        return
    with ProcessPoolExecutor(workers, mp_context=get_context("fork"), initializer=_initialize,
                             initargs=(task, list(databases.values()))) as pool:
        futures = {n: pool.submit(_execute, keys[n]) for n in schedule}
        for n in range(len(keys)):
            result = futures.pop(n).result()
            if save:
                save(keys[n], result)
            yield result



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


def _rss_anon(pid):
    """Resident anonymous memory of a process from /proc/PID/status (a counter: cheap to read).
    It includes the pages a forked child still shares with its parent."""
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("RssAnon:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return 0


def _service_memory_stat(cgroup):
    """memory.stat of the systemd service this process runs in (from /proc/self/cgroup text), or
    None outside a service of its own. Reading smaps_rollup walks a process's page tables: for 24
    forked workers of 3-5 GB it took about 2 s per sample, so a full-cell run spent the scheduler's
    whole time measuring. The service's anon counter is one cheap read and covers every process."""
    for line in cgroup.splitlines():
        if line.startswith("0::") and line.rstrip().endswith(".service"):
            path = Path("/sys/fs/cgroup" + line[3:].strip()) / "memory.stat"
            return path if path.exists() else None
    return None


def _stat_anon(path):
    try:
        with open(path) as f:
            for line in f:
                if line.startswith("anon "):
                    return int(line.split()[1])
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
        self.base = _rss_anon(os.getpid())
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


def _budgeted(workers, task, keys, databases, schedule, weight, budget, save=None):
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
    try:
        with open("/proc/self/cgroup") as f:
            stat = _service_memory_stat(f.read())
    except OSError:
        stat = None
    def private(unit):
        # In a service: resident anon above what the parent had when it forked (approximate, cheap).
        # Elsewhere (tests, small rehearsals): proportional anon from smaps_rollup.
        if stat:
            return max(0, _rss_anon(unit.process.pid) - unit.base)
        return _anon_bytes(unit.process.pid)
    with context.Pool(workers, _initialize, (task, databases)) as reuse:
        try:
            while following < len(keys):
                if time.time() - sampled >= 0.5:
                    sampled = time.time()
                    heavies = [unit for unit in running.values() if isinstance(unit, _Heavy)]
                    for unit in heavies:
                        unit.peak = max(unit.peak, private(unit))
                    if stat:
                        measured = _stat_anon(stat)
                    else:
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
                        unit.peak = max(unit.peak, private(unit))
                        result = unit.get()
                        print(f"heavy job {keys[unit.unit[0]]} estimate {unit.cost/1e9:.1f} GB "
                              f"measured peak {unit.peak/1e9:.1f} GB {time.time()-unit.started:.0f}s",
                              file=sys.stderr, flush=True)
                    else:
                        result = unit.get()
                    done.update(zip(unit.unit, result))
                    if save:
                        for n, value in zip(unit.unit, result):
                            save(keys[n], value)
                while following in done:
                    yield done.pop(following)
                    following += 1
                if not ready:
                    time.sleep(0.01)
        finally:
            for unit in running.values():
                if isinstance(unit, _Heavy):
                    unit.stop()
