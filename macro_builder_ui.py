# TaskLight · macro_builder_ui.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
macro_builder_ui.py — the on-screen markers and the small panel that goes with them.

Two windows:
  overlay – covers the screen but is cut to the markers' exact shape, so the
            rest of the screen stays visible and clickable
  toolbar – a small floating strip of icon buttons at the edge of the screen
  popups  – ordinary always-on-top windows (so they can be typed in) to edit
            a step, change settings or save

While a macro plays, the markers let clicks through (or hide), so the macro's
clicks reach whatever is underneath them.

  Linux   – override-redirect X11 window (XWayland on a Wayland desktop) with
            the XShape extension
  Windows – a colour-keyed Tk window

Call everything from the UI thread.
"""
import array
import dataclasses
import itertools
import logging
import math
import platform
import tkinter as tk

import macro_builder as mb

log = logging.getLogger("tasklight.builder")

COLORS = {mb.TYPE: "#b56cff", mb.CLICK: "#3d8bff", mb.DRAG: "#ff9f30"}
SELECTED = "#35d07f"
UNDER = "#101010"
KEY = "#010203"          # Windows: this colour is fully transparent
SETTLE_S = 0.15          # time for click-through to reach the compositor
POLL_MS = 100
MIN_DRAG_MS = 50
UNITS = {"ms": 1, "seconds": 1000, "minutes": 60000}
ICON = 40                # toolbar button size, pixels
BAR_BG, BAR_HOVER, BAR_FG = "#232d42", "#34415e", "#ffffff"


def _show_ms(ms, unit):
    value = ms / UNITS[unit]
    return str(int(value)) if value == int(value) else f"{value:.6f}".rstrip("0")


def _read_ms(text, unit, default):
    try:
        return mb.clamp_ms(float(text) * UNITS[unit], default)
    except (TypeError, ValueError):
        return default


def _icon(c, name, color):
    """Draw a toolbar icon. Drawn rather than typed, so no font is needed."""
    c.delete("all")
    line = dict(fill=color, width=3, capstyle="round", joinstyle="round")
    if name == "run":
        c.create_polygon(14, 10, 31, 20, 14, 30, fill="#3d8bff", outline="#3d8bff")
    elif name == "pause":
        c.create_rectangle(13, 12, 18, 28, fill=color, width=0)
        c.create_rectangle(23, 12, 28, 28, fill=color, width=0)
    elif name == "stop":
        c.create_rectangle(13, 13, 27, 27, fill="#ff5a5a", width=0)
    elif name == "click":
        c.create_line(20, 11, 20, 29, **line)
        c.create_line(11, 20, 29, 20, **line)
    elif name == "drag":
        c.create_oval(8, 15, 18, 25, outline=color, width=3)
        c.create_line(18, 20, 32, 20, **line)
        c.create_line(26, 14, 32, 20, 26, 26, **line)
    elif name == "type":             # a capital T
        c.create_line(11, 14, 11, 11, 29, 11, 29, 14, **line)
        c.create_line(20, 11, 20, 29, **line)
        c.create_line(16, 29, 24, 29, **line)
    elif name == "remove":
        c.create_line(11, 20, 29, 20, **line)
    elif name == "save":
        c.create_line(11, 11, 25, 11, 29, 15, 29, 29, 11, 29, 11, 11, **line)
        c.create_oval(16, 19, 24, 27, outline=color, width=2)
        c.create_line(15, 12, 24, 12, **line)
    elif name == "load":
        c.create_line(9, 28, 9, 12, 17, 12, 20, 15, 31, 15, 31, 28, 9, 28, **line)
    elif name in ("eye", "eye_off"):
        c.create_line(8, 20, 14, 14, 20, 12, 26, 14, 32, 20, 26, 26, 20, 28, 14, 26, 8, 20,
                      smooth=True, **line)
        c.create_oval(16, 16, 24, 24, outline=color, width=3)
        if name == "eye_off":
            c.create_line(10, 30, 30, 10, **line)
    elif name == "settings":
        for dx, dy in ((0, -12), (8, -8), (12, 0), (8, 8), (0, 12), (-8, 8), (-12, 0), (-8, -8)):
            c.create_line(20 + dx * .6, 20 + dy * .6, 20 + dx, 20 + dy, **line)
        c.create_oval(13, 13, 27, 27, outline=color, width=3)
        c.create_oval(18, 18, 22, 22, outline=color, width=2)
    elif name == "close":
        c.create_line(13, 13, 27, 27, **line)
        c.create_line(27, 13, 13, 27, **line)


class _X11Window:
    """Cuts a Tk override-redirect window to shape with XShape."""

    def __init__(self, top):
        from Xlib import X, display
        from Xlib.ext import shape
        from Xlib.protocol import rq

        class Rectangles(rq.Request):
            # XShapeRectangles with the list already packed: python-xlib packs
            # one rectangle at a time, which made dragging a marker stutter
            _request = rq.Struct(
                rq.Card8("opcode"), rq.Opcode(1), rq.RequestLength(),
                rq.Card8("operation"), rq.Card8("destination_kind"),
                rq.Card8("ordering"), rq.Pad(1), rq.Window("destination_window"),
                rq.Int16("x_offset"), rq.Int16("y_offset"),
                rq.Binary("rectangles", pad=0))

        self._X, self._shape, self._request = X, shape, Rectangles
        self._d = display.Display()
        if not self._d.has_extension("SHAPE"):
            self._d.close()
            raise RuntimeError("the X server has no SHAPE extension")
        self._d.set_error_handler(lambda err, *_: log.warning("X error: %s", err))
        top.update_idletasks()
        top.winfo_pointerxy()            # a round trip: the server now knows the window
        inner = self._d.create_resource_object("window", top.winfo_id())
        parent = inner.query_tree().parent     # Tk wraps every top-level window
        self.window = parent if parent.id != self._d.screen().root.id else inner

    def cut(self, rects):
        operation = self._shape.SO.Set
        for i in range(0, max(1, len(rects)), 4000):      # X limits one request's size
            data = array.array("h", itertools.chain.from_iterable(rects[i:i + 4000]))
            server = self.window.display
            self._request(display=server, opcode=server.get_extension_major(self._shape.extname),
                          destination_window=self.window, operation=operation,
                          destination_kind=self._shape.SK.Bounding, ordering=self._X.Unsorted,
                          x_offset=0, y_offset=0, rectangles=data.tobytes())
            operation = self._shape.SO.Union
        self._d.flush()

    def click_through(self, on):
        if on:      # an empty input shape: everything passes to what is below
            self.window.shape_rectangles(self._shape.SO.Set, self._shape.SK.Input,
                                         self._X.Unsorted, 0, 0, [])
        else:
            self.window.shape_mask(self._shape.SO.Set, self._shape.SK.Input,
                                   0, 0, self._X.NONE)
        self._d.sync()

    def close(self):
        self._d.close()


class _WindowsWindow:
    """The key colour is transparent and click-through, so there is nothing to cut."""

    def __init__(self, top):
        import ctypes
        self._top = top
        self._user32 = ctypes.windll.user32
        top.attributes("-transparentcolor", KEY)

    def cut(self, rects):
        pass

    def click_through(self, on):
        self._top.update_idletasks()
        hwnd = self._user32.GetParent(self._top.winfo_id())     # Tk's wrapper window
        style = self._user32.GetWindowLongW(hwnd, -20)
        style |= 0x00000080 | 0x08000000       # no taskbar entry, never takes focus
        style = style | 0x20 if on else style & ~0x20            # WS_EX_TRANSPARENT
        self._user32.SetWindowLongW(hwnd, -20, style)

    def close(self):
        pass


def _marker(canvas, x, y, scale, color, number, style="target"):
    radius, ring, tick, badge = mb.sizes(scale)
    if style == "target":
        box = (x - radius, y - radius, x + radius, y + radius)
        canvas.create_oval(*box, width=ring + 2 * mb.EDGE, outline=UNDER)
        for a, b, w, h in mb.tick_rects(x, y, radius, tick):
            canvas.create_rectangle(a - mb.EDGE, b - mb.EDGE, a + w + mb.EDGE, b + h + mb.EDGE,
                                    fill=UNDER, width=0)
            canvas.create_rectangle(a, b, a + w, b + h, fill=color, width=0)
        canvas.create_oval(*box, width=ring, outline=color)
    elif style == "crosshair":
        for a, b, w, h in mb.cross_rects(x, y, scale):
            canvas.create_rectangle(a - mb.EDGE, b - mb.EDGE, a + w + mb.EDGE, b + h + mb.EDGE,
                                    fill=UNDER, width=0)
            canvas.create_rectangle(a, b, a + w, b + h, fill=color, width=0)
        for r, fill in ((mb.centre_dot(scale) + 1, UNDER), (mb.centre_dot(scale), color)):
            canvas.create_oval(x - r, y - r, x + r + 1, y + r + 1, fill=fill, width=0)
    x, y, badge = mb.number_at(x, y, scale, style)
    for r, fill in ((badge + mb.EDGE, color), (badge, UNDER)):
        canvas.create_oval(x - r, y - r, x + r, y + r, fill=fill, width=0)
    canvas.create_text(x, y, text=str(number), fill="white", font=("Helvetica", max(6 if scale < 0.7 else 7, round(9 * scale)), "bold"))


KEYS_HINT = "Such as shift, ctrl+shift or w+a. Empty for none."

_banner = None


def show_banner(root, text, events=(), ms=3500):
    """A short note near the top of the screen that goes away by itself, placed
    where the macro won't click into it."""
    global _banner
    if _banner is not None:
        try:
            _banner.destroy()
        except tk.TclError:
            pass
    _banner = t = tk.Toplevel(root)
    t.withdraw()
    t.overrideredirect(True)
    t.attributes("-topmost", True)
    tk.Label(t, text=text, bg=BAR_BG, fg=BAR_FG, font=("Helvetica", 12, "bold"),
             padx=18, pady=10).pack()
    t.update_idletasks()
    w, h = t.winfo_reqwidth(), t.winfo_reqheight()
    sw, sh = t.winfo_screenwidth(), t.winfo_screenheight()
    middle = (sw - w) // 2
    spot = mb.clear_spot(w, h, sw, sh, mb.macro_points(events), (middle, 40), (middle,))
    if spot is None:
        t.destroy()
        _banner = None
        return None
    t.geometry(f"+{spot[0]}+{spot[1]}")
    t.deiconify()
    t.after(ms, t.destroy)
    return t


