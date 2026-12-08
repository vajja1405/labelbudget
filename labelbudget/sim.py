"""Closed-loop log replay: drive a planner through a scenario cut from a real traffic log.

The ego keeps its logged lateral path and its speed is set by the planner under test. Every other
vehicle replays its logged track and does not react to the ego ("non-reactive" replay). The planner
sees exactly the agents the scenario contains, so a vehicle whose label is missing does not exist
for it, and does not exist for the checks either.

The planner is the Intelligent Driver Model (Treiber, Hennecke and Helbing, Phys. Rev. E 62, 2000),
with the parameters calibrated in that paper:

    dv/dt = a * (1 - (v / v0)^delta - (s* / s)^2),   s* = s0 + max(0, v*T + v*dv / (2*sqrt(a*b)))

where s is the gap to the vehicle ahead and dv the closing speed. It is a model of a planner, not
any real one. Braking is capped at 9 m/s^2, about what tyres give on a dry road.

Three checks decide a run, all common in log-replay benchmarks:

  - no at-fault collision: the ego's front never reaches a vehicle that was ahead of it in its
    path. Contacts from the side or from behind are replay artefacts (the logged drivers reacted
    to a car that is no longer where it was), so such a run is set aside as invalid, not failed,
    unless one of the other two checks had already failed before the contact.
  - time to collision: the gap divided by the closing speed never drops below a bar. The default
    bar is 1.5 s, the conflict threshold of FHWA's Surrogate Safety Assessment Model.
  - comfort: the planner never brakes harder than a bound. The default is 4.05 m/s^2, the
    longitudinal bound of the nuPlan benchmark's comfort metric.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .tracks import Scenario, Track

INF = math.inf
PASS, FAIL, INVALID = "PASS", "FAIL", "INVALID"


@dataclass(frozen=True)
class IDM:
    """The planner under test. Defaults: Treiber, Hennecke and Helbing (2000), Table I."""

    desired_speed: float = 120 / 3.6   # v0, m/s
    time_gap: float = 1.6              # T, s
    max_accel: float = 0.73            # a, m/s^2
    comfort_decel: float = 1.67        # b, m/s^2
    min_gap: float = 2.0               # s0, m
    exponent: float = 4.0              # delta
    max_brake: float = 9.0             # physical cap on braking, m/s^2

    def __post_init__(self) -> None:
        for name in ("desired_speed", "time_gap", "max_accel", "comfort_decel", "min_gap", "exponent", "max_brake"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a positive number, got {value!r}")

    def accel(self, speed: float, gap: Optional[float] = None, lead_speed: float = 0.0) -> float:
        """Acceleration at `speed`, with the vehicle ahead `gap` metres away (None = open road)."""
        free = 1.0 - (max(0.0, speed) / self.desired_speed) ** self.exponent
        if gap is None:
            return max(-self.max_brake, self.max_accel * free)
        closing = speed - lead_speed
        wanted = self.min_gap + max(0.0, speed * self.time_gap
                                    + speed * closing / (2.0 * math.sqrt(self.max_accel * self.comfort_decel)))
        return max(-self.max_brake, self.max_accel * (free - (wanted / max(gap, 1e-3)) ** 2))

    def equilibrium_gap(self, speed: float) -> float:
        """The gap at which the planner neither speeds up nor slows down behind a car at its own speed."""
        return (self.min_gap + speed * self.time_gap) / math.sqrt(1.0 - (speed / self.desired_speed) ** self.exponent)


@dataclass(frozen=True)
class SimCheck:
    """What a run has to satisfy."""

    min_ttc: float = 1.5      # s; a run fails if time to collision drops below this
    max_brake: float = 4.05   # m/s^2; a run fails if the planner brakes harder than this
    margin: float = 0.0       # m; the ego's path is its own width plus this on each side

    def __post_init__(self) -> None:
        for name in ("min_ttc", "margin", "max_brake"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not value >= 0:
                raise ValueError(f"{name} must be zero or more, got {value!r}")


@dataclass(frozen=True)
class Contact:
    frame: int
    agent: str
    kind: str   # "front" (the ego drove into a vehicle ahead in its path), "side" or "rear"


@dataclass(frozen=True)
class Run:
    """One simulated drive: the ego's state at every step, and what it met."""

    start: int
    xs: Tuple[float, ...]                 # ego centre along the road, one per step taken
    vs: Tuple[float, ...]                 # ego speed
    accels: Tuple[float, ...]             # planner output
    leads: Tuple[Optional[str], ...]      # the vehicle ahead in the ego's path, if any
    gaps: Tuple[float, ...]               # bumper-to-bumper gap to it (inf if none)
    ttcs: Tuple[float, ...]               # time to collision with it (inf if not closing)
    contact: Optional[Contact]            # the run stops at the first contact

    @property
    def min_ttc(self) -> float:
        return min(self.ttcs) if self.ttcs else INF

    @property
    def min_ttc_step(self) -> int:
        return min(range(len(self.ttcs)), key=lambda i: (self.ttcs[i], i)) if self.ttcs else 0

    @property
    def max_brake(self) -> float:
        return max((-a for a in self.accels), default=0.0)

    def lead_ids(self) -> Tuple[str, ...]:
        """Every vehicle that was the one ahead at some step, in order of first appearance."""
        seen: Dict[str, None] = {}
        for lead in self.leads:
            if lead is not None:
                seen.setdefault(lead, None)
        return tuple(seen)

    def reason(self, check: SimCheck) -> str:
        """Why the run did not pass ("" if it passed). The first that applies, in this order."""
        if self.contact is not None and self.contact.kind == "front":
            return "collision"
        if self.min_ttc < check.min_ttc:
            return "time to collision"
        if self.max_brake > check.max_brake:
            return "hard braking"
        if self.contact is not None:
            return {"side": "side contact", "rear": "hit from behind"}[self.contact.kind]
        return ""

    def verdict(self, check: SimCheck) -> str:
        reason = self.reason(check)
        if not reason:
            return PASS
        return INVALID if reason in ("side contact", "hit from behind") else FAIL

    def settled_start(self, check: SimCheck) -> bool:
        """False if the scenario begins in a state that already breaks the check: boxes overlapping,
        time to collision under the bar, or a first command beyond the braking bound (the logged
        driver was following closer than this planner ever would)."""
        if not self.ttcs:
            return False
        return self.ttcs[0] >= check.min_ttc and -self.accels[0] <= check.max_brake


