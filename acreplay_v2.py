"""Reader for v2 replays: the format of Custom Shaders Patch 0.3.2 and newer (format version 100).

The layout is described in docs/v2-format.md. In short: the old header (track, cars) is still there,
but every car has a single empty frame; the driving data is in a container "ACRP2" after it:
zstd-compressed chunks of about 20 s, and a trailer with a schema (groups of fields per car).
Every value is stored only when it moved away from a prediction, so samples are irregular; this
reader decodes the groups the program uses and samples them on a fixed grid of FRAME_MS, so a v2
replay gives the same per-car data as a version 16 one (acreplay.Car).

Decoding was checked against CSP's own values (ac.ReplayFile():sample()): positions within about
1 mm (1 cm for car 0), velocities exact. Needs zstd: Python 3.14+ has it built in
(compression.zstd), older versions need the `zstandard` package.
"""
import math
import struct
from array import array

FRAME_MS = 30.0             # grid the data is sampled on (the old format recorded every 30 ms too)
WHEEL_AIR_N = 10.0          # a wheel with less load than this does not touch the ground (as acreplay)
LAP_RESET_MS = 5000         # the lap timer dropping by more than this ...
LAP_START_MS = 10000        # ... to below this: a new lap
HOLD_GAP_US = 2_000_000     # samples further apart than this are not interpolated (car away)
GROUPS = ("body", "rot", "inputs", "slow", "dyn:load", "wheel_pos:0", "wheel_pos:1", "wheel_pos:2", "wheel_pos:3")
DROOP_M = 0.012             # suspension within this of its lowest point in the replay: fully extended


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
    return len(buf) > 64 and struct.unpack_from("<I", buf, 0)[0] == 100 and buf.find(b"ACRP2", 0, 1 << 20) > 0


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
    """CSP rounds halves away from zero (Python's round() would drift)."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def _linear(col, ts):
    o = [col[0]]
    for k in range(1, len(col)):
        d0 = ts[k - 1] - ts[k - 2] if k > 1 else 0
        pred = 0 if (k == 1 or d0 == 0) else _round((o[-1] - o[-2]) * (ts[k] - ts[k - 1]) / d0)
        o.append(o[-1] + pred + col[k])
    return o


def _columns(field, ts):
    """Decoded integer columns of a field (encodings 3, 4, 5, 9, 11, 14; 13 is done in _body)."""
    enc = field["enc"] & 0xff
    n = len(ts)
    raw, _ = _varints(field["data"], n * field["comps"])
    out = []
    for c in range(field["comps"]):
        col = raw[c * n:(c + 1) * n]
        if enc == 9:                         # XOR with the previous value, plain varints
            o = [col[0]]
            for k in range(1, n):
                o.append(o[-1] ^ col[k])
        else:
            col = [_zz(x) for x in col]
            if enc in (4, 11, 14):
                o = _linear(col, ts)
            else:                            # 3, 5: first value, then differences
                o = []
                acc = 0
                for k, x in enumerate(col):
                    acc = x if k == 0 else acc + x
                    o.append(acc)
        out.append(o)
    return out


def _body(fields, ts):
    """(positions, velocities) in metres and m/s, as lists of 3 columns."""
    fp, fv = fields[0], fields[1]
    V = _columns(fv, ts)
    if (fp["enc"] & 0xff) == 13:             # position from the average velocity (velocity first)
        n = len(ts)
        raw, _ = _varints(fp["data"], n * 3)
        P = []
        for c in range(3):
            r = [_zz(x) for x in raw[c * n:(c + 1) * n]]
            o = [r[0]]
            vc = V[c]
            for k in range(1, n):
                dt = (ts[k] - ts[k - 1]) / 1e6
                o.append(o[-1] + _round((vc[k - 1] + vc[k]) / 2 * fv["q"] * dt / fp["q"]) + r[k])
            P.append(o)
    else:
        P = _columns(fp, ts)
    return ([[x * fp["q"] for x in col] for col in P], [[x * fv["q"] for x in col] for col in V])


# ------------------------------------------------------------------ container
def _schema(t):
    """Stream descriptors (groups) of the decoded trailer. The trailer starts with the chunk index
    (u64, u64, u32 chunk count, u16 entry width, entries), then u32 descriptor count and per
    descriptor: u32 length (excluding itself), u64 stream id, u16 name length, name, u8 kind
    (0 car, 2 session), u32 car slot, u8 flag, u32 interval µs, u32, u32 state size, u16 field
    count, fields (u16 length excluding itself, u16 name length, name, 5 x u8, f32, u32)."""
    chunks, width = struct.unpack_from("<IH", t, 16)
    p = 22 + width * chunks
    count = struct.unpack_from("<I", t, p)[0]
    p += 4
    groups = []
    for _ in range(count):
        size, sid, n = struct.unpack_from("<IQH", t, p)
        name = t[p + 14:p + 14 + n].decode("ascii", "replace")
        q = p + 14 + n
        kind, car = t[q], struct.unpack_from("<I", t, q + 1)[0]
        nf = struct.unpack_from("<H", t, q + 18)[0]
        q += 20
        fields = []
        for _ in range(nf):
            rs, nl = struct.unpack_from("<HH", t, q)
            fields.append(t[q + 4:q + 4 + nl].decode("ascii", "replace"))
            q += 2 + rs
        groups.append({"name": name, "kind": kind, "car": car, "fields": fields, "id": sid})
        p += 4 + size
    return groups


def _entries(c, groups):
    """(group index, entry data) for the sample blocks of an unpacked chunk, and the data of its
    event blocks. A chunk is a row of blocks: u64 stream id, u32 block type (0 samples, 1 stream
    descriptors, 2 events), u32 item count, u64 payload length, payload."""
    by_id = {g["id"]: i for i, g in enumerate(groups)}
    p = 0
    out = []
    events = []
    while p + 24 <= len(c):
        sid, typ, _n, ln = struct.unpack_from("<QIIQ", c, p)
        end = p + 24 + ln
        if end > len(c):
            break
        if typ == 0:
            out.append((by_id.get(sid), c[p + 24:end]))
        elif typ == 2:
            events.append(c[p + 24:end])
        p = end
    return out, b"".join(events)


def _entry(data, fields_wanted):
    """Times (µs) and the decoded fields of one entry; fields_wanted: names in schema order."""
    cnt, nf, kind, tlen = struct.unpack_from("<IHHI", data, 0)
    vals, _ = _varints(data[12:12 + tlen], cnt + (1 if kind == 3 else 0))
    if kind == 3:
        period, start = vals[0], vals[1]
        ts = [start]
        for v in vals[2:2 + cnt - 1]:
            ts.append(ts[-1] + _zz(v) * period)
    else:
        start = vals[0]
        ts = [start]
        for v in vals[1:cnt]:
            ts.append(ts[-1] + _zz(v))
    q = 12 + tlen
    fields = []
    for _ in range(nf):
        enc, comps, _flag, quantum, flen = struct.unpack_from("<HBBfI", data, q)
        fields.append({"enc": enc, "comps": comps, "q": quantum, "data": data[q + 12:q + 12 + flen]})
        q += 12 + flen
    return ts, dict(zip(fields_wanted, fields))


class Container:
    def __init__(self, buf):
        a = buf.find(b"ACRP2")
        if a < 0:
            raise V2Error("No ACRP2 container in this file.")
        self.buf = buf
        self.unzstd = _decompressor()
        self.chunks = []
        p = a + 48
        while buf[p:p + 4] == b"CHNK":
            t0, t1 = struct.unpack_from("<QQ", buf, p + 16)
            cs, us = struct.unpack_from("<II", buf, p + 32)
            self.chunks.append((p + 48, cs, us, t0, t1))
            p += 48 + cs
        if not self.chunks:
            raise V2Error("The ACRP2 container has no data chunks.")
        if buf[p:p + 4] != b"TRLR":
            raise V2Error("The trailer of the ACRP2 container is missing.")
        cs, us = struct.unpack_from("<II", buf, p + 4)
        trailer = self.unzstd(buf[p + 16:p + 16 + cs], us)
        self.groups = _schema(trailer)
        if not self.groups:
            raise V2Error("No stream descriptors in the replay trailer.")
        self.start_us = self.chunks[0][3]
        self.end_us = self.chunks[-1][4]

    def samples(self, progress=None):
        """{(car, group): [(times, {field: field data}) per chunk]} collected over all chunks, and
        the event records [(key, time µs, type, body)] of all chunks."""
        out = {}
        records = []
        for n, (p, cs, us, _t0, _t1) in enumerate(self.chunks):
            if progress:
                progress(n / len(self.chunks))
            c = self.unzstd(self.buf[p:p + cs], us)
            entries, events = _entries(c, self.groups)
            records += _records(events)
            for gi, data in entries:
                if gi is None or gi >= len(self.groups):
                    continue
                g = self.groups[gi]
                if g["kind"] != 0 or g["name"] not in GROUPS:
                    continue
                ts, fields = _entry(data, g["fields"])
                out.setdefault((g["car"], g["name"]), []).append((ts, fields))
        return out, records


# ------------------------------------------------------------------ events
CONTACT = 0x4000000c        # record type of a contact; an empty record ends the contact
COLLISION = 0x20000008      # record type of a collision (only the local car has them)
IDENTITY = 0x4000000b       # u32 3, then model, skin, driver, nation, team (u16 length + bytes each)
CONTACT_NEAR_M = 5.0        # the car closest to the other car within this distance is the car itself


def _records(d):
    """Records of an event block: 8-byte key (one per car, a hash), u64 time µs, u32 type, u32 size, body."""
    out = []
    p = 0
    while p + 24 <= len(d):
        key = bytes(d[p:p + 8])
        t, typ, size = struct.unpack_from("<QII", d, p + 8)
        if p + 24 + size > len(d):
            break
        out.append((key, t, typ, bytes(d[p + 24:p + 24 + size])))
        p += 24 + size
    return out


def _identities(records, cars):
    """{key: car index} from the identity records, where model, skin and driver name one car only."""
    slots = {}
    for c in cars:
        slots.setdefault((c.model, c.skin, c.driver), []).append(c.index)
    out = {}
    for key, _t, typ, body in records:
        if typ != IDENTITY or len(body) < 14:
            continue
        p, vals = 4, []
        try:
            for _ in range(5):
                n = struct.unpack_from("<H", body, p)[0]
                vals.append(body[p + 2:p + 2 + n].decode("utf-8", "replace"))
                p += 2 + n
        except struct.error:
            continue
        match = slots.get((vals[0], vals[1], vals[2]), [])
        if len(match) == 1:
            out[key] = match[0]
    return out


def _contacts(records, cars, start_us):
    """Contacts as CSP recorded them: [{"car", "other", "start", "end" (frames), "normal", "point"}];
    other == car is a contact with the track or a wall. A contact record (9 bytes) holds the point
    on the car (3 x u8 / 255, 0..1 over the car's box), the normal (3 x i8 / 127) and the other car.
    It does not say whose it is: its key is the car's entity id. The identity records of the same key
    name the car (model, skin, driver). Where they do not (missing or ambiguous), the car is found from
    the records: for a wall the other car is the car itself; for a car contact it is the car closest to
    the other car at that moment. Every record votes, the car with most votes wins; on a tie the
    car reading wins for a key that also has collision records (the local car, whose contacts with
    other cars are recorded), else the wall reading."""
    frames = len(cars[0].positions) if cars else 0
    def frame(t):
        return max(0, min(frames - 1, int(round((t - start_us) / (FRAME_MS * 1000)))))
    colliding = {r[0] for r in records if r[2] == COLLISION}
    known = _identities(records, cars)
    episodes = {}                                   # key -> [[(frame, other, normal, point)], end frame]
    for key, t, typ, body in sorted((r for r in records if r[2] == CONTACT), key=lambda r: r[1]):
        eps = episodes.setdefault(key, [])
        if len(body) < 7:                           # end of a contact
            if eps and eps[-1][1] is None:
                eps[-1][1] = frame(t)
            continue
        point = tuple(b / 255.0 for b in body[0:3])
        normal = tuple((b - 256 if b > 127 else b) / 127.0 for b in body[3:6])
        sample = (frame(t), body[6], normal, point)
        if eps and eps[-1][1] is None:
            eps[-1][0].append(sample)
        else:
            eps.append([[sample], None])
    out = []
    for key, eps in episodes.items():
        votes = {}
        for samples, _end in eps:
            for f, other, _n, _p in samples:
                cands = {other}
                if other < len(cars) and cars[other].has_positions:
                    po = cars[other].positions[f]
                    near = min(((math.dist(c.positions[f], po), c.index) for c in cars
                                if c.has_positions and c.index != other), default=None)
                    if near and near[0] <= CONTACT_NEAR_M:
                        cands.add(near[1])
                for c in cands:
                    votes[c] = votes.get(c, 0) + 1
        if not eps:                                 # only an end record (a baseline record)
            continue
        if key in known:
            votes = {known[key]: 1}
        if not votes:
            continue
        first_other = eps[0][0][0][1]
        wall_first = key not in colliding
        car = max(votes, key=lambda c: (votes[c], (c == first_other) == wall_first))
        if car >= len(cars):
            continue
        for samples, end in eps:
            others = [o for _f, o, _n, _p in samples]
            other = max(set(others), key=others.count)
            if other >= len(cars):
                continue
            out.append({"car": car, "other": other, "start": samples[0][0],
                        "end": end if end is not None else samples[-1][0],
                        "normal": samples[0][2], "point": samples[0][3]})
    out.sort(key=lambda c: (c["start"], c["car"]))
    return out


def _body_columns(fields, ts):
    if "pos" not in fields or "vel" not in fields:
        return None
    P, V = _body([fields["pos"], fields["vel"]], ts)
    return P + V


# ------------------------------------------------------------------ to a fixed grid
def _grid_index(ts_all, grid):
    """For every grid time: (i, a) so that value = v[i] + (v[i+1] - v[i]) * a; a = 0 holds a value."""
    out = []
    i = 0
    n = len(ts_all)
    for t in grid:
        while i + 1 < n and ts_all[i + 1] <= t:
            i += 1
        if t <= ts_all[0] or i + 1 >= n:
            out.append((min(i, n - 1) if t > ts_all[0] else 0, 0.0))
            continue
        span = ts_all[i + 1] - ts_all[i]
        out.append((i, (t - ts_all[i]) / span if 0 < span <= HOLD_GAP_US else 0.0))
    return out


def _resample(cols, idx, step=False):
    out = []
    for col in cols:
        n = len(col)
        if step:
            out.append([col[i] for i, _a in idx])
        else:
            out.append([col[i] + (col[i + 1] - col[i]) * a if a and i + 1 < n else col[i] for i, a in idx])
    return out


def _concat(parts, decode):
    """Join decoded chunk parts in time order (dropping repeated times): (times, columns)."""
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


def load(buf, path=""):
    """A Replay (acreplay.Replay) from a v2 replay file's bytes."""
    import acreplay
    r = acreplay._Reader(buf)
    version = r.u32()
    r.f64()                                  # 15 ms: the game's own rate, not used here
    weather, track, layout = r.string(), r.string(), r.string()
    num_cars, _rec, num_frames, num_objects = (r.u32() for _ in range(4))
    if not 1 <= num_cars <= 256:
        raise V2Error("Car count %d is not plausible." % num_cars)
    r.skip((4 + 12 * num_objects) * num_frames)
    heads = []
    for _ in range(num_cars):
        model, driver, nation, team, skin = (r.string() for _ in range(5))
        frame_count, wings = r.u32(), r.u32()
        r.skip(20 + (frame_count - 1) * (256 + 20 + 4 * wings) + 256 + 4 * wings)
        lap_count = r.u32()
        r.skip(8 * lap_count)
        heads.append((model, driver, nation, team, skin, wings))

    box = Container(buf)
    found, records = box.samples()
    start = box.start_us
    frames = int((box.end_us - start) / (FRAME_MS * 1000)) + 1
    grid = [start + k * FRAME_MS * 1000 for k in range(frames)]

    cars = []
    for index, (model, driver, nation, team, skin, wings) in enumerate(heads):
        car = acreplay.Car(index, model, driver, nation, team, skin, frames, wings, 0, [])
        body = found.get((index, "body"))
        if not body:
            car.positions = [(0.0, 0.0, 0.0)] * frames
            car.has_positions = False
            cars.append(car)
            continue
        ts, cols = _concat(body, _body_columns)
        idx = _grid_index(ts, grid)
        x, y, z, vx, vy, vz = _resample(cols, idx)
        car.positions = list(zip(x, y, z))
        car.speed_kmh = [3.6 * math.sqrt(a * a + b * b + c * c) for a, b, c in zip(vx, vy, vz)]
        car.vertical_ms = vy
        _hanging(car, [found.get((index, "wheel_pos:%d" % w)) for w in range(4)], grid, frames)
        _inputs(car, found.get((index, "inputs")), grid, frames)
        _slow(car, found.get((index, "slow")), grid, frames)
        _rot(car, found.get((index, "rot")), grid, frames)
        _load(car, found.get((index, "dyn:load")), grid, frames)
        car.has_positions = any(p != (0.0, 0.0, 0.0) for p in car.positions[::50])
        cars.append(car)
    if not any(c.has_positions for c in cars):
        raise V2Error("No car in this replay has any position data.")
    replay = acreplay.Replay(path, version, "v2 (CSP 0.3.2+)", FRAME_MS, weather, track, layout, cars)
    replay.contacts = _contacts(records, cars, start)
    replay.warnings.append("New replay format of CSP 0.3.2 (v2): read for analysis; it cannot be cut into a "
                           "new replay yet.")
    return replay


def _field_columns(parts, name, grid, step=True, scale=False):
    """A field of a group on the grid: list of columns, or None."""
    def dec(fields, ts):
        f = fields.get(name)
        if f is None:
            return None
        cols = _columns(f, ts)
        return [[x * f["q"] for x in c] for c in cols] if scale else cols
    if not parts:
        return None
    ts, cols = _concat(parts, dec)
    if not ts:
        return None
    return _resample(cols, _grid_index(ts, grid), step=step)


def _exact_laps(parts):
    """Lap times from `last_lap`: every change is a completed lap (the value at the start can be a lap
    of the session before). [] when it is not recorded."""
    out = []
    prev = None
    for ts, fields in parts:
        f = fields.get("last_lap")
        if f is None:
            continue
        for v in _columns(f, ts)[0]:
            if prev is not None and v != prev and v > 0:
                out.append(v)
            prev = v
    return out


def _inputs(car, parts, grid, frames):
    for name, attr in (("gas", "gas"), ("brake", "brake"), ("gear", "gear")):
        cols = _field_columns(parts, name, grid)
        if cols:
            setattr(car, attr, bytes(max(0, min(255, int(v))) for v in cols[0]))


def _slow(car, parts, grid, frames):
    lt = _field_columns(parts, "lap_time", grid)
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
        count = _field_columns(parts, "lap_count", grid)
        if count and max(count[0]) > 0:
            laps = [max(0, int(v) - 1) for v in count[0]] if min(count[0]) > 0 else [int(v) for v in count[0]]
        car.lap_index = laps if (lap or (count and max(count[0]) > 0)) else None
        car.lap_times_ms = [t for t in times if t > 0]
        exact = _exact_laps(parts)
        if exact:                                   # the replay stores the lap times themselves (car 0)
            car.lap_times_ms = exact
    dirt = _field_columns(parts, "dirt", grid)
    if dirt:
        car.tire_dirt = [max(int(c[k]) for c in dirt) for k in range(frames)]
        car.tire_dirt_min = [min(int(c[k]) for c in dirt) for k in range(frames)]
    damage = _field_columns(parts, "damage255", grid)
    if damage:
        car.damage = array("H", (min(65535, sum(int(c[k]) for c in damage)) for k in range(frames)))


def _quaternions(field, ts):
    """Encoding 14: the three smallest components with linear prediction, which restarts when the
    omitted (largest) component changes; the fourth column (plain) says which one was omitted."""
    n = len(ts)
    raw, _ = _varints(field["data"], n * 4)
    idx = raw[3 * n:4 * n]
    slots = []
    for c in range(3):
        r = [_zz(x) for x in raw[c * n:(c + 1) * n]]
        o = [r[0]]
        for k in range(1, n):
            d0 = ts[k - 1] - ts[k - 2] if k > 1 else 0
            if k == 1 or d0 == 0 or idx[k] != idx[k - 1] or idx[k - 1] != idx[k - 2]:
                pred = 0
            else:
                pred = _round((o[-1] - o[-2]) * (ts[k] - ts[k - 1]) / d0)
            o.append(o[-1] + pred + r[k])
        slots.append(o)
    out = []
    for k in range(n):
        s3 = [slots[c][k] * field["q"] for c in range(3)]
        q = [0.0, 0.0, 0.0, 0.0]
        omitted = idx[k] if idx[k] < 4 else 3
        for i, val in zip([i for i in range(4) if i != omitted], s3):
            q[i] = val
        q[omitted] = math.sqrt(max(0.0, 1.0 - s3[0] * s3[0] - s3[1] * s3[1] - s3[2] * s3[2]))
        out.append(q)
    return out


def _rot(car, parts, grid, frames):
    """Tilt (0 upright, 90 on the side, 180 on the roof) from the orientation: up vector y = 1 - 2 (x² + z²)."""
    if not parts:
        return
    def dec(fields, ts):
        f = fields.get("quat")
        if f is None:
            return None
        return [[1.0 - 2.0 * (q[0] * q[0] + q[2] * q[2]) for q in _quaternions(f, ts)]]
    ts, cols = _concat(parts, dec)
    if not ts:
        return
    uy = _resample(cols, _grid_index(ts, grid))[0]
    car.tilt_deg = bytes(int(round(math.degrees(math.acos(max(-1.0, min(1.0, u)))))) for u in uy)


def _hanging(car, wheels, grid, frames):
    """wheels_hanging: per frame bit w set (w = 0 front left, 1 front right, 2 rear left, 3 rear
    right) when that wheel's suspension (sus_pos y, car space) is within DROOP_M of the lowest value this car reaches in the replay: fully extended, as in the
    air. The wheel load is not recorded for online cars, so this and the vertical speed are what
    is left to see a jump."""
    cols = []
    for parts in wheels:
        c = _field_columns(parts, "sus_pos", grid, scale=True)
        if not c or len(c) < 2:
            return
        cols.append(c[1])
    droop = min(min(c) for c in cols) + DROOP_M
    car.wheels_hanging = bytes(sum(1 << w for w, c in enumerate(cols) if c[k] <= droop) for k in range(frames))


def _load(car, parts, grid, frames):
    cols = _field_columns(parts, "load", grid, scale=True)
    if not cols or max(max(c) for c in cols) <= 125.0:    # not recorded (online cars): unknown
        return
    air = bytearray(frames)
    for k in range(frames):
        air[k] = ((cols[0][k] < WHEEL_AIR_N) | (cols[1][k] < WHEEL_AIR_N) << 1 |
                  (cols[2][k] < WHEEL_AIR_N) << 2 | (cols[3][k] < WHEEL_AIR_N) << 3)
    car.wheels_air = bytes(air)
