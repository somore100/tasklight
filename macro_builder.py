# TaskLight · macro_builder.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
macro_builder.py — macros made by placing markers instead of recording them.

A step is a click (a spot, held for a moment) or a drag (from one spot to
another). Steps turn into the same events the recorder produces, so playback,
presets and hotkeys work unchanged, and those events turn back into steps.

Positions are screen pixels. Pure Python: no window, no input devices.
"""
import math
from dataclasses import dataclass

CLICK, DRAG = "click", "drag"
BUTTONS = ("left", "right")
MAX_STEPS = 200
MAX_MS = 600_000
DEFAULT_WAIT_MS = 500
DEFAULT_DRAG_MS = 500
DRAG_TICK_MS = 16      # a drag moves the pointer about 60 times a second
SAME_SPOT_PX = 8       # released this close to the press: a click, not a drag
CURVE_PX = 20          # a held path this far off the straight line was curved

# marker geometry, in pixels
RADIUS = 20            # ring around a click, or where a drag starts
END_RADIUS = 14        # ring where a drag ends
RING = 6               # ring thickness
BADGE = 10             # radius of the step number's bubble
LINE = 4               # drag line thickness
HEAD = 12              # arrow head length
EDGE = 2               # dark rim around everything, so it shows on any picture


def clamp_ms(value, default=0):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return int(max(0, min(MAX_MS, v)))


@dataclass
class Step:
    kind: str
    x: int
    y: int
    x2: int = 0                        # drag only
    y2: int = 0
    button: str = "left"
    hold_ms: int = 0                   # click only; 0 = a quick tap
    drag_ms: int = DEFAULT_DRAG_MS     # drag only
    wait_ms: int = DEFAULT_WAIT_MS     # pause after the step


# ── steps → events ───────────────────────────────────────────────────────────

def compile_events(steps):
    """The recorder's event list for these steps, timed in seconds from 0."""
    events, t = [], 0          # t in whole milliseconds, so nothing drifts
    end = None
    for s in steps:
        events.append(("click", s.x, s.y, s.button, True, t / 1000))
        if s.kind == DRAG:
            ticks = max(1, round(s.drag_ms / DRAG_TICK_MS))
            for i in range(1, ticks + 1):
                f = i / ticks
                events.append(("move", round(s.x + (s.x2 - s.x) * f),
                               round(s.y + (s.y2 - s.y) * f), (t + s.drag_ms * f) / 1000))
            t += s.drag_ms
            end = (s.x2, s.y2)
        else:
            t += s.hold_ms
            end = (s.x, s.y)
        events.append(("click", end[0], end[1], s.button, False, t / 1000))
        t += s.wait_ms
    if end is not None:
        # a last, motionless event: without it a loop would skip the final wait
        events.append(("move", end[0], end[1], t / 1000))
    return events


# ── events → steps ───────────────────────────────────────────────────────────

def _off_line(point, a, b):
    """Distance from point to the segment a-b."""
    (px, py), (ax, ay), (bx, by) = point, a, b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if not length2 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def steps_from_events(events):
    """(steps, lost): the clicks and drags in a macro, and what a step can't hold."""
    steps, lost = [], []

    def note(what):
        if what not in lost:
            lost.append(what)

    held = None          # (button, x, y, time, path) while a button is down
    released = 0.0       # time of the last release
    pointer = None       # last known position

    def finish(x, y, t):
        button, x0, y0, t0, path = held
        ms = clamp_ms(round((t - t0) * 1000))
        if math.hypot(x - x0, y - y0) > SAME_SPOT_PX:
            if any(_off_line(p, (x0, y0), (x, y)) > CURVE_PX for p in path):
                note("curved drag paths")
            steps.append(Step(DRAG, x0, y0, x, y, button, drag_ms=ms, wait_ms=0))
        else:
            steps.append(Step(CLICK, x0, y0, button=button, hold_ms=ms, wait_ms=0))

    for event in events:
        kind = event[0]
        if kind in ("key", "key_down", "key_up"):
            note("key presses")
        elif kind in ("rmove", "rclick"):
            note("game-style mouse movement")
        elif kind == "move":
            here = (int(event[1]), int(event[2]))
            if held:
                held[4].append(here)
            elif pointer is None or math.dist(pointer, here) > SAME_SPOT_PX:
                note("mouse movement between clicks")
            pointer = here
        elif kind == "click":
            _, x, y, button, pressed, t = event
            x, y = int(x), int(y)
            button = button if isinstance(button, str) else "left"
            if button not in BUTTONS:
                note("middle and extra buttons")
                continue
            if pressed:
                if held:
                    note("two buttons held at once")
                    continue
                if steps:
                    steps[-1].wait_ms = clamp_ms(round((t - released) * 1000))
                held = (button, x, y, t, [])
            elif held and button == held[0]:
                finish(x, y, t)
                held, released = None, t
            pointer = (x, y)

    if held:                                   # never released
        finish(held[1], held[2], held[3])
        held, released = None, held[3]
    if steps:
        steps[-1].wait_ms = clamp_ms(round((events[-1][-1] - released) * 1000))
    if len(steps) > MAX_STEPS:
        note(f"steps after the first {MAX_STEPS}")
        del steps[MAX_STEPS:]
    return steps, lost


