"""One-to-one matching of predictions to labels, frame by frame.

Matching uses centre distance with a gate that is tight sideways and looser
ahead, growing with range, because range (depth) error grows with distance
while lateral error stays small. The lateral gate is under half a lane width,
so a box never matches an object centred in the next lane.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .records import Box, Key


@dataclass(frozen=True)
class Gate:
    """How far a prediction may sit from a label and still count as the same object."""

    lateral_m: float = 1.5          # < 3.66 m / 2: never matches an object centred in the next lane
    longitudinal_base_m: float = 2.0
    longitudinal_per_m: float = 0.04  # 2 m at 0 m, 12 m at 250 m

    def distance(self, label: Box, pred: Box) -> Optional[float]:
        """Normalised distance (<= ~1.41) if the pair is inside the gate, else None."""
        long_gate = self.longitudinal_base_m + self.longitudinal_per_m * abs(label.x)
        dx = abs(pred.x - label.x)
        dy = abs(pred.y - label.y)
        if dx > long_gate or dy > self.lateral_m:
            return None
        return math.hypot(dx / long_gate, dy / self.lateral_m)


def match_frame(labels: Sequence[Box], preds: Sequence[Box], gate: Gate = Gate()) -> Dict[str, str]:
    """Greedy matching within one frame: closest same-class pairs first.

    Ties are broken by ids, so shuffling the inputs never changes the result.
    Returns {label_id: pred_id}.
    """
    pairs: List[Tuple[float, str, str]] = []
    for label in labels:
        for pred in preds:
            if pred.cls != label.cls:
                continue
            d = gate.distance(label, pred)
            if d is not None:
                pairs.append((d, label.id, pred.id))
    pairs.sort()
    taken_labels: Set[str] = set()
    taken_preds: Set[str] = set()
    result: Dict[str, str] = {}
    for _, label_id, pred_id in pairs:
        if label_id in taken_labels or pred_id in taken_preds:
            continue
        taken_labels.add(label_id)
        taken_preds.add(pred_id)
        result[label_id] = pred_id
    return result


def group_by_frame(boxes: Iterable[Box]) -> Dict[int, List[Box]]:
    grouped: Dict[int, List[Box]] = defaultdict(list)
    for box in boxes:
        grouped[box.frame].append(box)
    return grouped


@dataclass
class Matching:
    """Which labels and predictions were matched, keyed by (frame, id)."""

    pairs: Dict[Key, Key]  # label key -> pred key

    @cached_property
    def matched_labels(self) -> Set[Key]:
        return set(self.pairs)

    @cached_property
    def matched_preds(self) -> Set[Key]:
        return set(self.pairs.values())


def match(labels: Iterable[Box], preds: Iterable[Box], gate: Gate = Gate()) -> Matching:
    """Match every frame and return all pairs."""
    labels_by_frame = group_by_frame(labels)
    preds_by_frame = group_by_frame(preds)
    pairs: Dict[Key, Key] = {}
    for frame, frame_labels in labels_by_frame.items():
        for label_id, pred_id in match_frame(frame_labels, preds_by_frame.get(frame, []), gate).items():
            pairs[(frame, label_id)] = (frame, pred_id)
    return Matching(pairs=pairs)
