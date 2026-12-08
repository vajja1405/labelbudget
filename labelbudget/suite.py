"""A scenario suite cut from a traffic log, and what missing labels do to its verdicts.

The log is cut into windows of equal length, and every car or truck that is tracked through a
whole window and keeps its lane is the ego of one scenario. `sim.py` drives the planner through
each scenario on the complete labels. A scenario is used if that run starts in a settled state
and does not end in a replay artefact; its verdict on complete labels is the truth here.

Then labels are taken away and the same scenarios are run again. The planner and the checks see
only the labels that are left, so a vehicle without a label does not exist for either of them.

Three facts keep this exact and fast:

  - only a vehicle that comes into the ego's path at some frame can affect a run, and whether it
    does depends on the logged positions across the road alone, never on what the planner did;
  - a run depends on few labels: the vehicles that were the one ahead at some step, and the one
    it touched, if any. Taking away any other label leaves the run exactly as it was
    (`misses.py` uses this to re-run the suite with labels missing);
  - so a label is *decisive* for a failing scenario if the run without it passes, and finding the
    decisive labels takes one extra run per vehicle that was ever the one ahead.
"""
from __future__ import annotations

import operator
from dataclasses import dataclass
from typing import Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple

from .misses import Reruns, Result, Subject
from .sim import FAIL, IDM, INVALID, PASS, Run, SimCheck, against, simulate
from .tracks import Log, Scenario, Track

LANE_CHANGE, EDGES_IN, OTHER = "changes into the ego's lane", "edges into the ego's path", "other"


@dataclass(frozen=True)
class SuiteConfig:
    frames: int = 100                 # scenario length in frames (10 s at 10 Hz)
    reach: float = 120.0              # a scenario holds every vehicle that comes this close to the ego, m
    planner: IDM = IDM()
    check: SimCheck = SimCheck()
    ego_classes: Tuple[str, ...] = ("car", "truck")

    def __post_init__(self) -> None:
        if isinstance(self.frames, bool) or not isinstance(self.frames, int) or self.frames < 2:
            raise ValueError(f"frames must be a whole number of at least 2, got {self.frames!r}")
        if not self.reach > 0:
            raise ValueError(f"reach must be positive, got {self.reach!r}")


def lane_index(lanes: Sequence[float], y: float) -> int:
    """The lane whose centre is nearest to y."""
    return min(range(len(lanes)), key=lambda i: (abs(lanes[i] - y), i))


def changes_lane(track: Track, lanes: Sequence[float]) -> bool:
    """True if the vehicle is nearest to more than one lane centre over the track."""
    if not lanes:
        return False
    first = lane_index(lanes, track.ys[0])
    return any(lane_index(lanes, y) != first for y in track.ys)


def windows(log: Log, frames: int) -> List[int]:
    """First frames of the windows: back to back from the start of the log, whole windows only."""
    return list(range(log.first_frame, log.last_frame - frames + 1, frames))


def mine(log: Log, config: SuiteConfig = SuiteConfig()) -> Tuple[List[Scenario], int]:
    """Every candidate scenario in the log, and how many windows were skipped because the ego changed lanes.

    Gives the same scenarios as `tracks.cut_scenario`, but clips each track once per window.
    """
    scenarios: List[Scenario] = []
    lane_changes = 0
    for start in windows(log, config.frames):
        end = start + config.frames
        parts = [part for part in (track.clipped(start, end) for track in log.tracks) if part is not None]
        parts.sort(key=lambda part: part.id)
        for ego in parts:
            if len(ego.xs) != config.frames or ego.cls not in config.ego_classes:
                continue
            if changes_lane(ego, log.lanes):
                lane_changes += 1
                continue
            agents = []
            for part in parts:
                if part is ego:
                    continue
                a, b = part.start - start, part.end - start
                if min(map(abs, map(operator.sub, part.xs, ego.xs[a:b]))) <= config.reach:
                    agents.append(part)
            scenarios.append(Scenario(f"{log.name}:{ego.id}@{start}", log.dt, start, config.frames, ego, tuple(agents)))
    return scenarios, lane_changes


