"""A second check on the same scenarios: a hazard in the ego's lane.

A pothole-sized hazard is planted in the ego's lane at the spot the logged ego reaches a few
seconds into the scenario. Nothing else changes: every vehicle, the ego included, moves as it
did in the log. The planner has to leave the lane in time, if an acceptable gap opens:

  - at every step until it is too late to get clear of the hazard, it looks at the lane on each
    side of its own;
  - a lane change is acceptable if no vehicle is alongside in that lane, and neither the ego
    (behind the vehicle that would then be ahead of it) nor the vehicle that would then be
    behind the ego would have to brake harder than the comfort bound. The braking is what the
    Intelligent Driver Model asks for. Bounding the braking of the vehicle behind is the safety
    criterion of the MOBIL lane-change model (Kesting, Treiber and Helbing, Transportation
    Research Record 1999, 2007, pp. 86-94), which uses 4 m/s2. Here the bound is the comfort
    bound of the following check, so both checks share one braking limit, and it is applied
    to the ego as well;
  - it takes the first acceptable gap, and the one that asks for less braking if both sides have
    one. If no gap comes, it stays in its lane and drives over the hazard.

The check passes if the ego leaves the lane and fails if it drives over the hazard.

This tests one decision, open loop: the ego follows its logged path until it decides, so no
vehicle has to react to a simulated ego and there are no replay artefacts to set aside. What
the planner sees are the labels: the vehicles in the next lanes, and the hazard itself. A
vehicle without a label leaves a gap that is not there. A hazard without a label leaves nothing
to avoid, and nothing to fail.

So missing labels nearly always turn a FAIL into a PASS here. The other way is possible but
rare: with the nearest vehicle in a lane gone, the planner reads the next one, and if that one
is closing much faster the gap can look worse than it is.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Optional, Sequence, Tuple

from .misses import Result, Subject
from .sim import FAIL, IDM, PASS, SimCheck
from .suite import Suite, lane_index
from .tracks import Scenario, Track

HAZARD = "hazard"                        # the id of the hazard's label in a scenario
DROVE_OVER = "drove over the hazard"
NO_HAZARD = "no hazard labelled"
NOBODY: FrozenSet[str] = frozenset()


@dataclass(frozen=True)
class HazardConfig:
    seconds_ahead: float = 5.0    # the logged ego reaches the hazard this long into the scenario
    size: float = 0.6             # the hazard is a square this wide, m
    change_seconds: float = 4.0   # how long a lane change takes

    def __post_init__(self) -> None:
        for name in ("seconds_ahead", "size", "change_seconds"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a positive number, got {value!r}")


def clear_seconds(config: HazardConfig, ego_width: float, shift: float) -> float:
    """Time into a lane change at which the ego is clear of the hazard.

    The ego moves across by `shift` metres on a smooth half-cosine, so after a share u of the lane
    change it has moved shift * (1 - cos(pi u)) / 2. It is clear once it has moved half its own
    width plus half the hazard's. If the whole lane change moves it less than that, it never is (inf).
    """
    need = (ego_width + config.size) / 2.0
    if need > abs(shift):
        return math.inf
    return config.change_seconds * math.acos(1.0 - 2.0 * need / abs(shift)) / math.pi


def lane_offset(config: HazardConfig, shift: float, seconds: float) -> float:
    """How far across the ego is `seconds` into a lane change of `shift` metres."""
    u = min(1.0, max(0.0, seconds / config.change_seconds))
    return shift * (1.0 - math.cos(math.pi * u)) / 2.0


# (vehicle id, bumper-to-bumper gap to the ego in metres, the vehicle's speed in m/s)
Neighbour = Tuple[str, float, float]


@dataclass(frozen=True)
class Band:
    """The vehicles in one lane at one moment, placed relative to the ego. Geometry only."""

    alongside: Tuple[str, ...]            # overlapping the ego along the road: no room at all
    ahead: Tuple[Neighbour, ...]          # nearest first
    behind: Tuple[Neighbour, ...]         # nearest first


def lane_band(scenario: Scenario, agents: Sequence[Track], step: int, centre: float, margin: float) -> Band:
    """The vehicles whose boxes reach into the lane centred at `centre` at `step`.

    A vehicle is in the lane if, across the road, its box overlaps the box the ego would have
    there (widened by the margin). Equal gaps are ordered by id, so the input order never matters.
    """
    ego, frame = scenario.ego, scenario.start + step
    front, rear = ego.x(frame) + ego.length / 2.0, ego.x(frame) - ego.length / 2.0
    alongside: List[str] = []
    ahead: List[Neighbour] = []
    behind: List[Neighbour] = []
    for agent in agents:
        if not agent.has(frame) or abs(agent.y(frame) - centre) >= (agent.width + ego.width) / 2.0 + margin:
            continue
        gap_ahead = agent.x(frame) - agent.length / 2.0 - front
        gap_behind = rear - (agent.x(frame) + agent.length / 2.0)
        if gap_ahead >= 0.0:
            ahead.append((agent.id, gap_ahead, agent.v(frame)))
        elif gap_behind >= 0.0:
            behind.append((agent.id, gap_behind, agent.v(frame)))
        else:
            alongside.append(agent.id)
    by_gap = lambda neighbour: (neighbour[1], neighbour[0])  # noqa: E731
    return Band(tuple(sorted(alongside)), tuple(sorted(ahead, key=by_gap)), tuple(sorted(behind, key=by_gap)))


@dataclass(frozen=True)
class Gap:
    """One lane at one moment, as the planner sees it through the labels it has."""

    lane: int
    alongside: Tuple[str, ...]       # labelled vehicles next to the ego in that lane
    ahead: Optional[str]             # the vehicle that would be ahead of the ego
    behind: Optional[str]            # the vehicle that would be behind it
    ego_accel: float                 # what the Intelligent Driver Model asks of the ego behind `ahead`
    behind_accel: float              # ... and of `behind`, behind the ego (inf if nobody is behind)

    @property
    def braking(self) -> float:
        """The hardest braking the lane change asks of anyone, m/s^2 (inf if a vehicle is alongside)."""
        if self.alongside:
            return math.inf
        return max(0.0, -self.ego_accel, -self.behind_accel)

    def labels(self) -> Tuple[str, ...]:
        """The labels this reading depends on: take any other label away and it stays the same."""
        if self.alongside:
            return self.alongside
        return tuple(v for v in (self.ahead, self.behind) if v is not None)


def read_gap(band: Band, lane: int, speed: float, planner: IDM, missing: FrozenSet[str] = NOBODY) -> Gap:
    """What the planner reads in a lane when the labels of `missing` are not there."""
    alongside = tuple(v for v in band.alongside if v not in missing)
    ahead = next((n for n in band.ahead if n[0] not in missing), None)
    behind = next((n for n in band.behind if n[0] not in missing), None)
    ego_accel = planner.accel(speed, ahead[1], ahead[2]) if ahead is not None else planner.accel(speed)
    behind_accel = planner.accel(behind[2], behind[1], speed) if behind is not None else math.inf
    return Gap(lane, alongside, ahead[0] if ahead else None, behind[0] if behind else None, ego_accel, behind_accel)


@dataclass(frozen=True)
class Avoidance:
    """What the planner did about the hazard, on the labels it was given."""

    verdict: str                 # PASS (left the lane, or no hazard labelled) or FAIL (drove over it)
    reason: str                  # "", DROVE_OVER or NO_HAZARD
    step: Optional[int]          # the step at which it starts to change lanes
    lane: Optional[int]          # the lane it moves into
    braking: float               # the hardest braking that asks of anyone, m/s^2
    used: FrozenSet[str]         # the labels the outcome depended on


class HazardCase:
    """One scenario with a hazard planted in the ego's lane."""

    def __init__(self, scenario: Scenario, lanes: Sequence[float], through: int, planner: IDM = IDM(),
                 check: SimCheck = SimCheck(), config: HazardConfig = HazardConfig()) -> None:
        self.scenario, self.planner, self.check, self.config = scenario, planner, check, config
        ego = scenario.ego
        if any(agent.id == HAZARD for agent in scenario.agents):
            raise ValueError(f"{scenario.id}: a vehicle is called {HAZARD!r}")
        self.lane = lane_index(lanes, ego.ys[0])
        if self.lane >= through:
            raise ValueError(f"{scenario.id}: the ego is not in a through lane")
        self.hit_step = int(round(config.seconds_ahead / scenario.dt))
        if not 0 < self.hit_step < scenario.frames:
            raise ValueError(f"{scenario.id}: the hazard must be reached inside the scenario")
        frame = scenario.start + self.hit_step
        self.hazard_x = ego.x(frame) + ego.length / 2.0 + config.size / 2.0     # where the logged ego's front is
        self.hazard_y = ego.y(frame)
        # The through lanes on either side, if moving into one takes the ego clear of the hazard at all.
        self.targets = tuple((i, lanes[i]) for i in (self.lane - 1, self.lane + 1)
                             if 0 <= i < through and clear_seconds(config, ego.width, lanes[i] - ego.ys[0]) < math.inf)
        # A lane change can start no later than this and still get clear of the hazard.
        self.last_step = {i: self.hit_step - int(math.ceil(clear_seconds(config, ego.width, centre - ego.ys[0])
                                                             / scenario.dt)) for i, centre in self.targets}
        margin = check.margin
        # Only vehicles that are in a neighbouring lane at some step the planner looks at can matter.
        self.nearby = tuple(
            agent for agent in scenario.agents
            if any(abs(y - centre) < (agent.width + ego.width) / 2.0 + margin
                   for _, centre in self.targets for y in agent.ys))
        self._bands: Dict[Tuple[int, int], Band] = {
            (step, lane): lane_band(scenario, self.nearby, step, centre, margin)
            for lane, centre in self.targets for step in range(0, self.last_step[lane] + 1)}
        self._gaps: Dict[Tuple[int, int, Optional[str], Optional[str]], Gap] = {}
        self._decisive: Optional[Tuple[str, ...]] = None
        self.truth = self.decide()

    def gap(self, step: int, lane: int, missing: FrozenSet[str] = NOBODY) -> Gap:
        """The planner's reading of `lane` at `step` when the labels of `missing` are not there."""
        band = self._bands[(step, lane)]
        if any(v not in missing for v in band.alongside):
            return read_gap(band, lane, 0.0, self.planner, missing)   # a vehicle is alongside: speed plays no part
        ahead = next((n[0] for n in band.ahead if n[0] not in missing), None)
        behind = next((n[0] for n in band.behind if n[0] not in missing), None)
        key = (step, lane, ahead, behind)
        if key not in self._gaps:
            speed = self.scenario.ego.v(self.scenario.start + step)
            self._gaps[key] = read_gap(band, lane, speed, self.planner, missing)
        return self._gaps[key]

    def decide(self, missing: FrozenSet[str] = NOBODY) -> Avoidance:
        """The planner's decision when the labels of `missing` are not there."""
        if HAZARD in missing:
            return Avoidance(PASS, NO_HAZARD, None, None, 0.0, frozenset([HAZARD]))
        used = {HAZARD}
        for step in range(0, max(self.last_step.values(), default=-1) + 1):
            best: Optional[Gap] = None
            for lane, _ in self.targets:
                if step > self.last_step[lane]:
                    continue
                gap = self.gap(step, lane, missing)
                used.update(gap.labels())
                if gap.braking <= self.check.max_brake and (best is None or gap.braking < best.braking):
                    best = gap
            if best is not None:
                return Avoidance(PASS, "", step, best.lane, best.braking, frozenset(used))
        return Avoidance(FAIL, DROVE_OVER, None, None, 0.0, frozenset(used))

    def really(self, outcome: Avoidance) -> Optional[Gap]:
        """The lane change the planner chose, read against every label: what was really there."""
        if outcome.step is None or outcome.lane is None:
            return None
        return self.gap(outcome.step, outcome.lane)

    def hollow(self, outcome: Avoidance) -> bool:
        """True if a PASS is not real: the hazard had no label and the ego drove over it, or the gap the
        planner moved into was not acceptable once every vehicle is counted."""
        if outcome.reason == NO_HAZARD:
            return True
        real = self.really(outcome)
        return real is not None and real.braking > self.check.max_brake

    def decisive(self) -> Tuple[str, ...]:
        """For a FAIL: the vehicle labels whose removal alone lets the planner change lanes.
        (Removing the hazard's own label always turns a FAIL into a PASS.)"""
        if self._decisive is None:
            found = () if self.truth.verdict != FAIL else tuple(sorted(
                (v for v in self.truth.used if v != HAZARD and self.decide(frozenset([v])).verdict == PASS),
                key=lambda v: (len(v), v)))
            self._decisive = found
        return self._decisive

    def role(self, vehicle: str, step: int, lane: int) -> str:
        """Where `vehicle` is in `lane` at `step`: "alongside", "ahead" or "behind" the ego ("" if not there)."""
        band = self._bands[(step, lane)]
        if vehicle in band.alongside:
            return "alongside"
        if any(n[0] == vehicle for n in band.ahead):
            return "ahead"
        return "behind" if any(n[0] == vehicle for n in band.behind) else ""

    def offset(self, vehicle: str, step: int) -> Optional[Tuple[float, float]]:
        """Where a vehicle is at `step` relative to the logged ego, centre to centre:
        (metres ahead, metres to the right). None if it is not tracked at that step."""
        agent = next(a for a in self.nearby if a.id == vehicle)
        frame = self.scenario.start + step
        if not agent.has(frame):
            return None
        ego = self.scenario.ego
        return agent.x(frame) - ego.x(frame), agent.y(frame) - ego.y(frame)

    def subject(self, changers: FrozenSet[str]) -> Subject:
        """This scenario, ready to be run with labels missing (see misses.py). `changers` are the
        vehicles that change lanes during the scenario. The hazard's label comes after the vehicles',
        so the vehicles draw the same numbers as in the following check."""
        def evaluate(gone: FrozenSet[str]) -> Result:
            outcome = self.decide(gone) if gone else self.truth
            return outcome.verdict, outcome.used, self.hollow(outcome)

        agents = self.scenario.agents
        return Subject(self.scenario.id, tuple(a.id for a in agents) + (HAZARD,), changers & {a.id for a in agents},
                       frozenset(a.id for a in self.nearby) | {HAZARD}, self.truth.verdict, evaluate)


