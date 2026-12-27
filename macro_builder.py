# TaskLight · macro_builder.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
macro_builder.py — macros made by placing markers instead of recording them.

A step is a click (a spot, held for a moment), a drag (from one spot to
another, with the button held or not) or some typed text. Steps turn into the same events the recorder produces, so playback,
presets and hotkeys work unchanged, and those events turn back into steps.

Positions are screen pixels. Pure Python: no window, no input devices.
"""
import math
from dataclasses import dataclass

CLICK, DRAG, TYPE = "click", "drag", "type"
MAX_TEXT = 500
BUTTONS = ("left", "right")
MAX_STEPS = 200
MAX_MS = 600_000
DEFAULT_WAIT_MS = 500
DEFAULT_DRAG_MS = 500
DRAG_TICK_MS = 16      # a drag moves the pointer about 60 times a second
SAME_SPOT_PX = 8       # released this close to the press: a click, not a drag
CURVE_PX = 20          # a held path this far off the straight line was curved

# keys held down during a click or drag
MAX_KEYS = 6
KEY_LEAD_MS = 30       # keys go down this long before the button, up this long after
KEY_NAMES = frozenset(
    list("abcdefghijklmnopqrstuvwxyz0123456789") + [f"f{n}" for n in range(1, 13)]
    + "ctrl shift alt alt_gr cmd ctrl_l ctrl_r shift_l shift_r alt_l alt_r cmd_r "
      "space enter tab esc backspace delete up down left right home end "
      "page_up page_down caps_lock".split())
_KEY_ALIASES = {"control": "ctrl", "win": "cmd", "super": "cmd", "meta": "cmd",
                "return": "enter", "escape": "esc", "del": "delete", "altgr": "alt_gr",
                "pgup": "page_up", "pgdn": "page_down", "spacebar": "space"}


def parse_keys(text):
    """(keys, unknown) from what the user wrote, such as "Ctrl + Shift" or "w a"."""
    keys, unknown = [], []
    for word in str(text).lower().replace("+", " ").replace(",", " ").split():
        word = _KEY_ALIASES.get(word, word)
        if word not in KEY_NAMES:
            unknown.append(word)
        elif word not in keys:
            keys.append(word)
    return keys[:MAX_KEYS], unknown

# marker geometry, in pixels
RADIUS = 20            # ring around a click, or where a drag starts
END_RADIUS = 20        # ring where a drag ends
RING = 4               # ring thickness
TICK = 7               # the four marks sticking out of a ring
BADGE = 10             # radius of the disc with the step number, in the middle
LINE = 4               # drag line thickness
HEAD = 12              # arrow head length
EDGE = 2               # dark rim around everything, so it shows on any picture
SIZES = {"small": 0.75, "normal": 1.0, "large": 1.4}
MARKER_SIZES = {"tiny": 0.55, **SIZES}
# target: ring with ticks. crosshair: open cross on the exact spot, number beside
# it. dot: just the number.
STYLES = ("target", "crosshair", "dot")


def sizes(scale=1.0):
    """(radius, ring, tick, badge) of a marker at this scale."""
    return tuple(round(v * scale) for v in (RADIUS, RING, TICK, BADGE))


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
    hold: bool = True                  # drag only: False just moves the pointer
    text: str = ""                     # type only
    enter: bool = False                # type only: press Enter afterwards
    terminal: bool = False             # type only: it goes into a terminal
    keys: str = ""                     # click and drag: held meanwhile, "ctrl+shift"


# ── steps → events ───────────────────────────────────────────────────────────

def compile_events(steps):
    """The recorder's event list for these steps, timed in seconds from 0."""
    events, t = [], 0          # t in whole milliseconds, so nothing drifts
    end = None
    for s in steps:
        if s.kind == TYPE:                      # x, y only say where its marker is
            events.append(("type", s.text + "\n" * s.enter, s.x, s.y, s.terminal, t / 1000))
            t += s.wait_ms
            end = (s.x, s.y)
            continue
        keys = parse_keys(s.keys)[0]
        if keys:
            events += [("key_down", k, t / 1000) for k in keys]
            t += KEY_LEAD_MS
        move = "move"
        if s.kind == DRAG and not s.hold:       # no button: its own event kinds
            move = "glide"
            events.append(("glide_from", s.x, s.y, t / 1000))
        else:
            events.append(("click", s.x, s.y, s.button, True, t / 1000))
        if s.kind == DRAG:
            ticks = max(1, round(s.drag_ms / DRAG_TICK_MS))
            for i in range(1, ticks + 1):
                f = i / ticks
                events.append((move, round(s.x + (s.x2 - s.x) * f),
                               round(s.y + (s.y2 - s.y) * f), (t + s.drag_ms * f) / 1000))
            t += s.drag_ms
            end = (s.x2, s.y2)
        else:
            t += s.hold_ms
            end = (s.x, s.y)
        if move == "move":
            events.append(("click", end[0], end[1], s.button, False, t / 1000))
        if keys:
            t += KEY_LEAD_MS
            events += [("key_up", k, t / 1000) for k in reversed(keys)]
        t += s.wait_ms
    if end is not None:
        # a last event that does nothing: without it a loop would skip the final wait
        if steps[-1].kind == TYPE:
            events.append(("type", "", end[0], end[1], False, t / 1000))
        else:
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
    glide = None         # (step, start time) of a move without a button
    down = []            # keys held right now
    since = None         # when the first of them went down
    used = False         # some step has them

    def begin(t):
        """A step starts: close the wait before it. Returns the keys it holds."""
        nonlocal used
        fresh = bool(down) and not used
        if steps:
            steps[-1].wait_ms = clamp_ms(round(((since if fresh else t) - released) * 1000))
        used = used or bool(down)
        return "+".join(down)

    def finish(x, y, t):
        button, x0, y0, t0, path, keys = held
        ms = clamp_ms(round((t - t0) * 1000))
        if math.hypot(x - x0, y - y0) > SAME_SPOT_PX:
            if any(_off_line(p, (x0, y0), (x, y)) > CURVE_PX for p in path):
                note("curved drag paths")
            steps.append(Step(DRAG, x0, y0, x, y, button, drag_ms=ms, wait_ms=0, keys=keys))
        else:
            steps.append(Step(CLICK, x0, y0, button=button, hold_ms=ms, wait_ms=0,
                              keys=keys))

    for n, event in enumerate(events):
        kind = event[0]
        if kind == "type":
            _, text, x, y, terminal, t = event
            if not text and n == len(events) - 1:       # only marks the end
                continue
            if steps:
                steps[-1].wait_ms = clamp_ms(round((t - released) * 1000))
            steps.append(Step(TYPE, int(x), int(y), wait_ms=0, enter=text.endswith("\n"),
                              terminal=bool(terminal),
                              text=text.removesuffix("\n")[:MAX_TEXT]))
            released = t
        elif kind in ("key_down", "key_up"):
            name = str(event[1]).lower()
            name = _KEY_ALIASES.get(name, name)
            if name not in KEY_NAMES:
                note("key presses")
            elif kind == "key_down":
                if name not in down:            # a held key repeats itself
                    if not down:
                        since, used = event[2], False
                    elif used or held:
                        note("key presses")
                    down.append(name)
            elif name in down:
                if not used or held:            # pressed on its own, or let go mid-drag
                    note("key presses")
                down.remove(name)
                if not down and used:           # a lone press leaves the wait alone
                    released = event[2]
            else:
                note("key presses")
        elif kind == "key":
            note("key presses")
        elif kind in ("rmove", "rclick"):
            note("game-style mouse movement")
        elif kind == "glide_from":
            x, y, t = int(event[1]), int(event[2]), event[3]
            keys = begin(t)
            steps.append(Step(DRAG, x, y, x, y, drag_ms=0, wait_ms=0, hold=False, keys=keys))
            glide, released, pointer = (steps[-1], t), t, (x, y)
        elif kind == "glide" and glide:
            step, since = glide
            step.x2, step.y2 = pointer = int(event[1]), int(event[2])
            step.drag_ms = clamp_ms(round((event[3] - since) * 1000))
            released = event[3]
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
                held = (button, x, y, t, [], begin(t))
            elif held and button == held[0]:
                finish(x, y, t)
                held, released = None, t
            pointer = (x, y)

    if held:                                   # never released
        finish(held[1], held[2], held[3])
        held, released = None, held[3]
    if down and not used:
        note("key presses")
    if steps:
        steps[-1].wait_ms = clamp_ms(round((events[-1][-1] - released) * 1000))
    if len(steps) > MAX_STEPS:
        note(f"steps after the first {MAX_STEPS}")
        del steps[MAX_STEPS:]
    return steps, lost


