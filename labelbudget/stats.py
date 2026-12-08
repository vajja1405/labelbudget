"""Small, standard statistics used by the reports."""
from __future__ import annotations

import math
from typing import Tuple


def wilson_interval(successes: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    """Wilson score interval for a proportion (95% by default)."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= successes <= n:
        raise ValueError(f"successes must be between 0 and n, got {successes} of {n}")
    p = successes / n
    z2 = z * z
    centre = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def zero_failure_sample_size(max_rate: float, confidence: float = 0.95) -> int:
    """Audits needed so that finding zero errors shows the error rate is <= max_rate.

    If the true rate were max_rate, seeing no errors in n independent audits
    has probability (1 - max_rate)^n; we need that to be <= 1 - confidence.
    """
    if not 0 < max_rate < 1:
        raise ValueError("max_rate must be strictly between 0 and 1")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be strictly between 0 and 1")
    log_miss, log_target = math.log1p(-max_rate), math.log(1 - confidence)
    if not math.isfinite(log_target / log_miss):
        raise ValueError(f"max_rate {max_rate:g} is too small to size an audit")
    n = max(1, math.ceil(log_target / log_miss - 1e-9))
    while n * log_miss > log_target + 1e-12:  # guard against float rounding
        n += 1
    return n
