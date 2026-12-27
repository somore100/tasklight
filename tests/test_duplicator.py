# TaskLight · tests/test_duplicator.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""Click duplicator: which mice it listens to, and that switching it off stops it."""
import os, sys, types, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    import pyautogui                                    # noqa: F401
except Exception:                                       # no display / not installed
    sys.modules["pyautogui"] = types.SimpleNamespace(PAUSE=0)
import duplicator, settings


class Dev:
    def __init__(self, name, keys=(272, 273)):
        self.name, self._keys, self.fd = name, list(keys), 0
    def capabilities(self): return {1: self._keys}
    def close(self): pass


class Devices(unittest.TestCase):
    def test_real_and_acceleration_mice_only(self):
        for name, wanted in (("Logitech Mouse", True), ("tasklight-accel-1", True),
                             ("tasklight-mouse-abs", False), ("tasklight-mouse-rel", False),
                             ("precise_aim virtual mouse", False)):
            self.assertEqual(duplicator._is_real_mouse(Dev(name)), wanted, name)
        self.assertFalse(duplicator._is_real_mouse(Dev("Keyboard", keys=(30,))))

    def test_reports_releases_of_left_and_right_only(self):
        got = []
        listener = duplicator._EvdevClicks.__new__(duplicator._EvdevClicks)
        listener._on_release = got.append
        for code, value in ((272, 1), (272, 0), (273, 0), (274, 0), (30, 0)):
            listener.handle(types.SimpleNamespace(type=1, code=code, value=value))
        self.assertEqual(got, ["left", "right"])


class SwitchedOff(unittest.TestCase):
    def setUp(self):
        self.clicks = []
        fake = types.SimpleNamespace(
            mouse_down=lambda x, y, b: self.clicks.append((x, y, b)),
            mouse_up=lambda x, y, b: None)
        patch = mock.patch.dict(sys.modules, {"injector": fake})
        patch.start(); self.addCleanup(patch.stop)

    def test_clicks_in_place(self):
        duplicator._fire_extras(None, None, 2, 60, "even", True, "left")
        self.assertEqual(self.clicks, [(None, None, "left")] * 2)

    def test_nothing_fires_once_switched_off(self):
        duplicator._fire_extras(None, None, 4, 60, "random", False, live=lambda: False)
        self.assertEqual(self.clicks, [])
        self.assertFalse(duplicator.dup_state._firing)

    def test_disabled_setting_blocks_solo(self):
        with mock.patch.object(settings, "get", {"dup_enabled": False}.get), \
             mock.patch.object(duplicator.dup_state, "solo_active", True), \
             mock.patch.object(duplicator.threading, "Thread") as thread:
            duplicator._solo_click(None, None, "left")
        thread.assert_not_called()


if __name__ == "__main__":
    unittest.main()
