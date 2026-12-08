import math
import random
import tempfile
import unittest
from pathlib import Path

from labelbudget.sim import FAIL, IDM, INF, INVALID, PASS, SimCheck, against, replay, simulate
from labelbudget.tracks import Log, Scenario, cut_scenario, dump_log, load_log, make_track, speeds

DT = 0.1
LANE = 3.66


def track(track_id, x0, v, y=0.0, frames=100, start=0, length=4.5, width=1.8, ys=None, cls="car"):
    """A vehicle at constant speed v, starting with its centre at x0."""
    xs = [x0 + v * DT * i for i in range(frames)]
    return make_track(track_id, cls, length, width, start, xs, ys if ys is not None else [y] * frames, DT)


def scenario(ego, agents):
    return Scenario("test", DT, ego.start, len(ego.xs), ego, tuple(sorted(agents, key=lambda t: t.id)))


class IDMTest(unittest.TestCase):
    def test_open_road(self):
        idm = IDM()
        self.assertAlmostEqual(idm.accel(0.0), idm.max_accel, places=12)
        self.assertAlmostEqual(idm.accel(idm.desired_speed), 0.0, places=12)
        self.assertLess(idm.accel(idm.desired_speed + 5), 0.0)

    def test_equilibrium_gap_is_where_acceleration_vanishes(self):
        idm = IDM()
        for v in (5.0, 15.0, 25.0):
            self.assertAlmostEqual(idm.accel(v, idm.equilibrium_gap(v), v), 0.0, places=9)
        # At low speed the equilibrium gap is close to s0 + v*T.
        self.assertAlmostEqual(idm.equilibrium_gap(5.0), 2.0 + 5.0 * 1.6, delta=0.01)

    def test_paper_parameters(self):
        idm = IDM()
        self.assertEqual((idm.time_gap, idm.max_accel, idm.comfort_decel, idm.min_gap, idm.exponent),
                         (1.6, 0.73, 1.67, 2.0, 4.0))
        self.assertAlmostEqual(idm.desired_speed * 3.6, 120.0, places=9)

    def test_braking_is_capped(self):
        self.assertEqual(IDM().accel(30.0, 0.5, 0.0), -9.0)

    def test_rejects_bad_parameters(self):
        with self.assertRaises(ValueError):
            IDM(time_gap=0)
        with self.assertRaises(ValueError):
            IDM(max_accel=float("nan"))
        with self.assertRaises(ValueError):
            SimCheck(min_ttc=-1)


