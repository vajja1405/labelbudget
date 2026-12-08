"""The log-replay report: two checks on scenarios cut from one traffic log, with the labels
complete and with labels missing.

    python3 -m labelbudget replay --log logs/us101.json.gz

The trajectories are real. The planner, the checks, the planted hazard and the planted label
misses are models, so nothing here is a result about a real driving system.
"""
from __future__ import annotations

import statistics
import textwrap
from collections import Counter
from dataclasses import asdict, dataclass
from typing import Dict, List, Sequence

from .hazard import HazardConfig, HazardSuite, build_hazard_suite
from .misses import LANE_CHANGERS, RANDOM, MissRow, miss_sweep
from .scope import AHEAD, BESIDE, EITHER, scope_table
from .sim import FAIL, PASS
from .suite import Suite, SuiteConfig, build_suite, first_violation, one_missing
from .tracks import Log

REPORT_SCHEMA = 1
BANNER = ("REAL TRAJECTORIES, MODELLED TEST: the vehicle tracks are recorded traffic. The planner, the "
          "checks, the planted hazard and the missing labels are models. Not a result about a real driving system.")
RATES = (0.005, 0.01, 0.02, 0.05, 0.10, 0.20)
TRIALS = 100
SEED = 7
SCOPE_REACH = (10.0, 20.0, 30.0, 50.0)
PLACEMENT_NAMES = {RANDOM: "at random", LANE_CHANGERS: "lane changers first"}


@dataclass(frozen=True)
class Replay:
    log: Log
    suite: Suite
    hazards: HazardSuite


def build(log: Log, config: SuiteConfig = SuiteConfig(), hazard: HazardConfig = HazardConfig()) -> Replay:
    suite = build_suite(log, config)
    return Replay(log, suite, build_hazard_suite(suite, hazard))


def _rows(rows: Sequence[MissRow], truth: int) -> List[Dict]:
    out = []
    for row in rows:
        entry = asdict(row)
        entry.update(reported=row.reported, hidden_share=row.hidden / truth if truth else 0.0)
        out.append({key: (round(value, 6) if isinstance(value, float) else value) for key, value in entry.items()})
    return out


def _following(replay: Replay, rates: Sequence[float], trials: int, seed: int) -> Dict:
    suite, config = replay.suite, replay.suite.config
    failures = suite.failures
    # How far the simulated ego is from where the real driver was when the run fails: the further,
    # the less the logged traffic around it still makes sense (the weakness of non-reactive replay).
    drift = []
    for case in failures:
        step = min(first_violation(case.run, config.check)[0], len(case.run.xs) - 1)
        drift.append(abs(case.run.xs[step] - case.scenario.ego.x(case.scenario.start + step)))
    alone = one_missing(suite)
    return {
        "check": {"min_ttc_s": config.check.min_ttc, "max_brake_ms2": config.check.max_brake,
                  "path_margin_m": config.check.margin},
        "pass": sum(1 for c in suite.cases if c.verdict == PASS),
        "fail": len(failures),
        "reasons": dict(sorted(Counter(c.reason for c in failures).items())),
        "causes": suite.causes(),
        "decisive_labels": suite.decisive_labels,
        "decisive_per_failure": dict(sorted(Counter(len(c.decisive) for c in failures).items())),
        "failures_one_label_from_passing": sum(1 for c in failures if c.decisive),
        "ego_drift_at_failure": {"median_m": round(statistics.median(drift), 1) if drift else None,
                                 "within_5_m": sum(1 for d in drift if d <= 5.0)},
        "one_label_removed_from_passes": asdict(alone),
        "misses": _rows(miss_sweep(suite.subjects(), rates, trials, seed), len(failures)),
    }


def _hazard(replay: Replay, rates: Sequence[float], trials: int, seed: int) -> Dict:
    hazards = replay.hazards
    failures = hazards.failures
    passes = [c.truth for c in hazards.cases if c.truth.verdict == PASS]
    braking = sorted(a.braking for a in passes)
    roles: Counter = Counter()
    per_failure: Counter = Counter()
    for case in failures:
        decisive = case.decisive()
        per_failure[len(decisive)] += 1
        for vehicle in decisive:
            outcome = case.decide(frozenset([vehicle]))
            roles[case.role(vehicle, outcome.step, outcome.lane)] += 1
    quantile = lambda q: round(braking[min(len(braking) - 1, int(q * len(braking)))], 2) if braking else None  # noqa: E731
    return {
        "hazard": asdict(hazards.config),
        "not_in_a_through_lane": hazards.not_through,
        "pass": len(passes),
        "fail": len(failures),
        "changes_at_once": sum(1 for a in passes if a.step == 0),
        "braking_asked_ms2": {"median": quantile(0.5), "p90": quantile(0.9), "max": braking[-1] if braking else None},
        "decisive_vehicle_labels": sum(roles.values()),
        "decisive_by_place": {key: roles.get(key, 0) for key in ("alongside", "behind", "ahead")},
        "decisive_per_failure": dict(sorted(per_failure.items())),
        "failures_one_label_from_passing": sum(n for k, n in per_failure.items() if k > 0),
        "misses": _rows(miss_sweep(hazards.subjects(), rates, trials, seed), len(failures)),
    }


