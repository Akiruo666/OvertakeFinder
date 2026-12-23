"""Special actions (stunts) and collisions, from the per-frame car data.

Stunts (one car):
  jump        all four wheels without load (in the air) for at least JUMP_MIN_S
  two wheels  both wheels of one side in the air for at least TWO_WHEELS_MIN_S, while
              the car leans over at least TWO_WHEELS_MIN_DEG (in normal corners an
              inner wheel often lifts a little, with the car leaning only 4-9 degrees)
  on its side the car leans over more than SIDE_DEG for at least SIDE_MIN_S
  on its roof the same, and it leaned over more than ROOF_DEG

Collisions: the contacts the game recorded (v2 replays of CSP 0.3.2+: every contact
of the local car, and wall contacts of the others), and where none was recorded: the
damage of a car rises, or it loses speed very suddenly (a hit, not braking). A car
within NEAR_M at that moment makes it a collision between two cars, otherwise it is
a hit on a wall or barrier. What followed (off the track, on its side or roof,
stopped) adds to the score.

Every action has a fixed score, so the best ones can be found quickly.
Jumps and two wheels need the wheel load per frame (v2 replays hold it only for the
local car); on its side or roof needs the tilt. Replays read in limited mode give no
stunts or collisions.
"""
import math
from dataclasses import dataclass, field

import overtakes as overtakes_mod
import surface

JUMP_MIN_S = 0.2
JUMP_MIN_KMH = 20.0
FALL_MS2 = 7.0            # without wheel load (online cars in v2 replays): falling at least this ...
FALL_WHEELS = 2           # ... while at least this many wheels hang fully extended is a jump
ESTIMATED = 0.5           # score factor of such an estimated jump
TWO_WHEELS_MIN_S = 0.5
TWO_WHEELS_MIN_KMH = 10.0
TWO_WHEELS_MIN_DEG = 15
SIDE_DEG = 70
ROOF_DEG = 135
SIDE_MIN_S = 0.5
GAP_FRAMES = 3            # a break this short (frames) does not end a stunt
LEFT_WHEELS, RIGHT_WHEELS, ALL_WHEELS = 0b0101, 0b1010, 0b1111

DAMAGE_RISE = 3           # damage points within DAMAGE_SPAN frames
DAMAGE_SPAN = 10
HARD_HIT_KMH = 30.0       # speed loss in ~0.2 s that is a hit even without damage
NEAR_M = 6.0              # another car this close (centres) took part in the collision
MERGE_S = 1.5             # events of the same car(s) this close together are one collision
AFTER_S = 5.0             # what happens this long after a collision is its consequence
STOP_KMH = 5.0
STOP_S = 3.0
TELEPORT_M = 15.0
PITS_S = 15.0             # after its finish, a car that stops and is teleported within this long went to the pits
AFTER_FINISH = 0.5        # score factor of an action after the car's finish (cool-down lap)

KIND_JUMP, KIND_TWO, KIND_SIDE, KIND_ROOF = "jump", "two wheels", "on its side", "on its roof"
STUNT_KINDS = ((KIND_JUMP, "Jumps"), (KIND_TWO, "Two wheels"), (KIND_SIDE, "On its side"),
               (KIND_ROOF, "On its roof"))
KIND_CARS, KIND_WALL = "car vs car", "wall / barrier"
COLLISION_KINDS = ((KIND_CARS, "Car vs car"), (KIND_WALL, "Wall / barrier"))


@dataclass
class Action:
    kind: str
    cars: list                # car indexes (the first one is the main one)
    start: int                # frames
    end: int
    start_s: float
    end_s: float
    best_frame: int
    score: float = 0.0
    lap: int = None
    info: dict = field(default_factory=dict)      # numbers shown in the list
    flags: list = field(default_factory=list)

    @property
    def duration_s(self):
        return self.end_s - self.start_s


