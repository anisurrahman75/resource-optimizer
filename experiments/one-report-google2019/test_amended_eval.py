import json
import os
import tempfile
import unittest
import unittest.mock
from fractions import Fraction
from pathlib import Path

import amended_eval as ae
from resources import CPU, MEMORY
from trace import time_at

COMPARATORS = ("Autopilot-style", ae.PER_INSTANCE, "refresh", "matched", "VPA-style")
CONFIRMATORY = ("cpu/E-class-Autopilot-style", f"cpu/E-class-{ae.PER_INSTANCE}", "memory/E-Autopilot-style")
DESCRIPTIVE = ("cpu/E-class-refresh", "cpu/E-class-matched", "cpu/E-class-Request",
               "cpu/Autopilot-style-Request", "cpu/E-class-VPA-style")


def score(r, hits=0, v=0.0, changes=0):
    return dict(r=r, hits=hits, count=168, v=v, time=168.0, changes=changes, cost=r, excess95=0.0)


def entry(resource, cell, ident, e, base, issue_week=ae.ISSUE_WEEK, comparators=COMPARATORS, grid_e=None,
          request=None):
    # CPU tests the locked E-class rule; E (the grid selector) differs only when grid_e is given.
    # Request (the initial request carried forward) defaults to twice the comparators' reservation.
    request = request or dict(base, r=2*base["r"], cost=2*base["r"])
    scores = {"E": grid_e or e, "E-class": e, **{c: base for c in comparators}, "Request": request}
    return dict(resource=resource, cell=cell, id=ident, issue=time_at(issue_week), disposition="closed",
                scores=scores, issued_scores=scores)


def ledger(directory, name, entries):
    path = Path(directory)/name
    path.write_text("".join(json.dumps(x)+"\n" for x in entries))
    return path


def result(point, ci=(Fraction(1, 20), Fraction(1, 5)), lower=(-1, -1, -1), upper=(0, 0, 0)):
    return dict(point=(point, 0, 0, 0), reduction_interval=list(ci), lower_harm=list(lower), upper=list(upper))


class Gate(unittest.TestCase):
    def test_order_matches_protected_gate(self):
        tenth = ae.AUTOPILOT_REDUCTION
        self.assertEqual(ae.decide(result(Fraction(12, 100)), tenth, CPU), "passed")
        self.assertEqual(ae.decide(result(Fraction(9, 100)), tenth, CPU), "point_criterion_unmet")
        self.assertEqual(ae.decide(result(Fraction(9, 100)), Fraction(0), CPU), "passed")
        self.assertEqual(ae.decide(result(Fraction(-1, 100)), Fraction(0), CPU), "point_criterion_unmet")
        self.assertEqual(ae.decide(result(Fraction(12, 100), ci=(0, 1)), tenth, CPU), "inconclusive")
        self.assertEqual(ae.decide(result(Fraction(12, 100), upper=(Fraction(2, 100), 0, 0)), tenth, CPU),
                         "inconclusive")
        self.assertEqual(ae.decide(result(Fraction(12, 100), lower=(Fraction(2, 100), 0, 0)), tenth, CPU),
                         "excess_harm")
        self.assertEqual(ae.decide(dict(result(Fraction(12, 100)), reduction_interval=None), tenth, CPU),
                         "inconclusive")

    def test_memory_frequency_limit_is_tighter(self):
        harm = result(Fraction(12, 100), upper=(Fraction(5, 1000), 0, 0))
        self.assertEqual(ae.decide(harm, ae.AUTOPILOT_REDUCTION, CPU), "passed")
        self.assertEqual(ae.decide(harm, ae.AUTOPILOT_REDUCTION, MEMORY), "inconclusive")


