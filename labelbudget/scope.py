"""Where the labels that decide a result are, relative to the ego.

Two simple regions around the logged ego, each with a reach d in metres:

  AHEAD   in the ego's path and no more than d ahead of its front, at some frame of the scenario;
  BESIDE  in a lane next to the ego's and no more than d from it along the road, ahead or behind
          (0 when the two are side by side), at some frame of the scenario.

A third, EITHER, is the two together. For each region the table counts the labels inside it, and
how many of each check's decisive labels it holds. A region is a candidate scope for a label-quality gate: the labels to check
hardest. A good scope is small and still holds the decisive labels.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .hazard import HazardSuite
from .suite import Suite, lane_index
from .tracks import Scenario, Track

AHEAD, BESIDE, EITHER = "ahead", "beside", "either"


def nearest_ahead(scenario: Scenario, agent: Track, margin: float) -> Optional[float]:
    """The smallest gap between the logged ego's front and the agent's rear over the frames in which
    the agent is in the ego's path and ahead of it. None if that never happens."""
    ego = scenario.ego
    half = (agent.width + ego.width) / 2.0 + margin
    best: Optional[float] = None
    for frame in range(agent.start, agent.end):
        if abs(agent.y(frame) - ego.y(frame)) >= half:
            continue
        gap = agent.x(frame) - agent.length / 2.0 - (ego.x(frame) + ego.length / 2.0)
        if gap >= 0.0 and (best is None or gap < best):
            best = gap
    return best


def nearest_beside(scenario: Scenario, agent: Track, centres: Sequence[float], margin: float) -> Optional[float]:
    """The smallest distance along the road between the logged ego and the agent (0 when side by side)
    over the frames in which the agent's box reaches into a lane centred at one of `centres`.
    None if that never happens."""
    ego = scenario.ego
    half = (agent.width + ego.width) / 2.0 + margin
    low, high = min(agent.ys), max(agent.ys)
    if not any(low < centre + half and high > centre - half for centre in centres):
        return None
    reach = (agent.length + ego.length) / 2.0
    first = agent.start - scenario.start
    best: Optional[float] = None
    for i, (x, y) in enumerate(zip(agent.xs, agent.ys)):
        if any(abs(y - centre) < half for centre in centres):
            gap = max(0.0, abs(x - ego.xs[first + i]) - reach)
            if best is None or gap < best:
                best = gap
    return best


@dataclass(frozen=True)
class Scope:
    region: str          # AHEAD, BESIDE or EITHER
    reach: float         # d, metres
    labels: int          # labels inside, over the whole suite
    share: float         # ... as a share of all vehicle labels in the suite
    following: int       # decisive labels of the following check inside
    hazard: int          # decisive vehicle labels of the hazard check inside


def scope_table(suite: Suite, hazards: Optional[HazardSuite], distances: Sequence[float]) -> List[Scope]:
    margin = suite.config.check.margin
    hazard_decisive: Dict[str, Set[str]] = {}
    if hazards is not None:
        hazard_decisive = {case.scenario.id: set(case.decisive()) for case in hazards.failures}
    # one entry per label that is ever inside a region: (distance, decisive for following, decisive for hazard)
    found: Dict[str, List[Tuple[float, bool, bool]]] = {AHEAD: [], BESIDE: [], EITHER: []}
    for case in suite.cases:
        scenario = case.scenario
        follow, hazard = set(case.decisive), hazard_decisive.get(scenario.id, set())
        in_path = {agent.id for agent in case.path}
        lane = lane_index(suite.lanes, scenario.ego.ys[0]) if suite.lanes else 0
        centres = [suite.lanes[i] for i in (lane - 1, lane + 1) if 0 <= i < len(suite.lanes)]
        for agent in scenario.agents:
            flags = (agent.id in follow, agent.id in hazard)
            ahead = nearest_ahead(scenario, agent, margin) if agent.id in in_path else None
            beside = nearest_beside(scenario, agent, centres, margin) if centres else None
            if ahead is not None:
                found[AHEAD].append((ahead,) + flags)
            if beside is not None:
                found[BESIDE].append((beside,) + flags)
            if ahead is not None or beside is not None:
                found[EITHER].append((min(d for d in (ahead, beside) if d is not None),) + flags)
    total = max(1, suite.labels)
    rows = []
    for region in (AHEAD, BESIDE, EITHER):
        for d in distances:
            inside = [entry for entry in found[region] if entry[0] <= d]
            rows.append(Scope(region, d, len(inside), len(inside) / total,
                              sum(1 for e in inside if e[1]), sum(1 for e in inside if e[2])))
    return rows
