# AC Overtake Finder

Step 1: race overview from an Assetto Corsa `.acreplay` file.

## Get the Windows exe (no Python needed)

The exe is built automatically by GitHub from the files in this repository.

1. Put all files from this folder in the repository root (including `.github/workflows/build-exe.yml`).
2. On GitHub open the **Actions** tab, choose **Build Windows exe**, and click **Run workflow** (it also runs on every push).
3. When the run turns green, open it and download **ACOvertakeFinder** from *Artifacts*. Unzip it and double-click `ACOvertakeFinder.exe`.

Windows SmartScreen or antivirus may warn about an unsigned program that was just downloaded. Choose "More info" > "Run anyway".

## Run from source instead (needs Python 3.9+)

`python app.py` (optionally with the path of a replay as argument). No third-party packages are needed.

While a replay loads, the line at the top says which step is running (reading the replay, track data, following the cars, calculating overtakes, calculating battles with a percentage).

## What you see

The window has four tabs and a time bar (slider, `<<` `<` `>` `>>`, left/right arrow keys) that stays visible on all of them, so you can jump in time wherever you are. Window size, the open tab and the panel states are remembered.

**Race tab**
- **Track data** (click to expand/collapse; collapsed by default): one line telling whether the racing line and road surface were found, with a (!) when something is missing. Expanded it shows the details and the *Game folder...* button.
- **Drivers and lap times**: classification (laps completed, then total time), best lap, every lap time, distance driven.
- **Standings at the selected moment**: lap, time gap to the car ahead, speed, gap to the car ahead and to the leader (metres). The row of a car is coloured by its time gap to the car ahead: yellow up to the *Close up to* setting of the Battles tab (1.0 s), orange under 0.5 s, red under 0.2 s or side by side.

**Track map (on the Overtakes, Battles, Stunts and Collisions tabs)**
Every map has the same bar, and every tab remembers its own choices:
- *Trail behind* / *Look ahead* (seconds of path behind and in front of the selected cars; 4 / 3 s on the Overtakes tab, 4 / 2 s on the others).
- *Zoom on selecting*: Off, Half (about 450 m of track across the map) or Full (about 120 m).
- *Other cars*: how the cars that are not selected are shown: **Full name**, **Initials** or **Hidden** (only the selected cars are drawn; while nothing is selected all cars stay visible).
- *Gap colours*: **All cars**, **Selected only** or **Off** (see Battles).
- The selected cars carry their full name in a larger bold font. Point at any car to see its full name.

