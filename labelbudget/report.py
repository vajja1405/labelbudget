"""Plain-text and JSON reports for budget sweeps."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Dict, Optional, Sequence

from . import __version__
from .budget import Budget, Cell
from .need import Need, pct, where_misses_land

SCHEMA_VERSION = 1


def _pct1(x: Optional[float]) -> str:
    return "none" if x is None else f"{100 * x:.1f}%"


def _verdict(cell: Cell) -> str:
    word = "TIE" if cell.tied() else "PASS" if cell.majority_passes() else "FAIL"
    if 0 < cell.passes < cell.trials:
        word += f" ({cell.passes}/{cell.trials} pass)"
    return word


def _fmt(x: float) -> str:
    return "  n/a" if math.isnan(x) else f"{x:.3f}"


def format_budget(budget: Budget, overlaps: Sequence[float]) -> str:
    check = budget.check
    metrics = list(budget.cells[0].means) if budget.cells else [check.metric]
    num, den = budget.clean_counts
    lo, hi = budget.ci95
    lines = [
        f"{check.name}: {check.requirement()}",
        f"  clean labels: {check.metric} {budget.clean_value:.3f} = {num}/{den} "
        f"(95% CI {lo:.3f}-{hi:.3f}) -> {'PASS' if budget.clean_passes else 'FAIL'}",
        f"  planted error: {budget.error}; cells show mean {'/'.join(metrics)} in the slice "
        f"over {budget.cells[0].trials if budget.cells else 0} trials",
        "",
    ]
    flips = {o: budget.flip_rate(o) for o in overlaps}
    rates = sorted({c.rate for c in budget.cells})
    by_key: Dict[tuple, Cell] = {(c.overlap, c.rate): c for c in budget.cells}
    rows = []
    for rate in rates:
        row = [f"{rate:.3f}", str(by_key[(overlaps[0], rate)].corrupted)]
        for o in overlaps:
            cell = by_key[(o, rate)]
            mark = " <- flips" if flips[o] == rate else ""
            row.append("/".join(_fmt(cell.means[m]) for m in metrics) + "  " + _verdict(cell) + mark)
        rows.append(row)
    header = ["rate", "labels"] + [f"overlap {o:g}" for o in overlaps]
    widths = [max(len(r[i]) for r in rows + [header]) for i in range(len(header))]
    for row in [header] + rows:
        left = f"  {row[0]:>{widths[0]}}  {row[1]:>{widths[1]}}"
        lines.append((left + "".join(f" | {cell:<{w}}" for cell, w in zip(row[2:], widths[2:]))).rstrip())
    lines.append("")
    lines.append("  simulated flip point (lowest swept rate where most trials change verdict): " + "; ".join(
        f"overlap {o:g}: {_pct1(flips[o])}" + ("" if flips[o] is not None else f" up to {_pct1(max(rates))}")
        for o in overlaps))
    closed = {o: budget.closed_form(o) for o in overlaps}
    if any(n is not None for n in closed.values()):
        lines.append("  closed form (expected value, no sampling noise): " + "; ".join(
            f"overlap {o:g}: {pct(n.miss_budget) if n else 'never'}" for o, n in closed.items()))
    need = budget.need()
    if need is not None and need.audit_objects() is None:
        lines.append(f"  label quality this check needs: no margin; the clean value sits on the bar, so any miss "
                     f"of the worst kind ({where_misses_land(need.overlap, short=True)}) can flip it")
    if need is not None and need.audit_objects() is not None:
        frames = need.audit_frames(budget.objects_per_frame)
        lines.append(f"  label quality this check needs: label recall >= {pct(need.required_label_recall)} "
                     f"in the slice (worst case: {where_misses_land(need.overlap, short=True)})")
        lines.append(f"  blind audit to show it: {need.audit_objects()} objects in the slice with zero misses "
                     f"(95% confidence){f', about {frames} frames' if frames else ''}")
    return "\n".join(lines)


def _round(x: Optional[float]) -> Optional[float]:
    return None if x is None or math.isnan(x) else round(x, 6)


def need_to_dict(need: Optional[Need], objects_per_frame: float = 0.0) -> Optional[dict]:
    if need is None:
        return None
    return {
        "direction": need.direction,
        "overlap": need.overlap,
        "miss_budget": _round(need.miss_budget),
        "required_label_recall": _round(need.required_label_recall),
        "audit_objects_95": need.audit_objects(),
        "audit_frames_95": need.audit_frames(objects_per_frame) if objects_per_frame else None,
    }


def budget_to_dict(budget: Budget, overlaps: Sequence[float]) -> dict:
    return {
        "check": budget.check.name,
        "requirement": budget.check.requirement(),
        "error": budget.error,
        "clean": {
            "value": _round(budget.clean_value),
            "counts": list(budget.clean_counts),
            "ci95": [_round(v) for v in budget.ci95],
            "passes": budget.clean_passes,
        },
        "slice_labels": budget.slice_labels,
        "frames": budget.frames,
        "cells": [
            {"overlap": c.overlap, "rate": c.rate, "corrupted": c.corrupted,
             "means": {k: _round(v) for k, v in c.means.items()},
             "passes": c.passes, "trials": c.trials}
            for c in budget.cells
        ],
        "flip_rate": {f"{o:g}": budget.flip_rate(o) for o in overlaps},
        "closed_form": {f"{o:g}": _round(n.miss_budget) if n else None
                        for o, n in ((o, budget.closed_form(o)) for o in overlaps)},
        "need": need_to_dict(budget.need(), budget.objects_per_frame),
    }


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def report_dict(budgets: Sequence[Budget], overlaps: Sequence[float], run: dict, inputs: dict) -> dict:
    """The versioned JSON report: what ran, on which inputs, and every check's results."""
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "labelbudget", "version": __version__},
        "run": run,
        "inputs": inputs,
        "checks": [budget_to_dict(b, overlaps) for b in budgets],
    }
