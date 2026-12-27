# TaskLight · macro_builder_ui.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
macro_builder_ui.py — the on-screen markers and the small panel that goes with them.

Two windows:
  overlay – covers the screen but is cut to the markers' exact shape, so the
            rest of the screen stays visible and clickable
  panel   – an ordinary always-on-top window with the buttons and step timing

While a macro plays, the markers let clicks through (or hide), so the macro's
clicks reach whatever is underneath them.

  Linux   – override-redirect X11 window (XWayland on a Wayland desktop) with
            the XShape extension
  Windows – a colour-keyed Tk window

Call everything from the UI thread.
"""
import array
import itertools
import logging
import platform
import tkinter as tk

import macro_builder as mb

log = logging.getLogger("tasklight.builder")

COLORS = {mb.CLICK: "#3d8bff", mb.DRAG: "#ff9f30"}
SELECTED = "#35d07f"
UNDER = "#101010"
KEY = "#010203"          # Windows: this colour is fully transparent
SETTLE_S = 0.15          # time for click-through to reach the compositor
POLL_MS = 100
MIN_DRAG_MS = 50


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


def _ring(canvas, x, y, radius, color):
    box = (x - radius, y - radius, x + radius, y + radius)
    canvas.create_oval(*box, width=mb.RING + 2 * mb.EDGE, outline=UNDER)
    canvas.create_oval(*box, width=mb.RING, outline=color)
    for half, fill in ((2 + mb.EDGE, UNDER), (2, color)):     # the exact spot
        canvas.create_rectangle(x - half, y - half, x + half, y + half, fill=fill, width=0)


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

    def draw(self, steps, selected):
        canvas = self.canvas
        canvas.delete("all")
        rects, cache = [], {}
        for i, s in enumerate(steps):
            color = SELECTED if i == selected else COLORS[s.kind]
            line = mb.drag_line(s) if s.kind == mb.DRAG else None
            if line:
                head = mb.arrow_head(*line)
                for width, fill in ((mb.LINE + 2 * mb.EDGE, UNDER), (mb.LINE, color)):
                    canvas.create_line(*line[0], *line[1], width=width, fill=fill,
                                       capstyle="round")
                    canvas.create_line(*head[0], *line[1], *head[1], width=width,
                                       fill=fill, capstyle="round", joinstyle="round")
            if s.kind == mb.DRAG:
                _ring(canvas, s.x2, s.y2, mb.END_RADIUS, color)
            _ring(canvas, s.x, s.y, mb.RADIUS, color)
            bx, by = mb.badge_centre(s.x, s.y)
            for r, fill in ((mb.BADGE + mb.EDGE, UNDER), (mb.BADGE, color)):
                canvas.create_oval(bx - r, by - r, bx + r, by + r, fill=fill, width=0)
            canvas.create_text(bx, by, text=str(i + 1), fill="white",
                               font=("Helvetica", 9, "bold"))
            key = (s.kind, s.x, s.y, s.x2, s.y2)
            cache[key] = self._cache.get(key) or mb.step_rects(s)
            rects += cache[key]
        self._cache = cache
        self.window.cut(rects)

    def show(self):
        self.window.click_through(False)
        self.top.deiconify()
        self.raise_()

    def hide(self):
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
    """

    def __init__(self, root, colors, get_macro, set_macro, activity, run, stop_key,
                 speed_var, loop_var, infinite_var, hide_var, origin=(0, 0)):
        self.root, self._c = root, colors
        self._get, self._set = get_macro, set_macro
        self._activity, self._run, self._stop_key = activity, run, stop_key
        self._speed, self._loop, self._infinite = speed_var, loop_var, infinite_var
        self._hide_var, self._origin = hide_var, origin
        self.overlay = self.panel = None
        self.steps, self.selected = [], None
        self._grab = self._after = self._mode = self._pending = None
        self._tucked = self._filling = False

    @property
    def is_open(self):
        return self.overlay is not None

    # ── open / close ─────────────────────────────────────────────────────────
    def open(self):
        """Returns "" when open, else why it could not."""
        if self.is_open:
            self.panel.deiconify()      # it may have been minimised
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
        self._mode = None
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
        if mode is None:
            self.overlay.show()
            self.panel.deiconify()
            return
        self.panel.withdraw()
        if mode == "playing" and not self._hide_var.get():
            self.overlay.window.click_through(True)
        else:
            self.overlay.hide()

    def _tick(self, count=0):
        if not self.is_open:
            return
        try:
            self._enter(self._activity())
            if self._mode is None:
                self._follow()
                if count % 10 == 0 and not self._grab:
                    self.overlay.raise_()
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

    def _commit(self):
        """Make the markers the current macro."""
        self._source = mb.compile_events(self.steps)
        self._changed = True
        self._set(self._source, None)

    def _redraw(self):
        self.overlay.draw(self.steps, self.selected)

    # ── editing ──────────────────────────────────────────────────────────────
    def _clamp(self, x, y):
        return (max(0, min(self.overlay.width - 1, int(x))),
                max(0, min(self.overlay.height - 1, int(y))))

    def add(self, kind):
        self._follow()
        n = len(self.steps)
        if n >= mb.MAX_STEPS:
            self._status.config(text=f"{mb.MAX_STEPS} steps is the most.")
            return
        # a fresh spot near the middle, so markers don't pile up
        w, h = self.overlay.width, self.overlay.height
        x, y = self._clamp(w * 0.3 + 90 * (n % 6), h * 0.35 + 90 * (n // 6 % 4))
        step = mb.Step(kind, x, y)
        if kind == mb.DRAG:
            step.x2, step.y2 = self._clamp(x + 220, y)
        self.steps.append(step)
        self.selected = n
        self._commit()
        self._redraw()
        self._fill()

    def remove(self):
        self._follow()
        if not self.steps:
            return
        del self.steps[len(self.steps) - 1 if self.selected is None else self.selected]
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
        found = mb.hit(self.steps, event.x, event.y)
        if not found:
            return
        i, part = found
        self.select(i)
        if part != "line":
            s = self.steps[i]
            x, y = (s.x2, s.y2) if part == "end" else (s.x, s.y)
            # keep the offset, so the marker doesn't jump to the pointer
            self._grab = [i, part, x - event.x, y - event.y, False]

    def _motion(self, event):
        if not self._grab:
            return
        i, part, dx, dy, _ = self._grab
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
        if self._grab and self._grab[4]:
            self._commit()
            self._fill()
        self._grab = None

    def _edited(self, *_):
        if self._filling or self.selected is None or self.selected >= len(self.steps):
            return
        s = self.steps[self.selected]
        s.button = self._button.get()
        if s.kind == mb.DRAG:
            s.drag_ms = max(MIN_DRAG_MS, mb.clamp_ms(self._time.get(), s.drag_ms))
        else:
            s.hold_ms = mb.clamp_ms(self._time.get(), s.hold_ms)
        s.wait_ms = mb.clamp_ms(self._wait.get(), s.wait_ms)
        self._commit()
        self._fill_notes()

    # ── panel ────────────────────────────────────────────────────────────────
    def _fill(self):
        """Show the selected step in the panel."""
        self._filling = True
        n = len(self.steps)
        if self.selected is None:
            text = (f"{n} step{'s' if n != 1 else ''}. Click a marker to change it."
                    if n else "No steps yet. Add a click or a drag.")
            self._status.config(text=text)
            self._time_label.config(text="Hold (ms)")
            self._time.set("")
            self._wait.set("")
            state = "disabled"
        else:
            s = self.steps[self.selected]
            self._status.config(text=f"Step {self.selected + 1} of {n}: {s.kind}")
            self._button.set(s.button)
            drag = s.kind == mb.DRAG
            self._time_label.config(text="Drag time (ms)" if drag else "Hold (ms)")
            self._time.set(str(s.drag_ms if drag else s.hold_ms))
            self._wait.set(str(s.wait_ms))
            state = "normal"
        for widget in self._step_widgets:
            widget.config(state=state)
        self._filling = False
        self._fill_notes()

    def _fill_notes(self):
        if not self._lost:
            self._notes.pack_forget()
            return
        lost = ", ".join(self._lost)
        self._notes.config(text=f"Dropped: {lost}. Cancel brings them back." if self._changed
                           else f"This macro also has {lost}. Changing a step drops them.")
        self._notes.pack(fill="x", padx=10, pady=(0, 8))

    def _make_panel(self):
        c = self._c
        self.panel = p = tk.Toplevel(self.root)
        p.title("TaskLight · Build on screen")
        p.configure(bg=c("bg"))
        p.resizable(False, False)
        p.attributes("-topmost", True)
        p.protocol("WM_DELETE_WINDOW", self.close)
        p.geometry(f"+{max(0, p.winfo_screenwidth() - 340)}+{p.winfo_screenheight() // 6}")

        def row(pady=2):
            f = tk.Frame(p, bg=c("bg"))
            f.pack(fill="x", padx=10, pady=pady)
            return f

        def label(parent, text, color="fg2", size=9, **kw):
            w = tk.Label(parent, text=text, bg=c("bg"), fg=c(color),
                         font=("Helvetica", size), anchor="w", justify="left", **kw)
            return w

        def button(parent, text, command, color="fg"):
            w = tk.Button(parent, text=text, command=command, bg=c("bg2"), fg=c(color),
                          activebackground=c("bg3"), activeforeground=c(color),
                          relief="flat", bd=0, font=("Helvetica", 9, "bold"),
                          cursor="hand2", padx=8, pady=4)
            w.pack(side="left", fill="x", expand=True, padx=2)
            return w

        def entry(parent, var, width=8):
            w = tk.Entry(parent, textvariable=var, width=width, bg=c("bg3"), fg=c("fg"),
                         insertbackground=c("accent"), relief="flat",
                         font=("Helvetica", 10), disabledbackground=c("bg2"),
                         highlightthickness=1, highlightbackground=c("fg3"),
                         highlightcolor=c("accent"))
            w.pack(side="left")
            return w

        def check(parent, text, var):
            return tk.Checkbutton(parent, text=text, variable=var, bg=c("bg"), fg=c("fg"),
                                  selectcolor=c("bg2"), activebackground=c("bg"),
                                  activeforeground=c("fg"), font=("Helvetica", 9),
                                  anchor="w", relief="flat", bd=0, highlightthickness=0)

        r = row((10, 2))
        button(r, "+ Click", lambda: self.add(mb.CLICK), "blue")
        button(r, "+ Drag", lambda: self.add(mb.DRAG), "orange")
        button(r, "Remove", self.remove)
        button(r, "Clear", self.clear)

        self._status = label(row((6, 2)), "", "fg", wraplength=290)
        self._status.pack(fill="x")

        self._button = tk.StringVar(p, value="left")
        self._time = tk.StringVar(p)
        self._wait = tk.StringVar(p)
        r = row()
        label(r, "Mouse button", width=14).pack(side="left")
        radios = []
        for text, value in (("Left", "left"), ("Right", "right")):
            w = tk.Radiobutton(r, text=text, value=value, variable=self._button,
                               command=self._edited, bg=c("bg"), fg=c("fg"),
                               selectcolor=c("bg3"), activebackground=c("bg"),
                               activeforeground=c("fg"), font=("Helvetica", 9),
                               relief="flat", bd=0, highlightthickness=0)
            w.pack(side="left", padx=(0, 6))
            radios.append(w)
        r = row()
        self._time_label = label(r, "Hold (ms)", width=14)
        self._time_label.pack(side="left")
        time_entry = entry(r, self._time)
        r = row()
        label(r, "Wait after (ms)", width=14).pack(side="left")
        wait_entry = entry(r, self._wait)
        self._step_widgets = radios + [time_entry, wait_entry]
        self._time.trace_add("write", self._edited)
        self._wait.trace_add("write", self._edited)

        tk.Frame(p, bg=c("sep"), height=1).pack(fill="x", padx=10, pady=6)

        r = row()
        label(r, "Speed").pack(side="left")
        entry(r, self._speed, 4).pack_configure(padx=(4, 10))
        label(r, "Loops").pack(side="left")
        entry(r, self._loop, 4).pack_configure(padx=(4, 10))
        check(r, "Infinite", self._infinite).pack(side="left")
        check(row(), "Hide markers while running", self._hide_var).pack(side="left")

        r = row((6, 4))
        button(r, "▶  Run", self._run_clicked, "green")
        button(r, "Done", self.close)
        button(r, "Cancel", lambda: self.close(keep=False))

        stop = (self._stop_key() or "").upper()
        label(row((2, 8)), "Drag the circles onto your targets.\n"
              + (f"A running macro uses your mouse: stop it with {stop}." if stop
                 else "Set a Stop key in Keybinds before running."),
              "fg2", 8, wraplength=290).pack(fill="x")
        self._notes = label(p, "", "orange", 8, wraplength=290)

    def _run_clicked(self):
        self._follow()
        if not self._source:
            self._status.config(text="Add a click or a drag first.")
            return
        self._run()