# ── marker geometry ──────────────────────────────────────────────────────────

def move_step(steps, index, number):
    """Make steps[index] run as `number` (from 1); the others close up around it.
    Returns its new index."""
    to = max(0, min(len(steps) - 1, number - 1))
    steps.insert(to, steps.pop(index))
    return to


def free_spot(x, y, w, h, screen_w, screen_h, rects):
    """Top-left for a w by h window: the spot nearest (x, y), beside it first, that
    touches none of rects. With no such spot, beside the point."""
    def clamp(left, top):
        return max(0, min(screen_w - w, left)), max(0, min(screen_h - h - 60, top))

    def free(spot):
        left, top = spot
        return not any(a < left + w and a + c > left and b < top + h and b + d > top
                       for a, b, c, d in rects)

    beside = clamp(x + 60 if x + 60 + w < screen_w else x - 60 - w, y - h // 2)
    if free(beside):
        return beside
    spots = [clamp(left, top) for left in range(0, screen_w, 40)
             for top in range(0, screen_h, 40)]
    spots = [s for s in spots if free(s)]
    return min(spots, key=lambda s: math.dist((s[0] + w / 2, s[1] + h / 2), (x, y)),
               default=beside)


def macro_points(events):
    """Where on the screen a macro clicks or moves."""
    return [(e[1], e[2]) for e in events if e[0] in ("click", "move", "glide_from", "glide")]


def clear_spot(w, h, screen_w, screen_h, points, home, columns=()):
    """Top-left for a w by h window that no point is under or near: home if it can
    be, else the nearest spot in home's column, the screen edges or `columns`.
    None if there is none."""
    margin = 16

    def free(spot):
        left, top = spot
        return not any(left - margin <= x <= left + w + margin
                       and top - margin <= y <= top + h + margin for x, y in points)

    if free(home):
        return home
    xs = {home[0], 8, screen_w - w - 8, *columns}
    spots = [(x, y) for x in xs for y in range(8, max(9, screen_h - h - 7), 40)]
    return min((s for s in spots if free(s)), key=lambda s: math.dist(s, home), default=None)


def badge_centre(x, y):
    return x, y             # the number sits on the exact spot


def tick_rects(x, y, radius, tick=TICK):
    """(x, y, w, h) of the marks above, below, left and right of a ring."""
    out, size = radius + tick, tick
    return [(x - 2, y - out, 4, size), (x - 2, y + out - size, 4, size),
            (x - out, y - 2, size, 4), (x + out - size, y - 2, size, 4)]


def cross_rects(x, y, scale=1.0):
    """The four arms of a crosshair marker, open in the middle."""
    radius, ring, _, _ = sizes(scale)
    width = max(2, ring)
    gap, length, half = max(5, radius // 3), radius - max(5, radius // 3) + 1, width // 2
    return [(x - radius, y - half, length, width), (x + gap, y - half, length, width),
            (x - half, y - radius, width, length), (x - half, y + gap, width, length)]


def centre_dot(scale=1.0):
    return max(2, round(2.5 * scale))


def number_at(x, y, scale=1.0, style="target"):
    """(centre x, centre y, radius) of the disc holding the step number."""
    radius, _, _, badge = sizes(scale)
    if style != "crosshair":
        return x, y, badge
    out = round(radius * 0.8)
    return x + out, y + out, max(6, round(badge * 0.8))


def drag_line(step, scale=1.0, style="target"):
    """(start, end) of a drag's arrow, from ring edge to ring edge, or None
    when the two rings nearly touch."""
    dx, dy = step.x2 - step.x, step.y2 - step.y
    length = math.hypot(dx, dy)
    radius, _, tick, badge = sizes(scale)
    a = b = {"target": radius + tick, "crosshair": radius, "dot": badge + EDGE}[style]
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


def step_rects(step, scale=1.0, style="target"):
    """Everything a step's markers cover: the window is cut to this shape."""
    radius, ring, tick, badge = sizes(scale)

    def marker(x, y):
        bx, by, br = number_at(x, y, scale, style)
        if style == "dot":
            return disc_rects(bx, by, br + EDGE)
        if style == "crosshair":
            return ([(a - EDGE, b - EDGE, w + 2 * EDGE, h + 2 * EDGE)
                     for a, b, w, h in cross_rects(x, y, scale)]
                    + disc_rects(x, y, centre_dot(scale) + 1) + disc_rects(bx, by, br + EDGE))
        rects = disc_rects(x, y, radius + ring // 2 + EDGE, radius - ring // 2 - EDGE)
        rects += [(a - EDGE, b - EDGE, w + 2 * EDGE, h + 2 * EDGE)
                  for a, b, w, h in tick_rects(x, y, radius, tick)]
        return rects + disc_rects(x, y, badge + EDGE)

    rects = marker(step.x, step.y)
    if step.kind == DRAG:
        rects += marker(step.x2, step.y2)
        line = drag_line(step, scale, style)
        if line:
            for a, b in (line, (arrow_head(*line)[0], line[1]), (arrow_head(*line)[1], line[1])):
                rects += line_rects(a, b, LINE + 2 * EDGE)
    return rects


def hit(steps, x, y, scale=1.0, style="target"):
    """(index, part) under the point, or None. part: "start", "end" or "line".
    Later steps are drawn on top, so they are picked first."""
    radius, ring, _, badge = sizes(scale)
    reach = badge + EDGE if style == "dot" else radius + ring

    def on(px, py):
        if math.dist((x, y), (px, py)) <= reach:
            return True
        if style == "crosshair":
            bx, by, br = number_at(px, py, scale, style)
            return math.dist((x, y), (bx, by)) <= br + EDGE
        return False

    order = range(len(steps) - 1, -1, -1)
    for i in order:
        s = steps[i]
        if s.kind == DRAG and on(s.x2, s.y2):
            return i, "end"
        if on(s.x, s.y) or (style == "target"
                            and math.dist((x, y), badge_centre(s.x, s.y)) <= badge + EDGE):
            return i, "start"
    for i in order:
        s = steps[i]
        if s.kind == DRAG and _off_line((x, y), (s.x, s.y), (s.x2, s.y2)) <= LINE + EDGE:
            return i, "line"
    return None
