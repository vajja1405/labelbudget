"""The report on the real log that ships with the repository (logs/us101.json.gz)."""
import contextlib
import gzip
import hashlib
import io
import json
import random
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from labelbudget import replay
from labelbudget.cli import DEFAULT_LOG, main, replay_subtitle
from labelbudget.hazard import HazardConfig
from labelbudget.misses import Reruns, miss_sweep
from labelbudget.plot import replay_svg
from labelbudget.sim import against, simulate
from labelbudget.tracks import cut_scenario, dump_log, load_log

from tests.roads import REAL_LOG, real_replay, real_report, toy_log


class RealLogTest(unittest.TestCase):
    def test_the_log_and_where_it_came_from(self):
        log = real_replay().log
        self.assertEqual(DEFAULT_LOG, REAL_LOG)
        self.assertEqual((log.name, log.dt, len(log.tracks), len(log.lanes), log.through), ("us101", 0.1, 866, 6, 5))
        self.assertEqual(log.last_frame - log.first_frame, 3000)                # five minutes at 10 Hz
        self.assertEqual({t.cls for t in log.tracks}, {"car", "truck", "motorcycle"})
        self.assertEqual(sorted(log.lanes), list(log.lanes))
        source = log.source
        self.assertEqual(source["licence"], "CC BY-SA 3.0")
        self.assertIn("Federal Highway Administration", source["publisher"])
        self.assertIn("10.21949/1504477", source["doi"])
        for key in ("dataset", "location", "period", "url", "accessed", "query", "changes", "rows"):
            self.assertTrue(source.get(key), key)

    def test_writing_the_log_again_gives_the_same_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "copy.json.gz"
            dump_log(load_log(REAL_LOG), copy)
            packed, committed = copy.read_bytes(), REAL_LOG.read_bytes()
        self.assertEqual(gzip.decompress(packed), gzip.decompress(committed))   # the same JSON on any machine
        self.assertEqual(packed[:10], committed[:10])       # the same gzip header: level 9, no time stamp
        if "zlib-ng" not in zlib.ZLIB_RUNTIME_VERSION:      # another zlib packs the same JSON into other bytes
            self.assertEqual(packed, committed)

    def test_the_hashes_in_the_data_readme(self):
        text = (REAL_LOG.parent / "README.md").read_text(encoding="utf-8")
        packed = REAL_LOG.read_bytes()
        self.assertIn(hashlib.sha256(packed).hexdigest(), text)
        self.assertIn(hashlib.sha256(gzip.decompress(packed)).hexdigest(), text)

    def test_mined_scenarios_equal_scenarios_cut_one_by_one(self):
        r = real_replay()
        rng = random.Random(1)
        for case in rng.sample(list(r.suite.cases), 25):
            s = case.scenario
            ego_id = s.id.split(":")[1].split("@")[0]
            self.assertEqual(s, cut_scenario(r.log, ego_id, s.start, s.frames, reach=r.suite.config.reach))

    def test_chained_reruns_are_exact_on_real_traffic(self):
        r = real_replay()
        config = r.suite.config
        rng = random.Random(2)
        failing = list(r.suite.failures)
        for case in failing + rng.sample(list(r.suite.cases), 40):
            subject = case.subject(config, r.suite.changers(case.scenario))
            reruns = Reruns(subject)
            for rate in (0.02, 0.2, 0.5):
                dropped = frozenset(v for v in subject.labels if rng.random() < rate)
                direct = simulate(case.scenario, config.planner, config.check, case.scenario.without(dropped))
                # hollow: the ego drove into one of the unlabelled vehicles, each held up on its own
                hits = (against(case.scenario, direct, [a]) for a in case.scenario.agents if a.id in dropped)
                hollow = any(hit is not None and hit.kind == "front" for hit in hits)
                self.assertEqual(reruns.outcome(dropped & subject.relevant), (direct.verdict(config.check), hollow))
        subjects = dict(zip((c.scenario.id for c in r.hazards.cases), r.hazards.subjects()))
        for case in rng.sample(list(r.hazards.cases), 60):
            subject = subjects[case.scenario.id]
            reruns = Reruns(subject)
            for rate in (0.02, 0.2, 0.5):
                dropped = frozenset(v for v in subject.labels if rng.random() < rate)
                direct = case.decide(dropped)
                self.assertEqual(reruns.outcome(dropped & subject.relevant), (direct.verdict, case.hollow(direct)))


class ReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = real_report()

    def test_counts_add_up(self):
        d = self.data
        sc, follow, hazard = d["scenarios"], d["following"], d["hazard"]
        self.assertEqual(sc["found"], sc["used"] + sc["start_breaks_check"] + sc["replay_artefact"])
        self.assertEqual(follow["pass"] + follow["fail"], sc["used"])
        self.assertEqual(hazard["pass"] + hazard["fail"] + hazard["not_in_a_through_lane"], sc["used"])
        self.assertEqual(sum(follow["reasons"].values()), follow["fail"])
        self.assertEqual(sum(follow["causes"].values()), follow["fail"])
        self.assertEqual(sum(follow["decisive_per_failure"].values()), follow["fail"])
        self.assertEqual(sum(k * n for k, n in follow["decisive_per_failure"].items()), follow["decisive_labels"])
        self.assertEqual(sum(hazard["decisive_per_failure"].values()), hazard["fail"])
        self.assertEqual(sum(k * n for k, n in hazard["decisive_per_failure"].items()),
                         hazard["decisive_vehicle_labels"])
        self.assertEqual(sum(hazard["decisive_by_place"].values()), hazard["decisive_vehicle_labels"])
        alone = follow["one_label_removed_from_passes"]
        self.assertLessEqual(alone["drove_through"] + alone["new_failures"] + alone["new_artefacts"], alone["labels"])

    def test_miss_rows(self):
        d = self.data
        for name in ("following", "hazard"):
            truth, rows = d[name]["fail"], d[name]["misses"]
            self.assertEqual([(r["placement"], r["rate"]) for r in rows],
                             [(p, rate) for p in ("random", "lane_changers") for rate in replay.RATES])
            for r in rows:
                self.assertAlmostEqual(r["caught"] + r["hidden"] + r["lost"], truth, places=4)
                self.assertAlmostEqual(r["reported"], r["caught"] + r["created"], places=4)
                self.assertAlmostEqual(r["hidden_share"], r["hidden"] / truth, places=5)
            by = {(r["placement"], r["rate"]): r for r in rows}
            for rate in replay.RATES:      # the same number of labels is missing under both placements
                self.assertEqual(by[("random", rate)]["missing"], by[("lane_changers", rate)]["missing"])
        # In these runs no missing label created a failure in the hazard check, and no run was set aside.
        self.assertTrue(all(r["created"] == 0 and r["lost"] == 0 for r in d["hazard"]["misses"]))

    def test_scope_rows(self):
        d = self.data
        rows = {(r["region"], r["reach"]): r for r in d["scope"]}
        self.assertEqual(len(rows), 3 * len(replay.SCOPE_REACH))
        widest = rows[("either", max(replay.SCOPE_REACH))]
        self.assertEqual(widest["hazard"], d["hazard"]["decisive_vehicle_labels"])
        self.assertLessEqual(widest["following"], d["following"]["decisive_labels"])

    def test_report_is_plain_json(self):
        text = json.dumps(self.data, allow_nan=False)
        self.assertEqual(json.loads(text)["schema_version"], replay.REPORT_SCHEMA)
        self.assertLessEqual(max(len(line) for line in replay.format_report(self.data).splitlines()), 100)

    def test_same_seed_same_rows(self):
        subjects = real_replay().suite.subjects()[:300]
        first = miss_sweep(subjects, [0.05, 0.2], trials=3, seed=3)
        self.assertEqual(first, miss_sweep(subjects, [0.05, 0.2], trials=3, seed=3))
        self.assertNotEqual(first, miss_sweep(subjects, [0.05, 0.2], trials=3, seed=4))


