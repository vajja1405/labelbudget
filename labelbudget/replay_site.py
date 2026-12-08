"""Build docs/replay-data.js: everything the page's log-replay section shows.

    python3 -m labelbudget.replay_site docs/replay-data.js

The file holds the report of the `replay` command, where the labels that decide each check sit
around the ego, and a few whole scenarios. The page re-runs both checks on those scenarios in
the browser when a label is removed, with docs/sim.js, a port of sim.py and hazard.py.

tests/test_replay_site.py rebuilds the file and fails if the committed one differs, and runs
docs/sim.js under node against this package, so the page cannot drift from the tool.
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict, replace
from pathlib import Path
from typing import Dict, List, Sequence

from . import __version__
from .hazard import HAZARD
from .misses import miss_sweep
from .replay import Replay, build, report
from .suite import Case, first_violation
from .tracks import Log, Track, load_log

DEFAULT_LOG = Path(__file__).resolve().parent.parent / "logs" / "us101.json.gz"

# The examples the viewer offers: (title, scenario, the check it opens on). What each one shows is
# pinned by tests/test_replay_site.py, so a change to the log or the checks cannot quietly break the page.
EXAMPLES = (
    ("A car cuts in close ahead", "us101:1394@3808", "following"),
    ("A neighbour drifts across", "us101:1779@5308", "following"),
    ("A truck moves over", "us101:1780@5408", "following"),
    ("Boxed in", "us101:1394@3808", "hazard"),
    ("Wait for the gap", "us101:1416@4008", "hazard"),
    ("A car close behind", "us101:1260@3608", "hazard"),
)
ROLES = ("alongside", "behind", "ahead")   # where a vehicle is in the lane the planner looks at
KEPT_RATE = 0.05   # the share of missing labels the page's takeaway quotes


def _steps(values: Sequence[float]) -> List[int]:
    """Positions in whole centimetres: the first one, then the step from each to the next."""
    cm = [int(round(v * 100)) for v in values]
    if any(c / 100 != v for c, v in zip(cm, values)):
        raise ValueError("positions must have at most two decimals, as in a log written by dump_log")
    return cm[:1] + [b - a for a, b in zip(cm, cm[1:])]


def _track(track: Track, start: int, end: int) -> Dict:
    """One vehicle for the viewer: its samples in frames [start, end), and one more at each end if
    the track runs on, so the page gets the same speeds inside the scenario as this package."""
    lo, hi = max(start - 1, track.start), min(end + 1, track.end)
    a, b = lo - track.start, hi - track.start
    return {"id": track.id, "cls": track.cls, "length": track.length, "width": track.width, "first": lo,
            "x": _steps(track.xs[a:b]), "y": _steps(track.ys[a:b])}


def _scenario(log: Log, case: Case) -> Dict:
    scenario, tracks = case.scenario, log.by_id()
    return {"id": scenario.id, "start": scenario.start, "frames": scenario.frames,
            "ego": _track(tracks[scenario.ego.id], scenario.start, scenario.end),
            "agents": [_track(tracks[agent.id], scenario.start, scenario.end) for agent in scenario.agents]}


def _decisive_following(replay: Replay) -> List[List[float]]:
    """For each decisive label of the following check: where that vehicle was when the check broke,
    seen from the simulated ego, centre to centre: [metres ahead, metres to the right].
    (If it was not the vehicle ahead at that step, the nearest step at which it was.)"""
    check = replay.suite.config.check
    out = []
    for case in replay.suite.failures:
        scenario, run = case.scenario, case.run
        broke = min(first_violation(run, check)[0], len(run.xs) - 1)
        for vehicle in case.decisive:
            agent = next(a for a in case.path if a.id == vehicle)
            step = min((i for i, lead in enumerate(run.leads) if lead == vehicle), key=lambda i: (abs(i - broke), i))
            frame = scenario.start + step
            out.append([round(agent.x(frame) - run.xs[step], 1), round(agent.y(frame) - scenario.ego.y(frame), 2)])
    return out


def _decisive_hazard(replay: Replay) -> List[List[float]]:
    """For each decisive vehicle label of the hazard check: where that vehicle was at the moment the
    planner changes lanes without the label, seen from the logged ego, centre to centre:
    [metres ahead, metres to the right, index into ROLES]."""
    out = []
    for case in replay.hazards.failures:
        for vehicle in case.decisive():
            outcome = case.decide(frozenset([vehicle]))
            ahead, right = case.offset(vehicle, outcome.step)
            out.append([round(ahead, 1), round(right, 2), ROLES.index(case.role(vehicle, outcome.step, outcome.lane))])
    return out


def hazard_label_kept(replay: Replay, data: Dict, rate: float = KEPT_RATE) -> Dict:
    """The hazard check's hidden shares when the hazard's own label never goes missing.

    The report's sweep can drop the hazard's label like any other, and without it every run passes.
    This is the same sweep, with that label kept whenever it would have gone missing.
    """
    settings = data["settings"]
    subjects = [replace(s, relevant=s.relevant - {HAZARD}) for s in replay.hazards.subjects()]
    fail = data["hazard"]["fail"]
    rows = miss_sweep(subjects, [rate], settings["trials"], settings["seed"])
    return {"rate": rate, **{row.placement: row.hidden / fail if fail else 0.0 for row in rows}}


def site_data(replay: Replay, data: Dict) -> Dict:
    """The page's data. `data` is `report(replay)`, passed in because it takes a while to build."""
    suite, hazards = replay.suite, replay.hazards
    cases = {case.scenario.id: case for case in suite.cases}
    check = suite.config.check
    wanted = list(dict.fromkeys(scenario for _, scenario, _ in EXAMPLES))   # each once, in order of first use
    return {
        "version": __version__,
        "report": data,
        "dt": replay.log.dt,
        "lanes": list(suite.lanes),
        "through": suite.through,
        "planner": asdict(suite.config.planner),
        "check": {"min_ttc": check.min_ttc, "max_brake": check.max_brake, "margin": check.margin},
        "hazard": asdict(hazards.config),
        "hazard_label_kept": hazard_label_kept(replay, data),
        "decisive": {"following": _decisive_following(replay), "hazard": _decisive_hazard(replay),
                     "roles": list(ROLES)},
        "examples": [{"title": title, "scenario": scenario, "check": name} for title, scenario, name in EXAMPLES],
        "scenarios": [_scenario(replay.log, cases[scenario]) for scenario in wanted],
    }