# ------------------------------------------------------------------ helpers
def _runs(flags, min_len, gap=GAP_FRAMES):
    """[(first, last)] runs of True of at least min_len frames; breaks of at most
    `gap` frames are bridged."""
    out = []
    start = last = None
    for f, on in enumerate(flags):
        if on:
            if start is None:
                start = f
            elif f - last > gap + 1:
                if last - start + 1 >= min_len:
                    out.append((start, last))
                start = f
            last = f
    if start is not None and last - start + 1 >= min_len:
        out.append((start, last))
    return out


def _teleport(pos, a, b):
    return any(math.dist(pos[f], pos[f - 1]) > TELEPORT_M for f in range(max(1, a), min(len(pos), b + 1)))


def _falls(car, n, dt):
    """[(first, last frame)] where the car falls freely (its vertical speed drops by at least
    FALL_MS2 per second, on average from the first frame) for at least JUMP_MIN_S while at least
    FALL_WHEELS wheels hang fully extended: an estimated jump, for cars without wheel load."""
    vy, hang = getattr(car, "vertical_ms", None), getattr(car, "wheels_hanging", None)
    if vy is None or hang is None:
        return []
    need = int(round(JUMP_MIN_S / dt))
    out = []
    a = 1
    while a < n - 1:
        b = a
        while b + 1 < n and vy[b + 1] - vy[a] <= -FALL_MS2 * (b + 1 - a) * dt:
            b += 1
        if b - a >= need and max(bin(m).count("1") for m in hang[a:b + 1]) >= FALL_WHEELS:
            out.append((a, b))
            a = b + 1
        else:
            a += 1
    return out


def _moves(car):
    return car.has_positions and car.speed_kmh is not None


def finish_frames(model):
    """{car: frame of its finish}: the leader finishes when a car first reaches the highest lap,
    every other car at its first lap change after that. Cars without laps are left out."""
    cars = [model.replay.cars[i] for i in model.active if getattr(model.replay.cars[i], "lap_index", None)]
    if not cars:
        return {}
    top = max(max(c.lap_index) for c in cars)
    if top < 1:
        return {}
    lead = min(next(f for f, lap in enumerate(c.lap_index) if lap == top) for c in cars if max(c.lap_index) == top)
    out = {}
    for c in cars:
        li = c.lap_index
        f = next((f for f in range(max(1, lead), len(li)) if li[f] > li[f - 1]), None)
        if f is not None:
            out[c.index] = f
    return out


def _to_pits(car, f, n, dt):
    """The car stops after frame f and is teleported within PITS_S (sent back to the pits)."""
    pos, sp = car.positions, car.speed_kmh
    for g in range(f + 1, min(n, f + int(PITS_S / dt))):
        if math.dist(pos[g], pos[g - 1]) > TELEPORT_M:
            return True
        if g > f + int(2 / dt) and sp[g] > 15:
            return False
    return False


def _after_finish(actions, finish):
    for a in actions:
        if a.cars[0] in finish and a.start > finish[a.cars[0]]:
            a.flags.append("after the finish")
            a.score *= AFTER_FINISH


