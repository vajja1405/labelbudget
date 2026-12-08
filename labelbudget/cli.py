"""Command line: synth, check, need, plan, review, audit, demo, ngsim, replay."""
from __future__ import annotations

import argparse
import json
import math
import sys
import textwrap
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from . import __version__
from .audit import audit_check, format_audit
from .budget import Budget, find_budget
from .checks import Check, check_from_dict, load_checks
from .hazard import HazardConfig
from .label_errors import ERRORS
from .need import WORST_CASE_OVERLAP, explain, miss_budget, pct
from .ngsim import ROAD_LANES, THROUGH_LANES, build_log, read_rows
from .pipeline import ReviewPlan, describe as describe_review
from .plot import SERIES, budget_svg, replay_svg
from .records import Box, RecordError, load_boxes, save_boxes
from .replay import RATES as REPLAY_RATES, SEED as REPLAY_SEED, TRIALS as REPLAY_TRIALS
from .replay import build as build_replay, format_report as format_replay, report as replay_report
from .report import file_sha256, format_budget, report_dict
from .stats import zero_failure_sample_size
from .suite import SuiteConfig
from .synth import SceneConfig, blind_audit, make_scenes, with_label_misses
from .tracks import dump_log, load_log

DEMO_CHECKS = {
    "checks": [
        {
            "name": "far_ego_lane_recall",
            "metric": "recall",
            "min": 0.93,
            "slice": {"lanes": [0], "range_m": [150, 250], "classes": ["car", "truck", "motorcycle"]},
        },
        {
            "name": "far_ego_lane_precision",
            "metric": "precision",
            "min": 0.93,
            "slice": {"lanes": [0], "range_m": [150, 250], "classes": ["car", "truck", "motorcycle"]},
        },
    ]
}

BANNER = "SYNTHETIC DATA: made-up highway scenes, detector and thresholds. Not real results."
HEADLINE = "Same share of missing labels, opposite verdicts"
SUBTITLE = "Synthetic data | ego lane, 150-250 m, vehicles"
DEFAULT_RATES = "0:0.06:0.005"
DEFAULT_OVERLAPS = "0,1"
DEFAULT_LOG = Path(__file__).resolve().parent.parent / "logs" / "us101.json.gz"   # ships with the repository


def parse_rates(text: str) -> List[float]:
    """'0:0.06:0.005' (start:stop:step, stop included when on the grid) or '0,0.02,0.04'."""
    try:
        if ":" in text:
            start, stop, step = (float(v) for v in text.split(":"))
            if step <= 0 or stop < start:
                raise ValueError
            n = int(math.floor((stop - start) / step + 1e-9))
            rates = [round(start + i * step, 6) for i in range(n + 1)]
        else:
            rates = [float(v) for v in text.split(",")]
    except (ValueError, OverflowError):
        raise argparse.ArgumentTypeError(f"bad rates {text!r}; use start:stop:step or a,b,c") from None
    if any(not 0 <= r <= 1 for r in rates):
        raise argparse.ArgumentTypeError("rates must be between 0 and 1")
    return sorted(set(rates))


def parse_overlaps(text: str) -> List[float]:
    try:
        values = [float(v) for v in text.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"bad overlap list {text!r}; use e.g. 0,0.5,1") from None
    if any(not 0 <= v <= 1 for v in values):
        raise argparse.ArgumentTypeError("overlap values must be between 0 and 1")
    return sorted(set(values))


def say(text: str, indent: str = "") -> None:
    """Print a paragraph wrapped to 100 columns ('- ' starts a bullet)."""
    rest = "  " if indent == "- " else indent
    print(textwrap.fill(text, width=100, initial_indent=indent, subsequent_indent=rest))


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


OVERLAP_HELP = ("comma list in [0,1]. With k errors, round(overlap*k) land on labels of objects the "
                "model also missed and the rest at random: 0 = all random, 1 = all on model misses")


class _Parser(argparse.ArgumentParser):
    """Usage errors print one line and exit with code 2, like every other user error."""

    def error(self, message: str):  # type: ignore[override]
        self.exit(2, f"{self.prog}: error: {message}\n")


class _HelpFormatter(argparse.ArgumentDefaultsHelpFormatter):
    """Shows each option's default, except where there is none: no "(default: None)" or "(default: [])"."""

    def _get_help_string(self, action: argparse.Action) -> Optional[str]:
        empty = action.default is None or action.default == []
        return action.help if empty else super()._get_help_string(action)