# ── marker geometry ──────────────────────────────────────────────────────────

def badge_centre(x, y):
    return x + 17, y - 17


def drag_line(step):
    """(start, end) of a drag's arrow, from ring edge to ring edge, or None
    when the two rings nearly touch."""
    dx, dy = step.x2 - step.x, step.y2 - step.y
    length = math.hypot(dx, dy)
    a, b = RADIUS + RING // 2, END_RADIUS + RING // 2
    if length <= a + b + 4:
        return None
    ux, uy = dx / length, dy / length
    return ((round(step.x + ux * a), round(step.y + uy * a)),
            (round(step.x2 - ux * b), round(step.y2 - uy * b)))


def arrow_head(start, end):
    """The two back points of the arrow head at `end`."""
    length = math.dist(start, end) or 1.0
    ux, uy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
    bx, by = end[0] - ux * HEAD, end[1] - uy * HEAD
    side = HEAD * 0.6
    return ((round(bx - uy * side), round(by + ux * side)),
            (round(bx + uy * side), round(by - ux * side)))


def disc_rects(cx, cy, outer, inner=0):
    """Rectangles (x, y, w, h) of a disc, or of a ring if inner > 0."""
    rects, last = [], {}            # last: (x, w) → index of the row above
    for dy in range(-outer, outer + 1):
        xo = math.isqrt(outer * outer - dy * dy)
        if abs(dy) < inner:
            xi = math.isqrt(inner * inner - dy * dy)
            spans = ((cx - xo, xo - xi + 1), (cx + xi, xo - xi + 1))
        else:
            spans = ((cx - xo, 2 * xo + 1),)
        for x, w in spans:          # join rows that share a span: fewer rectangles
            i = last.get((x, w))
            if i is not None and rects[i][1] + rects[i][3] == cy + dy:
                rects[i] = (x, rects[i][1], w, rects[i][3] + 1)
            else:
                last[x, w] = len(rects)
                rects.append((x, cy + dy, w, 1))
    return rects


def line_rects(a, b, width, slack=2):
    """Rectangles covering a thick segment: a staircase along its longer axis
    whose steps stick out at most about `slack` pixels."""
    (x0, y0), (x1, y1) = a, b
    steep = abs(y1 - y0) > abs(x1 - x0)
    if steep:
        x0, y0, x1, y1 = y0, x0, y1, x1
    if x0 > x1:
        x0, y0, x1, y1 = x1, y1, x0, y0
    slope = (y1 - y0) / (x1 - x0) if x1 != x0 else 0.0
    half = width // 2
    reach = math.ceil(width / 2 * math.hypot(1, slope))     # half-height across the slope
    x, end = x0 - half, x1 + half                           # past the ends for round caps
    chunk = max(1, int(slack / abs(slope))) if slope else end - x + 1
    rects = []
    while x <= end:
        far = min(x + chunk - 1, end)
        ya, yb = (y0 + slope * (min(max(v, x0), x1) - x0) for v in (x, far))
        top = math.floor(min(ya, yb)) - reach
        rects.append((x, top, far - x + 1, math.ceil(max(ya, yb)) + reach - top))
        x = far + 1
    return [(y, x, h, w) for x, y, w, h in rects] if steep else rects


def step_rects(step):
    """Everything a step's markers cover: the window is cut to this shape."""
    def ring(x, y, r):
        return disc_rects(x, y, r + RING // 2 + EDGE, r - RING // 2 - EDGE)

    rects = ring(step.x, step.y, RADIUS)
    rects.append((step.x - 2 - EDGE, step.y - 2 - EDGE, 4 + 2 * EDGE, 4 + 2 * EDGE))
    rects += disc_rects(*badge_centre(step.x, step.y), BADGE + EDGE)
    if step.kind == DRAG:
        rects += ring(step.x2, step.y2, END_RADIUS)
        rects.append((step.x2 - 2 - EDGE, step.y2 - 2 - EDGE, 4 + 2 * EDGE, 4 + 2 * EDGE))
        line = drag_line(step)
        if line:
            for a, b in (line, (arrow_head(*line)[0], line[1]), (arrow_head(*line)[1], line[1])):
                rects += line_rects(a, b, LINE + 2 * EDGE)
    return rects


def hit(steps, x, y):
    """(index, part) under the point, or None. part: "start", "end" or "line".
    Later steps are drawn on top, so they are picked first."""
    order = range(len(steps) - 1, -1, -1)
    for i in order:
        s = steps[i]
        if s.kind == DRAG and math.dist((x, y), (s.x2, s.y2)) <= END_RADIUS + RING:
            return i, "end"
        if (math.dist((x, y), (s.x, s.y)) <= RADIUS + RING
                or math.dist((x, y), badge_centre(s.x, s.y)) <= BADGE + EDGE):
            return i, "start"
    for i in order:
        s = steps[i]
        if s.kind == DRAG and _off_line((x, y), (s.x, s.y), (s.x2, s.y2)) <= LINE + EDGE:
            return i, "line"
    return None
