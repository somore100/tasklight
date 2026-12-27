# TaskLight · duplicator.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
duplicator.py — Click Duplicator
Fires N extra clicks within the gap after a real click.

On Linux the real clicks are read from the kernel (evdev): under Wayland pynput
only sees clicks on XWayland windows, so it would miss most other apps.
"""
import logging, platform, select, time, random, threading
import pyautogui, state, settings

pyautogui.PAUSE = 0

log = logging.getLogger("tasklight.duplicator")
RESCAN = 2.0       # s between looks for new or vanished mice

class DupState:
    solo_active  = False
    _listener    = None
    _firing      = False   # guard: only one fire thread at a time

dup_state = DupState()

def _fire_extras(x, y, count, gap_ms, mode, use_jitter, button="left", live=None):
    """x/y None → click wherever the pointer is. `live()` turning False (the
    duplicator was switched off) drops the clicks still waiting."""
    if dup_state._firing: return   # already firing, skip this one
    dup_state._firing = True
    try:
        if count <= 0 or gap_ms <= 0: return
        count  = min(count, 4)      # hard cap at 4
        gap_s  = gap_ms / 1000.0

        if mode == "even":
            delays = [gap_s / (count+1) * (i+1) for i in range(count)]
        else:
            delays = sorted(random.uniform(0.03, max(0.031, gap_s * 0.85))
                            for _ in range(count))

        last = 0.0
        for d in delays:
            if state.stop_flag or state.quit_flag: break
            wait = d - last
            if wait > 0: time.sleep(wait)
            last = d
            if live is not None and not live(): break

            cx, cy = x, y
            if use_jitter and x is not None:
                try:
                    import humanizer
                    cx, cy = humanizer.addon_jitter(x, y)
                except: pass

            try:
                import injector
                if button == "both":
                    btn = "left" if int(time.time()*1000) % 2 == 0 else "right"
                else:
                    btn = button
                at = (None, None) if cx is None else (int(cx), int(cy))
                injector.mouse_down(*at, btn)
                time.sleep(random.uniform(0.02, 0.06))
                injector.mouse_up(*at, btn)
            except Exception: pass
    finally:
        dup_state._firing = False


def addon_duplicate(x, y, button="left", after_delay_ms=None):
    if dup_state._firing: return   # don't stack
    count  = int(settings.get("dup_count") or 1)
    gap_ms = float(after_delay_ms or settings.get("dup_gap_ms") or 80)
    mode   = settings.get("dup_mode") or "random"
    jitter = settings.get("dup_use_jitter") or False
    btn    = settings.get("dup_button") or "same"
    if btn == "same": btn = button

    threading.Thread(
        target=_fire_extras,
        args=(x, y, count, gap_ms, mode, jitter, btn,
              lambda: bool(settings.get("dup_enabled"))),
        daemon=True
    ).start()


def _solo_live():
    return dup_state.solo_active and bool(settings.get("dup_enabled"))


def _solo_click(x, y, button):
    """One real click happened; fire the extras."""
    if not _solo_live() or dup_state._firing: return
    count  = int(settings.get("dup_count") or 1)
    gap_ms = float(settings.get("dup_gap_ms") or 80)
    mode   = settings.get("dup_mode") or "random"
    jitter = settings.get("dup_use_jitter") or False
    btn_s  = settings.get("dup_button") or "same"
    btn    = button if btn_s == "same" else btn_s
    threading.Thread(
        target=_fire_extras,
        args=(x, y, count, gap_ms, mode, jitter, btn, _solo_live),
        daemon=True
    ).start()


def _is_real_mouse(dev):
    name = dev.name or ""
    # our injected clicks must not count; the acceleration mouse carries the
    # user's own clicks while it has the real one grabbed, so it does
    if name.startswith(("tasklight-", "precise_aim")) and \
            not name.startswith("tasklight-accel-"):
        return False
    return 272 in dev.capabilities().get(1, [])        # EV_KEY, BTN_LEFT


class _EvdevClicks:
    """Calls on_release("left"/"right") for every real click, in any window."""
    BUTTONS = {272: "left", 273: "right"}

    def __init__(self, on_release, list_paths=None, open_device=None):
        import evdev
        self._on_release = on_release
        self._list_paths = list_paths or evdev.list_devices
        self._open_device = open_device or evdev.InputDevice
        self._devices = {}              # path → device
        self._stop = threading.Event()

    def _scan(self):
        paths = set(self._list_paths())
        for path in set(self._devices) - paths:
            self._drop(path)
        for path in paths - set(self._devices):
            try:
                dev = self._open_device(path)
                if _is_real_mouse(dev): self._devices[path] = dev
                else: dev.close()
            except Exception:
                continue

    def _drop(self, path):
        dev = self._devices.pop(path, None)
        try: dev.close()
        except Exception: pass

    def start(self):
        """False if no mouse can be read."""
        self._scan()
        if not self._devices: return False
        threading.Thread(target=self._loop, daemon=True).start()
        return True

    def stop(self):
        self._stop.set()

    def handle(self, event):
        # on release, so the extras don't land while the button is still held
        if event.type == 1 and event.value == 0 and event.code in self.BUTTONS:
            self._on_release(self.BUTTONS[event.code])

    def _loop(self):
        next_scan = time.monotonic() + RESCAN
        while not self._stop.is_set():
            if time.monotonic() >= next_scan:
                self._scan()
                next_scan = time.monotonic() + RESCAN
            by_fd = {d.fd: (path, d) for path, d in self._devices.items()}
            if not by_fd:
                self._stop.wait(0.1); continue
            try:
                ready = select.select(list(by_fd), [], [], 0.1)[0]
            except (OSError, ValueError):
                self._scan(); continue
            for fd in ready:
                path, dev = by_fd[fd]
                try:
                    for event in dev.read():
                        if not self._stop.is_set(): self.handle(event)
                except OSError:          # unplugged
                    self._drop(path)
        for path in list(self._devices):
            self._drop(path)


def _evdev_listener():
    if platform.system() != "Linux": return None
    try:
        listener = _EvdevClicks(lambda button: _solo_click(None, None, button))
        return listener if listener.start() else None
    except Exception as ex:
        log.warning("cannot read the mouse through evdev: %s", ex)
        return None


def start_solo():
    if dup_state.solo_active: return
    dup_state.solo_active = True
    dup_state._listener = _evdev_listener()
    if dup_state._listener:
        log.info("solo duplicator on (evdev)")
        return

    from pynput import mouse as _m

    def on_click(x, y, button, pressed):
        if not dup_state.solo_active: return False
        if pressed: _solo_click(x, y, button.name)

    dup_state._listener = _m.Listener(on_click=on_click)
    dup_state._listener.daemon = True
    dup_state._listener.start()
    log.info("solo duplicator on (pynput)")


def stop_solo():
    dup_state.solo_active = False
    if dup_state._listener:
        try: dup_state._listener.stop()
        except: pass
        dup_state._listener = None


def toggle_solo():
    if dup_state.solo_active: stop_solo()
    else: start_solo()
