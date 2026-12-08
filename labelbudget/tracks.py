"""Vehicle tracks from a traffic log, and the scenarios cut from them.

A track is one vehicle's labelled trajectory: its box centre in every frame it was tracked.
Coordinates follow the road: x = metres along the road in the driving direction, y = metres
across it. Boxes are axis-aligned, which is a fair approximation on a freeway, where a lane
change turns a car by a few degrees. It is not one at intersections.

A scenario is a short window of the log seen from one vehicle, the ego: the ego's own logged
track plus the tracks of every vehicle that comes near it. Cutting scenarios out of a log is
how recorded driving becomes a simulation test suite; `sim.py` then drives a planner through
each one.
"""
from __future__ import annotations

import gzip
import json
import math
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

LOG_SCHEMA = 1


@dataclass(frozen=True)
class Track:
    """One vehicle: box size and its centre in every frame from `start` on."""

    id: str
    cls: str
    length: float
    width: float
    start: int                 # the log frame of the first sample
    xs: Tuple[float, ...]      # centre, metres along the road
    ys: Tuple[float, ...]      # centre, metres across the road
    vs: Tuple[float, ...]      # speed along the road, m/s (from the positions)

    @property
    def end(self) -> int:
        """One past the last frame."""
        return self.start + len(self.xs)

    def has(self, frame: int) -> bool:
        return self.start <= frame < self.end

    def x(self, frame: int) -> float:
        return self.xs[frame - self.start]

    def y(self, frame: int) -> float:
        return self.ys[frame - self.start]

    def v(self, frame: int) -> float:
        return self.vs[frame - self.start]

    def clipped(self, first: int, last: int) -> Optional["Track"]:
        """The part of the track inside frames [first, last), or None if there is none."""
        lo, hi = max(first, self.start), min(last, self.end)
        if lo >= hi:
            return None
        a, b = lo - self.start, hi - self.start
        return Track(self.id, self.cls, self.length, self.width, lo, self.xs[a:b], self.ys[a:b], self.vs[a:b])


def speeds(xs: Sequence[float], dt: float) -> Tuple[float, ...]:
    """Speed along the road by central differences (one-sided at the two ends)."""
    n = len(xs)
    if n < 2:
        return (0.0,) * n
    out = [(xs[1] - xs[0]) / dt]
    out += [(xs[i + 1] - xs[i - 1]) / (2 * dt) for i in range(1, n - 1)]
    out.append((xs[-1] - xs[-2]) / dt)
    return tuple(out)


def make_track(track_id: str, cls: str, length: float, width: float, start: int,
               xs: Sequence[float], ys: Sequence[float], dt: float) -> Track:
    if len(xs) != len(ys) or not xs:
        raise ValueError(f"track {track_id!r}: xs and ys must be non-empty and the same length")
    if length <= 0 or width <= 0:
        raise ValueError(f"track {track_id!r}: length and width must be positive")
    return Track(str(track_id), cls, float(length), float(width), int(start), tuple(xs), tuple(ys), speeds(xs, dt))


@dataclass(frozen=True)
class Log:
    """A stretch of road over a stretch of time: every tracked vehicle, on one frame clock."""

    name: str
    dt: float                      # seconds per frame
    tracks: Tuple[Track, ...]
    source: Dict[str, str]         # where the data came from: dataset, location, licence, ...
    lanes: Tuple[float, ...] = ()  # lane centres, metres across the road, left to right (may be empty)
    through: Optional[int] = None  # how many of `lanes`, counted from the left, run through (None = all)

    def __post_init__(self) -> None:
        if self.through is not None and not 0 < self.through <= len(self.lanes):
            raise ValueError(f"through must be between 1 and the number of lanes, got {self.through!r}")

    def by_id(self) -> Dict[str, Track]:
        return {t.id: t for t in self.tracks}

    @property
    def through_lanes(self) -> int:
        """How many lanes run through. The rest (an auxiliary lane between ramps, say) end."""
        return len(self.lanes) if self.through is None else self.through

    @property
    def first_frame(self) -> int:
        return min(t.start for t in self.tracks)

    @property
    def last_frame(self) -> int:
        """One past the last frame."""
        return max(t.end for t in self.tracks)