def report(replay: Replay, rates: Sequence[float] = RATES, trials: int = TRIALS, seed: int = SEED) -> Dict:
    """Everything the `replay` command prints, as plain data."""
    log, suite = replay.log, replay.suite
    config = suite.config
    planner = asdict(config.planner)
    return {
        "schema_version": REPORT_SCHEMA,
        "banner": BANNER,
        "log": {"name": log.name, "source": dict(log.source), "vehicles": len(log.tracks),
                "seconds": round((log.last_frame - log.first_frame) * log.dt, 3), "hz": round(1.0 / log.dt, 3),
                "lanes": len(log.lanes), "through_lanes": log.through_lanes},
        "settings": {"scenario_frames": config.frames, "scenario_seconds": round(config.frames * log.dt, 3),
                     "reach_m": config.reach, "ego_classes": list(config.ego_classes), "planner": planner,
                     "rates": list(rates), "trials": trials, "seed": seed},
        "scenarios": {"found": suite.candidates, "ego_changes_lane": suite.ego_lane_changes,
                      "start_breaks_check": suite.unsettled, "replay_artefact": suite.artefacts,
                      "used": len(suite.cases), "labels": suite.labels, "labels_in_path": suite.path_labels},
        "following": _following(replay, rates, trials, seed),
        "hazard": _hazard(replay, rates, trials, seed),
        "scope": [{**asdict(row), "share": round(row.share, 6)}
                  for row in scope_table(suite, replay.hazards, SCOPE_REACH)],
    }


# ---------------------------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------------------------

def _pct(share: float, places: int = 1) -> str:
    return f"{100 * share:.{places}f}%"


def _wrap(text: str, indent: str = "") -> List[str]:
    """One paragraph wrapped to 100 columns; continuation lines are indented two more spaces."""
    return textwrap.wrap(text, width=100, initial_indent=indent, subsequent_indent=indent + ("  " if indent else ""))


def _miss_table(rows: Sequence[Dict]) -> List[str]:
    # real - hidden - set aside + created = reported, so every row can be checked by hand
    lines = [f"    {'labels missing':<20} {'rate':>5}  {'hidden':>8}{'':8}  {'set aside':>9}  {'created':>8}  "
             f"{'reported':>9}  {'hollow passes':>13}"]
    for row in rows:
        lines.append(f"    {PLACEMENT_NAMES[row['placement']]:<20} {_pct(row['rate']):>5}  "
                     f"{row['hidden']:8.2f} ({_pct(row['hidden_share']):>5})  {row['lost']:9.2f}  "
                     f"{row['created']:8.2f}  {row['reported']:9.2f}  {row['hollow']:13.2f}")
    return lines


