"""What label quality does a check need? Closed-form budgets for missing labels.

A label miss is a real object with no label. Where the misses land matters,
and the overlap o says where: a share o of them are objects the model also
missed, and the rest fall at random (see label_errors.py). If a share m of
the slice's real objects is missing from the labels, then in expectation

    measured recall    = r / (1 - o*m)               misses on model misses raise it
    measured precision = p * (1 - m) / (1 - o*m)     random misses lower it

where r and p are the values on complete labels. Solving for the m at which
the measured value crosses the pass bar gives the budget. There are two cases:

  hidden  Label misses can produce the verdict you measured (a recall PASS,
          a precision FAIL). The budget is how many misses would already make
          it wrong. Trust the verdict only if the labels miss fewer.
  added   Label misses push against the verdict you measured (a recall FAIL,
          a precision PASS). The budget is how many more misses would flip it.

Either way, the labels in the slice need a label recall (share of real
objects that have a label) of at least 1 - budget, and a blind audit can
show that.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional

from .stats import zero_failure_sample_size

# The overlap that flips each metric soonest: misses on model misses inflate
# recall, and random misses deflate precision the most.
WORST_CASE_OVERLAP = {"recall": 1.0, "precision": 0.0}


@dataclass(frozen=True)
class Need:
    metric: str
    measured: float
    minimum: float
    overlap: float
    direction: str      # "hidden" or "added" (see the module docstring)
    miss_budget: float  # share of the slice's real objects that may be missing from the labels

    @property
    def passes(self) -> bool:
        return self.measured >= self.minimum

    @property
    def required_label_recall(self) -> float:
        return 1.0 - self.miss_budget

    def audit_objects(self, confidence: float = 0.95) -> Optional[int]:
        """Blindly re-labelled objects, with zero misses among them, that show misses are under the budget."""
        if self.miss_budget <= 0:
            return None  # no margin: no finite audit can show zero misses
        return zero_failure_sample_size(self.miss_budget, confidence)

    def audit_frames(self, objects_per_frame: float, confidence: float = 0.95) -> Optional[int]:
        """About how many whole frames hold that many objects in the slice."""
        n = self.audit_objects(confidence)
        if n is None or objects_per_frame <= 0:
            return None
        return math.ceil(n / objects_per_frame - 1e-9)


def _check_unit(name: str, value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise ValueError(f"{name} must be a number between 0 and 1, got {value!r}")


def miss_budget(metric: str, measured: float, minimum: float,
                overlap: Optional[float] = None) -> Optional[Need]:
    """The share of missing labels at which a check's verdict flips, for a check with a minimum.

    `overlap` defaults to the worst case for the metric. Returns None when
    misses of that kind cannot flip the verdict: random misses leave expected
    recall unchanged, and misses on model misses leave precision unchanged.
    """
    if metric not in WORST_CASE_OVERLAP:
        raise ValueError(f"metric must be one of {', '.join(sorted(WORST_CASE_OVERLAP))}, got {metric!r}")
    _check_unit("measured", measured)
    _check_unit("min", minimum)
    o = WORST_CASE_OVERLAP[metric] if overlap is None else overlap
    _check_unit("overlap", o)
    value, bar = float(measured), float(minimum)
    if bar <= 0:
        return None  # a check with min 0 always passes
    passes = value >= bar
    if metric == "recall":
        if o == 0:
            return None
        if passes:
            direction, m = "hidden", (1 - bar / value) / o
        else:
            direction, m = "added", (1 - value / bar) / o
    else:
        if o == 1:
            return None
        if passes:
            direction, m = "added", (value - bar) / (value - o * bar)
        else:
            direction, m = "hidden", (bar - value) / (bar - o * value)
    if m >= 1:
        return None
    return Need(metric=metric, measured=value, minimum=bar, overlap=o, direction=direction, miss_budget=m)


def pct(x: float) -> str:
    return f"{100 * x:.2f}%"


def where_misses_land(overlap: float, short: bool = False) -> str:
    if overlap == 1:
        return "all misses on model misses" if short else "every missing label is an object the model also missed"
    if overlap == 0:
        return "random misses" if short else "missing labels fall at random"
    if short:
        return f"overlap {overlap:g}"
    return (f"{100 * overlap:g}% of missing labels go to objects the model also missed and the rest "
            f"fall at random")


def explain(need: Need, confidence: float = 0.95, objects_per_frame: Optional[float] = None) -> List[str]:
    """Plain-language paragraphs for a Need (the `need` command prints these)."""
    verdict = "PASS" if need.passes else "FAIL"
    effect = ("Label misses on objects the model also missed raise measured recall"
              if need.metric == "recall" else
              "Random label misses lower measured precision (the model's detections of unlabelled "
              "objects count as false positives)")
    where = f"{where_misses_land(need.overlap)}{', the worst case' if need.overlap == WORST_CASE_OVERLAP[need.metric] else ''}"
    n = need.audit_objects(confidence)
    if n is None:
        return [f"{effect}. No margin: the measured value sits on the bar, so any miss of this kind "
                f"can flip the verdict ({where})."]
    if need.direction == "hidden":
        risk = (f"so label errors can produce a {verdict} like this one. It is wrong if more than "
                f"{pct(need.miss_budget)} of the slice's real objects are missing from the labels")
    else:
        other = "FAIL" if need.passes else "PASS"
        risk = (f"so this {verdict} turns into a false {other} if more than {pct(need.miss_budget)} "
                f"of the slice's real objects are missing from the labels")
    frames = need.audit_frames(objects_per_frame, confidence) if objects_per_frame else None
    return [
        f"{effect}, {risk} ({where}).",
        f"Label quality needed: label recall >= {pct(need.required_label_recall)} in this slice.",
        f"To show it: blindly re-label randomly chosen whole frames until {n} objects in the slice "
        f"are covered{f' (about {frames} frames)' if frames else ''}. Zero misses among them shows "
        f"label recall >= {pct(need.required_label_recall)} at {100 * confidence:g}% confidence.",
    ]
