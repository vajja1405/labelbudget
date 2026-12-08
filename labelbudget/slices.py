"""Slices of the road: which lanes, which range band, which classes."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Tuple

from .records import CLASSES, Box

LANE_WIDTH_M = 3.66  # 12 ft, the standard US Interstate lane


def lane_of(y: float) -> int:
    """Lane index relative to the ego lane: 0 = ego, +1 = one lane left, -1 = one lane right."""
    return int(math.floor(y / LANE_WIDTH_M + 0.5))


def stopping_distance_m(speed_mph: float, reaction_s: float = 2.5, decel_mps2: float = 3.4) -> float:
    """Distance to perceive, react and brake to a stop.

    The defaults are the public AASHTO design values (2.5 s perception-reaction
    time, 3.4 m/s^2 deceleration); at 70 mph this gives about 222 m.
    """
    v = speed_mph * 0.44704
    return v * reaction_s + v * v / (2.0 * decel_mps2)


@dataclass(frozen=True)
class Slice:
    """A region of interest. Lanes and classes of None mean 'all'."""

    x_min: float
    x_max: float
    lanes: Optional[Tuple[int, ...]] = None
    classes: Optional[Tuple[str, ...]] = None

    def __post_init__(self) -> None:
        if not self.x_min < self.x_max:
            raise ValueError(f"slice range must have x_min < x_max, got [{self.x_min}, {self.x_max})")
        if self.classes is not None:
            unknown = [c for c in self.classes if c not in CLASSES]
            if unknown:
                raise ValueError(f"slice has unknown class(es): {', '.join(unknown)}")

    def contains(self, box: Box) -> bool:
        if not self.x_min <= box.x < self.x_max:
            return False
        if self.lanes is not None and lane_of(box.y) not in self.lanes:
            return False
        if self.classes is not None and box.cls not in self.classes:
            return False
        return True

    def describe(self) -> str:
        lanes = "all lanes" if self.lanes is None else (
            "ego lane" if self.lanes == (0,) else "lanes " + ",".join(f"{lane:+d}" for lane in self.lanes))
        classes = "all classes" if self.classes is None else "/".join(self.classes)
        return f"{lanes}, {self.x_min:g}-{self.x_max:g} m, {classes}"
