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


if __name__ == "__main__":
    unittest.main()
