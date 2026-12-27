# TaskLight · tests/test_crosshair.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""Crosshair tests. The one that talks to a real X server keeps its window
outside every monitor, so nothing shows up."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import crosshair_overlay as co
from crosshair import CrosshairConfig, STYLES, bounds, shapes


def cells(rects):
    return {(x + i, y + j) for x, y, w, h in rects for i in range(w) for j in range(h)}


class Geometry(unittest.TestCase):
    def test_every_style_is_centred_and_symmetric(self):
        for style in STYLES:
            for t in (1, 2, 3, 4, 7):
                for size, dot in ((1, 0), (6, 3), (25, 4)):
                    cfg = CrosshairConfig(style=style, thickness=t, size=size, dot=dot)
                    got = cells(shapes(cfg)[1])
                    self.assertTrue(got, cfg)
                    mirror = lambda v: 2 * -(t // 2) + t - 1 - v
                    self.assertEqual(got, {(mirror(x), y) for x, y in got}, cfg)
                    if style in ("t", "chevron"):   # deliberately no top half
                        continue
                    self.assertEqual(got, {(x, mirror(y)) for x, y in got}, cfg)
                    self.assertEqual(got, {(y, x) for x, y in got}, cfg)

    def test_new_styles(self):
        t = cells(shapes(CrosshairConfig(style="t", gap=2, size=4))[1])
        self.assertTrue(all(y >= -1 for x, y in t))
        for style in ("x", "chevron", "square"):
            got = cells(shapes(CrosshairConfig(style=style, gap=3, size=8))[1])
            self.assertNotIn((0, 0), got, style)
        chevron = cells(shapes(CrosshairConfig(style="chevron", gap=0, size=5))[1])
        self.assertTrue(all(y >= -1 for x, y in chevron))

    def test_gap_keeps_the_middle_clear_and_zero_gap_is_a_solid_plus(self):
        self.assertNotIn((0, 0), cells(shapes(CrosshairConfig(gap=3))[1]))
        plus = cells(shapes(CrosshairConfig(gap=0, size=4, thickness=2))[1])
        self.assertIn((0, 0), plus)
        self.assertEqual(len(plus), 4 * 4 * 2 + 4)

    def test_arm_length_and_gap(self):
        got = cells(shapes(CrosshairConfig(size=5, gap=2, thickness=1))[1])
        self.assertEqual(sorted(x for x, y in got if y == 0 and x > 0), [3, 4, 5, 6, 7])

    def test_circle_has_the_radius_and_a_hole(self):
        got = cells(shapes(CrosshairConfig(style="circle", size=20, thickness=2))[1])
        radii = [((x + 0.5) ** 2 + (y + 0.5) ** 2) ** 0.5 for x, y in got]
        self.assertGreaterEqual(min(radii), 19)
        self.assertLessEqual(max(radii), 21)
        self.assertGreater(len(got), 200)

    def test_centre_dot(self):
        self.assertIn((0, 0), cells(shapes(CrosshairConfig(dot=2))[1]))
        self.assertEqual(len(cells(shapes(CrosshairConfig(style="dot", thickness=2))[1])), 16)

    def test_outline_surrounds_the_fill(self):
        outline, fill = shapes(CrosshairConfig(outline=2))
        grown = {(x + i, y + j) for x, y in cells(fill)
                 for i in range(-2, 3) for j in range(-2, 3)}
        self.assertEqual(cells(outline), grown)
        self.assertEqual(shapes(CrosshairConfig(outline=0))[0], [])

    def test_bad_settings_fall_back_or_clamp(self):
        bad = {"crosshair_style": "star", "crosshair_color": "red", "crosshair_size": "nan",
               "crosshair_thickness": "999", "crosshair_gap": "-4", "crosshair_dot": None,
               "crosshair_outline": "x", "crosshair_offset_x": "inf",
               "crosshair_offset_y": "-12.7"}
        cfg = CrosshairConfig.from_settings(bad.get)
        self.assertEqual(cfg, CrosshairConfig(thickness=20, gap=0, offset_y=-12))

    def test_defaults_match_the_app_settings(self):
        self.assertEqual(CrosshairConfig.from_settings(config.DEFAULTS.get), CrosshairConfig())
        self.assertFalse(config.DEFAULTS["crosshair_enabled"])
        self.assertEqual(config.DEFAULTS["hk_crosshair"], "")


class FakeBackend:
    def __init__(self): self.calls, self.fail = [], False
    def show(self, cfg):
        if self.fail: raise RuntimeError("no display")
        self.calls.append("show")
    def tick(self):
        if self.fail: raise RuntimeError("gone")
    def hide(self): self.calls.append("hide")


class Overlay(unittest.TestCase):
    def test_show_and_hide(self):
        overlay = co.Overlay(system="Linux", backend=FakeBackend())
        self.assertTrue(overlay.show(CrosshairConfig()))
        self.assertTrue(overlay.visible)
        overlay.hide()
        self.assertEqual(overlay.status(), "Off.")

    def test_failures_are_reported_not_raised(self):
        backend = FakeBackend()
        overlay = co.Overlay(system="Linux", backend=backend)
        overlay.show(CrosshairConfig())
        backend.fail = True
        overlay.tick()
        self.assertFalse(overlay.visible)
        self.assertIn("gone", overlay.status())
        overlay = co.Overlay(system="Linux", backend=backend)
        self.assertFalse(overlay.show(CrosshairConfig()))
        self.assertIn("no display", overlay.status())

    def test_unsupported_system(self):
        overlay = co.Overlay(system="Darwin")
        self.assertFalse(overlay.show(CrosshairConfig()))
        self.assertIn("Linux and Windows", overlay.status())


def _x_server():
    if not os.environ.get("DISPLAY"):
        return False
    try:
        from Xlib import display
        display.Display().close()
        return True
    except Exception:
        return False


@unittest.skipUnless(_x_server(), "needs python-xlib and an X server")
class RealXServer(unittest.TestCase):
    OFF_SCREEN = dict(offset_x=-4000, offset_y=-4000)

    def test_window_is_click_through_and_cut_to_the_shape(self):
        from Xlib.ext import shape
        backend = co.X11Backend()
        self.addCleanup(backend._d.close)
        errors = []
        backend._d.set_error_handler(lambda err, *_: errors.append(err))
        for cfg in (CrosshairConfig(**self.OFF_SCREEN),
                    CrosshairConfig(style="circle", size=30, outline=0, **self.OFF_SCREEN)):
            backend.show(cfg)          # second time: redraws the same window
            backend.tick()
            win = backend.window
            self.assertEqual(win.shape_get_rectangles(shape.SK.Input).rectangles, [])
            outline, fill = shapes(cfg)
            x0, y0, w, h = bounds(outline or fill)
            got = [(r.x, r.y, r.width, r.height)
                   for r in win.shape_get_rectangles(shape.SK.Bounding).rectangles]
            self.assertEqual(cells(got), {(x - x0, y - y0) for x, y in cells(outline or fill)})
            geometry = win.get_geometry()
            self.assertEqual((geometry.width, geometry.height), (w, h))
        backend.hide()
        self.assertIsNone(backend.window)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
