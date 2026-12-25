"""Reader for v2 replays: the format of Custom Shaders Patch 0.3.2 and newer (format 2.0, version 100).

The format is described by CSP at https://docs.acstuff.club/general/replay-format/ (notes in
docs/v2-format.md). In short: the file starts with an original (version 16) replay header with the
car list and one empty frame per car; then a file header "ACRP2", chunks of about 20 s (zstd) made of
segments (stream registry, samples of a stream, events, blobs), and a trailer with the chunk index
and every stream. Streams keep only the rows needed to stay within a tolerance, so rows are irregular;
this reader decodes the streams the program uses and samples them on a fixed grid of FRAME_MS, so a
v2 replay gives the same per-car data as a version 16 one (acreplay.Car).

The decoding follows the format page exactly (checked against its example reader on a real replay:
every stored value equal). Needs zstd: Python 3.14+ has it built in (compression.zstd), older
versions need the `zstandard` package.
"""
import math
import struct
import zlib
from array import array

FRAME_MS = 30.0             # grid the data is sampled on (the old format recorded every 30 ms too)
WHEEL_AIR_N = 10.0          # a wheel with less load than this does not touch the ground (as acreplay)
LAP_RESET_MS = 5000         # the lap timer dropping by more than this ...
LAP_START_MS = 10000        # ... to below this: a new lap
CUT_US = 100                # two rows this close: a cut (teleport, reset), not blended across
GROUPS = ("body", "rot", "inputs", "slow", "dyn:load", "wheel_pos:0", "wheel_pos:1", "wheel_pos:2", "wheel_pos:3")
DROOP_M = 0.012             # suspension within this of its lowest point in the replay: fully extended

# field types: struct code; 10 is f16
TYPES = {0: "f", 1: "d", 2: "b", 3: "B", 4: "h", 5: "H", 6: "i", 7: "I", 8: "q", 9: "Q", 10: "e"}
FLOATS = {0, 1, 10}
# events
EV_LAP, EV_CONTACT, EV_TELEPORT = 6, 12, 16
M64 = (1 << 64) - 1


class V2Error(Exception):
    pass


def _decompressor():
    try:
        from compression import zstd           # Python 3.14+
        return lambda data, size: zstd.decompress(data)
    except ImportError:
        pass
    try:
        import zstandard
    except ImportError as exc:
        raise V2Error("This replay uses the new format of CSP 0.3.2 (v2), which is compressed with zstd. "
                      "Install the zstandard package (pip install zstandard) or use Python 3.14 or newer.") from exc
    d = zstandard.ZstdDecompressor()
    return lambda data, size: d.decompress(data, max_output_size=size + 16)


def is_v2(buf):
    return len(buf) > 64 and struct.unpack_from("<i", buf, 0)[0] == 100 and buf.find(b"ACRP2\0\0\0", 0, 1 << 20) > 0


def fnv1a64(data, h=0xCBF29CE484222325):
    for b in data:
        h = ((h ^ b) * 0x100000001B3) & M64
    return h


def stream_key(domain, owner, name):
    """Key of a built-in stream: FNV-1a 64 of the name, starting from FNV-1a 64 of domain | owner << 8."""
    return fnv1a64(name.encode(), fnv1a64(struct.pack("<Q", domain | owner << 8)))


# ------------------------------------------------------------------ low level
def _varints(d, n, p=0):
    """n LEB128 varints from d at p: (list of unsigned values, new position)."""
    out = []
    append = out.append
    for _ in range(n):
        v = s = 0
        while True:
            b = d[p]
            p += 1
            v |= (b & 0x7f) << s
            if b < 0x80:
                break
            s += 7
        append(v)
    return out, p


def _zz(v):
    return (v >> 1) ^ -(v & 1)


def _round(x):
    """Rounding half away from zero (as C's round(); Python's round() goes to even and would drift)."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def _line(a, b, dt1, dt0):
    """Integer prediction on the line through the two rows before (fixed2t, quat_s3t)."""
    if dt0 == 0:
        return a
    num = (a - b) * dt1
    return a + ((num + dt0 // 2) // dt0 if num >= 0 else -((-num + dt0 // 2) // dt0))


def _f32(vals):
    return array("f", vals).tolist()


def _as_type(vals, typ):
    """Store numbers as the field's type: floats rounded to f32 / f16, integers to their lowest bits."""
    if typ == 0:
        return _f32(vals)
    if typ == 10:
        return [struct.unpack("<e", struct.pack("<e", v))[0] for v in vals]
    if typ == 1:
        return [float(v) for v in vals]
    bits = struct.calcsize(TYPES[typ]) * 8
    mask, signed = (1 << bits) - 1, TYPES[typ].islower()
    return [((v & mask) - (1 << bits)) if signed and (v & mask) >> (bits - 1) else v & mask for v in vals]