class CommandTest(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_replay_prints_the_report_and_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out" / "replay.json"
            code, out, _ = self.run_cli("replay", "--rates", "0.05", "--trials", "2", "--seed", "3", "--json", str(path))
            self.assertEqual(code, 0)
            want = replay.report(real_replay(), rates=[0.05], trials=2, seed=3)
            self.assertEqual(out, replay.format_report(want) + f"\nwrote {path}\n")
            written = json.loads(path.read_text(encoding="utf-8"))
            # the bundled log is named by its place in the repository, never by an absolute path
            self.assertEqual(written.pop("inputs"), {"log": {
                "path": "logs/us101.json.gz", "sha256": hashlib.sha256(REAL_LOG.read_bytes()).hexdigest()}})
            self.assertEqual(written, json.loads(json.dumps(want)))

    def test_replay_on_a_made_up_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "toy.json"
            dump_log(toy_log(), path)
            code, out, _ = self.run_cli("replay", "--log", str(path), "--trials", "3", "--rates", "0,0.5")
            self.assertEqual(code, 0)
            self.assertIn("Log toy: 7 vehicles over 30 s at 10 Hz, 3 lanes (3 run through)", out)
            self.assertIn("20 found; 4 left out because the start already breaks the check; 1 left out as replay", out)
            self.assertIn("complete labels: 14 PASS, 1 FAIL (1 time to collision)", out)
            self.assertIn("1 of the 1 failures pass when one label is removed", out)

    def test_replay_takes_the_hazard_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "toy.json"
            dump_log(toy_log(), path)
            code, out, _ = self.run_cli("replay", "--log", str(path), "--trials", "1", "--rates", "0.5",
                                        "--hazard-seconds", "4", "--lane-change-seconds", "6")
            self.assertEqual(code, 0)
            self.assertIn("4 s ahead; leave the lane", out)
            self.assertIn("a lane change takes 6 s;", out)
            want = replay.report(replay.build(toy_log(), hazard=HazardConfig(seconds_ahead=4.0, change_seconds=6.0)),
                                 rates=[0.5], trials=1, seed=replay.SEED)
            self.assertEqual(out, replay.format_report(want) + "\n")

    def test_replay_writes_the_chart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, chart = Path(tmp) / "toy.json", Path(tmp) / "charts" / "toy.svg"
            dump_log(toy_log(), path)
            code, out, _ = self.run_cli("replay", "--log", str(path), "--trials", "2", "--rates", "0.2,0.5",
                                        "--svg", str(chart))
            self.assertEqual(code, 0)
            self.assertTrue(out.endswith(f"wrote {chart}\n"))
            want = replay.report(replay.build(toy_log()), rates=[0.2, 0.5], trials=2, seed=replay.SEED)
            svg = chart.read_text(encoding="utf-8")
            self.assertEqual(svg, replay_svg(want, subtitle=replay_subtitle(want)))
            self.assertIn("Recorded traffic (log toy), modelled planner and checks | mean of 2 runs", svg)

    def test_errors_exit_with_code_2(self):
        for argv, message in (
                (("replay", "--log", "no-such-log.json"), "no traffic log at"),
                (("replay", "--trials", "0"), "--trials must be at least 1"),
                (("replay", "--seconds", "0"), "--seconds must be positive"),
                (("replay", "--lane-change-seconds", "0"), "--lane-change-seconds must be positive"),
                (("replay", "--svg", "chart.png"), "--svg must be a file name ending in .svg"),
                (("replay", "--hazard-seconds", "10"), "--hazard-seconds must be positive and shorter than --seconds"),
                (("replay", "--rates", "2"), "rates must be between 0 and 1")):
            code, _, err = self.run_cli(*argv) if "--rates" not in argv else self._usage(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn(message, err, argv)

    def test_a_file_that_is_not_a_log_gives_one_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "report.json").write_text(json.dumps({"schema_version": 1, "checks": []}), encoding="utf-8")
            (tmp / "list.json").write_text("[1, 2]", encoding="utf-8")
            (tmp / "notes.json").write_text("not JSON", encoding="utf-8")
            (tmp / "cut.json.gz").write_bytes(gzip.compress(b'{"schema_version": 1}')[:-12])   # cut short
            for dt, stem in ((0, "dt0"), (-0.1, "dtneg"), (float("nan"), "dtnan")):
                (tmp / f"{stem}.json").write_text(json.dumps({"schema_version": 1, "name": "x", "dt": dt, "tracks": []}),
                                                  encoding="utf-8")
            for name, message in (("report.json", "not a traffic log (no field 'dt')"),
                                  ("list.json", "not a traffic log (expected a JSON object)"),
                                  ("notes.json", "not valid JSON"), ("cut.json.gz", "not a readable .gz file"),
                                  ("dt0.json", "not a traffic log (dt must be a positive number of seconds, got 0)"),
                                  ("dtneg.json", "not a traffic log (dt must be a positive number of seconds, got -0.1)"),
                                  ("dtnan.json", "not a traffic log (dt must be a positive number of seconds, got nan)")):
                code, _, err = self.run_cli("replay", "--log", str(tmp / name))
                self.assertEqual(code, 2, name)
                self.assertEqual(err.count("\n"), 1, err)                       # one line, no traceback
                self.assertIn(f"{tmp / name}: {message}", err)

    def test_a_window_longer_than_the_log_is_an_error_not_a_table_of_zeros(self):
        code, out, err = self.run_cli("replay", "--seconds", "301", "--trials", "1")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err.count("\n"), 1, err)
        self.assertIn("no usable 301 s scenario in", err)

    def test_the_default_log_missing_says_where_it_comes_from(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("labelbudget.cli.DEFAULT_LOG", Path(tmp) / "us101.json.gz"):
            code, _, err = self.run_cli("replay")
        self.assertEqual(code, 2)
        self.assertIn("the recording ships with the repository, not with an installed package", err)

    def _usage(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()


if __name__ == "__main__":
    unittest.main()
