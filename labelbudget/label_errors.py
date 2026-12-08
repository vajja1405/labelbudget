"""Typed label errors to plant in evaluation labels.

Each error type is one small function that takes a label and returns its
corrupted version (or None to delete it), registered by name. Which labels get
corrupted is decided in one place, `pick_targets`, so every error type
supports the same --overlap knob. With overlap o and k errors to plant:

  round(o * k) errors land on labels of objects the model also missed
  (as many as exist), and the rest land on labels chosen at random from
  all the others, so they hit model misses only at chance.

  overlap 0 -> every error lands at random
  overlap 1 -> every error lands on an object the model also missed

Overlap 1 models an answer key that shares the model's blind spots, for
example evaluation labels drafted by an auto-labeller similar to the model.
Because the number of shared errors is fixed rather than random, the
expected effect on each metric has a closed form (see need.py).
"""
from __future__ import annotations

import math
import random
from dataclasses import replace
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .records import CLASSES, Box, Key

Corruptor = Callable[[Box, random.Random], Optional[Box]]

ERRORS: Dict[str, Corruptor] = {}

SHIFT_FRACTION = 0.06  # depth error as a share of range, e.g. 12 m at 200 m


def register_error(name: str) -> Callable[[Corruptor], Corruptor]:
    def decorator(fn: Corruptor) -> Corruptor:
        if name in ERRORS:
            raise ValueError(f"error type {name!r} is already registered")
        ERRORS[name] = fn
        return fn
    return decorator


@register_error("drop")
def drop(box: Box, rng: random.Random) -> Optional[Box]:
    """A missing label: the object is in the scene but not in the answer key."""
    return None


@register_error("shift")
def shift(box: Box, rng: random.Random) -> Optional[Box]:
    """A depth error: the box is placed 6% of its range too near or too far."""
    sign = 1.0 if rng.random() < 0.5 else -1.0
    return replace(box, x=round(box.x * (1.0 + sign * SHIFT_FRACTION), 2))


@register_error("class_flip")
def class_flip(box: Box, rng: random.Random) -> Optional[Box]:
    """A wrong class, chosen at random from the other classes."""
    return replace(box, cls=rng.choice([c for c in CLASSES if c != box.cls]))


def _round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5 + 1e-9))  # the epsilon keeps 0.5 from rounding down after float error


def count_for_rate(rate: float, n: int) -> int:
    """How many of n labels a rate corrupts (rounded half up, never above n)."""
    if not 0.0 <= rate <= 1.0:
        raise ValueError(f"rate must be between 0 and 1, got {rate}")
    return min(n, _round_half_up(rate * n))


def shared_count(overlap: float, k: int) -> int:
    """How many of k errors the overlap knob places on model misses (before capping)."""
    if not 0.0 <= overlap <= 1.0:
        raise ValueError(f"overlap must be between 0 and 1, got {overlap}")
    return min(k, _round_half_up(overlap * k))


def pick_targets(targets: Sequence[Box], missed: Set[Key], k: int, overlap: float,
                 rng: random.Random) -> List[Box]:
    """Choose k distinct labels to corrupt, in two seeded draws.

    First round(overlap * k) labels of objects the model missed (fewer if there
    are not that many), then the rest uniformly from all labels not yet chosen.
    Both pools are sorted by key first, so input order never changes the picks.
    """
    everyone = sorted(targets, key=lambda b: b.key)
    k = min(k, len(everyone))
    model_missed = [b for b in everyone if b.key in missed]
    shared = rng.sample(model_missed, min(shared_count(overlap, k), len(model_missed)))
    chosen = {b.key for b in shared}
    rest = [b for b in everyone if b.key not in chosen]
    return shared + rng.sample(rest, k - len(shared))


def plant(targets: Sequence[Box], missed: Set[Key], error: str, rate: float, overlap: float,
          rng: random.Random) -> Tuple[Dict[Key, Optional[Box]], int]:
    """Corrupt count_for_rate(rate, len(targets)) of the targets (rate * n, rounded half up).

    Returns ({original key: replacement box or None if deleted}, count corrupted).
    """
    if error not in ERRORS:
        raise ValueError(f"unknown error type {error!r} (known: {', '.join(sorted(ERRORS))})")
    k = count_for_rate(rate, len(targets))
    corrupt = ERRORS[error]
    changes = {box.key: corrupt(box, rng) for box in pick_targets(targets, missed, k, overlap, rng)}
    return changes, k


def apply_changes(labels: Iterable[Box], changes: Dict[Key, Optional[Box]]) -> List[Box]:
    """Return labels with the planted changes applied (deleted labels removed)."""
    out: List[Box] = []
    for box in labels:
        if box.key in changes:
            new = changes[box.key]
            if new is not None:
                out.append(new)
        else:
            out.append(box)
    return out