def _delta1(comp):
    out, acc = [], 0
    for k, z in enumerate(comp):
        acc = _zz(z) if k == 0 else acc + _zz(z)
        out.append(acc)
    return out


def _delta2(comp):
    x = []
    for r, z in enumerate(comp):
        z = _zz(z)
        x.append(z if r == 0 else x[0] + z if r == 1 else 2 * x[r - 1] - x[r - 2] + z)
    return x


def _fixed2t(comp, t):
    n = []
    for r, z in enumerate(comp):
        pred = 0 if r == 0 else n[r - 1] if r == 1 else _line(n[r - 1], n[r - 2], t[r] - t[r - 1], t[r - 1] - t[r - 2])
        n.append(pred + _zz(z))
    return n


def _fixed(x):
    x *= 65536.0
    return 0 if not math.isfinite(x) else _round(min(max(x, -1e10), 1e10))


def _fixed2v(comp, t, d, s):
    """Position from the row before plus the integral of its derivative (d: f32 values per row)."""
    if not comp:
        return []
    n = [_zz(comp[0])]
    for r in range(1, len(comp)):
        dt = t[r] - t[r - 1]
        step = 0 if dt > 10_000_000 else _round(((_fixed(d[r - 1]) + _fixed(d[r])) * dt) / (2e6 * 65536 * s))
        n.append(n[r - 1] + step + _zz(comp[r]))
    return n


def _column(enc, typ, count, s, data, t, by_comp, deriv):
    """rows x count values of one column, in row order, as the field's type (see the format page)."""
    rows = len(t)
    fmt = TYPES[typ]
    size, n = struct.calcsize(fmt), rows * count
    if enc in (1, 2, 8, 12):                   # byte layouts
        if enc == 8:
            fmt, size = "e", 2
        if enc == 1:
            raw = data[:n * size]
        elif enc in (2, 8):                    # byte planes over all values
            raw = bytearray(n * size)
            for p in range(size):
                raw[p::size] = data[p * n:(p + 1) * n]
        else:                                  # byte_delta: a column per byte of a row, deltas modulo 256
            rs, raw = count * size, bytearray(n * size)
            for j in range(rs):
                acc, col = 0, bytearray(rows)
                for k, x in enumerate(data[j * rows:(j + 1) * rows]):
                    acc = x if k == 0 else (acc + x) & 255
                    col[k] = acc
                raw[j::rs] = col
        if len(raw) != n * size:
            raise V2Error("column too short")
        vals = list(struct.unpack("<%d%s" % (n, fmt), raw))
        return _as_type(vals, typ) if enc == 8 else vals
    quat = enc in (7, 14)
    k = 3 if quat else count
    v, p = _varints(data, rows * k)
    comps = [v[i * rows:(i + 1) * rows] for i in range(k)] if by_comp and rows > 1 else [v[i::k] for i in range(k)]
    if quat:
        if count != 4 or typ != 0:
            raise V2Error("quaternion encoding on a field that is not a quaternion")
        idx = [b & 3 for b in data[p:p + rows]]
        if enc == 7:
            ns, sc = [_delta1(c) for c in comps], 1 / (32767 * 1.41421356237309505)
        else:
            sc, ns = s, [[0] * rows for _ in range(3)]
            for r in range(rows):
                for i in range(3):
                    q = ns[i]
                    if r >= 2 and idx[r] == idx[r - 1] == idx[r - 2]:
                        pred = _line(q[r - 1], q[r - 2], t[r] - t[r - 1], t[r - 1] - t[r - 2])
                    else:
                        pred = 0 if r == 0 else q[r - 1]
                    q[r] = pred + _zz(comps[i][r])
        out = []
        for r in range(rows):
            three = [ns[i][r] * sc for i in range(3)]
            out += three[:idx[r]] + [math.sqrt(max(0.0, 1 - sum(x * x for x in three)))] + three[idx[r]:]
        return _as_type(out, typ)
    res = []
    for ci, comp in enumerate(comps):
        if enc in (3, 5):
            x = _delta1(comp)
        elif enc in (4, 6):
            x = _delta2(comp)
        elif enc == 9:
            x, acc = [], 0
            for r, z in enumerate(comp):
                acc = z if r == 0 else acc ^ z
                x.append(acc)
        elif enc == 10:
            a = []
            for r, z in enumerate(comp):
                z = _zz(z)
                a.append((z if r == 0 else a[0] + z if r == 1 else 2 * a[r - 1] - a[r - 2] + z) & 0xFFFF)
            x = [(y - 65536 if y >= 32768 else y) * 2 * math.pi / 65536 for y in a]
        elif enc == 11:
            x = _fixed2t(comp, t)
        elif enc == 13:
            if deriv is None:
                raise V2Error("fixed2v without its derivative")
            x = _fixed2v(comp, t, deriv[ci::count], s)
        else:
            raise V2Error("unknown encoding %d" % enc)
        if enc in (5, 6, 11, 13):
            x = [y * s for y in x]
        elif typ in FLOATS and enc != 10:
            raise V2Error("integer encoding on a float field")
        res.append(x)
    if count == 1:
        return _as_type(res[0], typ)
    return _as_type([res[ci][r] for r in range(rows) for ci in range(count)], typ)


