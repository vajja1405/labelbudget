import math
import random
import unittest

from labelbudget.hazard import DROVE_OVER, HAZARD, NO_HAZARD, HazardCase, HazardConfig, build_hazard_suite, \
    clear_seconds, lane_band, lane_offset, read_gap
from labelbudget.misses import Reruns, miss_sweep
from labelbudget.sim import FAIL, IDM, PASS, SimCheck
from labelbudget.suite import build_suite
from labelbudget.tracks import Log, Scenario

from tests.roads import LANES, WIDTH, random_log, scenario, toy_log, track


def case(agents, lane=1, through=3, ego_speed=20.0, **kw):
    """A hazard case for an ego at 20 m/s in `lane`, with its centre at x = 0 at the start."""
    return HazardCase(scenario(track("ego", 0.0, ego_speed, lane), agents), LANES, through, **kw)


def beside(track_id, lane, offset=0.0, speed=20.0):
    """A vehicle in `lane` whose centre starts `offset` metres ahead of the ego's."""
    return track(track_id, offset, speed, lane)


class GeometryTest(unittest.TestCase):
    def test_lane_change_shape(self):
        config = HazardConfig()
        self.assertEqual(lane_offset(config, WIDTH, 0.0), 0.0)
        self.assertAlmostEqual(lane_offset(config, WIDTH, 2.0), WIDTH / 2.0, places=12)     # half way at half time
        self.assertAlmostEqual(lane_offset(config, WIDTH, 4.0), WIDTH, places=12)
        self.assertAlmostEqual(lane_offset(config, -WIDTH, 9.0), -WIDTH, places=12)          # and it stays there
        # Clear of the hazard once the ego has moved half its width plus half the hazard's.
        t = clear_seconds(config, 1.8, WIDTH)
        self.assertAlmostEqual(lane_offset(config, WIDTH, t), (1.8 + 0.6) / 2.0, places=9)
        self.assertEqual(clear_seconds(config, 1.8, -WIDTH), t)
        self.assertEqual(clear_seconds(config, 5.4, 3.0), config.change_seconds)    # (5.4 + 0.6) / 2 = 3: clear at the end
        self.assertEqual(clear_seconds(config, 7.0, WIDTH), math.inf)               # too wide to get clear at all

    def test_where_the_hazard_is_and_the_last_moment_to_move(self):
        c = case([])
        self.assertEqual((c.lane, c.hit_step, c.targets), (1, 50, ((0, LANES[0]), (2, LANES[2]))))
        self.assertAlmostEqual(c.hazard_x, 20.0 * 5.0 + 4.5 / 2.0 + 0.3, places=9)   # the ego's front after 5 s
        self.assertAlmostEqual(c.hazard_y, LANES[1], places=12)
        steps = math.ceil(clear_seconds(HazardConfig(), 1.8, WIDTH) / 0.1)
        self.assertEqual(c.last_step, {0: 50 - steps, 2: 50 - steps})
        self.assertEqual(steps, 16)

    def test_only_through_lanes(self):
        self.assertEqual(case([], lane=0).targets, ((1, LANES[1]),))
        self.assertEqual(case([], lane=1, through=2).targets, ((0, LANES[0]),))     # lane 2 does not run through
        with self.assertRaisesRegex(ValueError, "not in a through lane"):
            case([], lane=2, through=2)
        with self.assertRaisesRegex(ValueError, "inside the scenario"):
            case([], config=HazardConfig(seconds_ahead=10.0))
        with self.assertRaisesRegex(ValueError, "is called"):
            case([beside(HAZARD, 0)])
        for bad in ({"size": 0}, {"size": math.inf}, {"change_seconds": math.inf}, {"seconds_ahead": math.inf},
                    {"seconds_ahead": math.nan}):
            with self.assertRaisesRegex(ValueError, "must be a positive number"):
                HazardConfig(**bad)

    def test_a_lane_that_cannot_take_the_ego_clear_is_not_a_way_out(self):
        # Half the ego's width plus half a 10 m hazard is more than a lane across: no lane change gets
        # the ego clear, so the ego drives over it, on an empty road.
        c = case([], config=HazardConfig(size=10.0))
        self.assertEqual((c.targets, c.last_step), ((), {}))
        self.assertEqual((c.truth.verdict, c.truth.reason), (FAIL, DROVE_OVER))

    def test_band_places_vehicles_and_breaks_ties_by_id(self):
        s = scenario(track("ego", 0.0, 20.0, 1), [beside("b", 0, 30.0), beside("a", 0, 30.0), beside("c", 0, -20.0),
                                                 beside("d", 0, 2.0), beside("far", 2, 5.0)])
        band = lane_band(s, s.agents, 0, LANES[0], 0.0)
        self.assertEqual(band.alongside, ("d",))
        self.assertEqual([n[0] for n in band.ahead], ["a", "b"])
        self.assertAlmostEqual(band.ahead[0][1], 30.0 - 4.5, places=12)      # bumper to bumper
        self.assertEqual([(n[0], n[2]) for n in band.behind], [("c", 20.0)])
        gap = read_gap(band, 0, 20.0, IDM())
        self.assertEqual((gap.alongside, gap.braking, gap.labels()), (("d",), math.inf, ("d",)))
        gap = read_gap(band, 0, 20.0, IDM(), frozenset(["d", "a"]))
        self.assertEqual((gap.ahead, gap.behind, gap.labels()), ("b", "c", ("b", "c")))


