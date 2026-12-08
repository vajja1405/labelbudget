"""Take labels away from a scenario suite and see what its verdicts do.

A scenario of either check (following in `suite.py`, the hazard in `hazard.py`) is wrapped as a
Subject: its labels, its verdict on complete labels, and a function that re-runs it with some
labels missing and reports which labels that run depended on.

A run depends on few labels. So to run with the labels of `dropped` missing: start from the
complete run, take away the dropped labels that run depended on, run again, and repeat until
the run depends on no dropped label. The other dropped labels were never looked at, so the
result is exact, and identical runs are never repeated.
"""
from __future__ import annotations

import bisect
import random
from dataclasses import dataclass
from typing import Callable, Dict, FrozenSet, List, Sequence, Tuple

from .sim import FAIL, INVALID, PASS

RANDOM, LANE_CHANGERS = "random", "lane_changers"
PLACEMENTS = (RANDOM, LANE_CHANGERS)

# (verdict, the labels the run depended on, whether a PASS is hollow: something real was in the way)
Result = Tuple[str, FrozenSet[str], bool]


@dataclass(frozen=True)
class Subject:
    """One scenario of one check, ready to be run with labels missing."""

    key: str                         # the scenario id; it seeds the random draws
    labels: Tuple[str, ...]          # every label in the scenario, in a fixed order
    changers: FrozenSet[str]         # the labels of vehicles that change lanes
    relevant: FrozenSet[str]         # the only labels that can change the outcome
    truth: str                       # PASS or FAIL on complete labels
    evaluate: Callable[[FrozenSet[str]], Result]


class Reruns:
    """Outcomes of one subject with labels missing, exact and never simulated twice."""

    def __init__(self, subject: Subject) -> None:
        self.subject = subject
        self._memo: Dict[FrozenSet[str], Result] = {}

    def _run(self, gone: FrozenSet[str]) -> Result:
        if gone not in self._memo:
            self._memo[gone] = self.subject.evaluate(gone)
        return self._memo[gone]

    def outcome(self, dropped: FrozenSet[str]) -> Tuple[str, bool]:
        """(verdict, hollow) with the labels of `dropped` missing."""
        gone: FrozenSet[str] = frozenset()
        while True:
            verdict, used, hollow = self._run(gone)
            more = (dropped & used) - gone
            if not more:
                return verdict, hollow
            gone = gone | more


@dataclass(frozen=True)
class MissRow:
    """One miss rate and placement. Counts are averages per run of the whole suite."""

    placement: str
    rate: float
    missing: float      # labels missing
    caught: float       # real failures the suite still reports
    hidden: float       # real failures that now pass
    lost: float         # real failures whose run now ends in a replay artefact
    created: float      # passing scenarios that now fail: failures the missing labels created
    hollow: float       # scenarios reported as PASS although something real and unlabelled was in the way

    @property
    def reported(self) -> float:
        """Failures the suite reports: the real ones it still catches plus the ones the misses created."""
        return self.caught + self.created


def miss_sweep(subjects: Sequence[Subject], rates: Sequence[float], trials: int = 100, seed: int = 7,
               placements: Sequence[str] = PLACEMENTS) -> List[MissRow]:
    """Plant label misses at each rate and placement and re-run every subject.

    In every trial each label draws one uniform number, used for every rate and placement, so rows
    differ in where the misses fall and never in luck:

      RANDOM         a label is missing if its number is below the rate;
      LANE_CHANGERS  the same *number* of labels is missing in each scenario, but they are taken
                     from the vehicles that change lanes first (lowest number first), then the rest.

    The draws depend only on the seed, the trial, the scenario id and the label's position, so at
    RANDOM two checks run on the same scenarios lose the same vehicle labels. At LANE_CHANGERS the
    number to take counts every label of the subject: the hazard check has one more per scenario,
    the hazard's own, so when that label draws under the rate the hazard check can lose one vehicle
    label more than the following check.
    """
    for placement in placements:
        if placement not in PLACEMENTS:
            raise ValueError(f"unknown placement {placement!r}")
    if any(not 0 <= r <= 1 for r in rates):
        raise ValueError("rates must be between 0 and 1")
    if trials < 1:
        raise ValueError("trials must be at least 1")
    keys = [(p, r) for p in placements for r in rates]
    totals = {key: [0.0] * 6 for key in keys}
    for subject in subjects:
        labels = subject.labels
        relevant_at = [i for i, label in enumerate(labels) if label in subject.relevant]
        changers = [i for i, label in enumerate(labels) if label in subject.changers]
        others = [i for i, label in enumerate(labels) if label not in subject.changers]
        reruns = Reruns(subject)
        truth_fail = subject.truth == FAIL
        for trial in range(trials):
            rng = random.Random(f"{seed}/{trial}/{subject.key}")
            draws = [rng.random() for _ in labels]
            in_order = sorted(draws)
            ranked: List[int] = []          # lane changers first, each group by its draw
            for placement, rate in keys:
                count = bisect.bisect_left(in_order, rate)
                if placement == RANDOM:
                    dropped = frozenset(labels[i] for i in relevant_at if draws[i] < rate)
                else:
                    if not ranked:
                        by_draw = lambda i: (draws[i], i)  # noqa: E731
                        ranked = sorted(changers, key=by_draw) + sorted(others, key=by_draw)
                    dropped = frozenset(labels[i] for i in ranked[:count]) & subject.relevant
                verdict, hollow = reruns.outcome(dropped) if dropped else (subject.truth, False)
                row = totals[(placement, rate)]
                row[0] += count
                if truth_fail:
                    row[1 + (FAIL, PASS, INVALID).index(verdict)] += 1
                elif verdict == FAIL:
                    row[4] += 1
                if verdict == PASS and hollow:
                    row[5] += 1
    return [MissRow(p, r, *(value / trials for value in totals[(p, r)])) for p, r in keys]
