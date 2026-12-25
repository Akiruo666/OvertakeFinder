# Research: v2 replays (CSP 0.3.2)

Scripts used to work out the new replay format before CSP published it (https://docs.acstuff.club/general/replay-format/).
The program's reader now follows that page; these notes are kept for history only (some details here were guesses).
They are not part of the program and not part of the exe.

```bash
pip install zstandard
python research/v2/inspect_v2.py <replay.acreplay>
```

| File | Contents |
|---|---|
| `v2file.py` | opens a v2 replay: chunks, trailer, schema; `entries(chunk, group)` decodes the entries of a group |
| `schema.py` | parses the schema in the trailer |
| `walk.py` | walks the entries of an unpacked chunk |
| `decode.py` | time lists and value columns (encodings 3, 4, 5, 9, 11, 14 in `values()`; `body()` for positions and velocities incl. encoding 13) |
| `inspect_v2.py` | summary: car slots, laps, how well positions decode |

## Reference data from the game: `lua/ReplayDump`

A small CSP Lua app (needs CSP 0.3.2 or newer) that writes what CSP itself reads from the replay that plays,
to compare the decoder with:

1. Copy the folder `research/v2/lua/ReplayDump` to `assettocorsa/apps/lua/ReplayDump`.
2. Start the replay (new format), open *Replay Dump* from the app bar on the right.
3. Check the cars (0-based) and the start of each stretch (seconds of replay time), press *Write reference data*.
4. Two files appear in `Documents\Assetto Corsa\replay`:
   - `replaydump_<replay>.csv`: time, car, position, velocity, look and up vectors, pedals, steering, rpm, gear,
     connected, every 0.03 s over each stretch (`ac.ReplayFile():sample()`);
   - `replaydump_<replay>.txt`: replay info, the laps of every car and every event (`:laps()`, `:events()`).

The defaults (cars 0, 2, 3; stretches from 792.6 s and 1192.6 s, 40 s each) are two chunk starts of the
Knockhill test replay used for `docs/v2-format.md`. Tested only against fake game functions, not in the game.
