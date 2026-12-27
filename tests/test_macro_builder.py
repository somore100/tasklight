# TaskLight · tests/test_macro_builder.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""On-screen macro builder tests. Input is faked, so nothing is clicked. The
window tests need Tk and an X server; they keep the markers off every monitor
and never map the panel, so nothing shows up."""
import math, os, sys, time, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import macro_builder as mb
from macro_builder import CLICK, DRAG, Step, compile_events, steps_from_events


def release_times(events):
    return [e[5] for e in events if e[0] == "click" and not e[4]]


class Compile(unittest.TestCase):
    def test_a_click_is_a_press_and_a_release(self):
        ev = compile_events([Step(CLICK, 10, 20, button="right", hold_ms=120, wait_ms=300)])
        self.assertEqual(ev, [("click", 10, 20, "right", True, 0.0),
                              ("click", 10, 20, "right", False, 0.12),
                              ("move", 10, 20, 0.42)])     # keeps the wait when looping

    def test_a_drag_moves_along_the_line(self):
        ev = compile_events([Step(DRAG, 0, 0, 160, 80, drag_ms=160, wait_ms=0)])
        moves = [e for e in ev[:-1] if e[0] == "move"]
        self.assertEqual(len(moves), 10)
        self.assertEqual(moves[4][1:], (80, 40, 0.08))
        self.assertEqual(ev[0], ("click", 0, 0, "left", True, 0.0))
        self.assertEqual(ev[-2], ("click", 160, 80, "left", False, 0.16))

    def test_steps_follow_each_other(self):
        ev = compile_events([Step(CLICK, 1, 1, wait_ms=500), Step(CLICK, 2, 2, wait_ms=250)])
        self.assertEqual([e[-1] for e in ev], [0.0, 0.0, 0.5, 0.5, 0.75])
        self.assertEqual(compile_events([]), [])

    def test_the_events_are_a_valid_preset(self):
        import presets
        ev = compile_events([Step(CLICK, 5, 6), Step(DRAG, 1, 2, 300, 400)])
        self.assertEqual(presets._list_to_events(presets._events_to_list(ev)), ev)


class FromEvents(unittest.TestCase):
    def test_built_steps_come_back_unchanged(self):
        steps = [Step(CLICK, 100, 200, hold_ms=0, wait_ms=500),
                 Step(DRAG, 300, 300, 700, 420, button="right", drag_ms=730, wait_ms=0),
                 Step(CLICK, 900, 100, hold_ms=1500, wait_ms=20)]
        back, lost = steps_from_events(compile_events(steps))
        self.assertEqual(lost, [])
        self.assertEqual(compile_events(back), compile_events(steps))
        self.assertEqual([(s.kind, s.x, s.y, s.hold_ms, s.wait_ms) for s in back[::2]],
                         [(CLICK, 100, 200, 0, 500), (CLICK, 900, 100, 1500, 20)])
        self.assertEqual((back[1].drag_ms, back[1].x2, back[1].button), (730, 700, "right"))

    def test_a_recording_keeps_clicks_and_reports_the_rest(self):
        rec = [("move", 5, 5, 100.0), ("move", 300, 300, 100.2),
               ("click", 300, 300, "left", True, 100.5),
               ("move", 303, 301, 100.55),                       # hand wobble
               ("click", 303, 301, "left", False, 100.6),
               ("key_down", "a", 100.8), ("key_up", "a", 100.9),
               ("move", 500, 400, 101.0),
               ("click", 500, 400, "left", True, 101.6),
               ("move", 600, 520, 101.8),                        # well off the straight line
               ("click", 700, 400, "left", False, 102.0),
               ("click", 9, 9, "middle", True, 102.5)]
        steps, lost = steps_from_events(rec)
        self.assertEqual([(s.kind, s.x, s.y, s.x2, s.y2) for s in steps],
                         [(CLICK, 300, 300, 0, 0), (DRAG, 500, 400, 700, 400)])
        self.assertEqual((steps[0].hold_ms, steps[0].wait_ms, steps[1].drag_ms, steps[1].wait_ms),
                         (100, 1000, 400, 500))
        self.assertEqual(lost, ["mouse movement between clicks", "key presses",
                                "curved drag paths", "middle and extra buttons"])

    def test_game_mode_recordings_have_no_positions(self):
        steps, lost = steps_from_events([("rmove", 3, 4, 1.0), ("rclick", "left", True, 1.1)])
        self.assertEqual((steps, lost), ([], ["game-style mouse movement"]))

    def test_a_button_left_down_becomes_a_click(self):
        steps, _ = steps_from_events([("click", 4, 5, "left", True, 1.0), ("move", 4, 5, 1.2)])
        self.assertEqual([(s.kind, s.x, s.hold_ms, s.wait_ms) for s in steps], [(CLICK, 4, 0, 200)])

    def test_the_step_limit(self):
        ev = compile_events([Step(CLICK, i, i, wait_ms=0) for i in range(mb.MAX_STEPS + 3)])
        steps, lost = steps_from_events(ev)
        self.assertEqual(len(steps), mb.MAX_STEPS)
        self.assertIn(f"steps after the first {mb.MAX_STEPS}", lost)

    def test_bad_times_keep_the_old_value(self):
        for bad in ("", "abc", None, float("nan"), float("inf")):
            self.assertEqual(mb.clamp_ms(bad, 7), 7, bad)
        self.assertEqual((mb.clamp_ms("-5"), mb.clamp_ms("12.9"), mb.clamp_ms(10 ** 9)),
                         (0, 12, mb.MAX_MS))


class Geometry(unittest.TestCase):
    def cells(self, rects):
        return {(x + i, y + j) for x, y, w, h in rects for i in range(w) for j in range(h)}

    def test_the_window_covers_the_ring_and_leaves_the_target_visible(self):
        got = self.cells(mb.step_rects(Step(CLICK, 100, 100)))
        for angle in range(0, 360, 15):
            a = math.radians(angle)
            for r in (mb.RADIUS - mb.RING // 2, mb.RADIUS, mb.RADIUS + mb.RING // 2):
                self.assertIn((round(100 + r * math.cos(a)), round(100 + r * math.sin(a))), got)
        self.assertIn((100, 100), got)                      # the centre dot
        self.assertNotIn((100 - 9, 100 + 9), got)           # the hole

    def test_drags_add_a_line_and_an_end_ring(self):
        got = self.cells(mb.step_rects(Step(DRAG, 100, 100, 400, 100)))
        for point in ((250, 100), (400 + mb.END_RADIUS, 100)):
            self.assertIn(point, got)
        self.assertIsNone(mb.drag_line(Step(DRAG, 100, 100, 120, 100)))

    def test_the_shape_covers_a_sloped_line_without_much_to_spare(self):
        for end in ((600, 160), (600, 400), (480, 600), (100, 700), (20, 20)):
            a, width = (300, 300), mb.LINE + 2 * mb.EDGE
            rects = mb.line_rects(a, end, width)
            got = self.cells(rects)
            length = math.dist(a, end)
            ux, uy = (end[0] - a[0]) / length, (end[1] - a[1]) / length
            for i in range(0, int(length) + 1, 3):
                for off in range(-(width // 2) + 1, width // 2):
                    self.assertIn((round(a[0] + ux * i - uy * off), round(a[1] + uy * i + ux * off)),
                                  got, (end, i, off))
            self.assertLess(len(got), (length + width) * width * 2.2, end)
            self.assertLess(len(rects), length / 2 + width + 2, end)

    def test_hit_prefers_markers_and_later_steps(self):
        steps = [Step(CLICK, 100, 100), Step(DRAG, 300, 300, 600, 300), Step(CLICK, 110, 100)]
        self.assertEqual(mb.hit(steps, 105, 100), (2, "start"))
        self.assertEqual(mb.hit(steps, 600, 300), (1, "end"))
        self.assertEqual(mb.hit(steps, 450, 302), (1, "line"))
        self.assertEqual(mb.hit(steps, *mb.badge_centre(300, 300)), (1, "start"))
        self.assertIsNone(mb.hit(steps, 900, 900))


def _can_import(name):
    try:
        __import__(name)
        return True
    except Exception:
        return False


@unittest.skipUnless(_can_import("pyautogui"), "needs pyautogui")
class Playback(unittest.TestCase):
    """The unchanged player runs what the builder writes."""

    def test_clicks_drags_and_loops(self):
        import player, state
        calls = []
        fakes = {name: (lambda n: lambda *a: calls.append((n,) + a[:2]))(name)
                 for name in ("move", "mouse_down", "mouse_up")}
        events = compile_events([Step(CLICK, 10, 10, wait_ms=40),
                                 Step(DRAG, 20, 20, 90, 20, drag_ms=64, wait_ms=40)])
        saved = state.events, state.start_pos, state.stop_flag
        state.events, state.start_pos, state.stop_flag = events, None, False
        try:
            with mock.patch.multiple(player.injector, release_all=lambda: None, **fakes), \
                 mock.patch.object(player.settings, "get", lambda k: player.settings.DEFAULTS.get(k)):
                began = time.perf_counter()
                player.play(speed=1.0, loop=2)
                took = time.perf_counter() - began
        finally:
            state.events, state.start_pos, state.stop_flag = saved
        presses = [c for c in calls if c[0] == "mouse_down"]
        self.assertEqual(presses, [("mouse_down", 10, 10), ("mouse_down", 20, 20)] * 2)
        first_drag = calls[calls.index(presses[1]):]
        first_drag = first_drag[:next(i for i, c in enumerate(first_drag) if c[0] == "mouse_up")]
        # four ticks along the line, then the player's own move to where it lets go
        self.assertEqual([c[1] for c in first_drag if c[0] == "move"], [38, 55, 72, 90, 90])
        # 2 loops x (40 + 64 + 40 ms) plus the player's shortest press
        self.assertGreater(took, 2 * 0.14)


def _display():
    try:
        import tkinter
        from Xlib import display
        display.Display().close()
        root = tkinter.Tk()
        root.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(sys.platform.startswith("linux") and _display(),
                     "needs Tk, python-xlib and an X server")
class Window(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import macro_builder_ui as ui
        from Xlib.ext import shape
        self.shape = shape
        real = ui.Builder._make_panel

        def unmapped(builder):          # build the panel but never show it
            real(builder)
            builder.panel.withdraw()
            builder.panel.deiconify = lambda: None

        patcher = mock.patch.object(ui.Builder, "_make_panel", unmapped)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.macro = ([], None)
        self.doing = None
        self.hide = tk.BooleanVar(self.root)

        def store(events, start):
            self.macro = (events, start)

        self.b = ui.Builder(self.root, lambda name: "#202020", lambda: self.macro, store,
                            lambda: self.doing, lambda: None, lambda: "f8",
                            tk.StringVar(self.root), tk.StringVar(self.root),
                            tk.BooleanVar(self.root), self.hide, origin=(-6000, -6000))
        self.assertEqual(self.b.open(), "")
        self.addCleanup(self.b.close)
        self.pump(0.1)                  # the marker window has to be on the server

    def pump(self, seconds=0.25):
        end = time.time() + seconds
        while time.time() < end:
            self.root.update()
            time.sleep(0.01)

    def rectangles(self, kind):
        return self.b.overlay.window.window.shape_get_rectangles(kind).rectangles

    def takes_clicks_at(self, x, y):
        return all(any(r.x <= x < r.x + r.width and r.y <= y < r.y + r.height
                       for r in self.rectangles(k))
                   for k in (self.shape.SK.Bounding, self.shape.SK.Input))

    def drag(self, x, y, to_x, to_y):
        self.pump(0.1)
        canvas = self.b.overlay.canvas
        canvas.event_generate("<ButtonPress-1>", x=x, y=y)
        canvas.event_generate("<B1-Motion>", x=to_x, y=to_y, state=0x100)
        canvas.event_generate("<ButtonRelease-1>", x=to_x, y=to_y)
        self.pump(0.1)

    def test_add_move_and_time_a_step(self):
        self.assertEqual(list(self.rectangles(self.shape.SK.Bounding)), [])   # nothing covered
        self.b.add(CLICK)
        step = self.b.steps[0]
        self.drag(step.x, step.y, 400, 300)
        self.assertEqual(self.macro[0][0][1:3], (400, 300))
        self.assertTrue(self.takes_clicks_at(420, 300))
        self.assertFalse(self.takes_clicks_at(600, 600))
        self.b._time.set("250")
        self.assertEqual(self.macro[0][1][5], 0.25)

    def test_clicks_pass_through_while_playing(self):
        self.b.add(CLICK)
        x, y = self.b.steps[0].x + 20, self.b.steps[0].y
        self.assertTrue(self.takes_clicks_at(x, y))
        self.assertGreater(self.b.before_play(), 0)
        self.assertFalse(self.takes_clicks_at(x, y))
        self.doing = "playing"
        self.pump()
        self.assertNotEqual(self.b.overlay.top.state(), "withdrawn")
        self.doing = None
        self.pump()
        self.assertTrue(self.takes_clicks_at(x, y))

    def test_markers_hide_when_asked_and_while_recording(self):
        for doing, hide in (("playing", True), ("recording", False)):
            self.hide.set(hide)
            self.doing = doing
            self.pump()
            self.assertEqual(self.b.overlay.top.state(), "withdrawn", doing)
            self.doing = None
            self.pump()
            self.assertNotEqual(self.b.overlay.top.state(), "withdrawn", doing)

    def test_a_loaded_macro_is_only_changed_by_editing_and_cancel_restores_it(self):
        recorded = [("click", 100, 110, "left", True, 0.0), ("click", 100, 110, "left", False, 0.1),
                    ("key_down", "a", 0.2)]
        self.macro = (recorded, (0, 0))
        self.pump()                                      # the builder notices and reloads
        self.assertEqual([(s.x, s.y) for s in self.b.steps], [(100, 110)])
        self.assertIs(self.macro[0], recorded)
        self.b.add(DRAG)
        self.assertIsNot(self.macro[0], recorded)
        self.b.close(keep=False)
        self.assertEqual(self.macro, (recorded, (0, 0)))
        self.assertIs(self.macro[0], recorded)


if __name__ == "__main__":
    unittest.main()
