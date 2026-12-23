"""Checks for the v2 replay reader (acreplay_v2) on made-up data: the decoding rules that were
confirmed against CSP's own values (docs/v2-format.md). Run: python test_v2.py (also run by selftest.py)."""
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


def run():
    good = True
    good &= check("halves round away from zero", [v2._round(x) for x in (0.5, 1.5, -0.5, -659.5, 2.4)] == [1, 2, -1, -660, 2])
    # linear prediction scaled to the time step: a car at constant speed needs no corrections
    ts = [0, 30000, 60000, 150000, 180000]
    true = [1000, 1918, 2836, 5590, 6508]               # 30.6 m/s in mm
    col = [true[0], true[1] - true[0], 0, 0, 0]
    good &= check("linear prediction with irregular time steps", v2._linear(col, ts) == true, str(v2._linear(col, ts)))
    # an entry: time list kind 3 (period, start, periods per step) and one field with encoding 5
    times = varint(30000) + varint(5_000_000) + varint(zz(1)) + varint(zz(4))
    data = varint(zz(100)) + varint(zz(5)) + varint(zz(-2))
    field = struct.pack("<HBBfI", 5, 1, 0, 0.5, len(data)) + data
    entry = struct.pack("<IHHI", 3, 1, 3, len(times)) + times + field
    ts, fields = v2._entry(entry, ["speed"])
    vals = v2._columns(fields["speed"], ts)[0]
    good &= check("entry: times and differences", ts == [5_000_000, 5_030_000, 5_150_000] and vals == [100, 105, 103],
                  "%s %s" % (ts, vals))
    # encoding 9: XOR on plain varints (gear 3 -> 1 -> 4)
    d9 = varint(3) + varint(3 ^ 1) + varint(1 ^ 4)
    f9 = {"enc": 9, "comps": 1, "q": 0.0, "data": d9}
    good &= check("encoding 9 is XOR with the previous value", v2._columns(f9, [0, 1, 2])[0] == [3, 1, 4])
    # quaternion: prediction restarts when the omitted component changes
    q = 1.0 / 8.75e-5
    a = round(0.1 * q)
    cols = [[zz(a), zz(0), zz(0)], [zz(0), zz(0), zz(0)], [zz(0), zz(0), zz(0)]]
    d14 = b"".join(varint(x) for c in cols for x in c) + varint(3) + varint(3) + varint(1)
    quats = v2._quaternions({"enc": 14, "comps": 4, "q": 8.75e-5, "data": d14}, [0, 30000, 60000])
    good &= check("quaternion with the omitted component switching", abs(quats[2][1] - (1 - 0.1 ** 2) ** 0.5) < 1e-3
                  and abs(quats[0][3] - (1 - 0.1 ** 2) ** 0.5) < 1e-3, str([[round(x, 3) for x in qq] for qq in quats]))
    # contact records: car 1 (the local car: it has a collision record) touches car 2, which is the
    # only car near; car 3 touches a wall
    import acreplay
    def rec(key, t, body):
        return key + struct.pack("<QII", t, v2.CONTACT, len(body)) + body
    k1, k3 = b"\x11" * 8, b"\x33" * 8
    blob = (rec(k1, 1_030_000, bytes([238, 116, 255, 105, 254, 186, 2, 255, 32])) +
            rec(k1, 1_060_000, bytes([238, 116, 255, 105, 254, 186, 2, 255, 32])) + rec(k1, 1_120_000, b"") +
            rec(k3, 1_300_000, bytes([125, 0, 104, 212, 44, 110, 3, 0, 46])) + rec(k3, 1_390_000, b"") +
            k1 + struct.pack("<QII", 1_030_000, v2.COLLISION, 2) + b"\x01\x1e")
    records = v2._records(blob)
    cars = []
    for i, x in enumerate((0.0, 0.0, 2.5, 300.0)):
        c = acreplay.Car(i, "m", "d%d" % i, "", "", "", 20, 0, 0, [])
        c.positions = [(x, 0.0, 0.0)] * 20
        c.has_positions = i > 0
        cars.append(c)
    got = v2._contacts(records, cars, 1_000_000)
    want = [(1, 2, 1, 4), (3, 3, 10, 13)]
    good &= check("contact records: car found from the other car's neighbour and from wall contacts",
                  [(c["car"], c["other"], c["start"], c["end"]) for c in got] == want and
                  abs(got[0]["normal"][0] - 105 / 127) < 1e-9 and abs(got[0]["point"][0] - 238 / 255) < 1e-9,
                  str([(c["car"], c["other"], c["start"], c["end"]) for c in got]))
    good &= check("v2 files are recognised", v2.is_v2(struct.pack("<I", 100) + b"\0" * 100 + b"ACRP2" + b"\0" * 10)
                  and not v2.is_v2(struct.pack("<I", 16) + b"\0" * 200))
    return good


if __name__ == "__main__":
    print("v2 reader checks:")
    sys.exit(0 if run() else 1)
