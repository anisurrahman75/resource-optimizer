"""The locked shared CPU rule (E-class): frozen table integrity, class bins and issue-time decisions."""
import unittest
from types import SimpleNamespace

import run
from policies import LIBRARY, Score, library_targets, window_max


def score(r, hits=0, v=0.0, time=100.0, count=100):
    return Score(r=r, hits=hits, count=count, v=v, time=time, changes=0, cost=r, excess95=0.0)


def forecast(level, extra=("p95-114", "p95-110", "p90-115", "p95-slow")):
    return SimpleNamespace(external={run.AP: (level,)*168, **{n: (level,)*168 for n in extra}})


class ClassRule(unittest.TestCase):
    def test_frozen_table_is_pinned(self):
        rule, table = run.frozen_rule()
        self.assertEqual(rule["selected_caps"], [0.005, 1.05])
        self.assertEqual(rule["own_report_n0"], 2)
        self.assertEqual(len(table), 13)
        self.assertEqual(set(rule["library"]) - {run.AP}, set(LIBRARY))

    def test_bins_use_bisect_right_on_issue_time_features(self):
        # size = AP level x lookback observed hours; replicas = hours / 168. Edges belong to the upper bin.
        _, _, group, _ = run.class_choice(forecast(.01), SimpleNamespace(exposure=100.), None)
        self.assertEqual(group, (3, 0))            # 1.0 unit-hours sits on the edge 1 -> upper bin 3
        _, _, group, _ = run.class_choice(forecast(.001), SimpleNamespace(exposure=1680.), None)
        self.assertEqual(group, (3, 1))            # 1.68 unit-hours; 10 replicas sits on the edge -> bin 1

    def test_first_report_and_class_ap_issue_autopilot(self):
        h = SimpleNamespace(exposure=100.)
        self.assertEqual(run.class_choice(forecast(.01), h, None)[:2], (run.AP, "first report"))
        # size 4, replicas 0 is an Autopilot-style class: 20 unit-hours over 100 h.
        prev = SimpleNamespace(close_scores={run.AP: score(1), "p95-114": score(.9)})
        self.assertEqual(run.class_choice(forecast(.2), h, prev)[:2], (run.AP, "class AP"))

    def test_own_report_accepts_vetoes_and_falls_back(self):
        h = SimpleNamespace(exposure=100.)              # class (3, 0): nominee p95-114
        fc = forecast(.01)
        cheaper = SimpleNamespace(close_scores={run.AP: score(1.0, hits=2, v=.01), "p95-114": score(.99, hits=2, v=.01)})
        self.assertEqual(run.class_choice(fc, h, cheaper)[:2], ("p95-114", "own accepted"))
        # Much worse hits last week: (2*prior + own)/3 exceeds the 0.005 hit cap.
        risky = SimpleNamespace(close_scores={run.AP: score(1.0, hits=0), "p95-114": score(.99, hits=10)})
        self.assertEqual(run.class_choice(fc, h, risky)[:2], (run.AP, "own veto"))
        # Volume above 1.05 x AP last week.
        spill = SimpleNamespace(close_scores={run.AP: score(1.0, v=.001), "p95-114": score(.99, v=.5)})
        self.assertEqual(run.class_choice(fc, h, spill)[:2], (run.AP, "own veto"))
        for prev in (SimpleNamespace(close_scores={}), SimpleNamespace(close_scores={run.AP: score(1.0)})):
            self.assertEqual(run.class_choice(fc, h, prev)[:2], (run.AP, "no usable closed report"))
        self.assertEqual(run.class_choice(forecast(.01, extra=()), h, cheaper)[:2], (run.AP, "missing estimator"))

    def test_library_matches_autopilot_computation(self):
        samples = [(t*300_000_000, .1 + (t % 7)/100, 1.) for t in range(1, 2017)]
        p95 = window_max(samples, 12, .95)
        targets = library_targets(samples, p95)
        self.assertEqual(set(targets), set(LIBRARY))
        self.assertLessEqual(targets["p95-110"][0], targets["p95-114"][0])
        self.assertTrue(all(len(v) == 168 and len(set(v)) == 1 for v in targets.values()))


if __name__ == "__main__":
    unittest.main()
