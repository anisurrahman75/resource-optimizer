"""End-to-end byte comparisons and fake audited Parquet cache coverage."""
from collections import Counter
from contextlib import closing, ExitStack, redirect_stderr
from io import StringIO
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from types import MappingProxyType
import unittest
from unittest.mock import patch

import run
import spool_cache
from local_rows import local_rows
from spool import Spool
from test_properties import fixture


class ReplayTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rows = fixture(17)
        self.config = self.root/"configs.json"
        self.config.write_text('[{}, {"prior_pool":"user"}]')

    def test_worker_counts(self):
        for resource, stage in (("cpu", "pilot"), ("cpu", "search"), ("memory", "search"),
                                ("cpu", "joint"), ("cpu", "check")):
            with self.subTest(resource=resource, stage=stage):
                cells = "abc" if stage == "check" else "a"
                shard = self.root/"rows"
                shard.write_text("".join(json.dumps(dict(r, cell=c))+"\n" for c in cells for r in self.rows))
                args = ["--fixture-input", shard, "--draws", "3"]
                if stage != "pilot":
                    args += ["--configs", self.config, "--tuning-stage", stage]
                if stage in ("joint", "check"):
                    self.config.write_text('[{}, {"joint":true,"cpu":{},"memory":{}}]')
                    args += ["--memory-fixture", shard]
                if stage == "check":
                    args += ["--split", "odd"]
                for workers in (1, 3):
                    out = self.root/f"{stage}-{resource}-{workers}"
                    subprocess.run([sys.executable, "-B", "run.py", *args, "--out", out], check=True,
                                   env=dict(os.environ, ONE_REPORT_WORKERS=str(workers),
                                            ONE_REPORT_RESOURCE=resource, PYTHONHASHSEED="41"))
                    if workers == 1:
                        baseline = out
                self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(p.name for p in baseline.iterdir()))
                for p in out.iterdir():
                    if p.name == "tuning-log.ndjson":
                        def log(path):
                            entries = list(map(json.loads, path.read_text().splitlines()))
                            for row in entries:
                                del row["date"]
                            return entries
                        self.assertEqual(log(p), log(baseline/p.name))
                    else:
                        self.assertEqual(p.read_bytes(), (baseline/p.name).read_bytes(), p.name)

    def test_checkpoint_resume_matches_uninterrupted_run(self):
        shard = self.root/"rows"
        shard.write_text("".join(json.dumps(dict(r, cell="a"))+"\n" for r in self.rows))
        checkpoint = self.root/"checkpoint.db"
        def run_once(out, workers, budget="", resume=True):
            env = dict(os.environ, ONE_REPORT_WORKERS=str(workers), ONE_REPORT_RESOURCE="cpu",
                       PYTHONHASHSEED="41", ONE_REPORT_HEAVY_ROWS="0")
            env.pop("ONE_REPORT_MEMORY_BUDGET_GB", None)
            if budget:
                env["ONE_REPORT_MEMORY_BUDGET_GB"] = budget
            if resume:
                env["ONE_REPORT_CHECKPOINT"] = str(checkpoint)
            return subprocess.run([sys.executable, "-B", "run.py", "--fixture-input", shard, "--draws", "3",
                                   "--out", out], check=True, env=env, capture_output=True, text=True).stderr
        baseline = self.root/"baseline"
        run_once(baseline, 1, resume=False)
        run_once(self.root/"first", 3)
        with closing(sqlite3.connect(checkpoint)) as db:
            total, = db.execute("select count(*) from results").fetchone()
            self.assertGreaterEqual(total, 4)
            # Forget the results of half the jobs in every pass, as if the run stopped part way.
            db.execute("delete from results where key in (select key from results group by key "
                       "order by key limit (select count(distinct key)/2 from results))")
            db.commit()
            left, = db.execute("select count(*) from results").fetchone()
        self.assertLess(left, total)
        for name, workers, budget in (("resumed", 2, "1"), ("reused", 3, "")):
            log = run_once(self.root/name, workers, budget)
            self.assertIn("checkpoint: pass", log)
            out = self.root/name
            self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(p.name for p in baseline.iterdir()))
            for p in out.iterdir():
                self.assertEqual(p.read_bytes(), (baseline/p.name).read_bytes(), (name, p.name))
        with closing(sqlite3.connect(checkpoint)) as db:
            self.assertEqual(db.execute("select count(*) from results").fetchone()[0], total)
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            subprocess.run([sys.executable, "-B", "run.py", "--fixture-input", shard, "--draws", "4",
                            "--out", self.root/"other"], check=True, capture_output=True, text=True,
                           env=dict(os.environ, ONE_REPORT_WORKERS="3", ONE_REPORT_CHECKPOINT=str(checkpoint)))
        self.assertIn("belongs to a different run", caught.exception.stderr)

    def snapshot(self, cell="a", resource="cpu"):
        directory = self.root/f"snapshot-{cell}"
        directory.mkdir()
        (directory/"snapshot.json").write_text(json.dumps(dict(cell=cell, resource=resource, status="complete",
                                                              counts={}, usage_has_page_cache=True)))
        counts = Counter()
        for kind in spool_cache.KINDS:
            rows = [dict(r["payload"], collection_id=r["collection_id"]) for r in self.rows if r["kind"] == kind]
            if kind == "usage":
                for i, r in enumerate(rows):
                    r.update(disposition="accepted", shorter_valid=True, zero_us=0, unknown_us=0,
                             page_cache_memory=.001, request_cpu=.1, copies=2 if i == 0 else 1)
            counts[kind] = sum(r.get("copies", 1) for r in rows)
            source = self.root/f"{kind}.json"
            source.write_text("".join(json.dumps(r)+"\n" for r in rows))
            path = directory/("collection.parquet" if kind == "collection" else f"{kind}/0.parquet")
            path.parent.mkdir(exist_ok=True)
            subprocess.run([os.environ["DUCKDB"], "-batch", "-bail", ":memory:", "-c",
                            f"COPY (SELECT * FROM read_json_auto('{source}')) TO '{path}'"], check=True)
        passed = dict(counts=counts, files={str(p.relative_to(directory)):sha256(p.read_bytes()).hexdigest()
                                           for p in directory.rglob("*") if p.is_file()})
        (self.root/"passed.json").write_text(json.dumps(passed))
        (self.root/"usage-population.csv").write_text("day,allocation,collection_type,odd_id,cpu_us\n")
        return directory, counts

    def test_cache(self):
        directory, counts = self.snapshot()
        root = self.root
        cache = root/"cache"
        with ExitStack() as stack:
            stack.enter_context(patch("protocol.audit_dir", return_value=root))
            stack.enter_context(patch("protocol.audited", return_value=(directory, counts)))
            stack.enter_context(patch.dict(os.environ, ONE_REPORT_SCRATCH=str(root), ONE_REPORT_WORKERS="2",
                                          ONE_REPORT_SPOOL_CACHE="", ONE_REPORT_DUCKDB_THREADS="1"))
            for sweep in (False, True):
                args = ["--local-extraction", str(directory), "--draws", "2"]
                if sweep:
                    args += ["--configs", str(self.config)]
                baseline, cached = (root/f"{name}-{sweep}" for name in ("baseline","cached"))
                os.environ["ONE_REPORT_SPOOL_CACHE"] = ""
                run.main([*args, "--out", str(baseline)])
                os.environ["ONE_REPORT_SPOOL_CACHE"] = str(cache)
                with ExitStack() as check:
                    if sweep:
                        check.enter_context(patch("spool_cache.local_rows", side_effect=AssertionError("cache miss")))
                    run.main([*args, "--out", str(cached)])
                for p in baseline.iterdir():
                    target = cached/p.name
                    if p.name in ("summary.json", "tuning.json", "tuning-log.ndjson"):
                        def normalized(row):
                            row.pop("date", None)
                            for field in ("input_sha256","reference_inputs","inputs"):
                                row.pop(field, None)
                            for trial in row.get("summaries", []):
                                trial.pop("inputs")
                            return row
                        def entries(path):
                            return list(map(json.loads,path.read_text().splitlines())) if path.suffix == ".ndjson" else [json.loads(path.read_bytes())]
                        actual = entries(target)
                        for row in actual:
                            self.assertEqual(row.pop("input_mode"), "spool-cache")
                        self.assertEqual(list(map(normalized, entries(p))), list(map(normalized, actual)))
                    else:
                        self.assertEqual(p.read_bytes(), target.read_bytes(), p.name)
            def open_bank(split, observation="peak"):
                bank, digest = spool_cache.open_cache({"a":directory}, "cpu", observation, split, {"a":counts}, root)
                stack.enter_context(closing(bank.db))
                return bank
            even = open_bank("even")
            self.assertEqual(even.ids, {("a",34), ("a",36)})
            expected = spool_cache.partition_counts(directory, "a", root, 0, counts)
            self.assertEqual(even.counts, {("a",k):v for k,v in expected.items()})
            full = open_bank("odd")
            self.assertEqual(full.counts, {("a",k):v for k,v in counts.items()})
            with self.assertRaises(sqlite3.OperationalError):
                full.cells["a"].db.execute("delete from events")
            self.assertEqual(len(list(cache.glob("*.db"))), 1)
            receipt, = cache.glob("*.json")
            pending = receipt.with_suffix(".pending")
            receipt.rename(pending)
            with patch("spool_cache.local_rows", side_effect=AssertionError("published spool rebuilt")):
                self.assertEqual(open_bank("even").ids, even.ids)
            self.assertTrue(receipt.is_file())
            self.assertFalse(pending.exists())
            db = root/"existing.db"
            Spool(db, local_rows(directory, "a", root)).db.close()
            os.environ["ONE_REPORT_SPOOL_CACHE"] = str(root/"adopted")
            args = ["adopt", "--cell", "a", "--resource", "cpu", "--db", str(db)]
            spool_cache.main(args)
            self.assertFalse(db.exists())
            with patch("spool_cache.local_rows", side_effect=AssertionError("adopted spool miss")):
                adopted = open_bank("odd")
                self.assertEqual(open_bank("even").ids, even.ids)
            # Built and adopted receipts agree on per-job usage rows and events.
            self.assertTrue(full.sizes and full.events)
            self.assertEqual((adopted.sizes, adopted.events), (full.sizes, full.events))
            Spool(db, iter(self.rows[:2])).db.close()
            os.environ["ONE_REPORT_SPOOL_CACHE"] = str(root/"bad")
            with self.assertRaisesRegex(ValueError, "counts differ"):
                spool_cache.main(args)
            self.assertTrue(db.is_file())

    def test_cached_check(self):
        paths, counts = {}, {}
        for c in "abc":
            paths[c], counts[c] = self.snapshot(c)
            (paths[c]/"passed.json").write_bytes((self.root/"passed.json").read_bytes())
        args = ["--local-extraction", *map(str,paths.values()), "--draws", "2", "--configs",
                str(self.config), "--split", "odd", "--tuning-stage", "check"]
        with patch("protocol.audit_dir", side_effect=lambda c,r: paths[c]), patch(
                "protocol.audited", side_effect=lambda c,p:(p, counts[c])), patch.dict(os.environ,
                ONE_REPORT_SCRATCH=str(self.root), ONE_REPORT_SPOOL_CACHE=str(self.root/"cache")):
            reports = []
            for workers in (1, 2):
                out = self.root/str(workers)
                with patch.dict(os.environ, ONE_REPORT_WORKERS=str(workers)):
                    run.main([*args, "--out", str(out)])
                reports.append((out/"tuning.json").read_bytes())
            self.assertEqual(reports[0], reports[1])
            report = json.loads(reports[0])
            self.assertEqual(report["partition_counts"]["cpu"], counts)
            self.assertEqual(set(report["summaries"][0]["fixed_by_cell"]), set("abc"))

    def test_cached_memory_observations(self):
        directory, counts = self.snapshot(resource="memory")
        self.config.write_text('[{}, {"observation":"without_cache"}, {"observation":"complete_peak"}]')
        # Import the memory-bound profile in a fresh interpreter. The fake audit
        # supplies the ancillary episode reports. All three spool readers are real.
        script = """
import run, sys
from pathlib import Path
from unittest.mock import patch
import json
directory, configs, out = map(Path, sys.argv[1:])
root = directory.parent
counts = json.loads((root/"passed.json").read_bytes())["counts"]
with patch("protocol.audited", return_value=(directory, counts)), patch("protocol.audit_dir", return_value=root), patch("memory_sensitivities.cache_counts", return_value={}), patch("memory_sensitivities.oom_proxy", return_value={}):
    run.main(["--local-extraction",str(directory),"--configs",str(configs),"--out",str(out),"--draws","2"])
"""
        for workers in (1, 2):
            out = self.root/str(workers)
            subprocess.run([sys.executable, "-B", "-c", script, directory, self.config, out], check=True,
                env=dict(os.environ, ONE_REPORT_RESOURCE="memory", ONE_REPORT_WORKERS=str(workers),
                         ONE_REPORT_SCRATCH=str(self.root), ONE_REPORT_SPOOL_CACHE=str(self.root/"cache"),
                         PYTHONHASHSEED="37"))
        first = (self.root/"1"/"tuning.json").read_bytes()
        self.assertEqual(first, (self.root/"2"/"tuning.json").read_bytes())
        self.assertEqual(len(list((self.root/"cache").glob("*.db"))), 3)
        self.assertTrue(all(s["paired"] for s in json.loads(first)["summaries"]))

    def test_sealed_cache_inputs(self):
        with patch.dict(os.environ, ONE_REPORT_SPOOL_CACHE=str(self.root/"cache"), ONE_REPORT_WORKERS="2"):
            for cell in "defgh":
                (self.root/"snapshot.json").write_text(json.dumps(dict(cell=cell)))
                with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
                    run.main(["--configs", str(self.config), "--local-extraction", str(self.root),
                              "--out", str(self.root)])
            self.assertFalse((self.root/"cache").exists())


