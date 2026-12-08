"""The page's log-replay data (docs/replay-data.js) and its JavaScript port of the simulator (docs/sim.js)."""
import itertools
import json
import math
import random
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from labelbudget import replay_site
from labelbudget.hazard import HAZARD
from labelbudget.sim import FAIL, PASS, against
from labelbudget.suite import EDGES_IN, LANE_CHANGE, first_violation

from tests.roads import real_replay, real_report

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
NODE = shutil.which("node")


def page_data():
    return replay_site.site_data(real_replay(), real_report())


def cases():
    r = real_replay()
    wanted = {scenario for _, scenario, _ in replay_site.EXAMPLES}
    follow = {c.scenario.id: c for c in r.suite.cases if c.scenario.id in wanted}
    hazard = {c.scenario.id: c for c in r.hazards.cases if c.scenario.id in wanted}
    return follow, hazard


class ReplayDataTest(unittest.TestCase):
    def test_committed_data_is_current(self):
        committed = (DOCS / "replay-data.js").read_text(encoding="utf-8")
        self.assertEqual(committed, replay_site.render(page_data()),
                         "docs/replay-data.js is stale: run python3 -m labelbudget.replay_site docs/replay-data.js")

    def test_data_agrees_with_the_report(self):
        data, report = page_data(), real_report()
        self.assertIs(data["report"], report)
        decisive = data["decisive"]
        self.assertEqual(len(decisive["following"]), report["following"]["decisive_labels"])
        self.assertEqual(len(decisive["hazard"]), report["hazard"]["decisive_vehicle_labels"])
        by_place = {role: sum(1 for p in decisive["hazard"] if decisive["roles"][p[2]] == role) for role in decisive["roles"]}
        self.assertEqual(by_place, report["hazard"]["decisive_by_place"])
        stored = [s["id"] for s in data["scenarios"]]
        self.assertEqual(len(set(stored)), len(stored))
        self.assertEqual({e["scenario"] for e in data["examples"]}, set(stored))
        self.assertTrue(all(e["check"] in ("following", "hazard") for e in data["examples"]))
        self.assertEqual(data["check"]["max_brake"], report["following"]["check"]["max_brake_ms2"])
        self.assertEqual(data["hazard"], report["hazard"]["hazard"])
        self.assertEqual(data["planner"], report["settings"]["planner"])

    def test_stored_tracks_are_the_log_inside_each_scenario(self):
        follow, _ = cases()
        dt = real_replay().log.dt
        for stored in page_data()["scenarios"]:
            scenario = follow[stored["id"]].scenario
            self.assertEqual([a["id"] for a in stored["agents"]], [a.id for a in scenario.agents])
            for kept, track in zip([stored["ego"]] + stored["agents"], (scenario.ego,) + scenario.agents):
                xs = [c / 100 for c in itertools.accumulate(kept["x"])]
                ys = [c / 100 for c in itertools.accumulate(kept["y"])]
                a, b = track.start - kept["first"], track.end - kept["first"]
                self.assertIn(a, (0, 1))                       # at most one sample before the scenario
                self.assertIn(len(xs) - b, (0, 1))             # ... and one after it
                self.assertEqual(tuple(xs[a:b]), track.xs)
                self.assertEqual(tuple(ys[a:b]), track.ys)
                # Central differences on the stored samples give the speeds the package uses.
                n = len(xs)
                for i in range(a, b):
                    lo, hi = max(0, i - 1), min(n - 1, i + 1)
                    self.assertEqual((xs[hi] - xs[lo]) / (dt if hi - lo == 1 else 2 * dt), track.vs[i - a])

    def test_examples_show_what_their_titles_say(self):
        r = real_replay()
        config, check = r.suite.config, r.suite.config.check
        follow, hazard = cases()
        titles = {title: (follow[scenario], hazard[scenario], name) for title, scenario, name in replay_site.EXAMPLES}

        def without(case, vehicle):
            run = case.without([vehicle], config)
            return run, against(case.scenario, run, [a for a in case.path if a.id == vehicle])

        case, _, name = titles["A car cuts in close ahead"]
        self.assertEqual((name, case.verdict, case.reason, case.cause(config, r.suite.lanes)),
                         ("following", FAIL, "hard braking", LANE_CHANGE))
        self.assertEqual(len(case.decisive), 1)
        run, hit = without(case, case.decisive[0])                # without its label: a pass, straight through the car
        self.assertEqual((run.verdict(check), hit.kind), (PASS, "front"))

        case, _, name = titles["A neighbour drifts across"]
        self.assertEqual((name, case.verdict, case.reason, case.cause(config, r.suite.lanes)),
                         ("following", FAIL, "time to collision", EDGES_IN))
        run, hit = without(case, case.decisive[0])
        self.assertEqual((run.verdict(check), hit.kind), (PASS, "front"))

        case, _, name = titles["A truck moves over"]
        self.assertEqual((name, case.verdict, case.cause(config, r.suite.lanes)), ("following", FAIL, LANE_CHANGE))
        cutter = next(a for a in case.path if a.id == first_violation(case.run, check)[1])
        self.assertEqual((cutter.cls, case.decisive), ("truck", (cutter.id,)))
        run, hit = without(case, cutter.id)                       # a pass that never reaches the truck: hidden, not hollow
        self.assertEqual((run.verdict(check), hit), (PASS, None))

        _, case, name = titles["Boxed in"]
        self.assertEqual((name, case.truth.verdict, len(case.targets)), ("hazard", FAIL, 2))
        roles = set()
        for vehicle in case.decisive():
            outcome = case.decide(frozenset([vehicle]))
            self.assertTrue(outcome.verdict == PASS and case.hollow(outcome))
            roles.add(case.role(vehicle, outcome.step, outcome.lane))
        self.assertEqual(roles, {"alongside", "ahead"})

        _, case, name = titles["Wait for the gap"]
        self.assertEqual((name, case.truth.verdict), ("hazard", PASS))
        self.assertGreaterEqual(case.truth.step, 20)              # it waits at least two seconds
        self.assertFalse(case.hollow(case.truth))

        _, case, name = titles["A car close behind"]
        self.assertEqual((name, case.truth.verdict), ("hazard", FAIL))
        behind = [v for v in case.decisive() if case.role(v, 0, case.decide(frozenset([v])).lane) == "behind"
                  and case.decide(frozenset([v])).step == 0]
        self.assertTrue(behind)
        outcome = case.decide(frozenset(behind[:1]))
        ego, other = case.scenario.ego, next(a for a in case.nearby if a.id == behind[0])
        self.assertGreater(other.v(case.scenario.start), ego.v(case.scenario.start))     # it is faster than the ego
        self.assertTrue(case.hollow(outcome))


