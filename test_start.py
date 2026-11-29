"""Checks for the race start: a car that appears in the pits first and is then
teleported to the grid must start lap 1 at the line, not a lap ahead.

Run: python test_start.py (also run by selftest.py)."""
import math
import sys

import analysis
import trackdata

L = 2000.0                 # lap length of the test circuit (a circle)
R = L / (2 * math.pi)


def point(frac):
    """Position at a fraction of the lap (0 = start line)."""
    a = 2 * math.pi * (frac % 1.0)
    return (R * math.cos(a), 0.0, R * math.sin(a))


def circle_line():
    n = 1000
    xs, ys, zs, cum = [], [], [], []
    for i in range(n):
        x, y, z = point(i / n)
        xs.append(x)
        ys.append(y)
        zs.append(z)
        cum.append(L * i / n)
    spacing = L / n
    return trackdata.AiLine("test", xs, ys, zs, cum, [5.0] * n, [5.0] * n, False, True, L, spacing)


def drive(frames_pits, frames_grid, grid_frac, pit_frac=0.60, laps=1.2, speed_frac=0.001):
    """Positions: in the pits, teleported to the grid, then driving `laps` laps."""
    pos = [point(pit_frac)] * frames_pits + [point(grid_frac)] * frames_grid
    frac = grid_frac
    while frac < grid_frac + laps:
        frac += speed_frac
        pos.append(point(frac))
    return pos


def check(label, ok, detail=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", label, ("  (" + detail + ")") if detail else ""))
    return ok


def run():
    line = circle_line()
    good = True
    # 1. pits -> grid (20 m behind the line) -> start at frame 300
    pos = drive(100, 200, 0.99)
    start = 300
    trk = trackdata.track_car(line, pos, 1, start_frame=start)
    p0 = trk.progress[start]
    good &= check("pits then grid: on the grid just behind the line at the start",
                  -30 < p0 < 0, "progress %.1f m" % p0)
    after = trk.progress[start + 40]           # 40 m further: just over the line
    good &= check("pits then grid: lap 1 after crossing the line", 0 < after < L,
                  "progress %.1f m" % after)
    old = trackdata.track_car(line, pos, 1)     # the old rule (first frame only)
    good &= check("the old rule was wrong here (a lap ahead)", old.progress[start + 40] > L,
                  "progress %.1f m" % old.progress[start + 40])
    # 2. on the grid from the first frame (the normal case): the same as before
    pos = drive(0, 300, 0.98)
    new = trackdata.track_car(line, pos, 1, start_frame=300)
    old = trackdata.track_car(line, pos, 1)
    good &= check("grid from the first frame: unchanged",
                  all(abs(a - b) < 1e-6 for a, b in zip(new.progress, old.progress)))
    # 3. a car starting ahead of the line (first grid slot past the line)
    pos = drive(100, 200, 0.005)
    trk = trackdata.track_car(line, pos, 1, start_frame=300)
    good &= check("grid slot just past the line: progress just above 0",
                  0 < trk.progress[300] < 30, "progress %.1f m" % trk.progress[300])
    # 4. race start detection on a small fake replay
    good &= check_start_detection()
    return good


class _Car:
    def __init__(self, index, positions):
        self.index = index
        self.positions = positions
        self.has_positions = True


class _Replay:
    def __init__(self, cars):
        self.cars = cars
        self.frame_count = min(len(c.positions) for c in cars)


def check_start_detection():
    good = True
    cars = [_Car(i, drive(100, 200, 0.99 - 0.004 * i)) for i in range(6)]
    f = analysis.race_start_frame(_Replay(cars))
    good &= check("race start found where the field drives away", f is not None and 290 <= f <= 310,
                  "frame %s" % f)
    moving = [_Car(i, drive(0, 0, 0.3 + 0.01 * i)) for i in range(6)]
    f = analysis.race_start_frame(_Replay(moving))
    good &= check("recording that starts during the race: no start", f is None, "frame %s" % f)
    return good


if __name__ == "__main__":
    print("Race start checks:")
    sys.exit(0 if run() else 1)
