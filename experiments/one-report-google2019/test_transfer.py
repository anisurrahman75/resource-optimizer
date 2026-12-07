"""Pre-freeze transfer check (run.py --transfer): a development cell replays like the cell-a pilot."""
import json
import os
from contextlib import redirect_stderr
from io import StringIO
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

    def test_cli_publishes_a_transfer_ledger(self):
        """The whole CLI path on an audited b snapshot: ledger, journals, diagnostics and report, all cell b,
        scored on odd IDs, labelled as a transfer check (Codex review 2026-12-07: diagnostics used to select a)."""
        from contextlib import ExitStack
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from test_parallel_replay import ReplayTests
        with TemporaryDirectory() as tmp:
            helper = ReplayTests()
            helper.root, helper.rows = Path(tmp), fixture(17)
            directory, counts = helper.snapshot(cell="b")
            out = Path(tmp)/"transfer-b"
            with ExitStack() as stack:
                stack.enter_context(patch("protocol.audit_dir", return_value=Path(tmp)))
                stack.enter_context(patch("protocol.audited", return_value=(directory, counts)))
                stack.enter_context(patch.dict(os.environ, ONE_REPORT_SCRATCH=tmp, ONE_REPORT_WORKERS="2",
                                               ONE_REPORT_SPOOL_CACHE="", ONE_REPORT_DUCKDB_THREADS="1"))
                os.environ.pop("ONE_REPORT_CHECKPOINT", None)
                run.main(["--transfer", "--local-extraction", str(directory), "--draws", "2", "--out", str(out)])
            ledger = [json.loads(l) for l in (out/"ledger.ndjson").read_text().splitlines()]
            self.assertTrue(ledger)
            self.assertTrue(all(e["cell"] == "b" and e["id"] % 2 == 1 for e in ledger))
            self.assertEqual({e["label"] for e in ledger}, {"Observed transfer cohort"})
            summary = json.loads((out/"summary.json").read_text())
            self.assertEqual(summary["phase"], "transfer")
            diagnostics = json.loads((out/"diagnostics.json").read_text())
            self.assertEqual(set(diagnostics), {"b"})
            journal = [json.loads(l) for f in out.glob("issues*") for l in f.read_text().splitlines()]
            self.assertTrue(journal and all(e["cell"] == "b" and e["id"] % 2 == 1 for e in journal))

    def test_cli_requires_one_development_snapshot(self):
        with self.assertRaises(SystemExit):
            run.main(["--synthetic", "--transfer", "--out", "/nonexistent"])

    def test_cli_requires_the_cpu_resource(self):
        from resources import MEMORY
        with patch("run.PROFILE", MEMORY), self.assertRaises(SystemExit), redirect_stderr(StringIO()) as err:
            run.main(["--transfer", "--local-extraction", "/nonexistent", "--out", "/nonexistent"])
        self.assertIn("locked CPU rule", err.getvalue())

    def test_cli_refuses_unaudited_modes_and_variants(self):
        for extra in (["--input-smoke"], ["--diagnostics-only"], ["--pdt"], ["--shorter"], ["--full-hours"]):
            with self.subTest(extra=extra), self.assertRaises(SystemExit), redirect_stderr(StringIO()) as err:
                run.main(["--transfer", "--local-extraction", "/nonexistent", "--out", "/nonexistent", *extra])
            self.assertIn("locked rule only", err.getvalue())


if __name__ == "__main__":
    unittest.main()
