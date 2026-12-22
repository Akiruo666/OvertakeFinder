# Research: v2 replays (CSP 0.3.2)

Scripts used to work out the new replay format. See [docs/v2-format.md](../../docs/v2-format.md) for what they found.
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
| `decode.py` | time lists and value columns (encodings 3, 4, 5, 11; 9 and 13 not yet in `values()`) |
| `inspect_v2.py` | summary: car slots, laps, how well positions decode |
