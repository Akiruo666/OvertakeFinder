# The v2 replay format of CSP 0.3.2 (research notes)

Custom Shaders Patch 0.3.2 records replays in a new format ("v2"), enabled by default:
smaller, without a time limit, with driver names, car swaps and damage. AC Overtake Finder
cannot read it yet. This file describes what has been worked out so far, from one replay
(26 car slots, 15 with data, Trabant 601 at Knockhill, 27.8 minutes, 8.9 MB). The research
code is in `research/v2/` (needs `pip install zstandard`); `python research/v2/inspect_v2.py
<replay>` prints a summary.

In the game, CSP reads these files for Lua apps with `ac.ReplayFile()` (see the CSP Lua SDK,
`lib_replayfile.lua`): info, laps, events (lap, cut, contact, collision, teleport, identity,
compound, connected, disconnected, session), `sample()` and `trajectory()` per car. That is the
reference to compare against once this decoder works.

Status: **research, not used by the program yet.** Marked *(open)* below where it is not
understood yet.

## 1. File layout

| Part | Contents |
|---|---|
| Old header | as in version 16 (`acreplay.py`): version **100**, interval **15 ms**, weather, track, layout, car count, then per car model, driver, nation, team, skin; every car has **1 frame** (all zero) and no laps |
| `ACRP2` | container header, 48 bytes |
| `CHNK` × N | data blocks of about 20 s each, zstd compressed |
| `TRLR` | trailer, zstd compressed: chunk index, schema, more *(open)* |
| `ACRP2END` | end marker (8 bytes, after a u64 with the trailer size) |

**ACRP2 header** (48 bytes, little endian): `"ACRP2\0\0\0"`, u32 2 (version), u32 15000,
u32 1, u32 hash, u32 0, u32 offset of the `ACRP2` header in the file, u32 0, u32 48, u32 4372,
u32 0, then `"CHNK"`.

**Chunk header** (48 bytes): `"CHNK"`, u32 48, u32 chunk number, u32 number of entries,
u64 start time (µs, session time), u64 end time (µs), u32 compressed size, u32 unpacked size,
u16 1, u16 4372, u32 0; the zstd frame follows. In the example the numbers start at 58: the
first 57 chunks (19 minutes before the race) are not in the file. Replay time 0 is the start
time of the first chunk.

**Trailer** (`"TRLR"`, u32 compressed size, u32 unpacked size, u32 checksum, zstd frame): starts
with the chunk index (offset, times and number per chunk), then the schema (section 2) from
the 8-byte schema hash on, then a table of group hashes and about 8 KB of data *(open:
probably the events that `ac.ReplayFile():events()` lists)*.

## 2. Schema

From the schema hash on: a list of **groups**. Every group:

- u16 name length, name (`frame`, `weather`, `body`, `rot`, `wheel_pos:0..3`,
  `wheel_rot:0..3`, `dyn`, `dyn:rpm`, `dyn:slip_angle`, `dyn:slip_ratio`, `dyn:nd_slip`,
  `dyn:load`, `dyn:bodywork`, `dyn:drivetrain`, `dyn:turbo`, `spin`, `inputs`, `slow`,
  `ext_car`, `flames`, `wings`, `c:brake_temp`);
- 20 bytes: u8 kind (2 = session, 0 = car), **u8 car slot** (0-based index in the car list of
  the old header), 3 bytes 0, u8 flag, u32 period in µs (30000 for most, 250000 for `slow`,
  500000 for `frame`), u8 0, u16 4375 (car groups) or 0, u8 0, u32 size of the decoded record,
  u16 number of fields;
- the fields, each: u16 record size, u16 name length, name, u8 value type, u8 components,
  u8 meaning (1 value, 2 rotation, 3 local position, 4 rotation, 5 world position), u8
  referenced field (255 = none), u8 **encoding**, f32 **quantum** (step size), u32 offset in
  the decoded record;
- 12 bytes: u32, then the group's **8-byte hash**.

Car slots with data in the example: 0, 2, 4, 5, 8, 10, 12, 15, 17, 19, 20, 16, 18, 21, 3. Slots
without a group set (not connected online) have no data.

Fields of interest:

| Group | Field | Comps | Quantum | Encoding | Meaning |
|---|---|---|---|---|---|
| body | pos | 3 | 0.001 m | 11 (13 for car 0) | position x, y (up), z |
| body | vel | 3 | 0.0125 m/s | 11 | velocity |
| rot | quat | 4 | 8.75e-5 | 14 | orientation |
| inputs | steer | 1 | 0.25 | 5 | steering (degrees) |
| inputs | gas, brake, clutch, handbrake | 1 | – | 3 | 0–255 |
| inputs | gear | 1 | – | 9 | 0 = R, 1 = N, 2 = 1st … |
| slow | lap_time | 1 | – | 4 | time in the lap, ms |
| slow | last_lap, best_lap | 1 | – | 9 | ms |
| slow | lap_count | 1 | – | 3 | laps (only car 0 in the example) |
| slow | connected | 1 | – | 9 | 1 = connected |
| slow | dirt | 4 | – | 3 | tyre dirt |
| slow | damage255 | 5 | – | 3 | damage 0–255 (0 in the example: damage off on that server) |
| dyn:load | load | 4 | 125 N | 5 | wheel load (not recorded for online cars in the example) |

