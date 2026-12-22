"""Decoding of entries and value columns in ACRP2 chunks (research code, see docs/v2-format.md)."""
import math
import struct

def varint(d, p):
    v = s = 0
    while True:
        b = d[p]; p += 1
        v |= (b & 0x7f) << s; s += 7
        if b < 0x80: return v, p

def zz(v):
    return (v >> 1) ^ -(v & 1)

def times(d, p, n, kind):
    """Sample times in µs. kind 3: period, start, then per sample the number of periods (zigzag)
    since the previous one; kind 2: start, then per sample the gap in µs (zigzag)."""
    period = 0
    if kind == 3:
        period, p = varint(d, p)
    start, p = varint(d, p)
    ts = [start]
    for _ in range(n - 1):
        dk, p = varint(d, p)
        ts.append(ts[-1] + (zz(dk) * period if kind == 3 else zz(dk)))
    return period, start, ts, p

def entry(c, at, n, ln):
    d = c[at + 16:at + 16 + ln]
    cnt, nf, x3, tlen = struct.unpack_from("<IHHI", d, 0)
    period, start, ts, p = times(d, 12, cnt, x3)
    q = 12 + tlen
    fields = []
    for _ in range(nf):
        enc, comps, flag, quantum, flen = struct.unpack_from("<HBBfI", d, q)
        fields.append(dict(enc=enc, comps=comps, flag=flag, q=quantum, data=d[q + 12:q + 12 + flen]))
        q += 12 + flen
    return dict(count=cnt, nf=nf, x3=x3, period=period, start=start, times=ts, fields=fields, end=q, size=len(d))

def columns(f, count):
    """First value + deltas per component, zigzag varints."""
    d = f["data"]; p = 0; cols = []
    for _ in range(f["comps"]):
        col = []; v = 0
        for k in range(count):
            x, p = varint(d, p)
            v = zz(x) if k == 0 else v + zz(x)
            col.append(v)
        cols.append(col)
    return cols, p


def raw(f, n):
    d = f["data"]; p = 0; cols = []
    for _ in range(f["comps"]):
        col = []
        for k in range(n):
            x, p = varint(d, p); col.append(zz(x))
        cols.append(col)
    return cols, p

def series(raw_col, mode):
    """Rebuild values from stored numbers: 'cum' first value + deltas; 'lin' linear prediction (2 previous)."""
    out = []
    for k, r in enumerate(raw_col):
        if k == 0: out.append(r)
        elif mode == "cum" or k == 1: out.append(out[-1] + r)
        else: out.append(2 * out[-1] - out[-2] + r)
    return out

def round_half_away(x):
    """CSP rounds halves away from zero (Python's round() goes to the even number: that drifts)."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def linear(col, ts):
    """Encodings 4, 11, 14: prediction from the previous two values, scaled to the time step."""
    o = [col[0]]
    for k in range(1, len(col)):
        d0 = ts[k-1] - ts[k-2] if k > 1 else 0
        pred = 0 if (k == 1 or d0 == 0) else round_half_away((o[-1] - o[-2]) * (ts[k] - ts[k-1]) / d0)
        o.append(o[-1] + pred + col[k])
    return o


def values(f, ts, n):
    """Decoded integer columns of a field without a reference (multiply by f["q"] for floats)."""
    enc = f["enc"] & 0xff
    cols, _ = raw(f, n)
    out = []
    for col in cols:
        if enc in (4, 11, 14):
            out.append(linear(col, ts))
        elif enc == 9:
            o = [_unzig(col[0])]
            for k in range(1, n):
                o.append(o[-1] ^ _unzig(col[k]))
            out.append(o)
        else:
            out.append(series(col, "cum"))
    return out


def _unzig(v):
    """Encoding 9 stores plain (not zigzag) varints: undo the zigzag that raw() applied."""
    return (v << 1) if v >= 0 else ((-v) << 1) - 1


def body(en):
    """(positions, velocities) of a body entry as integer columns: encoding 11 positions are predicted
    from themselves; encoding 13 positions from the average of the previous and current velocity
    (velocity first, encoding 11)."""
    fp, fv = en["fields"]
    ts, n = en["times"], en["count"]
    V = values(fv, ts, n)
    if (fp["enc"] & 0xff) != 13:
        return values(fp, ts, n), V
    rp, _ = raw(fp, n)
    P = []
    for i in range(fp["comps"]):
        o = [rp[i][0]]
        for k in range(1, n):
            dt = (ts[k] - ts[k-1]) / 1e6
            o.append(o[-1] + round_half_away((V[i][k-1] + V[i][k]) / 2 * fv["q"] * dt / fp["q"]) + rp[i][k])
        P.append(o)
    return P, V
