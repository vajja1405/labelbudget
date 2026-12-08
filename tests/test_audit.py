import unittest

from labelbudget.audit import audit_check
from labelbudget.checks import check_from_dict
from labelbudget.match import match
from labelbudget.synth import SceneConfig, blind_audit, make_scenes, with_label_misses

SLICE = {"lanes": [0], "range_m": [150, 250], "classes": ["car", "truck", "motorcycle"]}
RECALL = check_from_dict({"name": "r", "metric": "recall", "min": 0.93, "slice": SLICE})


class AuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.truth, cls.preds = make_scenes(7, SceneConfig(frames=1000))
        cls.true_hits, cls.n = RECALL.counts(cls.truth, cls.preds, match(cls.truth, cls.preds))
        # just enough correlated misses to push the (truly failing) check over its bar
        rate = 1 - (cls.true_hits / cls.n) / RECALL.minimum + 0.015
        cls.noisy = with_label_misses(cls.truth, cls.preds, rate, 1.0, seed=7, slc=RECALL.slice)

    def test_perfect_labels_have_no_misses_and_the_verdict_holds(self):
        result = audit_check(RECALL, self.truth, self.preds, blind_audit(self.truth, 0.3))
        self.assertEqual(result.label_misses, 0)
        self.assertIsNone(result.overlap)
        self.assertEqual(result.verdict(), "verdict holds")

    def test_full_audit_recovers_the_true_recall_exactly(self):
        result = audit_check(RECALL, self.noisy, self.preds, blind_audit(self.truth, 1.0))
        dropped = self.n - sum(1 for b in self.noisy if RECALL.slice.contains(b))
        self.assertEqual(result.label_misses, dropped)
        self.assertEqual(result.shared_misses, dropped)  # overlap 1: every miss is a model miss
        estimate, _, _ = result.corrected_recall()
        self.assertAlmostEqual(estimate, self.true_hits / self.n, places=12)

    def test_partial_audit_catches_a_pass_made_by_label_errors(self):
        result = audit_check(RECALL, self.noisy, self.preds, blind_audit(self.truth, 0.25))
        self.assertTrue(RECALL.passes(result.measured))       # the labels say PASS ...
        _, low, high = result.corrected_recall()
        self.assertLess(high, RECALL.minimum)                  # ... the audit says FAIL
        self.assertTrue(result.verdict().startswith("verdict flips"))

    def test_no_audit_draw_certifies_the_false_pass(self):
        # these labels are only just over the bar, so some 25% audits are "uncertain"; none says "holds"
        verdicts = [audit_check(RECALL, self.noisy, self.preds, blind_audit(self.truth, 0.25, seed)).verdict()
                    for seed in range(40)]
        self.assertFalse(any(v == "verdict holds" for v in verdicts))
        self.assertGreaterEqual(sum(v.startswith("verdict flips") for v in verdicts), 30)

    def test_demo_catch_does_not_depend_on_a_lucky_audit_draw(self):
        truth, preds = make_scenes(7, SceneConfig())
        noisy = with_label_misses(truth, preds, 0.04, 1.0, seed=7, slc=RECALL.slice)
        flips = sum(audit_check(RECALL, noisy, preds, blind_audit(truth, 0.25, seed)).verdict()
                    .startswith("verdict flips") for seed in range(40))
        self.assertEqual(flips, 40)

    def test_audit_ids_do_not_leak_label_ids(self):
        audit = blind_audit(self.truth, 0.1)
        self.assertTrue(all(a.id.startswith("a") for a in audit))

    def test_bad_inputs(self):
        with self.assertRaisesRegex(ValueError, "audit file is empty"):
            audit_check(RECALL, self.truth, self.preds, [])
        with self.assertRaises(ValueError):
            blind_audit(self.truth, 0.0)


if __name__ == "__main__":
    unittest.main()