def build_parser() -> argparse.ArgumentParser:
    fmt = _HelpFormatter
    parser = _Parser(
        prog="labelbudget", formatter_class=fmt,
        description="How much label error can an evaluation check absorb before its pass/fail flips?")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("synth", formatter_class=fmt, help="write synthetic highway labels and predictions")
    p.add_argument("--out", type=Path, required=True, help="output folder")
    p.add_argument("--frames", type=int, default=SceneConfig().frames, help="frames to generate")
    p.add_argument("--seed", type=int, default=7, help="random seed")
    p.add_argument("--label-miss", type=float, default=0.0,
                   help="share of the demo slice's labels to leave out of labels.jsonl (0 = perfect labels)")
    p.add_argument("--label-overlap", type=float, default=1.0,
                   help="overlap for those missing labels (1 = all are objects the model also missed)")
    p.add_argument("--audit-share", type=float, default=0.0,
                   help="also write audit.jsonl, a blind re-label of this share of frames (0 = none)")
    p.set_defaults(func=cmd_synth)

    p = sub.add_parser("check", formatter_class=fmt, help="find each check's label-error budget")
    p.add_argument("--labels", type=Path, required=True, help="evaluation labels (.jsonl)")
    p.add_argument("--preds", type=Path, required=True, help="model predictions (.jsonl)")
    p.add_argument("--checks", type=Path, required=True, help="checks file (.json)")
    p.add_argument("--error", choices=sorted(ERRORS), default="drop", help="error type to plant")
    p.add_argument("--rates", type=parse_rates, default=DEFAULT_RATES,
                   help="error rates to sweep: start:stop:step or a,b,c")
    p.add_argument("--overlap", type=parse_overlaps, default=DEFAULT_OVERLAPS, help=OVERLAP_HELP)
    p.add_argument("--trials", type=int, default=20, help="seeded trials per cell")
    p.add_argument("--seed", type=int, default=7, help="random seed")
    p.add_argument("--json", type=Path, help="also write a JSON report to this file")
    p.add_argument("--svg-dir", type=Path, help="also write one SVG chart per check into this folder")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("need", formatter_class=fmt,
                       help="label quality a check needs, from its measured value and pass bar")
    p.add_argument("--metric", choices=["recall", "precision"], required=True, help="the check's metric")
    p.add_argument("--measured", type=float, required=True, help="the value measured on current labels")
    p.add_argument("--min", type=float, required=True, help="the check's pass bar (a minimum)")
    p.add_argument("--overlap", type=float,
                   help="where misses land (0 = at random, 1 = on model misses); default: the worst case")
    p.add_argument("--confidence", type=float, default=0.95, help="confidence for the audit size")
    p.add_argument("--objects-per-frame", type=float,
                   help="objects in the slice per frame, to turn the audit size into frames")
    p.set_defaults(func=cmd_need)

    p = sub.add_parser("plan", formatter_class=fmt,
                       help="blind audit size that shows label misses are under a budget")
    p.add_argument("--budget", type=float, required=True, help="largest tolerable miss rate, e.g. 0.03")
    p.add_argument("--confidence", type=float, default=0.95, help="confidence level")
    p.add_argument("--objects-per-frame", type=float,
                   help="objects in the slice per frame, to turn the audit size into frames")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("review", formatter_class=fmt,
                       help="plan an auto-label review: label quality left, and whether a recall check survives")
    p.add_argument("--true-recall", type=float, required=True,
                   help="the model's recall in the slice on complete labels (an assumption)")
    p.add_argument("--min", type=float, required=True, help="the recall check's pass bar")
    p.add_argument("--auto-recall", type=float, required=True,
                   help="share of the slice's real objects the auto-labeller's draft contains")
    p.add_argument("--shared", type=float, required=True,
                   help="how much the draft's misses line up with the model's (0 = independent, 1 = the same)")
    p.add_argument("--catch", type=float, required=True,
                   help="share of the draft's misses that review adds back (with --hard-ratio below 1: "
                        "of the misses on objects the model found)")
    p.add_argument("--hard-ratio", type=float, default=1.0,
                   help="how well review finds the draft's misses on objects the model also missed, as a "
                        "multiple of --catch (1 = just as well)")
    p.add_argument("--confidence", type=float, default=0.95, help="confidence for the audit size")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("audit", formatter_class=fmt,
                       help="measure label misses with a blind audit and test each verdict")
    p.add_argument("--labels", type=Path, required=True, help="evaluation labels (.jsonl)")
    p.add_argument("--preds", type=Path, required=True, help="model predictions (.jsonl)")
    p.add_argument("--audit", type=Path, required=True,
                   help="blind re-label of a random sample of frames (.jsonl, same format)")
    p.add_argument("--checks", type=Path, required=True, help="checks file (.json)")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("ngsim", formatter_class=fmt,
                       help="turn NGSIM vehicle-trajectory exports (.csv) into a traffic log")
    p.add_argument("csv", type=Path, nargs="+", help="CSV export(s) of one location and one recording period")
    p.add_argument("--name", required=True, help="a short name for the log, e.g. us101")
    p.add_argument("--out", type=Path, required=True, help="output file (.json or .json.gz)")
    p.add_argument("--road-lanes", type=int, default=ROAD_LANES,
                   help="NGSIM lane ids up to this are lanes of the road (the rest are ramps)")
    p.add_argument("--through-lanes", type=int, default=THROUGH_LANES,
                   help="lane ids up to this run through (the rest of the road's lanes end)")
    p.add_argument("--source", action="append", default=[], metavar="KEY=VALUE",
                   help="where the rows came from, kept in the log: dataset, publisher, licence, url, ... "
                        "(repeat for each field)")
    p.set_defaults(func=cmd_ngsim)

    p = sub.add_parser("replay", formatter_class=fmt,
                       help="replay a planner through scenarios cut from a real traffic log, with labels "
                            "complete and with labels missing")
    # No default here, or --help would print this checkout's absolute path; cmd_replay fills it in.
    p.add_argument("--log", type=Path,
                   help="traffic log (.json or .json.gz); default: logs/us101.json.gz, which ships with the repository")
    p.add_argument("--seconds", type=float, default=10.0, help="length of a scenario")
    p.add_argument("--hazard-seconds", type=float, default=HazardConfig().seconds_ahead,
                   help="hazard check: the ego reaches the hazard this long into the scenario")
    p.add_argument("--lane-change-seconds", type=float, default=HazardConfig().change_seconds,
                   help="hazard check: how long a lane change takes")
    p.add_argument("--rates", type=parse_rates, default=",".join(f"{r:g}" for r in REPLAY_RATES),
                   help="shares of labels to leave out: start:stop:step or a,b,c")
    p.add_argument("--trials", type=int, default=REPLAY_TRIALS, help="runs of the whole suite at each rate")
    p.add_argument("--seed", type=int, default=REPLAY_SEED, help="random seed")
    p.add_argument("--svg", type=Path, help="also write a chart of the missing-label sweep to this file")
    p.add_argument("--json", type=Path, help="also write a JSON report to this file")
    p.set_defaults(func=cmd_replay)

    p = sub.add_parser("demo", formatter_class=fmt, help="run the whole story on built-in synthetic data")
    p.add_argument("--seed", type=int, default=7, help="random seed")
    p.add_argument("--trials", type=int, default=20, help="seeded trials per cell")
    p.add_argument("--svg", type=Path, help="also write the headline chart to this file")
    p.add_argument("--json", type=Path, help="also write a JSON report to this file")
    p.set_defaults(func=cmd_demo)
    return parser


