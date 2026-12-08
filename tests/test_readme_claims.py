"""Every number the README states is recomputed here, so the README cannot drift from the code."""
import contextlib
import dataclasses
import io
import math
import re
import unittest
from pathlib import Path

from labelbudget import replay
from labelbudget.audit import audit_check, format_audit
from labelbudget.budget import find_budget
from labelbudget.checks import check_from_dict
from labelbudget.cli import DEFAULT_OVERLAPS, DEFAULT_RATES, DEMO_CHECKS, HEADLINE, SUBTITLE, main, parse_overlaps, \
    parse_rates, replay_subtitle
from labelbudget.hazard import HAZARD, HazardConfig, build_hazard_suite
from labelbudget.label_errors import SHIFT_FRACTION, count_for_rate
from labelbudget.misses import miss_sweep
from labelbudget.need import miss_budget, pct
from labelbudget.pipeline import ReviewPlan
from labelbudget.plot import budget_svg, replay_svg
from labelbudget.replay_site import hazard_label_kept
from labelbudget.sim import FAIL, PASS
from labelbudget.suite import LANE_CHANGE
from labelbudget.slices import stopping_distance_m
from labelbudget.stats import zero_failure_sample_size
from labelbudget.synth import SceneConfig, blind_audit, make_scenes, with_label_misses
from tests.roads import real_replay, real_report

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
FLAT = " ".join(README.split())  # prose wraps across lines; compare with whitespace collapsed
PERCENT = re.compile(r"\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?%")
REVIEW = ["review", "--true-recall", "0.8933", "--min", "0.93", "--auto-recall", "0.93", "--shared", "0.9",
          "--catch", "0.6"]
HARD = REVIEW + ["--hard-ratio", "0.5"]


