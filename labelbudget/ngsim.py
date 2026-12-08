"""Read an NGSIM vehicle-trajectory export into a Log.

NGSIM (US DOT Federal Highway Administration, 2005) tracked every vehicle on a few stretches of
road from overhead cameras, ten times a second. Each row is one vehicle in one frame, in feet:
the position of the centre of its *front* edge (local_y along the road, local_x across it from
the left edge), its length, width and class, and the lane it was assigned to.

What this module does to the rows, in order:

  1. moves each position from the front centre to the box centre and converts feet to metres;
  2. smooths positions with a symmetric exponential moving average 0.5 s wide, the treatment and
     the width used by Thiemann, Treiber and Kesting (Transportation Research Record 2088, 2008).
     NGSIM positions are noisy enough that differencing them raw gives impossible accelerations;
  3. drops tracks shorter than a second;
  4. takes each lane's centre to be the median lateral position of the vehicles NGSIM assigned
     to that lane. NGSIM numbers lanes from the left. On US-101 lanes 1 to 5 are the main lanes,
     6 is the auxiliary lane between the on-ramp and the off-ramp, and 7 and 8 are the ramps
     themselves, so the defaults keep lanes 1 to 6 and mark the first 5 as running through.

Choosing the location and time window is up to whoever exports the rows. Vehicle ids repeat
between NGSIM's recording periods, so one export must stay inside one period.
"""
from __future__ import annotations

import csv
import math
from pathlib import Path
from statistics import median
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .tracks import Log, Track, make_track

FOOT = 0.3048
CLASSES = {1: "motorcycle", 2: "car", 3: "truck"}
COLUMNS = ("vehicle_id", "frame_id", "local_x", "local_y", "v_length", "v_width", "v_class", "lane_id")
SMOOTH_SECONDS = 0.5
MIN_SECONDS = 1.0
ROAD_LANES = 6            # NGSIM lane ids up to this are lanes of the road (US-101: 5 main + 1 auxiliary)
THROUGH_LANES = 5         # ... and ids up to this run through
IMPLAUSIBLE_ACCEL = 3.0   # m/s^2; the bound Thiemann et al. use to show the noise in raw NGSIM


class NgsimError(ValueError):
    pass


def smooth(values: Sequence[float], width: float) -> List[float]:
    """Symmetric exponential moving average; `width` is in samples.

    Sample i becomes the average of its neighbours within 3 widths, weighted by exp(-|i - k| / width).
    Near either end the window shrinks so that it stays symmetric, which leaves the first and last
    samples as they are.
    """
    if width <= 0:
        return list(values)
    n = len(values)
    span = int(3 * width)
    weights = [math.exp(-k / width) for k in range(span + 1)]
    out: List[float] = []
    for i in range(n):
        d = min(span, i, n - 1 - i)
        total, norm = values[i], 1.0
        for k in range(1, d + 1):
            w = weights[k]
            total += w * (values[i - k] + values[i + k])
            norm += 2.0 * w
        out.append(total / norm)
    return out


