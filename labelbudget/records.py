"""Box records and a strict JSON Lines loader.

Coordinates are in the ego car's frame on a straight road:
x = metres ahead of the car, y = metres to the left of the ego lane's centre.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

CLASSES = ("car", "truck", "motorcycle", "debris")
FIELDS = ("frame", "id", "cls", "x", "y")

Key = Tuple[int, str]  # (frame, id): unique within one file


@dataclass(frozen=True)
class Box:
    """One object (a label or a prediction) in one frame."""

    frame: int
    id: str
    cls: str
    x: float
    y: float

    @property
    def key(self) -> Key:
        return (self.frame, self.id)


class RecordError(ValueError):
    """A bad record. The message names the file and line so it can be fixed."""


def parse_box(obj: object, where: str = "record") -> Box:
    """Validate one decoded JSON object and turn it into a Box."""
    if not isinstance(obj, dict):
        raise RecordError(f"{where}: expected a JSON object, got {type(obj).__name__}")
    missing = [f for f in FIELDS if f not in obj]
    if missing:
        raise RecordError(f"{where}: missing field(s): {', '.join(missing)}")
    unknown = sorted(set(obj) - set(FIELDS))
    if unknown:
        raise RecordError(f"{where}: unknown field(s): {', '.join(unknown)}")

    frame = obj["frame"]
    if isinstance(frame, bool) or not isinstance(frame, int) or frame < 0:
        raise RecordError(f"{where}: frame must be a non-negative integer, got {frame!r}")
    box_id = obj["id"]
    if not isinstance(box_id, str) or not box_id:
        raise RecordError(f"{where}: id must be a non-empty string, got {box_id!r}")
    cls = obj["cls"]
    if cls not in CLASSES:
        raise RecordError(f"{where}: unknown class {cls!r} (expected one of {', '.join(CLASSES)})")
    coords = []
    for name in ("x", "y"):
        value = obj[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise RecordError(f"{where}: {name} must be a number, got {value!r}")
        try:
            finite = math.isfinite(value)
        except OverflowError:  # an integer too large for a float
            finite = False
        if not finite:
            raise RecordError(f"{where}: {name} must be finite, got {value!r}")
        coords.append(float(value))
    return Box(frame=frame, id=box_id, cls=cls, x=coords[0], y=coords[1])


def parse_lines(lines: Iterable[str], source: str = "<input>") -> List[Box]:
    """Parse JSON Lines text. Blank lines are skipped; (frame, id) must be unique."""
    boxes: List[Box] = []
    first_seen: Dict[Key, int] = {}
    for lineno, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        where = f"{source}:{lineno}"
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise RecordError(f"{where}: not valid JSON ({exc.msg})") from None
        box = parse_box(obj, where)
        if box.key in first_seen:
            raise RecordError(
                f"{where}: duplicate id {box.id!r} in frame {box.frame} "
                f"(first seen on line {first_seen[box.key]})"
            )
        first_seen[box.key] = lineno
        boxes.append(box)
    return boxes


def load_boxes(path: str | Path) -> List[Box]:
    """Load and validate a .jsonl file of boxes."""
    path = Path(path)
    try:
        with path.open(encoding="utf-8") as fh:
            return parse_lines(fh, source=str(path))
    except UnicodeDecodeError:
        raise RecordError(f"{path}: not UTF-8 text") from None


def save_boxes(path: str | Path, boxes: Iterable[Box]) -> None:
    """Write boxes as JSON Lines, one object per line, in a stable order."""
    path = Path(path)
    with path.open("w", encoding="utf-8") as fh:
        for box in sorted(boxes, key=lambda b: (b.frame, b.id)):
            fh.write(json.dumps(asdict(box)) + "\n")