def removal_sets(follow_case, hazard_case):
    """Label sets to remove from one scenario: none, each label that can matter, the hazard, pairs, and random handfuls."""
    path = [a.id for a in follow_case.path]
    nearby = [a.id for a in hazard_case.nearby]
    labels = sorted(set(path) | set(nearby))
    sets = [[]] + [[v] for v in labels] + [[HAZARD]]
    sets += [list(pair) for pair in itertools.combinations(follow_case.run.lead_ids(), 2)]
    sets += [list(pair) for pair in itertools.combinations(sorted(hazard_case.truth.used - {HAZARD}), 2)]
    rng = random.Random(follow_case.scenario.id)
    sets += [sorted(rng.sample(labels, min(len(labels), size))) for size in (3, 5, 8, 12) for _ in range(3)]
    return sets


@unittest.skipUnless(NODE, "node is not installed")
class SimPortTest(unittest.TestCase):
    """docs/sim.js against sim.py, suite.py and hazard.py on the page's scenarios."""

    @classmethod
    def setUpClass(cls):
        cls.follow, cls.hazard = cases()
        cls.sets = {sid: removal_sets(cls.follow[sid], cls.hazard[sid]) for sid in cls.follow}
        proc = subprocess.run([NODE, str(ROOT / "tests" / "js" / "run_sim.js")], input=json.dumps({"sets": cls.sets}),
                              capture_output=True, text=True, timeout=300, check=True)
        cls.js = json.loads(proc.stdout)

    def near(self, got, want, msg):
        want = "inf" if want == math.inf else "-inf" if want == -math.inf else want
        if isinstance(want, str) or isinstance(got, str) or want is None or got is None:
            self.assertEqual(got, want, msg)
        else:
            self.assertAlmostEqual(got, want, delta=1e-9, msg=msg)

    def test_every_scenario_was_run(self):
        self.assertEqual(set(self.js), set(self.follow))
        self.assertGreaterEqual(sum(len(s) for s in self.sets.values()), 150)

    def test_geometry(self):
        for sid, got in self.js.items():
            case, hz = self.follow[sid], self.hazard[sid]
            tracks = (case.scenario.ego,) + case.scenario.agents
            self.assertEqual(got["path"], [a.id for a in case.path], sid)
            self.assertEqual(got["sums"]["samples"], sum(len(t.xs) for t in tracks))
            for key, attr in (("x", "xs"), ("y", "ys"), ("v", "vs")):
                self.assertAlmostEqual(got["sums"][key], sum(sum(getattr(t, attr)) for t in tracks), delta=1e-6, msg=(sid, key))
            h = got["hazard"]
            self.assertEqual((h["lane"], h["hit_step"]), (hz.lane, hz.hit_step), sid)
            self.assertEqual({int(k): v for k, v in h["last_step"].items()}, hz.last_step, sid)
            self.assertEqual(h["nearby"], [a.id for a in hz.nearby], sid)
            self.assertAlmostEqual(h["x"], hz.hazard_x, delta=1e-9)
            self.assertAlmostEqual(h["y"], hz.hazard_y, delta=1e-9)

    def test_following_runs(self):
        config = real_replay().suite.config
        verdicts = set()
        for sid, got in self.js.items():
            case = self.follow[sid]
            for gone, js in zip(self.sets[sid], got["runs"]):
                gone, js, where = set(gone), js["follow"], (sid, gone)
                run = case.without(gone, config)
                dropped = [a for a in case.path if a.id in gone]
                # hollow: the ego drove front-first into one of them, each held up on its own (Case.subject)
                fronts = [h for h in (against(case.scenario, run, [a]) for a in dropped)
                          if h is not None and h.kind == "front"]
                through = min(fronts, key=lambda h: h.frame) if fronts else None
                hit = through or (against(case.scenario, run, dropped) if dropped else None)
                verdicts.add(run.verdict(config.check))
                self.assertEqual((js["verdict"], js["reason"]), (run.verdict(config.check), run.reason(config.check)), where)
                self.assertEqual(js["leads"], list(run.leads), where)
                for key, want in (("contact", run.contact), ("hit", hit)):
                    self.assertEqual(js[key], None if want is None else
                                     {"step": want.frame - case.scenario.start, "agent": want.agent, "kind": want.kind}, where)
                self.assertEqual(js["hollow"], through is not None, where)
                first = first_violation(run, config.check)
                self.assertEqual(js["first"], None if first is None else list(first), where)
                for key in ("xs", "vs", "accels", "gaps", "ttcs"):
                    want = getattr(run, key)
                    self.assertEqual(len(js[key]), len(want), where)
                    for i, (a, b) in enumerate(zip(js[key], want)):
                        self.near(a, b, (sid, sorted(gone), key, i))
        self.assertEqual(verdicts, {PASS, FAIL})

    def test_hazard_decisions(self):
        seen = set()
        for sid, got in self.js.items():
            hz = self.hazard[sid]
            for gone, js in zip(self.sets[sid], got["runs"]):
                js, where = js["hazard"], (sid, gone)
                outcome = hz.decide(frozenset(gone))
                real = hz.really(outcome)
                seen.add((outcome.verdict, hz.hollow(outcome)))
                self.assertEqual((js["verdict"], js["reason"], js["step"], js["lane"]),
                                 (outcome.verdict, outcome.reason, outcome.step, outcome.lane), where)
                self.assertEqual(js["used"], sorted(outcome.used), where)
                self.assertEqual(js["hollow"], hz.hollow(outcome), where)
                self.near(js["braking"], outcome.braking, where)
                self.near(js["real"], None if real is None else real.braking, where)
        self.assertEqual(seen, {(PASS, False), (PASS, True), (FAIL, False)})