def read_rows(paths: Iterable[Path]) -> List[Dict[str, str]]:
    """Rows of one or more CSV exports. Column names are matched without regard to case."""
    rows: List[Dict[str, str]] = []
    for path in paths:
        with open(path, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            names = {name.lower(): name for name in (reader.fieldnames or [])}
            missing = [c for c in COLUMNS if c not in names]
            if missing:
                raise NgsimError(f"{path}: missing column(s) {', '.join(missing)}")
            for row in reader:
                rows.append({c: row[names[c]] for c in COLUMNS})
    return rows


def _accel_outliers(xs: Sequence[float], dt: float, limit: float) -> Tuple[int, int]:
    """(samples whose acceleration by second differences exceeds `limit`, samples measured)."""
    over = 0
    for i in range(1, len(xs) - 1):
        if abs(xs[i + 1] - 2.0 * xs[i] + xs[i - 1]) / (dt * dt) > limit:
            over += 1
    return over, max(0, len(xs) - 2)


def build_log(rows: Sequence[Mapping[str, str]], name: str, source: Optional[Mapping[str, str]] = None,
              dt: float = 0.1, smooth_seconds: float = SMOOTH_SECONDS, min_seconds: float = MIN_SECONDS,
              road_lanes: int = ROAD_LANES, through_lanes: int = THROUGH_LANES) -> Log:
    """Turn export rows into a Log. `source` is copied into the log with what was done to the rows."""
    if not 0 < through_lanes <= road_lanes:
        raise NgsimError("through_lanes must be between 1 and road_lanes")
    by_vehicle: Dict[str, List[Tuple[int, float, float, float, float, int, int]]] = {}
    try:
        for row in rows:
            by_vehicle.setdefault(str(row["vehicle_id"]).strip(), []).append((
                int(row["frame_id"]), float(row["local_x"]), float(row["local_y"]),
                float(row["v_length"]), float(row["v_width"]), int(row["v_class"]), int(row["lane_id"])))
    except (KeyError, ValueError) as error:
        raise NgsimError(f"bad row: {error}") from None
    if not by_vehicle:
        raise NgsimError("no rows")

    tracks: List[Track] = []
    lane_ys: Dict[int, List[float]] = {}
    dropped = 0
    raw_over = raw_n = smooth_over = smooth_n = 0
    width = smooth_seconds / dt
    for vehicle in sorted(by_vehicle, key=lambda v: (len(v), v)):
        samples = sorted(by_vehicle[vehicle])
        frames = [s[0] for s in samples]
        if frames != list(range(frames[0], frames[0] + len(frames))):
            raise NgsimError(f"vehicle {vehicle}: frames are not consecutive; is the export inside one period?")
        _, _, _, length_ft, width_ft, cls, _ = samples[0]
        if any((s[3], s[4], s[5]) != (length_ft, width_ft, cls) for s in samples):
            raise NgsimError(f"vehicle {vehicle}: size or class changes; is the export inside one period?")
        if cls not in CLASSES:
            raise NgsimError(f"vehicle {vehicle}: unknown class {cls}")
        length = length_ft * FOOT
        raw_xs = [s[2] * FOOT - length / 2.0 for s in samples]      # front centre -> box centre
        raw_ys = [s[1] * FOOT for s in samples]
        for (_, _, _, _, _, _, lane), y in zip(samples, raw_ys):
            lane_ys.setdefault(lane, []).append(y)
        if len(samples) * dt < min_seconds:
            dropped += 1
            continue
        xs, ys = smooth(raw_xs, width), smooth(raw_ys, width)
        over, n = _accel_outliers(raw_xs, dt, IMPLAUSIBLE_ACCEL)
        raw_over, raw_n = raw_over + over, raw_n + n
        over, n = _accel_outliers(xs, dt, IMPLAUSIBLE_ACCEL)
        smooth_over, smooth_n = smooth_over + over, smooth_n + n
        tracks.append(make_track(vehicle, CLASSES[cls], length, width_ft * FOOT, frames[0], xs, ys, dt))

    kept = [lane for lane in sorted(lane_ys) if 1 <= lane <= road_lanes]
    lanes = tuple(median(lane_ys[lane]) for lane in kept)
    through = sum(1 for lane in kept if lane <= through_lanes)
    if not through:
        raise NgsimError(f"no vehicle is in lanes 1 to {through_lanes}")
    info = dict(source or {})
    info.update({
        "rows": str(len(rows)),
        "vehicles": str(len(by_vehicle)),
        "tracks_kept": str(len(tracks)),
        "tracks_dropped_short": str(dropped),
        "changes": (f"feet to metres; front-centre positions moved to box centres; positions smoothed with a "
                    f"symmetric exponential moving average of {smooth_seconds:g} s; tracks under "
                    f"{min_seconds:g} s dropped; positions rounded to 1 cm"),
        "raw_accel_over_3": f"{100.0 * raw_over / raw_n:.1f}%" if raw_n else "n/a",
        "smoothed_accel_over_3": f"{100.0 * smooth_over / smooth_n:.1f}%" if smooth_n else "n/a",
    })
    return Log(name, dt, tuple(tracks), info, lanes, through)
