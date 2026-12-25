# The v2 replay format of CSP 0.3.2 (how the program reads it)

Custom Shaders Patch 0.3.2 records replays in a new format (format 2.0, file version 100), enabled by
default. CSP describes it completely at **https://docs.acstuff.club/general/replay-format/** (added
24 December 2026), with an example reader in Python. `acreplay_v2.py` follows that page; this file
only notes what the program takes from it and how it was checked.

Status: **read by the program** (`acreplay.load()` hands version 100 files to `acreplay_v2.load()`).
Cutting (saving part of) a v2 replay is not supported.

## What the program reads

- **Prefix** (the original replay header): track, layout, weather and the car list (car slots are
  numbered in this order everywhere in the file). A nation with a `:` suffix (driver icon) is cut there.
- **File header** `ACRP2`: only major version 2 is accepted.
- **Trailer**: the chunk index and every stream record. Without a trailer (a replay still being
  recorded, or left by a crash) the chunks are read one after another from the file header on, with
  the streams from their registry segments. A chunk whose CRC-32 does not match is skipped.
- **Samples** of these car streams (domain car, owner = car index):

  | Stream | Fields | Used for |
  |---|---|---|
  | body | pos, vel | positions, speed, vertical speed |
  | rot | quat | tilt (on its side / roof) |
  | inputs | gas, brake, gear | pedals and gear (AC's gears: 0 R, 1 N, 2 first) |
  | slow | lap_time, last_lap, lap_count, dirt, damage255 | laps, tyre dirt (off track), damage |
  | dyn:load | load | wheels in the air (only recorded for the local car online) |
  | wheel_pos:0..3 | sus_pos | wheels hanging fully extended (estimated jumps and two wheels) |

  All encodings of the page are implemented (raw, shuffle, delta1, delta2, fixed1, fixed2, quat_s3,
  half, xor1, angle16, fixed2t, byte_delta, fixed2v, quat_s3t), with the time divisor and columns
  stored by component or by row.
- **Events**: `car_contact` (the game's contacts, on the Collisions tab), `lap_completed` (lap times
  where the game records them), `teleport` (kept in `replay.teleports`). Per-car events use the car's
  key: the key of the stream `car` of that car (FNV-1a 64, see the page).

## On the program's 30 ms grid

The program works with one value per car every 30 ms (like version 16 replays). Values come from the
stored rows by the page's rules: the last row at or before the moment and the next one, interpolated
by the field's own interpolation (positions: Hermite with the velocity, or Catmull-Rom for online
cars; others linear or hold); a next row more than `max_gap` later, or within 100 µs (a cut: teleport,
reset), is not interpolated across. Where the page says "no data" (before a car's first row, or
longer than `max_gap` after its last), the program holds the nearest row, so every frame has a value.

Frame 0 is the start of the first chunk, where AC's replay UI shows its first frame. (CSP's Lua
`ac.ReplayFile()` times are about 27 ms later in the test replay.)

## Checks

On the test replay (Knockhill, 26 slots, 15 with data, 27.8 minutes):
- every stored value of all 378 streams (3.9 million rows) is equal to the example reader of the
  format page;
- positions on the grid against CSP's own `ac.ReplayFile():sample()` (with the 27 ms offset): median
  0.4 mm, 99 % within 1.5 mm, for the local car too;
- car 0's lap times equal the game's lap list (22 laps); all 11 contacts equal the game's events.

## Online cars

In an online race the replay holds less for the other cars than for the local one: no lap records
(laps come from the lap timer `lap_time`), no wheel load (`load` stays 125 N, so jumps and two wheels
are estimated from the suspension, see the README), and contacts only with walls and the track
(contacts between two other cars are not recorded).

The earlier research notes and tools (from before CSP published the format) are in `research/v2/`.