class OrderedTests(unittest.TestCase):
    def test_heaviest_first_schedule_keeps_key_order(self):
        from parallel_replay import ordered
        keys = list(range(40))
        result = list(ordered(3, lambda key: key * key, keys, (), weight=lambda key: (key * 7) % 11))
        self.assertEqual(result, [key * key for key in keys])

    def test_memory_budget_schedule_keeps_key_order(self):
        from parallel_replay import ordered
        keys = list(range(300))
        env = dict(ONE_REPORT_MEMORY_BUDGET_GB="1", ONE_REPORT_BYTES_PER_ROW="100", ONE_REPORT_HEAVY_ROWS="1000000")
        with patch.dict(os.environ, env):
            result = list(ordered(4, lambda key: (key, os.getpid()), keys, (),
                                  weight=lambda key: 9_000_000 if key % 50 == 7 else key))
        self.assertEqual([key for key, _ in result], keys)
        heavy = {pid for key, pid in result if key % 50 == 7}
        light = {pid for key, pid in result if key % 50 != 7}
        self.assertEqual(len(heavy), 6)   # one fresh process per heavy job
        self.assertFalse(heavy & light)
        self.assertLessEqual(len(light), 4)  # light jobs reuse the pool's workers


    def test_memory_guard_reruns_newest_heavy_job_alone(self):
        from parallel_replay import ordered
        def task(key):
            if key in (1, 2):
                block = b"\x01" * 400_000_000
                time.sleep(3)
                return key, os.getpid(), len(block)
            return key, os.getpid(), 0
        env = dict(ONE_REPORT_MEMORY_BUDGET_GB="10", ONE_REPORT_BYTES_PER_ROW="1",
                   ONE_REPORT_HEAVY_ROWS="1000000", ONE_REPORT_MEMORY_GUARD_GB="0.65")
        err = StringIO()
        with patch.dict(os.environ, env), redirect_stderr(err):
            result = list(ordered(4, task, list(range(6)), (),
                                  weight=lambda key: 9_000_000 if key in (1, 2) else key))
        self.assertEqual([r[0] for r in result], list(range(6)))
        self.assertEqual([r[2] for r in result], [0, 400_000_000, 400_000_000, 0, 0, 0])
        self.assertEqual(err.getvalue().count("memory guard"), 1)
        self.assertEqual(err.getvalue().count("heavy job"), 2)

    def test_service_memory_stat_only_inside_a_service(self):
        from parallel_replay import _service_memory_stat
        here = Path(Path("/proc/self/cgroup").read_text().split("::", 1)[1].strip())
        self.assertIsNone(_service_memory_stat("0::/user.slice/user-1.slice/session-3.scope\n"))
        self.assertIsNone(_service_memory_stat("0::/no/such/research@x.service\n"))
        if here.name.endswith(".service"):
            self.assertEqual(_service_memory_stat(f"0::{here}\n"), Path("/sys/fs/cgroup")/here.relative_to("/")/"memory.stat")

    def test_heavy_job_failure_is_raised(self):
        from parallel_replay import ordered
        def task(key):
            if key == 1:
                raise ValueError("broken job")
            return key
        env = dict(ONE_REPORT_MEMORY_BUDGET_GB="1", ONE_REPORT_HEAVY_ROWS="1000000")
        with patch.dict(os.environ, env), self.assertRaisesRegex(RuntimeError, "broken job"):
            list(ordered(2, task, list(range(4)), (), weight=lambda key: 9_000_000 if key == 1 else 0))

    def test_checkpoint_reuses_stored_results(self):
        from parallel_replay import Checkpoint, ordered, use_checkpoint
        keys = [("a", i) for i in range(30)]
        missing = {keys[4], keys[17]}
        mode = {"resume": False}
        def first_task(key):
            if mode["resume"] and key not in missing:
                raise AssertionError(f"recomputed {key}")
            return {"k": key, "v": MappingProxyType({"x": key[1]})}
        def second_task(key):
            if mode["resume"] and key not in missing:
                raise AssertionError(f"recomputed {key}")
            return key[1] * 2
        def passes(path, identity):
            cp = Checkpoint(path, identity)
            use_checkpoint(cp)
            try:
                return (list(ordered(3, first_task, keys, (), weight=lambda key: key[1])),
                        list(ordered(2, second_task, keys, ())))
            finally:
                use_checkpoint(None)
                cp.close()
        def plain(results):
            return [dict(r, v=dict(r["v"])) for r in results[0]], results[1]
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"cp.db"
            for env in ({}, dict(ONE_REPORT_MEMORY_BUDGET_GB="1", ONE_REPORT_HEAVY_ROWS="10")):
                with self.subTest(**env), patch.dict(os.environ, env):
                    path.unlink(missing_ok=True)
                    mode["resume"] = False
                    first = passes(path, {"run": 1})
                    with closing(sqlite3.connect(path)) as db:
                        db.execute("delete from results where key in (?, ?)", tuple(map(repr, missing)))
                        db.commit()
                    mode["resume"] = True
                    err = StringIO()
                    with redirect_stderr(err):
                        again = passes(path, {"run": 1})
                    self.assertEqual(plain(again), plain(first))
                    self.assertIsInstance(again[0][0]["v"], MappingProxyType)
                    self.assertEqual(err.getvalue().count("reuses 28 of 30"), 2)
                    with self.assertRaisesRegex(ValueError, "different run"):
                        Checkpoint(path, {"run": 2})