class DecisionTest(unittest.TestCase):
    def test_an_empty_road_is_left_at_once(self):
        c = case([])
        self.assertEqual((c.truth.verdict, c.truth.reason, c.truth.step, c.truth.lane, c.truth.braking),
                         (PASS, "", 0, 0, 0.0))                       # equal gaps: the left lane
        self.assertEqual(c.truth.used, frozenset([HAZARD]))
        self.assertFalse(c.hollow(c.truth))
        self.assertEqual(c.decisive(), ())

    def test_boxed_in_means_driving_over_it(self):
        c = case([beside("left", 0), beside("right", 2)])
        self.assertEqual((c.truth.verdict, c.truth.reason, c.truth.step), (FAIL, DROVE_OVER, None))
        self.assertEqual(c.truth.used, frozenset([HAZARD, "left", "right"]))
        self.assertEqual(c.decisive(), ("left", "right"))
        # Without the label of the car on the left the planner moves left, into that car.
        blind = c.decide(frozenset(["left"]))
        self.assertEqual((blind.verdict, blind.step, blind.lane), (PASS, 0, 0))
        self.assertTrue(c.hollow(blind))
        self.assertEqual(c.really(blind).alongside, ("left",))
        self.assertEqual(c.role("left", 0, 0), "alongside")
        self.assertEqual(c.role("right", 0, 0), "")

    def test_it_waits_for_a_fast_car_to_pass(self):
        # A car 10 m behind in the left lane, 8 m/s faster: moving in front of it would make it brake hard.
        c = case([beside("fast", 0, -14.5, 28.0), beside("right", 2)])
        first = c.gap(0, 0)
        self.assertEqual((first.behind, first.ahead), ("fast", None))
        self.assertGreater(first.braking, 4.05)
        self.assertEqual((c.truth.verdict, c.truth.lane), (PASS, 0))
        self.assertGreater(c.truth.step, 20)                       # after it has gone by
        self.assertLessEqual(c.truth.step, c.last_step[0])
        self.assertEqual(c.role("fast", c.truth.step, 0), "ahead")
        self.assertFalse(c.hollow(c.truth))

    def test_too_late_is_too_late(self):
        # The same car, only 3 m/s faster: it is still alongside when the last moment to move has gone.
        c = case([beside("slow", 0, -9.5, 23.0), beside("right", 2)])
        self.assertEqual(c.truth.verdict, FAIL)
        self.assertEqual(c.decisive(), ("slow", "right"))

    def test_the_gentler_side_wins(self):
        # Both sides are acceptable; the right asks for less braking (its follower is further back).
        c = case([beside("l", 0, -30.0, 22.0), beside("r", 2, -60.0, 22.0)])
        left, right = c.gap(0, 0), c.gap(0, 2)
        self.assertLess(right.braking, left.braking)
        self.assertLessEqual(left.braking, 4.05)
        self.assertEqual((c.truth.step, c.truth.lane), (0, 2))
        self.assertAlmostEqual(c.truth.braking, right.braking, places=12)

    def test_the_ego_must_not_have_to_brake_hard_either(self):
        # A slow car just ahead in the only free lane: the ego itself would have to brake hard behind it.
        # So it goes past the slow car first and moves over in front of it.
        c = case([beside("crawl", 0, 12.0, 8.0), beside("right", 2)])
        self.assertGreater(-c.gap(0, 0).ego_accel, 4.05)
        self.assertEqual(c.gap(0, 0).behind_accel, math.inf)       # nobody behind: nothing asked of anyone there
        self.assertEqual((c.truth.verdict, c.truth.lane), (PASS, 0))
        self.assertGreater(c.truth.step, 10)
        self.assertEqual(c.role("crawl", c.truth.step, 0), "behind")

    def test_a_missing_label_can_also_create_a_failure(self):
        # Rare in real traffic, but possible: car a sits 14 m behind in the left lane at the ego's speed,
        # an acceptable gap. Without a's label the planner sees the next car back, b, closing at 10 m/s,
        # and no longer accepts the gap. (In a real log b would have slowed down for a.)
        agents = [beside("a", 0, -18.5), beside("b", 0, -60.0, 30.0), beside("right", 2)]
        c = case(agents)
        self.assertEqual((c.truth.verdict, c.truth.step, c.truth.lane), (PASS, 0, 0))
        self.assertLessEqual(c.gap(0, 0).braking, 4.05)
        blind = c.decide(frozenset(["a"]))
        self.assertEqual(blind.verdict, FAIL)
        self.assertGreater(c.gap(0, 0, frozenset(["a"])).braking, 4.05)

    def test_no_label_for_the_hazard_means_nothing_to_avoid(self):
        c = case([beside("left", 0), beside("right", 2)])
        blind = c.decide(frozenset([HAZARD]))
        self.assertEqual((blind.verdict, blind.reason, blind.step), (PASS, NO_HAZARD, None))
        self.assertTrue(c.hollow(blind))
        self.assertIsNone(c.really(blind))

    def test_a_looser_bound_accepts_more(self):
        agents = [beside("fast", 0, -14.5, 28.0), beside("right", 2)]
        self.assertEqual(case(agents, check=SimCheck(max_brake=100.0)).truth.step, 0)

    def test_missing_labels_equal_vehicles_that_are_not_there(self):
        rng = random.Random(4)
        outcomes = set()
        for _ in range(120):
            agents = [track(f"v{i}", rng.uniform(-60.0, 60.0), rng.uniform(14.0, 26.0), rng.choice((0, 2)))
                      for i in range(rng.randrange(2, 9))]
            c = case(agents, check=SimCheck(margin=rng.choice((0.0, 0.3))))
            for _ in range(5):
                missing = frozenset(a.id for a in agents if rng.random() < 0.3)
                got = c.decide(missing)
                bare = HazardCase(Scenario("test", 0.1, 0, 100, c.scenario.ego,
                                           tuple(a for a in c.scenario.agents if a.id not in missing)),
                                  LANES, 3, check=c.check).truth
                self.assertEqual((got.verdict, got.step, got.lane, got.braking),
                                 (bare.verdict, bare.step, bare.lane, bare.braking))
                outcomes.add((c.truth.verdict, got.verdict))
        # Missing labels mostly turn FAIL into PASS; now and then the other way (see the test above).
        self.assertLessEqual({(PASS, PASS), (FAIL, FAIL), (FAIL, PASS)}, outcomes)


