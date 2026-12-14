"""Staged CPU confirmation: fitting b then c and replaying each d-h cell alone equals the single pass."""
import json
import os
import unittest
from unittest.mock import patch

import run
from resources import CPU, MEMORY
from stats import ledger_entry
from test_properties import fixture
from trace import load_rows

CELLS = "bcdefgh"


def rows_for(cells, seeds):
    # A different seed per cell, so b and c differ and a broken reducer cannot hide behind identical cells.
    return [dict(r, cell=c) for c in cells for r in fixture(seeds[c])]


def capture():
    ledger, issues = [], []
    def archive(t, cell, ident, rec):
        ledger.append(json.dumps(ledger_entry(cell, ident, rec, False, "confirm"), sort_keys=True))
    def issue(entry):
        issues.append(json.dumps(entry, sort_keys=True, default=str))
    return ledger, issues, archive, issue


def single(rows):
    ledger, issues, archive, issue = capture()
    development = {}
    pooled, records, coverage = run._replay_cohort(load_rows(rows), [CPU], "bc", "defgh", None, archive, issue,
                                                   development, False, False, False)[0]
    return dict(pooled=pooled, coverage=coverage, development=development, ledger=ledger, issues=issues,
                records=[(t, c, i) for t, c, i, _ in records])


def staged(rows):
    by_cell = {c: [r for r in rows if r["cell"] == c] for c in CELLS}
    parts = [json.loads(json.dumps(run._replay_cohort(load_rows(by_cell[c]), [CPU], c, "", None, None, None, None,
                                                      False, False, False, stage="fit-contribution")))
             for c in "bc"]
    fit = json.loads(json.dumps(run.reduce_fit(parts, CPU)))   # the handoff travels as JSON
    ledger, issues, archive, issue = capture()
    development, pooled, coverage, records = {}, None, [], []
    for c in "defgh":
        pooled, recs, cover = run._replay_cohort(load_rows(by_cell[c]), [CPU], "bc", c, None, archive, issue,
                                                 development, False, False, False, fit=fit)[0]
        coverage += cover
        records += [(t, cc, i) for t, cc, i, _ in recs]
    return dict(pooled=pooled, coverage=coverage, development=development, ledger=ledger, issues=issues,
                records=records), fit


class Staged(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, ONE_REPORT_WORKERS="1")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.rows = rows_for(CELLS, {c: 11 + n for n, c in enumerate(CELLS)})

    def test_staged_equals_single_pass(self):
        whole = single(self.rows)
        parts, fit = staged(self.rows)
        self.assertTrue(whole["ledger"])
        self.assertIn("E-class", whole["ledger"][-1])
        for key in whole:
            self.assertEqual(parts[key], whole[key], key)
        self.assertEqual(fit["counts"], whole["development"])

    def test_fit_depends_on_both_development_cells(self):
        parts = [run._replay_cohort(load_rows(rows_for(c, {c: s})), [CPU], c, "", None, None, None, None,
                                    False, False, False, stage="fit-contribution") for c, s in (("b", 11), ("c", 90))]
        both = run.reduce_fit(parts, CPU)
        self.assertNotEqual(both["spread"], run.reduce_fit(parts[:1], CPU)["spread"])
        self.assertEqual(set(both["counts"]), {"b", "c"})

    def test_staged_requests_are_restricted(self):
        jobs = load_rows(self.rows)
        with self.assertRaisesRegex(ValueError, "staged replay"):
            run._replay_cohort(jobs, [CPU, MEMORY], "b", "", None, None, None, None, False, False, False,
                               stage="fit-contribution")
        with self.assertRaisesRegex(ValueError, "invalid staged"):
            run._replay_cohort(jobs, [CPU], "b", "", None, None, None, None, False, False, False, stage="other")
        part = run._replay_cohort(jobs, [CPU], "b", "", None, None, None, None, False, False, False,
                                  stage="fit-contribution")
        with self.assertRaisesRegex(ValueError, "different profile"):
            run.reduce_fit([dict(part, grid=part["grid"][::-1])], CPU)
        with self.assertRaisesRegex(ValueError, "Empty required development stratum"):
            run.reduce_fit([part, dict(part, counts={"c": 0}, dev=[], xs=[])], CPU)

    def test_huge_exact_fractions_survive_json(self):
        from fractions import Fraction
        big = Fraction(3**10000 + 1, 7**6000)   # both well past the 4,300-digit decimal limit
        vector = {p: (-big if n % 2 else big, 0.5) for n, p in enumerate(CPU.grid)}
        text = json.dumps(run.encode_vectors([vector], CPU))
        self.assertEqual(run.decode_vectors(json.loads(text), CPU), [vector])
        small = {p: (Fraction(n + 1, 3), 0.25) for n, p in enumerate(CPU.grid)}
        legacy = [[[f.numerator, f.denominator, c] for f, c in (small[p] for p in CPU.grid)]]
        self.assertEqual(run.decode_vectors(legacy, CPU), [small])   # contributions saved before hex encoding


