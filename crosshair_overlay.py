# TaskLight · crosshair_overlay.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
crosshair_overlay.py — draws the crosshair in the middle of the screen.

The window lets every click and mouse movement through, so it never gets in a
game's way, and it reads nothing from the game.

  Linux   – an override-redirect X11 window (XWayland on a Wayland desktop),
            cut to the crosshair's exact shape with the XShape extension
  Windows – a transparent, click-through, always-on-top Tk window

Call everything from one thread (the UI's). tick() keeps it on top and centred.
"""
import logging, platform

from crosshair import OUTLINE_COLOR, bounds, shapes

log = logging.getLogger("tasklight.crosshair")


class X11Backend:
    def __init__(self):
        from Xlib import X, display
        from Xlib.ext import shape
        self._X, self._shape = X, shape
        self._d = display.Display()
        if not self._d.has_extension("SHAPE"):
            self._d.close()
            raise RuntimeError("the X server has no SHAPE extension")
        self._d.set_error_handler(lambda err, *_: log.warning("X error: %s", err))
        self._screen = self._d.screen()
        self.window = None
        self._cfg = self._centre = None

    def centre(self):
        """Middle of the primary monitor."""
        try:
            monitors = self._screen.root.xrandr_get_monitors().monitors
            m = next((m for m in monitors if m.primary), monitors[0])
            return m.x + m.width_in_pixels // 2, m.y + m.height_in_pixels // 2
        except Exception:
            return (self._screen.width_in_pixels // 2,
                    self._screen.height_in_pixels // 2)

    def _pixel(self, color):
        r, g, b = (int(color[i:i + 2], 16) * 257 for i in (1, 3, 5))
        return self._screen.default_colormap.alloc_color(r, g, b).pixel

    def show(self, cfg):
        X, shape = self._X, self._shape
        outline, fill = shapes(cfg)
        x0, y0, w, h = bounds(outline or fill)
        cut = [(x - x0, y - y0, rw, rh) for x, y, rw, rh in outline or fill]
        inner = [(x - x0, y - y0, rw, rh) for x, y, rw, rh in fill]
        depth = self._screen.root_depth
        new = self.window is None
        if new:
            self.window = self._screen.root.create_window(
                0, 0, 1, 1, 0, depth, X.InputOutput, X.CopyFromParent,
                override_redirect=True)
            self.window.set_wm_name("TaskLight crosshair")
            # an empty input shape: clicks and movement pass straight through
            self.window.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted,
                                         0, 0, [])
        self._cfg, self._centre = cfg, self.centre()
        self._position(x0, y0, w, h)

        picture = self.window.create_pixmap(w, h, depth)
        gc = picture.create_gc(foreground=self._pixel(OUTLINE_COLOR if outline
                                                      else cfg.color))
        picture.poly_fill_rectangle(gc, [(0, 0, w, h)])
        gc.change(foreground=self._pixel(cfg.color))
        picture.poly_fill_rectangle(gc, inner)
        self.window.change_attributes(background_pixmap=picture)
        self.window.shape_rectangles(shape.SO.Set, shape.SK.Bounding, X.Unsorted,
                                     0, 0, cut)
        gc.free()
        picture.free()           # the server keeps its own copy
        if new:
            self.window.map()
        self.window.clear_area()
        self._d.sync()

    def _position(self, x0, y0, w, h):
        cx, cy = self._centre
        self.window.configure(x=cx + self._cfg.offset_x + x0,
                              y=cy + self._cfg.offset_y + y0,
                              width=w, height=h, stack_mode=self._X.Above)

    def tick(self):
        if self.window is None:
            return
        while self._d.pending_events():      # nothing we need; don't let them pile up
            self._d.next_event()
        if self.centre() != self._centre:    # resolution or monitor changed
            self.show(self._cfg)
        else:
            self.window.configure(stack_mode=self._X.Above)
            self._d.flush()

    def hide(self):
        if self.window is not None:
            self.window.destroy()
            self.window = None
            self._d.sync()


class WindowsBackend:
    KEY = "#010203"      # this colour is rendered fully transparent

    def __init__(self, root):
        self._root = root
        self.window = None

    def show(self, cfg):
        import ctypes, tkinter as tk
        outline, fill = shapes(cfg)
        x0, y0, w, h = bounds(outline or fill)
        self.hide()
        top = tk.Toplevel(self._root)
        self.window = top
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.attributes("-transparentcolor", self.KEY)
        x = top.winfo_screenwidth() // 2 + cfg.offset_x + x0
        y = top.winfo_screenheight() // 2 + cfg.offset_y + y0
        top.geometry(f"{w}x{h}+{x}+{y}")
        canvas = tk.Canvas(top, width=w, height=h, bg=self.KEY,
                           highlightthickness=0, bd=0)
        canvas.pack()
        for color, rects in ((OUTLINE_COLOR, outline), (cfg.color, fill)):
            for rx, ry, rw, rh in rects:
                canvas.create_rectangle(rx - x0, ry - y0, rx - x0 + rw, ry - y0 + rh,
                                        fill=color, width=0)
        top.update_idletasks()
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(top.winfo_id())
        GWL_EXSTYLE = -20
        # LAYERED + TRANSPARENT: clicks pass through.
        # TOOLWINDOW + NOACTIVATE: no taskbar entry, never takes focus.
        flags = 0x00080000 | 0x00000020 | 0x00000080 | 0x08000000
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                              user32.GetWindowLongW(hwnd, GWL_EXSTYLE) | flags)

    def tick(self):
        if self.window is not None:
            self.window.attributes("-topmost", True)
            self.window.lift()

    def hide(self):
        if self.window is not None:
            self.window.destroy()
            self.window = None


class Overlay:
    """Picks the backend for this system and never lets its errors reach the UI."""

    def __init__(self, root=None, system=None, backend=None):
        self._root = root
        self._system = system or platform.system()
        self._backend = backend
        self.visible = False
        self.error = ""

    def _make_backend(self):
        if self._system == "Linux":
            return X11Backend()
        if self._system == "Windows":
            return WindowsBackend(self._root)
        raise RuntimeError("only available on Linux and Windows")

    def show(self, cfg):
        """Show it, or redraw it with new settings. False if it can't."""
        try:
            if self._backend is None:
                self._backend = self._make_backend()
            self._backend.show(cfg)
        except Exception as ex:
            self.hide()
            self.error = f"Crosshair unavailable: {ex}"
            log.warning(self.error)
            return False
        self.visible, self.error = True, ""
        return True

    def hide(self):
        self.visible = False
        if self._backend is not None:
            try: self._backend.hide()
            except Exception as ex: log.warning("hiding the crosshair failed: %s", ex)

    def tick(self):
        if self.visible:
            try:
                self._backend.tick()
            except Exception as ex:     # e.g. the X server went away
                self.visible, self.error = False, f"Crosshair lost: {ex}"
                self._backend = None
                log.warning(self.error)

    def status(self):
        if self.error:
            return self.error
        return "Shown in the middle of the screen." if self.visible else "Off."