def _samples(payload, stream, wanted):
    """Times and {field name: values in row order (rows x count)} of a samples segment, for the
    fields in `wanted` (and the fields they need)."""
    rows, nf, flags, tsize = struct.unpack_from("<IHHI", payload, 0)
    if flags & ~3:
        raise V2Error("unknown samples flags %d" % flags)
    tdata = payload[12:12 + tsize]
    if flags & 1:
        (div,), p = _varints(tdata, 1)
    else:
        div, p = 1, 0
    v, _ = _varints(tdata, rows, p)
    t, acc = [], 0
    for k, z in enumerate(v):
        acc = z if k == 0 else acc + _zz(z) * div
        t.append(acc)
    q = 12 + tsize
    cols = []
    for _ in range(nf):
        enc, typ, count, ref, scale, size = struct.unpack_from("<BBBBfI", payload, q)
        cols.append((enc, typ, count, ref, scale, payload[q + 12:q + 12 + size]))
        q += 12 + size
    fields = stream["fields"]
    out = {}

    def column(i):
        name = fields[i]["name"]
        if name in out:
            return out[name]
        enc, typ, count, ref, scale, data = cols[i]
        f = fields[i]
        out[name] = None
        if typ != f["type"] or count != f["count"] or typ not in TYPES:
            return None
        deriv = None
        if enc == 13:
            deriv = column(ref - 1) if 0 < ref <= min(len(cols), len(fields)) and ref - 1 != i else None
            if deriv is None:
                return None
            deriv = _f32(deriv)
        try:
            out[name] = _column(enc, typ, count, scale, data, t, flags & 2, deriv)
        except (V2Error, struct.error, IndexError, ValueError, ZeroDivisionError):
            out[name] = None
        return out[name]

    for i in range(min(nf, len(fields))):
        if fields[i]["name"] in wanted:
            column(i)
    return t, out


# ------------------------------------------------------------------ container
def _prefix(buf):
    """The original-format prefix: (version, weather, track, layout, cars, end offset); cars are
    (id, driver, nation, team, skin, wings)."""
    import acreplay
    r = acreplay._Reader(buf)
    version = r.u32()
    r.f64()                                  # AC's recording interval (15 ms), not used here
    weather, track, layout = r.string(), r.string(), r.string()
    num_cars, _rec, num_frames, num_objects = (r.u32() for _ in range(4))
    if not 1 <= num_cars <= 256:
        raise V2Error("Car count %d is not plausible." % num_cars)
    r.skip((4 + 12 * num_objects) * num_frames)
    cars = []
    for _ in range(num_cars):
        model, driver, nation, team, skin = (r.string() for _ in range(5))
        frame_count, wings = r.u32(), r.u32()
        r.skip(20 + (frame_count - 1) * (256 + 20 + 4 * wings) + 256 + 4 * wings)
        lap_count = r.u32()
        r.skip(8 * lap_count)
        cars.append((model, driver, nation.split(":")[0], team, skin, wings))
    r.u32()                                  # leaderboards
    return version, weather, track, layout, cars, r.pos