def in_path(scenario: Scenario, margin: float) -> Tuple[Track, ...]:
    """The agents that come into the ego's path at some frame. No other label can change a run."""
    ego, out = scenario.ego, []
    for agent in scenario.agents:
        a, b = agent.start - scenario.start, agent.end - scenario.start
        if min(map(abs, map(operator.sub, agent.ys, ego.ys[a:b]))) < (agent.width + ego.width) / 2.0 + margin:
            out.append(agent)
    return tuple(out)


def first_violation(run: Run, check: SimCheck) -> Optional[Tuple[int, str]]:
    """(step, vehicle ahead at that step) of what failed the run, or None if it did not fail."""
    reason = run.reason(check)
    if reason == "collision":
        return len(run.xs), run.contact.agent
    if reason == "time to collision":
        # the first step under the bar; the lowest time to collision can come later, from another vehicle
        step = next(i for i, ttc in enumerate(run.ttcs) if ttc < check.min_ttc)
        return step, run.leads[step]
    if reason == "hard braking":
        step = next(i for i, a in enumerate(run.accels) if -a > check.max_brake)
        return step, run.leads[step]
    return None


@dataclass(frozen=True)
class Case:
    """One scenario of the suite and its result on complete labels."""

    scenario: Scenario
    path: Tuple[Track, ...]      # the agents that come into the ego's path
    run: Run
    verdict: str                 # PASS or FAIL
    reason: str
    decisive: Tuple[str, ...]    # for a FAIL: the labels whose removal alone turns it into a PASS

    def without(self, dropped: Iterable[str], config: SuiteConfig) -> Run:
        """The run when the labels of `dropped` are missing."""
        gone = set(dropped)
        return simulate(self.scenario, config.planner, config.check, [a for a in self.path if a.id not in gone])

    def subject(self, config: SuiteConfig, changers: FrozenSet[str]) -> Subject:
        """This scenario, ready to be run with labels missing (see misses.py). `changers` are the
        vehicles that change lanes during the scenario."""
        def evaluate(gone: FrozenSet[str]) -> Result:
            run = self.without(gone, config) if gone else self.run
            used = set(run.lead_ids())
            if run.contact is not None:
                used.add(run.contact.agent)
            # A PASS is hollow if the ego drove into a vehicle ahead of it whose label is missing. Each
            # missing vehicle is held up on its own, so an earlier touch from the side cannot mask it.
            hits = (against(self.scenario, run, [a]) for a in self.path if a.id in gone)
            hollow = any(hit is not None and hit.kind == "front" for hit in hits)
            return run.verdict(config.check), frozenset(used), hollow

        agents = self.scenario.agents
        return Subject(self.scenario.id, tuple(a.id for a in agents), changers & {a.id for a in agents},
                       frozenset(a.id for a in self.path), self.verdict, evaluate)

    def cause(self, config: SuiteConfig, lanes: Sequence[float]) -> str:
        """For a FAIL: how the vehicle that set it off came to be ahead of the ego."""
        found = first_violation(self.run, config.check)
        if found is None or found[1] is None or not lanes:
            return OTHER
        agent = next(a for a in self.path if a.id == found[1])
        ego_lane = lane_index(lanes, self.scenario.ego.ys[0])
        before, after = lane_index(lanes, agent.ys[0]), lane_index(lanes, agent.ys[-1])
        if before != ego_lane and after == ego_lane:
            return LANE_CHANGE
        if before != ego_lane and after == before:
            return EDGES_IN
        return OTHER


