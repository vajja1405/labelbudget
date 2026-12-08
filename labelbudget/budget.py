"""Find a check's label-error budget: the error rate at which its pass/fail flips.

For each overlap and error rate, plant errors in the labels inside the
check's slice, re-score, and repeat over seeded trials. Only frames whose
labels changed are re-matched, which keeps sweeps fast.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .checks import METRICS, Check
from .label_errors import apply_changes, count_for_rate, plant
from .match import Gate, Matching, group_by_frame, match, match_frame
from .need import Need, miss_budget
from .records import Box
from .stats import wilson_interval


@dataclass
class Cell:
    """Results for one (overlap, rate) pair over all trials."""

    overlap: float
    rate: float
    corrupted: int                  # labels corrupted per trial
    means: Dict[str, float]         # mean of every registered metric in the slice
    passes: int                     # trials where the check passed
    trials: int

    def majority_passes(self) -> bool:
        return self.passes * 2 > self.trials

    def tied(self) -> bool:
        return self.passes * 2 == self.trials


@dataclass
class Budget:
    check: Check
    error: str
    clean_counts: Tuple[int, int]
    clean_value: float
    clean_passes: bool
    ci95: Tuple[float, float]
    slice_labels: int = 0           # labels in the check's slice
    frames: int = 0                 # frames in the label file
    cells: List[Cell] = field(default_factory=list)

    @property
    def objects_per_frame(self) -> float:
        return self.slice_labels / self.frames if self.frames else 0.0

    def flip_rate(self, overlap: float) -> Optional[float]:
        """Lowest swept rate where a strict majority of trials disagree with the clean verdict."""
        for cell in sorted((c for c in self.cells if c.overlap == overlap), key=lambda c: c.rate):
            if math.isnan(cell.means[self.check.metric]):
                continue  # nothing left in the slice to score
            disagree = cell.trials - cell.passes if self.clean_passes else cell.passes
            if 2 * disagree > cell.trials:
                return cell.rate
        return None

    def closed_form(self, overlap: float) -> Optional[Need]:
        """Expected flip point of the sweep for missing labels at this overlap, from the clean value (need.py).

        Only an "added" budget is a flip point. A "hidden" one (a passing recall check, a failing
        precision check) is not: planted misses push the value away from the bar, so the sweep never flips.
        """
        if self.error != "drop" or self.check.minimum is None or self.check.metric not in ("recall", "precision"):
            return None
        need = miss_budget(self.check.metric, self.clean_value, self.check.minimum, overlap)
        return need if need is not None and need.direction == "added" else None

    def need(self) -> Optional[Need]:
        """The label quality this check needs: its budget for the worst-case kind of miss."""
        if self.error != "drop" or self.check.minimum is None or self.check.metric not in ("recall", "precision"):
            return None
        return miss_budget(self.check.metric, self.clean_value, self.check.minimum)

    def formula_flip(self) -> Optional[float]:
        """Exact flip point for a failing recall check when every miss is a model miss.

        With true recall r and a minimum t > r, dropping a share m of the
        slice's labels, all of them model misses, gives measured recall
        r / (1 - m), which reaches t at m = 1 - r / t.
        """
        if self.check.metric != "recall" or self.clean_passes:
            return None
        need = self.closed_form(1.0)
        return need.miss_budget if need is not None else None


def find_budget(check: Check, labels: Sequence[Box], preds: Sequence[Box], *, error: str = "drop",
                rates: Sequence[float] = (0.0, 0.01, 0.02, 0.03, 0.04, 0.05),
                overlaps: Sequence[float] = (0.0, 1.0), trials: int = 20, seed: int = 7,
                gate: Gate = Gate()) -> Budget:
    """Sweep error rates and overlaps for one check."""
    if trials < 1:
        raise ValueError("trials must be at least 1")
    labels_by_frame = group_by_frame(labels)
    preds_by_frame = group_by_frame(preds)
    base = match(labels, preds, gate)

    targets = [b for b in labels if check.slice.contains(b)]
    slice_preds = [p for p in preds if check.slice.contains(p)]
    num, den = check.counts(labels, preds, base)
    if den == 0:
        empty = "labels" if check.metric == "recall" else "predictions" if check.metric == "precision" else "boxes"
        raise ValueError(f"check {check.name!r}: no {empty} in the slice, so there is nothing to score")
    clean_value = num / den
    budget = Budget(check=check, error=error, clean_counts=(num, den), clean_value=clean_value,
                    clean_passes=check.passes(clean_value), ci95=wilson_interval(num, den),
                    slice_labels=len(targets), frames=len(labels_by_frame))
    missed = {b.key for b in targets if b.key not in base.matched_labels}
    # Only pairs touching the slice can change a slice metric; copying just these keeps trials cheap.
    target_keys = {b.key for b in targets}
    pred_keys = {p.key for p in slice_preds}
    base_pairs = {lk: pk for lk, pk in base.pairs.items() if lk in target_keys or pk in pred_keys}

    for overlap in overlaps:
        for rate in rates:
            k = count_for_rate(rate, len(targets))
            totals = {name: 0.0 for name in METRICS}
            passes = 0
            runs = trials if k > 0 else 1  # nothing planted: every trial is the clean result
            for trial in range(runs):
                rng = random.Random(f"{seed}:{error}:{float(overlap)!r}:{float(rate)!r}:{trial}")
                changes, _ = plant(targets, missed, error, rate, overlap, rng)
                matching, new_targets = _rescore(changes, labels_by_frame, preds_by_frame,
                                                 base_pairs, targets, gate)
                in_slice = [b for b in new_targets if check.slice.contains(b)]
                counts = {name: fn(in_slice, slice_preds, matching) for name, fn in METRICS.items()}
                for name, (n_, d_) in counts.items():
                    totals[name] += (n_ / d_) if d_ else float("nan")
                n_, d_ = counts[check.metric]
                passes += int(d_ > 0 and check.passes(n_ / d_))
            scale = trials / runs
            budget.cells.append(Cell(overlap=overlap, rate=rate, corrupted=k,
                                     means={n: v / runs for n, v in totals.items()},
                                     passes=round(passes * scale), trials=trials))
    return budget


def _rescore(changes, labels_by_frame, preds_by_frame, base_pairs, targets, gate):
    """Re-match only the frames whose labels changed."""
    if not changes:
        return Matching(base_pairs), list(targets)
    changed_frames = {key[0] for key in changes}
    pairs = dict(base_pairs)
    for frame in changed_frames:
        for box in labels_by_frame[frame]:
            pairs.pop(box.key, None)
        new_labels = apply_changes(labels_by_frame[frame], changes)
        for lid, pid in match_frame(new_labels, preds_by_frame.get(frame, []), gate).items():
            pairs[(frame, lid)] = (frame, pid)
    return Matching(pairs), apply_changes(targets, changes)