**Overtakes tab**
- *Show overtakes with the note*: one checkbox per note (Lapping, Overtaker off track, Passed car off track, Contact, Start), all on by default; untick them all to see only the clean overtakes. *Start* = during the start, before battles are searched.
- *Speed diff.*: speed of the overtaker minus that of the passed car at the pass. *Score* (the list stays in race order): 4 per second side by side within 5 s of the pass, 1.5 per second close behind (1 s or less) in the 10 s before it, 10 when both brake hard (late braking), 15 for a counter attack (passed back within 10 s), 15 for the lead / 8 into the top 3, minus 15 for lapping, 10 per car off track and 5 for contact.
- Driver filter with the two checkboxes (overtakes by this driver / driver overtaken), *Tick all shown* / *Untick all shown*, default clip length before/after.
- **List** (left, large): Use, time, lap, overtaker, passed, Before/After (seconds, `*` = set by hand) and notes. Select one or more rows and the *Before / After* sliders appear under the list.
- **Track map** (right, large): the track from above with every car at the shown moment. Selecting an overtake zooms the map onto the two cars; *Zoom on selecting an overtake* chooses Off, Half (default, about 450 m of track across the map) or Full (about 120 m); changing the choice applies it to the selected overtake at once. Cars that are not selected carry their initials (first letter of every word of the name; switch off with *Initials on other cars*; point at any car to see its full name), the selected cars always show their full names. The selected pair (and the chosen driver) get a trail behind them and a dashed **look-ahead path** with dots at +1 s, +2 s, +3 s (the overtaker's labelled), plus a dotted line between the two cars with the gap. *Trail behind* and *Look ahead* (0-20 s) are set above the map. Wheel zooms, drag moves, double-click resets (and refits when the window is resized). When you are zoomed in and the selected cars leave the picture (you change the time), the map jumps to them again.
- **Race chart** (bottom, *Hide chart* / *Show chart*): Positions, Gap to leader or Gap to selected driver; wheel zooms in time, click jumps, click a marker selects the overtake. With many cars the Positions rows get a minimum height and a vertical scroll bar appears (Shift + wheel also scrolls); selecting an overtake scrolls its cars into view. Green strip = clips of the ticked overtakes, blue strip = the (effective) clip of the selected overtake.
- The list / map / chart proportions start like a normal working layout (small list, large map) and your own sash positions are remembered.

**Battles tab**
- Driver filter, *Sort by* (Score, Time, Length, Close time), *Tick all shown* / *Untick all shown*.
- *Default clip* before / after for battles (3 s / 3 s).
- Settings (remembered): *Close up to* (1.0 s), *battle goes on up to* (2.0 s), *longest pause* (20 s), *least close time* (5 s), *smallest gap* (0 s), *Show lapping*, *Defaults*. The list follows a change at once; ticks stay on the same battles.
- **Above the list** (blue): from when battles are searched and why. At the start the whole field drives too close together, so the start is one row of its own until the field has broken up or the leader finished lap 1; the line gives that time (click it to go there).
- **List**: the start first, then one row per battle (time, length, cars, lap, close time, gap min / mean, side by side, lead changes, score, notes). A *Train of N* row (3 or more cars close behind each other) opens into its **duels**: every two-car battle that runs during the train. Select a duel and the map, the gap chart and *Best moment* / *Red* follow only those two cars; tick it to keep only that duel. A duel that lies mostly in one train is only listed there, longer duels also have their own row (the tick is the same). Open a duel or battle row (triangle) to see its close and pause phases; battles and phases each have their own tick (*Use*) and their own clip length (*Before* / *After*, `*` = set by hand): select one or more rows and use the sliders under the list. Tick a whole battle for a long report (pauses included), or only a phase for the exciting part. Ticks and clip lengths stay on the same battles when you change a setting or the driver filter.
- Select a row to jump to its start and zoom the map onto its cars. *Best moment* jumps to the first side by side moment (or the smallest gap), *Previous red* / *Next red* step through the red moments (gap under 0.2 s or side by side). *Details* (closed every time the program starts) opens the numbers, the lead changes, the notes and every stretch the battle ran in a train. The *Notes* column names each other driver of a train once (at most three, then "+N").
- **Track map** on the right, with its own *Trail behind* (4 s) and *Look ahead* (2 s) and a choice for the gap colours: *All cars*, *Selected battle / duel only* (no lines while nothing is selected) or *Off* (also no gap on the line of the selected pair). Zoom and initials follow the Overtakes tab. *Gap colours* (on both maps) draws a line from every car to the nearest car in front of it when they are close: yellow, orange or red as above. The dotted line of the selected pair shows the time gap and the distance along the road.
- **Gap chart** at the bottom: the time gap of the selected battle over time, on colour bands (red, orange, yellow, grey = the battle goes on). Thick red on the zero line = side by side, vertical lines = lead changes (map labels, e.g. `A > HG`). The strips show the phases (dark = close, light = pause), all clips of the new replay and the clip of the selected row. Click or drag to jump, wheel to zoom, *Whole battle* to reset.

**Stunts tab**
- **Jump**: all four wheels in the air (no load) for 0.2 s or more; shows time in the air, distance through the air, height and a hard landing.
- **Two wheels**: both wheels of one side in the air for 0.5 s or more while the car leans over at least 15° (in normal corners an inner wheel often lifts a little with the car leaning only 4-9°; that is not counted).
- **On its side** (leaning 70° or more for 0.5 s) and **on its roof** (over 135°), noting whether the car got back on its wheels.
- Jumps and two wheels need the wheel load; v2 replays (CSP 0.3.2+) hold it only for the local car. For the other cars a jump is **estimated**: the car falls freely (its vertical speed drops by at least 7 m/s² for 0.2 s or more) while at least two wheels hang fully extended. This finds the jumps the game marks on its replay bar, but also most small hops over crests (they look the same in the recorded data), so these jumps are marked *estimated* and get half the score. *Two wheels* is estimated the same way for those cars: both wheels of one side hang fully extended (the others do not) for 0.5 s or more while the car leans over at least 15°.
- A stunt or collision after the car's finish (the cool-down lap) is marked *after the finish* and gets half the score.
- Driver filter, a checkbox per kind, sort by time or score, tick and clip length per stunt (default 3 s / 3 s), *Best moment*, details and a track map.

**Collisions tab**
- In v2 replays (CSP 0.3.2+) the game's own **recorded contacts** come first, marked *contact recorded by the game*: every contact of the local car (also small touches without damage or speed loss) with the other car, and the wall and track contacts of the other cars. Contacts between two online cars are not recorded by the game.
- Further, a collision is a rise in a car's damage, or a sudden speed loss of 30 km/h within about 0.27 s (more than braking can do). Another car within 6 m makes it **car vs car** (with the side where the other car was), else **wall / barrier**.
- After its finish, a car that stops and is then teleported within 15 s was sent to the pits by the game: that speed loss is not a collision.
- Columns: other car at (front/rear/left/right), speed lost, damage, score. The score counts the speed lost, the damage and what followed: off track, on its side or roof, stopped. Without damage on the server only sudden speed losses are found.
- These collisions are also the *contact* note of overtakes and battles.
- The same filters, sorting, ticks, clips and map as the Stunts tab.

**Save tab**
- Overview of the clips that will be in the new replay, from the ticked overtakes and the ticked battles/phases together: from, to, length and what is inside, with the total length. Clips that overlap are joined, so an overtake inside a ticked battle does not give a second clip.
- *Extra data from the original*, *Camera follows* and *Save new replay...* (the mp4 export is planned).

## Overtakes

The **Overtakes** list shows every pass: replay time, lap, overtaker, passed driver and notes. Pick a driver to see only his overtakes, and use the two checkboxes (both on by default) to choose **Overtakes by this driver** and/or **Driver overtaken**. The **Use** column holds a tickbox per overtake: click it (or select rows and press the space bar) to tick, or use *Tick all shown* / *Untick all shown*. Ticks are kept when you change the driver filter; they are what will go into the new replay. Click a row elsewhere to jump to that moment in the standings. All tables have scroll bars. Notes mark: lapping (a lapped car is involved, needs track data), overtaker or passed car off track (all four wheels off the tarmac; one or two wheels over the white line is legal and not marked), and contact (a car lost speed suddenly without braking for it, e.g. a wall or collision; thresholds are not tuned on a real crash yet). With the track's 3D model (.kn5, found in the game folder) the program checks where each wheel is against the road, kerb and pit meshes: off track means all four wheels off those surfaces. Without a model it uses the tyre dirt values. The AI line's edge distances are not used for off-track checks: they are narrower than the real tarmac.

## Battles

`battles.py` finds cars that drive close together for a while (shown in the Battles tab; `python battles.py replay.acreplay [game folder]` gives a text listing).

- **Gap** is a time gap, measured like race timing: how long ago the car in front was where the car behind is now. It is taken from the recorded positions, so it is just as accurate without a racing line. Side by side = the two cars overlap along the road (centres less than 4 m apart).
- **Close** is a gap of at most 1.0 s (yellow up to 1.0 s, orange under 0.5 s, red under 0.2 s or side by side). A battle starts at the first close moment and goes on while the gap stays within 2.0 s; time between 1.0 and 2.0 s is a **pause**, at most 20 s long. It needs 5 s of close time in total. All of these are settings.
- A battle is split into **phases** (close / pause), with the smallest and largest gap, side by side time, **lead changes** measured on the road, a **best moment** (first side by side, else the smallest gap) and the start of every red moment. The score (close time + 2x red + 3x side by side, per minute of battle (at least 30 s), + 10 per lead change) puts the best ones first, not simply the longest.
- **Trains**: a train lasts as long as the same 3 or more cars are linked by running battles. A car that joins or leaves starts a new train, so in a tight field the trains do not chain on through the whole race. The two-car battles stay the basis: they are the duels of the train; duels that only partly overlap a train are marked "train with ...".
- **The start** is one entry of its own, until no group of 4 or more cars is left (or the leader finished lap 1). Normal battles are only searched after it.
- Notes: lapping (needs the racing line), contact, off track. A battle ends when a car enters the pit lane (needs a PIT surface in the track model) or stops.
- **Camera** (*Camera follows* in the Save tab): in a battle the camera follows the chaser of the closest pair (*Car that overtakes / chases*) or the car in front (*Car that is passed / in front*), and switches when that changes (after 1 s, at most every 3 s). *Chaser, same car all through a battle* stays on the car that was the chaser at the start of the clip. At the start the camera follows the leader.

## Units

The **Units** switch at the top right toggles between **Metric** (m, km, km/h) and **Imperial** (ft, mi, mph). It changes the gap columns, both distance columns (short and long), the speed column, the "Driven" column in the drivers table and the chart axis. The choice is remembered in `.ac_overtake_finder.json` in your user folder.

## How replays are opened

The program checks each file and tries, in order:

1. **Exact layout**: the known layout (format version 16). The frame size is worked out per car, because it depends on the car (number of wing/aero elements), and tracks with extra objects are handled. A different version number with the same layout also opens, with a note.
2. **Scan (limited)**: if the exact layout does not fit, the file is searched for car blocks and the frame size and position are detected from the data. This gives positions and gaps only: no lap numbers or speeds, and times assume 30 ms per frame.

The line under the file name shows which method was used. If neither works, the program offers to save a small **diagnostic report** (text file). Send that file (or the replay itself) to get support for the format added.

## New replays of CSP 0.3.2 (v2)

Custom Shaders Patch 0.3.2 records replays in a new, much smaller format (version 100, enabled by default).
The program reads them for analysis: every tab works (classification, overtakes, battles, stunts, collisions),
with the same data per car as for older replays: positions, speed, laps (from the lap timer; the full lap
list is only stored for car 0), pedals, gear, tilt, tyre dirt, and wheel load and damage where the replay
holds them, and the contacts the game recorded (used on the Collisions tab). The line under the file name
says "read with: v2 (CSP 0.3.2+)".

- **Cutting** a v2 replay into a new replay (*Save new replay...*) is not supported yet. In the game, the
  replay bar's cut markers and *Save replay* keep one part of a replay.
- Running from source needs the **zstandard** package (`pip install zstandard`), or Python 3.14+. The exe
  includes it.
- The format is described by CSP at https://docs.acstuff.club/general/replay-format/; the reader follows it
  (every stored value equal to that page's example reader). What the program uses is in
  [docs/v2-format.md](docs/v2-format.md).

## Cars without position data

Some replays (seen in an online Practice session) list many drivers but only record movement for some of them; every frame of the other cars is empty. Those cars are shown at the bottom of the drivers table as "no position data", and are left out of the standings and the chart. A note under the file name says how many.

## Game folder and track data

At the first start the program looks for Assetto Corsa itself (Steam locations). If it cannot find it, it asks for the folder (the one that contains `content`). Change it later with **Game folder...** (top left).

For each replay the program searches `content/tracks/<track>` (all subfolders, e.g. `ai/` or `<layout>/ai/`) for `fast_lane.ai`, the AI racing line, and checks that it matches the recorded driving. With it, distances, gaps and lap numbers are exact (distance from the start line, negative on the grid). The line under the file name says which file was used.

Tracks without an AI line, a damaged line, a track that is not installed, or no game folder: the program falls back to the distance driven (estimated gaps) and says why.

**Race start.** Laps and distances count from the moment the race starts: the first moment at least half of the field drives after standing still. A car within 250 m before the line at that moment stands on the grid (distance just below 0), whatever it did before. In online replays cars often appear in the pits first and are then placed on the grid; that move does not count as a lap. A replay that starts during the race (the field already drives) uses the first frame instead.

## Notes

- The replay format is reverse engineered; only format version 16 has been verified against real files.
- `python selftest.py` tries to read every `.acreplay` in the folder without opening a window, and runs the race start checks (`test_start.py`).

## Saving a new replay

Tick the overtakes you want (column **Use**). Each tick becomes a clip: by default **5 seconds before and 5 seconds after** the overtake. The default is set with the two number boxes *Clip around each overtake - default: before / after* (0-60 s, remembered in `.ac_overtake_finder.json`).

Per overtake you can change this: select one or more rows in the list and use the **Before** and **After** sliders (or the `-` / `+` buttons, one second per step). The columns *Before (s)* and *After (s)* show the values; a `*` means it was set by hand. *Reset to default* puts the selected rows back to the default. Changing the default changes every row that was not set by hand. Overlapping clips are joined. The chart shows the clips as a green strip and the list shows the total length.

**Save new replay...** writes a new `.acreplay` with only the clips, one after the other. The original is never changed or overwritten. Copy the result to `Documents\Assetto Corsa\replay` to play it in the game. The cars jump from the end of one clip to the start of the next.

*Extra data*: replays recorded with the Custom Shaders Patch end with race settings and shader data that belong to the original frames. **None** (default) leaves all of that out, as the known replay merger tools do. **Race settings only** keeps the settings but not the per-frame shader data. **Everything, unchanged** keeps all of it, although the per-frame parts no longer match the cut replay. If the game does not accept a new replay, try another option.

## Camera follows the overtaking car (needs the in-game app)

A replay file does not store which car the camera follows; the game decides that while playing (it starts on the car of the person who recorded the replay). So *Save new replay...* can also write a **camera plan**: with *Camera follows* set to *Car that overtakes* (or *Car that is passed*), a small JSON file `<name>.focus.json` is written next to the new replay (keep them together). At the start of each clip the plan switches to the car of that overtake; when a clip holds several overtakes it switches halfway between them.

The in-game part is the CSP Lua app in `lua_app\OvertakeFocus`:

1. Copy the folder `OvertakeFocus` to `<Assetto Corsa folder>\apps\lua\OvertakeFocus`.
2. Start the game, open the replay saved by this program, and switch on **Overtake Focus** in the apps list. Its window shows the plan, the replay time, the followed car, and which replay fields this CSP version offers.
3. When a replay plays, the app finds its plan in two ways:
   - **By name**: the game writes the replay's file name in `Documents\Assetto Corsa\cfg\race.ini` (`[REPLAY] FILENAME=...`). The app looks in the folder of that replay (e.g. `replay\temp` when FILENAME is `temp\name.acreplay`), then in `replay` and `replay\temp`, for `<name>.focus.json`, also under the name Content Manager may give it (`<name>.focus.json.acreplay`). When another replay is loaded, it looks again.
   - **By car positions**, when no plan has the replay's name (e.g. you renamed the replay): every plan holds where each car is at every second of its replay; the app compares all plans in the replay folder with where the cars are and uses the one that matches (80 % of the cars within 8 m). This also tells apart several exports from the same race.
4. **Open plan...** opens a file dialog to pick a plan by hand (it stays until the next replay starts). The window warns when the cars are not where the plan has them. **Search again** repeats the search. *Details* shows each plan's match.
5. While the replay plays the app switches the followed car by itself. *Follow the plan* turns it off.

Plans saved before this version have no positions: open them with *Open plan...*, or save the replay again.

Content Manager renames every file in the replay folder that does not end in `.acreplay`, so the plan may show up in its replay list as `<name>.focus.json` with a `.acreplay` extension. It is not a replay; leave it there, the app finds it.

This app was written without being able to run the game (tested only for the plan file). If the window shows "NO" or "not found" for a field, or the followed car does not change, send a screenshot of the app window.


Note: *Save new replay...* proposes the original name plus `_export` (e.g. `race_export.acreplay`), and never overwrites the replay it is reading: choosing the original name adds `_export` automatically.
