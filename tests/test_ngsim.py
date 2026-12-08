import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from labelbudget.cli import main
from labelbudget.ngsim import COLUMNS, FOOT, NgsimError, build_log, read_rows, smooth
from labelbudget.tracks import load_log


def row(vehicle, frame, local_x, local_y, length=15.0, width=6.0, cls=2, lane=2):
    return {"vehicle_id": str(vehicle), "frame_id": str(frame), "local_x": str(local_x), "local_y": str(local_y),
            "v_length": str(length), "v_width": str(width), "v_class": str(cls), "lane_id": str(lane)}


def vehicle(vehicle_id, lane, local_x, frames=30, first=10, speed=5.0, **kw):
    """`frames` rows of a vehicle moving `speed` feet per frame along the road."""
    return [row(vehicle_id, first + i, local_x, 100.0 + speed * i, lane=lane, **kw) for i in range(frames)]


def rows():
    return (vehicle(1, 2, 18.0) + vehicle(2, 1, 6.0, cls=3, length=40.0, width=8.0) + vehicle(3, 2, 18.5, frames=5)
            + vehicle(4, 6, 66.0, cls=1, length=7.0, width=3.0) + vehicle(5, 7, 80.0))


class SmoothTest(unittest.TestCase):
    def test_straight_lines_are_left_alone(self):
        line = [3.0 + 0.7 * i for i in range(40)]
        for a, b in zip(smooth(line, 5.0), line):
            self.assertAlmostEqual(a, b, places=9)
        self.assertEqual(smooth([2.0] * 9, 5.0), [2.0] * 9)

    def test_a_spike_is_spread_evenly_and_the_ends_stay(self):
        values = [0.0] * 21
        values[10] = 1.0
        out = smooth(values, 2.0)
        self.assertLess(out[10], 1.0)
        self.assertGreater(out[9], 0.0)
        for k in range(1, 7):
            self.assertAlmostEqual(out[10 - k], out[10 + k], places=12)
        noisy = [1.0, 5.0, 2.0, 8.0, 3.0]
        self.assertEqual((smooth(noisy, 3.0)[0], smooth(noisy, 3.0)[-1]), (1.0, 3.0))

    def test_no_width_means_no_smoothing(self):
        self.assertEqual(smooth([1.0, 4.0, 2.0], 0.0), [1.0, 4.0, 2.0])


