"""Dependency-free SVG charts: a budget sweep (one panel per metric, one line per overlap), and
the log-replay report's missing-label sweep (one panel per check, one line per placement)."""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Union
from xml.sax.saxutils import escape

from .budget import Budget

# Categorical slots in fixed order (light, dark); validated for colour-vision deficiency.
SERIES = [("#257de0", "#338ced"), ("#f47230", "#e76624"), ("#00b894", "#00a888")]

STYLE = """
  .lb { --surface:#ffffff; --ink:#191919; --ink2:#666666; --grid:#e7e7e7; --axis:#c2c2c2;
        --s0:%s; --s1:%s; --s2:%s; font-family: system-ui, -apple-system, "Segoe UI", sans-serif; }
  @media (prefers-color-scheme: dark) {
    .lb { --surface:#191919; --ink:#efefef; --ink2:#9c9c9c; --grid:#303030; --axis:#474747;
          --s0:%s; --s1:%s; --s2:%s; }
  }
  .bg { fill: var(--surface); }
  .title { fill: var(--ink); font-size: 16px; font-weight: 600; }
  .sub, .tick, .axis-title, .legend { fill: var(--ink2); font-size: 12px; }
  .tick { font-variant-numeric: tabular-nums; }
  .label { fill: var(--ink); font-size: 12px; }
  .panel-title { fill: var(--ink); font-size: 13px; font-weight: 600; }
  .grid { stroke: var(--grid); stroke-width: 1; }
  .axis { stroke: var(--axis); stroke-width: 1; }
  .bar { stroke: var(--ink); stroke-width: 1; stroke-dasharray: 4 3; }
  .line { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
  .dot { stroke: var(--surface); stroke-width: 2; }
""" % (tuple(light for light, _ in SERIES) + tuple(dark for _, dark in SERIES))


def series_name(overlap: float, error: str = "drop") -> str:
    """Short name for a line's end label (the legend names the error type)."""
    what = "misses" if error == "drop" else "errors"
    if overlap == 0:
        return f"random {what}"
    if overlap == 1:
        return f"{what} on model misses"
    return f"{100 * overlap:g}% on model misses"


def legend_name(overlap: float, error: str = "drop") -> str:
    what = "label misses" if error == "drop" else f"{error} errors"
    if overlap == 0:
        return f"{what} at random"
    if overlap == 1:
        return f"{what} on objects the model also missed"
    return f"{100 * overlap:g}% of {what} on model misses, rest at random"


def _slots(overlaps: Sequence[float]) -> List[int]:
    """Colour slot of each line. Colour follows the series, not its position in the list: misses at
    random are always slot 0 and misses on model misses slot 1, as on the page; any other overlap
    takes a free slot, in order."""
    fixed = {0.0: 0, 1.0: 1}
    taken = {fixed[o] for o in overlaps if o in fixed}
    free = [i for i in range(len(SERIES)) if i not in taken]
    slots = []
    for o in overlaps:
        slots.append(fixed[o] if o in fixed else free.pop(0))
    return slots


def _nice_range(lo: float, hi: float):
    for step in (0.02, 0.05, 0.1, 0.2):
        if (hi - lo) / step <= 8:
            break
    lo_t = math.floor(lo / step + 1e-9) * step
    hi_t = math.ceil(hi / step - 1e-9) * step
    if hi_t - lo_t < step:
        hi_t = lo_t + step
    ticks = []
    v = lo_t
    while v <= hi_t + 1e-9:
        ticks.append(round(v, 6))
        v += step
    return lo_t, hi_t, ticks


