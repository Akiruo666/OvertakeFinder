"""Finding overtakes from the progress of every car.

Two cars are side by side when their progress difference d is a multiple of
the lap length (0 = same lap; +-1 = one car is a lap ahead). An overtake is
the moment d - q*L (q = nearest multiple) goes from clearly negative to
clearly positive, i.e. one car gets in front of another on the road. With
q != 0 one of the cars is lapped (needs the lap length, so a racing line).

Every overtake is kept and marked, not filtered, because what counts is up to
the viewer:
  lapping            one of the two cars is a lap or more behind the other
  overtaker off      the overtaker had all four wheels off the tarmac
  overtaken off      the overtaken car had all four wheels off the tarmac
  contact            a car lost speed suddenly without braking for it (wall,
                     barrier or collision)
One or two wheels over the white line is legal and is not marked.
"""
from dataclasses import dataclass, field

import surface

DEADBAND_M = 3.0        # a car must be this far in front before it counts as passed
MAX_GAP_M = 60.0        # ignore "passes" between cars that were never this close
WINDOW_S = 3.0          # off-track events within this time of the pass count
OFF_SAMPLES = 3         # with a road model: samples (every 2nd frame) with all four wheels off
OFF_FRAMES = 5          # all four wheels off for at least this many frames (150 ms)
# Contact: speed lost within CONTACT_SPAN frames (~0.2 s). Heavy braking loses at
# most about 19 km/h in that time (measured), so a bigger loss without brake
# pressure is a hit. Very large losses count even when braking.
CONTACT_SPAN = 7
CONTACT_DROP_KMH = 12.0
CONTACT_HARD_DROP_KMH = 30.0
CONTACT_MIN_SPEED_KMH = 40.0
CONTACT_BRAKE_MAX = 40


@dataclass
class Overtake:
    frame: int
    time_s: float
    lap: int                 # lap of the overtaker (None if unknown)
    overtaker: int           # car index
    passed: int
    lapping: bool = False
    overtaker_off: bool = False
    passed_off: bool = False
    contact: bool = False
    start: bool = False          # during the start (before battles are searched)
    flags: list = field(default_factory=list)
    speed_diff_kmh: float = None  # overtaker minus passed car, at the pass
    score: float = None           # see score_overtakes

    @property
    def clean(self):
        return not (self.lapping or self.overtaker_off or self.passed_off or self.contact)


def _run(values, lo, hi, minimum):
    """True if `values[lo:hi]` has a run of >= `minimum` truthy items."""
    run = 0
    for v in values[lo:hi]:
        run = run + 1 if v else 0
        if run >= minimum:
            return True
    return False


def find_overtakes(model, sample=3, contacts=None, offs=None):
    """Every overtake. `contacts` = {car: frames of collisions} (actions.py);
    without it a sudden speed loss counts as contact. `offs` = {car: off-track
    frames} when already worked out (actions.off_track_frames)."""
    replay = model.replay
    length = model.line.length if (model.line is not None and model.line.closed) else None
    active = model.active
    n = model.frames
    frames = list(range(0, n, sample))
    window = int(WINDOW_S / (replay.interval_ms / 1000.0))
    found = []
    for ai in range(len(active)):
        for bi in range(ai + 1, len(active)):
            a, b = active[ai], active[bi]
            pa, pb = model.progress[a], model.progress[b]
            state = 0            # +1: a ahead of b, -1: behind, 0: not yet known
            q_state = None
            last_cross = None
            prev_e = None
            for f in frames:
                d = pa[f] - pb[f]
                q = round(d / length) if length else 0
                e = d - q * length if length else d
                if q_state is not None and q != q_state:
                    # moved to another multiple without crossing: reset
                    state, last_cross = 0, None
                q_state = q
                if prev_e is not None and (prev_e < 0) != (e < 0) and abs(e) < MAX_GAP_M:
                    last_cross = f
                prev_e = e
                new = 1 if e > DEADBAND_M else -1 if e < -DEADBAND_M else 0
                if new == 0 or new == state:
                    continue
                if state != 0 and last_cross is not None and abs(e) < MAX_GAP_M * 2:
                    if new == 1:
                        found.append((last_cross, a, b, q))
                    else:
                        found.append((last_cross, b, a, -q))
                state = new
                last_cross = None
    found.sort()
    if offs is None:
        offs = {}
        if model.roadmap is not None:
            offs = {i: surface.off_track_frames(model.roadmap, replay.cars[i], step=2) for i in active}
    if contacts is None:
        contacts = {i: contact_frames(replay.cars[i]) for i in active}
    out = []
    for f, over, under, q in found:
        f = min(f, n - 1)
        lo, hi = max(0, f - window), min(n, f + window)
        o = Overtake(f, replay.time_s(f), model.lap_at(over, f), over, under, lapping=(q != 0))
        for who, attr in ((over, "overtaker_off"), (under, "passed_off")):
            if who in offs:
                if sum(1 for fr in offs[who] if lo <= fr < hi) >= OFF_SAMPLES:
                    setattr(o, attr, True)
                continue
            dirt = replay.cars[who].tire_dirt_min
            if dirt is not None and _run([v > 0 for v in dirt], lo, hi, OFF_FRAMES):
                setattr(o, attr, True)
        for who in (over, under):
            if any(lo <= c < hi for c in contacts.get(who, ())):
                o.contact = True
        if o.lapping:
            o.flags.append("lapping")
        if o.overtaker_off:
            o.flags.append("overtaker off track")
        if o.passed_off:
            o.flags.append("passed car off track")
        if o.contact:
            o.flags.append("contact")
        out.append(o)
    return out


