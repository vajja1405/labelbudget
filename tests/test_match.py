import random
import unittest

from labelbudget.match import Gate, match, match_frame
from labelbudget.records import Box
from labelbudget.synth import SceneConfig, make_scenes


def L(i, x, y=0.0, cls="car", frame=0):
    return Box(frame, f"o{i}", cls, x, y)


def P(i, x, y=0.0, cls="car", frame=0):
    return Box(frame, f"p{i}", cls, x, y)


class GateTest(unittest.TestCase):
    def test_never_matches_across_lanes(self):
        self.assertEqual(match_frame([L(1, 100.0, 0.0)], [P(1, 100.0, 3.66)]), {})

    def test_longitudinal_gate_grows_with_range(self):
        # gate = 2 m + 4% of range: 10 m at 200 m, 4 m at 50 m
        self.assertEqual(match_frame([L(1, 200.0)], [P(1, 209.9)]), {"o1": "p1"})
        self.assertEqual(match_frame([L(1, 50.0)], [P(1, 59.9)]), {})

    def test_class_must_agree(self):
        self.assertEqual(match_frame([L(1, 80.0, cls="car")], [P(1, 80.0, cls="truck")]), {})


class MatchFrameTest(unittest.TestCase):
    def test_one_to_one_closest_first(self):
        labels = [L(1, 100.0), L(2, 104.0)]
        preds = [P(1, 101.0), P(2, 100.2)]
        self.assertEqual(match_frame(labels, preds), {"o1": "p2", "o2": "p1"})

    def test_extra_prediction_stays_unmatched(self):
        result = match_frame([L(1, 100.0)], [P(1, 100.5), P(2, 100.1)])
        self.assertEqual(result, {"o1": "p2"})

    def test_input_order_never_changes_the_result(self):
        labels, preds = make_scenes(3, SceneConfig(frames=200))
        expected = match(labels, preds).pairs
        rng = random.Random(0)
        for _ in range(3):
            rng.shuffle(labels)
            rng.shuffle(preds)
            self.assertEqual(match(labels, preds).pairs, expected)

    def test_frames_are_matched_separately(self):
        labels = [L(1, 100.0, frame=0)]
        preds = [P(1, 100.0, frame=1)]
        self.assertEqual(match(labels, preds).pairs, {})

    def test_custom_gate(self):
        tight = Gate(lateral_m=0.5, longitudinal_base_m=0.5, longitudinal_per_m=0.0)
        self.assertEqual(match_frame([L(1, 100.0)], [P(1, 101.0)], tight), {})


if __name__ == "__main__":
    unittest.main()
