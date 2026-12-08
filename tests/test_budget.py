import math
import unittest

import random

from labelbudget.budget import _rescore, find_budget
from labelbudget.checks import METRICS, check_from_dict
from labelbudget.label_errors import apply_changes, count_for_rate, plant, shared_count
from labelbudget.match import Gate, group_by_frame, match
from labelbudget.synth import SceneConfig, make_scenes

SLICE = {"lanes": [0], "range_m": [150, 250], "classes": ["car", "truck", "motorcycle"]}
RECALL = check_from_dict({"name": "r", "metric": "recall", "min": 0.93, "slice": SLICE})
PRECISION = check_from_dict({"name": "p", "metric": "precision", "min": 0.93, "slice": SLICE})
RATES = [0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08]


class BudgetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.labels, cls.preds = make_scenes(7, SceneConfig(frames=1000))
        cls.budget = find_budget(RECALL, cls.labels, cls.preds, rates=RATES,
                                 overlaps=[0.0, 1.0], trials=10, seed=7)
        cls.cells = {(c.overlap, c.rate): c for c in cls.budget.cells}

    def test_clean_value_matches_direct_scoring(self):
        num, den = RECALL.counts(self.labels, self.preds, match(self.labels, self.preds))
        self.assertEqual(self.budget.clean_counts, (num, den))

    def test_rate_zero_changes_nothing(self):
        for overlap in (0.0, 1.0):
            cell = self.cells[(overlap, 0.0)]
            self.assertEqual(cell.means["recall"], self.budget.clean_value)
            self.assertEqual(cell.passes, 0 if not self.budget.clean_passes else cell.trials)

    def test_misses_on_model_misses_follow_the_formula_exactly(self):
        hits, n = self.budget.clean_counts
        clean_precision = self.cells[(1.0, 0.0)].means["precision"]
        for rate in RATES[1:]:
            k = count_for_rate(rate, n)
            cell = self.cells[(1.0, rate)]
            self.assertAlmostEqual(cell.means["recall"], hits / (n - k), places=12)
            self.assertAlmostEqual(cell.means["precision"], clean_precision, places=12)

    def test_random_misses_keep_recall_but_lower_precision(self):
        clean = self.cells[(0.0, 0.0)].means
        noisy = self.cells[(0.0, 0.05)].means
        self.assertAlmostEqual(noisy["recall"], clean["recall"], delta=0.01)
        self.assertLess(noisy["precision"], clean["precision"] - 0.02)

    def test_simulated_flip_is_first_swept_rate_past_the_formula(self):
        m = self.budget.formula_flip()
        self.assertIsNotNone(m)
        hits, n = self.budget.clean_counts
        expected = next(r for r in RATES if hits / (n - count_for_rate(r, n)) >= RECALL.minimum)
        self.assertEqual(self.budget.flip_rate(1.0), expected)
        fewest_drops = math.ceil(n - hits / RECALL.minimum - 1e-9)  # fewest misses that reach the bar
        self.assertLess(abs(m - fewest_drops / n), 1 / n)
        self.assertIsNone(self.budget.flip_rate(0.0))

    def test_same_seed_same_result(self):
        again = find_budget(RECALL, self.labels, self.preds, rates=RATES,
                            overlaps=[0.0, 1.0], trials=10, seed=7)
        self.assertEqual(again.cells, self.budget.cells)

    def test_random_misses_trip_the_precision_check(self):
        budget = find_budget(PRECISION, self.labels, self.preds, rates=RATES,
                             overlaps=[0.0, 1.0], trials=10, seed=7)
        self.assertTrue(budget.clean_passes)
        self.assertIsNotNone(budget.flip_rate(0.0))
        self.assertIsNone(budget.flip_rate(1.0))
        self.assertIsNone(budget.formula_flip())

    def test_passing_recall_check_has_a_hidden_budget_not_a_formula_flip(self):
        easy = check_from_dict({"name": "e", "metric": "recall", "min": 0.5, "slice": SLICE})
        budget = find_budget(easy, self.labels, self.preds, rates=[0.0, 0.05], trials=2)
        self.assertTrue(budget.clean_passes)
        self.assertIsNone(budget.formula_flip())
        need = budget.need()
        self.assertEqual(need.direction, "hidden")
        self.assertAlmostEqual(need.miss_budget, 1 - 0.5 / budget.clean_value, places=12)

    def test_hidden_budget_is_not_reported_as_a_flip_point(self):
        # a passing recall check: misses on model misses only raise recall, so the sweep never flips
        easy = check_from_dict({"name": "e", "metric": "recall", "min": 0.85, "slice": SLICE})
        budget = find_budget(easy, self.labels, self.preds, rates=RATES, trials=3)
        self.assertIsNone(budget.flip_rate(1.0))
        self.assertIsNone(budget.closed_form(1.0))
        self.assertEqual(budget.need().direction, "hidden")

    def test_empty_slice_is_an_error(self):
        empty = check_from_dict({"name": "x", "metric": "recall", "min": 0.9,
                                 "slice": {"lanes": [5], "range_m": [0, 10]}})
        with self.assertRaisesRegex(ValueError, "no labels in the slice"):
            find_budget(empty, self.labels, self.preds)

    def test_closed_form_holds_across_the_overlap_knob(self):
        overlaps = [0.0, 0.25, 0.5, 0.75, 1.0]
        budget = find_budget(RECALL, self.labels, self.preds, rates=[0.04], overlaps=overlaps,
                             trials=100, seed=7)
        hits, n = budget.clean_counts
        k = count_for_rate(0.04, n)
        for cell in budget.cells:
            expected = hits / (n - shared_count(cell.overlap, k))  # = r / (1 - o*m), as counts
            # re-matching can let a freed prediction match a nearby unmatched label, so the
            # simulation sits a hair above the formula; the demo's gap is under 0.0003
            self.assertAlmostEqual(cell.means["recall"], expected, delta=0.002)
        exact = next(c for c in budget.cells if c.overlap == 1.0)
        self.assertAlmostEqual(exact.means["recall"], hits / (n - k), places=12)

    def test_precision_closed_form_holds_across_the_overlap_knob(self):
        overlaps = [0.0, 0.25, 0.5, 0.75, 1.0]
        budget = find_budget(PRECISION, self.labels, self.preds, rates=[0.0, 0.04], overlaps=overlaps,
                             trials=100, seed=7)
        tp, d = budget.clean_counts
        p, m = tp / d, count_for_rate(0.04, budget.slice_labels) / budget.slice_labels
        for cell in budget.cells:
            if cell.rate:
                self.assertAlmostEqual(cell.means["precision"],
                                       p * (1 - m) / (1 - cell.overlap * m), delta=0.002)

    def test_simulated_flip_matches_the_closed_form_for_both_checks(self):
        recall = find_budget(RECALL, self.labels, self.preds, rates=RATES, trials=10, seed=7)
        m = recall.closed_form(1.0).miss_budget
        self.assertEqual(recall.flip_rate(1.0), min(r for r in RATES if r >= m - 1e-12))
        precision = find_budget(PRECISION, self.labels, self.preds, rates=RATES, trials=10, seed=7)
        m = precision.closed_form(0.0).miss_budget
        self.assertEqual(precision.flip_rate(0.0), min(r for r in RATES if r >= m))
        self.assertIsNone(precision.closed_form(1.0))
        self.assertIsNone(recall.closed_form(0.0))

    def test_incremental_rescore_equals_a_full_rematch(self):
        gate = Gate()
        targets = [b for b in self.labels if RECALL.slice.contains(b)]
        slice_preds = [p for p in self.preds if RECALL.slice.contains(p)]
        base = match(self.labels, self.preds, gate)
        missed = {b.key for b in targets if b.key not in base.matched_labels}
        by_frame_l, by_frame_p = group_by_frame(self.labels), group_by_frame(self.preds)
        target_keys, pred_keys = {b.key for b in targets}, {p.key for p in slice_preds}
        slice_pairs = {lk: pk for lk, pk in base.pairs.items() if lk in target_keys or pk in pred_keys}
        for error in ("drop", "shift", "class_flip"):
            for rate, overlap in ((0.02, 0.0), (0.05, 0.5), (0.08, 1.0)):
                changes, _ = plant(targets, missed, error, rate, overlap, random.Random(f"{error}{rate}"))
                fast, new_targets = _rescore(changes, by_frame_l, by_frame_p, slice_pairs, targets, gate)
                full = match(apply_changes(self.labels, changes), self.preds, gate)
                in_slice = [b for b in new_targets if RECALL.slice.contains(b)]
                for name, fn in METRICS.items():
                    self.assertEqual(fn(in_slice, slice_preds, fast), fn(in_slice, slice_preds, full),
                                     (error, rate, overlap, name))

    def test_two_checks_on_one_slice_see_identical_planted_errors(self):
        a = find_budget(RECALL, self.labels, self.preds, rates=[0.0, 0.03], trials=4, seed=3)
        b = find_budget(PRECISION, self.labels, self.preds, rates=[0.0, 0.03], trials=4, seed=3)
        self.assertEqual([c.means for c in a.cells], [c.means for c in b.cells])

    def test_ties_do_not_count_as_flips(self):
        budget = find_budget(RECALL, self.labels, self.preds, rates=[0.0, 0.04], trials=2, seed=7)
        cell = budget.cells[-1]
        cell.passes = 1  # force a 1-1 split between trials
        self.assertIsNone(budget.flip_rate(cell.overlap))

    def test_other_error_types_lower_both_metrics(self):
        for error in ("shift", "class_flip"):
            budget = find_budget(RECALL, self.labels, self.preds, error=error,
                                 rates=[0.0, 0.05], overlaps=[0.0], trials=3)
            clean, noisy = budget.cells[0].means, budget.cells[-1].means
            self.assertLess(noisy["recall"], clean["recall"] - 0.01, error)
            self.assertLess(noisy["precision"], clean["precision"] - 0.02, error)


if __name__ == "__main__":
    unittest.main()