# ------------------------------------------------------------------ stunts
def find_stunts(model):
    replay = model.replay
    dt = replay.interval_ms / 1000.0
    n = model.frames
    out = []
    for i in model.active:
        car = replay.cars[i]
        if not _moves(car) or car.tilt_deg is None:
            continue
        tilt, speed, pos = car.tilt_deg[:n], car.speed_kmh, car.positions
        air = car.wheels_air[:n] if car.wheels_air is not None else b""
        # jumps: all four wheels in the air, upright; without wheel load estimated from free fall
        if car.wheels_air is not None:
            jumps, estimated = _runs([m == ALL_WHEELS for m in air], int(round(JUMP_MIN_S / dt)), gap=1), False
        else:
            jumps, estimated = _falls(car, n, dt), True
        for a, b in jumps:
            if speed[a] < JUMP_MIN_KMH or max(tilt[a:b + 1]) > 45 or _teleport(pos, a, b + 1):
                continue
            ya, yb = pos[max(0, a - 1)][1], pos[min(n - 1, b + 1)][1]
            span = max(1, b - a + 2)
            heights = [pos[f][1] - (ya + (yb - ya) * (f - a + 1) / span) for f in range(a, b + 1)]
            top = max(range(len(heights)), key=lambda k: heights[k])
            dist = math.dist((pos[a][0], pos[a][2]), (pos[b][0], pos[b][2]))
            land = b + 1 if b + 1 < n else b
            vy = (pos[land][1] - pos[max(0, land - 3)][1]) / (3 * dt)
            air_s = (b - a + 1) * dt
            act = Action(KIND_JUMP, [i], a, b, a * dt, (b + 1) * dt, a + top, lap=model.lap_at(i, a),
                         info={"air_s": air_s, "distance_m": dist, "height_m": max(0.0, heights[top]),
                               "speed_kmh": speed[a], "landing_ms": vy})
            if vy < -6:
                act.flags.append("hard landing")
            act.score = 20 * air_s + 0.5 * dist + 5 * act.info["height_m"]
            if estimated:
                act.flags.append("estimated (no wheel load in the replay)")
                act.score *= ESTIMATED
            out.append(act)
        # two wheels: both wheels of one side in the air, the others on the ground; without wheel
        # load estimated from both wheels of one side hanging fully extended
        lift = air if car.wheels_air is not None else (getattr(car, "wheels_hanging", None) or b"")[:n]
        for mask, side in ((LEFT_WHEELS, "left"), (RIGHT_WHEELS, "right")):
            flags = [m == mask for m in lift]
            for a, b in _runs(flags, int(round(TWO_WHEELS_MIN_S / dt))):
                most = max(tilt[a:b + 1])
                if (speed[a] < TWO_WHEELS_MIN_KMH or most < TWO_WHEELS_MIN_DEG or most > SIDE_DEG
                        or _teleport(pos, a, b + 1)):
                    continue
                dur = (b - a + 1) * dt
                top = max(range(a, b + 1), key=lambda f: tilt[f])
                act = Action(KIND_TWO, [i], a, b, a * dt, (b + 1) * dt, top, lap=model.lap_at(i, a),
                             info={"duration_s": dur, "side": side, "speed_kmh": max(speed[a:b + 1]),
                                   "tilt_deg": max(tilt[a:b + 1])})
                act.flags.append("%s wheels up" % side)
                act.score = 20 * dur + max(speed[a:b + 1]) / 10
                if car.wheels_air is None:
                    act.flags.append("estimated (no wheel load in the replay)")
                    act.score *= ESTIMATED
                out.append(act)
        # on its side or roof
        for a, b in _runs([t >= SIDE_DEG for t in tilt], int(round(SIDE_MIN_S / dt)), gap=5):
            if _teleport(pos, a, b):
                continue
            most = max(tilt[a:b + 1])
            kind = KIND_ROOF if most >= ROOF_DEG else KIND_SIDE
            dur = (b - a + 1) * dt
            later = range(b + 1, min(n, b + 1 + int(10 / dt)))
            back = any(tilt[f] < 30 and speed[f] > 10 for f in later)
            act = Action(kind, [i], a, b, a * dt, (b + 1) * dt, max(range(a, b + 1), key=lambda f: tilt[f]),
                         lap=model.lap_at(i, a), info={"duration_s": dur, "tilt_deg": most})
            act.flags.append("back on its wheels" if back else "stayed down")
            act.score = (60 if kind == KIND_ROOF else 40) + min(30.0, 2 * dur) + (10 if back else 0)
            out.append(act)
    _after_finish(out, finish_frames(model))
    out.sort(key=lambda a: a.start)
    return out