def format_report(data: Dict) -> str:
    log, scenarios, follow, hazard = data["log"], data["scenarios"], data["following"], data["hazard"]
    settings, source = data["settings"], data["log"]["source"]
    lines = _wrap(data["banner"]) + [""]
    lines.append(f"Log {log['name']}: {log['vehicles']:,} vehicles over {log['seconds']:g} s at {log['hz']:g} Hz, "
                 f"{log['lanes']} lanes ({log['through_lanes']} run through)")
    credit = ", ".join(source[key] for key in ("dataset", "publisher", "licence") if source.get(key))
    if credit:
        lines += _wrap(credit, "  ")
    lines.append("")
    lines += _wrap(f"Scenarios: {settings['scenario_seconds']:g} s windows; the ego is every "
                   f"{' or '.join(settings['ego_classes'])} that keeps its lane for the whole window")
    lines += _wrap(f"{scenarios['found']:,} found; {scenarios['start_breaks_check']:,} left out because the start "
                   f"already breaks the check; {scenarios['replay_artefact']:,} left out as replay artefacts", "  ")
    lines += _wrap(f"{scenarios['used']:,} used, holding {scenarios['labels']:,} vehicle labels "
                   f"({scenarios['labels'] / max(1, scenarios['used']):.0f} per scenario)", "  ")

    check = follow["check"]
    reasons = ", ".join(f"{n} {reason}" for reason, n in follow["reasons"].items())
    causes = ", ".join(f"{n} {cause}" for cause, n in follow["causes"].items())
    alone = follow["one_label_removed_from_passes"]
    lines.append("")
    lines += _wrap(f"Following check (closed loop): no collision, time to collision >= {check['min_ttc_s']:g} s, "
                   f"braking <= {check['max_brake_ms2']:g} m/s^2")
    lines += _wrap(f"complete labels: {follow['pass']:,} PASS, {follow['fail']:,} FAIL ({reasons})", "  ")
    lines += _wrap(f"how the vehicle that set off each failure got ahead: {causes}", "  ")
    lines += _wrap(f"{follow['failures_one_label_from_passing']:,} of the {follow['fail']:,} failures pass when one "
                   f"label is removed; {follow['decisive_labels']:,} labels do that "
                   f"({_pct(follow['decisive_labels'] / max(1, scenarios['labels']), 3)} of all labels)", "  ")
    lines += _wrap(f"one label removed from a passing scenario (the {alone['labels']:,} labels of vehicles that "
                   f"were the one ahead at some step): "
                   f"{alone['drove_through']:,} still pass while the ego drives through the unlabelled vehicle, "
                   f"{alone['new_failures']:,} fail, {alone['new_artefacts']:,} end as replay artefacts", "  ")

    planted, place = hazard["hazard"], hazard["decisive_by_place"]
    lines.append("")
    lines += _wrap(f"Hazard check (open loop): a {planted['size']:g} m hazard in the ego's lane, "
                   f"{planted['seconds_ahead']:g} s ahead; leave the lane if a gap is acceptable")
    lines += _wrap(f"a lane change takes {planted['change_seconds']:g} s; a gap is acceptable when nobody is alongside, "
                   f"and "
                   f"neither the ego nor the vehicle that would follow it has to brake harder than "
                   f"{check['max_brake_ms2']:g} m/s^2", "  ")
    lines += _wrap(f"complete labels: {hazard['pass']:,} PASS, {hazard['fail']:,} FAIL (drove over the hazard); "
                   f"{hazard['not_in_a_through_lane']:,} scenarios left out (the ego is not in a through lane)", "  ")
    lines += _wrap(f"{hazard['failures_one_label_from_passing']:,} of the {hazard['fail']:,} failures pass when one "
                   f"vehicle label is removed; {hazard['decisive_vehicle_labels']:,} labels do that: "
                   f"{place['alongside']:,} alongside the ego, {place['behind']:,} behind it, "
                   f"{place['ahead']:,} ahead of it", "  ")
    lines += _wrap("every failure also passes when the hazard's own label is removed", "  ")

    lines.append("")
    runs = "1 run" if settings["trials"] == 1 else f"{settings['trials']} runs"
    lines += _wrap(f"Labels missing ({runs} of the whole suite at each rate; averages per run)")
    lines.append(f"  following check, {follow['fail']:,} real failures")
    lines += _miss_table(follow["misses"])
    lines.append(f"  hazard check, {hazard['fail']:,} real failures")
    lines += _miss_table(hazard["misses"])
    lines += ["  hidden    = real failures that now pass",
              "  set aside = real failures whose run now ends in a replay artefact: neither hidden nor reported",
              "  created   = passing scenarios that now fail",
              "  reported  = failures the suite reports: the real ones it still catches plus the created ones",
              "  hollow    = passes that are not real: the ego drove through an unlabelled vehicle (following), or",
              "              moved into a gap that was not there or over an unlabelled hazard (hazard)"]

    names = {AHEAD: "in its path, up to {d:g} m ahead", BESIDE: "in a next lane, within {d:g} m ahead or behind",
             EITHER: "either of the two, {d:g} m"}
    lines.append("")
    lines += _wrap(f"Where the deciding labels are (regions around the ego; share of the {scenarios['labels']:,} "
                   f"labels)")
    lines.append(f"    {'region':<46} {'labels':>7}   following ({follow['decisive_labels']:,})   "
                 f"hazard ({hazard['decisive_vehicle_labels']:,})")
    for row in data["scope"]:
        lines.append(f"    {names[row['region']].format(d=row['reach']):<46} {_pct(row['share']):>7}   "
                     f"{row['following']:>9,}        {row['hazard']:>7,}")
    return "\n".join(lines)