def render(data: Dict) -> str:
    """One key per line, and one scenario per line, so a change shows up as a small diff."""
    def dump(value) -> str:
        return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)

    source = data["report"]["log"]["source"]
    lines = ["// Generated by `python3 -m labelbudget.replay_site docs/replay-data.js`. Do not edit by hand.",
             f"// The vehicle positions under \"scenarios\" are adapted from: {source.get('dataset', 'the log')},",
             f"// {source.get('publisher', '')}, licensed {source.get('licence', '')}. See logs/README.md.",
             "window.LB_REPLAY = {"]
    keys = sorted(data)
    for i, key in enumerate(keys):
        if key == "scenarios":
            value = "[\n" + ",\n".join(dump(scenario) for scenario in data[key]) + "\n]"
        else:
            value = dump(data[key])
        lines.append(f"{json.dumps(key)}:{value}" + ("," if i < len(keys) - 1 else ""))
    lines.append("};")
    return "\n".join(lines) + "\n"


def main(argv: List[str]) -> int:
    if len(argv) not in (1, 2):
        print("usage: python3 -m labelbudget.replay_site OUT.js [LOG.json.gz]", file=sys.stderr)
        return 2
    replay = build(load_log(Path(argv[1]) if len(argv) == 2 else DEFAULT_LOG))
    Path(argv[0]).write_text(render(site_data(replay, report(replay))), encoding="utf-8")
    print(f"wrote {argv[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
