import random
import unittest

from labelbudget.label_errors import (ERRORS, SHIFT_FRACTION, apply_changes, count_for_rate,
                                      pick_targets, plant, register_error, shared_count)
from labelbudget.records import CLASSES, Box


def boxes(n, cls="car"):
    return [Box(0, f"o{i:03d}", cls, 150.0 + i, 0.0) for i in range(n)]


class CountTest(unittest.TestCase):
    def test_rounds_half_up(self):
        self.assertEqual(count_for_rate(0.05, 1575), 79)   # 78.75
        self.assertEqual(count_for_rate(0.5, 3), 2)        # 1.5 rounds up
        self.assertEqual(count_for_rate(0.0, 100), 0)
        self.assertEqual(count_for_rate(1.0, 7), 7)
        self.assertEqual(count_for_rate(0.02, 1575), 32)   # 31.5 rounds up despite float error

    def test_rate_out_of_range(self):
        with self.assertRaises(ValueError):
            count_for_rate(1.5, 10)


class PickTargetsTest(unittest.TestCase):
    def setUp(self):
        self.targets = boxes(100)
        self.missed = {b.key for b in self.targets[:20]}

    def test_full_overlap_picks_only_model_misses(self):
        picks = pick_targets(self.targets, self.missed, 15, 1.0, random.Random(1))
        self.assertEqual(len(picks), 15)
        self.assertTrue(all(b.key in self.missed for b in picks))

    def test_full_overlap_falls_back_when_misses_run_out(self):
        picks = pick_targets(self.targets, self.missed, 30, 1.0, random.Random(1))
        self.assertEqual(len({b.key for b in picks}), 30)
        self.assertEqual(sum(b.key in self.missed for b in picks), 20)

    def test_zero_overlap_is_random_and_distinct(self):
        picks = pick_targets(self.targets, self.missed, 50, 0.0, random.Random(2))
        self.assertEqual(len({b.key for b in picks}), 50)
        self.assertLess(sum(b.key in self.missed for b in picks), 20)

    def test_same_seed_same_picks_regardless_of_input_order(self):
        shuffled = list(self.targets)
        random.Random(9).shuffle(shuffled)
        a = pick_targets(self.targets, self.missed, 10, 0.5, random.Random(4))
        b = pick_targets(shuffled, self.missed, 10, 0.5, random.Random(4))
        self.assertEqual(a, b)

    def test_two_stage_draw_puts_round_o_k_on_model_misses_first(self):
        for overlap, k in ((0.5, 10), (0.25, 8), (0.75, 12), (0.5, 5)):
            picks = pick_targets(self.targets, self.missed, k, overlap, random.Random(3))
            shared = shared_count(overlap, k)
            self.assertEqual(len({b.key for b in picks}), k)
            self.assertTrue(all(b.key in self.missed for b in picks[:shared]))
            self.assertGreaterEqual(sum(b.key in self.missed for b in picks), shared)

    def test_shared_count_rounds_half_up(self):
        self.assertEqual(shared_count(0.5, 5), 3)
        self.assertEqual(shared_count(0.25, 2), 1)
        self.assertEqual(shared_count(0.0, 9), 0)
        self.assertEqual(shared_count(1.0, 9), 9)

    def test_overlap_out_of_range(self):
        with self.assertRaises(ValueError):
            pick_targets(self.targets, self.missed, 1, 1.2, random.Random(0))


class ErrorTypesTest(unittest.TestCase):
    def test_drop_removes(self):
        targets = boxes(10)
        changes, k = plant(targets, set(), "drop", 0.3, 0.0, random.Random(0))
        self.assertEqual(k, 3)
        self.assertEqual(len(apply_changes(targets, changes)), 7)

    def test_shift_moves_along_the_road_only(self):
        box = Box(0, "o1", "car", 200.0, 0.4)
        moved = ERRORS["shift"](box, random.Random(0))
        self.assertAlmostEqual(abs(moved.x - box.x), 200.0 * SHIFT_FRACTION)
        self.assertEqual((moved.y, moved.cls, moved.key), (box.y, box.cls, box.key))

    def test_class_flip_picks_another_known_class(self):
        box = Box(0, "o1", "truck", 90.0, 0.0)
        for seed in range(20):
            flipped = ERRORS["class_flip"](box, random.Random(seed))
            self.assertIn(flipped.cls, CLASSES)
            self.assertNotEqual(flipped.cls, "truck")

    def test_unknown_error_type(self):
        with self.assertRaisesRegex(ValueError, "unknown error type"):
            plant(boxes(3), set(), "teleport", 0.5, 0.0, random.Random(0))

    def test_names_are_unique(self):
        with self.assertRaises(ValueError):
            register_error("drop")(lambda box, rng: None)


if __name__ == "__main__":
    unittest.main()