def _ahead(agents: Sequence[Track], frame: int, x: float, y: float, length: float, width: float,
           margin: float) -> Tuple[Optional[Track], float, Optional[Tuple[Track, str]]]:
    """The nearest vehicle ahead in the ego's path at `frame` and the gap to it, plus any overlap.

    A vehicle is in the path if, across the road, its box overlaps the ego's box widened by the
    margin: driving straight on, the ego would reach it. It touches the ego if the two boxes
    overlap. Ties are broken by id, so the input order never matters.
    """
    front, rear = x + length / 2.0, x - length / 2.0
    lead, lead_gap, touching = None, INF, None
    for agent in agents:
        if not agent.has(frame):
            continue
        offset = abs(agent.y(frame) - y)
        reach = (agent.width + width) / 2.0
        if offset >= reach + margin:
            continue
        ax = agent.x(frame)
        gap = ax - agent.length / 2.0 - front
        if gap >= 0.0:
            if gap < lead_gap or (gap == lead_gap and lead is not None and agent.id < lead.id):
                lead, lead_gap = agent, gap
        elif ax + agent.length / 2.0 > rear and offset < reach:
            side = "ahead" if ax >= x else "behind"
            if touching is None or agent.id < touching[0].id:
                touching = (agent, side)
    return lead, lead_gap, touching


