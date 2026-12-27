# TaskLight · crosshair.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
crosshair.py — what the crosshair looks like (pure geometry, no windows).

Coordinates are pixels relative to the screen centre; a rectangle is
(x, y, width, height). crosshair_overlay.py draws them.
"""
import math, re
from dataclasses import dataclass

STYLES = ("cross", "t", "x", "chevron", "circle", "square", "dot")
OUTLINE_COLOR = "#000000"

# name: (setting key, default, lowest, highest)
_LIMITS = {
    "size":      ("crosshair_size",      6,     1,  200),   # arm length / radius
    "thickness": ("crosshair_thickness", 2,     1,   20),
    "gap":       ("crosshair_gap",       3,     0,  100),
    "dot":       ("crosshair_dot",       0,     0,   40),   # centre dot, 0 = none
    "outline":   ("crosshair_outline",   1,     0,    5),
    "offset_x":  ("crosshair_offset_x",  0, -4000, 4000),
    "offset_y":  ("crosshair_offset_y",  0, -4000, 4000),
}


@dataclass(frozen=True)
class CrosshairConfig:
    style: str = "cross"
    color: str = "#00ff00"
    size: int = 6
    thickness: int = 2
    gap: int = 3
    dot: int = 0
    outline: int = 1
    offset_x: int = 0
    offset_y: int = 0

    @classmethod
    def from_settings(cls, get):
        """Build from a `get(key)` function. Unreadable values become the
        default, out-of-range values are clamped."""
        values = {}
        for name, (key, default, lo, hi) in _LIMITS.items():
            try:
                v = int(float(get(key)))
            except (TypeError, ValueError, OverflowError):
                v = default
            values[name] = max(lo, min(hi, v))
        style = get("crosshair_style")
        values["style"] = style if style in STYLES else "cross"
        color = str(get("crosshair_color") or "").strip().lower()
        values["color"] = color if re.fullmatch(r"#[0-9a-f]{6}", color) else "#00ff00"
        return cls(**values)


def shapes(cfg):
    """(outline_rects, fill_rects). Draw the outline first, the fill on top."""
    t = cfg.thickness
    c0, c1 = -(t // 2), -(t // 2) + t       # the lines cross in [c0, c1)
    fill = []
    if cfg.style in ("cross", "t"):
        reach = cfg.gap + cfg.size
        fill = [(c0, c0 - reach, t, cfg.size),       # top
                (c0, c1 + cfg.gap, t, cfg.size),     # bottom
                (c0 - reach, c0, cfg.size, t),       # left
                (c1 + cfg.gap, c0, cfg.size, t)]     # right
        if cfg.gap == 0:
            fill.append((c0, c0, t, t))              # no hole in a plain plus
        if cfg.style == "t":
            del fill[0]                      # no top arm
    elif cfg.style == "circle":
        fill = _ring((c0 + c1) / 2, cfg.size, t)
    elif cfg.style == "square":
        r, side = cfg.size, 2 * cfg.size + t
        fill = [(c0 - r, c0 - r, side, t), (c0 - r, c0 + r, side, t),
                (c0 - r, c0 - r + t, t, side - 2 * t), (c0 + r, c0 - r + t, t, side - 2 * t)]
        fill = [rect for rect in fill if rect[2] > 0 and rect[3] > 0]
    elif cfg.style in ("x", "chevron"):
        steps = range(cfg.gap, cfg.gap + cfg.size)
        if cfg.style == "x":
            corners = ((-1, -1), (1, -1), (-1, 1), (1, 1))
        else:                       # ^ under the centre: the tip marks the aim
            corners = ((-1, 1), (1, 1))
        fill = list(dict.fromkeys((c0 + sx * i, c0 + sy * i, t, t)
                                  for sx, sy in corners for i in steps))
    dot = cfg.dot
    if cfg.style == "dot" and not dot:
        dot = t + 2
    if dot:
        dot += (dot - t) % 2      # same odd/even as the lines, so it sits dead centre
        start = c0 + (t - dot) // 2
        fill.append((start, start, dot, dot))
    o = cfg.outline
    outline = [(x - o, y - o, w + 2 * o, h + 2 * o) for x, y, w, h in fill] if o else []
    return outline, fill


def _ring(centre, radius, thickness):
    """One-pixel-high runs covering a ring of the given radius."""
    inner, outer = max(0.0, radius - thickness / 2), radius + thickness / 2
    rects = []
    for y in range(math.floor(centre - outer), math.ceil(centre + outer)):
        dy = y + 0.5 - centre
        if abs(dy) > outer:
            continue
        wide = math.sqrt(outer * outer - dy * dy)
        hole = math.sqrt(inner * inner - dy * dy) if abs(dy) < inner else 0.0
        for a, b in ([(-wide, -hole), (hole, wide)] if hole else [(-wide, wide)]):
            first = math.ceil(centre + a - 0.5 - 1e-9)
            last = math.floor(centre + b - 0.5 + 1e-9)
            if last >= first:
                rects.append((first, y, last - first + 1, 1))
    return rects


def bounds(rects):
    """The smallest (x, y, width, height) holding every rectangle."""
    x0, y0 = min(r[0] for r in rects), min(r[1] for r in rects)
    x1, y1 = max(r[0] + r[2] for r in rects), max(r[1] + r[3] for r in rects)
    return x0, y0, x1 - x0, y1 - y0