class BuildLogTest(unittest.TestCase):
    def test_units_boxes_lanes_and_classes(self):
        log = build_log(rows(), "toy", {"dataset": "made up"})
        tracks = log.by_id()
        self.assertEqual(sorted(tracks), ["1", "2", "4", "5"])          # vehicle 3 is under a second long
        car = tracks["1"]
        self.assertEqual((car.cls, car.start, len(car.xs)), ("car", 10, 30))
        self.assertAlmostEqual(car.length, 15.0 * FOOT, places=9)
        self.assertAlmostEqual(car.width, 6.0 * FOOT, places=9)
        for i in (0, 7, 29):   # the front-centre position, in feet, becomes the box centre, in metres
            self.assertAlmostEqual(car.xs[i], (100.0 + 5.0 * i) * FOOT - 15.0 * FOOT / 2.0, places=9)
            self.assertAlmostEqual(car.ys[i], 18.0 * FOOT, places=9)
        self.assertAlmostEqual(car.vs[5], 5.0 * FOOT / 0.1, places=6)
        self.assertEqual((tracks["2"].cls, tracks["4"].cls), ("truck", "motorcycle"))
        # Lane centres: the median position of the vehicles in lanes 1, 2 and 6. Lane 7 is a ramp.
        self.assertEqual(len(log.lanes), 3)
        for got, want in zip(log.lanes, (6.0 * FOOT, 18.0 * FOOT, 66.0 * FOOT)):
            self.assertAlmostEqual(got, want, places=9)
        self.assertEqual((log.through, log.through_lanes), (2, 2))
        self.assertEqual(log.source["dataset"], "made up")
        self.assertEqual((log.source["vehicles"], log.source["tracks_kept"], log.source["tracks_dropped_short"]),
                         ("5", "4", "1"))
        self.assertIn("feet to metres", log.source["changes"])

    def test_lane_options(self):
        self.assertEqual(build_log(rows(), "toy", road_lanes=2, through_lanes=1).through, 1)
        self.assertEqual(len(build_log(rows(), "toy", road_lanes=7, through_lanes=7).lanes), 4)
        with self.assertRaises(NgsimError):
            build_log(rows(), "toy", road_lanes=2, through_lanes=3)

    def test_noise_is_measured_before_and_after_smoothing(self):
        noisy = [row(1, i, 18.0, 100.0 + 5.0 * i + (0.6 if i % 2 else -0.6)) for i in range(60)]
        source = build_log(noisy, "noisy").source
        self.assertGreater(float(source["raw_accel_over_3"].rstrip("%")), 90.0)
        self.assertLess(float(source["smoothed_accel_over_3"].rstrip("%")),
                        float(source["raw_accel_over_3"].rstrip("%")))

    def test_bad_exports_are_refused(self):
        gap = vehicle(1, 2, 18.0)
        del gap[10]
        with self.assertRaisesRegex(NgsimError, "not consecutive"):
            build_log(gap, "x")
        grown = vehicle(1, 2, 18.0)
        grown[4]["v_length"] = "16"
        with self.assertRaisesRegex(NgsimError, "size or class changes"):
            build_log(grown, "x")
        with self.assertRaisesRegex(NgsimError, "unknown class"):
            build_log(vehicle(1, 2, 18.0, cls=9), "x")
        with self.assertRaisesRegex(NgsimError, "no rows"):
            build_log([], "x")
        words = vehicle(1, 2, 18.0)
        words[0]["local_x"] = "left"
        with self.assertRaisesRegex(NgsimError, "bad row"):
            build_log(words, "x")
        with self.assertRaisesRegex(NgsimError, "no vehicle is in lanes"):
            build_log(vehicle(5, 7, 80.0), "x")


class FilesTest(unittest.TestCase):
    def write(self, folder, name, header, data):
        path = Path(folder) / name
        with open(path, "w", encoding="utf-8") as out:
            out.write(",".join(header) + "\n")
            for r in data:
                out.write(",".join(r[c] for c in COLUMNS) + "\n")
        return path

    def test_headers_in_any_case_and_several_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = rows()
            a = self.write(tmp, "a.csv", [c.upper() for c in COLUMNS], data[:40])
            b = self.write(tmp, "b.csv", [c.title() for c in COLUMNS], data[40:])
            self.assertEqual(read_rows([a, b]), data)
            bad = Path(tmp) / "bad.csv"
            bad.write_text("vehicle_id,frame_id\n1,2\n", encoding="utf-8")
            with self.assertRaisesRegex(NgsimError, "missing column"):
                read_rows([bad])

    def test_command_writes_a_log_that_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            export = self.write(tmp, "export.csv", COLUMNS, rows())
            out_path = Path(tmp) / "logs" / "toy.json.gz"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["ngsim", str(export), "--name", "toy", "--out", str(out_path),
                             "--source", "dataset=made up", "--source", "licence = none "])
            self.assertEqual(code, 0)
            self.assertIn("4 vehicles from 125 rows (1 tracks under a second dropped), 3 lanes (2 run through)",
                          out.getvalue())
            log = load_log(out_path)
            self.assertEqual((log.name, len(log.tracks), log.through), ("toy", 4, 2))
            self.assertEqual((log.source["dataset"], log.source["licence"]), ("made up", "none"))
            first = out_path.read_bytes()
            with contextlib.redirect_stdout(io.StringIO()):
                main(["ngsim", str(export), "--name", "toy", "--out", str(out_path),
                      "--source", "dataset=made up", "--source", "licence = none "])
            self.assertEqual(out_path.read_bytes(), first)      # same bytes on every run
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(main(["ngsim", str(export), "--name", "toy", "--out", str(out_path),
                                       "--source", "nonsense"]), 2)
                self.assertEqual(main(["ngsim", str(export), "--name", "toy", "--out", str(Path(tmp) / "x.txt")]), 2)
            self.assertIn("KEY=VALUE", err.getvalue())


if __name__ == "__main__":
    unittest.main()