class Sequence(unittest.TestCase):
    def setUp(self):
        os.environ["ONE_REPORT_WORKERS"] = "1"
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def cells(self, resource, saving, comparators=COMPARATORS, n=30):
        rows = []
        for cell in "de":
            for i in range(n):
                base = 1.0 + (i % 7)/10
                rows.append(entry(resource, cell, i, score(base*(1-saving)), score(base), comparators=comparators))
        return rows

    def run_sequence(self, cpu, memory=None, per_instance=False):
        paths = dict(cpu=ledger(self.tmp.name, "cpu.ndjson", cpu),
                     memory=ledger(self.tmp.name, "mem.ndjson", memory) if memory is not None else None)
        record = ae.evaluate(paths, per_instance, draws=200)
        return {c["contrast"]: c["status"] for c in record["contrasts"]}, record

    def test_sequence_is_the_sole_confirmatory_test(self):
        # Pre-freeze amendment 2026-12-13: refresh and matched left the confirmatory sequence.
        self.assertEqual(ae.SEQUENCE, (("cpu", "Autopilot-style", ae.AUTOPILOT_REDUCTION, False),
                                       ("cpu", ae.PER_INSTANCE, ae.AUTOPILOT_REDUCTION, True),
                                       ("memory", "Autopilot-style", ae.AUTOPILOT_REDUCTION, False)))
        self.assertEqual(ae.AUTOPILOT_REDUCTION, Fraction(1, 10))
        self.assertEqual(tuple(f"{r}/{m}-{c}" for r, m, c in ae.DESCRIPTIVE), DESCRIPTIVE)
        self.assertFalse({c for r, c, _, _ in ae.SEQUENCE if r == "cpu"} & {c for _, _, c in ae.DESCRIPTIVE})

    def test_all_pass_without_per_instance(self):
        status, record = self.run_sequence(self.cells("cpu", .2), self.cells("memory", .2))
        self.assertEqual(status, {"cpu/E-class-Autopilot-style": "passed",
                                  f"cpu/E-class-{ae.PER_INSTANCE}": "not_applicable",
                                  "memory/E-Autopilot-style": "passed"})
        self.assertEqual(record["primary"], "passed")
        self.assertEqual(record["rule"], "amendment-autopilot-primary")
        self.assertEqual(record["rule_revision"], ae.RULE_REVISION)
        self.assertEqual(tuple(c["contrast"] for c in record["contrasts"]), CONFIRMATORY)
        self.assertEqual(tuple(c["contrast"] for c in record["descriptive"]), DESCRIPTIVE)

    def test_small_saving_stops_at_primary(self):
        status, record = self.run_sequence(self.cells("cpu", .05), self.cells("memory", .2))
        self.assertEqual(status["cpu/E-class-Autopilot-style"], "point_criterion_unmet")
        self.assertEqual(status["memory/E-Autopilot-style"], "not_reached")
        # Descriptive contrasts are computed whatever the confirmatory result.
        rows = {c["contrast"]: c for c in record["descriptive"]}
        self.assertTrue(all(c["available"] for c in rows.values()))
        self.assertAlmostEqual(float(rows["cpu/E-class-refresh"]["point"][0]), .05)

    def test_per_instance_capability_requires_its_comparator(self):
        # A per-instance method needs its comparator; missing it stops the sequence.
        with unittest.mock.patch.dict(ae.METHOD, cpu="E"):
            cpu = self.cells("cpu", .2, comparators=("Autopilot-style", "refresh", "matched"))
            status, _ = self.run_sequence(cpu, self.cells("memory", .2), per_instance=True)
            self.assertEqual(status[f"cpu/E-{ae.PER_INSTANCE}"], "unevaluable")
            self.assertEqual(status["memory/E-Autopilot-style"], "not_reached")
            status, _ = self.run_sequence(self.cells("cpu", .2), self.cells("memory", .2), per_instance=True)
            self.assertEqual(status[f"cpu/E-{ae.PER_INSTANCE}"], "passed")

    def test_shared_rule_ignores_per_instance_capability(self):
        # The locked E-class issues shared levels: the flag can neither run nor block the per-instance test.
        cpu = self.cells("cpu", .2, comparators=("Autopilot-style", "refresh", "matched", "VPA-style"))
        status, record = self.run_sequence(cpu, per_instance=True)
        self.assertEqual(status[f"cpu/E-class-{ae.PER_INSTANCE}"], "not_applicable")
        self.assertEqual(status["cpu/E-class-Autopilot-style"], "passed")
        self.assertEqual(status["memory/E-Autopilot-style"], "not_applicable")

    def test_deferred_memory_is_not_applicable(self):
        status, _ = self.run_sequence(self.cells("cpu", .2))
        self.assertEqual(status["memory/E-Autopilot-style"], "not_applicable")
        empty, _ = self.run_sequence(self.cells("cpu", .2), [])
        self.assertEqual(empty["memory/E-Autopilot-style"], "unevaluable")  # supplied but empty

    def test_extra_changes_fail_harm(self):
        cpu = self.cells("cpu", .2)
        for row in cpu:
            row["issued_scores"]["E-class"] = dict(row["issued_scores"]["E-class"], changes=3)
        status, _ = self.run_sequence(cpu, self.cells("memory", .2))
        self.assertEqual(status["cpu/E-class-Autopilot-style"], "excess_harm")

    def test_cpu_judges_e_class_not_grid_e(self):
        cpu = self.cells("cpu", 0.0)
        for row in cpu:
            row["issued_scores"]["E"] = dict(row["issued_scores"]["E"], r=row["issued_scores"]["E"]["r"]*.5)
        status, record = self.run_sequence(cpu, self.cells("memory", .2))
        self.assertEqual(status["cpu/E-class-Autopilot-style"], "point_criterion_unmet")
        self.assertEqual(record["contrasts"][0]["method"], "E-class")
        for row in cpu:
            del row["issued_scores"]["E-class"]
        status, _ = self.run_sequence(cpu, self.cells("memory", .2))
        self.assertEqual(status["cpu/E-class-Autopilot-style"], "unevaluable")

    def test_load_filters_week_cells_and_resource(self):
        rows = self.cells("cpu", .2, n=3)
        rows.append(entry("cpu", "d", 99, score(1), score(1), issue_week=2))
        # Matured eligibility decides, not the close-time vector: a straddling window can flip either way.
        rows.append(dict(entry("cpu", "d", 98, score(1), score(1)), scores={}))   # eligible only at maturity
        rows.append(dict(entry("cpu", "d", 97, score(1), score(1)), disposition="attrition",
                         issued_scores={}))                                       # attrited, close vector kept
        path = ledger(self.tmp.name, "x.ndjson", rows)
        self.assertEqual(len(ae.load(path, "cpu")), 7)
        self.assertIn(98, {i for _, i, _ in ae.load(path, "cpu")})
        broken = ledger(self.tmp.name, "b.ndjson", rows + [dict(entry("cpu", "e", 96, score(1), score(1)),
                                                                issued_scores={})])
        with self.assertRaisesRegex(ValueError, "no matured scores"):
            ae.load(broken, "cpu")
        attrited_twice = ledger(self.tmp.name, "a.ndjson", rows + [rows[-1]])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            ae.load(attrited_twice, "cpu")
        self.assertEqual({c for c, _, _ in ae.load(path, "cpu", cells={"e"})}, {"e"})
        with self.assertRaises(ValueError):
            ae.load(path, "memory")

    def test_requested_cells_must_all_be_present_and_unique(self):
        rows = self.cells("cpu", .2, n=3)
        path = ledger(self.tmp.name, "z.ndjson", rows)
        with self.assertRaisesRegex(ValueError, r"requested cells \['f'\]"):
            ae.evaluate(dict(cpu=path, memory=None), False, 200, cells={"d", "e", "f"})
        self.assertEqual(ae.evaluate(dict(cpu=path, memory=None), False, 200, cells={"d", "e"})["primary"], "passed")
        dup = ledger(self.tmp.name, "dup.ndjson", rows + rows[:1])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            ae.load(dup, "cpu")

    def test_descriptive_rows_are_stats_compare_on_the_primary_cohort(self):
        cpu = self.cells("cpu", .2)
        cpu[0]["issued_scores"]["VPA-style"] = score(9.0)          # one job differs, so contrasts differ
        cpu.append(dict(entry("cpu", "d", 77, score(1), score(1)), disposition="attrition", issued_scores={}))
        status, record = self.run_sequence(cpu)
        data = ae.load(Path(self.tmp.name)/"cpu.ndjson", "cpu")
        self.assertEqual(len(data), 60)
        for row in record["descriptive"]:
            expected = ae.stats.compare(data, row["comparator"], 200, method=row["method"], profile=CPU)
            self.assertTrue(row["available"])
            self.assertEqual(row["collections"], len(data))
            for key in ae.ESTIMATES:
                self.assertEqual(row[key], expected[key], (row["contrast"], key))
            self.assertEqual(row["harm_limits"], CPU.harm_limits)
            # Estimates, intervals and harm bounds only: no gate of any kind.
            self.assertFalse({"status", "min_reduction", "protected_gate_status", "gate_status",
                              "pass_gates"} & set(row))
        rows = {c["contrast"]: c for c in record["descriptive"]}
        self.assertAlmostEqual(float(rows["cpu/E-class-Request"]["point"][0]), .6)        # 0.8 / 2
        self.assertAlmostEqual(float(rows["cpu/Autopilot-style-Request"]["point"][0]), .5)
        self.assertNotEqual(rows["cpu/E-class-VPA-style"]["point"], rows["cpu/E-class-matched"]["point"])
        # The primary is untouched by the descriptive section.
        primary = ae.stats.compare(data, "Autopilot-style", 200, method="E-class", profile=CPU)
        self.assertEqual(record["contrasts"][0]["point"], primary["point"])
        self.assertEqual(record["contrasts"][0]["reduction_interval"], primary["reduction_interval"])

    def test_missing_descriptive_comparator_is_unavailable_not_subset(self):
        cpu = self.cells("cpu", .2, comparators=("Autopilot-style", "refresh", "matched", "VPA-style"))
        del cpu[3]["issued_scores"]["matched"]                     # one entry lacks it: never a smaller cohort
        status, record = self.run_sequence(cpu)
        self.assertEqual(status["cpu/E-class-Autopilot-style"], "passed")
        rows = {c["contrast"]: c for c in record["descriptive"]}
        self.assertEqual(rows["cpu/E-class-matched"], dict(contrast="cpu/E-class-matched", method="E-class",
                                                           comparator="matched", available=False,
                                                           reason="matched or E-class missing"))
        self.assertTrue(rows["cpu/E-class-refresh"]["available"])

    def test_descriptive_respects_requested_cells(self):
        path = ledger(self.tmp.name, "cells.ndjson", self.cells("cpu", .2, n=5))
        record = ae.evaluate(dict(cpu=path, memory=None), False, 200, cells={"e"})
        self.assertTrue(all(c["collections"] == 5 and set(c["per_cell"]) == {"e"} for c in record["descriptive"]))

    def test_largest_job_sensitivity_drops_one_job_per_cell(self):
        rows = self.cells("cpu", .2, n=4)
        rows[0]["issued_scores"]["Autopilot-style"] = score(50.0)  # big job, E saves 98%
        path = ledger(self.tmp.name, "y.ndjson", rows)
        data = ae.load(path, "cpu")
        full = ae.stats.estimate({c: [ae.stats.paired_vector(r.result["E"], r.result["Autopilot-style"])
                                      for cc, _, r in data if cc == c] for c in "de"})
        trimmed = ae.largest_job_sensitivity(data, "Autopilot-style")
        self.assertGreater(full[0], trimmed[0])
        self.assertAlmostEqual(float(trimmed[0]), .2)
        single = [r for r in data if r[0] == "e" or r[1] == 0]   # cell d keeps one job
        self.assertEqual(ae.largest_job_sensitivity(single, "Autopilot-style"),
                         dict(undefined=True, emptied_cells=["d"]))


if __name__ == "__main__":
    unittest.main()
