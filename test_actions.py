"""Checks for stunts and collisions on made-up car data (the test replay has no
jumps or cars on their side). Run: python test_actions.py (also run by selftest.py)."""
import sys
from array import array

import actions

DT = 0.03
N = 400


class _Car:
    def __init__(self, index, x0=0.0, speed=100.0):
        self.index = index
        self.driver = "Car %d" % index
        self.has_positions = True
        v = speed / 3.6 * DT
        self.positions = [(x0 + v * f, 0.0, 0.0) for f in range(N)]
        self.speed_kmh = [speed] * N
        self.wheels_air = bytearray(N)
        self.tilt_deg = bytearray(N)
        self.damage = array("H", [0] * N)
        self.tire_dirt_min = [0] * N
        self.brake = bytes(N)


class _Replay:
    interval_ms = DT * 1000

    def __init__(self, cars):
        self.cars = cars


class _Model:
    def __init__(self, cars):
        self.replay = _Replay(cars)
        self.frames = N
        self.active = [c.index for c in cars]
        self.roadmap = None

    def lap_at(self, _i, _f):
        return 1


def check(label, ok, detail=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", label, ("  (" + detail + ")") if detail else ""))
    return ok


def run():
    good = True
    # a jump: all four wheels in the air for 0.6 s, the car rises 1.5 m
    c = _Car(0)
    for f in range(100, 120):
        c.wheels_air[f] = actions.ALL_WHEELS
        k = (f - 99) / 21
        c.positions[f] = (c.positions[f][0], 6 * k * (1 - k), 0.0)
    # a normal corner: inner wheels up for 1 s, leaning 6 degrees (must NOT count)
    for f in range(200, 233):
        c.wheels_air[f] = actions.LEFT_WHEELS
        c.tilt_deg[f] = 6
    st = actions.find_stunts(_Model([c]))
    jumps = [a for a in st if a.kind == actions.KIND_JUMP]
    good &= check("jump found", len(jumps) == 1 and abs(jumps[0].info["air_s"] - 0.6) < 0.05,
                  "%d jump(s)" % len(jumps))
    good &= check("jump height about 1.5 m", jumps and 1.2 < jumps[0].info["height_m"] < 1.6,
                  "%.2f m" % jumps[0].info["height_m"] if jumps else "")
    good &= check("inner wheels up in a normal corner is no stunt",
                  not [a for a in st if a.kind == actions.KIND_TWO])
    # two wheels, leaning 25 degrees for 0.9 s
    c = _Car(0)
    for f in range(100, 130):
        c.wheels_air[f] = actions.RIGHT_WHEELS
        c.tilt_deg[f] = 25
    st = actions.find_stunts(_Model([c]))
    good &= check("two wheels found", [a.info["side"] for a in st] == ["right"],
                  ", ".join(a.kind for a in st))
    # on its roof (tilt up to 170) and back
    c = _Car(0)
    for f in range(100, 160):
        c.tilt_deg[f] = 100 if f < 120 else 170
        c.wheels_air[f] = actions.ALL_WHEELS
    st = actions.find_stunts(_Model([c]))
    good &= check("on its roof found (and no jump)", [a.kind for a in st] == [actions.KIND_ROOF],
                  ", ".join(a.kind for a in st))
    # without wheel load (online car in a v2 replay): free fall for 0.3 s with two wheels hanging
    # is an estimated jump; a dip with the suspension compressed is not
    c = _Car(0)
    c.wheels_air = None
    c.vertical_ms = [0.0] * N
    c.wheels_hanging = bytearray(N)
    for f in range(100, 111):
        c.vertical_ms[f] = -9.8 * (f - 100) * DT
        c.wheels_hanging[f] = 0b0011           # both front wheels hang
    for f in range(111, 115):
        c.vertical_ms[f] = -3.0 + (f - 110)
    for f in range(200, 211):
        c.vertical_ms[f] = -9.8 * (f - 200) * DT
    st = actions.find_stunts(_Model([c]))
    jumps = [a for a in st if a.kind == actions.KIND_JUMP]
    good &= check("estimated jump from free fall and hanging wheels",
                  len(jumps) == 1 and jumps[0].start == 100 and any("estimated" in x for x in jumps[0].flags),
                  ", ".join("%s at %d" % (a.kind, a.start) for a in jumps))
    # without wheel load: both right wheels hanging for 0.75 s, leaning 20 degrees
    for f in range(300, 325):
        c.wheels_hanging[f] = actions.RIGHT_WHEELS
        c.tilt_deg[f] = 20
    st = actions.find_stunts(_Model([c]))
    two = [a for a in st if a.kind == actions.KIND_TWO]
    good &= check("estimated two wheels from hanging wheels of one side",
                  [a.info["side"] for a in two] == ["right"] and any("estimated" in x for x in two[0].flags),
                  ", ".join(a.kind for a in st))
    # collisions: two cars side by side, both get damage -> one car vs car collision
    a, b = _Car(0), _Car(1)
    b.positions = [(p[0], p[1], 2.5) for p in a.positions]
    for f in range(150, N):
        a.damage[f] = 20
        b.damage[f] = 12
    # a third car far away hits a wall: loses 50 km/h in 0.2 s, no damage
    w = _Car(2, x0=500.0)
    for f in range(250, N):
        w.speed_kmh[f] = 50.0
    for f in range(245, 250):
        w.speed_kmh[f] = 100.0 - 10 * (f - 244)
    co = actions.find_collisions(_Model([a, b, w]))
    kinds = sorted((c.kind, tuple(c.cars)) for c in co)
    good &= check("car vs car and a wall hit found",
                  kinds == [(actions.KIND_CARS, (0, 1)), (actions.KIND_WALL, (2,))], str(kinds))
    return good


if __name__ == "__main__":
    print("Stunt and collision checks:")
    sys.exit(0 if run() else 1)