def cmd_synth(args: argparse.Namespace) -> int:
    for name in ("label_miss", "label_overlap", "audit_share"):
        _require(0 <= getattr(args, name) <= 1, f"--{name.replace('_', '-')} must be between 0 and 1")
    _require(args.frames >= 1, "--frames must be at least 1")
    truth, preds = make_scenes(args.seed, SceneConfig(frames=args.frames))
    demo_slice = check_from_dict(DEMO_CHECKS["checks"][0]).slice
    labels = with_label_misses(truth, preds, args.label_miss, args.label_overlap, args.seed, demo_slice)
    args.out.mkdir(parents=True, exist_ok=True)
    save_boxes(args.out / "labels.jsonl", labels)
    save_boxes(args.out / "preds.jsonl", preds)
    (args.out / "checks.json").write_text(json.dumps(DEMO_CHECKS, indent=2) + "\n", encoding="utf-8")
    written = f"{len(labels)} labels, {len(preds)} predictions, an example checks.json"
    if args.audit_share > 0:
        audit = blind_audit(truth, args.audit_share, args.seed)
        save_boxes(args.out / "audit.jsonl", audit)
        written += f" and a blind audit of {len({a.frame for a in audit})} frames"
    print(f"{BANNER}\nwrote {written} to {args.out}")
    return 0


