import random
import unittest

from labelbudget.checks import check_from_dict
from labelbudget.cli import DEMO_CHECKS
from labelbudget.label_errors import plant
from labelbudget.match import group_by_frame, match, match_frame
from labelbudget.need import miss_budget
from labelbudget.pipeline import ReviewPlan, describe, draft_q, flip_miss_rate, measured_recall
from labelbudget.synth import make_scenes


class ClosedFormTest(unittest.TestCase):
    def test_independent_blind_spots_give_the_base_rate(self):
        self.assertAlmostEqual(draft_q(0.9, 0.95, 0.0), 0.1, places=12)

    def test_identical_blind_spots_put_every_miss_on_a_model_miss(self):
        self.assertAlmostEqual(draft_q(0.9, 0.95, 1.0), 1.0, places=12)

    def test_shared_misses_are_capped_by_the_model_misses(self):
        # The draft misses 30% but the model only misses 10%: at most a third can be shared.
        q = draft_q(0.9, 0.7, 1.0)
        self.assertAlmostEqual(q * 0.3, 0.1, places=12)

    def test_matches_the_overlap_formula_in_need(self):
        # With no review, the draft's misses are planted exactly like the overlap knob,
        # so measured recall must equal need.py's r / (1 - o*m).
        for r in (0.8, 0.8933, 0.97):
            for a in (0.9, 0.95, 0.99):
                for s in (0.0, 0.25, 0.5, 1.0):
                    k = 1 - a
                    if s * k > 1 - r:
                        continue
                    plan = ReviewPlan(true_recall=r, auto_recall=a, shared=s, catch=0.0, minimum=0.9)
                    self.assertAlmostEqual(plan.measured, r / (1 - s * k), places=12)

    def test_review_keeps_the_overlap_and_scales_the_misses(self):
        plan = ReviewPlan(true_recall=0.8933, auto_recall=0.93, shared=0.9, catch=0.3, minimum=0.93)
        self.assertAlmostEqual(plan.miss_rate, 0.07 * 0.7, places=12)
        self.assertAlmostEqual(plan.q, draft_q(0.8933, 0.93, 0.9), places=12)

    def test_flip_point_lands_on_the_bar(self):
        for r, q, t in ((0.8933, 0.9, 0.93), (0.85, 0.5, 0.9), (0.95, 0.01, 0.93)):
            m = flip_miss_rate(r, q, t)
            self.assertIsNotNone(m)
            self.assertAlmostEqual(measured_recall(r, m, q), t, places=12)

    def test_no_flip_when_misses_lean_the_wrong_way(self):
        self.assertIsNone(flip_miss_rate(0.8933, 1 - 0.8933, 0.93))  # random misses leave recall alone
        self.assertIsNone(flip_miss_rate(0.95, 0.5, 0.93))           # a PASS cannot be inflated into a FAIL

    def test_min_catch_is_the_boundary(self):
        base = dict(true_recall=0.8933, auto_recall=0.93, shared=0.9, minimum=0.93)
        kind, floor = ReviewPlan(catch=0.0, **base).catch_rule()
        self.assertEqual(kind, "at_least")
        self.assertAlmostEqual(floor, 0.3718, places=3)
        # With h = 1 it is the flip point of the overlap formula: 1 - m*/k.
        q0 = draft_q(0.8933, 0.93, 0.9)
        self.assertAlmostEqual(floor, 1 - flip_miss_rate(0.8933, q0, 0.93) / 0.07, places=12)
        self.assertTrue(ReviewPlan(catch=floor - 1e-6, **base).seen_passes)   # still a false PASS
        self.assertFalse(ReviewPlan(catch=floor + 1e-6, **base).seen_passes)  # right again
        self.assertEqual(ReviewPlan(catch=0.0, true_recall=0.8933, auto_recall=0.99, shared=0.9,
                                    minimum=0.93).catch_rule(), ("any", None))

    def test_harder_misses_need_more_review(self):
        base = dict(true_recall=0.8933, auto_recall=0.93, shared=0.9, minimum=0.93, catch=0.0)
        floors = [ReviewPlan(hard_ratio=h, **base).catch_rule()[1] for h in (1.0, 0.7, 0.5)]
        self.assertEqual(floors, sorted(floors))
        self.assertAlmostEqual(floors[-1], 0.7497, places=3)

    def test_no_catch_rate_fixes_review_that_misses_the_hard_ones(self):
        base = dict(true_recall=0.8933, auto_recall=0.93, shared=0.9, minimum=0.93)
        plan = ReviewPlan(catch=1.0, hard_ratio=0.3, **base)
        self.assertEqual(plan.catch_rule(), ("none", None))
        self.assertTrue(plan.seen_passes)  # every other miss caught, and still a false PASS
        h_min = plan.min_hard_ratio()
        self.assertAlmostEqual(h_min, 0.3768, places=3)
        self.assertTrue(ReviewPlan(catch=1.0, hard_ratio=h_min - 1e-6, **base).seen_passes)
        self.assertFalse(ReviewPlan(catch=1.0, hard_ratio=h_min + 1e-6, **base).seen_passes)
        self.assertEqual(ReviewPlan(catch=1.0, hard_ratio=h_min + 1e-3, **base).catch_rule()[0], "at_least")

    def test_review_can_create_a_false_pass(self):
        # Random draft misses leave recall alone, so the FAIL is right with no review. A review that
        # finds only the misses the model found leaves the ones it also missed, which inflate recall.
        base = dict(true_recall=0.8933, auto_recall=0.5, shared=0.0, minimum=0.93, hard_ratio=0.0)
        self.assertFalse(ReviewPlan(catch=0.0, **base).seen_passes)
        kind, ceiling = ReviewPlan(catch=0.0, **base).catch_rule()
        self.assertEqual(kind, "at_most")
        self.assertFalse(ReviewPlan(catch=ceiling - 1e-6, **base).seen_passes)
        self.assertTrue(ReviewPlan(catch=ceiling + 1e-6, **base).seen_passes)
        self.assertTrue(ReviewPlan(catch=1.0, **base).seen_passes)

    def test_catch_rule_agrees_with_the_verdict_everywhere(self):
        for r in (0.8, 0.8933, 0.92, 0.95):
            for a in (0.5, 0.8, 0.93, 0.99):
                for s in (0.0, 0.5, 1.0):
                    for h in (0.0, 0.3, 0.7, 1.0):
                        kind, value = ReviewPlan(r, a, s, 0.0, 0.93, h).catch_rule()
                        for i in range(101):
                            c = i / 100
                            if value is not None and abs(c - value) < 1e-9:
                                continue
                            right = ReviewPlan(r, a, s, c, 0.93, h).verdict_right
                            want = {"any": True, "nothing": True, "none": False,
                                    "at_least": value is not None and c > value,
                                    "at_most": value is not None and c < value}[kind]
                            self.assertEqual(right, want, (r, a, s, h, c, kind, value))

    def test_a_true_pass_is_never_flipped(self):
        # Draft misses never lean towards objects the model found, so measured recall never drops below r.
        for a in (0.5, 0.93):
            for s in (0.0, 1.0):
                for h in (0.0, 1.0):
                    for c in (0.0, 0.5, 1.0):
                        plan = ReviewPlan(0.95, a, s, c, 0.93, h)
                        self.assertGreaterEqual(plan.measured, 0.95 - 1e-12)
                        self.assertIsNone(plan.min_hard_ratio())

    def test_true_recall_on_the_bar_is_a_right_pass(self):
        # With independent blind spots, measured recall equals true recall in the math. Rounding gave
        # 0.9499999999999998 against a bar of 0.95, and the planner called a right PASS wrong.
        for r in (0.5, 0.9, 0.93, 0.95, 0.97, 0.99):
            for a in (0.5, 0.85, 0.95, 0.99):
                for c in (0.0, 0.3, 0.6, 1.0):
                    for h in (1.0, 0.5, 0.0):
                        plan = ReviewPlan(true_recall=r, auto_recall=a, shared=0.0, catch=c, minimum=r, hard_ratio=h)
                        with self.subTest(r=r, a=a, c=c, h=h):
                            self.assertTrue(plan.seen_passes)
                            self.assertTrue(plan.verdict_right)
                            self.assertEqual(plan.catch_rule(), ("any", None))
        lines = describe(ReviewPlan(0.95, 0.95, 0.0, 0.0, 0.95))
        self.assertIn("-> PASS, which is right.", " ".join(lines))

    def test_true_recall_zero_is_not_an_error(self):
        # Rounding put measured recall at about -1e-13, which the `need` step rejected.
        plan = ReviewPlan(true_recall=0.0, auto_recall=0.001, shared=0.25, catch=0.0, minimum=0.05)
        self.assertEqual(plan.measured, 0.0)
        self.assertFalse(plan.seen_passes)
        self.assertTrue(plan.verdict_right)
        self.assertIn("Recall the check sees: 0.000 (true 0.000) -> FAIL, which is right.", " ".join(describe(plan)))

    def test_min_shared_is_where_the_verdict_goes_wrong(self):
        base = dict(true_recall=0.8933, auto_recall=0.93, minimum=0.93)
        s = ReviewPlan(shared=0.9, catch=0.3, **base).min_shared()
        self.assertAlmostEqual(s, 0.809, places=3)
        self.assertFalse(ReviewPlan(shared=s - 1e-6, catch=0.3, **base).seen_passes)
        self.assertTrue(ReviewPlan(shared=s + 1e-6, catch=0.3, **base).seen_passes)
        self.assertEqual(ReviewPlan(shared=0.1, catch=0.3, **base).min_shared(), s)   # not the plan's own value
        self.assertAlmostEqual(ReviewPlan(shared=0.9, catch=0.0, **base).min_shared(), 0.564, places=3)
        # A review that catches 60% of every kind of miss: no amount of sharing flips the verdict ...
        self.assertIsNone(ReviewPlan(shared=0.9, catch=0.6, **base).min_shared())
        # ... but one that finds the misses the model also missed half as well is flipped from 0.80 up.
        self.assertAlmostEqual(ReviewPlan(shared=0.9, catch=0.6, hard_ratio=0.5, **base).min_shared(), 0.80, places=2)
        # Review that filters out only the harmless misses flips the verdict even for independent blind spots.
        self.assertEqual(ReviewPlan(0.8933, 0.5, 0.0, 0.9, 0.93, hard_ratio=0.0).min_shared(), 0.0)
        # No threshold for a model that truly passes, or a draft that misses nothing.
        self.assertIsNone(ReviewPlan(0.95, 0.93, 0.9, 0.3, 0.93).min_shared())
        self.assertIsNone(ReviewPlan(0.8933, 1.0, 0.9, 0.3, 0.93).min_shared())

    def test_min_shared_against_every_value(self):
        steps = [i / 200 for i in range(201)]
        seen = set()
        for r in (0.5, 0.8, 0.8933, 0.929):
            for a in (0.3, 0.85, 0.93, 0.999):
                for c in (0.0, 0.3, 0.6, 0.99, 1.0):
                    for h in (0.0, 0.5, 1.0):
                        plan = ReviewPlan(r, a, 0.5, c, 0.93, h)
                        s = plan.min_shared()
                        wrong = [ReviewPlan(r, a, x, c, 0.93, h).seen_passes for x in steps]
                        with self.subTest(r=r, a=a, c=c, h=h):
                            self.assertEqual(wrong, sorted(wrong))   # once wrong, wrong for every larger value
                            if s is None:
                                self.assertFalse(any(wrong))
                            elif s == 0:
                                self.assertTrue(all(wrong))
                            else:
                                self.assertEqual(wrong, [x >= s for x in steps])
                            seen.add("none" if s is None else "zero" if s == 0 else "between")
        self.assertEqual(seen, {"none", "zero", "between"})

    def test_owner_need_flags_the_false_pass(self):
        plan = ReviewPlan(true_recall=0.8933, auto_recall=0.93, shared=0.9, catch=0.3, minimum=0.93)
        need = plan.owner_need()
        self.assertEqual(need, miss_budget("recall", plan.measured, 0.93))
        self.assertLess(plan.label_recall, need.required_label_recall)

    def test_validation(self):
        with self.assertRaises(ValueError):
            ReviewPlan(true_recall=0.9, auto_recall=0.0, shared=0.5, catch=0.5, minimum=0.9)
        with self.assertRaises(ValueError):
            ReviewPlan(true_recall=0.9, auto_recall=0.9, shared=1.5, catch=0.5, minimum=0.9)
        with self.assertRaises(ValueError):
            ReviewPlan(true_recall=0.9, auto_recall=0.9, shared=0.5, catch=True, minimum=0.9)
        with self.assertRaises(ValueError):
            ReviewPlan(true_recall=0.9, auto_recall=0.9, shared=0.5, catch=0.5, minimum=0.9, hard_ratio=1.5)

    def test_describe(self):
        lines = describe(ReviewPlan(true_recall=0.8933, auto_recall=0.93, shared=0.9, catch=0.3, minimum=0.93))
        text = "\n".join(lines)
        self.assertIn("which is wrong", text)
        self.assertIn("at least 37.2%", text)
        self.assertIn("NOT met", text)
        self.assertIn("the verdict goes wrong once --shared reaches 0.81 (here it is 0.9)", text)
        text = "\n".join(describe(ReviewPlan(true_recall=0.8933, auto_recall=0.93, shared=0.9, catch=0.6, minimum=0.93)))
        self.assertIn("which is right", text)
        self.assertIn("no value of --shared ends in a wrong PASS", text)
        text = "\n".join(describe(ReviewPlan(0.8933, 0.5, 0.0, 0.9, 0.93, hard_ratio=0.0)))
        self.assertIn("even independent misses (--shared 0) end in a wrong PASS", text)
        self.assertNotIn("Blind spots", "\n".join(describe(ReviewPlan(0.95, 0.93, 0.9, 0.3, 0.93))))
        lines = describe(ReviewPlan(true_recall=0.9, auto_recall=1.0, shared=0.5, catch=0.0, minimum=0.93))
        self.assertIn("nothing for review to catch", "\n".join(lines))
        text = "\n".join(describe(ReviewPlan(0.8933, 0.93, 0.9, 0.9, 0.93, hard_ratio=0.3)))
        self.assertIn("No catch rate keeps the verdict right", text)
        self.assertIn("--hard-ratio above 0.38", text)
        text = "\n".join(describe(ReviewPlan(0.8933, 0.5, 0.0, 0.9, 0.93, hard_ratio=0.0)))
        self.assertIn("or more of the draft's misses on objects the model found makes the verdict wrong", text)


