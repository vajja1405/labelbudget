import math
import unittest

from labelbudget.need import WORST_CASE_OVERLAP, explain, miss_budget


class RecallNeedTest(unittest.TestCase):
    def test_pass_has_a_hidden_budget(self):
        need = miss_budget("recall", 0.94, 0.93)  # worst case: every miss is a model miss
        self.assertEqual((need.direction, need.overlap), ("hidden", 1.0))
        self.assertAlmostEqual(need.miss_budget, 1 - 0.93 / 0.94, places=12)
        self.assertAlmostEqual(need.miss_budget, 0.010638, places=6)
        self.assertAlmostEqual(need.required_label_recall, 0.989362, places=6)
        self.assertEqual(need.audit_objects(), 281)

    def test_half_overlap_doubles_the_budget(self):
        need = miss_budget("recall", 0.94, 0.93, overlap=0.5)
        self.assertAlmostEqual(need.miss_budget, 0.021277, places=6)
        self.assertEqual(need.audit_objects(), 140)

    def test_random_misses_cannot_flip_recall(self):
        self.assertIsNone(miss_budget("recall", 0.94, 0.93, overlap=0.0))

    def test_fail_has_an_added_budget_equal_to_the_demo_formula(self):
        need = miss_budget("recall", 1407 / 1575, 0.93)
        self.assertEqual(need.direction, "added")
        self.assertAlmostEqual(need.miss_budget, 1 - (1407 / 1575) / 0.93, places=12)
        self.assertAlmostEqual(need.miss_budget, 0.039427, places=6)
        self.assertEqual(need.audit_objects(), 75)
        self.assertEqual(need.audit_frames(1575 / 2000), 96)

    def test_no_margin_does_not_crash(self):
        need = miss_budget("recall", 0.93, 0.93)
        self.assertEqual(need.miss_budget, 0.0)
        self.assertIsNone(need.audit_objects())
        self.assertIn("No margin", " ".join(explain(need)))

    def test_hidden_budget_is_exactly_where_true_recall_hits_the_bar(self):
        # measured R on labels missing a share m (all model misses) means true recall R * (1 - m)
        for measured, bar in ((0.94, 0.93), (0.99, 0.9), (0.5, 0.45)):
            m = miss_budget("recall", measured, bar).miss_budget
            self.assertAlmostEqual(measured * (1 - m), bar, places=12)


class PrecisionNeedTest(unittest.TestCase):
    def test_fail_has_a_hidden_budget(self):
        need = miss_budget("precision", 0.92, 0.93)  # worst case: misses at random
        self.assertEqual((need.direction, need.overlap), ("hidden", 0.0))
        self.assertAlmostEqual(need.miss_budget, 0.010753, places=6)

    def test_pass_has_an_added_budget(self):
        need = miss_budget("precision", 1400 / 1463, 0.93)
        self.assertEqual(need.direction, "added")
        self.assertAlmostEqual(need.miss_budget, 0.028150, places=6)

    def test_misses_on_model_misses_cannot_flip_precision(self):
        self.assertIsNone(miss_budget("precision", 0.95, 0.93, overlap=1.0))
        self.assertIsNone(miss_budget("precision", 0.93, 0.93, overlap=1.0))

    def test_formula_round_trip(self):
        # p * (1 - m) / (1 - o * m) lands exactly on the bar at the budget
        for p, bar, o in ((0.957, 0.93, 0.0), (0.957, 0.93, 0.5), (0.99, 0.95, 0.25)):
            m = miss_budget("precision", p, bar, o).miss_budget
            self.assertAlmostEqual(p * (1 - m) / (1 - o * m), bar, places=12)


class InputTest(unittest.TestCase):
    def test_worst_cases(self):
        self.assertEqual(WORST_CASE_OVERLAP, {"recall": 1.0, "precision": 0.0})

    def test_bad_inputs(self):
        for args in (("f1", 0.9, 0.8), ("recall", 1.2, 0.9), ("recall", 0.9, -0.1),
                     ("recall", True, 0.9), ("recall", 0.9, 0.8, 1.5)):
            with self.assertRaises(ValueError):
                miss_budget(*args)

    def test_bar_of_zero_always_passes(self):
        self.assertIsNone(miss_budget("recall", 0.0, 0.0))
        self.assertIsNone(miss_budget("precision", 0.0, 0.0))

    def test_unreachable_budget_is_none(self):
        self.assertIsNone(miss_budget("recall", 0.0, 0.9))  # would need every label gone
        self.assertTrue(math.isclose(miss_budget("recall", 0.45, 0.9).miss_budget, 0.5))


if __name__ == "__main__":
    unittest.main()
