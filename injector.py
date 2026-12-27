# TaskLight · injector.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
injector.py
───────────
Mouse:    selectable backend (setting "mouse_mode"):
            pyautogui  – X11 / Windows / macOS (default there)
            absolute   – uinput absolute pointer, works on native Wayland
            relative   – uinput relative pointer, works on native Wayland
            auto       – pyautogui, except absolute on Wayland sessions
Keyboard: evdev/uinput if available (game raw input), pyautogui fallback

The uinput mouse backends need write access to /dev/uinput. Wayland gives
no way to read the cursor position, so they track it internally.
"""
import sys
import time, platform, os, shutil, subprocess
import pyautogui
import settings
import logging

log = logging.getLogger("tasklight.injector")

PLATFORM   = platform.system().lower()
KB_BACKEND = "pyautogui"   # "evdev" | "pyautogui"
MOUSE_BACKEND = "pyautogui"  # "pyautogui" | "absolute" | "relative"
MOUSE_NOTE    = ""           # why the chosen mode was not used, if it wasn't

MOUSE_MODES = ("auto", "absolute", "relative", "pyautogui")
_ABS_MAX = 32767

_uinput_keyboard = None
_uinput_abs = None
_uinput_rel = None
_pos = None          # tracked cursor position (uinput backends only)
_abs_last = (0, 0)   # last raw value written to the absolute device
_calibrated = False  # relative backend: cursor known to be at _pos

pyautogui.FAILSAFE = False
pyautogui.PAUSE    = 0


def setup():
    global KB_BACKEND, _uinput_keyboard

    if PLATFORM != "linux":
        KB_BACKEND = "pyautogui"
        apply_mouse_mode()
        return

    try:
        import evdev
        from evdev import UInput, ecodes as e

        key_cap = {e.EV_KEY: list(range(1, 256))}
        _uinput_keyboard = UInput(key_cap, name="tasklight-keyboard", version=0x3)
        KB_BACKEND = "evdev"

    except Exception:
        KB_BACKEND = "pyautogui"

    apply_mouse_mode()


def get_backend():
    return f"mouse={MOUSE_BACKEND} kb={KB_BACKEND}"


# ── mouse backend selection ───────────────────────────────────────────────────

def _session_is_wayland():
    if PLATFORM != "linux": return False
    xdg = os.environ.get("XDG_SESSION_TYPE", "").lower()
    return xdg == "wayland" or (not xdg and bool(os.environ.get("WAYLAND_DISPLAY")))

def screen_size():
    """Desktop size used to scale absolute moves. Settings override, else pyautogui."""
    try:
        w, h = int(settings.get("screen_w") or 0), int(settings.get("screen_h") or 0)
    except (TypeError, ValueError):
        w = h = 0
    if w > 0 and h > 0: return w, h
    try:
        w, h = pyautogui.size()
        return int(w), int(h)
    except Exception:
        return 1920, 1080

def _close_mouse_devices():
    global _uinput_abs, _uinput_rel
    for dev in (_uinput_abs, _uinput_rel):
        if dev:
            try: dev.close()
            except: pass
    _uinput_abs = _uinput_rel = None

def _open_abs():
    global _uinput_abs
    from evdev import UInput, AbsInfo, ecodes as e
    cap = {
        e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT],
        e.EV_ABS: [(e.ABS_X, AbsInfo(0, 0, _ABS_MAX, 0, 0, 0)),
                   (e.ABS_Y, AbsInfo(0, 0, _ABS_MAX, 0, 0, 0))],
    }
    _uinput_abs = UInput(cap, name="tasklight-mouse-abs", version=0x3)
    global _abs_last
    _abs_last = (0, 0)   # a new device reports 0,0

def _open_rel():
    global _uinput_rel
    from evdev import UInput, ecodes as e
    cap = {
        e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT],
        e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL],
    }
    _uinput_rel = UInput(cap, name="tasklight-mouse-rel", version=0x3)

def apply_mouse_mode():
    """(Re)select the mouse backend from the "mouse_mode" setting.
    Falls back to pyautogui, recording why in MOUSE_NOTE, if uinput is unusable."""
    global MOUSE_BACKEND, MOUSE_NOTE, _pos, _calibrated
    mode = settings.get("mouse_mode")
    if mode not in MOUSE_MODES: mode = "auto"
    if mode == "auto":
        mode = "absolute" if _session_is_wayland() else "pyautogui"

    _close_mouse_devices()
    _pos, _calibrated = None, False
    MOUSE_NOTE = ""

    if mode != "pyautogui":
        if PLATFORM != "linux":
            MOUSE_NOTE = "uinput mouse is Linux-only"
            mode = "pyautogui"
        else:
            try:
                _open_abs() if mode == "absolute" else _open_rel()
                time.sleep(0.15)   # let the compositor pick up the new device
            except Exception as ex:
                MOUSE_NOTE = (f"can't open /dev/uinput ({ex}) — add your user to the "
                              "'input' group or add a udev rule, then restart")
                mode = "pyautogui"
    MOUSE_BACKEND = mode
    log.info("mouse backend=%s keyboard backend=%s screen=%s %s",
             mode, KB_BACKEND, screen_size(), MOUSE_NOTE)
    return MOUSE_BACKEND


# ── key mapping ───────────────────────────────────────────────────────────────

_KEY_MAP = {
    **{c: f"KEY_{c.upper()}" for c in "abcdefghijklmnopqrstuvwxyz"},
    **{str(n): f"KEY_{n}" for n in range(10)},
    "space":      "KEY_SPACE",    " ":           "KEY_SPACE",
    "enter":      "KEY_ENTER",    "return":      "KEY_ENTER",
    "shift":      "KEY_LEFTSHIFT","lshift":      "KEY_LEFTSHIFT",
    "rshift":     "KEY_RIGHTSHIFT",
    "ctrl":       "KEY_LEFTCTRL", "lctrl":       "KEY_LEFTCTRL",
    "rctrl":      "KEY_RIGHTCTRL",
    "alt":        "KEY_LEFTALT",  "lalt":        "KEY_LEFTALT",
    "ralt":       "KEY_RIGHTALT",
    "tab":        "KEY_TAB",      "escape":      "KEY_ESC",
    "esc":        "KEY_ESC",      "backspace":   "KEY_BACKSPACE",
    "delete":     "KEY_DELETE",   "up":          "KEY_UP",
    "down":       "KEY_DOWN",     "left":        "KEY_LEFT",
    "right":      "KEY_RIGHT",    "home":        "KEY_HOME",
    "end":        "KEY_END",      "pageup":      "KEY_PAGEUP",
    "pagedown":   "KEY_PAGEDOWN", "capslock":    "KEY_CAPSLOCK",
    **{f"f{n}": f"KEY_F{n}" for n in range(1, 13)},
    # numpad
    **{f"num{n}": f"KEY_KP{n}" for n in range(10)},
    "numplus":  "KEY_KPPLUS",   "numminus": "KEY_KPMINUS",
    "numstar":  "KEY_KPASTERISK","numslash": "KEY_KPSLASH",
    "numdot":   "KEY_KPDOT",    "numenter": "KEY_KPENTER",
    "numlock":  "KEY_NUMLOCK",
    # names pynput gives the recorder
    "ctrl_l": "KEY_LEFTCTRL",   "ctrl_r": "KEY_RIGHTCTRL",
    "shift_l": "KEY_LEFTSHIFT", "shift_r": "KEY_RIGHTSHIFT",
    "alt_l": "KEY_LEFTALT",     "alt_r": "KEY_RIGHTALT",   "alt_gr": "KEY_RIGHTALT",
    "cmd": "KEY_LEFTMETA",      "cmd_r": "KEY_RIGHTMETA",
    "page_up": "KEY_PAGEUP",    "page_down": "KEY_PAGEDOWN", "caps_lock": "KEY_CAPSLOCK",
    "key.space":    "KEY_SPACE",   "key.enter":   "KEY_ENTER",
    "key.tab":      "KEY_TAB",     "key.shift":   "KEY_LEFTSHIFT",
    "key.ctrl":     "KEY_LEFTCTRL","key.alt":     "KEY_LEFTALT",
    "key.esc":      "KEY_ESC",     "key.backspace":"KEY_BACKSPACE",
    "key.delete":   "KEY_DELETE",  "key.up":      "KEY_UP",
    "key.down":     "KEY_DOWN",    "key.left":    "KEY_LEFT",
    "key.right":    "KEY_RIGHT",   "key.caps_lock":"KEY_CAPSLOCK",
    **{f"key.f{n}": f"KEY_F{n}" for n in range(1, 13)},
}

def _ekc(name):
    try:
        from evdev import ecodes as e
        name   = str(name).lower().strip()
        mapped = _KEY_MAP.get(name, f"KEY_{name.upper()}")
        return getattr(e, mapped, None)
    except: return None


# ── mouse ─────────────────────────────────────────────────────────────────────

def _btn_code(button):
    from evdev import ecodes as e
    return e.BTN_RIGHT if button == "right" else e.BTN_LEFT

def _dev():
    return _uinput_abs if MOUSE_BACKEND == "absolute" else _uinput_rel

_warned = set()

def _warn_once(what, ex):
    """Injection runs hundreds of times a second: report each failure once."""
    if what not in _warned:
        _warned.add(what)
        log.warning("%s failed: %s", what, ex)

def position():
    """Current cursor position, or None when it can't be known
    (uinput backends before the first injected move)."""
    if MOUSE_BACKEND == "pyautogui":
        try:
            p = pyautogui.position()
            return int(p[0]), int(p[1])
        except: return None
    return _pos if (MOUSE_BACKEND == "absolute" or _calibrated) else None

def _abs_move(x, y):
    from evdev import ecodes as e
    w, h = screen_size()
    ax = max(0, min(_ABS_MAX, int(x * _ABS_MAX / max(1, w - 1))))
    ay = max(0, min(_ABS_MAX, int(y * _ABS_MAX / max(1, h - 1))))
    global _abs_last
    if (ax, ay) == _abs_last:
        # The kernel drops absolute events that repeat the device's current
        # value, so the cursor would not move back if the real mouse had moved
        # it meanwhile (and a move to 0,0 on a new device did nothing at all).
        # Step one unit aside first.
        _uinput_abs.write(e.EV_ABS, e.ABS_X, ax - 1 if ax else ax + 1)
        _uinput_abs.syn()
    _uinput_abs.write(e.EV_ABS, e.ABS_X, ax)
    _uinput_abs.write(e.EV_ABS, e.ABS_Y, ay)
    _uinput_abs.syn()
    _abs_last = (ax, ay)

def _rel_by(dx, dy):
    """Send a relative move in small chunks so pointer acceleration stays tame."""
    from evdev import ecodes as e
    try: scale = float(settings.get("rel_scale") or 1.0)
    except (TypeError, ValueError): scale = 1.0
    dx, dy = dx * scale, dy * scale
    n = max(1, int(max(abs(dx), abs(dy)) // 40) + 1)
    sent_x = sent_y = 0
    for i in range(1, n + 1):
        cx, cy = int(round(dx * i / n)) - sent_x, int(round(dy * i / n)) - sent_y
        sent_x += cx; sent_y += cy
        if cx: _uinput_rel.write(e.EV_REL, e.REL_X, cx)
        if cy: _uinput_rel.write(e.EV_REL, e.REL_Y, cy)
        _uinput_rel.syn()
        if n > 1: time.sleep(0.001)

# Never the top-left corner: on GNOME and KDE that is a hot corner, and putting
# the pointer there opens the workspace overview.

def _slam_bottom_right(dev):
    from evdev import ecodes as e
    for _ in range(max(screen_size()) // 400 + 3):
        dev.write(e.EV_REL, e.REL_X, 400)
        dev.write(e.EV_REL, e.REL_Y, 400)
        dev.syn()
        time.sleep(0.002)

def recalibrate():
    """Relative backend: slam the cursor into the bottom-right corner so the
    tracked position is exact again."""
    global _pos, _calibrated
    if MOUSE_BACKEND != "relative" or not _uinput_rel: return
    _slam_bottom_right(_uinput_rel)
    w, h = screen_size()
    _pos, _calibrated = (w - 1, h - 1), True

def park_cursor():
    """Put the cursor somewhere known (used before Wayland recording) and return
    where: the screen centre, or the bottom-right corner without absolute moves."""
    w, h = screen_size()
    if MOUSE_BACKEND == "absolute" and _uinput_abs:
        move(w // 2, h // 2)
        return w // 2, h // 2
    if MOUSE_BACKEND == "relative" and _uinput_rel:
        recalibrate()
    else:
        try:
            from evdev import UInput, ecodes as e
            dev = UInput({e.EV_KEY: [e.BTN_LEFT], e.EV_REL: [e.REL_X, e.REL_Y]},
                         name="tasklight-park", version=0x3)
            time.sleep(0.15)
            _slam_bottom_right(dev)
            dev.close()
        except Exception as ex:
            _warn_once("park", ex)
    return w - 1, h - 1

def move(x, y):
    global _pos
    x, y = int(x), int(y)
    try:
        if MOUSE_BACKEND == "pyautogui":
            pyautogui.moveTo(x, y, duration=0)
        elif MOUSE_BACKEND == "absolute":
            _abs_move(x, y); _pos = (x, y)
        else:
            if not _calibrated: recalibrate()
            _rel_by(x - _pos[0], y - _pos[1]); _pos = (x, y)
    except Exception as ex:
        _warn_once("move", ex)

def move_smooth(tx, ty, steps=8):
    p = position()
    sx, sy = p if p else (tx, ty)
    for i in range(1, steps + 1):
        t = i / steps
        move(int(sx + (tx-sx)*t), int(sy + (ty-sy)*t))
        time.sleep(0.008)

# what we pressed through the pyautogui/XTest path. On GNOME Wayland any XTest
# call from an XWayland client pops the "Remote Desktop" permission dialog, so
# release_all() must only touch inputs that are actually held.
_held_keys = set()
_held_btns = set()

def _button(x, y, button, down):
    """x/y None → click in place without moving (needed on Wayland, where the
    real cursor position can't be read)."""
    if MOUSE_BACKEND == "pyautogui":
        btn = pyautogui.RIGHT if button == "right" else pyautogui.LEFT
        kw = {} if x is None else {"x": int(x), "y": int(y)}
        (_held_btns.add if down else _held_btns.discard)(button)
        try: (pyautogui.mouseDown if down else pyautogui.mouseUp)(button=btn, **kw)
        except: pass
        return
    try:
        dev = _dev()
        dev.write(__import__("evdev").ecodes.EV_KEY, _btn_code(button), 1 if down else 0)
        dev.syn()
    except: pass

def mouse_down(x, y, button="left"):
    if x is not None:
        move(x, y)
        time.sleep(0.008)
    _button(x, y, button, True)

def mouse_up(x, y, button="left"):
    _button(x, y, button, False)

def click(x, y, button="left", hold_s=0.05):
    mouse_down(x, y, button)
    if hold_s > 0: time.sleep(hold_s)
    mouse_up(x, y, button)


# ── keyboard ──────────────────────────────────────────────────────────────────

def _pa_name(name):
    """pynput's key names, as pyautogui spells them (Windows, macOS, X11)."""
    meta = "command" if sys.platform == "darwin" else "win"
    return {"cmd": meta, "cmd_r": meta, "alt_gr": "altright", "page_up": "pageup",
            "page_down": "pagedown", "caps_lock": "capslock", "ctrl_l": "ctrlleft",
            "ctrl_r": "ctrlright", "shift_l": "shiftleft", "shift_r": "shiftright",
            "alt_l": "altleft", "alt_r": "altright"}.get(str(name), str(name))

def key_down(name):
    if KB_BACKEND == "evdev" and _uinput_keyboard:
        try:
            from evdev import ecodes as e
            code = _ekc(name)
            if code is not None:
                _uinput_keyboard.write(e.EV_KEY, code, 1)
                _uinput_keyboard.syn()
                return
        except: pass
    _held_keys.add(_pa_name(name))
    try: pyautogui.keyDown(_pa_name(name))
    except: pass

def key_up(name):
    if KB_BACKEND == "evdev" and _uinput_keyboard:
        try:
            from evdev import ecodes as e
            code = _ekc(name)
            if code is not None:
                _uinput_keyboard.write(e.EV_KEY, code, 0)
                _uinput_keyboard.syn()
                return
        except: pass
    _held_keys.discard(_pa_name(name))
    try: pyautogui.keyUp(_pa_name(name))
    except: pass

def key_press(name, hold_s=0.05):
    key_down(name)
    if hold_s > 0: time.sleep(hold_s)
    key_up(name)


# US-layout keys for characters that are not a letter or digit: (plain, with Shift)
_PUNCT = {"minus": "-_", "equal": "=+", "leftbrace": "[{", "rightbrace": "]}",
          "backslash": "\\|", "semicolon": ";:", "apostrophe": "'\"", "grave": "`~",
          "comma": ",<", "dot": ".>", "slash": "/?"}
_CHAR_KEYS = {" ": ("space", False), "\n": ("enter", False), "\t": ("tab", False),
              **{c: (c, False) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
              **{c.upper(): (c, True) for c in "abcdefghijklmnopqrstuvwxyz"},
              **{c: (str(n), True) for n, c in enumerate(")!@#$%^&*(")},
              **{c: (key, bool(i)) for key, pair in _PUNCT.items() for i, c in enumerate(pair)}}

# letters and digits that sit on the same key in the Latin layouts people use
# (y and z swap, and punctuation moves), so they can be typed without the clipboard
_SAFE = set("abcdefghijklmnopqrstuvwxABCDEFGHIJKLMNOPQRSTUVWX0123456789 ")

def set_clipboard(text):
    """True if the text is now on the clipboard."""
    try:
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
            env = dict(os.environ)          # a packaged build changes the library path
            if "LD_LIBRARY_PATH_ORIG" in env: env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
            # wl-copy stays behind to serve the text: give it no pipe to hold open
            subprocess.run(["wl-copy"], input=text.encode("utf-8"), env=env, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        else:
            import pyperclip
            pyperclip.copy(text)
        return True
    except Exception as ex:
        _warn_once("clipboard", ex)
        return False

def type_text(text, terminal=False, stopped=lambda: False, gap_s=0.02):
    """Enter pretyped text in the focused window; a final newline presses Enter.
    Plain words are typed as keys. Anything else is pasted, so every language and
    keyboard layout comes out right; terminals paste with Ctrl+Shift+V."""
    body, enter = text.removesuffix("\n"), text.endswith("\n")
    if stopped():
        return
    if set(body) <= _SAFE or not set_clipboard(body):
        _type_keys(body, stopped, gap_s)
    else:
        time.sleep(0.15)                    # let the clipboard reach the other app
        keys = ["ctrl", "shift", "v"] if terminal else ["ctrl", "v"]
        for key in keys: key_down(key)
        time.sleep(gap_s)
        for key in reversed(keys): key_up(key)
        time.sleep(0.1)                     # pasted before Enter, or the next copy
    if enter and not stopped():
        key_press("enter", hold_s=gap_s)

def _type_keys(text, stopped, gap_s):
    """One key at a time. The fallback without a clipboard too: with evdev the
    keys are a US keyboard's, and characters it doesn't have are skipped."""
    skipped = 0
    for char in text:
        if stopped():
            break
        if KB_BACKEND == "evdev" and _uinput_keyboard:
            if char not in _CHAR_KEYS:
                skipped += 1
                continue
            key, shift = _CHAR_KEYS[char]
            if shift: key_down("shift")
            key_press(key, hold_s=gap_s)
            if shift: key_up("shift")
        else:
            try: pyautogui.write(char)
            except Exception as ex: _warn_once("type", ex)
        time.sleep(gap_s)
    if skipped:
        log.warning("%d character(s) could not be typed", skipped)


# ── release all held keys ─────────────────────────────────────────────────────

def release_all():
    """Release everything — called on stop."""
    if KB_BACKEND == "evdev" and _uinput_keyboard:
        try:
            from evdev import ecodes as e
            for code in range(1, 256):
                try: _uinput_keyboard.write(e.EV_KEY, code, 0)
                except: pass
            _uinput_keyboard.syn()
        except: pass
    # release only what is actually held (no needless XTest calls)
    for k in list(_held_keys):
        try: pyautogui.keyUp(k)
        except: pass
        _held_keys.discard(k)
    if _uinput_rel is not None:
        for btn in ("left", "right"):
            try: rel_button(btn, False)
            except Exception: pass
    if MOUSE_BACKEND == "pyautogui":
        for btn in list(_held_btns):
            _button(None, None, btn, False)
    else:
        for btn in ("left", "right"):   # uinput: harmless, no portal involved
            _button(None, None, btn, False)


def check_access():
    """Report which input routes are usable right now. Returns list of
    (label, ok, hint)."""
    import glob
    out = []
    readable = [p for p in glob.glob("/dev/input/event*") if os.access(p, os.R_OK)]
    out.append(("Read keyboard/mouse (/dev/input)", bool(readable),
                "" if readable else "add your user to the 'input' group, then log out/in"))
    ui = os.access("/dev/uinput", os.W_OK)
    out.append(("Inject input (/dev/uinput)", ui,
                "" if ui else "needs a udev rule or the 'input' group (see BUILD_README.md)"))
    return out

def request_x11_access():
    """Deliberately make one harmless XTest call so a Wayland desktop shows its
    'Remote Desktop' permission prompt now (instead of at some random moment).
    Returns (ok, message)."""
    try:
        pyautogui.keyUp("shift")   # releasing an unheld key changes nothing
        return True, "Done. If your desktop asked for permission, allow it; otherwise none is needed."
    except Exception as e:
        return False, f"X11 input path unavailable: {e}"

def _rel_dev():
    """Relative uinput device, opened on demand (used by delta playback)."""
    if _uinput_rel is None:
        _open_rel(); time.sleep(0.15)
    return _uinput_rel

def rel_move(dx, dy):
    """Raw relative movement exactly as recorded (no rel_scale, no position
    tracking). For games that lock/hide the pointer."""
    from evdev import ecodes as e
    dev = _rel_dev()
    dx, dy = int(dx), int(dy)
    n = max(1, max(abs(dx), abs(dy)) // 60 + 1)
    sx = sy = 0
    for i in range(1, n + 1):
        cx, cy = round(dx * i / n) - sx, round(dy * i / n) - sy
        sx += cx; sy += cy
        if cx: dev.write(e.EV_REL, e.REL_X, cx)
        if cy: dev.write(e.EV_REL, e.REL_Y, cy)
        dev.syn()
        if n > 1: time.sleep(0.001)

def rel_button(button, down):
    from evdev import ecodes as e
    dev = _rel_dev()
    dev.write(e.EV_KEY, _btn_code(button), 1 if down else 0)
    dev.syn()

def close():
    release_all()
    global _uinput_keyboard
    if _uinput_keyboard:
        try: _uinput_keyboard.close()
        except: pass
        _uinput_keyboard = None
    _close_mouse_devices()

def reset():
    """Release all inputs. Don't recreate devices — avoids double cursor."""
    release_all()
