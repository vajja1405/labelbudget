"""The interactive page in docs/: its data comes from the tool, and its JavaScript matches Python."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from labelbudget.need import explain, miss_budget
from labelbudget.pipeline import ReviewPlan
from labelbudget.site_data import build, render
from labelbudget.stats import zero_failure_sample_size

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
NODE = shutil.which("node")


class SiteDataTest(unittest.TestCase):
    def test_committed_data_is_current(self):
        committed = (DOCS / "site-data.js").read_text(encoding="utf-8")
        self.assertEqual(committed, render(build()),
                         "docs/site-data.js is stale: run python3 -m labelbudget.site_data docs/site-data.js")

    def test_page_loads_only_local_files(self):
        html = (DOCS / "index.html").read_text(encoding="utf-8")
        for src in re.findall(r'<script[^>]*src="([^"]+)"', html) + re.findall(r'<link[^>]*href="([^"]+)"', html):
            self.assertFalse(src.startswith(("http:", "https:", "//")), f"external asset {src}")
            self.assertTrue((DOCS / src).is_file(), f"missing {src}")

    def test_page_says_synthetic(self):
        html = (DOCS / "index.html").read_text(encoding="utf-8")
        self.assertIn("Synthetic data", html)


@unittest.skipUnless(NODE, "node is not installed")
class JavaScriptPortTest(unittest.TestCase):
    """docs/lb.js against the Python functions it ports, on grids of inputs."""

    def run_js(self, calls):
        proc = subprocess.run([NODE, str(ROOT / "tests" / "js" / "run_lb.js")], input=json.dumps({"calls": calls}),
                              capture_output=True, text=True, timeout=120, check=True)
        results = json.loads(proc.stdout)
        self.assertEqual(len(results), len(calls))
        for call, result in zip(calls, results):
            self.assertNotIn("error", result, f"{call}: {result.get('error')}")
        return [r["ok"] for r in results]

    def test_zero_failure_sample_size(self):
        calls = [["zero", p, c] for p in (0.0005, 0.001, 0.0106, 0.01, 0.02, 0.0394, 0.05, 0.1, 0.25, 0.5, 0.9)
                 for c in (0.5, 0.8, 0.9, 0.95, 0.99, 0.999)]
        for call, got in zip(calls, self.run_js(calls)):
            self.assertEqual(got, zero_failure_sample_size(call[1], call[2]), call)

    def test_need(self):
        values = (0.0, 0.5, 0.8, 0.85, 0.893, 0.9, 0.92, 0.93, 0.94, 0.957, 0.97, 0.99, 1.0)
        calls = []
        for metric in ("recall", "precision"):
            for measured in values:
                for minimum in (0.0, 0.85, 0.9, 0.93, 0.95, 1.0):
                    for overlap in (None, 0.0, 0.25, 0.5, 0.75, 1.0):
                        calls.append(["need", metric, measured, minimum, overlap, 0.95, 0.7875])
        calls += [["need", "recall", 0.94, 0.93, None, c, f] for c in (0.9, 0.99) for f in (0.5, 3.0)]
        for call, got in zip(calls, self.run_js(calls)):
            _, metric, measured, minimum, overlap, confidence, per_frame = call
            need = miss_budget(metric, measured, minimum, overlap)
            with self.subTest(call=call):
                if need is None:
                    self.assertIsNone(got)
                    continue
                self.assertEqual(got["direction"], need.direction)
                self.assertAlmostEqual(got["miss_budget"], need.miss_budget, places=12)
                self.assertAlmostEqual(got["required_label_recall"], need.required_label_recall, places=12)
                self.assertEqual(got["audit_objects"], need.audit_objects(confidence))
                self.assertEqual(got["audit_frames"], need.audit_frames(per_frame, confidence))
                self.assertEqual(got["explain"], explain(need, confidence, per_frame))

    def test_review_planner(self):
        calls = [["review", r, a, s, c, t, h]
                 for r in (0.8, 0.893333, 0.93, 0.97)
                 for a in (0.5, 0.85, 0.93, 0.97, 1.0)
                 for s in (0.0, 0.5, 0.9, 1.0)
                 for c in (0.0, 0.3, 0.6, 0.9, 1.0)
                 for t in (0.9, 0.93)
                 for h in (1.0, 0.5, 0.3, 0.0)]
        kinds = set()
        for call, got in zip(calls, self.run_js(calls)):
            _, r, a, s, c, t, h = call
            plan = ReviewPlan(true_recall=r, auto_recall=a, shared=s, catch=c, minimum=t, hard_ratio=h)
            need = plan.owner_need()
            kind, value = plan.catch_rule()
            kinds.add(kind)
            with self.subTest(call=call):
                for key, want in (("draft_q", plan.draft_q), ("q", plan.q), ("miss_rate", plan.miss_rate),
                                  ("label_recall", plan.label_recall), ("measured", plan.measured),
                                  ("rule_value", value), ("min_hard_ratio", plan.min_hard_ratio()),
                                  ("min_shared", plan.min_shared()),
                                  ("owner_budget", need.miss_budget if need else None)):
                    if want is None:
                        self.assertIsNone(got[key], key)
                    else:
                        self.assertAlmostEqual(got[key], want, places=12, msg=key)
                self.assertEqual(got["rule_kind"], kind)
                self.assertEqual(got["seen_passes"], plan.seen_passes)
                self.assertEqual(got["truly_passes"], plan.truly_passes)
        self.assertEqual(kinds, {"nothing", "any", "at_least", "at_most", "none"})

    def test_review_planner_edges(self):
        # True recall on the bar (a right PASS that rounding turned into a wrong FAIL), and true recall 0
        # (where rounding put measured recall below 0).
        calls = [["review", r, a, 0.0, c, r, h] for r in (0.5, 0.9, 0.93, 0.95) for a in (0.5, 0.85, 0.95)
                 for c in (0.0, 0.6, 1.0) for h in (1.0, 0.5)]
        calls += [["review", 0.0, a, s, 0.0, 0.05, 1.0] for a in (0.001, 0.5) for s in (0.0, 0.25, 1.0)]
        for call, got in zip(calls, self.run_js(calls)):
            _, r, a, s, c, t, h = call
            plan = ReviewPlan(true_recall=r, auto_recall=a, shared=s, catch=c, minimum=t, hard_ratio=h)
            with self.subTest(call=call):
                self.assertTrue(plan.verdict_right)
                self.assertEqual(got["seen_passes"], plan.seen_passes)
                self.assertEqual(got["truly_passes"], plan.truly_passes)
                self.assertEqual(got["rule_kind"], plan.catch_rule()[0])
                self.assertAlmostEqual(got["measured"], plan.measured, places=12)

    def test_numbers_print_as_python_prints_them(self):
        # toFixed rounds an exact tie (15.625 to two places) up, and Python rounds it to the even digit.
        values = [(j / 2 ** (d + 1), d) for d in range(4) for j in range(-41, 42, 2)]
        values += [(100 * (k / 10000), 2) for k in range(0, 10001, 7)] + [(k / 10000, 3) for k in range(0, 10001, 7)]
        got = self.run_js([["fixed", x, d] for x, d in values])
        self.assertEqual(got, [format(x, f".{d}f") for x, d in values])

    def test_closed_forms_match_need(self):
        # The page draws r / (1 - o*m) and p (1 - m) / (1 - o*m); at the budget they must land on the bar.
        r, p, t = 0.893333, 0.956938, 0.93
        calls, budgets = [], []
        for o in (0.25, 0.5, 0.75, 1.0):
            m = miss_budget("recall", r, t, o).miss_budget
            calls.append(["closed", r, p, o, m]); budgets.append(("recall", o))
        for o in (0.0, 0.25, 0.5):
            m = miss_budget("precision", p, t, o).miss_budget
            calls.append(["closed", r, p, o, m]); budgets.append(("precision", o))
        for (metric, o), (rec, prec) in zip(budgets, self.run_js(calls)):
            self.assertAlmostEqual(rec if metric == "recall" else prec, t, places=12, msg=(metric, o))


if __name__ == "__main__":
    unittest.main()