def cli(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        main(list(argv))
    return out.getvalue()


class ReadmeClaimsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.labels, cls.preds = make_scenes(7, SceneConfig())
        cls.overlaps, rates = parse_overlaps(DEFAULT_OVERLAPS), parse_rates(DEFAULT_RATES)
        cls.recall, cls.precision = [
            find_budget(check_from_dict(c), cls.labels, cls.preds, rates=rates, overlaps=cls.overlaps,
                        trials=20, seed=7)
            for c in DEMO_CHECKS["checks"]]
        cls.cells = {(c.overlap, c.rate): c.means for c in cls.recall.cells}

    def claim(self, text):
        self.assertIn(" ".join(text.split()), FLAT)

    def test_counts_and_table(self):
        hits, n = self.recall.clean_counts
        self.assertEqual((hits, n), (1407, 1575))
        self.claim(f"finds {hits} of the {n} far vehicles")
        clean, rand, corr = self.cells[(0.0, 0.0)], self.cells[(0.0, 0.04)], self.cells[(1.0, 0.04)]
        self.claim(f"| none | {clean['recall']:.3f} | FAIL (correct) | {clean['precision']:.3f} |")
        self.claim(f"| 4%, at random | {rand['recall']:.3f} | FAIL (correct) | {rand['precision']:.3f} |")
        self.claim(f"| 4%, on objects the model also missed | **{corr['recall']:.3f}** | **PASS (wrong)** | "
                   f"{corr['precision']:.3f} |")
        self.assertTrue(self.recall.check.passes(corr["recall"]))

    def test_flip_points_and_formula(self):
        m = self.recall.formula_flip()
        self.claim(f"1 - (1407/1575) / 0.93 = **{pct(m)}**")
        self.assertEqual(self.recall.flip_rate(1.0), 0.04)
        self.claim(f"first passes at {100 * self.recall.flip_rate(1.0):.1f}%, the first step past {pct(m)}")
        self.assertEqual(self.precision.flip_rate(0.0), 0.03)
        self.claim("already fails from 3%")
        hits, n = self.recall.clean_counts
        for (overlap, rate), means in self.cells.items():
            if overlap == 1.0:
                self.assertAlmostEqual(means["recall"], hits / (n - count_for_rate(rate, n)), places=12)

    def test_need_section_is_the_real_output(self):
        out = cli("need", "--metric", "recall", "--measured", "0.94", "--min", "0.93")
        self.assertIn("$ python3 -m labelbudget need --metric recall --measured 0.94 --min 0.93\n" + out, README)
        self.claim(f"more than {pct(miss_budget('precision', 0.92, 0.93).miss_budget)} of the slice's objects")
        self.claim(f"needs label recall >= {pct(self.precision.need().required_label_recall)}")
        self.claim(f"the recall check needs {pct(self.recall.need().required_label_recall)}")

    def test_audit_section_is_the_real_output(self):
        noisy = with_label_misses(self.labels, self.preds, 0.04, 1.0, 7, self.recall.check.slice)
        audit = blind_audit(self.labels, 0.25, 7)
        result = audit_check(self.recall.check, noisy, self.preds, audit)
        self.assertIn(format_audit(result), README)
        dropped = count_for_rate(0.04, 1575)
        expected = round(dropped * result.audited / 1575)
        self.claim(f"({result.label_misses}, where about {expected} are expected)")

    def test_review_section_is_the_real_output(self):
        out = cli(*REVIEW)
        self.assertIn("$ python3 -m labelbudget " + " ".join(REVIEW) + "\n" + out, README)
        self.assertIn("-> FAIL, which is right", out)
        self.assertIn("at least 37.2% of the draft's misses", out)
        self.assertIn("no value of --shared ends in a wrong PASS", out)
        self.claim("the draft needs review to catch 37.2%, and with a review this good no amount of shared "
                   "blind spots flips the check")
        base = dict(true_recall=0.8933, auto_recall=0.93, shared=0.9, minimum=0.93)
        self.claim(f"With no review at all, it flips once `--shared` reaches "
                   f"{ReviewPlan(catch=0.0, **base).min_shared():.2f}.")
        self.claim("python3 -m labelbudget " + " ".join(REVIEW) + "\n```")   # the quick start runs the same plan

    def test_hard_ratio_example_is_the_real_output(self):
        out = cli(*HARD)
        self.assertIn("$ python3 -m labelbudget " + " ".join(HARD) + "\n" + out, README)
        self.assertIn("-> PASS, which is wrong", out)
        self.assertIn("at least 75.0% of the draft's misses on objects the model found", out)
        self.claim("At h = 0.5 the same draft needs review to catch at least 75.0% of the other misses instead of "
                   "37.2%, so the same 60% review now ends in a wrong PASS")
        base = dict(true_recall=0.8933, auto_recall=0.93, shared=0.9, minimum=0.93)
        blind = ReviewPlan(catch=0.9, hard_ratio=0.5, **base)
        self.assertFalse(blind.seen_passes)
        self.claim(f"A blind second pass that catches 90% keeps the right FAIL at h = 0.5 (the check sees "
                   f"{blind.measured:.3f}).")
        unaided = ReviewPlan(catch=0.74, hard_ratio=0.5, **base)   # Levy et al.'s clinicians without suggestions
        self.assertTrue(unaided.seen_passes)
        self.assertLess(0.74, 0.75)   # the 75.0% the same plan needs (checked word for word above)
        self.claim(f"at 74%, the rate of the clinicians who worked without suggestions, review falls just short of "
                   f"the 75.0% needed, and the check sees {unaided.measured:.3f} and passes.")
        h_min = blind.min_hard_ratio()
        self.claim(f"Below h = {h_min:.2f} no catch rate is enough.")
        self.assertEqual(ReviewPlan(catch=1.0, hard_ratio=h_min - 1e-6, **base).catch_rule()[0], "none")
        self.assertEqual(ReviewPlan(catch=1.0, hard_ratio=h_min + 1e-6, **base).catch_rule()[0], "at_least")

    def test_team_section_numbers(self):
        tightest = self.precision.need()
        self.assertLess(tightest.miss_budget, self.recall.need().miss_budget)
        self.claim(f"tightest one among its checks: label recall >= {pct(tightest.required_label_recall)}")
        self.claim(f"zero misses among {tightest.audit_objects()} objects")
        self.claim(f"({self.recall.need().audit_objects()} objects for the recall check's "
                   f"{pct(self.recall.need().required_label_recall)}; "
                   f"{zero_failure_sample_size(0.01)} to show 99%)")
        frames = math.ceil(zero_failure_sample_size(0.01) / 0.7875 - 1e-9)
        self.claim(f"# {zero_failure_sample_size(0.01)} objects, about {frames} frames")
        self.assertEqual(self.recall.objects_per_frame, 0.7875)

    def test_constants(self):
        self.assertEqual(DEFAULT_RATES, "0:0.06:0.005")
        self.assertEqual(SHIFT_FRACTION, 0.06)

    def test_stopping_distance(self):
        self.claim(f"about {round(stopping_distance_m(70))} m at 70 mph and about "
                   f"{round(stopping_distance_m(75))} m at 75 mph")
        self.assertEqual(stopping_distance_m(70), stopping_distance_m(70, reaction_s=2.5, decel_mps2=3.4))
        self.claim("(2.5 s to react, braking at 3.4 m/s²)")

    def test_chart_is_current(self):
        svg = budget_svg([self.recall, self.precision], self.overlaps, title=HEADLINE,
                         subtitle=SUBTITLE + " | mean of 20 seeded trials")
        self.assertEqual((ROOT / "docs" / "demo.svg").read_text(encoding="utf-8"), svg)

    def test_no_stray_numbers(self):
        # Every percentage in the README is in output this file checks word for word, or is one of these.
        computed = {"0%", "3%", "4%", "4.0%", "3.94%", "1.06%", "98.94%", "2.13%", "1.08%", "97.19%",
                    "96.06%", "95%", "99%", "6.4%", "4.4-9.3%",
                    "37.2%", "60%", "75.0%", "90%",   # the review examples (checked above)
                    "0.5%",   # the sweep's grid step (DEFAULT_RATES)
                    "6%",     # the shift error's size (SHIFT_FRACTION)
                    "5%", "10%", "5.4%", "12.5%", "47.5%", "6.6%", "0.023%", "1.4%", "9.6%",   # ReplayClaimsTest
                    "0.8%", "7.9%", "5.2%"}   # ReplayClaimsTest: tracks, and the hazard label never missing
        quoted = {"43%", "58%", "74%"}   # from the papers cited in "Is this a real problem?", not computed here
        printed = set()
        for out in (cli(*REVIEW), cli(*HARD), replay.format_report(real_report())):
            printed |= set(PERCENT.findall(out))
        found = set(PERCENT.findall(README))
        self.assertLessEqual(found - computed - quoted - printed, set())


class ReplayClaimsTest(unittest.TestCase):
    """The recorded-traffic section: its numbers come from the log that ships in logs/."""

    @classmethod
    def setUpClass(cls):
        cls.data = real_report()
        cls.follow, cls.hazard, cls.scenarios = cls.data["following"], cls.data["hazard"], cls.data["scenarios"]

    claim = ReadmeClaimsTest.claim

    def rows(self, check, placement):
        return {row["rate"]: row for row in self.data[check]["misses"] if row["placement"] == placement}

    def test_full_output_is_the_real_output(self):
        self.assertIn("$ python3 -m labelbudget replay\n" + replay.format_report(self.data) + "\n```", README)

    def test_recording_and_scenarios(self):
        log = self.data["log"]
        self.assertEqual((log["seconds"], log["hz"]), (300.0, 10.0))
        self.claim(f"Five minutes of NGSIM US-101: {log['vehicles']} vehicles")
        self.assertEqual(log["source"]["licence"], "CC BY-SA 3.0")
        settings = self.data["settings"]
        self.assertEqual((settings["scenario_seconds"], settings["reach_m"], settings["ego_classes"]),
                         (10.0, 120.0, ["car", "truck"]))
        self.claim("Every car or truck that keeps its lane through a 10 s window is the ego of one scenario, "
                   "together with every vehicle that comes within 120 m of it.")
        sc = self.scenarios
        self.assertEqual(sc["found"] - sc["start_breaks_check"] - sc["replay_artefact"], sc["used"])
        self.claim(f"That gives {sc['found']:,} scenarios. {sc['start_breaks_check']} are left out because the check "
                   f"already fails at the first step, before the planner has done anything, and "
                   f"{sc['replay_artefact']} because the run on complete labels ends in a replay artefact. The "
                   f"{sc['used']:,} that remain hold {sc['labels']:,} vehicle labels.")
        f = self.follow
        self.claim(f"replayed through two modelled checks, {f['failures_one_label_from_passing']} of the first check's "
                   f"{f['fail']} failures pass when one particular vehicle label is removed")

    def test_what_a_label_is(self):
        suite = real_replay().suite
        tracks = {(c.scenario.start, a.id) for c in suite.cases for a in c.scenario.agents}
        self.assertEqual(sum(len(c.scenario.agents) for c in suite.cases), self.scenarios["labels"])
        self.claim(f"same ten seconds of a vehicle's track sits in about {self.scenarios['labels'] / len(tracks):.0f} "
                   f"scenarios: the {self.scenarios['labels']:,} labels are {len(tracks):,} distinct ten-second tracks.")
        deciding = {(c.scenario.start, label) for c in suite.cases for label in c.decisive}
        self.assertEqual(len(deciding), self.follow["decisive_labels"])   # 33 labels, 33 different tracks
        self.claim(f"or {len(deciding)} of the {len(tracks):,} tracks ({100 * len(deciding) / len(tracks):.1f}%).")

    def test_check_settings(self):
        check, planted = self.follow["check"], self.hazard["hazard"]
        self.assertEqual((check["min_ttc_s"], check["max_brake_ms2"], check["path_margin_m"]), (1.5, 4.05, 0.0))
        self.claim("a time to collision under 1.5 s, or braking harder than 4.05 m/s²")
        self.assertEqual((planted["size"], planted["seconds_ahead"], planted["change_seconds"]), (0.6, 5.0, 4.0))
        self.claim("A 0.6 m hazard, a pothole say, sits in the ego's lane 5 s ahead.")
        self.claim("A lane change is taken to last 4 s.")

    def test_a_few_labels_carry_the_test(self):
        f, share = self.follow, self.follow["decisive_labels"] / self.scenarios["labels"]
        cut_ins = f["causes"][LANE_CHANGE]
        self.claim(f"With complete labels the following check fails {f['fail']} scenarios. "
                   f"{f['failures_one_label_from_passing']} of them pass when one particular label is removed, "
                   f"and only {f['decisive_labels']} labels can do that: {100 * share:.3f}% of all the labels,")
        self.claim(f"In {cut_ins} of the {f['fail']} failures, the vehicle that set it off was changing into "
                   f"the ego's lane.")
        h, place = self.hazard, self.hazard["decisive_by_place"]
        self.claim(f"The hazard check fails {h['fail']:,} scenarios")
        self.assertGreater(h["fail"], h["pass"])   # "in most scenarios ... no gap passes the test in time"
        self.claim(f"and {h['failures_one_label_from_passing']:,} of them pass when one vehicle label is removed. "
                   f"{h['decisive_vehicle_labels']:,} labels can do that: {place['alongside']} alongside the ego, "
                   f"{place['behind']} behind it, {place['ahead']} ahead of it.")

    def test_which_misses_hurt_depends_on_the_check(self):
        share = lambda check, placement, rate: 100 * self.rows(check, placement)[rate]["hidden_share"]  # noqa: E731
        self.claim(f"With 5% of the labels missing at random, {share('following', 'random', 0.05):.1f}% of the "
                   f"following check's real failures pass, and {share('hazard', 'random', 0.05):.1f}% of the hazard "
                   f"check's. Put the same 5% on vehicles that change lanes first, and it is "
                   f"{share('following', 'lane_changers', 0.05):.1f}% and {share('hazard', 'lane_changers', 0.05):.1f}%.")
        # the two checks rank the two placements in opposite orders, at every rate
        for rate in self.data["settings"]["rates"]:
            self.assertGreater(share("following", "lane_changers", rate), share("following", "random", rate))
            self.assertLess(share("hazard", "lane_changers", rate), share("hazard", "random", rate))

    def test_hazard_label_never_missing(self):
        # the same sweep, with the hazard's own label kept whenever it would have gone missing
        settings = self.data["settings"]
        subjects = [dataclasses.replace(s, relevant=s.relevant - {HAZARD}) for s in real_replay().hazards.subjects()]
        rows = {row.placement: row for row in miss_sweep(subjects, [0.05], settings["trials"], settings["seed"])}
        share = lambda placement: 100 * rows[placement].hidden / self.hazard["fail"]  # noqa: E731
        kept = hazard_label_kept(real_replay(), self.data)   # what the page shows
        self.assertEqual(kept["rate"], 0.05)
        for placement in ("random", "lane_changers"):
            self.assertAlmostEqual(100 * kept[placement], share(placement), places=9)
        self.claim(f"The hazard's own label is one of the labels: with it never missing, the hazard check's shares are "
                   f"{share('random'):.1f}% and {share('lane_changers'):.1f}%.")
        self.assertLess(share("lane_changers"), share("random"))
        self.claim("In the hazard check the hazard has a label too, and it can go missing like any other: without it "
                   "the planner has nothing to avoid, and the run passes.")

    def test_failure_count_holds_steady(self):
        rows = self.rows("following", "random")
        for row in rows.values():
            self.assertAlmostEqual(row["reported"], self.follow["fail"], delta=1.0)
        self.claim("the following check reports about 32 failures at every rate")
        row = rows[0.1]
        self.claim(f"At 10% it hides {row['hidden']:.2f} real failures per run, sets {row['lost']:.2f} aside as "
                   f"replay artefacts, creates {row['created']:.2f} new ones, and reports {row['reported']:.2f}.")
        self.assertAlmostEqual(self.follow["fail"] - row["hidden"] - row["lost"] + row["created"], row["reported"],
                               places=6)
        for row in self.data["hazard"]["misses"]:
            self.assertEqual(row["created"], 0.0)
        self.claim("(the created column is 0.00 in every row)")

    def test_hollow_passes(self):
        follow, hazard = self.rows("following", "random")[0.05], self.rows("hazard", "random")[0.05]
        self.claim(f"about {follow['hollow']:.0f} of the following check's passes per run and about "
                   f"{hazard['hollow']:.0f} of the hazard check's are not real")
        self.claim("moved into a gap that was not there, or drove over a hazard that had no label.")
        # More hollow passes than hidden failures, so some hollow passes pass on complete labels too.
        for row in (follow, hazard):
            self.assertGreater(row["hollow"], row["hidden"])

    def test_scope(self):
        rows = {(row["region"], row["reach"]): row for row in self.data["scope"]}
        ahead, either = rows[("ahead", 20.0)], rows[("either", 20.0)]
        f, h = self.follow["decisive_labels"], self.hazard["decisive_vehicle_labels"]
        self.claim(f"covers {100 * ahead['share']:.1f}% of the labels and holds {ahead['following']} of the {f} "
                   f"that decide the following check, but {ahead['hazard']} of the {h:,} that decide the hazard check.")
        self.assertEqual(either["hazard"], h)
        self.claim(f"that covers {100 * either['share']:.1f}% of the labels and holds {either['following']} of the "
                   f"{f} and all {h:,}.")
        self.assertEqual((f - either["following"]) + (h - either["hazard"]), 1)
        self.claim("about a tenth of each scenario's labels held all but one of the deciding labels of both checks")

    def test_lane_change_assumption(self):
        slow = build_hazard_suite(real_replay().suite, HazardConfig(change_seconds=6.0))
        failures = [c for c in slow.cases if c.truth.verdict == FAIL]
        self.claim(f"With 6 s instead, the check fails {len(failures):,} scenarios instead of "
                   f"{self.hazard['fail']:,}, and {sum(1 for c in failures if c.decisive()):,} of those still pass "
                   f"when one label is removed (`--lane-change-seconds 6`).")

    def test_recording_edge(self):
        passes = [c for c in real_replay().hazards.cases if c.truth.verdict == PASS]
        self.assertEqual(len(passes), self.hazard["pass"])
        alone = sum(1 for c in passes if c.really(c.truth).behind is None)
        self.claim(f"In {alone} of the hazard check's {len(passes):,} passes nobody is recorded behind the ego in the "
                   f"lane it moves into.")

    def test_drift(self):
        drift = self.follow["ego_drift_at_failure"]
        self.claim(f"the simulated ego is a median {drift['median_m']} m from where the recorded driver was, and "
                   f"within 5 m in {drift['within_5_m']} of the {self.follow['fail']} failures")

    def test_chart_is_current(self):
        svg = replay_svg(self.data, subtitle=replay_subtitle(self.data))
        self.assertEqual((ROOT / "docs" / "replay.svg").read_text(encoding="utf-8"), svg,
                         "docs/replay.svg is stale: run python3 -m labelbudget replay --svg docs/replay.svg")


if __name__ == "__main__":
    unittest.main()