def simulate(scenario: Scenario, planner: IDM = IDM(), check: SimCheck = SimCheck(),
             agents: Optional[Sequence[Track]] = None) -> Run:
    """Drive the planner through the scenario. `agents` replaces the scenario's labels (for label errors)."""
    agents = scenario.agents if agents is None else tuple(agents)
    ego, dt = scenario.ego, scenario.dt
    x, v = ego.x(scenario.start), max(0.0, ego.v(scenario.start))
    xs: List[float] = []
    vs: List[float] = []
    accels: List[float] = []
    leads: List[Optional[str]] = []
    gaps: List[float] = []
    ttcs: List[float] = []
    contact: Optional[Contact] = None
    was_ahead: Optional[str] = None   # the lead on the previous step
    for step in range(scenario.frames):
        frame = scenario.start + step
        lead, gap, touching = _ahead(agents, frame, x, ego.y(frame), ego.length, ego.width, check.margin)
        if touching is not None:
            agent, side = touching
            kind = "rear" if side == "behind" else ("front" if agent.id == was_ahead else "side")
            contact = Contact(frame, agent.id, kind)
            break
        if lead is None:
            accel, ttc = planner.accel(v), INF
        else:
            lead_speed = lead.v(frame)
            accel = planner.accel(v, gap, lead_speed)
            ttc = gap / (v - lead_speed) if v > lead_speed else INF
        xs.append(x); vs.append(v); accels.append(accel)
        leads.append(lead.id if lead is not None else None); gaps.append(gap); ttcs.append(ttc)
        was_ahead = lead.id if lead is not None else None
        new_v = max(0.0, v + accel * dt)
        x += (v + new_v) / 2.0 * dt
        v = new_v
    return Run(scenario.start, tuple(xs), tuple(vs), tuple(accels), tuple(leads), tuple(gaps), tuple(ttcs), contact)


def replay(scenario: Scenario, check: SimCheck = SimCheck(), agents: Optional[Sequence[Track]] = None) -> Run:
    """The same measurements for the logged ego itself (open loop): what the real driver did."""
    agents = scenario.agents if agents is None else tuple(agents)
    ego = scenario.ego
    xs: List[float] = []
    vs: List[float] = []
    leads: List[Optional[str]] = []
    gaps: List[float] = []
    ttcs: List[float] = []
    contact: Optional[Contact] = None
    was_ahead: Optional[str] = None
    for step in range(scenario.frames):
        frame = scenario.start + step
        x, v = ego.x(frame), ego.v(frame)
        lead, gap, touching = _ahead(agents, frame, x, ego.y(frame), ego.length, ego.width, check.margin)
        if touching is not None:
            agent, side = touching
            kind = "rear" if side == "behind" else ("front" if agent.id == was_ahead else "side")
            contact = Contact(frame, agent.id, kind)
            break
        lead_speed = lead.v(frame) if lead is not None else 0.0
        xs.append(x); vs.append(v)
        leads.append(lead.id if lead is not None else None); gaps.append(gap)
        ttcs.append(gap / (v - lead_speed) if lead is not None and v > lead_speed else INF)
        was_ahead = lead.id if lead is not None else None
    accels = tuple((vs[i + 1] - vs[i]) / scenario.dt for i in range(len(vs) - 1)) + ((0.0,) if vs else ())
    return Run(scenario.start, tuple(xs), tuple(vs), accels, tuple(leads), tuple(gaps), tuple(ttcs), contact)


def against(scenario: Scenario, run: Run, agents: Sequence[Track]) -> Optional[Contact]:
    """Hold a finished run up against other labels: the first vehicle in `agents` its ego would have touched.

    Used to show what a run on incomplete labels drove through: the vehicle was really there. The
    contact is "front" if that vehicle was ahead of the ego in its path on the step before, as in
    `simulate`; a vehicle that arrives from the side or from behind is a replay artefact here too.
    """
    ego = scenario.ego
    was_ahead: Optional[str] = None
    for step, x in enumerate(run.xs):
        frame = run.start + step
        lead, _, touching = _ahead(agents, frame, x, ego.y(frame), ego.length, ego.width, 0.0)
        if touching is not None:
            agent, side = touching
            kind = "rear" if side == "behind" else ("front" if agent.id == was_ahead else "side")
            return Contact(frame, agent.id, kind)
        was_ahead = lead.id if lead is not None else None
    return None
