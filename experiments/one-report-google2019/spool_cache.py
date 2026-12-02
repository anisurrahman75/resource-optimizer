"""Read-only, audited full-cell replay spools."""
import argparse
from collections import Counter
from contextlib import ExitStack, closing
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

from local_rows import duckdb_settings, local_rows
from parallel_replay import readonly
from spool import Spool
from sql.duckdb.run import quote


KINDS = ("collection", "instance", "usage")
HERE = Path(__file__).resolve().parent


def partition_counts(directory, cell, scratch, parity, audited):
    selected = {}
    for kind in KINDS:
        path = directory / ("collection.parquet" if kind == "collection" else f"{kind}/*.parquet")
        multiplicity = "copies" if kind == "usage" else "1"
        sql = f"""{duckdb_settings(scratch)} SELECT coalesce(sum({multiplicity}),0),
            coalesce(sum({multiplicity}) FILTER (WHERE collection_id%2={parity}),0)
            FROM read_parquet({quote(path)})"""
        cli = os.getenv("DUCKDB", HERE.parents[1]/".state/bin/duckdb")
        total, selected[kind] = map(int, subprocess.check_output(
            [cli, "-batch", "-bail", "-noheader", "-list", ":memory:", "-c", sql],
            text=True).strip().split("|"))
        if total != audited[kind]:
            raise ValueError(f"audited source count differs for {cell}/{kind}")
    return selected


def cache_identity(cell, observation, files):
    inputs = dict(cell=cell, observation=observation, files=files)
    digest = sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode())
    inputs["code"] = {}
    for name in ("spool.py", "local_rows.py", "trace.py"):
        data = (HERE/name).read_bytes()
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
        inputs["code"][name] = sha256(data).hexdigest()
    return digest.hexdigest(), inputs


def inspect_existing(path, cell):
    with closing(readonly(path)) as db:
        if "cache_value" in {r[1] for r in db.execute("pragma table_info(usage)")}:
            raise ValueError("adopt requires a peak spool")
        counts, even = {}, {}
        ids = set()
        for kind, table in zip(KINDS, ("metadata", "events", "instances")):
            for c, i in db.execute(f"select distinct cell,id from {table}"):
                if c != cell:
                    raise ValueError("spool contains unexpected cell")
                ids.add(i)
            if kind != "usage":
                counts[kind], = db.execute(f"select count(*) from {table}").fetchone()
                even[kind], = db.execute(f"select count(*) from {table} where id%2=0").fetchone()
        # One ordered pass over the usage primary key gives the total, the even partition and the
        # per-job sizes used to schedule large jobs first. Events per job also count toward a job's memory.
        owner = dict(db.execute("select rowid, id from instances"))
        sizes = Counter()
        for stream, n in db.execute("select stream, count(*) from usage group by stream"):
            sizes[owner[stream]] += n
        counts["usage"] = sum(sizes.values())
        even["usage"] = sum(n for i, n in sizes.items() if i % 2 == 0)
        events = Counter(dict(db.execute("select id, count(*) from events group by id")))
        return counts, even, sorted(ids), sizes, events