if __name__ == "__main__":
    unittest.main()


class PageScriptTest(unittest.TestCase):
    """docs/replay.js draws the section. It needs a browser, so only its wiring is checked here."""

    def test_every_element_the_script_fills_is_on_the_page(self):
        html = (DOCS / "index.html").read_text(encoding="utf-8")
        script = (DOCS / "replay.js").read_text(encoding="utf-8")
        on_page = set(re.findall(r'\bid="([^"]+)"', html))
        used = set(re.findall(r'\$\("([^"]+)"\)', script))
        self.assertGreater(len(used), 20)
        self.assertEqual(used - on_page, set())

    def test_scripts_load_in_order(self):
        html = (DOCS / "index.html").read_text(encoding="utf-8")
        order = re.findall(r'<script src="([^"]+)"', html)
        # replay.js uses the helpers app.js exports, the data and the simulator
        for earlier in ("app.js", "replay-data.js", "sim.js"):
            self.assertLess(order.index(earlier), order.index("replay.js"))
        self.assertIn("window.LBUI", (DOCS / "app.js").read_text(encoding="utf-8"))

    def test_page_credits_the_recording(self):
        html = (DOCS / "index.html").read_text(encoding="utf-8")
        source = real_report()["log"]["source"]
        self.assertIn("Recorded traffic", html)
        self.assertIn("NGSIM", html)
        self.assertIn(source["licence"], html)
        self.assertIn(source["licence_url"], html)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_scripts_parse(self):
        for name in ("sim.js", "replay.js", "replay-data.js"):
            subprocess.run([NODE, "--check", str(DOCS / name)], capture_output=True, text=True, timeout=60, check=True)
