"""Decoding of entries and value columns in ACRP2 chunks (research code, see docs/v2-format.md)."""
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

def values(f, ts, n):
    """Decoded integer columns of a field, by its encoding (low byte of the field header)."""
    enc = f["enc"] & 0xff
    cols, _ = raw(f, n)
    out = []
    for col in cols:
        if enc in (4, 11):
            o = [col[0]]
            for k in range(1, n):
                d0 = ts[k-1] - ts[k-2] if k > 1 else 0
                pred = 0 if k == 1 or not d0 else round((o[-1] - o[-2]) * (ts[k] - ts[k-1]) / d0)
                o.append(o[-1] + pred + col[k])
            out.append(o)
        else:
            out.append(series(col, "cum"))
    return out


def velocity(fv, pos_ints, qp, ts, n):
    """Velocity columns (integers of fv's quantum) of a body entry with encoding-11 positions:
    each sample is the change in position since the previous sample divided by the time step,
    plus the stored correction (the first sample is stored as it is)."""
    rv, _ = raw(fv, n)
    out = []
    for i in range(fv["comps"]):
        col = [rv[i][0]]
        for k in range(1, n):
            dt = (ts[k] - ts[k-1]) / 1e6
            pred = round((pos_ints[i][k] - pos_ints[i][k-1]) * qp / dt / fv["q"]) if dt else col[-1]
            col.append(pred + rv[i][k])
        out.append(col)
    return out