class SimulateTest(unittest.TestCase):
    def test_settles_at_the_equilibrium_gap_behind_a_steady_lead(self):
        ego = track("ego", 0.0, 20.0, frames=3000)
        lead = track("lead", 100.0, 20.0, frames=3000)
        run = simulate(scenario(ego, [lead]))
        self.assertIsNone(run.contact)
        self.assertAlmostEqual(run.vs[-1], 20.0, delta=0.05)
        self.assertAlmostEqual(run.gaps[-1], IDM().equilibrium_gap(20.0), delta=0.5)
        self.assertEqual(run.verdict(SimCheck()), PASS)

    def test_stops_behind_a_stopped_vehicle(self):
        ego = track("ego", 0.0, 20.0, frames=900)
        parked = track("parked", 250.0, 0.0, frames=900)
        run = simulate(scenario(ego, [parked]))
        self.assertIsNone(run.contact)
        self.assertLess(run.vs[-1], 0.2)
        self.assertGreater(run.gaps[-1], 1.5)
        self.assertLess(run.gaps[-1], 4.0)
        self.assertEqual(run.verdict(SimCheck()), PASS)

    def test_time_to_collision_is_gap_over_closing_speed(self):
        ego = track("ego", 0.0, 20.0)
        lead = track("lead", 54.5, 10.0)      # bumper-to-bumper gap: 54.5 - 2.25 - 2.25 = 50 m
        run = simulate(scenario(ego, [lead]))
        self.assertAlmostEqual(run.gaps[0], 50.0, places=9)
        self.assertAlmostEqual(run.ttcs[0], 5.0, places=9)
        self.assertEqual(run.leads[0], "lead")

    def test_no_closing_means_no_time_to_collision(self):
        ego = track("ego", 0.0, 10.0)
        lead = track("lead", 30.0, 15.0)
        self.assertEqual(simulate(scenario(ego, [lead])).ttcs[0], INF)

    def test_a_vehicle_in_the_next_lane_is_not_in_the_path(self):
        ego = track("ego", 0.0, 20.0)
        beside = track("beside", 20.0, 5.0, y=LANE)
        run = simulate(scenario(ego, [beside]))
        self.assertEqual(set(run.leads), {None})
        self.assertEqual(run.verdict(SimCheck()), PASS)

    def test_a_cut_in_becomes_the_lead_when_it_enters_the_path(self):
        frames = 100
        ys = [LANE * max(0.0, 1 - i / 20) for i in range(frames)]   # moves over in the first 2 s
        ego = track("ego", 0.0, 20.0, frames=frames)
        cutter = track("cutter", 40.0, 18.0, frames=frames, ys=ys)
        run = simulate(scenario(ego, [cutter]))
        first = run.leads.index("cutter")
        # In the path once the two boxes overlap across the road: |dy| < (1.8 + 1.8) / 2.
        self.assertLess(ys[first], 1.8)
        self.assertGreaterEqual(ys[first - 1], 1.8)
        wide = simulate(scenario(ego, [cutter]), check=SimCheck(margin=0.3))
        self.assertLess(wide.leads.index("cutter"), first)     # a margin widens the path

    def test_input_order_never_matters(self):
        rng = random.Random(3)
        ego = track("ego", 0.0, 20.0)
        agents = [track(f"a{i}", 20.0 + 15 * i, 12.0 + i, y=rng.choice([0.0, LANE, -LANE])) for i in range(8)]
        base = simulate(scenario(ego, agents))
        for _ in range(5):
            rng.shuffle(agents)
            self.assertEqual(simulate(Scenario("test", DT, 0, 100, ego, tuple(agents))), base)

    def test_front_side_and_rear_contacts(self):
        ego = track("ego", 0.0, 25.0)
        wall = track("wall", 12.0, 0.0)                       # stopped 7.5 m ahead: no planner can stop
        run = simulate(scenario(ego, [wall]))
        self.assertEqual((run.contact.agent, run.contact.kind), ("wall", "front"))
        self.assertEqual(run.verdict(SimCheck()), FAIL)
        self.assertEqual(run.reason(SimCheck()), "collision")

        ys = [LANE * max(0.0, 1 - i / 10) for i in range(100)]
        merger = track("merger", 1.0, 25.0, ys=ys)            # alongside, then moves into the ego
        run = simulate(scenario(ego, [merger]))
        self.assertEqual(run.contact.kind, "side")
        self.assertEqual(run.verdict(SimCheck()), INVALID)

        slow = track("ego", 100.0, 5.0)
        chaser = track("chaser", 80.0, 30.0)                  # the logged follower does not react
        run = simulate(scenario(slow, [chaser]))
        self.assertEqual(run.contact.kind, "rear")
        self.assertEqual(run.verdict(SimCheck()), INVALID)

    def test_a_missing_label_hides_the_conflict(self):
        # A slower car cuts in 8 m ahead. With its label the run fails the 1.5 s bar; without it the
        # planner never sees the car, and neither does the check.
        frames = 80
        ys = [LANE * max(0.0, 1 - i / 15) for i in range(frames)]
        ego = track("ego", 0.0, 20.0, frames=frames)
        cutter = track("cutter", 12.5, 14.0, frames=frames, ys=ys)
        far = track("far", 150.0, 20.0, frames=frames, y=-LANE)   # never in the ego's path
        complete = scenario(ego, [cutter, far])
        check = SimCheck()
        truth = simulate(complete)
        self.assertEqual(truth.verdict(check), FAIL)
        self.assertEqual(truth.reason(check), "time to collision")
        self.assertLess(truth.min_ttc, 1.5)

        blind = simulate(complete, agents=complete.without(["cutter"]))
        self.assertEqual(blind.verdict(check), PASS)
        hit = against(complete, blind, complete.agents)        # what that run drove through
        self.assertEqual((hit.agent, hit.kind), ("cutter", "front"))
        # Dropping a vehicle that never mattered changes nothing.
        self.assertEqual(simulate(complete, agents=complete.without(["far"])), truth)

    def test_replay_measures_the_logged_driver(self):
        ego = track("ego", 0.0, 20.0)
        lead = track("lead", 54.5, 10.0)
        run = replay(scenario(ego, [lead]))
        self.assertAlmostEqual(run.ttcs[0], 5.0, places=9)
        self.assertAlmostEqual(run.xs[10], 20.0, places=9)     # the logged path, not the planner's
        self.assertEqual(run.contact.kind, "front")            # nobody braked in this made-up log
        self.assertEqual(run.verdict(SimCheck()), FAIL)


class TracksTest(unittest.TestCase):
    def test_speeds_are_central_differences(self):
        self.assertEqual(speeds([0.0, 1.0, 3.0, 6.0], 0.5), (2.0, 3.0, 5.0, 6.0))
        self.assertEqual(speeds([4.0], 0.1), (0.0,))

    def test_clipped(self):
        t = track("a", 0.0, 10.0, frames=50, start=100)
        part = t.clipped(120, 130)
        self.assertEqual((part.start, part.end, len(part.xs)), (120, 130, 10))
        self.assertEqual(part.x(120), t.x(120))
        self.assertIsNone(t.clipped(0, 100))

    def test_cut_scenario_keeps_vehicles_within_reach(self):
        log = Log("toy", DT, (track("ego", 0.0, 20.0), track("near", 50.0, 20.0), track("far", 500.0, 20.0),
                              track("late", 250.0, 20.0, frames=10, start=95)), {})
        s = cut_scenario(log, "ego", 0, 100, reach=120.0)
        self.assertEqual([a.id for a in s.agents], ["late", "near"])
        self.assertEqual(s.agents[0].start, 95)                # clipped to the window
        self.assertEqual(len(s.agents[0].xs), 5)
        with self.assertRaises(ValueError):
            cut_scenario(log, "ego", 50, 100)                  # the ego's track ends first
        with self.assertRaises(ValueError):
            cut_scenario(log, "nobody", 0, 10)

    def test_log_round_trip_is_stable(self):
        log = Log("toy", DT, (track("b", 3.0, 12.345), track("a", 0.0, 20.0, y=LANE)), {"dataset": "made up"})
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / "a.json.gz", Path(tmp) / "b.json.gz"
            dump_log(log, first)
            again = load_log(first)
            dump_log(again, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual([t.id for t in again.tracks], ["a", "b"])
            self.assertEqual(again.source, {"dataset": "made up"})
            self.assertAlmostEqual(again.by_id()["b"].x(10), 3.0 + 12.345, delta=0.01)
            plain = Path(tmp) / "c.json"
            dump_log(log, plain)
            self.assertEqual(load_log(plain), again)


if __name__ == "__main__":
    unittest.main()