@dataclass(frozen=True)
class HazardSuite:
    config: HazardConfig
    lanes: Tuple[float, ...]
    not_through: int                  # scenarios left out: the ego is not in a through lane
    cases: Tuple[HazardCase, ...]
    lane_changers: Dict[int, FrozenSet[str]]   # as in the suite the scenarios came from

    @property
    def failures(self) -> Tuple[HazardCase, ...]:
        return tuple(c for c in self.cases if c.truth.verdict == FAIL)

    @property
    def labels(self) -> int:
        """Labels in the suite: one per vehicle per scenario it appears in, plus one hazard per scenario."""
        return sum(len(c.scenario.agents) + 1 for c in self.cases)

    def subjects(self) -> List[Subject]:
        return [case.subject(self.lane_changers.get(case.scenario.start, frozenset())) for case in self.cases]


def build_hazard_suite(suite: Suite, config: HazardConfig = HazardConfig()) -> HazardSuite:
    """Plant a hazard in every scenario of `suite` whose ego is in a through lane."""
    if not suite.lanes:
        raise ValueError("the hazard check needs lane centres, and this log has none")
    cases: List[HazardCase] = []
    not_through = 0
    for case in suite.cases:
        if lane_index(suite.lanes, case.scenario.ego.ys[0]) >= suite.through:
            not_through += 1
            continue
        cases.append(HazardCase(case.scenario, suite.lanes, suite.through, suite.config.planner,
                                suite.config.check, config))
    # Otherwise every scenario would fail with no decision made, and the tables would look like a result.
    if cases and all(max(c.last_step.values(), default=-1) < 0 for c in cases):
        raise ValueError("in no scenario can a lane change get clear of the hazard in time: the hazard is "
                         "reached too soon, a lane change takes too long, or there is no lane to move into")
    return HazardSuite(config, suite.lanes, not_through, tuple(cases), suite.lane_changers)