class DiagnosticsTests(unittest.TestCase):
    def test_spilled_diagnostics_write_the_same_file(self):
        from diagnostics import diagnostics, SpilledJobs, write_diagnostics
        from stats import writejson
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            jobs = Spool(tmp/"rows.db", iter(fixture(17)))
            with closing(jobs.db):
                memory = diagnostics(jobs.items_for, "a", True)
                for env in (dict(ONE_REPORT_WORKERS="1"), dict(ONE_REPORT_WORKERS="3")):
                    with self.subTest(**env), patch.dict(os.environ, env):
                        spilled = diagnostics(jobs.items_for, "a", True, each=run.inspect_each(jobs), spill=tmp)
                        self.assertIsInstance(spilled["a"]["jobs"], SpilledJobs)
                        self.assertEqual(len(spilled["a"]["jobs"]), len(memory["a"]["jobs"]))
                        for diag in (memory, spilled):
                            diag["a"]["extra"] = [1.5, {"x": None}]
                        writejson(tmp/"memory.json", memory)
                        write_diagnostics(tmp/"spilled.json", spilled)
                        self.assertEqual((tmp/"spilled.json").read_bytes(), (tmp/"memory.json").read_bytes())
                        self.assertEqual(dict(spilled["a"]["jobs"]), memory["a"]["jobs"])

    def test_lower_memory_inspection_matches_the_reference(self):
        # 2026-12-11 object-lifetime change: same records, same key order, for every flag combination.
        from diagnostics import inspect_job
        from testsupport.diagnostics_reference import reference_inspect_job
        from policies import ZONES
        with TemporaryDirectory() as tmp:
            for seed in (17, 3, 29):
                jobs = Spool(Path(tmp)/f"rows{seed}.db", iter(fixture(seed)))
                with closing(jobs.db):
                    checked = closed = 0
                    for (_, i), job in jobs.items_for("a"):
                        for development in (False, True):
                            for shorter in (False, True):
                                for full_hours in (False, True):
                                    args = (job, development, ZONES["a"], shorter, full_hours)
                                    new, old = inspect_job(*args), reference_inspect_job(*args)
                                    self.assertEqual(json.dumps(new, default=str), json.dumps(old, default=str),
                                                     (seed, i, development, shorter, full_hours))
                                    checked += 1
                                    closed += new["closed"] or new["development_closed"]
                    self.assertGreater(checked, 8)
                    self.assertGreater(closed, 0)

    def test_parallel_inspection_matches_serial(self):
        from diagnostics import diagnostics
        with TemporaryDirectory() as tmp:
            jobs = Spool(Path(tmp)/"rows.db", iter(fixture(17)))
            with closing(jobs.db):
                with patch.dict(os.environ, ONE_REPORT_WORKERS="1"):
                    self.assertIsNone(run.inspect_each(jobs))
                serial = diagnostics(jobs.items_for, "a", True)
                self.assertGreater(len(serial["a"]["jobs"]), 2)
                self.assertTrue(any(r["closed"] for r in serial["a"]["jobs"].values()))
                for env in (dict(ONE_REPORT_WORKERS="3"),
                            dict(ONE_REPORT_WORKERS="3", ONE_REPORT_MEMORY_BUDGET_GB="1",
                                 ONE_REPORT_HEAVY_ROWS="0")):
                    with self.subTest(**env), patch.dict(os.environ, env):
                        parallel = diagnostics(jobs.items_for, "a", True, each=run.inspect_each(jobs))
                        self.assertEqual(json.dumps(parallel, sort_keys=True, default=str),
                                         json.dumps(serial, sort_keys=True, default=str))
                        self.assertEqual(list(parallel["a"]["jobs"]), list(serial["a"]["jobs"]))
