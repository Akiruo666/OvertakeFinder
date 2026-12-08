"""The track map box used on every tab: the same bar of options above the map.

  Trail behind / Look ahead   seconds of path drawn behind and in front of the
                              selected cars
  Zoom on selecting           Off, Half (about 450 m across) or Full (about 120 m)
  Other cars                  Full name, Initials or Hidden: how the cars that are
                              not selected are shown (Hidden only while something
                              is selected, so the map is never empty)
  Gap colours                 All cars, Selected only, or Off

Every tab keeps its own choices in the config, under its own prefix.
"""
import tkinter as tk
from tkinter import ttk

import mapview

ZOOM_CHOICES = (("off", "Off"), ("half", "Half"), ("full", "Full"))
LABEL_CHOICES = (("full", "Full name"), ("initials", "Initials"), ("hidden", "Hidden"))
GAP_ALL, GAP_SELECTED, GAP_OFF = "all", "selected", "off"
GAP_MODES = ((GAP_ALL, "All cars"), (GAP_SELECTED, "Selected only"), (GAP_OFF, "Off"))


def _seconds(value, fallback):
    try:
        return max(0, min(20, int(round(float(value)))))
    except (TypeError, ValueError):
        return fallback


class MapPanel:
    """`prefix`: config key prefix ("map_" for the Overtakes tab). `defaults`:
    trail_s, ahead_s, zoom, labels, gaps used when nothing was saved.
    `on_change()` is called after an option changed (to redraw / re-zoom)."""

    def __init__(self, parent, app, cfg, prefix, colors, defaults, on_change=None):
        self.app = app
        self.prefix = prefix
        self.on_change = on_change
        self.box = ttk.Labelframe(parent, text="Track map (wheel = zoom, drag = move, double-click = reset)",
                                  padding=4)

        def saved(key, default):
            return cfg.get(prefix + key, defaults.get(key, default))

        row1 = ttk.Frame(self.box)
        row1.pack(fill="x")
        self.trail_var = tk.StringVar(value=str(_seconds(saved("trail_s", mapview.TRAIL_S), mapview.TRAIL_S)))
        self.ahead_var = tk.StringVar(value=str(_seconds(saved("ahead_s", mapview.AHEAD_S), mapview.AHEAD_S)))
        ttk.Label(row1, text="Trail behind").pack(side="left")
        for var, text in ((self.trail_var, "s   Look ahead"), (self.ahead_var, "s")):
            spin = ttk.Spinbox(row1, from_=0, to=20, width=3, textvariable=var, command=self.apply)
            spin.pack(side="left", padx=4)
            spin.bind("<Return>", lambda e: self.apply())
            spin.bind("<FocusOut>", lambda e: self.apply())
            ttk.Label(row1, text=text).pack(side="left")

        row2 = ttk.Frame(self.box)
        row2.pack(fill="x", pady=(2, 0))
        self.zoom_var = self._combo(row2, "Zoom on selecting:", ZOOM_CHOICES, saved("zoom", "half"), 7)
        self.labels_var = self._combo(row2, "Other cars:", LABEL_CHOICES, saved("labels", "initials"), 10)
        self.gaps_var = self._combo(row2, "Gap colours:", GAP_MODES, saved("gaps", GAP_ALL), 13)

        canvas = tk.Canvas(self.box, background=mapview.GRASS, height=200, width=200, highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self.canvas = canvas
        self.map = mapview.MapView(canvas, colors)
        self.apply(redraw=False)

    def _combo(self, parent, title, choices, key, width):
        ttk.Label(parent, text=title).pack(side="left", padx=(0 if title.startswith("Zoom") else 12, 4))
        var = tk.StringVar(value=dict(choices).get(key, choices[0][1]))
        box = ttk.Combobox(parent, textvariable=var, state="readonly", width=width,
                           values=[label for _k, label in choices])
        box.pack(side="left")
        box.bind("<<ComboboxSelected>>", lambda e: self.apply())
        return var

    @staticmethod
    def _key(var, choices, fallback):
        return next((k for k, label in choices if label == var.get()), fallback)

    def zoom_level(self):
        return self._key(self.zoom_var, ZOOM_CHOICES, "half")

    def labels(self):
        return self._key(self.labels_var, LABEL_CHOICES, "initials")

    def gap_mode(self):
        return self._key(self.gaps_var, GAP_MODES, GAP_ALL)

    def apply(self, redraw=True):
        m = self.map
        m.trail_s = _seconds(self.trail_var.get(), mapview.TRAIL_S)
        m.ahead_s = _seconds(self.ahead_var.get(), mapview.AHEAD_S)
        self.trail_var.set(str(m.trail_s))
        self.ahead_var.set(str(m.ahead_s))
        m.other_labels = self.labels()
        mode = self.gap_mode()
        m.gap_lines = m.gap_label = mode != GAP_OFF
        self.app._save_config(**{self.prefix + "trail_s": m.trail_s, self.prefix + "ahead_s": m.ahead_s,
                                 self.prefix + "zoom": self.zoom_level(), self.prefix + "labels": m.other_labels,
                                 self.prefix + "gaps": mode})
        if redraw and self.on_change is not None:
            self.on_change()

    def prepare(self, frame, units, highlight, selected):
        """Set what the map draws next (call draw() after)."""
        m = self.map
        m.frame, m.units, m.highlight, m.selected = frame, units, tuple(highlight), selected
        m.gap_cars = set(m.highlight) if self.gap_mode() == GAP_SELECTED else None

    def draw(self):
        self.map.draw_cars()