def _stream_record(d, p):
    """A stream record (registry segment or trailer) at p: (stream, next position)."""
    size = struct.unpack_from("<I", d, p)[0]
    end = p + 4 + size
    key, n = struct.unpack_from("<QH", d, p + 4)
    q = p + 14
    name = bytes(d[q:q + n]).decode("utf-8", "replace")
    q += n
    domain, owner, clock, period, max_gap, row_size, nf = struct.unpack_from("<BIBIIIH", d, q)
    q += 20
    fields = []
    for _ in range(nf):
        fsize, fn = struct.unpack_from("<HH", d, q)
        fend = q + 2 + fsize
        fname = bytes(d[q + 4:q + 4 + fn]).decode("utf-8", "replace")
        typ, count, interp, tangent, encoding, scale, offset = struct.unpack_from("<BBBBBfI", d, q + 4 + fn)
        fields.append({"name": fname, "type": typ, "count": count, "interp": interp, "tangent": tangent,
                       "scale": scale, "offset": offset})
        q = fend
    if not max_gap:
        max_gap = 4 * period if period else 1_000_000
    return ({"key": key, "name": name, "domain": domain, "owner": owner, "clock": clock, "period": period,
             "max_gap": max_gap, "row_size": row_size, "fields": fields}, end)


class Container:
    """File header, chunks and trailer of a v2 replay (format 2.x)."""

    def __init__(self, buf, prefix_end=None):
        self.buf = buf
        self.unzstd = _decompressor()
        self.streams = {}
        self.chunks = []                     # (offset, seq, start µs, end µs, flags), by sequence number
        trailer = self._trailer()
        hp = trailer["header_offset"] if trailer else (prefix_end if prefix_end is not None else buf.find(b"ACRP2\0\0\0"))
        if hp < 0 or buf[hp:hp + 8] != b"ACRP2\0\0\0":
            raise V2Error("No ACRP2 file header found.")
        major, minor = struct.unpack_from("<HH", buf, hp + 8)
        if major != 2:
            raise V2Error("Replay format %d.%d is not supported (only 2.x)." % (major, minor))
        self.version = (major, minor)
        header_size = struct.unpack_from("<I", buf, hp + 36)[0]
        if trailer:
            offsets = [e[0] for e in trailer["chunks"]]
            self.streams = {s["key"]: s for s in trailer["streams"]}
        else:                                # still recording or left by a crash: walk the chunks
            offsets, p = [], hp + header_size
            while p + 48 <= len(buf) and buf[p:p + 4] == b"CHNK":
                nxt = p + struct.unpack_from("<I", buf, p + 4)[0] + struct.unpack_from("<I", buf, p + 32)[0]
                if nxt > len(buf):
                    break
                offsets.append(p)
                p = nxt
        for p in offsets:
            if buf[p:p + 4] != b"CHNK":
                continue
            hsize, seq, _nseg, t0, t1 = struct.unpack_from("<IIIQQ", buf, p + 4)
            flags = buf[p + 41]
            self.chunks.append((p, seq, t0, t1, flags))
        self.chunks.sort(key=lambda c: c[1])
        if not self.chunks:
            raise V2Error("The replay has no data chunks.")
        self.start_us = self.chunks[0][2]
        self.end_us = max(c[3] for c in self.chunks)

    def _trailer(self):
        """The decoded trailer, or None if the file has no usable one."""
        d = self.buf
        if len(d) < 16 or d[-8:] != b"ACRP2END":
            return None
        start = len(d) - struct.unpack_from("<Q", d, len(d) - 16)[0]
        if start < 0 or d[start:start + 4] != b"TRLR":
            return None
        stored, raw, crc = struct.unpack_from("<III", d, start + 4)
        body = self.unzstd(d[start + 16:start + 16 + stored], raw)
        if zlib.crc32(body) != crc:
            return None
        header_offset, _duration, n, entry = struct.unpack_from("<QQIH", body, 0)
        p = 22
        chunks = []
        for _ in range(n):
            chunks.append(struct.unpack_from("<QQQII", body, p))
            p += entry
        streams = []
        count = struct.unpack_from("<I", body, p)[0]
        p += 4
        for _ in range(count):
            st, p = _stream_record(body, p)
            streams.append(st)
        return {"header_offset": header_offset, "chunks": chunks, "streams": streams}

    def _segments(self, p):
        """Segments (key, kind, count, payload) of the chunk at p; [] if its crc32 does not match."""
        b = self.buf
        hsize, _seq, nseg, _t0, _t1, stored, raw, comp, _flags, _ver, crc = struct.unpack_from("<IIIQQIIBBHI", b, p + 4)
        body = b[p + hsize:p + hsize + stored]
        if len(body) != stored or zlib.crc32(body) != crc:
            return []
        if comp == 1:
            body = self.unzstd(body, raw)
        out, q = [], 0
        for _ in range(nseg):
            if q + 24 > len(body):
                break
            key, kind, _f, count, size, _r = struct.unpack_from("<QHHIII", body, q)
            out.append((key, kind, count, body[q + 24:q + 24 + size]))
            q += 24 + size
        return out

    def samples(self, progress=None):
        """{(car, stream name): [(times, {field: values})] per chunk} for the car streams in GROUPS, and
        the events [(key, time µs, type, flags, payload)] of all chunks, by time."""
        out = {}
        events = []
        segs = []
        for n, (p, _seq, _t0, _t1, _flags) in enumerate(self.chunks):
            if progress:
                progress(n / len(self.chunks))
            segs.append(self._segments(p))
        for ss in segs:                      # registries first: a stream's rows may come in the same chunk
            for key, kind, count, payload in ss:
                if kind == 1:
                    q = 0
                    for _ in range(count):
                        s, q = _stream_record(payload, q)
                        self.streams.setdefault(s["key"], s)
        for ss in segs:
            for key, kind, count, payload in ss:
                if kind == 0:
                    s = self.streams.get(key)
                    if s is None or s["domain"] != 0 or s["name"] not in GROUPS:
                        continue
                    try:
                        ts, fields = _samples(payload, s, WANTED.get(s["name"], ()))
                    except (V2Error, struct.error, IndexError):
                        continue
                    out.setdefault((s["owner"], s["name"]), []).append((ts, fields))
                elif kind == 2:
                    q = 0
                    for _ in range(count):
                        if q + 24 > len(payload):
                            break
                        k, tm, typ, fl, size = struct.unpack_from("<QQHHI", payload, q)
                        events.append((k, tm, typ, fl, bytes(payload[q + 24:q + 24 + size])))
                        q += 24 + size
        events.sort(key=lambda e: e[1])
        return out, events

    def stream(self, car, name):
        return next((s for s in self.streams.values() if s["domain"] == 0 and s["owner"] == car and s["name"] == name), None)


