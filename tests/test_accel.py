# TaskLight · tests/test_accel.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""Acceleration tests. No real input devices: mice are faked with pipes."""
import os, sys, time, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mouse_accel_input as mi
from mouse_accel import Accelerator, AccelConfig, CURVES, IDLE_RESET

CFG = AccelConfig()


def move(acc, dx, dy, hz, count, start=1.0, cfg=CFG):
    """Feed `count` equal reports at `hz`; return (total_x, total_y, end_time)."""
    x = y = 0
    t = start
    for _ in range(count):
        ox, oy = acc.process(dx, dy, t, cfg)
        x, y, t = x + ox, y + oy, t + 1 / hz
    return x, y, t


class Curve(unittest.TestCase):
    def test_every_curve_is_monotonic_bounded_and_has_no_jumps(self):
        for curve in CURVES:
            cfg = AccelConfig(curve=curve, max_multiplier=3.0)
            values = [cfg.multiplier(v) for v in range(0, 20000, 10)]
            self.assertEqual(values[0], 1.0)
            self.assertEqual(max(values), 3.0)
            steps = [b - a for a, b in zip(values, values[1:])]
            self.assertGreaterEqual(min(steps), 0, curve)
            self.assertLess(max(steps), 0.02, curve)

    def test_slow_movement_is_one_to_one(self):
        self.assertEqual(move(Accelerator(), 1, 0, hz=100, count=500)[:2], (500, 0))

    def test_fast_movement_travels_further_up_to_the_maximum(self):
        x = move(Accelerator(), 20, 0, hz=1000, count=1000)[0]   # 20000 counts/s
        self.assertGreater(x, 1.9 * 20000)
        self.assertLessEqual(x, 2.0 * 20000)

    def test_medium_speed_lands_between(self):
        x = move(Accelerator(), 3, 0, hz=800, count=800)[0]      # 2400 counts/s
        self.assertTrue(2400 * 1.2 < x < 2400 * 1.8, x)

    def test_same_hand_speed_at_different_report_rates(self):
        got = [move(Accelerator(), 2400 // hz, 0, hz, hz)[0] for hz in (150, 600, 1200)]
        self.assertLess(max(got) - min(got), 0.04 * max(got), got)

    def test_very_small_movements_are_not_lost(self):
        cfg = AccelConfig(sensitivity=0.1)
        self.assertEqual(move(Accelerator(), 1, -1, 50, 1000, cfg=cfg)[:2], (100, -100))

    def test_back_and_forth_does_not_drift(self):
        acc, cfg = Accelerator(), AccelConfig(sensitivity=0.7)
        total, t = 0, 1.0
        for i in range(10000):
            total += acc.process(1 if i % 2 == 0 else -1, 0, t, cfg)[0]
            t += 0.02
        self.assertLessEqual(abs(total), 1)

    def test_direction_is_preserved_through_reversals(self):
        acc, t = Accelerator(), 1.0
        for sign in (1, -1, 1):
            x, y, t = move(acc, 30 * sign, -15 * sign, 1000, 100, start=t)
            self.assertGreater(x * sign, 0)
            self.assertAlmostEqual(x / y, -2.0, delta=0.02)

    def test_inactivity_resets_the_speed(self):
        acc = Accelerator()
        t = move(acc, 30, 0, 1000, 200)[2]
        self.assertGreater(acc.speed, 10000)
        self.assertEqual(acc.process(5, 0, t + IDLE_RESET + 0.01, CFG), (5, 0))
        self.assertEqual(acc.speed, 0)

    def test_sudden_flick_ramps_instead_of_jumping(self):
        acc = Accelerator()
        t = move(acc, 1, 0, 1000, 100)[2]
        outputs = []
        for _ in range(200):
            outputs.append(acc.process(20, 0, t, CFG)[0])
            t += 0.001
        self.assertLess(outputs[0], 30)                       # not instantly 2x (40)
        self.assertLessEqual(max(b - a for a, b in zip(outputs, outputs[1:])), 8)
        self.assertGreaterEqual(outputs[-1], 39)              # settles at 2x
        self.assertGreater(sum(outputs[20:40]), 20 * 33)      # within ~40 ms

    def test_identical_timestamps_and_clock_steps_are_harmless(self):
        acc = Accelerator()
        for t in (5.0, 5.0, 5.0, 4.0, 4.001):
            x, _ = acc.process(1, 0, t, CFG)
            self.assertIn(x, (0, 1, 2))

    def test_smoothing_off_still_works(self):
        cfg = AccelConfig(smoothing_ms=0)
        self.assertEqual(move(Accelerator(), 20, 0, 1000, 10, cfg=cfg)[0], 20 + 9 * 40)


class Config(unittest.TestCase):
    def test_bad_values_fall_back_or_clamp(self):
        bad = {"accel_sensitivity": "abc", "accel_strength": "nan", "accel_max": "999",
               "accel_threshold": "-5", "accel_smoothing": None, "accel_curve": "bogus"}
        cfg = AccelConfig.from_settings(bad.get)
        self.assertEqual(cfg, AccelConfig(max_multiplier=10.0, threshold=0.0))

    def test_defaults_match_the_app_settings(self):
        import config
        self.assertEqual(AccelConfig.from_settings(config.DEFAULTS.get), AccelConfig())
        self.assertFalse(config.DEFAULTS["accel_enabled"])


# ── input engine ──────────────────────────────────────────────────────────────

class Ev:
    def __init__(self, type, code, value, t=1.0):
        self.type, self.code, self.value, self._t = type, code, value, t
    def timestamp(self): return self._t

SYN = lambda t=1.0: Ev(mi.EV_SYN, mi.SYN_REPORT, 0, t)
MOUSE = {mi.EV_KEY: [mi.BTN_LEFT], mi.EV_REL: [mi.REL_X, mi.REL_Y, 8]}


class FakeDev:
    def __init__(self, name="Real Mouse", caps=MOUSE, grab_error=None):
        self.name, self.caps, self.grab_error = name, caps, grab_error
        self.fd, self._w = os.pipe()
        self.queue, self.keys, self.grabbed, self.closed = [], [], False, False
    def capabilities(self): return self.caps
    def input_props(self): return []
    def active_keys(self): return self.keys
    def grab(self):
        if self.grab_error: raise OSError(self.grab_error)
        self.grabbed = True
    def ungrab(self): self.grabbed = False
    def push(self, *events):
        self.queue += events; os.write(self._w, b"x")
    def read(self):
        os.read(self.fd, 100)
        out, self.queue = self.queue, []
        if out == ["unplug"]: raise OSError("no such device")
        return out
    def close(self):
        if not self.closed:
            self.closed = True; os.close(self.fd); os.close(self._w)


class FakeUI:
    def __init__(self): self.writes, self.closed = [], False
    def write(self, *e): self.writes.append(e)
    def syn(self): self.writes.append("syn")
    def close(self): self.closed = True


def wait(condition):
    end = time.time() + 3
    while not condition():
        if time.time() > end: raise AssertionError("timed out")
        time.sleep(0.01)


class Input(unittest.TestCase):
    def engine(self, *devices, system="Linux"):
        self.devs = {f"/dev/input/event{i}": d for i, d in enumerate(devices)}
        self.uis = []
        def make(dev, n):
            self.uis.append(FakeUI()); return self.uis[-1]
        eng = mi.Engine(lambda: list(self.devs), self.devs.__getitem__, make, system)
        self.addCleanup(eng.stop)
        for d in devices: self.addCleanup(d.close)
        return eng

    def source(self):
        dev, ui = FakeDev(), FakeUI()
        self.addCleanup(dev.close)
        src = mi.Source(dev, ui)
        src.try_grab(1.0)
        return src, dev, ui

    def test_only_real_relative_mice_are_taken(self):
        keys = lambda *k: {**MOUSE, mi.EV_KEY: list(k)}
        others = [FakeDev("tasklight-mouse-rel"), FakeDev("tasklight-accel-0"),
                  FakeDev("precise_aim-virtual-mouse"),
                  FakeDev("Combo", keys(mi.BTN_LEFT, mi.KEY_A)),
                  FakeDev("Touchpad", {**MOUSE, mi.EV_ABS: [(mi.ABS_X, None)]}),
                  FakeDev("Keyboard", {mi.EV_KEY: [mi.KEY_A]})]
        for d in others:
            self.addCleanup(d.close)
            self.assertFalse(mi.is_mouse(d), d.name)
        real = FakeDev(); self.addCleanup(real.close)
        self.assertTrue(mi.is_mouse(real))

    def test_buttons_and_wheel_pass_through_unchanged(self):
        src, _, ui = self.source()
        for e in (Ev(mi.EV_KEY, mi.BTN_LEFT, 1), Ev(mi.EV_REL, 8, -1),
                  Ev(mi.EV_REL, mi.REL_X, 3), SYN()):
            src.handle(e, CFG)
        self.assertEqual(ui.writes, [(mi.EV_REL, mi.REL_X, 3), (mi.EV_KEY, mi.BTN_LEFT, 1),
                                     (mi.EV_REL, 8, -1), "syn"])

    def test_no_grab_while_a_button_is_held_and_nothing_is_doubled(self):
        dev, ui = FakeDev(), FakeUI(); self.addCleanup(dev.close)
        src = mi.Source(dev, ui)
        dev.keys = [mi.BTN_LEFT]
        src.try_grab(1.0)
        src.handle(Ev(mi.EV_REL, mi.REL_X, 5), CFG); src.handle(SYN(), CFG)
        self.assertFalse(dev.grabbed)
        self.assertEqual(ui.writes, [])

    def test_held_button_is_released_when_giving_the_mouse_back(self):
        src, dev, ui = self.source()
        src.handle(Ev(mi.EV_KEY, mi.BTN_LEFT, 1), CFG); src.handle(SYN(), CFG)
        src.close()
        self.assertEqual(ui.writes[-2:], [(mi.EV_KEY, mi.BTN_LEFT, 0), "syn"])
        self.assertFalse(dev.grabbed)
        self.assertTrue(ui.closed and dev.closed)

    def test_lost_events_release_buttons_that_are_no_longer_down(self):
        src, dev, ui = self.source()
        src.handle(Ev(mi.EV_KEY, mi.BTN_LEFT, 1), CFG); src.handle(SYN(), CFG)
        src.handle(Ev(mi.EV_SYN, mi.SYN_DROPPED, 0), CFG); src.handle(SYN(), CFG)
        self.assertEqual(ui.writes[-2:], [(mi.EV_KEY, mi.BTN_LEFT, 0), "syn"])

    def test_engine_takes_the_mouse_forwards_and_releases(self):
        dev = FakeDev()
        eng = self.engine(dev)
        self.assertTrue(eng.start())
        wait(lambda: dev.grabbed)
        self.assertIn("Real Mouse", eng.status())
        dev.push(Ev(mi.EV_REL, mi.REL_X, 4), SYN())
        wait(lambda: self.uis[0].writes)
        self.assertEqual(self.uis[0].writes[0], (mi.EV_REL, mi.REL_X, 4))
        eng.stop()
        self.assertFalse(dev.grabbed)
        self.assertEqual(eng.status(), "Off.")

    def test_unplugged_mouse_is_dropped(self):
        dev = FakeDev()
        eng = self.engine(dev)
        eng.start(); wait(lambda: dev.grabbed)
        dev.push("unplug")
        wait(lambda: self.uis[0].closed)
        self.assertTrue(eng.running)

    def test_write_failure_gives_the_mouse_back(self):
        dev = FakeDev()
        eng = self.engine(dev)
        eng.start(); wait(lambda: dev.grabbed)
        def broken(*e): raise OSError("uinput gone")
        self.uis[0].write = broken
        dev.push(Ev(mi.EV_REL, mi.REL_X, 4), SYN())
        wait(lambda: not dev.grabbed)
        wait(lambda: "after an error" in eng.status())
        eng._scan()
        self.assertEqual(len(self.uis), 1)        # not taken over again

    def test_grab_refused_is_reported(self):
        dev = FakeDev(grab_error="busy")
        eng = self.engine(dev)
        eng.start()
        wait(lambda: "Cannot take over" in eng.status())
        self.assertTrue(self.uis[0].closed)

    def test_unsupported_platform_and_no_mouse_are_explained(self):
        eng = self.engine(system="Windows")
        self.assertFalse(eng.start())
        self.assertIn("Linux", eng.status())
        eng = self.engine()
        self.assertFalse(eng.start())
        self.assertIn("No readable mouse", eng.status())

    def test_recorder_listens_to_the_replacement_mouse(self):
        with open(os.path.join(os.path.dirname(mi.__file__), "recorder.py"),
                  encoding="utf-8") as f:
            src = f.read()
        self.assertIn(mi.PREFIX, src)


if __name__ == "__main__":
    unittest.main()
