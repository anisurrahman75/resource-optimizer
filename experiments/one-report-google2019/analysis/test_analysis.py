"""Tests for the descriptive analysis scripts on synthetic ledgers and journals.

Run from experiments/one-report-google2019: python3 -B -m unittest -v analysis/test_analysis.py
(or from this directory: python3 -B -m unittest -v test_analysis)
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import amended_eval  # noqa: E402
import cell_intervals  # noqa: E402
import eclass_tally  # noqa: E402
from trace import time_at  # noqa: E402

AP = "Autopilot-style"


def score(r):
    return dict(r=r, hits=0, count=168, v=0.0, time=168.0, changes=0, cost=r, excess95=0.0)


def entry(cell, ident, e, ap):
    scores = {"E-class": score(e), AP: score(ap)}
    return dict(resource="cpu", cell=cell, id=ident, issue=time_at(amended_eval.ISSUE_WEEK),
                disposition="closed", scores=scores, issued_scores=scores)


def synthetic_ledger(directory, cells="ab", jobs=8):
    rows = [entry(c, k, 1.0 - 0.01 * (k % 3) - 0.02 * (c == "b"), 1.0) for c in cells for k in range(jobs)]
    path = Path(directory) / "ledger.ndjson"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def decision(directory, ledger, cells, draws):
    record = amended_eval.evaluate(dict(cpu=str(ledger)), False, draws, set(cells))
    record["cells"] = sorted(cells)
    record["inputs"] = dict(cpu=dict(path=str(ledger), sha256=amended_eval.digest(ledger)))
    path = Path(directory) / f"decisions-{''.join(cells)}.json"
    amended_eval.stats.writejson(path, record)
    return path


def quiet(main, *args):
    with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
        return main(list(args))


class CellIntervals(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.ledger = synthetic_ledger(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_points_match_and_one_cell_interval_matches(self):
        out = self.dir / "side.json"
        dec = decision(self.dir, self.ledger, "ab", 60)
        self.assertEqual(quiet(cell_intervals.main, "--cpu", str(self.ledger), "--draws", "60",
                               "--decisions", str(dec), "--out", str(out)), 0)
        side = json.loads(out.read_text())
        self.assertEqual(sorted(side["cells"]), ["a", "b"])
        self.assertTrue(side["decisions"]["points_match"])
        one = decision(self.dir, self.ledger, "b", 60)
        out_b = self.dir / "side-b.json"
        self.assertEqual(quiet(cell_intervals.main, "--cpu", str(self.ledger), "--cells", "b", "--draws", "60",
                               "--decisions", str(one), "--out", str(out_b)), 0)
        self.assertTrue(json.loads(out_b.read_text())["decisions"]["one_cell_interval_match"])

    def test_refuses_mismatched_decision(self):
        dec = decision(self.dir, self.ledger, "ab", 60)
        out = self.dir / "side.json"
        self.assertEqual(quiet(cell_intervals.main, "--cpu", str(self.ledger), "--draws", "70",
                               "--decisions", str(dec), "--out", str(out)), cell_intervals.REFUSED)
        (self.dir / "x").mkdir()
        other = synthetic_ledger(self.dir / "x", cells="ab", jobs=9)
        self.assertEqual(quiet(cell_intervals.main, "--cpu", str(other), "--draws", "60",
                               "--decisions", str(dec), "--out", str(out)), cell_intervals.REFUSED)
        self.assertFalse(out.exists())


def tally_fixture(tmp, jobs=6):
    """A synthetic one-cell replay: ledger with issued schedules and class_rule, summary, issues journal."""
    week = time_at(amended_eval.ISSUE_WEEK)
    label = "SYNTHETIC replay"
    ledger, journal = [], []
    for k in range(jobs):
        differs = k % 3 != 0          # E-class reserves less than AP when k % 3 != 0
        nominee = AP if k == 0 else "p95-114"
        reason = "class AP" if k == 0 else ("own accepted" if differs else "own veto")
        issued = {AP: [[0, 1.0]], "E-class": [[0, 0.9]] if differs else [[0, 1.0]]}
        rule = dict(choice="p95-114" if differs else AP, reason=reason, group=[0, 0], nominee=nominee)
        row = entry("a", k, 1.0 - 0.01 * (k % 3), 1.0)
        row.update(label=label, issued=issued, audit=dict(class_rule=rule))
        ledger.append(row)
        journal.append(dict(cell="a", id=k, issue=week, action="issue", label=label, issued=issued, class_rule=rule))
    journal.append(dict(cell="a", id=99, issue=week, action="abstain", label=label))
    (tmp / "ledger.ndjson").write_text("".join(json.dumps(x) + "\n" for x in ledger))
    (tmp / "issues.ndjson").write_text("".join(json.dumps(x) + "\n" for x in journal))
    summary = dict(resource="cpu", journals=dict(issues="issues.ndjson", closes="closes.ndjson"),
                   input_audit=dict(a={}), cell_exposure_share=dict(a=1.0), input_sha256="0" * 64,
                   metrics=[dict(cell="a", id=k) for k in range(jobs)])
    (tmp / "summary.json").write_text(json.dumps(summary))
    return tmp / "issues.ndjson", tmp / "ledger.ndjson", journal


class Tally(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmp_dir.name)
        self.journal, self.ledger, self.records = tally_fixture(self.tmp)
        self.out = self.tmp / "tally.json"

    def tearDown(self):
        self.tmp_dir.cleanup()

    def run_tally(self, journal=None, cell="a"):
        return quiet(eclass_tally.main, "--journal", str(journal or self.journal), "--ledger", str(self.ledger),
                     "--cell", cell, "--out", str(self.out))

    def test_counts_and_split(self):
        self.assertEqual(self.run_tally(), 0)
        record = json.loads(self.out.read_text())
        self.assertEqual(record["issues"]["nominee_not_ap"], 5)
        self.assertEqual(record["issues"]["vetoed"], 1)
        self.assertEqual(record["issues"]["accepted"], 4)
        self.assertEqual(record["issues"]["abstained"], 1)
        self.assertEqual(record["reservation"]["groups"]["differs"]["jobs"], 4)
        self.assertEqual(record["reservation"]["groups"]["differs"]["share_of_delta"], 1.0)
        self.assertEqual(record["replay_binding"]["issue_records"], 6)
        self.assertEqual(self.run_tally(cell="d"), eclass_tally.REFUSED)

    def rewrite_journal(self, records):
        self.journal.write_text("".join(json.dumps(x) + "\n" for x in records))

    def test_refuses_a_journal_from_another_replay(self):
        changed = [dict(r) for r in self.records]
        changed[2]["class_rule"] = dict(changed[2]["class_rule"], reason="own veto")
        self.rewrite_journal(changed)
        self.assertEqual(self.run_tally(), eclass_tally.REFUSED)
        self.rewrite_journal(self.records[1:])               # one ledger record without its issue
        self.assertEqual(self.run_tally(), eclass_tally.REFUSED)
        self.rewrite_journal(self.records + [dict(self.records[0], action="abstain")])
        self.assertEqual(self.run_tally(), eclass_tally.REFUSED)
        self.assertFalse(self.out.exists())

    def test_refuses_a_journal_not_named_by_the_summary(self):
        other = self.tmp / "other.ndjson"
        other.write_text(self.journal.read_text())
        self.assertEqual(self.run_tally(journal=other), eclass_tally.REFUSED)
        (self.tmp / "summary.json").unlink()
        self.assertEqual(self.run_tally(), eclass_tally.REFUSED)


if __name__ == "__main__":
    unittest.main()