WANTED = {"body": ("pos", "vel"), "rot": ("quat",), "inputs": ("gas", "brake", "gear"),
          "slow": ("lap_time", "last_lap", "lap_count", "dirt", "damage255"), "dyn:load": ("load",),
          "wheel_pos:0": ("sus_pos",), "wheel_pos:1": ("sus_pos",), "wheel_pos:2": ("sus_pos",),
          "wheel_pos:3": ("sus_pos",)}


# ------------------------------------------------------------------ events
def _contacts(events, car_keys, frame):
    """Contacts as CSP recorded them (car_contact events): [{"car", "other", "start", "end" (frames),
    "normal", "point"}]; other == car is a contact with the track or a wall. The payload holds the
    point within the car's bounding box (3 x u8 / 255), the normal (3 x i8 / 127) and the other car;
    an empty one ends the contact."""
    open_, out = {}, []
    for key, t, typ, _fl, body in events:
        if typ != EV_CONTACT or key not in car_keys:
            continue
        car = car_keys[key]
        if len(body) < 7:
            ep = open_.pop(car, None)
            if ep:
                ep["end"] = frame(t)
                out.append(ep)
            continue
        other = body[6]
        ep = open_.get(car)
        if ep is None or ep["other"] != other:
            if ep:
                out.append(ep)
            open_[car] = {"car": car, "other": other, "start": frame(t), "end": frame(t),
                          "normal": tuple((b - 256 if b > 127 else b) / 127.0 for b in body[3:6]),
                          "point": tuple(b / 255.0 for b in body[0:3])}
        else:
            ep["end"] = frame(t)
    out += open_.values()
    n = len(car_keys)
    out = [c for c in out if c["other"] < 256 and (c["other"] == c["car"] or c["other"] < n)]
    out.sort(key=lambda c: (c["start"], c["car"]))
    return out