class Overlay:
    """The markers. `origin` is only moved off-screen by the tests."""

    def __init__(self, root, origin=(0, 0), system=None):
        system = system or platform.system()
        if system not in ("Linux", "Windows"):
            raise RuntimeError("only available on Linux and Windows")
        self.width = root.winfo_screenwidth()
        # one pixel short: GNOME treats a screen-sized window of this kind as fullscreen
        self.height = root.winfo_screenheight() - 1
        self.top = top = tk.Toplevel(root)
        try:
            top.withdraw()
            top.overrideredirect(True)
            top.attributes("-topmost", True)
            top.geometry(f"{self.width}x{self.height}+{origin[0]}+{origin[1]}")
            self.canvas = tk.Canvas(top, bg=KEY if system == "Windows" else UNDER,
                                    highlightthickness=0, bd=0, cursor="fleur")
            self.canvas.pack(fill="both", expand=True)
            self.window = (_X11Window if system == "Linux" else _WindowsWindow)(top)
            self.window.cut([])          # shaped before it is ever visible
            top.deiconify()
            self.window.click_through(False)
        except Exception:
            top.destroy()
            raise
        self._cache = {}
        self._wanted, self._count = True, 0      # shown only when there is a marker
        top.withdraw()

    def draw(self, steps, selected, scale=1.0, style="target"):
        canvas = self.canvas
        canvas.delete("all")
        rects, cache = [], {}
        for i, s in enumerate(steps):
            color = SELECTED if i == selected else COLORS[s.kind]
            line = mb.drag_line(s, scale, style) if s.kind == mb.DRAG else None
            if line:
                head = mb.arrow_head(*line)
                for width, fill in ((mb.LINE + 2 * mb.EDGE, UNDER), (mb.LINE, color)):
                    canvas.create_line(*line[0], *line[1], width=width, fill=fill,
                                       capstyle="round")
                    canvas.create_line(*head[0], *line[1], *head[1], width=width,
                                       fill=fill, capstyle="round", joinstyle="round")
            if s.kind == mb.DRAG:
                _marker(canvas, s.x2, s.y2, scale, color, i + 1, style)
            _marker(canvas, s.x, s.y, scale, color, i + 1, style)
            key = (s.kind, s.x, s.y, s.x2, s.y2, scale, style)
            cache[key] = self._cache.get(key) or mb.step_rects(s, scale, style)
            rects += cache[key]
        self._cache = cache
        removed, self._count = len(steps) < self._count, len(steps)
        self.window.cut(rects)
        # A compositor can keep showing what a shape no longer covers (GNOME left
        # removed markers behind). Unmapping the window always clears it.
        if removed:
            self.top.withdraw()
        self._map()

    def _map(self):
        if not (self._wanted and self._count):
            self.top.withdraw()
        elif self.top.state() == "withdrawn":
            self.top.deiconify()
            self.raise_()

    def show(self):
        self._wanted = True
        self.window.click_through(False)
        self._map()

    def hide(self):
        self._wanted = False
        self.top.withdraw()

    def raise_(self):
        self.top.attributes("-topmost", True)
        self.top.lift()

    def close(self):
        try:
            self.window.close()
        finally:
            self.top.destroy()


