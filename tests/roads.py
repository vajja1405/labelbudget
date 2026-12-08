"""Made-up roads for the log-replay tests, and the real log that ships with the repository."""
import functools
import random
from pathlib import Path

from labelbudget import replay
from labelbudget.tracks import Log, Scenario, load_log, make_track

DT = 0.1
WIDTH = 3.66
LANES = (1.83, 5.49, 9.15)          # three lanes, centres in metres across the road
REAL_LOG = Path(__file__).resolve().parent.parent / "logs" / "us101.json.gz"


def track(track_id, x0, v, lane=1, frames=100, start=0, length=4.5, width=1.8, ys=None, cls="car"):
    """A vehicle at constant speed v in `lane`, starting with its centre at x0."""
    xs = [x0 + v * DT * i for i in range(frames)]
    return make_track(track_id, cls, length, width, start, xs, ys if ys is not None else [LANES[lane]] * frames, DT)


def lane_change(lane_from, lane_to, frames, begin, end):
    """Lateral positions for a move from one lane to another between steps `begin` and `end`."""
    a, b = LANES[lane_from], LANES[lane_to]
    return [a + (b - a) * min(1.0, max(0.0, (i - begin) / (end - begin))) for i in range(frames)]


def scenario(ego, agents, name="test"):
    return Scenario(name, DT, ego.start, len(ego.xs), ego, tuple(sorted(agents, key=lambda t: t.id)))


def toy_log(through=None):
    """300 frames (three 10 s windows) with one of everything the suite has to handle:

      lane 1  e1 follows lead at a steady distance; in the second window cut moves in close ahead
              of e1 and slower, which fails the time-to-collision check;
      lane 2  u tailgates ul: its scenarios start in a state that already breaks the check;
      lane 0  far down the road, f drives through slow s in the first window (nobody reacts in a
              made-up log), a replay artefact for s.
    """
    n = 300
    cut_x0 = 272.5 - 14.0 * 13.0     # so that its centre is at 272.5 m at frame 130
    tracks = (
        track("e1", 0.0, 20.0, 1, n), track("lead", 60.0, 20.0, 1, n),
        track("cut", cut_x0, 14.0, frames=n, ys=lane_change(0, 1, n, 120, 140)),
        track("u", 3000.0, 20.0, 2, n), track("ul", 3007.5, 20.0, 2, n),
        track("s", 2000.0, 10.0, 0, n), track("f", 1940.0, 25.0, 0, n),
    )
    return Log("toy", DT, tracks, {"dataset": "made up"}, LANES, through)


def random_log(seed, vehicles=24, frames=200):
    """Busy made-up traffic: random speeds and gaps, and a few vehicles that change lanes."""
    rng = random.Random(seed)
    tracks = []
    for i in range(vehicles):
        lane = rng.randrange(3)
        x0, v = rng.uniform(0.0, 260.0), rng.uniform(12.0, 24.0)
        ys = None
        if rng.random() < 0.3:
            other = min(2, max(0, lane + rng.choice((-1, 1))))
            begin = rng.randrange(10, frames - 40)
            ys = lane_change(lane, other, frames, begin, begin + rng.randrange(15, 40))
        tracks.append(track(f"v{i}", x0, v, lane, frames, ys=ys, cls=rng.choice(("car", "car", "truck"))))
    return Log(f"random{seed}", DT, tuple(tracks), {"dataset": "made up"}, LANES)


@functools.lru_cache(maxsize=None)
def real_replay():
    """Both suites on the real log. Built once for the whole test run."""
    return replay.build(load_log(REAL_LOG))


@functools.lru_cache(maxsize=None)
def real_report():
    """The report the README and the page quote: default rates, trials and seed."""
    return replay.report(real_replay())
