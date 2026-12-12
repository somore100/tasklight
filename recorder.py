from pynput import mouse, keyboard
import time, threading, select, state, settings, injector

def _is_hotkey(key_name):
    hks = [
        settings.get("hk_record"), settings.get("hk_play"),
        settings.get("hk_stop"),   settings.get("hk_quit"),
        settings.get("hk_jitter_solo"), settings.get("hk_clicker_solo"),
        settings.get("hk_net_blocker"), settings.get("hk_dup_solo"),
    ]
    return str(key_name).lower().strip() in [str(h).lower().strip() for h in hks if h]

class _EvdevMouseListener:
    """Mouse recorder for native Wayland, where pynput only sees XWayland
    windows. Reads kernel events from every real pointer device and tracks the
    cursor itself, since Wayland won't report its position. Deltas are raw
    counts, so results are exact only with a flat pointer-acceleration profile."""

    def __init__(self, on_move, on_click, start_pos, on_delta=None):
        self._on_move, self._on_click = on_move, on_click
        self._on_delta = on_delta   # set → raw delta mode (no position tracking)
        self._x, self._y = start_pos
        self._running = False
        self._devices = []

    @staticmethod
    def _open_devices():
        import evdev
        from evdev import ecodes as e
        out = []
        for path in evdev.list_devices():
            try:
                dev = evdev.InputDevice(path)
                caps = dev.capabilities()
                keys = caps.get(e.EV_KEY, [])
                rel  = caps.get(e.EV_REL, [])
                absl = [c for c, _ in caps.get(e.EV_ABS, [])]
                pointer = e.BTN_LEFT in keys and (
                    e.REL_X in rel or (e.ABS_X in absl and e.ABS_Y in absl))
                if pointer and not dev.name.startswith("tasklight-"):
                    out.append(dev)
                else:
                    dev.close()
            except Exception:
                continue
        return out

    @classmethod
    def available(cls):
        try:
            devs = cls._open_devices()
        except Exception:
            return False
        for d in devs: d.close()
        return bool(devs)

    def start(self):
        self._devices = self._open_devices()
        if not self._devices:
            raise RuntimeError("no readable pointer devices")
        self._running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        from evdev import ecodes as e
        w, h = injector.screen_size()
        absinfo = {}
        for d in self._devices:
            try: absinfo[d.fd] = {c: i for c, i in d.capabilities().get(e.EV_ABS, [])}
            except Exception: absinfo[d.fd] = {}
        by_fd = {d.fd: d for d in self._devices}
        dx = dy = 0
        try:
            while self._running:
                ready, _, _ = select.select(list(by_fd), [], [], 0.1)
                for fd in ready:
                    dev = by_fd[fd]
                    for ev in dev.read():
                        if self._on_delta:
                            if ev.type == e.EV_REL and ev.code == e.REL_X: dx += ev.value
                            elif ev.type == e.EV_REL and ev.code == e.REL_Y: dy += ev.value
                            elif ev.type == e.EV_KEY and ev.code in (e.BTN_LEFT, e.BTN_RIGHT) \
                                    and ev.value in (0, 1):
                                self._on_click(0, 0, "right" if ev.code == e.BTN_RIGHT else "left",
                                               bool(ev.value))
                            elif ev.type == e.EV_SYN and (dx or dy):
                                self._on_delta(dx, dy); dx = dy = 0
                            continue
                        if ev.type == e.EV_REL and ev.code == e.REL_X: dx += ev.value
                        elif ev.type == e.EV_REL and ev.code == e.REL_Y: dy += ev.value
                        elif ev.type == e.EV_ABS and ev.code in (e.ABS_X, e.ABS_Y):
                            info = absinfo[fd].get(ev.code)
                            if info and info.max > info.min:
                                frac = (ev.value - info.min) / (info.max - info.min)
                                if ev.code == e.ABS_X: self._x = frac * (w - 1); dx = 0
                                else:                  self._y = frac * (h - 1); dy = 0
                                self._on_move(int(self._x), int(self._y))
                        elif ev.type == e.EV_KEY and ev.code in (e.BTN_LEFT, e.BTN_RIGHT) \
                                and ev.value in (0, 1):
                            name = "right" if ev.code == e.BTN_RIGHT else "left"
                            self._on_click(int(self._x), int(self._y), name, bool(ev.value))
                        elif ev.type == e.EV_SYN and (dx or dy):
                            self._x = max(0, min(w - 1, self._x + dx))
                            self._y = max(0, min(h - 1, self._y + dy))
                            dx = dy = 0
                            self._on_move(int(self._x), int(self._y))
        except Exception:
            pass  # device unplugged / closed

    def stop(self):
        self._running = False
        time.sleep(0.15)
        for d in self._devices:
            try: d.close()
            except Exception: pass
        self._devices = []


def _use_evdev_mouse():
    """evdev recording on Wayland (or when a uinput mouse backend is active)."""
    if injector.PLATFORM != "linux": return False
    if injector.MOUSE_BACKEND == "pyautogui" and not injector._session_is_wayland():
        return False
    return _EvdevMouseListener.available()


def start_recording():
    state.events       = []
    state.is_recording = True

    # record starting mouse position as first event
    # so playback always returns to the start on each loop
    use_evdev = _use_evdev_mouse()
    delta_mode = (settings.get("record_mode") == "deltas"
                  and injector.PLATFORM == "linux" and _EvdevMouseListener.available())
    if delta_mode:
        use_evdev = True
        state.start_pos = None          # no cursor parking, nothing to return to
    elif use_evdev:
        # Wayland can't report the cursor position: park it in the top-left
        # corner so the tracked position starts exact.
        injector.park_cursor()
        state.start_pos = (0, 0)
    else:
        try:
            import pyautogui
            sx, sy = pyautogui.position()
            state.start_pos = (sx, sy)
        except:
            state.start_pos = None

    def on_move(x, y):
        if state.is_recording:
            state.events.append(("move", x, y, time.time()))

    def on_delta(dx, dy):
        if state.is_recording:
            state.events.append(("rmove", dx, dy, time.time()))

    def on_click(x, y, button, pressed):
        if state.is_recording:
            name = button if isinstance(button, str) else button.name
            if delta_mode:
                state.events.append(("rclick", name, bool(pressed), time.time()))
            else:
                state.events.append(("click", x, y, name, pressed, time.time()))

    def on_key_press(key):
        if state.is_recording:
            try:    name = key.char
            except: name = key.name
            if _is_hotkey(name): return
            state.events.append(("key_down", name, time.time()))

    def on_key_release(key):
        if state.is_recording:
            try:    name = key.char
            except: name = key.name
            if _is_hotkey(name): return
            state.events.append(("key_up", name, time.time()))

    if use_evdev:
        ml = _EvdevMouseListener(on_move, on_click, state.start_pos or (0, 0),
                                 on_delta=on_delta if delta_mode else None)
        try:
            ml.start()
        except Exception:
            ml = mouse.Listener(on_move=on_move, on_click=on_click)
            ml.start()
    else:
        ml = mouse.Listener(on_move=on_move, on_click=on_click)
        ml.start()
    kl = keyboard.Listener(on_press=on_key_press, on_release=on_key_release)
    kl.start()
    return ml, kl

def stop_recording(ml, kl):
    state.is_recording = False
    ml.stop(); kl.stop()