def _run_checks(checks: Sequence[Check], labels: Sequence[Box], preds: Sequence[Box], *, error: str,
                rates: Sequence[float], overlaps: Sequence[float], trials: int, seed: int) -> List[Budget]:
    budgets = []
    for check in checks:
        budget = find_budget(check, labels, preds, error=error, rates=rates,
                             overlaps=overlaps, trials=trials, seed=seed)
        print(format_budget(budget, overlaps))
        print()
        budgets.append(budget)
    return budgets


def _write_json(path: Path, report: dict) -> None:
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"wrote {path}")


def cmd_check(args: argparse.Namespace) -> int:
    _require(args.trials >= 1, "--trials must be at least 1")
    if args.svg_dir:
        _require(args.svg_dir.suffix.lower() != ".svg", "--svg-dir is a folder (one chart per check)")
        _require(len(args.overlap) <= len(SERIES), f"a chart can show at most {len(SERIES)} overlaps")
        args.svg_dir.mkdir(parents=True, exist_ok=True)  # fail on a bad path before the sweep
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
    # hash the inputs when they are read, not after the sweep, so the report names the bytes that were scored
    inputs = {name: {"path": str(path), "sha256": file_sha256(path)}
              for name, path in (("labels", args.labels), ("preds", args.preds), ("checks", args.checks))}
    labels, preds, checks = load_boxes(args.labels), load_boxes(args.preds), load_checks(args.checks)
    budgets = _run_checks(checks, labels, preds, error=args.error, rates=args.rates,
                          overlaps=args.overlap, trials=args.trials, seed=args.seed)
    if args.json:
        run = {"command": "check", "seed": args.seed, "trials": args.trials, "error": args.error,
               "rates": args.rates, "overlaps": args.overlap}
        _write_json(args.json, report_dict(budgets, args.overlap, run, inputs))
    if args.svg_dir:
        for budget in budgets:
            path = args.svg_dir / f"{budget.check.name}.svg"
            title = budget.check.requirement()
            subtitle = f"{budget.check.name} | {budget.error} errors | mean of {args.trials} seeded trials"
            path.write_text(budget_svg(budget, args.overlap, title=title, subtitle=subtitle), encoding="utf-8")
            print(f"wrote {path}")
    return 0


