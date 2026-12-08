import json
import tempfile
import unittest
from pathlib import Path

from labelbudget.records import Box, RecordError, load_boxes, parse_lines, save_boxes


def line(**overrides):
    obj = {"frame": 0, "id": "o1", "cls": "car", "x": 120.5, "y": 0.2}
    obj.update(overrides)
    return json.dumps(obj)


class ParseLinesTest(unittest.TestCase):
    def test_valid_line(self):
        [box] = parse_lines([line()])
        self.assertEqual(box, Box(0, "o1", "car", 120.5, 0.2))

    def test_blank_lines_are_skipped(self):
        self.assertEqual(len(parse_lines(["", line(), "   "])), 1)

    def test_missing_field_names_line_and_field(self):
        obj = json.loads(line())
        del obj["y"]
        with self.assertRaisesRegex(RecordError, r"f.jsonl:2: missing field\(s\): y"):
            parse_lines([line(id="a"), json.dumps(obj)], source="f.jsonl")

    def test_nan_is_rejected(self):
        with self.assertRaisesRegex(RecordError, r":1: x must be finite"):
            parse_lines(['{"frame": 0, "id": "o1", "cls": "car", "x": NaN, "y": 0}'])

    def test_huge_integer_is_rejected_not_a_crash(self):
        with self.assertRaisesRegex(RecordError, r":1: x must be finite"):
            parse_lines(['{"frame": 0, "id": "o1", "cls": "car", "x": 1' + "0" * 400 + ', "y": 0}'])

    def test_unknown_class(self):
        with self.assertRaisesRegex(RecordError, r"unknown class 'bus'"):
            parse_lines([line(cls="bus")])

    def test_unknown_field(self):
        with self.assertRaisesRegex(RecordError, r"unknown field\(s\): score"):
            parse_lines([line(score=0.9)])

    def test_bool_is_not_a_number(self):
        with self.assertRaisesRegex(RecordError, r"frame must be a non-negative integer"):
            parse_lines([line(frame=True)])
        with self.assertRaisesRegex(RecordError, r"x must be a number"):
            parse_lines([line(x=False)])

    def test_bad_json(self):
        with self.assertRaisesRegex(RecordError, r":1: not valid JSON"):
            parse_lines(["{not json"])

    def test_duplicate_id_in_same_frame(self):
        with self.assertRaisesRegex(RecordError, r":3: duplicate id 'o1' in frame 0 \(first seen on line 1\)"):
            parse_lines([line(), line(id="o2"), line()])

    def test_same_id_in_other_frame_is_fine(self):
        self.assertEqual(len(parse_lines([line(), line(frame=1)])), 2)


class RoundTripTest(unittest.TestCase):
    def test_save_then_load(self):
        boxes = [Box(1, "b", "truck", 50.0, -3.6), Box(0, "a", "debris", 210.25, 0.1)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "boxes.jsonl"
            save_boxes(path, boxes)
            self.assertEqual(load_boxes(path), sorted(boxes, key=lambda b: b.key))


if __name__ == "__main__":
    unittest.main()