def budget_svg(budgets: Union[Budget, Sequence[Budget]], overlaps: Sequence[float],
               title: Optional[str] = None, subtitle: str = "") -> str:
    """Render a sweep as a static SVG (light and dark aware).

    Pass several budgets to draw each check's pass bar and flip point on its
    own metric's panel; they must share a slice and error type, so the
    planted errors (and therefore the lines) are identical.
    """
    budgets = [budgets] if isinstance(budgets, Budget) else list(budgets)
    budget = budgets[0]
    title = budget.check.requirement() if title is None else title
    if not budget.cells:
        raise ValueError("nothing to plot: the sweep has no cells")
    if len(overlaps) > len(SERIES):
        raise ValueError(f"a chart can show at most {len(SERIES)} overlaps, got {len(overlaps)}")
    for other in budgets[1:]:
        if other.check.slice != budget.check.slice or other.error != budget.error:
            raise ValueError("a chart can combine checks only if they share a slice and error type")
    owner: Dict[str, Budget] = {}
    for b in budgets:
        owner.setdefault(b.check.metric, b)
    bars = {m: b.check.threshold for m, b in owner.items()}
    overlaps = list(overlaps)
    slot = _slots(overlaps)
    error = budget.error
    # a metric with no finite value anywhere (e.g. no predictions in the slice) gets no panel
    metrics = [m for m in budget.cells[0].means
               if any(not math.isnan(c.means[m]) for c in budget.cells if c.overlap in overlaps)]
    if not metrics:
        raise ValueError("nothing to plot: no metric has a value in the slice")
    rates = sorted({c.rate for c in budget.cells})
    cell = {(c.overlap, c.rate): c for c in budget.cells}

    width, left, right = 760, 64, 196
    plot_w = width - left - right
    legend, lx, ly = [], left, 70  # legend items: a short line key beside ink-coloured text, wrapping rows
    for i, o in enumerate(overlaps):
        label = legend_name(o, error)
        span = 24 + 7 * len(label)
        if lx > left and lx + span > width - 16:
            lx, ly = left, ly + 18
        legend.append((slot[i], label, lx, ly))
        lx += span + 28
    top0, panel_h, gap = 122 + (ly - 70), 150, 62
    height = top0 + len(metrics) * panel_h + (len(metrics) - 1) * gap + 46
    x_max = max(rates) or 1.0

    def px(rate: float) -> float:
        return left + plot_w * rate / x_max

    out: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="lb" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="lb-title lb-desc">',
        f'<title id="lb-title">{escape(title)}</title>',
        f'<desc id="lb-desc">{escape(_describe(owner, overlaps, metrics, rates, cell))}</desc>',
        f"<style>{STYLE}</style>",
        f'<rect class="bg" width="{width}" height="{height}" rx="8"/>',
        f'<text class="title" x="{left}" y="30">{escape(title)}</text>',
    ]
    if subtitle:
        out.append(f'<text class="sub" x="{left}" y="50">{escape(subtitle)}</text>')
    for i, label, lx, ly in legend:
        out.append(f'<line class="line" x1="{lx}" y1="{ly}" x2="{lx + 18}" y2="{ly}" style="stroke:var(--s{i})"/>')
        out.append(f'<text class="legend" x="{lx + 24}" y="{ly + 4}">{escape(label)}</text>')

    for p, metric in enumerate(metrics):
        top = top0 + p * (panel_h + gap)
        values = [cell[(o, r)].means[metric] for o in overlaps for r in rates
                  if not math.isnan(cell[(o, r)].means[metric])]
        if metric in bars:
            values.append(bars[metric])
        lo, hi, ticks = _nice_range(min(values), max(values))

        def py(v: float, top=top, lo=lo, hi=hi) -> float:
            return top + panel_h * (1 - (v - lo) / (hi - lo))

        out.append(f'<text class="panel-title" x="{left}" y="{top - 12}">Measured {escape(metric)}</text>')
        for t in ticks:
            y = py(t)
            out.append(f'<line class="grid" x1="{left}" y1="{y:.1f}" x2="{left + plot_w}" y2="{y:.1f}"/>')
            out.append(f'<text class="tick" x="{left - 8}" y="{y + 4:.1f}" text-anchor="end">{t:.2f}</text>')
        out.append(f'<line class="axis" x1="{left}" y1="{top + panel_h}" x2="{left + plot_w}" '
                   f'y2="{top + panel_h}"/>')
        taken: List[float] = []  # y positions of the right-hand labels in this panel
        if metric in bars:
            y = py(bars[metric])
            out.append(f'<line class="bar" x1="{left}" y1="{y:.1f}" x2="{left + plot_w}" y2="{y:.1f}"/>')
            out.append(f'<text class="label" x="{left + plot_w + 10}" y="{y + 4:.1f}">'
                       f'pass bar {bars[metric]:.2f}</text>')
            taken.append(y + 4)
        for i, o in enumerate(overlaps):
            finite = [r for r in rates if not math.isnan(cell[(o, r)].means[metric])]
            if not finite:
                continue
            pts = [(px(r), py(cell[(o, r)].means[metric])) for r in finite]
            out.append('<polyline class="line" style="stroke:var(--s%d)" points="%s"/>'
                       % (slot[i], " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)))
            x_end, y_end = pts[-1]
            out.append(f'<circle class="dot" cx="{x_end:.1f}" cy="{y_end:.1f}" r="4" '
                       f'style="fill:var(--s{slot[i]})"/>')
            end_value = cell[(o, finite[-1])].means[metric]
            label_y = y_end + 4
            for _ in range(len(taken) + 1):  # step away from labels already placed nearby
                clash = next((t for t in taken if abs(t - label_y) < 14), None)
                if clash is None:
                    break
                label_y = clash + 14 if label_y >= clash else clash - 14
            taken.append(label_y)
            out.append(f'<text class="label" x="{x_end + 10:.1f}" y="{label_y:.1f}">'
                       f'{escape(series_name(o, error))} {end_value:.3f}</text>')
            flip = owner[metric].flip_rate(o) if metric in owner else None
            if flip is not None:
                flip_cell = next(c for c in owner[metric].cells if c.overlap == o and c.rate == flip)
                fx, fy = px(flip), py(cell[(o, flip)].means[metric])
                out.append(f'<circle class="dot" cx="{fx:.1f}" cy="{fy:.1f}" r="5" '
                           f'style="fill:var(--s{slot[i]})"/>')
                verdict = "PASS" if flip_cell.majority_passes() else "FAIL"
                before = cell[(o, rates[max(0, rates.index(flip) - 1)])].means[metric]
                rising = cell[(o, flip)].means[metric] >= before
                # put the note in the empty corner beside the dot, never across the line
                anchor, tx = ("end", fx - 8) if rising else ("start", fx + 10)
                out.append(f'<text class="label" x="{tx:.1f}" y="{fy - 12:.1f}" text-anchor="{anchor}">'
                           f'{verdict} from {100 * flip:.1f}%</text>')

    bottom = top0 + len(metrics) * panel_h + (len(metrics) - 1) * gap
    step = 0.01 if x_max <= 0.1 else 0.05
    t = 0.0
    while t <= x_max + 1e-9:
        out.append(f'<text class="tick" x="{px(t):.1f}" y="{bottom + 18}" text-anchor="middle">{100 * t:g}%</text>')
        t = round(t + step, 6)
    out.append(f'<text class="axis-title" x="{left + plot_w / 2:.1f}" y="{bottom + 38}" '
               f'text-anchor="middle">{escape(_axis_title(error))}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def _axis_title(error: str) -> str:
    if error == "drop":
        return "share of the slice's labels missing"
    return f"share of the slice's labels with a planted {error} error"


def _describe(owner: Dict[str, Budget], overlaps, metrics, rates, cell) -> str:
    """Text alternative for screen readers: every line's start and end, and every check's flip points."""
    first_budget = next(iter(owner.values()))
    error = first_budget.error
    parts = []
    for o in overlaps:
        first, last = cell[(o, rates[0])], cell[(o, rates[-1])]
        for m in metrics:
            parts.append(f"{series_name(o, error)}: {m} {first.means[m]:.3f} at {100 * rates[0]:g}% "
                         f"to {last.means[m]:.3f} at {100 * rates[-1]:g}%.")
    for metric, budget in owner.items():
        parts.append(f"{budget.check.name}: {budget.check.requirement()}.")
        for o in overlaps:
            flip = budget.flip_rate(o)
            parts.append(f"{series_name(o, error)}: verdict flips at {100 * flip:.1f}%." if flip is not None
                         else f"{series_name(o, error)}: verdict never flips.")
    return " ".join(parts)


REPLAY_TITLE = "Which missing labels hide failures depends on the test"
REPLAY_CHECKS = (("following", "Following check"), ("hazard", "Hazard check"))
# (placement, end label, legend entry)
REPLAY_PLACEMENTS = (("random", "at random", "labels missing at random"),
                     ("lane_changers", "lane changers first", "labels of lane-changing vehicles missing first"))


def replay_svg(report: Dict, title: str = REPLAY_TITLE, subtitle: str = "") -> str:
    """The `replay` report's sweep as a static SVG: for each check, the share of its real failures
    that pass once labels are missing, against the share of labels missing, for each placement.

    `report` is the dictionary `replay.report()` returns. The rates go on a log axis, as on the page,
    which keeps the low rates readable. A rate of 0 has no place on a log axis; with one in the
    report the rates are spaced evenly instead, and the axis title says so.
    """
    panels = []
    for key, name in REPLAY_CHECKS:
        rows = report[key]["misses"]
        series = [(label, sorted((r["rate"], r["hidden_share"]) for r in rows if r["placement"] == placement))
                  for placement, label, _ in REPLAY_PLACEMENTS]
        if any(points for _, points in series):
            panels.append((name, report[key]["fail"], series))
    rates = sorted({rate for _, _, series in panels for _, points in series for rate, _ in points})
    if not panels or not rates:
        raise ValueError("nothing to plot: the report has no rows with labels missing")

    width, left, right = 760, 64, 196
    plot_w = width - left - right
    top0, panel_h, gap = 122, 150, 62
    height = top0 + len(panels) * panel_h + (len(panels) - 1) * gap + 46

    log_axis = len(rates) > 1 and rates[0] > 0

    def px(rate: float) -> float:
        if len(rates) == 1:
            return left + plot_w * 0.5
        if log_axis:
            lo, hi = math.log(rates[0]), math.log(rates[-1])
            return left + plot_w * (math.log(rate) - lo) / (hi - lo)
        return left + plot_w * rates.index(rate) / (len(rates) - 1)

    described = []
    for name, fail, series in panels:
        for label, points in series:
            if points:
                described.append(f"{name}, labels missing {label}: {100 * points[0][1]:.1f}% of its {fail:,} real "
                                 f"failures hidden at {100 * points[0][0]:g}% missing, "
                                 f"{100 * points[-1][1]:.1f}% at {100 * points[-1][0]:g}%.")
    out: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="lb" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="lbr-title lbr-desc">',
        f'<title id="lbr-title">{escape(title)}</title>',
        f'<desc id="lbr-desc">{escape(" ".join(described))}</desc>',
        f"<style>{STYLE}</style>",
        f'<rect class="bg" width="{width}" height="{height}" rx="8"/>',
        f'<text class="title" x="{left}" y="30">{escape(title)}</text>',
    ]
    if subtitle:
        out.append(f'<text class="sub" x="{left}" y="50">{escape(subtitle)}</text>')
    lx = left
    for i, (_, _, text) in enumerate(REPLAY_PLACEMENTS):
        out.append(f'<line class="line" x1="{lx}" y1="70" x2="{lx + 18}" y2="70" style="stroke:var(--s{i})"/>')
        out.append(f'<text class="legend" x="{lx + 24}" y="74">{escape(text)}</text>')
        lx += 24 + 7 * len(text) + 28

    ticks = (0.0, 0.25, 0.5, 0.75, 1.0)
    for p, (name, fail, series) in enumerate(panels):
        top = top0 + p * (panel_h + gap)

        def py(v: float, top=top) -> float:
            return top + panel_h * (1 - v)

        out.append(f'<text class="panel-title" x="{left}" y="{top - 12}">'
                   f'{escape(name)}: share of its {fail:,} real failures that now pass</text>')
        for t in ticks:
            y = py(t)
            out.append(f'<line class="grid" x1="{left}" y1="{y:.1f}" x2="{left + plot_w}" y2="{y:.1f}"/>')
            out.append(f'<text class="tick" x="{left - 8}" y="{y + 4:.1f}" text-anchor="end">{100 * t:g}%</text>')
        out.append(f'<line class="axis" x1="{left}" y1="{top + panel_h}" x2="{left + plot_w}" '
                   f'y2="{top + panel_h}"/>')
        taken: List[float] = []
        ends = sorted(((points[-1][1], i, label, points) for i, (label, points) in enumerate(series) if points),
                      reverse=True)   # place the end labels from the top line down
        for _, i, label, points in ends:
            pts = [(px(rate), py(share)) for rate, share in points]
            out.append('<polyline class="line" style="stroke:var(--s%d)" points="%s"/>'
                       % (i, " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)))
            for x, y in pts:
                out.append(f'<circle class="dot" cx="{x:.1f}" cy="{y:.1f}" r="4" style="fill:var(--s{i})"/>')
            x_end, y_end = pts[-1]
            label_y = y_end + 4
            for _ in range(len(taken) + 1):
                clash = next((t for t in taken if abs(t - label_y) < 14), None)
                if clash is None:
                    break
                label_y = clash + 14
            taken.append(label_y)
            out.append(f'<text class="label" x="{x_end + 10:.1f}" y="{label_y:.1f}">'
                       f'{escape(label)} {100 * points[-1][1]:.1f}%</text>')

    bottom = top0 + len(panels) * panel_h + (len(panels) - 1) * gap
    for rate in rates:
        out.append(f'<text class="tick" x="{px(rate):.1f}" y="{bottom + 18}" text-anchor="middle">'
                   f'{100 * rate:g}%</text>')
    out.append(f'<text class="axis-title" x="{left + plot_w / 2:.1f}" y="{bottom + 38}" '
               f'text-anchor="middle">share of labels missing{" (log scale)" if log_axis else " (evenly spaced)"}'
               f'</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"
