"""Plan an auto-label review: the label quality it leaves, and whether a recall check survives it.

Evaluation labels can be drafted by an auto-labeller and then reviewed by
people. This is a closed-form planning model for one slice. Every input is an
assumption you choose; nothing here is measured. Use `audit` to measure.

Inputs, each between 0 and 1:

  true_recall  r    the model's recall in the slice on complete labels
  auto_recall  a    share of the slice's real objects that the draft contains
  shared       s    how much the draft's misses line up with the model's misses:
                    a share s of them are objects the model also missed, and the
                    rest fall at random (the overlap knob in label_errors.py).
                    0 means independent blind spots; 1 means the same ones.
  catch        c    share of the draft's misses that review adds back (with
                    hard_ratio below 1: of the misses on objects the model found)
  hard_ratio   h    how well review finds the draft's misses on objects the model
                    also missed, relative to the others: it adds back h*c of
                    those. 1 means just as well; below 1, they are harder to
                    find, as small and distant objects tend to be.

The draft misses k = 1 - a of the objects. Of those, ks = min(s*k, 1 - r) are
model misses by construction, and the other k - ks fall at random over the
remaining 1 - ks objects, of which 1 - r - ks are model misses. So a share

    q0 = (ks + (k - ks) * (1 - r - ks) / (1 - ks)) / k

of the draft's misses are model misses: A = q0*k of the objects, and B = k - A
are misses on objects the model found. Review leaves A(1 - h*c) + B(1 - c) = m
of the objects unlabelled, a share q of them model misses, and the recall the
check sees is

    measured = (r - B(1 - c)) / (1 - m) = (r - (1 - q) * m) / (1 - m)

which is the identity audit.py inverts to correct a measured recall. Measured
recall is above r whenever the remaining misses lean towards model misses
(q > 1 - r), so a failing model can pass. It is a ratio of two linear functions
of c, so it moves one way as c grows and crosses the bar t at most once, at

    c* = (t(1 - k) - r + B) / (B(1 - t) - t*h*A)

With h = 1, review keeps q at q0 and c* = 1 - m*/k, where m* = (t - r)/(q0 + t - 1)
is the miss share at which the check flips. With h below 1, review filters out
the misses the model found and leaves the silent ones, so q grows with c. Even
catching every other miss, review then leaves A(1 - h) missing, which keeps a
FAIL right only if h > 1 - (1 - r/t)/A. Below that no catch rate keeps the verdict
right, and a draft whose misses fall at random can end in a false PASS that it
did not have before review.

How shared must the blind spots be? Measured recall grows with q0, and q0 grows
with s, so for a failing model the wrong PASSes are the values of s from some
threshold up. Setting measured = t gives the q0 at the threshold,

    q0* = (t - r + k(1 - c)(1 - t)) / (k(1 - c) + t*k*c*(1 - h))

and inverting the formula for q0 above gives s* = (q0* - (1 - r)) / (r - k + q0* * k).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from .need import Need, miss_budget, pct

# Measured recall is a ratio of sums, so rounding can put a value that meets the bar exactly in the math a
# hair below it: true recall 0.95 with independent blind spots gives 0.9499999999999998 against 0.95.
# A value this close to the bar counts as on it. docs/lb.js does the same.
BAR_SLACK = 1e-9


def _unit(name: str, value: float, *, low_open: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number, got {value!r}")
    if not (0 < value <= 1 if low_open else 0 <= value <= 1):
        raise ValueError(f"{name} must be {'above 0 and at most' if low_open else 'between 0 and'} 1, got {value!r}")
    return float(value)


def draft_q(true_recall: float, auto_recall: float, shared: float) -> Optional[float]:
    """q0: the share of the draft's misses that the model also missed (None if the draft misses nothing).

    This is a q like the one `audit` measures, not the --overlap knob: it also counts random misses
    that hit model misses by chance.
    """
    r = _unit("true_recall", true_recall)
    k = 1.0 - _unit("auto_recall", auto_recall, low_open=True)
    s = _unit("shared", shared)
    if k <= 0:
        return None
    model_misses = 1.0 - r
    ks = min(s * k, model_misses)
    rest = k - ks
    at_random = rest * (model_misses - ks) / (1.0 - ks) if ks < 1 else 0.0
    return (ks + at_random) / k


def measured_recall(true_recall: float, miss_rate: float, q: float) -> float:
    """Recall against labels that miss a share m of real objects, a share q of them model misses."""
    r = _unit("true_recall", true_recall)
    m = _unit("miss_rate", miss_rate)
    q = _unit("q", q)
    if m >= 1:
        raise ValueError("miss_rate must be below 1: with no labels there is nothing to score")
    return (r - (1.0 - q) * m) / (1.0 - m)


def flip_miss_rate(true_recall: float, q: float, minimum: float) -> Optional[float]:
    """m*: the label-miss share at which measured recall crosses the bar, or None if it never does."""
    r = _unit("true_recall", true_recall)
    q = _unit("q", q)
    t = _unit("min", minimum)
    if r < t:   # a FAIL turns into a false PASS only if misses lean towards model misses
        if q <= 1.0 - r:
            return None
        return (t - r) / (q + t - 1.0)
    if q >= 1.0 - r:  # a PASS turns into a false FAIL only if misses lean towards model hits
        return None
    return (r - t) / (1.0 - q - t)


@dataclass(frozen=True)
class ReviewPlan:
    true_recall: float
    auto_recall: float
    shared: float
    catch: float
    minimum: float
    hard_ratio: float = 1.0

    def __post_init__(self) -> None:
        _unit("true_recall", self.true_recall)
        _unit("auto_recall", self.auto_recall, low_open=True)
        _unit("shared", self.shared)
        _unit("catch", self.catch)
        _unit("min", self.minimum)
        _unit("hard_ratio", self.hard_ratio)

    @property
    def draft_miss_rate(self) -> float:
        return 1.0 - self.auto_recall

    @property
    def draft_q(self) -> Optional[float]:
        return draft_q(self.true_recall, self.auto_recall, self.shared)

    def _left(self, catch: float) -> Tuple[float, float]:
        """(misses on model misses, misses on objects the model found) left after review, as shares."""
        q0 = self.draft_q
        if q0 is None:
            return 0.0, 0.0
        k = self.draft_miss_rate
        return q0 * k * (1.0 - self.hard_ratio * catch), (1.0 - q0) * k * (1.0 - catch)

    def _measured(self, catch: float) -> float:
        hard, easy = self._left(catch)
        value = (self.true_recall - easy) / (1.0 - hard - easy)
        if abs(value - self.minimum) <= BAR_SLACK:
            return self.minimum
        return min(1.0, max(0.0, value))   # rounding can also put it a hair below 0 when true recall is 0

    @property
    def miss_rate(self) -> float:
        """m: share of the slice's real objects still missing after review."""
        return sum(self._left(self.catch))

    @property
    def q(self) -> Optional[float]:
        """Share of the misses left after review that the model also missed (None if none are left)."""
        hard, easy = self._left(self.catch)
        return hard / (hard + easy) if hard + easy > 0 else None

    @property
    def label_recall(self) -> float:
        return 1.0 - self.miss_rate

    @property
    def measured(self) -> float:
        return self._measured(self.catch)

    @property
    def truly_passes(self) -> bool:
        return self.true_recall >= self.minimum

    @property
    def seen_passes(self) -> bool:
        return self.measured >= self.minimum

    @property
    def verdict_right(self) -> bool:
        return self.truly_passes == self.seen_passes

    def catch_rule(self) -> Tuple[str, Optional[float]]:
        """How the catch rate (at this hard ratio) decides whether the verdict is right.

        ("nothing", None)  the draft misses nothing
        ("any", None)      every catch rate, even 0, keeps the verdict right
        ("at_least", c)    review must catch at least c of the draft's misses
        ("at_most", c)     catching more than c makes the verdict wrong: review removes the misses
                           the model found and leaves the ones it also missed
        ("none", None)     no catch rate keeps the verdict right
        """
        if self.draft_q is None:
            return "nothing", None
        t = self.minimum
        right0 = (self._measured(0.0) >= t) == self.truly_passes
        right1 = (self._measured(1.0) >= t) == self.truly_passes
        if right0 and right1:
            return "any", None
        if not right0 and not right1:
            return "none", None
        k = self.draft_miss_rate
        hard, easy = self._left(0.0)  # A and B in the module docstring
        slope = easy * (1.0 - t) - t * self.hard_ratio * hard
        c = (t * (1.0 - k) - self.true_recall + easy) / slope if slope else 0.0
        return ("at_least" if right1 else "at_most"), min(1.0, max(0.0, c))

    def min_hard_ratio(self) -> Optional[float]:
        """The hard ratio above which catching every miss review can find keeps the verdict right.

        None when no hard ratio is needed: the draft misses nothing, or the model truly passes (in this
        model a true PASS is never flipped, because the draft's misses never lean towards model hits).
        """
        if self.draft_q is None or self.truly_passes:
            return None
        hard, _ = self._left(0.0)
        return max(0.0, 1.0 - (1.0 - self.true_recall / self.minimum) / hard)

    def min_shared(self) -> Optional[float]:
        """The smallest `shared` at which this review ends in a wrong PASS, everything else as given.

        0.0 when even independent blind spots do, and None when no value does: the model truly passes,
        the draft misses nothing, or the review leaves too few misses. Measured recall grows with
        `shared`, so the wrong PASSes are exactly the values from here up.
        """
        if self.truly_passes or self.draft_q is None:
            return None
        r, t, k, c, h = self.true_recall, self.minimum, self.draft_miss_rate, self.catch, self.hard_ratio

        def passes(shared: float) -> bool:
            return ReviewPlan(r, self.auto_recall, shared, c, t, h).seen_passes

        if passes(0.0):
            return 0.0
        if not passes(1.0):
            return None
        q_star = (t - r + k * (1.0 - c) * (1.0 - t)) / (k * (1.0 - c) + t * k * c * (1.0 - h))
        s = (q_star - (1.0 - r)) / (r - k + q_star * k)
        return min(1.0, max(0.0, s))

    def owner_need(self) -> Optional[Need]:
        """What `need` says from the measured value alone, without knowing the truth."""
        return miss_budget("recall", self.measured, self.minimum)


