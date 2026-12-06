"""A tab with a list of actions (stunts or collisions, see actions.py).

The same layout for both: a driver filter, a checkbox per kind, sorting by time
or score, a tick and clip length per action, details, and a track map that
zooms onto the car(s). Ticked actions become clips in the Save tab.
"""
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

import analysis
import clips
import mapview

TICK_ON, TICK_OFF = "☑", "☐"
ALL_DRIVERS = "All drivers"
SORTS = (("time", "Time"), ("score", "Score"))


class ActionTab:
    """`spec`: name (config prefix), title (word for one action), kinds
    ((key, label), ...), columns ((key, heading, width), ...) and `values(action)`
    giving the cells of those columns."""

    def __init__(self, app, parent, cfg, spec):
        self.app = app
        self.spec = spec
        self.name = spec["name"]
        self.actions = []
        self.ticked = set()           # keys
        self.override = {}            # key -> (before, after)
        self.rows = {}                # iid -> action index
        self.selected = None
        self._syncing = False
        self.before = clips.clamp_seconds(cfg.get(self.name + "_before_s"), clips.BATTLE_BEFORE_S)
        self.after = clips.clamp_seconds(cfg.get(self.name + "_after_s"), clips.BATTLE_AFTER_S)
        hidden = cfg.get(self.name + "_hidden_kinds")
        hidden = set(hidden) if isinstance(hidden, list) else set()

        row1 = ttk.Frame(parent)
        row1.pack(fill="x", pady=(2, 2))
        ttk.Label(row1, text="Driver:").pack(side="left")
        self.driver_var = tk.StringVar(value=ALL_DRIVERS)
        self.driver_box = ttk.Combobox(row1, textvariable=self.driver_var, state="readonly",
                                       values=[ALL_DRIVERS], width=30)
        self.driver_box.pack(side="left", padx=6)
        self.driver_box.bind("<<ComboboxSelected>>", lambda e: self.fill())
        ttk.Label(row1, text="Sort by:").pack(side="left", padx=(10, 0))
        self.sort_var = tk.StringVar(value=dict(SORTS).get(cfg.get(self.name + "_sort"), "Time"))
        sbox = ttk.Combobox(row1, textvariable=self.sort_var, state="readonly", width=8,
                            values=[label for _k, label in SORTS])
        sbox.pack(side="left", padx=6)
        sbox.bind("<<ComboboxSelected>>", lambda e: self._on_sort())
        ttk.Button(row1, text="Tick all shown", command=lambda: self.tick_shown(True)).pack(side="left", padx=(14, 0))
        ttk.Button(row1, text="Untick all shown", command=lambda: self.tick_shown(False)).pack(side="left", padx=6)
        ttk.Label(row1, text="Default clip:  before").pack(side="left", padx=(12, 0))
        self.before_var = tk.StringVar(value=str(self.before))
        self.after_var = tk.StringVar(value=str(self.after))
        for var, text in ((self.before_var, "s   after"), (self.after_var, "s")):
            spin = ttk.Spinbox(row1, from_=0, to=clips.MAX_CLIP_S, width=4, textvariable=var,
                               command=self._on_default)
            spin.pack(side="left", padx=4)
            spin.bind("<Return>", lambda e: self._on_default())
            spin.bind("<FocusOut>", lambda e: self._on_default())
            ttk.Label(row1, text=text).pack(side="left")

        row2 = ttk.Frame(parent)
        row2.pack(fill="x", pady=(0, 2))
        ttk.Label(row2, text="Show:").pack(side="left")
        self.kind_vars = {}
        for key, label in spec["kinds"]:
            var = tk.BooleanVar(value=key not in hidden)
            ttk.Checkbutton(row2, text=label, variable=var, command=self._on_kinds).pack(side="left", padx=(8, 0))
            self.kind_vars[key] = var
        self.count_var = tk.StringVar(value="")
        ttk.Label(row2, textvariable=self.count_var).pack(side="left", padx=16)
        self.note_var = tk.StringVar(value=spec.get("note", ""))
        ttk.Label(parent, textvariable=self.note_var, foreground="#666666", wraplength=1400,
                  justify="left").pack(fill="x")

        self.paned = ttk.Panedwindow(parent, orient="horizontal")
        self.paned.pack(fill="both", expand=True)
        self._sash_set = False
        left = ttk.Frame(self.paned)
        detail = ttk.Frame(left, padding=(0, 4, 0, 0))
        detail.pack(side="bottom", fill="x")
        buttons = ttk.Frame(detail)
        buttons.pack(fill="x")
        self.best_btn = ttk.Button(buttons, text="Best moment", command=self.best_moment, state="disabled")
        self.best_btn.pack(side="left")
        panel = ttk.Frame(detail, padding=(0, 4, 0, 0))
        panel.pack(fill="x")
        ttk.Label(panel, text="Clip of the selected row(s):").pack(side="left")
        self.sel_before = self._slider(panel, "Before", 0)
        self.sel_after = self._slider(panel, "After", 1)
        ttk.Button(panel, text="Reset to default", command=self.reset_selected).pack(side="left", padx=10)
        self.detail_btn = ttk.Button(detail, text="> Details", width=12, command=self.toggle_detail)
        self.detail_btn.pack(anchor="w", pady=(4, 0))
        self.detail_var = tk.StringVar(value="Select a row to see its details.")
        self.detail_label = ttk.Label(detail, textvariable=self.detail_var, justify="left", wraplength=620)
        self.detail_open = False

        cols = ("tick", "time", "lap", "kind", "cars") + tuple(k for k, _h, _w in spec["columns"]) + \
            ("score", "before", "after", "notes")
        self.tree = app._scrolled_tree(left, horizontal=True, columns=cols, show="headings", height=10,
                                       selectmode="extended")
        heads = [("tick", "Use", 40), ("time", "Replay time", 80), ("lap", "Lap", 45),
                 ("kind", spec["title"], 100), ("cars", "Driver(s)", 240)] + list(spec["columns"]) + \
            [("score", "Score", 50), ("before", "Before (s)", 70), ("after", "After (s)", 70), ("notes", "Notes", 260)]
        for key, text, width in heads:
            self.tree.heading(key, text=text)
            self.tree.column(key, width=width, stretch=key in ("cars", "notes"),
                             anchor="w" if key in ("cars", "notes", "kind") else "center")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Button-1>", self._on_click)
        self.tree.bind("<space>", self._on_space)
        self.paned.add(left, weight=5)

        map_box = ttk.Labelframe(self.paned, text="Track map (wheel = zoom, drag = move, double-click = reset)",
                                 padding=4)
        canvas = tk.Canvas(map_box, background=mapview.GRASS, height=200, width=200, highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self.map = mapview.MapView(canvas, app.colors_list)
        self.map.gap_lines = False
        self.map.trail_s, self.map.ahead_s = 4, 2
        self.paned.add(map_box, weight=4)
        bold = tkfont.nametofont("TkDefaultFont").copy()
        bold.configure(weight="bold")

    # ------------------------------------------------------------ layout
    def place_sash(self):
        if self._sash_set:
            return
        try:
            w = self.paned.winfo_width()
            if w < 300:
                self.app.after(250, self.place_sash)
                return
            self.paned.sashpos(0, int(w * 0.6))
            self._sash_set = True
        except tk.TclError:
            pass

    def toggle_detail(self):
        self.detail_open = not self.detail_open
        self.detail_btn.configure(text="v Details" if self.detail_open else "> Details")
        if self.detail_open:
            self.detail_label.pack(anchor="w", pady=(2, 0))
        else:
            self.detail_label.pack_forget()

    def _slider(self, parent, title, which):
        box = ttk.Frame(parent)
        box.pack(side="left", padx=(10, 0))
        ttk.Label(box, text=title).pack(side="left")
        ttk.Button(box, text="-", width=2, command=lambda: self._nudge(which, -1)).pack(side="left", padx=(4, 0))
        scale = ttk.Scale(box, from_=0, to=clips.MAX_CLIP_S, orient="horizontal", length=140,
                          command=lambda v, w=which: self._on_slider(w, v))
        scale.pack(side="left")
        ttk.Button(box, text="+", width=2, command=lambda: self._nudge(which, 1)).pack(side="left")
        label = tk.StringVar(value="- s")
        ttk.Label(box, textvariable=label, width=7).pack(side="left", padx=(4, 0))
        return {"scale": scale, "label": label}

    # ------------------------------------------------------------ data
    def load(self, actions):
        self.actions = actions
        self.ticked, self.override, self.selected = set(), {}, None
        app = self.app
        names = sorted({app.replay.cars[i].driver for i in app.model.active})
        self.driver_box.configure(values=[ALL_DRIVERS] + names)
        self.driver_var.set(ALL_DRIVERS)
        self.map.share_from(app.map)
        self.fill()

    @staticmethod
    def key(a):
        return (a.kind, tuple(a.cars), a.start)

    def span(self, key):
        return self.override.get(key, (self.before, self.after))

    def clip_items(self, keys=None):
        """Dicts for the clips and the camera plan (see BattlesTab.battle_clip_items)."""
        app = self.app
        if not app.model:
            return []
        cars = app.replay.cars
        out = []
        keys = self.ticked if keys is None else keys
        for a in self.actions:
            k = self.key(a)
            if k not in keys:
                continue
            first, last = clips.stretch(app.model, a.start, a.end, *self.span(k))
            names = " vs ".join(cars[i].driver for i in a.cars)
            label = "%s %s: %s %s" % (self.spec["title"].lower(), a.kind, names, analysis.fmt_clock(a.start_s))
            out.append({"first": first, "last": last, "cars": list(a.cars), "pairs": [], "label": label,
                        "start": a.start, "end": a.end, "note": "%s: %s" % (a.kind, names)})
        return out

    # ------------------------------------------------------------ list
    def _visible(self, a):
        if not self.kind_vars.get(a.kind, tk.BooleanVar(value=True)).get():
            return False
        pick = self.driver_var.get()
        return pick == ALL_DRIVERS or any(self.app.replay.cars[i].driver == pick for i in a.cars)

    def fill(self):
        tree = self.tree
        tree.delete(*tree.get_children())
        self.rows = {}
        app = self.app
        if not app.model:
            self.count()
            return
        order = list(range(len(self.actions)))
        if self.sort_var.get() == "Score":
            order.sort(key=lambda n: -self.actions[n].score)
        cars = app.replay.cars
        for n in order:
            a = self.actions[n]
            if not self._visible(a):
                continue
            k = self.key(a)
            iid = "a%d" % n
            self.rows[iid] = n
            b, f = self.span(k)
            mark = "*" if k in self.override else ""
            tree.insert("", "end", iid=iid, values=(
                TICK_ON if k in self.ticked else TICK_OFF, analysis.fmt_clock(a.start_s),
                "-" if a.lap is None else a.lap, a.kind, " vs ".join(cars[i].driver for i in a.cars),
                *self.spec["values"](a), "%.0f" % a.score, "%d%s" % (b, mark), "%d%s" % (f, mark),
                ", ".join(a.flags)))
        self.count()

    def count(self):
        n_t = sum(1 for a in self.actions if self.key(a) in self.ticked)
        self.count_var.set("%d shown of %d   |   %d ticked   (* = clip length set by hand)" % (
            len(self.rows), len(self.actions), n_t))

    def changed(self):
        """Ticks or clip lengths changed: refresh this list and every total."""
        for iid, n in self.rows.items():
            a = self.actions[n]
            k = self.key(a)
            b, f = self.span(k)
            mark = "*" if k in self.override else ""
            self.tree.set(iid, "tick", TICK_ON if k in self.ticked else TICK_OFF)
            self.tree.set(iid, "before", "%d%s" % (b, mark))
            self.tree.set(iid, "after", "%d%s" % (f, mark))
        self._sync_sliders()
        self.count()
        if self.app.model:
            self.app._update_tick_count()

    def _on_sort(self):
        key = next((k for k, label in SORTS if label == self.sort_var.get()), "time")
        self.app._save_config(**{self.name + "_sort": key})
        self.fill()

    def _on_kinds(self):
        hidden = [k for k, v in self.kind_vars.items() if not v.get()]
        self.app._save_config(**{self.name + "_hidden_kinds": hidden})
        self.fill()

    def _on_default(self):
        self.before = clips.clamp_seconds(self.before_var.get(), self.before)
        self.after = clips.clamp_seconds(self.after_var.get(), self.after)
        self.before_var.set(str(self.before))
        self.after_var.set(str(self.after))
        self.app._save_config(**{self.name + "_before_s": self.before, self.name + "_after_s": self.after})
        self.override = {k: v for k, v in self.override.items() if v != (self.before, self.after)}
        self.changed()

    def _selected_keys(self):
        return [self.key(self.actions[self.rows[iid]]) for iid in self.tree.selection() if iid in self.rows]

    def _set_span(self, k, which, value):
        span = list(self.span(k))
        span[which] = value
        if tuple(span) == (self.before, self.after):
            self.override.pop(k, None)
        else:
            self.override[k] = tuple(span)

    def _on_slider(self, which, value):
        if self._syncing or not self.app.model:
            return
        keys = self._selected_keys()
        for k in keys:
            self._set_span(k, which, clips.clamp_seconds(value))
        if keys:
            self.changed()

    def _nudge(self, which, delta):
        keys = self._selected_keys()
        if not keys:
            return
        value = clips.clamp_seconds(self.span(keys[0])[which] + delta)
        for k in keys:
            self._set_span(k, which, value)
        self.changed()

    def reset_selected(self):
        for k in self._selected_keys():
            self.override.pop(k, None)
        self.changed()

    def _sync_sliders(self):
        keys = self._selected_keys()
        self._syncing = True
        try:
            for box, k in ((self.sel_before, 0), (self.sel_after, 1)):
                if keys:
                    value = self.span(keys[0])[k]
                    box["scale"].set(value)
                    box["label"].set("%d s" % value + ("" if len(keys) == 1 else " (+%d)" % (len(keys) - 1)))
                else:
                    box["label"].set("- s")
        finally:
            self._syncing = False

    def tick_shown(self, on):
        for n in self.rows.values():
            k = self.key(self.actions[n])
            if on:
                self.ticked.add(k)
            else:
                self.ticked.discard(k)
        self.changed()

    def _toggle(self, iids, on=None):
        keys = [self.key(self.actions[self.rows[i]]) for i in iids if i in self.rows]
        if not keys:
            return
        if on is None:
            on = keys[0] not in self.ticked
        for k in keys:
            if on:
                self.ticked.add(k)
            else:
                self.ticked.discard(k)
        self.changed()

    def _on_click(self, event):
        tree = self.tree
        if tree.identify_region(event.x, event.y) == "cell" and tree.identify_column(event.x) == "#1":
            iid = tree.identify_row(event.y)
            if iid:
                self._toggle([iid])
                return "break"
        return None

    def _on_space(self, _event=None):
        self._toggle(list(self.tree.selection()))
        return "break"

    # ------------------------------------------------------------ selection
    def _on_select(self, _event=None):
        sel = self.tree.selection()
        self._sync_sliders()
        if not sel or sel[0] not in self.rows or not self.app.model:
            return
        n = self.rows[sel[0]]
        if n == self.selected:
            return
        self.selected = n
        a = self.actions[n]
        self.best_btn.configure(state="normal")
        self._detail(a)
        frame = max(0, a.start - int(1.0 / (self.app.replay.interval_ms / 1000.0)))
        if len(sel) == 1:
            self.map.zoom_to(a.cars, a.best_frame, level=self.app._zoom_level())
        self.app.set_frame(frame)

    def _detail(self, a):
        cars = self.app.replay.cars
        lines = ["%s: %s, %s - %s (%.1f s), score %.0f." % (
            a.kind, " vs ".join(cars[i].driver for i in a.cars), analysis.fmt_clock(a.start_s),
            analysis.fmt_clock(a.end_s), a.duration_s, a.score)]
        lines.append(self.spec["detail"](a, self.app))
        if a.flags:
            lines.append("Notes: " + ", ".join(a.flags))
        self.detail_var.set("\n".join(line for line in lines if line))

    def best_moment(self):
        if self.selected is not None and self.app.model:
            self.app.set_frame(self.actions[self.selected].best_frame)

    def update_map(self):
        app = self.app
        m = self.map
        m.frame = app.frame
        m.units = app.units
        m.initials = app.map.initials
        a = self.actions[self.selected] if self.selected is not None and self.selected < len(self.actions) else None
        m.highlight = tuple(a.cars) if a is not None else ()
        pick = self.driver_var.get()
        m.selected = next((i for i in app.model.active if app.replay.cars[i].driver == pick), None) \
            if pick != ALL_DRIVERS else None
        m.draw_cars()