def contact_frames(car):
    """Frames where the car lost speed suddenly (see CONTACT_* constants)."""
    sp, brake = car.speed_kmh, car.brake
    if sp is None:
        return []
    out = []
    w = CONTACT_SPAN
    f = 0
    while f < len(sp) - w:
        drop = sp[f] - sp[f + w]
        braking = brake is not None and max(brake[f:f + w]) >= CONTACT_BRAKE_MAX
        if sp[f] >= CONTACT_MIN_SPEED_KMH and (
                drop >= CONTACT_HARD_DROP_KMH or (drop >= CONTACT_DROP_KMH and not braking)):
            out.append(f + w // 2)
            f += 30            # one event per second
        else:
            f += 1
    return out


# ------------------------------------------------------------------ score
NOTE_START = "start"
SCORE_SIDE_S = 5.0        # side by side counted this long before and after the pass
SCORE_BUILD_S = 10.0      # time close behind (within 1 s) counted before the pass
COUNTER_S = 10.0          # passed back within this time: a counter attack
BRAKE_HARD = 100          # brake pedal (0-255) that counts as hard braking


def score_overtakes(model, found, gaps=None, start_end=None):
    """Fill speed_diff_kmh, score and the "start" note of every overtake.

    Score (fixed, the same for every replay):
      4 per second side by side within 5 s of the pass
      1.5 per second close behind (gap 1 s or less) in the 10 s before it
      10 when both cars brake hard around the pass (a late braking move)
      15 for a counter attack (the passed car gets back past within 10 s; both passes)
      15 for a pass for the lead, 8 for a pass into the top 3
      minus 15 for lapping, 10 per car off the track, 5 for contact
    `gaps` (battles.PairGaps) is needed for side by side and close behind."""
    replay = model.replay
    dt = replay.interval_ms / 1000.0
    n = model.frames
    for o in found:
        a, b, f = o.overtaker, o.passed, o.frame
        sa, sb = replay.cars[a].speed_kmh, replay.cars[b].speed_kmh
        o.speed_diff_kmh = (sa[f] - sb[f]) if (sa is not None and sb is not None) else None
        was_start = o.start
        o.start = start_end is not None and f < start_end
        if o.start and not was_start:
            o.flags.append(NOTE_START)
        elif was_start and not o.start and NOTE_START in o.flags:
            o.flags.remove(NOTE_START)
        score = 0.0
        if gaps is not None:
            step = gaps.sample
            side = sum(1 for g in range(max(0, f - int(SCORE_SIDE_S / dt)), min(n, f + int(SCORE_SIDE_S / dt)), step)
                       if gaps.side(a, b, g))
            close = 0
            for g in range(max(0, f - int(SCORE_BUILD_S / dt)), f, step):
                v = gaps.gap(a, b, g)
                close += v is not None and abs(v) <= 1.0
            score += 4 * side * step * dt + 1.5 * close * step * dt
        ba, bb = replay.cars[a].brake, replay.cars[b].brake
        if ba is not None and bb is not None:
            lo, hi = max(0, f - int(1 / dt)), min(n, f + int(1 / dt))
            if max(ba[lo:hi]) >= BRAKE_HARD and max(bb[lo:hi]) >= BRAKE_HARD:
                score += 10
        if any(p is not o and {p.overtaker, p.passed} == {a, b} and abs(p.frame - f) <= COUNTER_S / dt
               for p in found):
            score += 15
        rank = model.order_at(min(n - 1, f + int(2 / dt))).index(a) + 1 if a in model.active else 99
        score += 15 if rank == 1 else 8 if rank <= 3 else 0
        score -= 15 * o.lapping + 10 * o.overtaker_off + 10 * o.passed_off + 5 * o.contact
        o.score = max(0.0, score)
