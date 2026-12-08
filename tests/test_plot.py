import unittest
import xml.etree.ElementTree as ET

from labelbudget.budget import find_budget
from labelbudget.checks import check_from_dict
from labelbudget.plot import REPLAY_TITLE, budget_svg, replay_svg
from labelbudget.synth import SceneConfig, make_scenes

SLICE = {"lanes": [0], "range_m": [150, 250], "classes": ["car", "truck", "motorcycle"]}


class PlotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        labels, preds = make_scenes(7, SceneConfig(frames=400))
        rates = [0.0, 0.03, 0.06, 0.09]
        cls.recall = find_budget(check_from_dict({"name": "r", "metric": "recall", "min": 0.93, "slice": SLICE}),
                                 labels, preds, rates=rates, trials=3)
        cls.precision = find_budget(check_from_dict({"name": "p", "metric": "precision", "min": 0.93,
                                                     "slice": SLICE}),
                                    labels, preds, rates=rates, trials=3)

    def test_svg_is_well_formed_and_accessible(self):
        svg = budget_svg([self.recall, self.precision], [0.0, 1.0], subtitle="test")
        root = ET.fromstring(svg)
        ns = "{http://www.w3.org/2000/svg}"
        self.assertEqual(root.get("role"), "img")
        self.assertIsNotNone(root.find(f"{ns}title"))
        self.assertIn("verdict", root.find(f"{ns}desc").text)
        self.assertEqual(len(root.findall(f"{ns}polyline")), 4)  # 2 metrics x 2 overlaps

    def test_too_many_overlaps_is_an_error_not_a_silent_cut(self):
        with self.assertRaisesRegex(ValueError, "at most 3 overlaps"):
            budget_svg(self.recall, [0.0, 0.25, 0.5, 1.0])

    def test_colour_follows_the_series_not_its_position(self):
        three = find_budget(check_from_dict({"name": "r", "metric": "recall", "min": 0.93, "slice": SLICE}),
                            *make_scenes(7, SceneConfig(frames=200)), rates=[0.0, 0.05], overlaps=[0.0, 0.5, 1.0],
                            trials=2)

        def stroke(overlaps, name):
            root = ET.fromstring(budget_svg(three, overlaps))
            ns = "{http://www.w3.org/2000/svg}"
            texts = [t.text for t in root.iter(f"{ns}text")]
            keys = [line.get("style") for line in root.iter(f"{ns}line") if line.get("class") == "line"]
            return keys[[t for t in texts if t.startswith("label misses") or "% of label misses" in t].index(name)]
        on_misses = "label misses on objects the model also missed"
        self.assertEqual(stroke([0.0, 1.0], on_misses), "stroke:var(--s1)")
        self.assertEqual(stroke([0.0, 0.5, 1.0], on_misses), "stroke:var(--s1)")   # as on the page
        self.assertEqual(stroke([1.0], on_misses), "stroke:var(--s1)")
        self.assertEqual(stroke([0.0, 0.5, 1.0], "50% of label misses on model misses, rest at random"),
                         "stroke:var(--s2)")

    def test_wording_follows_the_error_type(self):
        labels, preds = make_scenes(7, SceneConfig(frames=200))
        shifted = find_budget(check_from_dict({"name": "s", "metric": "recall", "min": 0.9, "slice": SLICE}),
                              labels, preds, error="shift", rates=[0.0, 0.05], trials=2)
        svg = budget_svg(shifted, [0.0, 1.0])
        self.assertIn("recall &gt;= 0.900", svg)  # default title: the check's requirement
        self.assertIn("planted shift error", svg)
        self.assertNotIn("missing", svg)
        self.assertIn("missing", budget_svg(self.recall, [0.0, 1.0]))

    def test_rejects_checks_on_different_slices(self):
        other = find_budget(check_from_dict({"name": "o", "metric": "precision", "min": 0.9,
                                             "slice": {"range_m": [0, 50]}}),
                            *make_scenes(1, SceneConfig(frames=50)), rates=[0.0], trials=1)
        with self.assertRaisesRegex(ValueError, "share a slice"):
            budget_svg([self.recall, other], [0.0, 1.0])


class ReplayPlotTest(unittest.TestCase):
    """The chart of a `replay` report's missing-label sweep, on a small made-up report."""

    @staticmethod
    def report(rates=(0.01, 0.05, 0.2)):
        def rows(share):
            return [{"placement": placement, "rate": rate, "hidden_share": share(placement, rate)}
                    for placement in ("random", "lane_changers") for rate in rates]
        return {"following": {"fail": 3, "misses": rows(lambda p, r: r * (4 if p == "lane_changers" else 2))},
                "hazard": {"fail": 1234, "misses": rows(lambda p, r: r)}}

    def test_svg_is_well_formed_and_accessible(self):
        svg = replay_svg(self.report(), subtitle="a made-up report")
        root = ET.fromstring(svg)
        ns = "{http://www.w3.org/2000/svg}"
        self.assertEqual(root.get("role"), "img")
        self.assertEqual(root.find(f"{ns}title").text, REPLAY_TITLE)
        described = root.find(f"{ns}desc").text
        self.assertIn("Following check, labels missing lane changers first: 4.0% of its 3 real failures hidden at "
                      "1% missing, 80.0% at 20%.", described)
        self.assertIn("Hazard check, labels missing at random: 1.0% of its 1,234 real failures", described)
        self.assertEqual(len(root.findall(f"{ns}polyline")), 4)   # 2 checks x 2 placements
        texts = [t.text for t in root.iter(f"{ns}text")]
        for want in ("a made-up report", "labels missing at random", "lane changers first 80.0%", "at random 40.0%",
                     "Hazard check: share of its 1,234 real failures that now pass", "1%", "5%", "20%",
                     "share of labels missing (log scale)"):
            self.assertIn(want, texts)

    def test_same_report_same_bytes(self):
        self.assertEqual(replay_svg(self.report()), replay_svg(self.report()))

    def test_a_report_without_rows_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "nothing to plot"):
            replay_svg(self.report(rates=()))


if __name__ == "__main__":
    unittest.main()
