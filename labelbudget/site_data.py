"""Build docs/site-data.js: every simulated number the interactive page shows, computed by this package.

    python3 -m labelbudget.site_data docs/site-data.js

tests/test_site.py rebuilds it and fails if the committed file differs, so the
page cannot drift from the tool. The page's calculators (need, review planner)
run a JavaScript port, docs/lb.js, which the same test checks against Python.
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Dict, List

from . import __version__
from .audit import audit_check
from .budget import find_budget
from .checks import check_from_dict
from .cli import BANNER, DEMO_CHECKS, parse_rates
from .label_errors import plant
from .match import group_by_frame, match, match_frame
from .need import miss_budget
from .slices import LANE_WIDTH_M
from .synth import CLASS_PROFILE, SceneConfig, blind_audit, make_scenes, with_label_misses

SEED = 7
TRIALS = 20
RATES = "0:0.06:0.0025"
OVERLAPS = (0.0, 0.5, 1.0)
SCENE_RATE = 0.04            # the frames the scene viewer shows come from this cell's first trial
SCENE_FRAMES = 6
AUDIT_SHARES = (0.05, 0.10, 0.25, 0.50, 1.00)
AUDIT_DRAWS = 40

# Starting values for the page's review planner. All of them are assumptions, not measurements.
# The draft-shown catch rate (0.6) sits near a result from another field, not from driving data:
# clinicians shown pre-filled suggestions annotated a median 58% of the spans the suggestions left out,
# and 74% without suggestions (Levy et al., CHI 2021, arXiv:2103.04725). The blind rate (0.9) is an
# optimistic assumption above that 74%. I found no public measurement of `shared` or the hard ratio
# for driving labels, so 0.9 and 0.5 are stress cases, offered next to milder presets.
PLANNER_DEFAULTS = {
    "auto_recall": 0.93,
    "shared": 0.9,
    "shared_presets": [0.0, 0.5, 0.9],
    "catch_draft_shown": 0.6,
    "catch_blind": 0.9,
    "hard_ratio": 1.0,
    "hard_presets": [1.0, 0.5],
}


def _r(x: float, places: int = 6) -> float:
    return round(float(x), places)


def _sweep(budgets) -> Dict:
    out = {}
    for budget in budgets:
        series = {}
        for overlap in OVERLAPS:
            cells = sorted((c for c in budget.cells if c.overlap == overlap), key=lambda c: c.rate)
            series[repr(float(overlap))] = {
                "mean": [_r(c.means[budget.check.metric]) for c in cells],
                "passes": [c.passes for c in cells],
                "corrupted": [c.corrupted for c in cells],
            }
        out[budget.check.name] = series
    return out


def _frames(labels, preds, check, overlap: float) -> List[Dict]:
    """Frames holding a label dropped in the first trial of the (SCENE_RATE, overlap) cell."""
    targets = [b for b in labels if check.slice.contains(b)]
    base = match(labels, preds)
    missed = {b.key for b in targets if b.key not in base.matched_labels}
    rng = random.Random(f"{SEED}:drop:{float(overlap)!r}:{float(SCENE_RATE)!r}:0")  # same draw as the sweep
    changes, _ = plant(targets, missed, "drop", SCENE_RATE, overlap, rng)
    labels_by_frame, preds_by_frame = group_by_frame(labels), group_by_frame(preds)
    out = []
    for frame in sorted({key[0] for key in changes}):
        frame_labels = labels_by_frame[frame]
        frame_preds = preds_by_frame.get(frame, [])
        before = match_frame(frame_labels, frame_preds)
        after = match_frame([b for b in frame_labels if b.key not in changes], frame_preds)
        freed = {pid for lid, pid in before.items() if (frame, lid) in changes}
        if any(pid in freed for pid in after.values()):
            continue  # a freed detection re-matched a neighbour; keep the viewer to the simple cases
        by_pred = {pid: lid for lid, pid in before.items()}
        out.append({
            "frame": frame,
            "objects": [{"id": b.id, "cls": b.cls, "x": b.x, "y": b.y, "slice": check.slice.contains(b),
                         "detected": b.id in before, "dropped": b.key in changes} for b in frame_labels],
            "detections": [{"id": p.id, "cls": p.cls, "x": p.x, "y": p.y, "object": by_pred.get(p.id)}
                           for p in frame_preds],
        })
        if len(out) == SCENE_FRAMES:
            break
    return out


def _audits(labels, preds, check) -> Dict:
    noisy = with_label_misses(labels, preds, SCENE_RATE, 1.0, SEED, check.slice)
    matching = match(noisy, preds)
    draws: Dict[str, List] = {}
    measured = None
    for share in AUDIT_SHARES:
        rows = []
        for seed in range(AUDIT_DRAWS):
            result = audit_check(check, noisy, preds, blind_audit(labels, share, seed), matching=matching)
            measured = result.measured
            est, low, high = result.corrected_recall()
            verdict = result.verdict()
            code = ("flips" if verdict.startswith("verdict flips") else
                    "holds" if verdict == "verdict holds" else "uncertain")
            lo, hi = result.miss_ci
            rows.append([result.frames, result.audited, result.label_misses, result.shared_misses,
                         _r(est), _r(low), _r(high), _r(lo), _r(hi), code])
        draws[repr(float(share))] = rows
    return {"rate": SCENE_RATE, "overlap": 1.0, "measured": _r(measured),
            "columns": ["frames", "audited", "label_misses", "shared_misses", "estimate", "low", "high",
                        "miss_low", "miss_high", "verdict"],
            "shares": list(AUDIT_SHARES), "draws": draws}


def build() -> Dict:
    config = SceneConfig()
    labels, preds = make_scenes(SEED, config)
    checks = [check_from_dict(c) for c in DEMO_CHECKS["checks"]]
    rates = parse_rates(RATES)
    budgets = [find_budget(c, labels, preds, error="drop", rates=rates, overlaps=OVERLAPS,
                           trials=TRIALS, seed=SEED) for c in checks]
    recall, precision = budgets
    example = miss_budget("recall", 0.94, 0.93)
    return {
        "generated_by": "python3 -m labelbudget.site_data docs/site-data.js",
        "version": __version__,
        "banner": BANNER,
        "scene": {"seed": SEED, "frames": config.frames, "lanes": list(config.lanes),
                  "lane_width_m": LANE_WIDTH_M, "max_range_m": config.max_range_m,
                  "classes": {c: {"share": v[0], "near": v[1], "drop": v[2]} for c, v in CLASS_PROFILE.items()}},
        "checks": [{
            "name": b.check.name, "metric": b.check.metric, "min": b.check.minimum,
            "requirement": b.check.requirement(), "slice": b.check.slice.describe(),
            "clean": {"value": _r(b.clean_value), "num": b.clean_counts[0], "den": b.clean_counts[1]},
            "slice_labels": b.slice_labels, "objects_per_frame": _r(b.objects_per_frame),
        } for b in budgets],
        "sweep": {"rates": rates, "overlaps": list(OVERLAPS), "trials": TRIALS, "series": _sweep(budgets)},
        "flip": {"closed_form_all_shared": _r(recall.formula_flip()),
                 "swept_all_shared": recall.flip_rate(1.0),
                 "precision_random": precision.flip_rate(0.0)},
        "need_example": {"metric": "recall", "measured": 0.94, "min": 0.93,
                         "miss_budget": _r(example.miss_budget), "audit_objects": example.audit_objects()},
        "frames": {"random": _frames(labels, preds, recall.check, 0.0),
                   "shared": _frames(labels, preds, recall.check, 1.0)},
        "audits": _audits(labels, preds, recall.check),
        "planner": {"true_recall": _r(recall.clean_value), "min": recall.check.minimum, **PLANNER_DEFAULTS},
    }


def render(data: Dict) -> str:
    body = json.dumps(data, indent=1, sort_keys=True, allow_nan=False)
    return ("// Generated by `python3 -m labelbudget.site_data docs/site-data.js`. Do not edit by hand.\n"
            f"window.LB_DATA = {body};\n")


def main(argv: List[str]) -> int:
    if len(argv) != 1:
        print("usage: python3 -m labelbudget.site_data OUT.js", file=sys.stderr)
        return 2
    Path(argv[0]).write_text(render(build()), encoding="utf-8")
    print(f"wrote {argv[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