def _teleports(events, car_keys, frame):
    """[(car, frame, distance m, kind)]: kind 1 = to the pits."""
    out = []
    for key, t, typ, _fl, body in events:
        if typ == EV_TELEPORT and key in car_keys and len(body) >= 5:
            dist, kind = struct.unpack_from("<fB", body, 0)
            out.append((car_keys[key], frame(t), dist, kind))
    return out


def _laps(events, car_keys, start_us):
    """{car: [lap times ms]} from lap_completed events inside the replay."""
    out = {}
    for key, t, typ, _fl, body in events:
        if typ == EV_LAP and key in car_keys and len(body) >= 8 and t >= start_us:
            ms = struct.unpack_from("<I", body, 0)[0]
            if ms > 0:
                out.setdefault(car_keys[key], []).append(ms)
    return out


def _body_columns(fields, ts):
    """[x, y, z, vx, vy, vz] columns of a body segment, or None."""
    p, v = fields.get("pos"), fields.get("vel")
    if p is None or v is None:
        return None
    return [p[0::3], p[1::3], p[2::3], v[0::3], v[1::3], v[2::3]]


# ------------------------------------------------------------------ to a fixed grid
def _concat(parts, decode):
    """Join decoded chunk parts in time order (rows only go forward): (times, columns)."""
    ts_all, cols_all = [], None
    for ts, fields in parts:
        cols = decode(fields, ts)
        if cols is None:
            continue
        if cols_all is None:
            cols_all = [[] for _ in cols]
        for k, t in enumerate(ts):
            if ts_all and t <= ts_all[-1]:
                continue
            ts_all.append(t)
            for c, col in enumerate(cols):
                cols_all[c].append(col[k])
    return ts_all, cols_all


def _plan(ts, grid, max_gap):
    """For every grid time (i, u): the last row at or before it and how far towards the next row it
    is, or u = None to hold row i (no next row, next row more than max_gap later or within CUT_US,
    or exactly on a row). Before the first row: (0, None)."""
    n = len(ts)
    out = []
    i = 0
    for t in grid:
        while i + 1 < n and ts[i + 1] <= t:
            i += 1
        if t <= ts[0] or i + 1 >= n or t == ts[i]:
            out.append((i if t > ts[0] else 0, None))
            continue
        span = ts[i + 1] - ts[i]
        out.append((i, (t - ts[i]) / span if CUT_US < span <= max_gap else None))
    return out


def _resample(ts, cols, grid, interp=0, max_gap=1_000_000, tangents=None, plan=None):
    """Columns on the grid, by the format page's rules: between the last row at or before t and the
    next one, interpolated (0 hold, 1 linear, 3 Catmull-Rom with uneven times, 5 Hermite with the
    derivative columns `tangents`, per second; anything else linear); held when the next row is more
    than max_gap later (car gone) or within CUT_US (a teleport). Before the first row the first row
    is held, so every frame has a value."""
    plan = plan or _plan(ts, grid, max_gap)
    if interp == 0:
        return [[col[i] for i, _u in plan] for col in cols]
    if interp not in (3, 5):
        return [[col[i] if u is None else col[i] + (col[i + 1] - col[i]) * u for i, u in plan] for col in cols]
    n = len(ts)

    def usable(a, b):
        return 0 <= a and b < n and CUT_US < ts[b] - ts[a] <= max_gap
    out = []
    for c, col in enumerate(cols):
        res = []
        seg, m1, m2 = -1, 0.0, 0.0
        for i, u in plan:
            if u is None:
                res.append(col[i])
                continue
            a, b = col[i], col[i + 1]
            if i != seg:                       # tangents of this pair of rows, scaled to its span
                seg = i
                span = ts[i + 1] - ts[i]
                if interp == 5 and tangents is not None:
                    m1, m2 = tangents[c][i] * span / 1e6, tangents[c][i + 1] * span / 1e6
                else:
                    slope = b - a
                    m1 = (b - col[i - 1]) / (ts[i + 1] - ts[i - 1]) * span if usable(i - 1, i) else slope
                    m2 = (col[i + 2] - a) / (ts[i + 2] - ts[i]) * span if usable(i + 1, i + 2) else slope
            u2 = u * u
            u3 = u2 * u
            res.append((2 * u3 - 3 * u2 + 1) * a + (u3 - 2 * u2 + u) * m1 + (-2 * u3 + 3 * u2) * b + (u3 - u2) * m2)
        out.append(res)
    return out


