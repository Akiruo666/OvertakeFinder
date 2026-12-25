"""Checks for the v2 replay reader (acreplay_v2) on made-up data, against the rules of CSP's format
page (https://docs.acstuff.club/general/replay-format/). Run: python test_v2.py (also run by selftest.py)."""
import math
import struct
import sys

import acreplay_v2 as v2


def check(label, ok, detail=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", label, ("  (" + detail + ")") if detail else ""))
    return ok


def varint(v):
    out = bytearray()
    while True:
        b = v & 0x7f
        v >>= 7
        out.append(b | (0x80 if v else 0))
        if not v:
            return bytes(out)


def zz(v):
    return (v << 1) ^ (v >> 63) if v >= 0 else ((-v) << 1) - 1


def segment(rows, t_flags, times, columns):
    """A samples payload: columns are (encoding, type, count, ref, scale, bytes)."""
    out = struct.pack("<IHHI", rows, len(columns), t_flags, len(times)) + times
    for enc, typ, count, ref, scale, data in columns:
        out += struct.pack("<BBBBfI", enc, typ, count, ref, scale, len(data)) + data
    return out


def stream(*fields):
    return {"fields": [{"name": n, "type": t, "count": c} for n, t, c in fields]}


def run():
    good = True
    good &= check("halves round away from zero", [v2._round(x) for x in (0.5, 1.5, -0.5, -659.5, 2.4)] == [1, 2, -1, -660, 2])
    good &= check("built-in stream keys (FNV-1a 64 from domain and owner)",
                  v2.stream_key(0, 0, "car") == v2.fnv1a64(b"car", v2.fnv1a64(struct.pack("<Q", 0))) and
                  v2.stream_key(0, 1, "car") != v2.stream_key(0, 0, "car"))
    # time column with a divisor (flag 1), delta1 integers and fixed1 floats
    times = varint(30000) + varint(5_000_000) + varint(zz(1)) + varint(zz(4))
    payload = segment(3, 1, times, [(3, 6, 1, 0, 0.0, varint(zz(100)) + varint(zz(5)) + varint(zz(-2))),
                                    (5, 0, 1, 0, 0.5, varint(zz(10)) + varint(zz(1)) + varint(zz(1)))])
    t, cols = v2._samples(payload, stream(("lap", 6, 1), ("x", 0, 1)), {"lap", "x"})
    good &= check("time divisor, delta1 and fixed1", t == [5_000_000, 5_030_000, 5_150_000] and
                  cols["lap"] == [100, 105, 103] and cols["x"] == [5.0, 5.5, 6.0], "%s %s" % (t, cols))
    # delta2 (not scaled by time) and xor1
    payload = segment(4, 0, varint(0) + varint(zz(10)) * 3, [
        (4, 6, 1, 0, 0.0, b"".join(varint(zz(x)) for x in (100, 30, 0, 1))),
        (9, 3, 1, 0, 0.0, varint(3) + varint(3 ^ 1) + varint(1 ^ 4) + varint(0))])
    t, cols = v2._samples(payload, stream(("timer", 6, 1), ("gear", 3, 1)), {"timer", "gear"})
    good &= check("delta2 and xor1", cols["timer"] == [100, 130, 160, 191] and cols["gear"] == [3, 1, 4, 4], str(cols))
    # fixed2t: a line through the two rows before, in time, with integer rounding
    ts = [0, 30000, 60000, 150000, 180000]
    true = [1000, 1918, 2836, 5590, 6508]
    n = v2._fixed2t([zz(true[0]), zz(true[1] - true[0]), 0, 0, 0], ts)
    good &= check("fixed2t with irregular time steps", n == true, str(n))
    # rows stored component by component (flag 2) versus row by row
    data_comp = b"".join(varint(zz(x)) for x in (1, 1, 1, 7, 0, 0))     # x: 1,2,3  y: 7,7,7
    data_rows = b"".join(varint(zz(x)) for x in (1, 7, 1, 0, 1, 0))
    tcol = varint(0) + varint(zz(10)) * 2
    a = v2._samples(segment(3, 2, tcol, [(3, 6, 2, 0, 0.0, data_comp)]), stream(("v", 6, 2)), {"v"})[1]["v"]
    b = v2._samples(segment(3, 0, tcol, [(3, 6, 2, 0, 0.0, data_rows)]), stream(("v", 6, 2)), {"v"})[1]["v"]
    good &= check("columns by component (flag 2) and by row", a == b == [1, 7, 2, 7, 3, 7], "%s %s" % (a, b))
    # fixed2v: position from the derivative; constant 10 m/s over 30 ms steps needs no corrections
    vel = (5, 0, 1, 0, 0.0125, b"".join(varint(zz(x)) for x in (800, 0, 0)))
    pos = (13, 0, 1, 2, 0.001, varint(zz(1000)) + varint(0) + varint(0))
    cols = v2._samples(segment(3, 0, varint(0) + varint(zz(30000)) * 2, [pos, vel]),
                       stream(("pos", 0, 1), ("vel", 0, 1)), {"pos"})[1]
    good &= check("fixed2v integrates its derivative", [round(x, 4) for x in cols["pos"]] == [1.0, 1.3, 1.6], str(cols["pos"]))
    # quat_s3t: the index bytes after the varints; the prediction restarts where the index changes
    s = 8.75e-5
    a1 = round(0.1 / s)
    vals = [zz(a1), zz(0), zz(0), zz(0), zz(0), zz(0), zz(0), zz(0), zz(0)]
    payload = segment(3, 2, varint(0) + varint(zz(30000)) * 2, [(14, 0, 4, 0, s, b"".join(varint(x) for x in vals) + bytes([3, 3, 1]))])
    q = v2._samples(payload, stream(("quat", 0, 4)), {"quat"})[1]["quat"]
    big = math.sqrt(1 - (a1 * s) ** 2)
    good &= check("quat_s3t with the dropped component switching", abs(q[3] - big) < 1e-6 and abs(q[9] - big) < 1e-6 and
                  abs(q[8] - a1 * s) < 1e-6, str([round(x, 3) for x in q]))
    # sampling: Hermite with the derivative, hold over a gap longer than max_gap and across a cut
    ts = [0, 1_000_000, 1_000_050, 2_000_000, 10_000_000]
    col = [0.0, 10.0, 50.0, 60.0, 70.0]
    out = v2._resample(ts, [col], [500_000, 1_000_020, 1_500_000, 5_000_000], 1, 2_000_000)[0]
    good &= check("sampling: linear, a cut is held, a long gap is held", [round(x, 2) for x in out] == [5.0, 10.0, 55.0, 60.0], str(out))
    herm = v2._resample([0, 1_000_000], [[0.0, 10.0]], [500_000], 5, 2_000_000, tangents=[[0.0, 0.0]])[0]
    good &= check("sampling: Hermite with the stored derivative", abs(herm[0] - 5.0) < 1e-9, str(herm))
    # car_contact events: keyed by the car's key; an empty payload ends the contact
    keys = {v2.stream_key(0, i, "car"): i for i in range(4)}
    k1, k3 = v2.stream_key(0, 1, "car"), v2.stream_key(0, 3, "car")
    ev = [(k1, 1_030_000, 12, 0, bytes([238, 116, 255, 105, 254, 186, 2, 255, 32])),
          (k1, 1_060_000, 12, 0, bytes([238, 116, 255, 105, 254, 186, 2, 255, 32])),
          (k1, 1_120_000, 12, 0, b""),
          (k3, 1_300_000, 12, 0, bytes([125, 0, 104, 212, 44, 110, 3, 0, 46])),
          (k3, 1_390_000, 12, 0, b"")]
    got = v2._contacts(ev, keys, lambda t: int(round((t - 1_000_000) / 30000)))
    good &= check("car_contact events by car key", [(c["car"], c["other"], c["start"], c["end"]) for c in got] ==
                  [(1, 2, 1, 4), (3, 3, 10, 13)] and abs(got[0]["normal"][0] - 105 / 127) < 1e-9,
                  str([(c["car"], c["other"], c["start"], c["end"]) for c in got]))
    good &= check("v2 files are recognised", v2.is_v2(struct.pack("<i", 100) + b"\0" * 100 + b"ACRP2\0\0\0" + b"\0" * 10)
                  and not v2.is_v2(struct.pack("<i", 16) + b"\0" * 200))
    return good


if __name__ == "__main__":
    print("v2 reader checks:")
    sys.exit(0 if run() else 1)