# ------------------------------------------------------------------ collisions
def _speed_drop_frames(car):
    """Frames with a speed loss that is certainly a hit: HARD_HIT_KMH within 9 frames
    (~0.27 s; the hardest braking loses about 28 km/h in that time)."""
    sp = car.speed_kmh
    out = []
    for f in overtakes_mod.contact_frames(car):
        lo, hi = max(0, f - 4), min(len(sp), f + 6)
        if max(sp[lo:hi]) - min(sp[lo:hi]) >= HARD_HIT_KMH and sp.index(max(sp[lo:hi]), lo, hi) < \
                sp.index(min(sp[lo:hi]), lo, hi):
            out.append(f)
    return out


def _damage_rises(car, n):
    d = car.damage
    out = []
    f = DAMAGE_SPAN
    while f < n:
        if d[f] - d[f - DAMAGE_SPAN] >= DAMAGE_RISE:
            g = f - DAMAGE_SPAN
            while g < f and d[g + 1] == d[g]:      # the frame where it starts to rise
                g += 1
            out.append(g)
            f += int(MERGE_S / 0.03)
        else:
            f += 1
    return out


def _nearest(model, i, f, window=10):
    """(other car, distance) nearest to car i around frame f."""
    replay = model.replay
    best = None
    lo, hi = max(0, f - window), min(model.frames - 1, f + window)
    for j in model.active:
        if j == i:
            continue
        pj, pi = replay.cars[j].positions, replay.cars[i].positions
        d = min(math.dist(pi[g], pj[g]) for g in range(lo, hi + 1, 2))
        if best is None or d < best[1]:
            best = (j, d)
    return best


def _side_of(model, i, j, f):
    """Where car j is seen from car i: front, rear, left or right."""
    pos = model.replay.cars[i].positions
    a, b = pos[max(0, f - 5)], pos[min(len(pos) - 1, f + 5)]
    hx, hz = b[0] - a[0], b[2] - a[2]
    norm = math.hypot(hx, hz)
    if norm < 0.2:
        return "?"
    hx, hz = hx / norm, hz / norm
    p, q = model.replay.cars[j].positions[f], pos[f]
    dx, dz = p[0] - q[0], p[2] - q[2]
    along = dx * hx + dz * hz
    across = hx * dz - hz * dx
    if abs(along) >= abs(across):
        return "front" if along > 0 else "rear"
    return "left" if across > 0 else "right"


def find_collisions(model, stunts=(), offs=None):
    """Collisions, newest information first per event; `offs` = {car: off-track
    frames} from the road model (else the tyre dirt is used)."""
    replay = model.replay
    dt = replay.interval_ms / 1000.0
    n = model.frames
    merge = int(MERGE_S / dt)
    finish = finish_frames(model)
    out, covered = _recorded(model, stunts, offs, dt, merge)
    events = []                           # (frame, car)
    for i in model.active:
        car = replay.cars[i]
        if not _moves(car):
            continue
        rises = _damage_rises(car, n) if car.damage is not None else []
        frames = sorted(set(rises) | set(_speed_drop_frames(car)))
        last = None
        for f in frames:
            if last is not None and f - last <= merge:
                continue
            if _teleport(car.positions, f - 15, f + 15):
                continue
            if any(a - merge <= f <= b + merge for a, b in covered.get(i, ())):
                continue                  # the game recorded this contact
            if i in finish and f > finish[i] and _to_pits(car, f, n, dt):
                continue                  # stopped and moved to the pits by the game, not a hit
            events.append((f, i))
            last = f
    events.sort()
    used = set()
    for k, (f, i) in enumerate(events):
        if k in used:
            continue
        near = _nearest(model, i, f)
        cars = [i]
        if near is not None and near[1] <= NEAR_M:
            j = near[0]
            cars.append(j)
            for m in range(k + 1, len(events)):          # the other car's own event is the same one
                g, c = events[m]
                if g - f > merge:
                    break
                if c == j and m not in used:
                    used.add(m)
        kind = KIND_CARS if len(cars) == 2 else KIND_WALL
        out.append(_collision(model, kind, cars, f, dt, stunts, offs))
    _after_finish(out, finish)
    out.sort(key=lambda a: a.start)
    return out


