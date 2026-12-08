import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from labelbudget.cli import DEMO_CHECKS, main
from labelbudget.synth import SceneConfig, make_scenes
from labelbudget.tracks import dump_log

from tests.roads import toy_log

ROOT = Path(__file__).resolve().parent.parent


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CliTest(unittest.TestCase):
    def test_demo(self):
        code, out, _ = run("demo", "--trials", "3")
        self.assertEqual(code, 0)
        self.assertIn("SYNTHETIC DATA", out)
        self.assertIn("<- flips", out)
        self.assertIn("verdict flips: the PASS comes from label errors", out)

    def test_synth_then_check_with_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            code, out, _ = run("synth", "--out", str(tmp), "--frames", "300", "--seed", "1")
            self.assertEqual(code, 0)
            code, out, _ = run("check", "--labels", str(tmp / "labels.jsonl"),
                               "--preds", str(tmp / "preds.jsonl"), "--checks", str(tmp / "checks.json"),
                               "--rates", "0,0.05", "--trials", "2", "--json", str(tmp / "report.json"))
            self.assertEqual(code, 0, out)
            report = json.loads((tmp / "report.json").read_text())
            self.assertEqual([c["check"] for c in report["checks"]],
                             [c["name"] for c in DEMO_CHECKS["checks"]])
            self.assertEqual(len(report["checks"][0]["cells"]), 4)  # 2 rates x 2 overlaps

    def test_synth_with_audit_then_audit_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            code, out, _ = run("synth", "--out", str(tmp), "--frames", "400", "--label-miss", "0.03",
                               "--audit-share", "0.5")
            self.assertEqual(code, 0, out)
            self.assertTrue((tmp / "audit.jsonl").exists())
            code, out, _ = run("audit", "--labels", str(tmp / "labels.jsonl"), "--preds",
                               str(tmp / "preds.jsonl"), "--audit", str(tmp / "audit.jsonl"),
                               "--checks", str(tmp / "checks.json"))
            self.assertEqual(code, 0, out)
            self.assertIn("blind audit:", out)
            self.assertIn("gate:", out)

    def test_synth_rejects_bad_shares(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = run("synth", "--out", tmp, "--label-miss", "1.5")
            self.assertEqual(code, 2)
            self.assertIn("--label-miss must be between 0 and 1", err)

    def test_plan(self):
        code, out, _ = run("plan", "--budget", "0.01")
        self.assertEqual(code, 0)
        flat = " ".join(out.split())
        self.assertIn("until 299 objects in the slice are covered", flat)
        self.assertIn("whole frames", flat)
        self.assertIn("rule of three gives about 3 / 0.01 = 300", flat)
        code, out, _ = run("plan", "--budget", "0.01", "--objects-per-frame", "0.7875")
        self.assertIn("about 380 frames", out)

    def test_plan_rejects_bad_budgets(self):
        for bad in ("0", "1", "-0.1", "3"):
            code, _, err = run("plan", "--budget", bad)
            self.assertEqual(code, 2)
            self.assertIn("--budget must be strictly between 0 and 1", err)

    def test_bad_labels_file_reports_the_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "labels.jsonl").write_text('{"frame": 0, "id": "a", "cls": "car", "x": 1, "y": 0}\n'
                                             '{"frame": 0, "id": "a", "cls": "car", "x": 2, "y": 0}\n')
            (tmp / "preds.jsonl").write_text("")
            code, _, err = run("check", "--labels", str(tmp / "labels.jsonl"),
                               "--preds", str(tmp / "preds.jsonl"),
                               "--checks", str(ROOT / "examples" / "checks.json"))
            self.assertEqual(code, 2)
            self.assertIn("labels.jsonl:2: duplicate id 'a'", err)

    def test_need_for_a_pass(self):
        code, out, _ = run("need", "--metric", "recall", "--measured", "0.94", "--min", "0.93")
        self.assertEqual(code, 0)
        flat = " ".join(out.split())
        self.assertIn("recall 0.940 against a pass bar of 0.930: PASS", flat)
        self.assertIn("more than 1.06% of the slice's real objects are missing", flat)
        self.assertIn("label recall >= 98.94% in this slice", flat)
        self.assertIn("until 281 objects in the slice are covered", flat)
        self.assertIn("budget 2.13%, audit 140 objects", flat)

    def test_need_for_a_precision_fail_and_edge_cases(self):
        code, out, _ = run("need", "--metric", "precision", "--measured", "0.92", "--min", "0.93")
        self.assertEqual(code, 0)
        self.assertIn("more than 1.08%", " ".join(out.split()))
        code, out, _ = run("need", "--metric", "recall", "--measured", "0.94", "--min", "0.93",
                           "--overlap", "0")
        self.assertIn("cannot flip this verdict", out)
        code, out, _ = run("need", "--metric", "recall", "--measured", "0.93", "--min", "0.93")
        self.assertEqual(code, 0)
        self.assertIn("No margin", out)
        code, _, err = run("need", "--metric", "recall", "--measured", "1.5", "--min", "0.93")
        self.assertEqual(code, 2)
        self.assertIn("measured must be a number between 0 and 1", err)

    def test_bad_checks_give_one_line_and_exit_2(self):
        good = DEMO_CHECKS["checks"][0]
        cases = {
            "min": dict(good, min="0.93"),
            "min ": dict(good, min=True),
            "between 0 and 1": dict(good, min=1.5),
            "lanes": dict(good, slice=dict(good["slice"], lanes=["0"])),
            "name must use only": dict(good, name="../x"),
            "unknown field(s): mni": dict(good, mni=0.9),
            "unknown slice field(s): lane": dict(good, slice=dict(good["slice"], lane=[0])),
            "unknown metric": dict(good, metric="f1"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run("synth", "--out", str(tmp), "--frames", "20")
            for expected, check in cases.items():
                (tmp / "bad.json").write_text(json.dumps({"checks": [check]}))
                code, _, err = run("check", "--labels", str(tmp / "labels.jsonl"),
                                   "--preds", str(tmp / "preds.jsonl"), "--checks", str(tmp / "bad.json"))
                self.assertEqual(code, 2, expected)
                self.assertEqual(len(err.strip().splitlines()), 1, err)
                self.assertIn("bad.json: check #1", err)
                self.assertIn(expected.strip(), err)
                self.assertNotIn("Traceback", err)
            (tmp / "bad.json").write_text('{"checks": [}')
            code, _, err = run("check", "--labels", str(tmp / "labels.jsonl"),
                               "--preds", str(tmp / "preds.jsonl"), "--checks", str(tmp / "bad.json"))
            self.assertEqual(code, 2)
            self.assertIn("bad.json:1: not valid JSON", err)

    def test_json_report_v1(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run("synth", "--out", str(tmp), "--frames", "300", "--seed", "1")
            code, out, _ = run("check", "--labels", str(tmp / "labels.jsonl"),
                               "--preds", str(tmp / "preds.jsonl"), "--checks", str(tmp / "checks.json"),
                               "--rates", "0,0.05", "--trials", "2", "--json", str(tmp / "out" / "r.json"))
            self.assertEqual(code, 0, out)

            def no_nan(token):
                raise AssertionError(f"report contains {token}")

            text = (tmp / "out" / "r.json").read_text()
            report = json.loads(text, parse_constant=no_nan)
            self.assertEqual(report["schema_version"], 1)
            self.assertEqual(report["tool"]["name"], "labelbudget")
            self.assertEqual(report["run"], {"command": "check", "seed": 7, "trials": 2, "error": "drop",
                                             "rates": [0.0, 0.05], "overlaps": [0.0, 1.0]})
            for name in ("labels", "preds", "checks"):
                path = Path(report["inputs"][name]["path"])
                self.assertEqual(report["inputs"][name]["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            first = report["checks"][0]
            self.assertIn("need", first)
            self.assertIn("closed_form", first)
            self.assertEqual(json.loads(json.dumps(report)), report)

    def test_svg_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run("synth", "--out", str(tmp), "--frames", "200")
            args = ["check", "--labels", str(tmp / "labels.jsonl"), "--preds", str(tmp / "preds.jsonl"),
                    "--checks", str(tmp / "checks.json"), "--rates", "0,0.05", "--trials", "2"]
            code, out, _ = run(*args, "--svg-dir", str(tmp / "charts"))
            self.assertEqual(code, 0, out)
            svg = (tmp / "charts" / "far_ego_lane_recall.svg").read_text()
            self.assertIn("recall &gt;= 0.930", svg)
            self.assertNotIn("Synthetic data", svg)  # the demo's subtitle stays in the demo
            code, _, err = run(*args, "--svg-dir", str(tmp / "c"), "--overlap", "0,0.25,0.5,1")
            self.assertEqual(code, 2)
            self.assertIn("at most 3 overlaps", err)
            code, _, err = run(*args, "--svg-dir", str(tmp / "chart.svg"))
            self.assertEqual(code, 2)
            self.assertIn("is a folder", err)

    def test_demo_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.json"
            code, _, _ = run("demo", "--trials", "2", "--json", str(path))
            self.assertEqual(code, 0)
            report = json.loads(path.read_text())
            self.assertEqual(report["inputs"], {"synthetic": True, "seed": 7, "frames": 2000})
            self.assertEqual(report["checks"][0]["need"]["audit_objects_95"], 75)

    def test_example_checks_file_matches_demo(self):
        self.assertEqual(json.loads((ROOT / "examples" / "checks.json").read_text()), DEMO_CHECKS)

    def test_replay_settings_must_be_finite(self):
        for argv in (("--lane-change-seconds", "inf"), ("--seconds", "inf"), ("--hazard-seconds", "nan")):
            code, _, err = run("replay", *argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(len(err.strip().splitlines()), 1, err)
        # Finite but too large to work with: one line too, not a traceback.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "toy.json"
            dump_log(toy_log(), path)
            for argv in (("--lane-change-seconds", "1e308"), ("--seconds", "1e308")):
                code, _, err = run("replay", "--log", str(path), *argv)
                self.assertEqual(code, 2, argv)
                self.assertEqual(len(err.strip().splitlines()), 1, err)

    def test_help_has_no_empty_defaults_and_no_local_paths(self):
        for command in ("synth", "check", "need", "plan", "review", "audit", "ngsim", "replay", "demo"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
                main([command, "--help"])
            flat = " ".join(out.getvalue().split())
            self.assertNotIn("(default: None)", flat, command)
            self.assertNotIn("(default: [])", flat, command)
            self.assertNotIn("(default: /", flat, command)
            if command == "replay":
                self.assertIn("default: logs/us101.json.gz, which ships with the repository", flat)


class SynthTest(unittest.TestCase):
    def test_same_seed_same_scenes(self):
        self.assertEqual(make_scenes(5, SceneConfig(frames=50)), make_scenes(5, SceneConfig(frames=50)))
        self.assertNotEqual(make_scenes(5, SceneConfig(frames=50)), make_scenes(6, SceneConfig(frames=50)))

    def test_detector_misses_more_far_away(self):
        from labelbudget.checks import check_from_dict
        from labelbudget.match import match
        labels, preds = make_scenes(2, SceneConfig(frames=1000))
        matching = match(labels, preds)

        def recall(lo, hi):
            check = check_from_dict({"name": "c", "metric": "recall", "min": 0,
                                     "slice": {"range_m": [lo, hi], "classes": ["car"]}})
            n, d = check.counts(labels, preds, matching)
            return n / d

        self.assertGreater(recall(0, 50), recall(200, 250) + 0.05)


if __name__ == "__main__":
    unittest.main()
