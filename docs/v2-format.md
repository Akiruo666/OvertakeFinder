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

Status: **read by the program** (`acreplay_v2.py`, used by `acreplay.load()` for version 100 files):
positions, velocities, orientation, inputs and the slow data decode exactly (checked against CSP's own
values) and are sampled on a 30 ms grid. The contact records in the event blocks are read too.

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
without data in that chunk is left out; the last group entry has no hash of its own: it is followed by
`02 00 00 00 00 00 00 00` and the event block, or by nothing), then the **event block** (section 3b):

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
varint (encoding 9: plain varints). Decoding by encoding:

| Encoding | Decoding |
|---|---|
| 3, 5 | first value, then differences: `v[k] = v[k-1] + r[k]` |
| 9 | XOR with the previous value, plain (not zigzag) varints: `v[k] = v[k-1] ^ r[k]` (gear, flags, `connected`, laps in ms) |
| 4, 11 | linear prediction from the previous two values, scaled to the time step: `v[k] = v[k-1] + round((v[k-1] - v[k-2]) · dt[k] / dt[k-1]) + r[k]`; the prediction is 0 for `k = 1` (and after a time step of 0). Used for positions **and** velocities. |
| 14 | quaternion: three components like encoding 11, the fourth column (plain varints) says which component was left out (3 = w, 1 = y seen; computed as `sqrt(1 - a² - b² - c²)`); the prediction restarts (prediction 0) at the sample where the omitted component changes and the one after |
| 13 | position from the referenced field (velocity, decoded first with encoding 11): `p[k] = p[k-1] + round((v[k-1] + v[k]) / 2 · dt · q_vel / q_pos) + r[k]` |

**`round` rounds halves away from zero** (C `round()`). Python's `round()` (halves to even) gives
drift of metres over a chunk, because the second-order prediction carries every rounding error on.

Value = integer × quantum.

**Time.** Replay time (as `ac.ReplayFile()` gives it) = sample time − start of the replay; in the
example the start is 1151.851 s of session time, 27 ms after the start time in the first chunk
header. Samples lie on a 30 ms grid per stream; the grid phase can differ between chunks.

**Glitches.** One sample can hold a jump of thousands of kilometres (car 2 at 810.27 s); CSP reports
it as a `teleport` event with that distance. The samples after it decode normally.

**Checks that passed**
- Byte counts: every field consumes exactly its length; all 376 entries of a chunk walk through
  and match the schema hashes.
- **Against CSP's own values** (`research/v2/lua/ReplayDump`, `ac.ReplayFile():sample()` every 0.03 s
  for cars 0, 2 and 3 over two stretches of 40 s):
  - positions, encoding 11: median 0.2–1.2 mm, largest 9 mm (CSP's values interpolated to the sample
    times), no drift;
  - positions, encoding 13 (car 0): median 6–10 mm, largest 13 mm;
  - velocities: exact (largest 0.08 m/s);
  - `last_lap` of car 0 (encoding 9): 68 565 and 69 012 ms, exactly laps 9 and 10 of CSP's lap list.
  - orientation (encoding 14): up and look vectors within 0.6° of CSP's, also where the omitted
    component switches;
  - on the 30 ms grid of the program: positions median 1 mm (car 0: 8 mm), 99 % within 3 mm (7 cm),
    speed exact, brake matches.
- Brake: full brake exactly where the speed drops; gear goes 2 → N → 3 → N → 4.
- Orientation: the heading from `quat` follows the direction of travel within a few degrees.
- Laps: the lap timer resets 19–22 times per car, which fits the race.

## 3b. Event block

The last entry of a chunk: u32 2, u32 number of records, u32 length, u32 0, then the records:

| bytes | meaning |
|---|---|
| 8 | key: a hash per car (0 for session events); how it is made is not known |
| u64 | time (µs, the same clock as the samples) |
| u32 | record type |
| u32 | size of the body |
| body | |

**Contacts** (type `0x4000000c`, 9 bytes; an empty body ends the contact):
- 3 × u8: the point on the car, value / 255 (0..1 over the car's box);
- 3 × i8: the normal, value / 127;
- u8: the other car; the car's own index = a contact with a wall or the track;
- 2 bytes not known (`ff 20`, `00 2e`, ...).

Checked: all 11 contacts CSP lists (`replaydump_….txt`) with the same times, points, normals and
other cars, e.g. car 0 with car 16 at 410.31–410.49 s.

The record does not hold its own car. The program finds it per key: for a wall contact the other car is
the car itself; for a car contact it is the car closest to the other car (within 5 m). Every record votes.
On a tie, a key that also has collision records (type `0x20000008`, 34 or 64 bytes, only the local car)
is read as a car contact, else as a wall contact. In the example: car 0 (contacts with cars 12, 21 and 16;
only the local car's contacts with other cars are recorded) and cars 3 and 17 (walls).

Other record types seen: `0x20000008` collisions of car 0 (with the contact count; not decoded further),
`0x4000000e` session events (key 0), `0x2000000x` per-car state records (403 of type `0x20000002`; not
decoded), `0x20000803` with driver name and car (connects).

## 4. Laps

How the program counts laps from the chunks (checked against CSP's lap list):
- **Lap times of car 0** come from `last_lap`: every change of its value is a completed lap. The value at
  the start of the replay can be a lap of the session before (qualifying) and is not counted. The result
  is exactly CSP's lap list (22 laps).
- **Other cars** only have the lap timer `lap_time`: a new lap is when the timer restarts from below
  10 s (a timer counting down after a reconnect is not a lap); the lap time is the timer just before the
  restart (about ±0.2 s on the 30 ms grid). The first one holds the time before the start and is
  dropped (more than twice the usual lap).

## 5. Laps and events (from `ac.ReplayFile()`)

What CSP reads from this replay (`replaydump_….txt`), useful to check the trailer data against:
- laps only for car 0 (22, with lap time, valid and cuts); the online cars have only their lap timer
  in the chunks, so their laps come from its resets;
- events: `session`, `teleport` (with distance and kind; kind 1 at the end = back to the pits),
  `connected` / `disconnected`, `compound`, `contact` (other car, or the car's own index for walls and
  the track, with normal and point), `collision` (only car 0: contacts, position, normal, withCar),
  `lap` and `cut` (only car 0).

## 6. Open points

1. **The rest of the trailer and the other event records**: not decoded yet (the events above are
   in the chunks' event blocks, section 3b; contacts are read). The trailer's table after the schema is
   a sorted list of 8-byte hashes (groups and the per-car keys) without the names they come from.
2. **Writing (cutting) v2 replays**: not supported; a separate, harder question.
3. Replay time 0 is 27 ms after the start time of the first chunk header in the example; the program uses
   the chunk start (the difference is below one frame).

Solved since the first notes: velocities (they use encoding 11 like positions; an earlier guess,
"from the change in position", was only close), encoding 13 and the drift of 3–10 m per chunk
(both came from rounding halves to even instead of away from zero).