def _field(box, car, group, parts, name, grid, comps=None):
    """A field of a car stream on the grid, by its own interpolation: list of columns, or None."""
    st = box.stream(car, group)
    f = next((x for x in st["fields"] if x["name"] == name), None) if st else None
    if f is None or not parts:
        return None
    count = f["count"]

    def dec(fields, ts):
        v = fields.get(name)
        return None if v is None else [v[c::count] for c in range(count)]
    ts, cols = _concat(parts, dec)
    if not ts:
        return None
    return _resample(ts, cols, grid, f["interp"], st["max_gap"])


def load(buf, path=""):
    """A Replay (acreplay.Replay) from a v2 replay file's bytes."""
    import acreplay
    version, weather, track, layout, heads, prefix_end = _prefix(buf)
    box = Container(buf, prefix_end)
    found, events = box.samples()
    start = box.start_us
    frames = int((box.end_us - start) / (FRAME_MS * 1000)) + 1
    grid = [start + k * FRAME_MS * 1000 for k in range(frames)]
    car_keys = {stream_key(0, i, "car"): i for i in range(len(heads))}
    event_laps = _laps(events, car_keys, start)

    cars = []
    for index, (model, driver, nation, team, skin, wings) in enumerate(heads):
        car = acreplay.Car(index, model, driver, nation, team, skin, frames, wings, 0, [])
        body = found.get((index, "body"))
        st = box.stream(index, "body")
        ts, cols = _concat(body or [], _body_columns)
        if not ts or st is None:
            car.positions = [(0.0, 0.0, 0.0)] * frames
            car.has_positions = False
            cars.append(car)
            continue
        pos_f = next((x for x in st["fields"] if x["name"] == "pos"), {"interp": 1})
        plan = _plan(ts, grid, st["max_gap"])
        x, y, z = _resample(ts, cols[0:3], grid, pos_f["interp"], st["max_gap"], tangents=cols[3:6], plan=plan)
        vx, vy, vz = _resample(ts, cols[3:6], grid, 1, st["max_gap"], plan=plan)
        car.positions = list(zip(x, y, z))
        car.speed_kmh = [3.6 * math.sqrt(a * a + b * b + c * c) for a, b, c in zip(vx, vy, vz)]
        car.vertical_ms = vy
        _hanging(car, box, found, grid, frames)
        _inputs(car, box, found.get((index, "inputs")), grid)
        _slow(car, box, found.get((index, "slow")), grid, frames)
        if event_laps.get(index):            # the game's own lap records (only the local car online)
            car.lap_times_ms = event_laps[index]
        _rot(car, box, found.get((index, "rot")), grid)
        _load(car, box, found.get((index, "dyn:load")), grid, frames)
        car.has_positions = any(p != (0.0, 0.0, 0.0) for p in car.positions[::50])
        cars.append(car)
    if not any(c.has_positions for c in cars):
        raise V2Error("No car in this replay has any position data.")
    replay = acreplay.Replay(path, version, "v2 (CSP 0.3.2+)", FRAME_MS, weather, track, layout, cars)

    def frame(t):
        return max(0, min(frames - 1, int(round((t - start) / (FRAME_MS * 1000)))))
    replay.contacts = _contacts(events, car_keys, frame)
    replay.teleports = _teleports(events, car_keys, frame)
    replay.warnings.append("New replay format of CSP 0.3.2 (v2): read for analysis; it cannot be cut into a "
                           "new replay yet.")
    return replay


def _inputs(car, box, parts, grid):
    for name in ("gas", "brake", "gear"):
        cols = _field(box, car.index, "inputs", parts, name, grid)
        if cols:
            setattr(car, name, bytes(max(0, min(255, int(round(v)))) for v in cols[0]))