def cmd_need(args: argparse.Namespace) -> int:
    _require(0 < args.confidence < 1, "--confidence must be strictly between 0 and 1")
    _require(args.objects_per_frame is None or args.objects_per_frame > 0, "--objects-per-frame must be positive")
    need = miss_budget(args.metric, args.measured, args.min, args.overlap)
    verdict = "PASS" if args.measured >= args.min else "FAIL"
    print(f"{args.metric} {args.measured:.3f} against a pass bar of {args.min:.3f}: {verdict}")
    if need is None:
        o = WORST_CASE_OVERLAP[args.metric] if args.overlap is None else args.overlap
        where = ("at random" if o == 0 else "on objects the model also missed" if o == 1
                 else f"with overlap {o:g}")
        print(f"  Missing labels {where} cannot flip this verdict (in expectation)."
              if args.min > 0 else "  A check with a bar of 0 always passes.")
        return 0
    for paragraph in explain(need, args.confidence, args.objects_per_frame):
        say(paragraph, "  ")
    if args.overlap is None:  # show how much the budget relaxes when only half the misses are the bad kind
        half = miss_budget(args.metric, args.measured, args.min, 0.5)
        if half is not None and half.audit_objects(args.confidence) is not None:
            say(f"With --overlap 0.5 (half of the misses placed on model misses, the rest at random): budget "
                f"{pct(half.miss_budget)}, audit {half.audit_objects(args.confidence)} objects.", "  ")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    _require(0 < args.budget < 1, "--budget must be strictly between 0 and 1, e.g. 0.03 for 3%")
    _require(0 < args.confidence < 1, "--confidence must be strictly between 0 and 1")
    _require(args.objects_per_frame is None or args.objects_per_frame > 0, "--objects-per-frame must be positive")
    n = zero_failure_sample_size(args.budget, args.confidence)
    say(f"To show that label misses in a slice are at most {100 * args.budget:g}% with "
        f"{100 * args.confidence:g}% confidence: blindly re-label randomly chosen whole frames "
        f"(without the existing labels in view) until {n} objects in the slice are covered, "
        f"and find zero misses.")
    if args.confidence == 0.95:
        print(f"Cross-check: the rule of three gives about 3 / {args.budget:g} = {3 / args.budget:.0f}.")
    if args.objects_per_frame:
        print(f"At {args.objects_per_frame:g} objects in the slice per frame, that is about "
              f"{math.ceil(n / args.objects_per_frame - 1e-9)} frames.")
    say("This assumes audited objects are independent. Objects in nearby frames are not, "
        "so in real data sample whole sequences and audit more.")
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    _require(0 < args.confidence < 1, "--confidence must be strictly between 0 and 1")
    plan = ReviewPlan(true_recall=args.true_recall, auto_recall=args.auto_recall, shared=args.shared,
                      catch=args.catch, minimum=args.min, hard_ratio=args.hard_ratio)
    print("A planning model: every input is an assumption. Measure with `audit`.")
    for line in describe_review(plan, args.confidence):
        say(line, "- ")
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    labels, preds, audit = load_boxes(args.labels), load_boxes(args.preds), load_boxes(args.audit)
    for check in load_checks(args.checks):
        print(format_audit(audit_check(check, labels, preds, audit)))
        print()
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    _require(args.trials >= 1, "--trials must be at least 1")
    _require(args.svg is None or args.svg.suffix.lower() == ".svg", "--svg must be a file name ending in .svg")
    for path in (args.svg, args.json):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
    print(BANNER)
    print()
    config = SceneConfig()
    labels, preds = make_scenes(args.seed, config)
    checks = [check_from_dict(c) for c in DEMO_CHECKS["checks"]]
    overlaps = parse_overlaps(DEFAULT_OVERLAPS)
    rates = parse_rates(DEFAULT_RATES)
    budgets = _run_checks(checks, labels, preds, error="drop", rates=rates, overlaps=overlaps,
                          trials=args.trials, seed=args.seed)
    recall_budget, precision_budget = budgets
    m = recall_budget.formula_flip()
    if m is not None:
        precision_flip = precision_budget.flip_rate(0.0)
        say(f"Reading: on complete labels the far-lane recall is {recall_budget.clean_value:.3f}, under the "
            f"{recall_budget.check.minimum:.2f} bar, so the recall check should FAIL.")
        say("Random label misses leave recall where it is but pull precision down"
            + (f"; from {100 * precision_flip:.1f}% the precision check fails too. That FAIL is also wrong,"
               " but it is visible." if precision_flip is not None else "."), "- ")
        say(f"Misses on objects the model also missed push recall over the bar from {pct(m)} "
            f"(closed form; the first swept step past it is {100 * recall_budget.flip_rate(1.0):.1f}%), "
            "and precision does not move, so nothing looks wrong.", "- ")
        print()
        print("Checking the labels: suppose the labels really are missing 4% of these far vehicles, all of")
        print("them objects the model also missed. The recall check now passes on those labels. A blind")
        print("re-label of a quarter of the frames shows why that PASS can't be trusted:")
        print()
        noisy = with_label_misses(labels, preds, 0.04, 1.0, args.seed, recall_budget.check.slice)
        print(format_audit(audit_check(recall_budget.check, noisy, preds, blind_audit(labels, 0.25, args.seed))))
        print()
    print("From numbers a model owner already has: recall measured at 0.94 against a 0.93 bar.")
    argv = ["need", "--metric", "recall", "--measured", "0.94", "--min", "0.93",
            "--objects-per-frame", f"{recall_budget.objects_per_frame:g}"]
    print("$ python3 -m labelbudget " + " ".join(argv))
    cmd_need(build_parser().parse_args(argv))
    if args.svg:
        args.svg.write_text(budget_svg(budgets, overlaps, title=HEADLINE,
                                       subtitle=SUBTITLE + f" | mean of {args.trials} seeded trials"),
                            encoding="utf-8")
        print(f"wrote {args.svg}")
    if args.json:
        run = {"command": "demo", "seed": args.seed, "trials": args.trials, "error": "drop",
               "rates": rates, "overlaps": overlaps}
        inputs = {"synthetic": True, "seed": args.seed, "frames": config.frames}
        _write_json(args.json, report_dict(budgets, overlaps, run, inputs))
    return 0


