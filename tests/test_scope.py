import unittest

from labelbudget.hazard import build_hazard_suite
from labelbudget.scope import AHEAD, BESIDE, EITHER, nearest_ahead, nearest_beside, scope_table
from labelbudget.suite import build_suite
from labelbudget.tracks import cut_scenario

from tests.roads import LANES, random_log, toy_log


class DistanceTest(unittest.TestCase):
    def setUp(self):
        self.log = toy_log()
        self.first = cut_scenario(self.log, "e1", 0, 100)
        self.agents = {a.id: a for a in self.first.agents}
        self.next_lanes = [LANES[0], LANES[2]]

    def test_ahead_is_bumper_to_bumper_in_the_egos_path(self):
        self.assertAlmostEqual(nearest_ahead(self.first, self.agents["lead"], 0.0), 60.0 - 4.5, places=9)
        self.assertIsNone(nearest_ahead(self.first, self.agents["cut"], 0.0))       # a lane away all window

    def test_beside_is_along_the_road_in_a_next_lane(self):
        # cut starts 90.5 m ahead in the next lane and is 6 m/s slower; closest at the last frame.
        want = (272.5 - 14.0 * 13.0) + 14.0 * 9.9 - 20.0 * 9.9 - 4.5
        self.assertAlmostEqual(nearest_beside(self.first, self.agents["cut"], self.next_lanes, 0.0), want, places=9)
        self.assertIsNone(nearest_beside(self.first, self.agents["lead"], self.next_lanes, 0.0))
        self.assertIsNone(nearest_beside(self.first, self.agents["cut"], [], 0.0))

    def test_side_by_side_counts_as_zero(self):
        second = cut_scenario(self.log, "e1", 100, 100)        # e1 passes cut's position while cut moves over
        cut = next(a for a in second.agents if a.id == "cut")
        self.assertLess(nearest_beside(second, cut, self.next_lanes, 0.0), 10.0)
        self.assertLess(nearest_ahead(second, cut, 0.0), 10.0)


class TableTest(unittest.TestCase):
    def test_toy_table(self):
        suite = build_suite(toy_log())
        rows = scope_table(suite, build_hazard_suite(suite), [10.0, 60.0])
        self.assertEqual([(r.region, r.reach) for r in rows],
                         [(AHEAD, 10.0), (AHEAD, 60.0), (BESIDE, 10.0), (BESIDE, 60.0), (EITHER, 10.0), (EITHER, 60.0)])
        by = {(r.region, r.reach): r for r in rows}
        self.assertEqual(by[(AHEAD, 10.0)].following, 1)          # the cut-in, a few metres ahead of e1
        self.assertEqual(by[(BESIDE, 10.0)].following, 1)         # it came from the next lane
        self.assertEqual(by[(EITHER, 10.0)].following, 1)         # one label, counted once
        for row in rows:
            self.assertAlmostEqual(row.share, row.labels / suite.labels, places=12)

    def test_regions_nest_and_either_is_their_union(self):
        suite = build_suite(random_log(5))
        hazards = build_hazard_suite(suite)
        rows = scope_table(suite, hazards, [5.0, 20.0, 80.0])
        by = {(r.region, r.reach): r for r in rows}
        for region in (AHEAD, BESIDE, EITHER):
            counts = [by[(region, d)] for d in (5.0, 20.0, 80.0)]
            for near, far in zip(counts, counts[1:]):
                self.assertLessEqual((near.labels, near.following, near.hazard), (far.labels, far.following, far.hazard))
        for d in (5.0, 20.0, 80.0):
            a, b, e = by[(AHEAD, d)], by[(BESIDE, d)], by[(EITHER, d)]
            self.assertGreaterEqual(e.labels, max(a.labels, b.labels))
            self.assertLessEqual(e.labels, a.labels + b.labels)
            self.assertLessEqual(e.labels, suite.labels)
        self.assertEqual(scope_table(suite, None, [20.0])[0].hazard, 0)       # no hazard suite: nothing to count
        total = sum(len(c.decisive()) for c in hazards.failures)
        self.assertGreater(total, 0)
        self.assertEqual(by[(BESIDE, 80.0)].hazard, total)        # every one of them is in a next lane


if __name__ == "__main__":
    unittest.main()
