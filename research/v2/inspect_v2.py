"""Summary of a v2 (ACRP2) replay with the research decoder (see docs/v2-format.md).

Run:  python inspect_v2.py <replay.acreplay>     (needs: pip install zstandard)

Prints the container layout, which car slot every data set belongs to, laps counted from the
lap timer, and for every car how far its decoded path stays from the paths of the others
(a check that positions decode right: about 1 m for encoding 11, more for encoding 13)."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import decode  # noqa: E402
import v2file  # noqa: E402


def car_of(group):
    """Car slot of a per-car group: byte 1 of its header (schema.parse reads it as part of z1)."""
    return group["z1"] & 0xff


def main(path):
    v = v2file.V2(path)
    print("chunks %d, schema groups %d" % (len(v.chunks), len(v.groups)))
    sets = [g for g in v.groups if g["name"] == "body"]
    print("car slots with data:", [car_of(g) for g in sets])
    mid = len(v.chunks) // 2
    bodies = v.entries(mid, "body")
    paths = []
    for gi, en in bodies:
        f = en["fields"][0]
        cols = decode.values(f, en["times"], en["count"])
        paths.append((car_of(v.groups[gi]), f["enc"] & 0xff, [(cols[0][k] * f["q"], cols[2][k] * f["q"]) for k in range(en["count"])]))
    for car, enc, P in paths:
        others = [p for c, e, Q in paths if c != car and e == 11 for p in Q[::5]]
        if not others:
            continue
        d = [min(math.dist(p, q) for q in others) for p in P[::max(1, len(P) // 20)]]
        print("car %2d encoding %2d: distance to other paths in chunk %d: median %.1f m, max %.1f m" % (
            car, enc, mid, sorted(d)[len(d) // 2], max(d)))
    laps = {}
    for k in range(len(v.chunks)):
        for gi, en in v.entries(k, "slow"):
            g = v.groups[gi]
            names = [f["name"] for f in g["fields"]]
            lt = decode.values(en["fields"][names.index("lap_time")], en["times"], en["count"])[0]
            laps[car_of(g)] = laps.get(car_of(g), 0) + sum(1 for i in range(1, len(lt)) if lt[i] < lt[i - 1] - 5000)
    print("laps from the lap timer:", dict(sorted(laps.items())))


if __name__ == "__main__":
    main(sys.argv[1])
