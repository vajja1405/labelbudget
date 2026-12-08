import random
import unittest

from labelbudget.misses import LANE_CHANGERS, RANDOM, Reruns, miss_sweep
from labelbudget.sim import FAIL, INVALID, PASS, SimCheck, against, simulate
from labelbudget.suite import LANE_CHANGE, SuiteConfig, build_suite, changes_lane, in_path, lane_index, mine, \
    one_missing, windows
from labelbudget.tracks import cut_scenario

from tests.roads import LANES, lane_change, random_log, scenario, toy_log, track


class PiecesTest(unittest.TestCase):
    def test_lane_index_and_lane_changes(self):
        self.assertEqual([lane_index(LANES, y) for y in (0.0, 3.6, 3.7, 8.0, 50.0)], [0, 0, 1, 2, 2])
        self.assertFalse(changes_lane(track("a", 0.0, 10.0, 1), LANES))
        self.assertTrue(changes_lane(track("a", 0.0, 10.0, ys=lane_change(1, 2, 100, 20, 50)), LANES))
        self.assertFalse(changes_lane(track("a", 0.0, 10.0, 1), ()))     # no lanes known: nothing to say

    def test_windows_are_back_to_back_and_whole(self):
        log = toy_log()
        self.assertEqual(windows(log, 100), [0, 100, 200])
        self.assertEqual(windows(log, 120), [0, 120])
        self.assertEqual(windows(log, 301), [])

    def test_mining_gives_the_scenarios_cut_one_by_one(self):
        for log in (toy_log(), random_log(1), random_log(2)):
            scenarios, _ = mine(log, SuiteConfig(frames=100))
            self.assertTrue(scenarios)
            for s in scenarios:
                ego_id = s.id.split(":")[1].split("@")[0]
                self.assertEqual(s, cut_scenario(log, ego_id, s.start, 100, reach=120.0))

    def test_egos_keep_their_lane_and_have_the_right_class(self):
        log = toy_log()
        scenarios, lane_changes = mine(log)
        ids = [s.id for s in scenarios]
        self.assertNotIn("toy:cut@100", ids)            # it changes lanes in that window
        self.assertIn("toy:cut@0", ids)
        self.assertEqual(lane_changes, 1)
        self.assertEqual(len(mine(log, SuiteConfig(ego_classes=("truck",)))[0]), 0)

    def test_only_vehicles_that_reach_the_egos_path_can_matter(self):
        log = toy_log()
        s = cut_scenario(log, "e1", 100, 100)
        self.assertEqual([a.id for a in in_path(s, 0.0)], ["cut", "lead"])
        first = cut_scenario(log, "e1", 0, 100)                 # cut is still a lane away
        self.assertEqual([a.id for a in in_path(first, 0.0)], ["lead"])
        self.assertEqual(simulate(first, agents=in_path(first, 0.0)), simulate(first))

    def test_config_is_checked(self):
        for bad in ({"frames": 1}, {"frames": 10.0}, {"reach": 0}):
            with self.assertRaises(ValueError):
                SuiteConfig(**bad)


class ToySuiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.log = toy_log()
        cls.suite = build_suite(cls.log)

    def test_what_is_used_and_what_is_left_out(self):
        s = self.suite
        self.assertEqual((s.candidates, s.ego_lane_changes, s.unsettled, s.artefacts, len(s.cases)), (20, 1, 4, 1, 15))
        used = {c.scenario.id for c in s.cases}
        for left_out in ("toy:u@0", "toy:u@100", "toy:u@200", "toy:f@0", "toy:s@0"):
            self.assertNotIn(left_out, used)
        self.assertEqual(s.labels, sum(len(c.scenario.agents) for c in s.cases))
        self.assertEqual(s.through, 3)
        self.assertEqual(s.lane_changers, {0: frozenset(), 100: frozenset({"cut"}), 200: frozenset()})

    def test_the_cut_in_fails_and_one_label_decides_it(self):
        (case,) = self.suite.failures
        self.assertEqual((case.scenario.id, case.verdict, case.reason), ("toy:e1@100", FAIL, "time to collision"))
        self.assertEqual(case.decisive, ("cut",))
        self.assertEqual(case.cause(self.suite.config, self.suite.lanes), LANE_CHANGE)
        self.assertEqual(self.suite.causes()[LANE_CHANGE], 1)
        self.assertEqual(self.suite.decisive_labels, 1)
        blind = case.without(["cut"], self.suite.config)
        self.assertEqual(blind.verdict(self.suite.config.check), PASS)
        hit = against(case.scenario, blind, case.path)           # what that run drove through
        self.assertEqual((hit.agent, hit.kind), ("cut", "front"))

    def test_one_label_removed_from_each_passing_scenario(self):
        got = one_missing(self.suite)
        labels = through = failures = artefacts = 0
        check = self.suite.config.check
        for case in self.suite.cases:
            if case.verdict != PASS:
                continue
            for lead in case.run.lead_ids():
                labels += 1
                run = case.without([lead], self.suite.config)
                verdict = run.verdict(check)
                hit = against(case.scenario, run, [a for a in case.path if a.id == lead])
                through += verdict == PASS and hit is not None and hit.kind == "front"
                failures += verdict == FAIL
                artefacts += verdict == INVALID
        self.assertGreater(labels, 0)
        self.assertEqual((got.labels, got.drove_through, got.new_failures, got.new_artefacts),
                         (labels, through, failures, artefacts))

    def test_a_contact_from_the_side_is_not_driving_through(self):
        # merger is alongside the ego and moves into it: nothing the ego drove into.
        ego = track("ego", 0.0, 25.0, 1)
        merger = track("merger", 1.0, 25.0, ys=lane_change(2, 1, 100, 0, 10))
        s = scenario(ego, [merger])
        hit = against(s, simulate(s, agents=()), [merger])
        self.assertEqual((hit.agent, hit.kind), ("merger", "side"))


class MissSweepTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = build_suite(toy_log())
        cls.subjects = cls.suite.subjects()

    def test_nothing_missing_changes_nothing(self):
        for row in miss_sweep(self.subjects, [0.0], trials=3):
            self.assertEqual((row.missing, row.caught, row.hidden, row.lost, row.created, row.hollow),
                             (0.0, 1.0, 0.0, 0.0, 0.0, 0.0))
            self.assertEqual(row.reported, 1.0)

    def test_everything_missing_hides_every_failure(self):
        for row in miss_sweep(self.subjects, [1.0], trials=2):
            self.assertEqual((row.missing, row.caught, row.hidden, row.created), (float(self.suite.labels), 0.0, 1.0, 0.0))
            self.assertGreaterEqual(row.hollow, 1.0)        # e1 drives through the cut-in it cannot see

    def test_draws_follow_the_documented_seeding(self):
        # One uniform number per label, in label order, from Random(f"{seed}/{trial}/{scenario id}").
        subject = next(s for s in self.subjects if s.key == "toy:e1@100")
        position = subject.labels.index("cut")
        rate, trials, seed = 0.3, 200, 11
        expected_random = expected_changers = 0
        for trial in range(trials):
            rng = random.Random(f"{seed}/{trial}/{subject.key}")
            draws = [rng.random() for _ in subject.labels]
            expected_random += draws[position] < rate
            expected_changers += any(d < rate for d in draws)   # cut is the only lane changer: it goes first
        rows = {row.placement: row for row in miss_sweep([subject], [rate], trials=trials, seed=seed)}
        self.assertAlmostEqual(rows[RANDOM].hidden, expected_random / trials, places=12)
        self.assertAlmostEqual(rows[LANE_CHANGERS].hidden, expected_changers / trials, places=12)
        self.assertGreater(rows[LANE_CHANGERS].hidden, rows[RANDOM].hidden)
        self.assertEqual(rows[LANE_CHANGERS].missing, rows[RANDOM].missing)     # same number of labels, moved

    def test_same_seed_same_rows_and_counts_add_up(self):
        rates = [0.05, 0.2, 0.5]
        first = miss_sweep(self.subjects, rates, trials=30, seed=3)
        self.assertEqual(first, miss_sweep(self.subjects, rates, trials=30, seed=3))
        self.assertNotEqual(first, miss_sweep(self.subjects, rates, trials=30, seed=4))
        for row in first:
            self.assertAlmostEqual(row.caught + row.hidden + row.lost, 1.0, places=12)   # one real failure
            self.assertAlmostEqual(row.reported, row.caught + row.created, places=12)

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            miss_sweep(self.subjects, [0.1], placements=["clustered"])
        with self.assertRaises(ValueError):
            miss_sweep(self.subjects, [1.5])
        with self.assertRaises(ValueError):
            miss_sweep(self.subjects, [0.1], trials=0)


class RerunsTest(unittest.TestCase):
    def test_chained_reruns_equal_running_without_the_dropped_labels(self):
        rng = random.Random(9)
        checked = verdicts = 0
        for seed in range(6):
            suite = build_suite(random_log(seed), SuiteConfig(check=SimCheck(margin=rng.choice((0.0, 0.3)))))
            config = suite.config
            for case in suite.cases:
                subject = case.subject(config, suite.changers(case.scenario))
                reruns = Reruns(subject)
                for _ in range(8):
                    dropped = frozenset(v for v in subject.labels if rng.random() < rng.choice((0.1, 0.4)))
                    direct = simulate(case.scenario, config.planner, config.check, case.scenario.without(dropped))
                    hit = against(case.scenario, direct, [a for a in case.scenario.agents if a.id in dropped])
                    want = (direct.verdict(config.check), hit is not None and hit.kind == "front")
                    self.assertEqual(reruns.outcome(dropped & subject.relevant), want, (case.scenario.id, sorted(dropped)))
                    checked += 1
                    verdicts += want[0] != case.verdict
        self.assertGreater(checked, 300)
        self.assertGreater(verdicts, 10)      # the dropped labels did change verdicts, so the test has teeth


if __name__ == "__main__":
    unittest.main()
