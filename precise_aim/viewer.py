# TaskLight · precise_aim/viewer.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""Tk viewer: movement path coloured by turn-confidence, plus a confidence timeline."""
import tkinter as tk
from tkinter import ttk
from . import analyzer


def _color(c):
    r = int(60 + 195 * c); g = int(130 + 20 * c - 60 * c * c); b = int(220 - 200 * c)
    return f"#{r:02x}{max(0,min(255,g)):02x}{b:02x}"


def show(recording):
    root = tk.Tk(); root.title("precise_aim — analyzer"); root.configure(bg="#161616")
    names = analyzer.all_names()
    var = tk.StringVar(value="hybrid:balanced")
    mode = tk.StringVar(value="raw")
    bar = tk.Frame(root, bg="#161616"); bar.pack(fill="x", padx=8, pady=6)
    tk.Label(bar, text="Algorithm", bg="#161616", fg="#aaa").pack(side="left")
    ttk.Combobox(bar, textvariable=var, values=names, state="readonly", width=20).pack(side="left", padx=6)
    for t, v in (("Raw path", "raw"), ("Adjusted path", "adj")):
        tk.Radiobutton(bar, text=t, variable=mode, value=v, bg="#161616", fg="#ccc",
                       selectcolor="#202020", activebackground="#161616",
                       command=lambda: draw()).pack(side="left", padx=4)
    info = tk.Label(bar, text="", bg="#161616", fg="#777", anchor="e"); info.pack(side="right")
    path_c = tk.Canvas(root, width=760, height=420, bg="#101010", highlightthickness=0)
    path_c.pack(padx=8)
    line_c = tk.Canvas(root, width=760, height=110, bg="#101010", highlightthickness=0)
    line_c.pack(padx=8, pady=8)

    def draw(*_):
        confs = analyzer.run(recording, analyzer.build(var.get()))
        raw, adj = analyzer.adjusted_path(recording, confs)
        pts = raw if mode.get() == "raw" else adj
        path_c.delete("all"); line_c.delete("all")
        if len(pts) > 1:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
            sc = min(740 / max(maxx - minx, 1), 400 / max(maxy - miny, 1))
            f = lambda p: (10 + (p[0] - minx) * sc, 10 + (p[1] - miny) * sc)
            for i in range(1, len(pts)):
                (x1, y1), (x2, y2) = f(pts[i-1]), f(pts[i])
                path_c.create_line(x1, y1, x2, y2, fill=_color(confs[i]))
            n, T = len(confs), max(recording.duration, 1e-9)
            for i, (s, c) in enumerate(zip(recording.samples, confs)):
                x = 10 + 740 * s.t / T
                line_c.create_line(x, 100, x, 100 - 90 * c, fill=_color(c))
            if recording.labels:
                for i, l in enumerate(recording.labels):
                    if l == "turn":
                        x = 10 + 740 * recording.samples[i].t / T
                        line_c.create_line(x, 104, x, 108, fill="#ffffff")
        info.config(text=analyzer.describe(recording, confs).replace("\n", "  |  "))

    var.trace_add("write", draw)
    draw(); root.mainloop()
