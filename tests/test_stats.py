import unittest

from labelbudget.slices import stopping_distance_m
from labelbudget.stats import wilson_interval, zero_failure_sample_size


class ZeroFailureTest(unittest.TestCase):
    def test_textbook_values(self):
        self.assertEqual(zero_failure_sample_size(0.01, 0.95), 299)
        self.assertEqual(zero_failure_sample_size(0.05, 0.95), 59)

    def test_exact_boundary_is_not_rounded_up(self):
        # 0.5^2 == 0.25 exactly, so two audits are enough for 75% confidence
        self.assertEqual(zero_failure_sample_size(0.5, 0.75), 2)

    def test_answer_is_the_smallest_that_works(self):
        for rate in (0.004, 0.01, 0.032, 0.1):
            n = zero_failure_sample_size(rate, 0.95)
            self.assertLessEqual((1 - rate) ** n, 0.05)
            self.assertGreater((1 - rate) ** (n - 1), 0.05)

    def test_tiny_budgets_stay_finite(self):
        n = zero_failure_sample_size(1e-12, 0.95)
        self.assertAlmostEqual(n / 2.995732e12, 1.0, places=5)

    def test_bad_inputs(self):
        for rate, conf in ((0, 0.95), (1, 0.95), (0.01, 1.0), (0.01, 0)):
            with self.assertRaises(ValueError):
                zero_failure_sample_size(rate, conf)


class WilsonTest(unittest.TestCase):
    def test_known_interval(self):
        lo, hi = wilson_interval(270, 300)
        self.assertAlmostEqual(lo, 0.861, places=3)
        self.assertAlmostEqual(hi, 0.929, places=3)

    def test_edges_stay_in_range(self):
        self.assertEqual(wilson_interval(0, 10)[0], 0.0)
        self.assertEqual(wilson_interval(10, 10)[1], 1.0)

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            wilson_interval(1, 0)
        with self.assertRaises(ValueError):
            wilson_interval(5, 4)


class StoppingDistanceTest(unittest.TestCase):
    def test_aashto_value_at_70_mph(self):
        self.assertAlmostEqual(stopping_distance_m(70), 222.2, delta=0.5)


if __name__ == "__main__":
    unittest.main()
