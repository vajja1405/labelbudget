"""Synthetic highway frames and a toy detector. Everything here is made up.

Each frame is an independent snapshot of a straight 4-lane highway (ego lane,
one lane to the right, two to the left) with objects out to 250 m. The
"labels" are the true objects, i.e. a perfect answer key before any errors
are planted. The detector misses more as range grows, and misses small
things (motorcycles, debris) more often, which is the pattern that matters
for long-range highway checks.
"""
from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .label_errors import apply_changes, plant
from .match import match
from .records import Box
from .slices import LANE_WIDTH_M, Slice

# class: (share of objects, detection probability near the car, drop at max range)
CLASS_PROFILE: Dict[str, Tuple[float, float, float]] = {
    "car": (0.72, 0.995, 0.14),
    "truck": (0.18, 0.997, 0.08),
    "motorcycle": (0.05, 0.98, 0.35),
    "debris": (0.05, 0.93, 0.55),
}


@dataclass(frozen=True)
class SceneConfig:
    frames: int = 2000
    min_objects: int = 4
    max_objects: int = 12
    max_range_m: float = 250.0
    lanes: Tuple[int, ...] = (-1, 0, 1, 2)
    false_positive_tries: int = 3      # per frame, each with the probability below
    false_positive_prob: float = 0.10
    profile: Dict[str, Tuple[float, float, float]] = field(default_factory=lambda: dict(CLASS_PROFILE))

    def __post_init__(self) -> None:
        if self.frames < 1:
            raise ValueError("frames must be at least 1")
        if not 0 <= self.min_objects <= self.max_objects:
            raise ValueError("need 0 <= min_objects <= max_objects")


def detect_probability(cls: str, x: float, config: SceneConfig) -> float:
    """Chance the toy detector finds an object of this class at range x."""
    _, near, drop = config.profile[cls]
    return max(0.0, min(1.0, near - drop * (x / config.max_range_m) ** 2))


def _pick_class(rng: random.Random, config: SceneConfig) -> str:
    classes = list(config.profile)
    weights = [config.profile[c][0] for c in classes]
    return rng.choices(classes, weights=weights)[0]


def make_scenes(seed: int = 7, config: SceneConfig = SceneConfig()) -> Tuple[List[Box], List[Box]]:
    """Return (labels, predictions). The same seed always gives the same output."""
    rng = random.Random(seed)
    labels: List[Box] = []
    preds: List[Box] = []
    for frame in range(config.frames):
        frame_preds: List[Tuple[str, float, float]] = []
        for i in range(rng.randint(config.min_objects, config.max_objects)):
            cls = _pick_class(rng, config)
            x = rng.uniform(5.0, config.max_range_m)
            y = rng.choice(config.lanes) * LANE_WIDTH_M + rng.uniform(-0.5, 0.5)
            labels.append(Box(frame, f"o{i}", cls, round(x, 2), round(y, 2)))
            if rng.random() < detect_probability(cls, x, config):
                # range error grows with distance; lateral error stays small
                px = x + rng.gauss(0.0, 0.2 + 0.008 * x)
                py = y + rng.gauss(0.0, 0.1 + 0.0008 * x)
                frame_preds.append((cls, px, py))
        for _ in range(config.false_positive_tries):
            if rng.random() < config.false_positive_prob:
                cls = _pick_class(rng, config)
                x = rng.uniform(5.0, config.max_range_m)
                y = rng.choice(config.lanes) * LANE_WIDTH_M + rng.uniform(-0.5, 0.5)
                frame_preds.append((cls, x, y))
        rng.shuffle(frame_preds)  # prediction ids say nothing about which label they belong to
        for j, (cls, px, py) in enumerate(frame_preds):
            preds.append(Box(frame, f"p{j}", cls, round(px, 2), round(py, 2)))
    return labels, preds


def with_label_misses(labels: List[Box], preds: List[Box], rate: float, overlap: float,
                      seed: int = 7, slc: Optional[Slice] = None) -> List[Box]:
    """Return the labels with a share `rate` removed (only inside `slc` if given).

    `overlap` works as in label_errors: 1 means the removed labels are objects
    the model also missed, as when an auto-labeller shares the model's blind spots.
    """
    targets = [b for b in labels if slc is None or slc.contains(b)]
    found = match(labels, preds).matched_labels
    missed = {b.key for b in targets if b.key not in found}
    changes, _ = plant(targets, missed, "drop", rate, overlap, random.Random(f"{seed}:label-misses"))
    return apply_changes(labels, changes)


def blind_audit(true_objects: List[Box], share: float, seed: int = 7) -> List[Box]:
    """A perfect blind re-label of a random share of frames, with its own ids."""
    if not 0 < share <= 1:
        raise ValueError("audit share must be in (0, 1]")
    rng = random.Random(f"{seed}:audit")
    frames = sorted({b.frame for b in true_objects})
    chosen = set(rng.sample(frames, max(1, round(share * len(frames)))))
    next_id: Dict[int, int] = defaultdict(int)
    audit: List[Box] = []
    for box in sorted(true_objects, key=lambda b: b.key):
        if box.frame in chosen:
            audit.append(Box(box.frame, f"a{next_id[box.frame]}", box.cls, box.x, box.y))
            next_id[box.frame] += 1
    return audit