def cached_cell(root, directory, cell, observation, passed, scratch, adopt=None):
    key, inputs = cache_identity(cell, observation, passed["files"])
    root.mkdir(parents=True, exist_ok=True)
    path, receipt = root/f"{key}.db", root/f"{key}.json"
    audited = passed["counts"]
    with (root/f"{key}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        staged, pending = root/f"{key}.building", root/f"{key}.pending"
        # A published database and its pending receipt can survive an
        # interruption between the two renames. The lock covers recovery too.
        if path.is_file() and pending.is_file() and not staged.exists() and not receipt.exists():
            pending.replace(receipt)
        if receipt.exists():
            if adopt is not None:
                raise FileExistsError(receipt)
            meta = json.loads(receipt.read_text())
            if not (path.is_file() and meta["complete"] and meta["inputs"] == inputs
                    and meta["counts"] == {cell: audited}):
                raise ValueError("invalid cached spool receipt")
        else:
            pending.unlink(missing_ok=True)
            staged.unlink(missing_ok=True)
            if path.exists():
                raise ValueError(f"cached spool is missing its receipt: {path}")

            if adopt is None:
                even, sizes, events = Counter(), Counter(), Counter()
                def rows():
                    for row in local_rows(directory, cell, scratch, cache_windows=observation != "peak"):
                        ident = int(row["collection_id"])
                        if ident % 2 == 0:
                            even[row["kind"]] += 1
                        if row["kind"] == "usage":
                            sizes[ident] += 1
                        elif row["kind"] == "instance":
                            events[ident] += 1
                        yield row
                built = Spool(staged, rows(), observation)
                built.db.close()
                counts = {k: built.counts[cell,k] for k in KINDS}
                ids = sorted(i for _, i in built.ids)
            else:
                counts, even, ids, sizes, events = inspect_existing(adopt, cell)
            if counts != audited:
                raise ValueError(f"spool counts differ from audited counts for {cell}")
            meta = dict(inputs=inputs, counts={cell: counts}, even={k: even[k] for k in KINDS},
                        ids=ids, sizes=sorted(sizes.items()), events=sorted(events.items()), complete=True)
            with pending.open("w") as stream:
                json.dump(meta, stream, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            (adopt or staged).replace(path)
            pending.replace(receipt)
    return key, path, meta


class CellSpools:
    items_for = Spool.items_for

    def __init__(self):
        self.cells = {}
        self.ids = set()
        self.counts = Counter()
        self.sizes = {}
        self.events = {}
        self.db = ExitStack()

    def job(self, cell, ident, metadata=False):
        if (cell, ident) not in self.ids:
            raise KeyError((cell, ident))
        return self.cells[cell].job(cell, ident, metadata)


def open_cache(paths, resource, observation, split, audited, scratch):
    from protocol import audit_dir
    bank = CellSpools()
    keys = []
    try:
        for cell in sorted(paths):
            passed = json.loads((audit_dir(cell, resource)/"passed.json").read_text())
            if passed["counts"] != audited[cell]:
                raise ValueError("audited counts changed")
            key, path, meta = cached_cell(Path(os.environ["ONE_REPORT_SPOOL_CACHE"]), paths[cell],
                                          cell, observation, passed, scratch)
            keys.append(key)
            counts = audited[cell]
            ids = meta["ids"]
            if cell == "a" and split in ("even", "odd"):
                parity = int(split == "odd")
                expected = partition_counts(paths[cell], cell, scratch, parity, counts)
                actual = {k: counts[k]-meta["even"][k] if parity else meta["even"][k] for k in KINDS}
                if expected != actual:
                    raise ValueError(f"partition count differs for {cell}")
                # Odd check still trains on even jobs and reports full source counts.
                if not parity:
                    ids = [i for i in ids if i % 2 == 0]
                    counts = expected
            spool = Spool.__new__(Spool)
            spool.db = bank.db.enter_context(closing(readonly(path)))
            spool.observation = observation
            bank.cells[cell] = spool
            bank.ids.update((cell, i) for i in ids)
            selected = set(ids)
            bank.sizes.update(((cell, i), n) for i, n in meta.get("sizes", ()) if i in selected)
            bank.events.update(((cell, i), n) for i, n in meta.get("events", ()) if i in selected)
            bank.counts.update({(cell,k): n for k,n in counts.items() if n})
    except BaseException:
        bank.db.close()
        raise
    return bank, sha256(("".join(keys) + split).encode()).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True).add_parser("adopt")
    cmd.add_argument("--cell", choices=list("abc"), required=True)
    cmd.add_argument("--resource", choices=["cpu", "memory"], required=True)
    cmd.add_argument("--db", type=Path, required=True)
    args = parser.parse_args(argv)
    if not os.environ.get("ONE_REPORT_SPOOL_CACHE"):
        parser.error("set ONE_REPORT_SPOOL_CACHE to the destination directory")
    os.environ["ONE_REPORT_RESOURCE"] = args.resource
    from protocol import audit_dir, audited
    directory, counts = audited(args.cell)
    passed = json.loads((audit_dir(args.cell, args.resource)/"passed.json").read_text())
    if counts != passed["counts"]:
        raise ValueError("audited counts changed")
    _, path, _ = cached_cell(Path(os.environ["ONE_REPORT_SPOOL_CACHE"]), directory, args.cell,
                             "peak", passed, None, adopt=args.db)
    print(path)


if __name__ == "__main__":
    main()