class MoveInto(unittest.TestCase):
    def test_cross_filesystem_move_copies_durably(self):
        import errno
        from tempfile import TemporaryDirectory
        from pathlib import Path
        real = os.replace
        def cross(src, dst):
            if Path(src).name == "ledger.ndjson":
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            return real(src, dst)
        with TemporaryDirectory() as a, TemporaryDirectory() as b:
            source, target = Path(a)/"ledger.ndjson", Path(b)/"ledger.ndjson"
            source.write_text("x\n")
            with patch("run.os.replace", side_effect=cross):
                run.move_into(source, target)
            self.assertEqual(target.read_text(), "x\n")
            self.assertFalse(source.exists())
            self.assertEqual([q.name for q in Path(b).iterdir()], ["ledger.ndjson"])
            other = Path(b)/".ledger.ndjson.partial"   # another writer's name must not be reused
            other.write_text("theirs\n")
            source.write_text("z\n")
            with patch("run.os.replace", side_effect=cross):
                run.move_into(source, target)
            self.assertEqual((other.read_text(), target.read_text()), ("theirs\n", "z\n"))
            source.write_text("m\n")
            source.chmod(0o640)
            with patch("run.os.replace", side_effect=cross):
                run.move_into(source, target)
            self.assertEqual(target.stat().st_mode & 0o777, 0o640)   # the published file keeps the source's mode
            other.unlink()
            source.write_text("y\n")
            with patch("run.os.replace", side_effect=OSError(errno.EACCES, "denied")):
                with self.assertRaises(PermissionError):
                    run.move_into(source, target)


