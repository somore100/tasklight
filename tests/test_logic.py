# TaskLight · tests/test_logic.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""Logic tests. No display, real input, root or network needed.
Run everything with ./test.sh"""
import os, sys, tempfile, time, types, unittest, subprocess, stat
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _FakePyAutoGUI(types.ModuleType):
    """Stands in for pyautogui so no test can move the real mouse."""
    FAILSAFE = PAUSE = 0
    LEFT, RIGHT = "left", "right"
    def __getattr__(self, name):
        if name.startswith("__"): raise AttributeError(name)
        return lambda *a, **k: (1920, 1080) if name == "size" else None

sys.modules["pyautogui"] = _FakePyAutoGUI("pyautogui")
_pynput = types.ModuleType("pynput")
_pynput.keyboard = types.SimpleNamespace(Listener=None)
_pynput.mouse = types.SimpleNamespace(Listener=None, Button=None)
sys.modules["pynput"] = _pynput

import settings, state, injector, player, recorder, presets, network

_tmp = tempfile.mkdtemp(prefix="tasklight-test-")
settings._PATH = os.path.join(_tmp, "settings.json")   # never touch real settings
settings._data = dict(settings.DEFAULTS)


class Playback(unittest.TestCase):
    def play(self, events, loop=1):
        calls = []
        settings._data.update(human_enabled=False, dup_enabled=False)
        state.events, state.start_pos = events, (0, 0)
        state.stop_flag = state.quit_flag = False
        fakes = {n: (lambda *a, n=n: calls.append((n,) + a)) for n in
                 ("move", "mouse_down", "mouse_up", "release_all", "rel_move", "rel_button")}
        with mock.patch.multiple(injector, **fakes):
            player.play(loop=loop)
        return calls

    def test_drag_holds_the_button_while_moving(self):
        calls = self.play([("click", 10, 10, "left", True, 1.00), ("move", 20, 20, 1.01),
                           ("move", 30, 30, 1.02), ("click", 30, 30, "left", False, 1.03)])
        names = [c[0] for c in calls]
        self.assertEqual((names.count("mouse_down"), names.count("mouse_up")), (1, 1))
        held = calls[names.index("mouse_down") + 1:names.index("mouse_up")]
        self.assertIn(("move", 20, 20), held)
        self.assertIn(("move", 30, 30), held)

    def test_unreleased_press_is_released_each_loop(self):
        calls = self.play([("click", 1, 1, "left", True, 1.0)], loop=2)
        self.assertEqual([c[0] for c in calls if c[0].startswith("mouse")],
                         ["mouse_down", "mouse_up"] * 2)

    def test_game_recording_never_returns_to_start(self):
        calls = self.play([("rmove", 5, -3, 1.0), ("rclick", "left", True, 1.01),
                           ("rclick", "left", False, 1.02)])
        self.assertNotIn("move", [c[0] for c in calls])
        self.assertIn(("rel_move", 5, -3), calls)


class Trimming(unittest.TestCase):
    def test_stop_button_click_is_removed(self):
        now = time.time()
        ev = [("click", 1, 1, "left", True, now - 9), ("click", 1, 1, "left", False, now - 8.9),
              ("click", 5, 5, "left", True, now - .2), ("click", 5, 5, "left", False, now - .1)]
        recorder.trim_stop_click(ev)
        self.assertEqual(len(ev), 2)

    def test_stop_key_combo_is_removed(self):
        now = time.time()
        ev = [("key_down", "w", now - 9), ("key_up", "w", now - 8),
              ("key_down", "ctrl_l", now - .3), ("key_down", "\x0f", now - .2)]
        recorder.trim_stop_hotkey(ev, "ctrl+o")
        self.assertEqual(len(ev), 2)


class AbsoluteMouse(unittest.TestCase):
    def test_repeated_target_still_sends_an_event(self):
        written = []
        dev = types.SimpleNamespace(write=lambda t, c, v: written.append((c, v)),
                                    syn=lambda: written.append("syn"))
        evdev = types.ModuleType("evdev")
        evdev.ecodes = types.SimpleNamespace(EV_ABS=3, ABS_X=0, ABS_Y=1)
        with mock.patch.dict(sys.modules, {"evdev": evdev}), \
             mock.patch.multiple(injector, _uinput_abs=dev, _abs_last=(0, 0),
                                 screen_size=lambda: (1920, 1080)):
            injector._abs_move(0, 0)
        self.assertEqual(written.count("syn"), 2)


class Files(unittest.TestCase):
    def test_bad_presets_are_rejected(self):
        for bad in ([["move", 1]], [["boom", 1, 2, 3]], "x", [["move", "a", 2, 0.1]]):
            with self.assertRaises(ValueError):
                presets._list_to_events(bad)

    def test_preset_round_trip_and_permissions(self):
        events = [("move", 1, 2, 0.1), ("rclick", "left", True, 0.2)]
        for save in (presets.save_json, presets.save_gz):
            path = save("t", events, _tmp)[0]
            self.assertEqual(presets.load_file(path), events)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)


class NetworkHelper(unittest.TestCase):
    """The root helper must refuse bad input (run unprivileged here)."""
    def test_rejects_bad_arguments(self):
        helper = os.path.join(_tmp, "helper.py")
        with open(helper, "w") as f:
            f.write(network._HELPER_SRC)
        for args in (["clear", "../etc"], ["block", "nonexistent0"], ["bogus"],
                     ["limit", "lo", "99999", "1", "0"], ["limit", "lo", "50", "5", "1;id"]):
            r = subprocess.run([sys.executable, "-I", helper] + args, capture_output=True)
            self.assertEqual(r.returncode, 2, args)


if __name__ == "__main__":
    unittest.main()