def dump_log(log: Log, path: Path, digits: int = 2) -> None:
    """Write a log as JSON (gzip if the name ends in .gz). Speeds are not stored: they are derived."""
    doc = {
        "schema_version": LOG_SCHEMA, "name": log.name, "dt": log.dt, "source": log.source,
        "lanes": [round(y, digits) for y in log.lanes], "through": log.through,
        "tracks": [{"id": t.id, "cls": t.cls, "length": round(t.length, digits), "width": round(t.width, digits),
                    "start": t.start, "xs": [round(x, digits) for x in t.xs], "ys": [round(y, digits) for y in t.ys]}
                   for t in sorted(log.tracks, key=lambda t: (t.start, t.id))],
    }
    text = json.dumps(doc, separators=(",", ":"), sort_keys=True, allow_nan=False)
    path = Path(path)
    if path.suffix == ".gz":
        # Level 9, no time stamp and no file name in the header: the same bytes on every run. The level is
        # spelled out because Python 3.15 lowered gzip's default from 9 to 6.
        with open(path, "wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as out:
                out.write(text.encode("utf-8"))
    else:
        path.write_text(text + "\n", encoding="utf-8")


def load_log(path: Path) -> Log:
    """Read a log written by `dump_log`. Anything else is a ValueError that names the file."""
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    try:
        with opener(path, "rt", encoding="utf-8") as handle:
            doc = json.load(handle)
    except (EOFError, zlib.error, gzip.BadGzipFile) as error:
        raise ValueError(f"{path}: not a readable .gz file ({error})") from None
    except ValueError as error:      # not JSON, or not UTF-8
        raise ValueError(f"{path}: not valid JSON ({error})") from None
    if not isinstance(doc, dict):
        raise ValueError(f"{path}: not a traffic log (expected a JSON object)")
    if doc.get("schema_version") != LOG_SCHEMA:
        raise ValueError(f"{path}: unsupported log schema {doc.get('schema_version')!r}")
    # Another JSON file with the same schema number (a `check --json` report, say) gets this far.
    try:
        dt = float(doc["dt"])
        if not (math.isfinite(dt) and dt > 0):
            raise ValueError(f"dt must be a positive number of seconds, got {doc['dt']!r}")
        tracks = tuple(make_track(t["id"], t["cls"], t["length"], t["width"], t["start"], t["xs"], t["ys"], dt)
                       for t in doc["tracks"])
        name, source = str(doc["name"]), dict(doc.get("source", {}))
        lanes = tuple(float(y) for y in doc.get("lanes", ()))
        through = doc.get("through")
        through = None if through is None else int(through)
    except KeyError as error:
        raise ValueError(f"{path}: not a traffic log (no field {error})") from None
    except (TypeError, ValueError) as error:
        raise ValueError(f"{path}: not a traffic log ({error})") from None
    ids = [t.id for t in tracks]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path}: duplicate track ids")
    return Log(name, dt, tracks, source, lanes, through)


@dataclass(frozen=True)
class Scenario:
    """A window of a log seen from one vehicle. `agents` are the complete labels for that window."""

    id: str
    dt: float
    start: int                     # first log frame
    frames: int                    # number of steps
    ego: Track                     # the ego's logged track; it covers the whole window
    agents: Tuple[Track, ...]      # every other vehicle that comes within reach of the ego

    @property
    def end(self) -> int:
        return self.start + self.frames

    def without(self, dropped: Iterable[str]) -> Tuple[Track, ...]:
        """The agents left when the labels of `dropped` are missing."""
        gone = set(dropped)
        return tuple(a for a in self.agents if a.id not in gone)


def cut_scenario(log: Log, ego_id: str, start: int, frames: int, reach: float = 120.0) -> Scenario:
    """One scenario: the window [start, start + frames) seen from `ego_id`, with every vehicle that
    comes within `reach` metres of it (along the road, ahead or behind) at some frame of the window."""
    tracks = log.by_id()
    if ego_id not in tracks:
        raise ValueError(f"no track {ego_id!r} in log {log.name!r}")
    ego = tracks[ego_id].clipped(start, start + frames)
    if ego is None or len(ego.xs) != frames:
        raise ValueError(f"track {ego_id!r} does not cover frames {start}-{start + frames - 1}")
    agents: List[Track] = []
    for track in log.tracks:
        if track.id == ego_id:
            continue
        part = track.clipped(start, start + frames)
        if part is None:
            continue
        if any(abs(part.x(f) - ego.x(f)) <= reach for f in range(part.start, part.end)):
            agents.append(part)
    agents.sort(key=lambda t: t.id)
    return Scenario(f"{log.name}:{ego_id}@{start}", log.dt, start, frames, ego, tuple(agents))