class DurableFreeze(unittest.TestCase):
    """2026-12-14 (codex freeze-runbook item 4): the freeze envelope is fsynced before its exclusive link, and its
    directory after, so a crash cannot leave a linked but empty or partial protocol-freeze.json."""

    def test_record_fsync_link_then_directory_fsync(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        import cpu_protocol as cp
        from protocol import checksum
        events, fsync, link = [], os.fsync, os.link
        def tracked_fsync(fd):
            target = Path(os.readlink(f"/proc/self/fd/{fd}"))
            events.append(("fsync-dir" if target.is_dir() else "fsync-file", target))
            fsync(fd)
        def tracked_link(src, dst):
            events.append(("link", Path(dst)))
            link(src, dst)
        with TemporaryDirectory() as tmp:
            results = Path(tmp)
            freeze = results/"protocol-freeze.json"
            amendment = cp.relative(cp.AMENDMENT)
            with patch.object(cp, "FREEZE", freeze), patch.object(cp, "PROFILE", SimpleNamespace(name="cpu")), \
                    patch.object(cp, "freeze_inputs", lambda dev: dict(files={amendment: "a"*64}, source_identity={})), \
                    patch.object(cp, "source_manifest_prefix", lambda: dict(bytes=0, sha256="0"*64)), \
                    patch.object(cp.os, "fsync", tracked_fsync), patch.object(cp.os, "link", tracked_link):
                cp.freeze("a"*64, "record.md")
                with self.assertRaises(FileExistsError):
                    cp.freeze("a"*64, "record.md")
            kinds = [k for k, _ in events]
            self.assertEqual(kinds[:3], ["fsync-file", "link", "fsync-dir"])
            self.assertEqual(events[1][1], freeze)
            self.assertEqual(events[2][1], results)
            self.assertNotEqual(events[0][1], freeze)                    # the staged copy, before the link
            envelope = json.loads(freeze.read_text())
            self.assertEqual(envelope["sha256"], checksum(envelope["record"]))
            self.assertEqual(sorted(p.name for p in results.iterdir()), ["protocol-freeze.json"])


class StagedDiskGate(unittest.TestCase):
    """2026-12-13 (.state/codex/c-space2.out item 2): space_needed charges a loop path's physical bytes to the file
    system holding the loop's image: root for /srv/rnd/z, /data for /srv/rnd/zd (both directories once matched the
    old /srv/rnd/z prefix rule and went to root only)."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        import cpu_protocol
        self.cp, self.Path = cpu_protocol, Path
        shm = Path("/dev/shm")
        if not shm.is_dir() or os.stat(shm).st_dev == os.stat("/").st_dev:
            self.skipTest("needs /dev/shm on a device other than root (stands in for /data)")
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        d = tempfile.TemporaryDirectory(dir=shm)
        self.addCleanup(d.cleanup)
        self.base, self.data = Path(t.name), Path(d.name)
        self.loop = self.base / "zd"
        (self.loop / "scratch").mkdir(parents=True)
        self.image = self.data / "zdata.img"
        self.image.write_bytes(b"x")
        sysblock = self.base / "sys" / "loop9" / "loop"
        sysblock.mkdir(parents=True)
        (sysblock / "backing_file").write_text(f"{self.image}\n")
        mounts = self.base / "mounts"
        mounts.write_text(f"/dev/vda1 / ext4 rw 0 0\n/dev/loop9 {self.loop} btrfs rw,compress-force=zstd:3 0 0\n")
        self.mounts = mounts
        for name, value in (("MOUNTS", str(mounts)), ("SYS_BLOCK", str(self.base / "sys")),
                            ("LOOPS", {str(self.loop): str(self.image)})):     # the fixture's zd and its image
            p = patch.object(cpu_protocol, name, value)
            p.start()
            self.addCleanup(p.stop)
        # 2026-12-13 (codex/c-zd-review.out item 1): the gate enforces the host limits; the fixture's "/data" is the
        # /dev/shm directory holding the image
        self.limits = self.base / "host.env"
        self.write_limits()

    def write_limits(self, **change):
        values = dict(DATA_PATH=str(self.data), DATA_MIN_FREE_GB="40", DATA_MAX_USED_GB="353", ROOT_MAX_USED_PCT="80")
        values.update(change)
        self.limits.write_text("# test host\n" + "".join(f"{k}={v}  # comment\n" for k, v in values.items() if v is not None))

    def gate(self, free, root_used_pct=50, margin="0.25", path=None):
        """free: {st_dev: free GiB or (used, free) GiB}."""
        from collections import namedtuple
        U = namedtuple("U", "total used free")
        G = self.cp.GB
        def usage(path):
            if str(path) == "/":
                return U(100 * G, root_used_pct * G, (100 - root_used_pct) * G)
            v = free[os.stat(path).st_dev]
            used, avail = v if isinstance(v, tuple) else (0, v)
            return U(1000 * G, used * G, avail * G)
        with patch.object(self.cp.shutil, "disk_usage", side_effect=usage), \
                patch.dict(os.environ, ONE_REPORT_DISK_MARGIN_GB=margin, ONE_REPORT_HOST_LIMITS=str(self.limits)):
            self.cp.space_needed([(path or self.loop / "scratch", 30 * G, 20 * G)], "c")

    def test_margin_must_be_finite_and_positive(self):
        loop_dev, data_dev = os.stat(self.loop).st_dev, os.stat(self.data).st_dev
        for bad in ("inf", "nan", "0", "-1", "lots"):
            with self.subTest(margin=bad), self.assertRaisesRegex(ValueError, "ONE_REPORT_DISK_MARGIN_GB"):
                self.gate({loop_dev: 500, data_dev: 500}, margin=bad)

    def test_scratch_compression_must_be_finite_and_positive(self):
        # inf used to charge 0 bytes to the image's disk
        snap = self.base / "snapshot"
        snap.mkdir()
        (snap / "x.parquet").write_bytes(b"x" * 1024)
        loop_dev, data_dev = os.stat(self.loop).st_dev, os.stat(self.data).st_dev
        from collections import namedtuple
        U = namedtuple("U", "total used free")
        G = self.cp.GB
        usage = lambda path: U(1000 * G, 50 * G, 500 * G)
        for value, ok in (("inf", False), ("nan", False), ("0", False), ("-2", False), ("x", False), ("2", True)):
            with self.subTest(compression=value), patch.object(self.cp, "snapshot_dir", lambda cell, r: snap), \
                    patch.object(self.cp, "STAGED", self.base / "staged"), \
                    patch.object(self.cp.shutil, "disk_usage", side_effect=usage), \
                    patch.dict(os.environ, ONE_REPORT_SCRATCH=str(self.loop / "scratch"),
                               ONE_REPORT_SCRATCH_COMPRESSION=value, ONE_REPORT_HOST_LIMITS=str(self.limits)):
                if ok:
                    self.cp.disk_gate("b")
                else:
                    with self.assertRaisesRegex(ValueError, "ONE_REPORT_SCRATCH_COMPRESSION"):
                        self.cp.disk_gate("b")

    def test_unmounted_or_wrong_loop_refuses_before_creating_anything(self):
        loop_dev, data_dev = os.stat(self.loop).st_dev, os.stat(self.data).st_dev
        target = self.loop / "never-created" / "scratch"
        self.mounts.write_text("/dev/vda1 / ext4 rw 0 0\n")          # zd is nofail: not mounted
        with self.assertRaisesRegex(ValueError, "which is not mounted"):
            self.gate({loop_dev: 500, data_dev: 500}, path=target)
        self.assertFalse((self.loop / "never-created").exists())
        self.mounts.write_text(f"/dev/vda1 / ext4 rw 0 0\n/dev/loop9 {self.loop} btrfs rw 0 0\n")
        (self.base / "sys" / "loop9" / "loop" / "backing_file").write_text(f"{self.base / 'other.img'}\n")
        with self.assertRaisesRegex(ValueError, "not " + str(self.image)):
            self.gate({loop_dev: 500, data_dev: 500}, path=target)
        self.assertFalse((self.loop / "never-created").exists())
        (self.base / "sys" / "loop9" / "loop" / "backing_file").write_text(f"{self.image}\n")
        self.gate({loop_dev: 500, data_dev: 500}, path=target)           # the right loop: created and charged
        self.assertTrue(target.is_dir())

    def test_loop_on_another_disk_charges_that_disk_not_root(self):
        self.assertEqual(self.cp.backing(self.loop / "scratch"), (os.stat(self.data).st_dev, str(self.image)))
        loop_dev, data_dev = os.stat(self.loop).st_dev, os.stat(self.data).st_dev
        self.gate({loop_dev: 31, data_dev: 61}, root_used_pct=79.9)          # root untouched even at 79.9%
        with self.assertRaisesRegex(ValueError, "needs 60 GB free.*DATA_MIN_FREE_GB 40"):   # growth + the host reserve
            self.gate({loop_dev: 31, data_dev: 59})
        with self.assertRaisesRegex(ValueError, "needs 30 GB free"):        # the loop's own free space too
            self.gate({loop_dev: 29, data_dev: 61})

    def test_host_limits_bind_on_the_data_file_system(self):
        loop_dev, data_dev = os.stat(self.loop).st_dev, os.stat(self.data).st_dev
        # the old 10 GB default margin would have passed 31 GiB free; the host keeps 40 GiB on /data
        with self.assertRaisesRegex(ValueError, "needs 60 GB free"):
            self.gate({loop_dev: 31, data_dev: 31}, margin="10")
        self.gate({loop_dev: 41, data_dev: (333, 61)}, margin="10")          # 333 + 20 = 353: at the cap
        with self.assertRaisesRegex(ValueError, "354 GB used, over DATA_MAX_USED_GB 353"):
            self.gate({loop_dev: 41, data_dev: (334, 61)}, margin="10")
        with self.assertRaisesRegex(ValueError, "needs 90 GB free"):        # a larger margin still wins on /data
            self.gate({loop_dev: 81, data_dev: 89}, margin="70")

    def test_missing_or_bad_host_limits_fail_closed(self):
        loop_dev, data_dev = os.stat(self.loop).st_dev, os.stat(self.data).st_dev
        roomy = {loop_dev: 500, data_dev: 500}
        for change, message in ((dict(DATA_MIN_FREE_GB=None), "lacks a numeric DATA_MIN_FREE_GB"),
                                (dict(DATA_MAX_USED_GB="lots"), "lacks a numeric DATA_MAX_USED_GB"),
                                (dict(ROOT_MAX_USED_PCT="nan"), "not a finite"),
                                (dict(DATA_MIN_FREE_GB="inf"), "not a finite"),
                                (dict(DATA_MAX_USED_GB="-1"), "not a finite")):
            self.write_limits(**change)
            with self.subTest(**{k: str(v) for k, v in change.items()}), self.assertRaisesRegex(ValueError, message):
                self.gate(roomy)
        self.limits.unlink()
        with self.assertRaisesRegex(ValueError, "no host limits file"):
            self.gate(roomy)

    def test_default_limits_file_is_this_hosts(self):
        import socket
        with patch.dict(os.environ, ONE_REPORT_HOST_LIMITS=""):
            path = self.cp.ROOT / ".agents" / "hosts" / f"{socket.gethostname().split('.')[0]}.env"
            if not path.exists():
                with self.assertRaisesRegex(ValueError, "no host limits file"):
                    self.cp.host_limits()
            else:
                limits = self.cp.host_limits()
                self.assertEqual(set(limits), {"DATA_PATH", *self.cp.HOST_LIMITS})

    def test_loop_on_root_charges_root(self):
        self.image.unlink()
        rooted = self.base / "zspool.img"                                    # the fixture tree is on root here?
        if os.stat(self.base).st_dev != os.stat("/").st_dev:
            self.skipTest("the temp directory is not on root")
        rooted.write_bytes(b"x")
        (self.base / "sys" / "loop9" / "loop" / "backing_file").write_text(f"{rooted}\n")
        self.cp.LOOPS[str(self.loop)] = str(rooted)                          # the patched dict: this test's image
        loop_dev = os.stat(self.loop).st_dev
        self.gate({loop_dev: 31}, root_used_pct=50)                          # 50 + 20 = 70% < 80%
        with self.assertRaisesRegex(ValueError, "root disk would exceed 80%"):
            self.gate({loop_dev: 31}, root_used_pct=61)                      # 61 + 20 = 81%
        self.write_limits(ROOT_MAX_USED_PCT="75")                            # the host's percentage, not a fixed 80
        with self.assertRaisesRegex(ValueError, "root disk would exceed 75%"):
            self.gate({loop_dev: 31}, root_used_pct=56)



class StagedDiskGateHost(unittest.TestCase):
    """Read-only, unpatched: this host's loops resolve to the disks their images live on."""

    @unittest.skipUnless(os.path.ismount("/srv/rnd/zd") and os.path.ismount("/srv/rnd/z"), "loops not mounted")
    def test_this_hosts_loops(self):
        import cpu_protocol
        self.assertEqual(cpu_protocol.backing("/srv/rnd/z")[0], os.stat("/").st_dev)
        self.assertEqual(cpu_protocol.backing("/srv/rnd/zd")[0], os.stat("/data").st_dev)
        # read-only: the expected images are the mounted ones (paths below need not exist)
        self.assertEqual(cpu_protocol.expected_loop("/srv/rnd/zd/scratch/x", "t"), "/srv/rnd/zd")
        self.assertEqual(cpu_protocol.expected_loop("/srv/rnd/spool-cache", "t"), "/srv/rnd/z")   # via its symlink
        self.assertIsNone(cpu_protocol.expected_loop("/data/x", "t"))


if __name__ == "__main__":
    unittest.main()