def describe(plan: ReviewPlan, confidence: float = 0.95) -> List[str]:
    """Plain-language lines for the `review` command."""
    q0 = plan.draft_q
    h = plan.hard_ratio
    lines = [
        f"Draft: the auto-labeller misses {pct(plan.draft_miss_rate)} of the real objects in the slice"
        + (f"; {pct(q0)} of those are objects the model also missed." if q0 is not None else "."),
    ]
    if h == 1:
        caught = f"catches {100 * plan.catch:g}% of the draft's misses"
    else:
        caught = (f"catches {100 * plan.catch:g}% of the draft's misses on objects the model found and "
                  f"{100 * h * plan.catch:.3g}% of those on objects it also missed")
    left = f"After review ({caught}): {pct(plan.miss_rate)} still missing, so label recall is {pct(plan.label_recall)}"
    if h != 1 and plan.q is not None:
        left += f"; {pct(plan.q)} of what is still missing are objects the model also missed"
    lines.append(left + ".")
    seen = "PASS" if plan.seen_passes else "FAIL"
    truth = "PASS" if plan.truly_passes else "FAIL"
    if plan.verdict_right:
        lines.append(f"Recall the check sees: {plan.measured:.3f} (true {plan.true_recall:.3f}) -> {seen}, "
                     f"which is right.")
    else:
        lines.append(f"Recall the check sees: {plan.measured:.3f} (true {plan.true_recall:.3f}) -> {seen}, "
                     f"which is wrong: on complete labels it would {truth}.")
    kind, c = plan.catch_rule()
    found = "of the draft's misses" if h == 1 else "of the draft's misses on objects the model found"
    if kind == "nothing":
        lines.append("The draft misses nothing, so there is nothing for review to catch.")
    elif kind == "any":
        lines.append("Any catch rate keeps the verdict right, even no review at all.")
    elif kind == "at_least":
        also = "" if h == 1 else f" (and so {100 * h * c:.1f}% of those the model also missed)"
        lines.append(f"Review must catch at least {100 * c:.1f}% {found}{also} for the verdict to stay right.")
    else:
        h_min = plan.min_hard_ratio()
        need_h = (f"To fix it, review must find the misses the model also missed better: --hard-ratio "
                  f"above {h_min:.2f}, so that catching every other miss also catches more than "
                  f"{100 * h_min:.1f}% of those.")
        if kind == "at_most":
            lines.append(f"Catching {100 * c:.1f}% or more {found} makes the verdict wrong: review removes "
                         f"those and leaves the misses the model also missed, which raise measured recall. "
                         + need_h)
        else:
            lines.append("No catch rate keeps the verdict right: review leaves too many of the misses the model "
                         "also missed. " + need_h)
    if not plan.truly_passes and q0 is not None:
        s_min = plan.min_shared()
        if s_min is None:
            lines.append("Blind spots: with this review, no value of --shared ends in a wrong PASS.")
        elif s_min == 0:
            lines.append("Blind spots: with this review, even independent misses (--shared 0) end in a wrong PASS.")
        else:
            lines.append(f"Blind spots: with this review, the verdict goes wrong once --shared reaches {s_min:.2f} "
                         f"(here it is {plan.shared:g}).")
    need = plan.owner_need()
    if need is not None and need.passes:
        n = need.audit_objects(confidence)
        trust = "met" if plan.label_recall >= need.required_label_recall else "NOT met"
        lines.append(f"From the measured value alone, `need` says a PASS at {plan.measured:.3f} needs label "
                     f"recall >= {pct(need.required_label_recall)} in the slice ({trust} here)"
                     + (f"; zero misses in a blind audit of {n} objects would show it." if n else "."))
    return lines