class SimulationTest(unittest.TestCase):
    """The closed form against planted drafts and reviews on the synthetic data, with re-matching."""

    @classmethod
    def setUpClass(cls):
        cls.labels, cls.preds = make_scenes(7)
        cls.check = check_from_dict(DEMO_CHECKS["checks"][0])
        cls.base = match(cls.labels, cls.preds)
        cls.targets = [b for b in cls.labels if cls.check.slice.contains(b)]
        cls.missed = {b.key for b in cls.targets if b.key not in cls.base.matched_labels}
        cls.labels_by_frame = group_by_frame(cls.labels)
        cls.preds_by_frame = group_by_frame(cls.preds)
        num, den = cls.check.counts(cls.labels, cls.preds, cls.base)
        cls.true_recall = num / den

    def simulate(self, auto_recall, shared, catch, hard_ratio=1.0, trials=60):
        total = 0.0
        for trial in range(trials):
            rng = random.Random(f"review:{auto_recall}:{shared}:{catch}:{trial}")
            changes, _ = plant(self.targets, self.missed, "drop", 1 - auto_recall, shared, rng)
            # Review adds back each planted miss with probability catch, or hard_ratio * catch if the
            # model also missed that object.
            kept = {key: new for key, new in sorted(changes.items())
                    if rng.random() >= (hard_ratio * catch if key in self.missed else catch)}
            pairs = dict(self.base.pairs)
            for frame in {key[0] for key in kept}:
                for box in self.labels_by_frame[frame]:
                    pairs.pop(box.key, None)
                frame_labels = [b for b in self.labels_by_frame[frame] if b.key not in kept]
                for lid, pid in match_frame(frame_labels, self.preds_by_frame.get(frame, [])).items():
                    pairs[(frame, lid)] = (frame, pid)
            in_slice = [b for b in self.targets if b.key not in kept]
            hits = sum(1 for b in in_slice if b.key in pairs)
            total += hits / len(in_slice)
        return total / trials

    def test_closed_form_matches_simulation(self):
        for a, s, c, h in ((0.93, 0.9, 0.3, 1.0), (0.95, 0.5, 0.0, 1.0), (0.9, 1.0, 0.5, 1.0), (0.96, 0.0, 0.2, 1.0),
                           (0.93, 0.9, 0.9, 0.3), (0.9, 0.5, 0.8, 0.5), (0.8, 0.0, 0.9, 0.0)):
            plan = ReviewPlan(true_recall=self.true_recall, auto_recall=a, shared=s, catch=c, minimum=0.93,
                              hard_ratio=h)
            with self.subTest(auto_recall=a, shared=s, catch=c, hard_ratio=h):
                self.assertAlmostEqual(self.simulate(a, s, c, h), plan.measured, delta=0.002)


if __name__ == "__main__":
    unittest.main()