class Builder:
    """Edits the current macro as markers. Every change is applied to the macro
    at once, so Play, the hotkeys and the preset buttons use what is on screen.

    get_macro() -> (events, start_pos) and set_macro(events, start_pos) reach the
    app's current macro; activity() returns "recording", "playing" or None.
    stop() ends playback; save(name, events) stores a preset.
    """

    def __init__(self, root, colors, get_macro, set_macro, activity, run, stop_key,
                 speed_var, loop_var, infinite_var, hide_var, origin=(0, 0),
                 stop=None, save=None, prefs=None, saved=None, load=None,
                 pause=None, paused=None):
        self.root, self._c = root, colors
        self._get, self._set = get_macro, set_macro
        self._activity, self._run, self._stop_key = activity, run, stop_key
        self._speed, self._loop, self._infinite = speed_var, loop_var, infinite_var
        self._hide_var, self._origin = hide_var, origin
        self._stop, self._save, self._prefs = stop, save, prefs
        self._saved, self._load_saved = saved, load
        self._pause, self._paused = pause, paused
        self._sizes = {k: self._pref(k) for k in ("builder_marker_size", "builder_bar_size",
                                                  "builder_marker_style")}
        self.overlay = self.panel = None
        self.popup = self._popup_kind = self._tip = self._snapshot = None
        self._peek = False
        self._menu = self._home = None
        self.steps, self.selected = [], None
        self._grab = self._after = self._mode = self._pending = None
        self._tucked = self._filling = False

    def _pref(self, key):
        value = self._prefs.get(key) if self._prefs else None
        if key == "builder_marker_style":
            return value if value in mb.STYLES else mb.STYLES[0]
        choices = mb.MARKER_SIZES if key == "builder_marker_size" else mb.SIZES
        return value if value in choices else "normal"

    def set_size(self, key, value):
        self._sizes[key] = value
        if self._prefs:
            self._prefs.set(key, value)
        if key.startswith("builder_marker_"):
            self._redraw()
        else:
            self._size_toolbar()

    @property
    def _scale(self):
        return mb.MARKER_SIZES[self._sizes["builder_marker_size"]]

    @property
    def _style(self):
        return self._sizes["builder_marker_style"]

    @property
    def is_open(self):
        return self.overlay is not None

    # ── open / close ─────────────────────────────────────────────────────────
    def open(self):
        """Returns "" when open, else why it could not."""
        if self.is_open:
            self.panel.deiconify()
            self.panel.lift()
            return ""
        try:
            self.overlay = Overlay(self.root, self._origin)
        except Exception as ex:
            log.warning("builder unavailable: %s", ex)
            return str(ex)
        canvas = self.overlay.canvas
        canvas.bind("<ButtonPress-1>", self._press)
        canvas.bind("<B1-Motion>", self._motion)
        canvas.bind("<ButtonRelease-1>", self._release)
        self._make_panel()
        self._tuck_away()
        self._mode, self._peek = None, False
        self._load()
        self._tick()
        log.info("builder opened: %d steps", len(self.steps))
        return ""

    def close(self, keep=True):
        """keep=False puts back the macro as it was when the builder loaded it."""
        if not self.is_open:
            return
        for job in (self._after, self._pending):
            if job:
                self.root.after_cancel(job)
        self._after = self._pending = None
        if not keep and self._changed and self._get()[0] is self._source:
            self._set(*self._original)
        self._close_popup()
        self._close_menu()
        self._hide_tip()
        self._home = None
        overlay, self.overlay = self.overlay, None
        try:
            overlay.close()
            self.panel.destroy()
        except tk.TclError:
            pass                      # the app is quitting
        self.panel = None
        self._grab = None
        if self._tucked:
            self.root.deiconify()
            self.root.lift()
        log.info("builder closed (%s)", "kept" if keep else "cancelled")

    def _tuck_away(self):
        """Get the main window out of the way of the app being clicked."""
        self._tucked = self.root.state() in ("normal", "zoomed")
        if self._tucked:
            try:
                self.root.iconify()
            except tk.TclError:       # a frameless window can't be minimised
                self.root.withdraw()

    # ── following the app ────────────────────────────────────────────────────
    def before_play(self):
        """Call before playback starts. Returns how long to wait before the
        first click, so it can't land on a marker."""
        if not self.is_open:
            return 0.0
        self._enter("playing")
        return SETTLE_S

    def _enter(self, mode):
        if mode == self._mode:
            return
        self._mode = mode
        self._grab = None
        self.buttons["pause"].pack_forget()
        if self._home:              # back from where playback moved it
            self.panel.geometry(f"+{self._home[0]}+{self._home[1]}")
            self._home = None
        if mode is None:
            if not self._peek:
                self.overlay.show()
            self._set_icon("run", "run")
            self.panel.deiconify()
            return
        self._close_popup()
        self._close_menu()
        self._hide_tip()
        if mode == "playing" and not self._peek and not self._hide_var.get():
            self.overlay.window.click_through(True)
        else:
            self.overlay.hide()
        # the toolbar stays as a Stop button, moved aside if the macro clicks there
        if mode == "playing" and self._pause:
            self.buttons["pause"].pack(padx=2, pady=1, after=self.buttons["run"])
            self._set_icon("pause", "pause")
            self.panel.update_idletasks()
        if mode == "playing" and self._stop and self._move_clear():
            self._set_icon("run", "stop")
        else:
            self.panel.withdraw()

    def _move_clear(self):
        """Put the toolbar where the macro won't click, so its Stop button can
        stay. False if there is no such place."""
        p = self.panel
        self._home = (p.winfo_x(), p.winfo_y())
        spot = mb.clear_spot(p.winfo_reqwidth(), p.winfo_reqheight(), p.winfo_screenwidth(),
                             p.winfo_screenheight(), mb.macro_points(self._get()[0]), self._home)
        if spot is None:
            return False
        p.geometry(f"+{spot[0]}+{spot[1]}")
        p.lift()
        return True

    def _tick(self, count=0):
        if not self.is_open:
            return
        try:
            self._enter(self._activity())
            if self._mode == "playing" and self._paused:
                icon = "run" if self._paused() else "pause"
                if self._icons["pause"] != icon:
                    self._set_icon("pause", icon)
            if self._mode is None:
                self._follow()
                if count % 10 == 0 and not self._grab:
                    if not self._peek and not self.popup:
                        self.overlay.raise_()
                    self.panel.lift()
        except Exception:
            log.exception("builder stopped")
            self.close()
            return
        self._after = self.root.after(POLL_MS, self._tick, count + 1)

    def _follow(self):
        """Reload if the macro was replaced (preset loaded, new recording)."""
        if self._get()[0] is not self._source:
            self._load()

    def _load(self):
        events, start = self._get()
        self._source, self._original = events, (events, start)
        self.steps, self._lost = mb.steps_from_events(events)
        self.selected, self._grab, self._changed = None, None, False
        self._redraw()
        self._fill()
        if self._lost:
            self._say(self._lost_note())

    def _commit(self):
        """Make the markers the current macro."""
        self._source = mb.compile_events(self.steps)
        self._changed = True
        self._set(self._source, None)

    def _redraw(self):
        self.overlay.draw(self.steps, self.selected, self._scale, self._style)

    # ── editing ──────────────────────────────────────────────────────────────
    def _clamp(self, x, y):
        return (max(0, min(self.overlay.width - 1, int(x))),
                max(0, min(self.overlay.height - 1, int(y))))

    def add(self, kind):
        self._follow()
        n = len(self.steps)
        if n >= mb.MAX_STEPS:
            self._say(f"{mb.MAX_STEPS} steps is the most.")
            return
        # a fresh spot near the middle, so markers don't pile up
        w, h = self.overlay.width, self.overlay.height
        x, y = self._clamp(w * 0.3 + 90 * (n % 6), h * 0.35 + 90 * (n // 6 % 4))
        step = mb.Step(kind, x, y)
        if kind == mb.DRAG:
            step.x2, step.y2 = self._clamp(x + 220, y)
        self._set_peek(False)
        self.steps.append(step)
        self.selected = n
        self._commit()
        self._redraw()
        self._fill()
        if kind == mb.TYPE:
            self.edit()                  # it is nothing until it has text

    def remove(self, index=None):
        """Remove that step; by default the selected one, else the last."""
        self._close_menu()
        self._follow()
        if not self.steps:
            return
        if index is None:
            index = len(self.steps) - 1 if self.selected is None else self.selected
        del self.steps[index]
        self.selected = None
        self._commit()
        self._redraw()
        self._fill()

    def clear(self):
        self._follow()
        if not self.steps:
            return
        self.steps, self.selected = [], None
        self._commit()
        self._redraw()
        self._fill()

    def select(self, i):
        self.selected = i
        self._redraw()
        self._fill()

    def _press(self, event):
        self._follow()
        found = mb.hit(self.steps, event.x, event.y, self._scale, self._style)
        if not found:
            return
        i, part = found
        self.select(i)
        self._pressed_at = (event.x, event.y)
        if part != "line":
            s = self.steps[i]
            x, y = (s.x2, s.y2) if part == "end" else (s.x, s.y)
            # keep the offset, so the marker doesn't jump to the pointer
            self._grab = [i, part, x - event.x, y - event.y, False]
        else:
            self._grab = [i, part, 0, 0, False]

    def _motion(self, event):
        if not self._grab:
            return
        i, part, dx, dy, moved = self._grab
        # a click that wobbles a few pixels is still a tap, which opens the editor
        if part == "line" or (not moved and math.dist(
                self._pressed_at, (event.x, event.y)) <= mb.SAME_SPOT_PX):
            return
        s = self.steps[i]
        spot = self._clamp(event.x + dx, event.y + dy)
        if spot == ((s.x2, s.y2) if part == "end" else (s.x, s.y)):
            return
        if part == "end":
            s.x2, s.y2 = spot
        else:
            s.x, s.y = spot
        self._grab[4] = True
        # redraw once the queued movements are handled, so it can't fall behind
        if not self._pending:
            self._pending = self.root.after_idle(self._redraw_pending)

    def _redraw_pending(self):
        self._pending = None
        if self.is_open:
            self._redraw()

    def _release(self, _event):
        if self._grab:
            if self._grab[4]:
                self._commit()
                self._fill()
            else:
                self.edit()              # a tap, not a drag
        self._grab = None

    def _edited(self, *_):
        if self._filling or self.selected is None or self.selected >= len(self.steps):
            return
        s = self.steps[self.selected]
        unit = self._unit.get()
        s.button = self._button.get()
        s.hold = self._hold.get()
        if s.kind == mb.TYPE:
            s.text = self._text.get()[:mb.MAX_TEXT]
            s.enter = self._send_enter.get()
            s.terminal = self._terminal.get()
        else:
            keys, unknown = mb.parse_keys(self._keys.get())
            s.keys = "+".join(keys)
            if self._keys_note is not None and self._keys_note.winfo_exists():
                self._keys_note.config(
                    text=f"Not a key: {', '.join(unknown)}" if unknown else KEYS_HINT,
                    fg=self._c("orange") if unknown else self._c("fg2"))
        # only what was typed is changed: showing a value in minutes rounds it
        typed, shown = (self._time.get(), self._wait.get()), self._shown
        if typed[0] != shown[0]:
            if s.kind == mb.DRAG:
                s.drag_ms = max(MIN_DRAG_MS, _read_ms(typed[0], unit, s.drag_ms))
            else:
                s.hold_ms = _read_ms(typed[0], unit, s.hold_ms)
        if typed[1] != shown[1]:
            s.wait_ms = _read_ms(typed[1], unit, s.wait_ms)
        self._commit()

    # ── showing the selected step ────────────────────────────────────────────
    def _fill(self):
        """Put the selected step's values where the edit popup shows them."""
        self._filling = True
        if self.selected is None or self.selected >= len(self.steps):
            self._time.set("")
            self._wait.set("")
            self._shown = ("", "")
            if self._popup_kind == "edit":
                self._close_popup()
        else:
            s = self.steps[self.selected]
            unit = self._unit.get()
            self._button.set(s.button)
            self._hold.set(s.hold)
            self._text.set(s.text)
            self._send_enter.set(s.enter)
            self._terminal.set(s.terminal)
            self._keys.set(s.keys)
            self._time.set(_show_ms(s.drag_ms if s.kind == mb.DRAG else s.hold_ms, unit))
            self._wait.set(_show_ms(s.wait_ms, unit))
            self._shown = (self._time.get(), self._wait.get())
        self._filling = False

    def _lost_note(self):
        lost = ", ".join(self._lost)
        return (f"Dropped: {lost}. Undo in settings brings them back." if self._changed
                else f"This macro also has {lost}. Changing a step drops them.")

    # ── toolbar ──────────────────────────────────────────────────────────────
    def _make_panel(self):
        self._button = tk.StringVar(self.root, value="left")
        self._hold = tk.BooleanVar(self.root, value=True)
        self._time = tk.StringVar(self.root)
        self._wait = tk.StringVar(self.root)
        self._unit = tk.StringVar(self.root, value="ms")
        self._text = tk.StringVar(self.root)
        self._send_enter = tk.BooleanVar(self.root)
        self._terminal = tk.BooleanVar(self.root)
        self._shown = ("", "")
        self._keys = tk.StringVar(self.root)
        self._keys_note = None
        self._keys.trace_add("write", self._edited)
        self._time.trace_add("write", self._edited)
        self._wait.trace_add("write", self._edited)
        self._text.trace_add("write", self._edited)

        self.panel = p = tk.Toplevel(self.root)
        p.withdraw()                    # shown once placed, or it stays at the corner
        p.overrideredirect(True)
        p.attributes("-topmost", True)
        p.configure(bg=BAR_BG, highlightthickness=1, highlightbackground=BAR_HOVER)
        self._icons = {}
        grip = self._grip = tk.Canvas(p, width=ICON, height=16, bg=BAR_BG,
                                      highlightthickness=0, cursor="fleur")
        grip.pack()
        grip.bind("<ButtonPress-1>", lambda e: setattr(
            self, "_bar_grab", (e.x_root - p.winfo_x(), e.y_root - p.winfo_y())))
        grip.bind("<B1-Motion>", lambda e: p.geometry(
            f"+{e.x_root - self._bar_grab[0]}+{e.y_root - self._bar_grab[1]}"))

        self.buttons = {}
        for name, command, tip in (
                ("run", self._run_clicked, "Run / stop"), (None, None, None),
                ("click", lambda: self.add(mb.CLICK), "Add a click"),
                ("drag", lambda: self.add(mb.DRAG), "Add a drag (swipe)"),
                ("type", lambda: self.add(mb.TYPE), "Type text on the keyboard"),
                ("remove", self.remove, "Remove selected or last. Right-click for more"),
                (None, None, None),
                ("save", self.open_save, "Save as a preset"),
                ("load", self.open_load, "Load a saved macro"),
                ("eye", lambda: self._set_peek(not self._peek), "Hide / show the markers"),
                ("settings", self.open_settings, "Speed, loops and more"),
                ("close", self._close_clicked, "Close (stops a running macro first)")):
            if name is None:
                tk.Frame(p, bg=BAR_HOVER, height=1, width=ICON - 10).pack(pady=3)
                continue
            b = tk.Canvas(p, width=ICON, height=ICON, bg=BAR_BG, highlightthickness=0,
                          cursor="hand2")
            b.pack(padx=2, pady=1)
            b.bind("<ButtonRelease-1>", lambda _e, c=command: c())
            b.bind("<Enter>", lambda e, t=tip: (e.widget.config(bg=BAR_HOVER), self._say(t, e.widget)))
            b.bind("<Leave>", lambda e: (e.widget.config(bg=BAR_BG), self._hide_tip()))
            if name == "remove":
                b.bind("<ButtonRelease-3>", lambda _e: self.open_remove_menu())
            self.buttons[name] = b
            self._icons[name] = name
        # shown under Run only while a macro plays
        b = tk.Canvas(p, width=ICON, height=ICON, bg=BAR_BG, highlightthickness=0, cursor="hand2")
        b.bind("<ButtonRelease-1>", lambda _e: self._pause and self._pause())
        b.bind("<Enter>", lambda e: (e.widget.config(bg=BAR_HOVER),
                                     self._say("Pause / resume", e.widget)))
        b.bind("<Leave>", lambda e: (e.widget.config(bg=BAR_BG), self._hide_tip()))
        self.buttons["pause"], self._icons["pause"] = b, "pause"
        self._size_toolbar(place=False)
        p.update_idletasks()
        p.geometry(f"+{max(0, p.winfo_screenwidth() - p.winfo_reqwidth() - 8)}"
                   f"+{max(0, (p.winfo_screenheight() - p.winfo_reqheight()) // 3)}")
        if self._origin == (0, 0):      # tests never show a window
            p.deiconify()

    def _set_icon(self, button, icon):
        self._icons[button] = icon
        k = mb.SIZES[self._sizes["builder_bar_size"]]
        canvas = self.buttons[button]
        _icon(canvas, icon, BAR_FG)
        canvas.scale("all", 0, 0, k, k)

    def _size_toolbar(self, place=True):
        k = mb.SIZES[self._sizes["builder_bar_size"]]
        side = round(ICON * k)
        self._grip.config(width=side)
        self._grip.delete("all")
        for gx in (-7, 0, 7):
            x = side / 2 + gx
            self._grip.create_oval(x - 2, 6, x + 2, 10, fill="#8a96b0", width=0)
        for name, canvas in self.buttons.items():
            canvas.config(width=side, height=side)
            self._set_icon(name, self._icons[name])
        if place:               # a bigger bar must not run off the screen
            p = self.panel
            p.update_idletasks()
            x = min(p.winfo_x(), p.winfo_screenwidth() - p.winfo_reqwidth() - 8)
            y = min(p.winfo_y(), p.winfo_screenheight() - p.winfo_reqheight() - 8)
            p.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _set_peek(self, hidden):
        if hidden == self._peek:
            return
        self._peek = hidden
        self._set_icon("eye", "eye_off" if hidden else "eye")
        if hidden:
            self._close_popup()
            self.overlay.hide()
        else:
            self.overlay.show()
            self.panel.lift()

    def _say(self, text, beside=None):
        """A short note next to the toolbar."""
        self._hide_tip()
        if self.panel is None or not self.panel.winfo_viewable():
            return
        beside = beside or self.panel
        self._tip = t = tk.Toplevel(self.root)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        tk.Label(t, text=text, bg=BAR_BG, fg=BAR_FG, font=("Helvetica", 9), padx=8, pady=4,
                 wraplength=260, justify="left").pack()
        t.update_idletasks()
        x = self.panel.winfo_rootx() - t.winfo_reqwidth() - 6
        if x < 0:
            x = self.panel.winfo_rootx() + self.panel.winfo_width() + 6
        t.geometry(f"+{x}+{beside.winfo_rooty() + 6}")
        t.after(4000, lambda: self._tip is t and self._hide_tip())

    def _hide_tip(self):
        tip, self._tip = self._tip, None
        if tip is not None:
            try:
                tip.destroy()
            except tk.TclError:
                pass

    def _close_clicked(self):
        """While playing, the cross means stop; the builder stays open."""
        if self._activity() == "playing" and self._stop:
            self._stop()
        else:
            self.close()

    def _run_clicked(self):
        if self._activity() == "playing":
            if self._stop:
                self._stop()
            return
        self._follow()
        if not self._source:
            self._say("Add a click or a drag first.")
            return
        if not self._stop_key() and not self._stop:
            self._say("Set a Stop key in Keybinds before running.")
            return
        self._run()

    def _close_menu(self):
        menu, self._menu = self._menu, None
        if menu is not None:
            try:
                menu.destroy()
            except tk.TclError:
                pass

    def open_remove_menu(self):
        """Choices beside the minus button. A small window of our own: a Tk menu
        needs a grab, which is unreliable over other apps."""
        self._close_menu()
        self._follow()
        if not self.steps or self._mode:
            return
        self._hide_tip()
        self._menu = m = tk.Toplevel(self.root)
        m.withdraw()
        m.overrideredirect(True)
        m.attributes("-topmost", True)
        m.configure(bg=BAR_BG, highlightthickness=1, highlightbackground=BAR_HOVER)
        self.menu_buttons = {}
        for text, command in (("Remove first", lambda: self.remove(0)),
                              ("Remove last", lambda: self.remove(len(self.steps) - 1)),
                              ("Remove all", lambda: (self._close_menu(), self.clear())),
                              ("Cancel", self._close_menu)):
            b = tk.Button(m, text=text, command=command, bg=BAR_BG, fg=BAR_FG,
                          activebackground=BAR_HOVER, activeforeground=BAR_FG, relief="flat",
                          bd=0, highlightthickness=0, font=("Helvetica", 10), anchor="w",
                          padx=12, pady=5, cursor="hand2")
            b.pack(fill="x")
            self.menu_buttons[text] = b
        m.update_idletasks()
        x = self.panel.winfo_rootx() - m.winfo_reqwidth() - 4
        if x < 0:
            x = self.panel.winfo_rootx() + self.panel.winfo_width() + 4
        m.geometry(f"+{x}+{self.buttons['remove'].winfo_rooty()}")
        if self._origin == (0, 0):      # tests never show a window
            m.deiconify()
        m.after(6000, lambda: self._menu is m and self._close_menu())

    # ── popups ───────────────────────────────────────────────────────────────
    def _close_popup(self):
        popup, self.popup, self._popup_kind = self.popup, None, None
        if popup is not None:
            try:
                popup.destroy()
            except tk.TclError:
                pass

    def _new_popup(self, kind, title):
        self._close_popup()
        self._hide_tip()
        c = self._c
        self.popup = p = tk.Toplevel(self.root)
        self._popup_kind = kind
        p.withdraw()                    # built unseen: no flash, no jumping
        p.title(f"TaskLight · {title}")
        p.configure(bg=c("bg"), padx=12, pady=10)
        p.resizable(False, False)
        p.attributes("-topmost", True)
        p.protocol("WM_DELETE_WINDOW", self._close_popup)
        return p

    def _place(self, x, y):
        """Beside the point if possible, and clear of every circle: they sit on top
        of ordinary windows and would block the fields under them."""
        p = self.popup
        p.update_idletasks()
        w, h = p.winfo_reqwidth(), p.winfo_reqheight()
        rects = [r for s in self.steps for r in mb.step_rects(s, self._scale, self._style)]
        left, top = mb.free_spot(x, y, w, h, p.winfo_screenwidth(), p.winfo_screenheight(), rects)
        p.geometry(f"+{left}+{top}")
        if self._origin == (0, 0):      # tests never show a window
            p.deiconify()
            p.lift()
            p.focus_force()

    def _label(self, parent, text, color="fg2", size=9, **kw):
        c = self._c
        return tk.Label(parent, text=text, bg=c("bg"), fg=c(color), font=("Helvetica", size),
                        anchor="w", justify="left", **kw)

    def _row(self, parent, pady=3):
        f = tk.Frame(parent, bg=self._c("bg"))
        f.pack(fill="x", pady=pady)
        return f

    def _push(self, parent, text, command, color="fg", side="left"):
        c = self._c
        w = tk.Button(parent, text=text, command=command, bg=c("bg2"), fg=c(color),
                      activebackground=c("bg3"), activeforeground=c(color), relief="flat",
                      bd=0, font=("Helvetica", 9, "bold"), cursor="hand2", padx=10, pady=5)
        w.pack(side=side, fill="x", expand=True, padx=2)
        return w

    def _entry(self, parent, var, width=8):
        c = self._c
        w = tk.Entry(parent, textvariable=var, width=width, bg=c("bg3"), fg=c("fg"),
                     insertbackground=c("accent"), relief="flat", font=("Helvetica", 11),
                     highlightthickness=1, highlightbackground=c("fg3"),
                     highlightcolor=c("accent"))
        w.pack(side="left")
        return w

    def _tick_box(self, parent, text, var):
        c = self._c
        return tk.Checkbutton(parent, text=text, variable=var, bg=c("bg"), fg=c("fg"),
                              selectcolor=c("bg2"), activebackground=c("bg"),
                              activeforeground=c("fg"), font=("Helvetica", 9), anchor="w",
                              relief="flat", bd=0, highlightthickness=0)

    def _unit_menu(self, parent, var, command):
        c = self._c
        m = tk.OptionMenu(parent, var, *UNITS, command=command)
        m.config(bg=c("bg2"), fg=c("fg"), activebackground=c("bg3"), activeforeground=c("fg"),
                 relief="flat", bd=0, highlightthickness=0, font=("Helvetica", 9), width=7)
        m.pack(side="left", padx=(6, 0))
        return m

    def edit(self):
        """The popup for the selected step."""
        if self.selected is None or self.selected >= len(self.steps):
            return
        i = self.selected
        s = self.steps[i]
        c = self._c
        p = self._new_popup("edit", f"Step {i + 1}")
        self._snapshot = (s, dataclasses.replace(s), i, self._changed)
        head = self._row(p, (0, 8))
        title = self._label(head, f"Edit {s.kind} {i + 1}", "fg", 13)
        title.pack(side="left")
        tk.Button(head, text="Remove", command=self.remove, bg=c("bg"), fg=c("red"),
                  activebackground=c("bg2"), activeforeground=c("red"), relief="flat", bd=0,
                  font=("Helvetica", 10), cursor="hand2").pack(side="right", padx=(30, 0))

        self._label(p, f"Runs as number (1 to {len(self.steps)})").pack(fill="x")
        order = tk.StringVar(p, value=str(i + 1))
        r = self._row(p, 1)
        spin = tk.Spinbox(r, from_=1, to=len(self.steps), textvariable=order, width=5,
                          bg=c("bg3"), fg=c("fg"), insertbackground=c("accent"),
                          buttonbackground=c("bg2"), relief="flat", font=("Helvetica", 11))
        order.set(str(i + 1))           # a new Spinbox resets its variable
        spin.pack(side="left")
        self._order = order

        def reorder(*_):
            try:
                number = int(order.get())
            except ValueError:
                return
            if 1 <= number <= len(self.steps) and number - 1 != self.selected:
                self.renumber(number)
                title.config(text=f"Edit {s.kind} {number}")
        order.trace_add("write", reorder)

        entry = None
        if s.kind == mb.TYPE:
            self._label(p, "Text to type").pack(fill="x", pady=(4, 0))
            entry = self._entry(self._row(p, 1), self._text, 28)
            for text, var in (("Press Enter afterwards", self._send_enter),
                              ("It goes into a terminal", self._terminal)):
                box = self._tick_box(self._row(p, 0), text, var)
                box.config(command=self._edited)
                box.pack(side="left")
            self._label(p, "Any language. It goes where the focus is, so put a click "
                           "before it. It may replace what you had copied.", "fg2", 8,
                        wraplength=260).pack(fill="x", pady=(4, 0))
        fields = [("Wait after this step", self._wait)]
        if s.kind != mb.TYPE:
            fields.append(("How long the movement takes" if s.kind == mb.DRAG
                           else "How long to hold (0 = tap)", self._time))
        for text, var in fields:
            self._label(p, text).pack(fill="x", pady=(4, 0))
            r = self._row(p, 1)
            self._entry(r, var, 12)
            self._unit_menu(r, self._unit, lambda _=None: self._fill())

        if s.kind == mb.DRAG:
            box = self._tick_box(self._row(p, (6, 0)), "Hold the button while moving", self._hold)
            box.config(command=self._edited)
            box.pack(side="left")

        if s.kind != mb.TYPE:
            self._label(p, "Keys to hold meanwhile").pack(fill="x", pady=(6, 0))
            self._entry(self._row(p, 1), self._keys, 20)
            self._keys_note = self._label(p, KEYS_HINT, "fg2", 8, wraplength=260)
            self._keys_note.pack(fill="x")

            r = self._row(p, (6, 2))
            self._label(r, "Mouse button").pack(side="left", padx=(0, 8))
            for text, value in (("Left", "left"), ("Right", "right")):
                tk.Radiobutton(r, text=text, value=value, variable=self._button,
                               command=self._edited, bg=c("bg"), fg=c("fg"), selectcolor=c("bg3"),
                               activebackground=c("bg"), activeforeground=c("fg"),
                               font=("Helvetica", 9), relief="flat", bd=0,
                               highlightthickness=0).pack(side="left", padx=(0, 6))
        if self._lost:
            self._label(p, self._lost_note(), "orange", 8, wraplength=260).pack(fill="x")

        r = self._row(p, (10, 0))
        self._push(r, "Cancel", self._cancel_edit)
        self._push(r, "Done", self._close_popup, "blue")
        p.bind("<Return>", lambda _e: self._close_popup())
        p.bind("<Escape>", lambda _e: self._cancel_edit())
        self._place(s.x, s.y)
        if entry:
            entry.focus_set()

    def renumber(self, number):
        """Make the selected step run as `number`."""
        if self.selected is None:
            return
        self.selected = mb.move_step(self.steps, self.selected, number)
        self._grab = None
        self._commit()
        self._redraw()

    def _cancel_edit(self):
        step, before, index, changed = self._snapshot
        now = next((i for i, s in enumerate(self.steps) if s is step), None)
        if now is not None and (step != before or now != index):
            self.steps[now] = before
            self.selected = mb.move_step(self.steps, now, index + 1)
            if changed:
                self._commit()
            else:                       # nothing else was touched: the very same macro
                self._source, self._changed = self._original[0], False
                self._set(*self._original)
            self._redraw()
        self._close_popup()
        self._fill()

    def open_settings(self):
        p = self._new_popup("settings", "Macro settings")
        r = self._row(p)
        self._label(r, "Speed", width=8).pack(side="left")
        self._entry(r, self._speed, 6)
        r = self._row(p)
        self._label(r, "Loops", width=8).pack(side="left")
        self._entry(r, self._loop, 6)
        self._tick_box(r, "Forever", self._infinite).pack(side="left", padx=(8, 0))

        self._label(p, "Wait between all steps").pack(fill="x", pady=(8, 0))
        every = tk.StringVar(p, value=str(mb.DEFAULT_WAIT_MS))
        unit = tk.StringVar(p, value="ms")
        r = self._row(p, 1)
        self._entry(r, every)
        self._unit_menu(r, unit, None)
        self._push(r, "Set all", lambda: self.set_all_waits(_read_ms(every.get(), unit.get(), None)))

        for text, key, values in (("Circle style", "builder_marker_style", mb.STYLES),
                                  ("Circle size", "builder_marker_size", mb.MARKER_SIZES),
                                  ("Toolbar size", "builder_bar_size", mb.SIZES)):
            r = self._row(p, (6, 0))
            self._label(r, text, width=12).pack(side="left")
            var = tk.StringVar(p, value=self._sizes[key])
            for value in values:
                tk.Radiobutton(r, text=value.title(), value=value, variable=var,
                               command=lambda k=key, v=var: self.set_size(k, v.get()),
                               bg=self._c("bg"), fg=self._c("fg"), selectcolor=self._c("bg3"),
                               activebackground=self._c("bg"), activeforeground=self._c("fg"),
                               font=("Helvetica", 9), relief="flat", bd=0,
                               highlightthickness=0).pack(side="left", padx=(0, 6))

        self._tick_box(self._row(p, (8, 2)), "Hide markers while running",
                       self._hide_var).pack(side="left")
        stop = (self._stop_key() or "").upper()
        self._label(p, "A running macro uses your mouse. "
                    + (f"Stop it with {stop}." if stop else "Set a Stop key in Keybinds."),
                    "fg2", 8, wraplength=260).pack(fill="x", pady=(0, 6))
        r = self._row(p)
        self._push(r, "Clear all", self.clear, "red")
        self._push(r, "Undo changes and exit", lambda: self.close(keep=False))
        self._push(self._row(p), "Done", self._close_popup, "blue")
        self._place(self.panel.winfo_rootx(), self.panel.winfo_rooty() + 200)

    def set_all_waits(self, ms):
        self._follow()
        if ms is None or not self.steps:
            return
        for s in self.steps:
            s.wait_ms = ms
        self._commit()
        self._fill()

    def open_load(self):
        items = self._saved() if self._saved and self._load_saved else []
        if not items:
            self._say("Nothing saved yet.")
            return
        c = self._c
        p = self._new_popup("load", "Load macro")
        self._label(p, "Saved macros").pack(fill="x")
        box = tk.Listbox(p, height=min(10, len(items)), width=30, bg=c("bg2"), fg=c("fg"),
                         selectbackground=c("accent"), selectforeground=c("bg"), relief="flat",
                         bd=0, highlightthickness=0, font=("Helvetica", 10),
                         exportselection=False)
        for label, _ in items:
            box.insert("end", label)
        box.selection_set(0)
        box.pack(fill="x", pady=3)
        self._list = box

        def load(_=None):
            picked = box.curselection()
            if not picked:
                return
            try:
                self._load_saved(items[picked[0]][1])
            except Exception as ex:
                log.warning("load failed: %s", ex)
                self._say(f"Not loaded: {ex}")
                return
            self._close_popup()
            self._follow()

        r = self._row(p, (6, 0))
        self._push(r, "Cancel", self._close_popup)
        self._push(r, "Load", load, "blue")
        box.bind("<Double-Button-1>", load)
        p.bind("<Return>", load)
        self._load_pick = load
        self._place(self.panel.winfo_rootx(), self.panel.winfo_rooty() + 200)

    def open_save(self):
        self._follow()
        if not self.steps or not self._save:
            self._say("Add a click or a drag first." if self._save else "Saving is unavailable.")
            return
        p = self._new_popup("save", "Save macro")
        self._label(p, "Name").pack(fill="x")
        name = tk.StringVar(p)
        entry = self._entry(self._row(p), name, 24)

        def save(_=None):
            if not name.get().strip():
                return
            try:
                self._save(name.get().strip(), self._source)
            except Exception as ex:
                log.warning("save failed: %s", ex)
                self._say(f"Not saved: {ex}")
                return
            self._close_popup()
            self._say("Saved. It is in the Presets list.")

        r = self._row(p, (6, 0))
        self._push(r, "Cancel", self._close_popup)
        self._push(r, "Save", save, "blue")
        p.bind("<Return>", save)
        entry.focus_set()
        self._place(self.panel.winfo_rootx(), self.panel.winfo_rooty() + 200)
