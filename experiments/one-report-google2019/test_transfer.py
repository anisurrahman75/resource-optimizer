"""Pre-freeze transfer check (run.py --transfer): a development cell replays like the cell-a pilot."""
import json
import os
import unittest
from unittest.mock import patch

import run
from resources import CPU
from stats import ledger_entry
from test_properties import fixture
from trace import load_rows


def replay(cell, seed=11):
    rows = [dict(r, cell=cell) for r in fixture(seed)]
    ledger, issues, development = [], [], {}
    def archive(t, c, ident, rec):
        ledger.append(ledger_entry(c, ident, rec, False, "transfer"))
    pooled, records, coverage = run.replay(load_rows(rows), True, archive, issues.append, None, development,
                                           cell=cell)
    return dict(pooled=pooled, records=records, coverage=coverage, ledger=ledger, issues=issues,
                development=development)


class Transfer(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, ONE_REPORT_WORKERS="1")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_development_cell_trains_on_even_and_scores_odd(self):
        out = replay("b")
        self.assertEqual(set(out["development"]), {"b"})
        self.assertTrue(out["records"])
        self.assertTrue(all(c == "b" and i % 2 == 1 for _, c, i, _ in out["records"]))
        self.assertTrue(all(e["id"] % 2 == 1 for e in out["issues"]))
        self.assertTrue(any("class_rule" in e for e in out["issues"]))   # the locked E-class rule is issued

    def test_cell_a_default_is_unchanged(self):
        default = replay("a")
        rows = [dict(r, cell="a") for r in fixture(11)]
        issues = []
        pooled, records, _ = run.replay(load_rows(rows), True, None, issues.append, None, {})
        self.assertEqual(json.dumps(issues, sort_keys=True, default=str),
                         json.dumps(default["issues"], sort_keys=True, default=str))
        self.assertEqual(pooled, default["pooled"])

    def test_only_development_cells(self):
        jobs = load_rows([dict(r, cell="d") for r in fixture(11)])
        with self.assertRaisesRegex(ValueError, "does not take cell d"):
            run.replay(jobs, True, cell="d")
        with self.assertRaisesRegex(ValueError, "does not take cell b"):
            run.replay(jobs, False, cell="b")

    def test_cli_requires_one_development_snapshot(self):
        with self.assertRaises(SystemExit):
            run.main(["--synthetic", "--transfer", "--out", "/nonexistent"])


if __name__ == "__main__":
    unittest.main()
