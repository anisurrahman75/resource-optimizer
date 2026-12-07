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


if __name__ == "__main__":
    unittest.main()