class HazardSuiteTest(unittest.TestCase):
    def test_built_from_the_scenarios_of_the_following_suite(self):
        suite = build_suite(toy_log(through=2))
        hazards = build_hazard_suite(suite)
        self.assertEqual(hazards.not_through, 3)       # ul, in each window: lane 2 does not run through
        self.assertEqual(len(hazards.cases), len(suite.cases) - 3)
        self.assertEqual(hazards.labels, sum(len(c.scenario.agents) + 1 for c in hazards.cases))
        self.assertEqual(hazards.lane_changers, suite.lane_changers)
        follow = {s.key: s for s in suite.subjects()}
        for subject in hazards.subjects():
            self.assertEqual(subject.labels[:-1], follow[subject.key].labels)    # same vehicles, same order
            self.assertEqual(subject.labels[-1], HAZARD)
            self.assertIn(HAZARD, subject.relevant)
            self.assertEqual(subject.changers, follow[subject.key].changers)
        log = toy_log()
        with self.assertRaisesRegex(ValueError, "lane centres"):
            build_hazard_suite(build_suite(Log(log.name, log.dt, log.tracks, log.source)))

    def test_no_time_to_get_clear_anywhere_is_an_error(self):
        # A car needs about 1.6 s of a 4 s lane change to get clear, so with the hazard 1 s ahead no
        # scenario has a decision to make: every one would fail, and the tables would look like a result.
        suite = build_suite(toy_log())
        with self.assertRaisesRegex(ValueError, "in no scenario can a lane change get clear of the hazard in time"):
            build_hazard_suite(suite, HazardConfig(seconds_ahead=1.0))
        with self.assertRaisesRegex(ValueError, "in no scenario can a lane change get clear of the hazard in time"):
            build_hazard_suite(suite, HazardConfig(change_seconds=20.0))
        self.assertTrue(build_hazard_suite(suite, HazardConfig(seconds_ahead=2.0)).cases)    # 2 s is enough

    def test_chained_reruns_equal_deciding_without_the_dropped_labels(self):
        rng = random.Random(6)
        checked = changed = 0
        for seed in range(6):
            hazards = build_hazard_suite(build_suite(random_log(seed)))
            for c, subject in zip(hazards.cases, hazards.subjects()):
                reruns = Reruns(subject)
                for _ in range(8):
                    dropped = frozenset(v for v in subject.labels if rng.random() < rng.choice((0.1, 0.4)))
                    direct = c.decide(dropped)
                    self.assertEqual(reruns.outcome(dropped & subject.relevant), (direct.verdict, c.hollow(direct)))
                    checked += 1
                    changed += direct.verdict != c.truth.verdict
        self.assertGreater(checked, 300)
        self.assertGreater(changed, 20)

    def test_sweep_on_made_up_traffic(self):
        hazards = build_hazard_suite(build_suite(random_log(3)))
        subjects = hazards.subjects()
        truth = sum(1 for s in subjects if s.truth == FAIL)
        self.assertGreater(truth, 0)
        nothing, everything = miss_sweep(subjects, [0.0, 1.0], trials=2, placements=["random"])
        self.assertEqual((nothing.hidden, nothing.created, nothing.hollow, nothing.caught), (0.0, 0.0, 0.0, truth))
        # With every label gone no hazard is seen: every scenario passes, and none of the passes is real.
        self.assertEqual((everything.hidden, everything.caught, everything.hollow), (truth, 0.0, len(subjects)))


if __name__ == "__main__":
    unittest.main()
