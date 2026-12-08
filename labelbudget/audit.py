"""Measure label misses with a blind audit, and check whether a verdict survives them.

An audit is a careful re-label of a random sample of frames, done without
seeing the existing labels. Comparing it with the labels gives the share of
real objects missing from the labels (m). Comparing it with the model's
predictions gives the share of those misses that the model missed too (q).

If the model's true recall in a slice is r, the recall measured against the
labels is (r - (1 - q) * m) / (1 - m), so the true recall can be recovered as
r = measured * (1 - m) + (1 - q) * m. The range reported below plugs the ends
of the 95% intervals for m and q into that formula.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import List, Optional, Sequence, Tuple

from .checks import Check
from .match import Gate, Matching, match
from .records import Box
from .stats import wilson_interval


@dataclass
class AuditResult:
    check: Check
    frames: int            # frames in the audit sample
    audited: int           # audited objects in the check's slice
    label_misses: int      # audited objects with no matching label
    shared_misses: int     # label misses the model also missed
    measured: float        # the check's metric on the full labels
    measured_counts: Tuple[int, int]

    @property
    def miss_rate(self) -> float:
        return self.label_misses / self.audited

    @property
    def miss_ci(self) -> Tuple[float, float]:
        return wilson_interval(self.label_misses, self.audited)

    @property
    def overlap(self) -> Optional[float]:
        return self.shared_misses / self.label_misses if self.label_misses else None

    @property
    def overlap_ci(self) -> Optional[Tuple[float, float]]:
        return wilson_interval(self.shared_misses, self.label_misses) if self.label_misses else None

    def as_overlap_knob(self) -> Optional[float]:
        """The --overlap value (share placed on model misses, the rest at random) that matches q.

        q also counts random misses that hit model misses by chance: in expectation
        q = o + (1 - o) * (1 - R), with R the recall measured on the labels. Recall checks only.
        """
        if self.overlap is None or self.check.metric != "recall" or self.measured <= 0:
            return None
        return min(1.0, max(0.0, (self.overlap + self.measured - 1) / self.measured))

    def corrected_recall(self) -> Optional[Tuple[float, float, float]]:
        """(estimate, low, high) of the true recall, or None for non-recall checks.

        With no misses found, the overlap is unknown, so the range allows any overlap.
        """
        if self.check.metric != "recall":
            return None

        def fix(m: float, q: float) -> float:
            return self.measured * (1 - m) + (1 - q) * m

        q_range = self.overlap_ci or (0.0, 1.0)
        corners = [fix(m, q) for m, q in product(self.miss_ci, q_range)]
        estimate = fix(self.miss_rate, self.overlap if self.overlap is not None else 1.0)
        return estimate, min(corners), max(corners)

    def verdict(self) -> str:
        """Does the verdict on the labels survive the audited label misses?"""
        corrected = self.corrected_recall()
        if corrected is None:
            return "audit measured; correction applies to recall checks only"
        _, low, high = corrected
        passes_now = self.check.passes(self.measured)
        if self.check.passes(low) == self.check.passes(high) == passes_now:
            return "verdict holds"
        if self.check.passes(low) == self.check.passes(high) != passes_now:
            return f"verdict flips: the {'PASS' if passes_now else 'FAIL'} comes from label errors"
        return "uncertain: the corrected range straddles the bar; audit more frames"


def audit_check(check: Check, labels: Sequence[Box], preds: Sequence[Box], audit: Sequence[Box],
                gate: Gate = Gate(), matching: Optional[Matching] = None) -> AuditResult:
    """Compare a blind audit with the labels and predictions for one check.

    Pass `matching` (match(labels, preds, gate)) to reuse it across many audits of the same labels.
    """
    frames = {a.frame for a in audit}
    if not frames:
        raise ValueError("the audit file is empty")
    audited = [a for a in audit if check.slice.contains(a)]
    if not audited:
        raise ValueError(f"check {check.name!r}: no audited objects in its slice")
    def in_frames(boxes: Sequence[Box]) -> List[Box]:
        return [b for b in boxes if b.frame in frames]

    # The audit plays the answer key here: whatever it has that the labels lack is a label miss.
    found_in_labels = match(audit, in_frames(labels), gate).matched_labels
    found_by_model = match(audit, in_frames(preds), gate).matched_labels
    misses: List[Box] = [a for a in audited if a.key not in found_in_labels]
    shared = [a for a in misses if a.key not in found_by_model]
    num, den = check.counts(labels, preds, matching if matching is not None else match(labels, preds, gate))
    if den == 0:
        raise ValueError(f"check {check.name!r}: nothing in the slice to score")
    return AuditResult(check=check, frames=len(frames), audited=len(audited),
                       label_misses=len(misses), shared_misses=len(shared),
                       measured=num / den, measured_counts=(num, den))


def format_audit(result: AuditResult) -> str:
    check = result.check
    lo, hi = result.miss_ci
    lines = [
        f"{check.name}: {check.requirement()}",
        f"  on the current labels: {check.metric} {result.measured:.3f} = "
        f"{result.measured_counts[0]}/{result.measured_counts[1]} -> "
        f"{'PASS' if check.passes(result.measured) else 'FAIL'}",
        f"  blind audit: {result.audited} objects in the slice across {result.frames} frames; "
        f"{result.label_misses} missing from the labels "
        f"({100 * result.miss_rate:.1f}%, 95% CI {100 * lo:.1f}-{100 * hi:.1f}%)",
    ]
    if result.overlap is not None:
        qlo, qhi = result.overlap_ci
        knob = result.as_overlap_knob()
        lines.append(f"  of those, {result.shared_misses} were also missed by the model "
                     f"(q {result.overlap:.2f}, 95% CI {qlo:.2f}-{qhi:.2f})"
                     + (f"; as --overlap for check/need: {knob:.2f}" if knob is not None else ""))
    corrected = result.corrected_recall()
    if corrected is not None:
        est, low, high = corrected
        lines.append(f"  recall corrected for the audited misses: {est:.3f} (range {low:.3f}-{high:.3f})")
    lines.append(f"  gate: {result.verdict()}")
    return "\n".join(lines)