@dataclass(frozen=True)
class Suite:
    log_name: str
    config: SuiteConfig
    lanes: Tuple[float, ...]
    through: int                 # how many of the lanes, from the left, run through
    candidates: int              # scenarios mined
    ego_lane_changes: int        # windows skipped because the ego changed lanes
    unsettled: int               # candidates that start in a state that already breaks the check
    artefacts: int               # candidates whose run on complete labels ends in a replay artefact
    cases: Tuple[Case, ...]      # the scenarios used: PASS or FAIL on complete labels
    lane_changers: Dict[int, FrozenSet[str]]   # per window (its first frame): the vehicles that change lanes in it

    @property
    def failures(self) -> Tuple[Case, ...]:
        return tuple(c for c in self.cases if c.verdict == FAIL)

    @property
    def labels(self) -> int:
        """Agent labels in the suite: one per vehicle per scenario it appears in."""
        return sum(len(c.scenario.agents) for c in self.cases)

    @property
    def path_labels(self) -> int:
        return sum(len(c.path) for c in self.cases)

    @property
    def decisive_labels(self) -> int:
        return sum(len(c.decisive) for c in self.cases)

    def changers(self, scenario: Scenario) -> FrozenSet[str]:
        return self.lane_changers.get(scenario.start, frozenset())

    def subjects(self) -> List[Subject]:
        return [case.subject(self.config, self.changers(case.scenario)) for case in self.cases]

    def causes(self) -> Dict[str, int]:
        counts = {LANE_CHANGE: 0, EDGES_IN: 0, OTHER: 0}
        for case in self.failures:
            counts[case.cause(self.config, self.lanes)] += 1
        return counts


def build_suite(log: Log, config: SuiteConfig = SuiteConfig()) -> Suite:
    scenarios, lane_changes = mine(log, config)
    cases: List[Case] = []
    unsettled = artefacts = 0
    for scenario in scenarios:
        path = in_path(scenario, config.check.margin)
        run = simulate(scenario, config.planner, config.check, path)
        if not run.settled_start(config.check):
            unsettled += 1
            continue
        verdict = run.verdict(config.check)
        if verdict == INVALID:
            artefacts += 1
            continue
        case = Case(scenario, path, run, verdict, run.reason(config.check), ())
        if verdict == FAIL:
            decisive = tuple(lead for lead in run.lead_ids()
                             if case.without([lead], config).verdict(config.check) == PASS)
            case = Case(scenario, path, run, verdict, case.reason, decisive)
        cases.append(case)
    # A vehicle's track inside a window is the same in every scenario of that window, so whether it
    # changes lanes there is worked out once.
    flags: Dict[int, Dict[str, bool]] = {}
    for case in cases:
        window = flags.setdefault(case.scenario.start, {})
        for agent in case.scenario.agents:
            if agent.id not in window:
                window[agent.id] = changes_lane(agent, log.lanes)
    changers = {start: frozenset(v for v, moved in window.items() if moved) for start, window in flags.items()}
    return Suite(log.name, config, tuple(log.lanes), log.through_lanes, len(scenarios), lane_changes, unsettled,
                 artefacts, tuple(cases), changers)


# ---------------------------------------------------------------------------------------------
# One label missing at a time
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class OneMissing:
    """What happens over the passing scenarios when the label of one vehicle ahead is removed."""

    labels: int             # labels tried: every vehicle that was the one ahead at some step
    drove_through: int      # the run still passes, and the ego drives through the unlabelled vehicle
    new_failures: int       # the run fails: a failure the missing label created
    new_artefacts: int      # the run ends in a replay artefact


def one_missing(suite: Suite) -> OneMissing:
    labels = through = failures = artefacts = 0
    for case in suite.cases:
        if case.verdict != PASS:
            continue
        reruns = Reruns(case.subject(suite.config, suite.changers(case.scenario)))
        for lead in case.run.lead_ids():
            labels += 1
            verdict, hollow = reruns.outcome(frozenset([lead]))
            through += verdict == PASS and hollow
            failures += verdict == FAIL
            artefacts += verdict == INVALID
    return OneMissing(labels, through, failures, artefacts)