## 3. Chunk data

An unpacked chunk: the 8-byte schema hash, then one **entry per group** in schema order (a group
without data in that chunk is left out; the last entry has no trailing hash):

- u32 0, u32 number of samples, u32 data length, u32 0;
- data: u32 number of samples, u16 number of fields, u16 time list kind, u32 time list length,
  the time list, then per field: u16 encoding (low byte) + value type (high byte), u8
  components, u8 flag, f32 quantum, u32 length, the values;
- the group's 8-byte hash.

**Samples are not regular.** CSP stores a sample when the value moved away from its prediction
(body: about every 30–40 ms while driving, every 0.8 s standing still). Values in between are
interpolated.

**Time list.** All numbers are LEB128 varints; signed ones use zigzag (`(v >> 1) ^ -(v & 1)`).
- kind 3: period (µs), start time (µs), then per sample after the first the number of periods
  since the previous one (zigzag);
- kind 2: start time, then per sample after the first the gap in µs (zigzag).

**Values.** Stored per component (all values of x, then all of y, …): per sample one zigzag
varint. Decoding by encoding:

| Encoding | Decoding |
|---|---|
| 3, 5 | first value, then differences: `v[k] = v[k-1] + r[k]` |
| 9 | XOR with the previous value: `v[k] = v[k-1] ^ r[k]` (gear, flags, laps in ms) |
| 4, 11 | linear prediction from the previous two values, scaled to the time step: `v[k] = v[k-1] + round((v[k-1] - v[k-2]) * dt[k] / dt[k-1]) + r[k]`, with the prediction 0 for `k = 1` |
| 14 | quaternion: three components with encoding 11, the fourth column says which component was left out (computed as `sqrt(1 - a² - b² - c²)`) |
| 13 | position predicted from the referenced field (velocity) *(open, see below)* |
| 11 for `vel` | velocity: the change in position since the previous sample divided by the time step, plus the correction: `v[k] = round((p[k] - p[k-1]) · q_pos / dt / q_vel) + r[k]`; the first value is stored as it is |

Value = integer × quantum.

**Checks that passed**
- Byte counts: every field consumes exactly its length; all 376 entries of a chunk walk through
  and match the schema hashes.
- Positions (encoding 11): realistic laps (accelerating on a straight 113 → 134 km/h, braking to
  80 km/h, turning through corners); paths of different cars lie within about 1 m of each other;
  the end of a chunk lands within 3–10 m of the stored start of the next chunk.
- Brake: full brake exactly where the speed drops; gear goes 2 → N → 3 → N → 4.
- Orientation: the heading from `quat` follows the direction of travel within a few degrees.
- Velocity (encoding 11 positions): matches the velocity from the positions to a median 0.05 m/s.
- Laps: the lap timer resets 19–22 times per car, which fits the race.

## 4. Open points

1. **Encoding 13** (positions of car 0, the only car with full data, probably the car that
   recorded the replay): its raw corrections are tiny (the prediction is good), and the first
   one is 0, so the first step already comes from the velocity. Tried, all drifting off the track
   within a chunk (checked against the paths of the other cars): velocity as differences, with
   linear prediction (scaled or not), from the previous or current change in position; position
   from the previous, current or average velocity. Best so far: velocity with scaled linear
   prediction, position `p[k-1] + v[k-1]·dt + r[k]`, up to about 20 m off. Without a reference
   for car 0 every check is circular; next step: reference values from the game
   (`ac.ReplayFile():sample(0, t)`) to read the formula off directly.
2. ~~Velocity~~: solved (see the table in section 3): predicted from the change in position. Over all
   cars of two chunks the decoded velocity matches the velocity from the positions to a median
   0.05 m/s, without drift. Predictions from earlier velocities alone (linear, with or without time
   scaling) all drift.
3. **Drift of 3–10 m per chunk** for encoding 11: every chunk starts again with an absolute
   value, so it does not add up; it can be spread back over the chunk until the exact prediction
   (rounding, fixed point) is known.
4. **The rest of the trailer** (events: laps, contacts, teleports?).
5. Then: a reader in `acreplay.py` that gives the same per-car data as for version 16 (positions
   on a fixed time grid, speed, laps, brake, tyre dirt, wheel load, tilt, damage), so the rest of
   the program works unchanged. Writing (cutting) v2 replays is a separate, harder question.