def _exact_laps(parts):
    """Lap times from `last_lap`: every change is a completed lap (the value at the start can be a lap
    of the session before). [] when it is not recorded."""
    out = []
    prev = None
    for _ts, fields in parts:
        v = fields.get("last_lap")
        for x in v or ():
            if prev is not None and x != prev and x > 0:
                out.append(x)
            prev = x
    return out


def _slow(car, box, parts, grid, frames):
    lt = _field(box, car.index, "slow", parts, "lap_time", grid)
    if lt:
        timer = [int(v) for v in lt[0]]
        car.lap_time_ms = timer
        laps, lap = [], 0
        times = []
        for k, t in enumerate(timer):
            # a new lap: the timer restarts from (nearly) 0; a timer counting down after a reconnect is not one
            if k and t < LAP_START_MS and t + LAP_RESET_MS < timer[k - 1]:
                lap += 1
                times.append(timer[k - 1])          # the timer just before it restarted: the lap time
            laps.append(lap)
        if times:                                   # the first "lap" holds the time before the start
            usual = sorted(times)[len(times) // 2]
            times = [t for t in times if t <= 2 * usual]
        count = _field(box, car.index, "slow", parts, "lap_count", grid)
        if count and max(count[0]) > 0:
            laps = [max(0, int(v) - 1) for v in count[0]] if min(count[0]) > 0 else [int(v) for v in count[0]]
        car.lap_index = laps if (lap or (count and max(count[0]) > 0)) else None
        car.lap_times_ms = [t for t in times if t > 0]
        exact = _exact_laps(parts or [])
        if exact:                                   # the replay stores the lap times themselves
            car.lap_times_ms = exact
    dirt = _field(box, car.index, "slow", parts, "dirt", grid)
    if dirt:
        car.tire_dirt = [max(int(c[k]) for c in dirt) for k in range(frames)]
        car.tire_dirt_min = [min(int(c[k]) for c in dirt) for k in range(frames)]
    damage = _field(box, car.index, "slow", parts, "damage255", grid)
    if damage:
        car.damage = array("H", (min(65535, sum(int(c[k]) for c in damage)) for k in range(frames)))


def _rot(car, box, parts, grid):
    """Tilt (0 upright, 90 on the side, 180 on the roof) from the orientation (x, y, z, w; car space
    to world space): the up vector's y = 1 - 2 (x² + z²), interpolated linearly."""
    st = box.stream(car.index, "rot")
    if not parts or st is None:
        return

    def dec(fields, ts):
        q = fields.get("quat")
        return None if q is None else [[1.0 - 2.0 * (q[k] * q[k] + q[k + 2] * q[k + 2]) for k in range(0, len(q), 4)]]
    ts, cols = _concat(parts, dec)
    if not ts:
        return
    uy = _resample(ts, cols, grid, 1, st["max_gap"])[0]
    car.tilt_deg = bytes(int(round(math.degrees(math.acos(max(-1.0, min(1.0, u)))))) for u in uy)


def _hanging(car, box, found, grid, frames):
    """wheels_hanging: per frame bit w set (w = 0 front left, 1 front right, 2 rear left, 3 rear
    right) when that wheel's suspension (sus_pos y, the hub in the car's space) is within DROOP_M of
    the lowest value this car reaches in the replay: fully extended, as in the air. The wheel load is
    not recorded for online cars, so this and the vertical speed are what is left to see a jump."""
    cols = []
    for w in range(4):
        c = _field(box, car.index, "wheel_pos:%d" % w, found.get((car.index, "wheel_pos:%d" % w)), "sus_pos", grid)
        if not c or len(c) < 2:
            return
        cols.append(c[1])
    droop = min(min(c) for c in cols) + DROOP_M
    car.wheels_hanging = bytes(sum(1 << w for w, c in enumerate(cols) if c[k] <= droop) for k in range(frames))


def _load(car, box, parts, grid, frames):
    cols = _field(box, car.index, "dyn:load", parts, "load", grid)
    if not cols or max(max(c) for c in cols) <= 125.0:    # not recorded (online cars): unknown
        return
    air = bytearray(frames)
    for k in range(frames):
        air[k] = ((cols[0][k] < WHEEL_AIR_N) | (cols[1][k] < WHEEL_AIR_N) << 1 |
                  (cols[2][k] < WHEEL_AIR_N) << 2 | (cols[3][k] < WHEEL_AIR_N) << 3)
    car.wheels_air = bytes(air)