def cmd_ngsim(args: argparse.Namespace) -> int:
    source = {}
    for item in args.source:
        key, sep, value = item.partition("=")
        _require(bool(sep) and bool(key.strip()) and bool(value.strip()), f"--source takes KEY=VALUE, got {item!r}")
        source[key.strip()] = value.strip()
    _require(args.out.name.endswith((".json", ".json.gz")), "--out must end in .json or .json.gz")
    log = build_log(read_rows(args.csv), args.name, source, road_lanes=args.road_lanes,
                    through_lanes=args.through_lanes)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    dump_log(log, args.out)
    info = log.source
    print(f"wrote {args.out}: {len(log.tracks)} vehicles from {info['rows']} rows "
          f"({info['tracks_dropped_short']} tracks under a second dropped), "
          f"{len(log.lanes)} lanes ({log.through_lanes} run through)")
    say(f"Accelerations over 3 m/s^2, by second differences of position: {info['raw_accel_over_3']} of the "
        f"samples as recorded, {info['smoothed_accel_over_3']} after smoothing.")
    return 0


def replay_subtitle(data: Dict) -> str:
    """The line under the replay chart's title: what is real, what is modelled, and how many runs."""
    return (f"Recorded traffic (log {data['log']['name']}), modelled planner and checks | "
            f"mean of {data['settings']['trials']} runs of the whole suite at each rate")


def cmd_replay(args: argparse.Namespace) -> int:
    _require(args.trials >= 1, "--trials must be at least 1")
    _require(math.isfinite(args.seconds) and args.seconds > 0, "--seconds must be positive and finite")
    _require(math.isfinite(args.lane_change_seconds) and args.lane_change_seconds > 0,
             "--lane-change-seconds must be positive and finite")
    _require(0 < args.hazard_seconds < args.seconds, "--hazard-seconds must be positive and shorter than --seconds")
    if args.log is None:
        args.log = DEFAULT_LOG
        _require(args.log.is_file(), f"no traffic log at {args.log}: the recording ships with the repository, not "
                                     "with an installed package. Run from a checkout, or pass --log")
    _require(args.log.is_file(), f"no traffic log at {args.log}")
    _require(args.svg is None or args.svg.suffix.lower() == ".svg", "--svg must be a file name ending in .svg")
    for path in (args.svg, args.json):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)  # fail on a bad path before the sweep
    sha = file_sha256(args.log)
    log = load_log(args.log)
    frames = int(round(args.seconds / log.dt))
    hazard = HazardConfig(seconds_ahead=args.hazard_seconds, change_seconds=args.lane_change_seconds)
    built = build_replay(log, SuiteConfig(frames=frames), hazard)
    # Otherwise the report would be a table of zeros that looks like a result.
    _require(bool(built.suite.cases), f"no usable {args.seconds:g} s scenario in {args.log}: try a shorter --seconds")
    _require(bool(built.hazards.cases), f"no {args.seconds:g} s scenario in {args.log} has its ego in a through lane, "
                                        "so the hazard check has nothing to run")
    data = replay_report(built, args.rates, args.trials, args.seed)
    print(format_replay(data))
    if args.svg:
        args.svg.write_text(replay_svg(data, subtitle=replay_subtitle(data)), encoding="utf-8")
        print(f"wrote {args.svg}")
    if args.json:
        # The bundled log is named by its place in the repository, so a shared report carries no home folder.
        shown = "logs/us101.json.gz" if args.log == DEFAULT_LOG else str(args.log)
        data["inputs"] = {"log": {"path": shown, "sha256": sha}}
        _write_json(args.json, data)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (RecordError, ValueError, OSError, OverflowError) as exc:   # OverflowError: e.g. --seconds 1e308
        print(f"labelbudget: error: {exc}", file=sys.stderr)
        return 2