def _recorded(model, stunts, offs, dt, merge):
    """Collisions from the contacts the game recorded (replay.contacts), contacts of the same car(s)
    within `merge` frames as one; and {car: [(first, last frame)]} they cover."""
    contacts = getattr(model.replay, "contacts", None) or []
    active = set(model.active)
    groups = []                            # [cars, first frame, last frame]
    for c in contacts:
        cars = [c["car"]] if c["other"] == c["car"] else [c["car"], c["other"]]
        if not all(i in active for i in cars) or c["start"] >= model.frames:
            continue
        for g in reversed(groups):
            if sorted(g[0]) == sorted(cars) and c["start"] - g[2] <= merge:
                g[2] = max(g[2], c["end"])
                break
        else:
            groups.append([cars, c["start"], c["end"]])
    out = []
    covered = {}
    for cars, a, b in groups:
        kind = KIND_CARS if len(cars) == 2 else KIND_WALL
        act = _collision(model, kind, cars, a, dt, stunts, offs)
        act.end, act.end_s = b, b * dt
        act.flags.insert(0, "contact recorded by the game")
        out.append(act)
        for i in cars:
            covered.setdefault(i, []).append((a, b))
    return out, covered


def _collision(model, kind, cars, f, dt, stunts, offs):
    replay = model.replay
    n = model.frames
    after = min(n - 1, f + int(AFTER_S / dt))
    loss = 0.0
    damage = 0
    for i in cars:
        sp = replay.cars[i].speed_kmh
        before = max(sp[max(0, f - 15):f + 1])
        lowest = min(sp[f:min(n, f + 30)])
        loss = max(loss, before - lowest)
        d = replay.cars[i].damage
        if d is not None:
            damage += d[min(n - 1, f + 30)] - d[max(0, f - 15)]
    act = Action(kind, cars, f, f, f * dt, f * dt, f, lap=model.lap_at(cars[0], f),
                 info={"speed_loss_kmh": loss, "damage": damage,
                       "speed_kmh": replay.cars[cars[0]].speed_kmh[max(0, f - 5)]})
    if kind == KIND_CARS:
        act.info["hit"] = _side_of(model, cars[0], cars[1], f)
    score = loss + 0.5 * damage + (10 if kind == KIND_CARS else 0)
    for i in cars:
        name = replay.cars[i].driver
        if offs is not None and i in offs:
            off = sum(1 for g in offs[i] if f <= g <= after) >= overtakes_mod.OFF_SAMPLES
        else:
            dirt = replay.cars[i].tire_dirt_min
            off = dirt is not None and overtakes_mod._run([v > 0 for v in dirt], f, after + 1,
                                                          overtakes_mod.OFF_FRAMES)
        if off:
            act.flags.append("%s off track" % name)
            score += 15
        tipped = [s for s in stunts if s.cars[0] == i and s.kind in (KIND_SIDE, KIND_ROOF)
                  and f - 10 <= s.start <= after]
        if tipped:
            act.flags.append("%s %s" % (name, tipped[0].kind))
            score += 40
        sp = replay.cars[i].speed_kmh
        stop_run = int(STOP_S / dt)
        slow = [v < STOP_KMH for v in sp[f:min(n, f + int(10 / dt))]]
        if sp[max(0, f - 5)] > 30 and _runs(slow, stop_run, gap=0):
            act.flags.append("%s stopped" % name)
            score += 25
    act.score = score
    return act


def contact_frames_by_car(collisions):
    """{car: [frames]} of every collision a car took part in (for the contact notes
    of overtakes and battles)."""
    out = {}
    for c in collisions:
        for i in c.cars:
            out.setdefault(i, []).append(c.start)
    return out


def off_track_frames(model):
    """{car: off-track frames} from the road model, or None without one."""
    if model.roadmap is None:
        return None
    return {i: surface.off_track_frames(model.roadmap, model.replay.cars[i], step=2) for i in model.active}
