"""Evaluation checks: a metric on a slice, with a pass/fail threshold.

Metrics live in a registry, so adding one is a function plus a decorator.
Each metric returns (numerator, denominator) so reports can show counts and
confidence intervals, not just a ratio.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .match import Matching
from .records import Box
from .slices import Slice

Counts = Tuple[int, int]
MetricFn = Callable[[Sequence[Box], Sequence[Box], Matching], Counts]

METRICS: Dict[str, MetricFn] = {}


def register_metric(name: str) -> Callable[[MetricFn], MetricFn]:
    def decorator(fn: MetricFn) -> MetricFn:
        if name in METRICS:
            raise ValueError(f"metric {name!r} is already registered")
        METRICS[name] = fn
        return fn
    return decorator


@register_metric("recall")
def recall(labels: Sequence[Box], preds: Sequence[Box], matching: Matching) -> Counts:
    """Share of labelled objects in the slice that the model found."""
    found = matching.matched_labels
    return sum(1 for b in labels if b.key in found), len(labels)


@register_metric("precision")
def precision(labels: Sequence[Box], preds: Sequence[Box], matching: Matching) -> Counts:
    """Share of the model's detections in the slice that match a label."""
    matched = matching.matched_preds
    return sum(1 for p in preds if p.key in matched), len(preds)


@dataclass(frozen=True)
class Check:
    """A model owner's requirement, e.g. recall >= 0.93 on far objects in the ego lane."""

    name: str
    metric: str
    slice: Slice
    minimum: Optional[float] = None
    maximum: Optional[float] = None

    def __post_init__(self) -> None:
        if self.metric not in METRICS:
            raise ValueError(f"unknown metric {self.metric!r} (known: {', '.join(sorted(METRICS))})")
        if (self.minimum is None) == (self.maximum is None):
            raise ValueError("give exactly one of 'min' or 'max'")

    @property
    def threshold(self) -> float:
        return self.minimum if self.minimum is not None else self.maximum  # type: ignore[return-value]

    def passes(self, value: float) -> bool:
        if self.minimum is not None:
            return value >= self.minimum
        return value <= self.maximum  # type: ignore[operator]

    def requirement(self) -> str:
        op = ">=" if self.minimum is not None else "<="
        return f"{self.metric} {op} {self.threshold:.3f} ({self.slice.describe()})"

    def counts(self, labels: Sequence[Box], preds: Sequence[Box], matching: Matching) -> Counts:
        """Metric counts restricted to this check's slice."""
        in_labels = [b for b in labels if self.slice.contains(b)]
        in_preds = [p for p in preds if self.slice.contains(p)]
        return METRICS[self.metric](in_labels, in_preds, matching)


NAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]+")  # names become file names (one chart per check)
CHECK_FIELDS = {"name", "metric", "min", "max", "slice"}
SLICE_FIELDS = {"lanes", "range_m", "classes"}


def _is_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too large for a float, as in records.py
        return False


def check_from_dict(obj: object, where: str = "check") -> Check:
    """Build a Check from its JSON form (see examples/checks.json), naming any problem."""
    if not isinstance(obj, dict):
        raise ValueError(f"{where}: expected an object")
    unknown = sorted(set(obj) - CHECK_FIELDS)
    if unknown:
        raise ValueError(f"{where}: unknown field(s): {', '.join(unknown)}")
    for field in ("name", "metric", "slice"):
        if field not in obj:
            raise ValueError(f"{where}: missing field {field!r}")
    name = obj["name"]
    if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
        raise ValueError(f"{where}: name must use only letters, digits, '_', '.' and '-', got {name!r}")
    where = f"{where} ({name})"
    if not isinstance(obj["metric"], str):
        raise ValueError(f"{where}: metric must be a string, got {obj['metric']!r}")
    for bound in ("min", "max"):
        value = obj.get(bound)
        if value is not None and not (_is_number(value) and 0 <= value <= 1):
            raise ValueError(f"{where}: {bound} must be a number between 0 and 1, got {value!r}")
    s = obj["slice"]
    if not isinstance(s, dict):
        raise ValueError(f"{where}: slice must be an object")
    unknown = sorted(set(s) - SLICE_FIELDS)
    if unknown:
        raise ValueError(f"{where}: unknown slice field(s): {', '.join(unknown)}")
    rng = s.get("range_m")
    if not (isinstance(rng, list) and len(rng) == 2 and all(_is_number(v) for v in rng)):
        raise ValueError(f"{where}: slice needs range_m: [min, max] in metres")
    lanes, classes = s.get("lanes"), s.get("classes")
    if lanes is not None and not (isinstance(lanes, list) and lanes and all(
            isinstance(v, int) and not isinstance(v, bool) for v in lanes)):
        raise ValueError(f"{where}: slice lanes must be a non-empty list of whole numbers, e.g. [0] or [-1, 0, 1]")
    if classes is not None and not (isinstance(classes, list) and classes and all(
            isinstance(v, str) for v in classes)):
        raise ValueError(f"{where}: slice classes must be a non-empty list of class names")
    try:
        return Check(
            name=name,
            metric=obj["metric"],
            slice=Slice(x_min=float(rng[0]), x_max=float(rng[1]),
                        lanes=tuple(lanes) if lanes is not None else None,
                        classes=tuple(classes) if classes is not None else None),
            minimum=obj.get("min"),
            maximum=obj.get("max"),
        )
    except ValueError as exc:
        raise ValueError(f"{where}: {exc}") from None


def load_checks(path: str | Path) -> List[Check]:
    """Load checks from a JSON file: {"checks": [ ... ]}."""
    path = Path(path)
    try:
        with path.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}:{exc.lineno}: not valid JSON ({exc.msg})") from None
    except UnicodeDecodeError:
        raise ValueError(f"{path}: not UTF-8 text") from None
    items = data.get("checks") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError(f"{path}: expected {{\"checks\": [...]}} with at least one check")
    checks = [check_from_dict(item, f"{path}: check #{i + 1}") for i, item in enumerate(items)]
    names = [c.name for c in checks]
    if len(set(names)) != len(names):
        raise ValueError(f"{path}: check names must be unique")
    return checks
