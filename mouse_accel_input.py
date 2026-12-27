# TaskLight · mouse_accel_input.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
mouse_accel_input.py — applies mouse_accel to the real mouse (Linux only).

Changing live pointer movement means taking the physical mouse over:

    physical mouse ──(evdev, grabbed)──▶ Accelerator ──▶ tasklight-accel-N (uinput)

The grab hides the original events from the desktop, so they are not applied
twice. Devices whose name starts with "tasklight-" are never read, so TaskLight
cannot process its own injected movement (macro playback is not affected).

Safety: the kernel drops the grab as soon as this process exits or crashes, and
any error in the loop releases every mouse. Keyboards are never grabbed, so the
Quit hotkey always works. Start with --no-accel to skip it once.

This is independent of the injection backend in injector.py: absolute uinput and
PyAutoGUI cannot read physical movement, so they play no part here.
"""
import logging, os, platform, select, threading, time

from mouse_accel import AccelConfig, Accelerator

log = logging.getLogger("tasklight.accel")

PREFIX = "tasklight-accel-"
RESCAN = 2.0       # s between looks for newly plugged mice
SETTLE = 0.3       # s for the desktop to notice the virtual mouse before the grab

# linux/input-event-codes.h
EV_SYN, EV_KEY, EV_REL, EV_ABS, EV_MSC = 0, 1, 2, 3, 4
SYN_REPORT, SYN_DROPPED = 0, 3
REL_X, REL_Y = 0, 1
ABS_X = 0
KEY_A, BTN_LEFT = 30, 0x110
PROP_POINTING_STICK = 5


def is_mouse(dev):
    """A plain relative mouse. Touchpads and tablets (absolute), trackpoints,
    keyboard combos and TaskLight's own devices are left alone."""
    if (dev.name or "").startswith(("tasklight-", "precise_aim")):
        return False
    caps = dev.capabilities()
    keys, rel = caps.get(EV_KEY, []), caps.get(EV_REL, [])
    axes = [c[0] if isinstance(c, tuple) else c for c in caps.get(EV_ABS, [])]
    props = getattr(dev, "input_props", lambda: [])()
    return (BTN_LEFT in keys and REL_X in rel and REL_Y in rel
            and ABS_X not in axes and KEY_A not in keys
            and PROP_POINTING_STICK not in props)


class Source:
    """One physical mouse and the virtual mouse that replaces it."""

    def __init__(self, dev, ui, ready_at=0.0):
        self.dev, self.ui, self.ready_at = dev, ui, ready_at
        self.grabbed = False
        self.accel = Accelerator()
        self._frame = []
        self._held = set()
        self._dropped = False

    def try_grab(self, now):
        if self.grabbed or now < self.ready_at or self.dev.active_keys():
            return       # grabbing mid-click would leave the button stuck down
        self.dev.grab()
        self.grabbed = True
        log.info("acceleration active on %s", self.dev.name)

    def handle(self, event, config):
        if not self.grabbed:
            return       # the desktop still gets these directly
        if event.type == EV_SYN and event.code == SYN_DROPPED:
            self._frame, self._dropped = [], True
        elif event.type == EV_SYN and event.code == SYN_REPORT:
            if self._dropped:        # events were lost: resync the buttons
                self._dropped = False
                self._release(self._held - set(self.dev.active_keys()))
            else:
                self._flush(event.timestamp(), config)
            self._frame = []
        elif not self._dropped:
            self._frame.append((event.type, event.code, event.value))

    def _flush(self, timestamp, config):
        dx = sum(v for t, c, v in self._frame if t == EV_REL and c == REL_X)
        dy = sum(v for t, c, v in self._frame if t == EV_REL and c == REL_Y)
        ox, oy = self.accel.process(dx, dy, timestamp, config)
        if ox: self.ui.write(EV_REL, REL_X, ox)
        if oy: self.ui.write(EV_REL, REL_Y, oy)
        for etype, code, value in self._frame:
            if etype == EV_REL and code in (REL_X, REL_Y):
                continue
            if etype == EV_KEY:
                (self._held.add if value else self._held.discard)(code)
            self.ui.write(etype, code, value)    # buttons, wheel: unchanged
        self.ui.syn()

    def _release(self, codes):
        for code in list(codes):
            self.ui.write(EV_KEY, code, 0)
            self._held.discard(code)
        self.ui.syn()

    def close(self):
        """Give the mouse back. Safe on an unplugged device."""
        for step in (lambda: self._release(self._held),
                     lambda: self.grabbed and self.dev.ungrab(),
                     self.ui.close, self.dev.close):
            try: step()
            except Exception: pass
        self.grabbed = False


# ── evdev access (replaced by fakes in the tests) ─────────────────────────────

def _list_paths():
    import evdev
    return evdev.list_devices()

def _open_device(path):
    import evdev
    return evdev.InputDevice(path)

def _make_uinput(dev, number):
    from evdev import UInput
    caps = dev.capabilities()
    keep = {t: caps[t] for t in (EV_KEY, EV_REL, EV_MSC) if t in caps}
    return UInput(keep, name=f"{PREFIX}{number}")


class Engine:
    def __init__(self, list_paths=_list_paths, open_device=_open_device,
                 make_uinput=_make_uinput, system=None):
        self._list_paths, self._open_device = list_paths, open_device
        self._make_uinput = make_uinput
        self._system = system or platform.system()
        self.config = AccelConfig()     # swapped as a whole by the UI
        self.error = ""
        self._sources = {}              # path → Source
        self._ignored = set()
        self._count = 0
        self._thread = None
        self._stop = threading.Event()

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def start(self):
        """True if at least one mouse was found. Otherwise see status()."""
        if self.running:
            return True
        self.error = ""
        if self._system != "Linux":
            self.error = "Only available on Linux."
            return False
        try:
            self._scan()
        except ImportError:
            self.error = "Needs the python 'evdev' package."
        except Exception as ex:
            self.error = f"Cannot use input devices: {ex}"
        if not self._sources:
            self.error = self.error or ("No readable mouse found. Check access to "
                                        "/dev/input and /dev/uinput (Session Manager).")
            log.warning("acceleration not started: %s", self.error)
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(2.0)
        self._thread = None
        self._close_all()

    def status(self):
        if not self.running:
            return self.error or "Off."
        names = [s.dev.name for s in list(self._sources.values()) if s.grabbed]
        if names:
            return "Active on: " + ", ".join(names)
        return self.error or "Waiting for the mouse buttons to be released…"

    def _scan(self):
        paths = set(self._list_paths())
        self._ignored &= paths
        for path in paths - self._ignored - set(self._sources):
            dev = None
            try:
                dev = self._open_device(path)
                if not is_mouse(dev):
                    dev.close()
                    self._ignored.add(path)
                    continue
                ui = self._make_uinput(dev, self._count)
                self._count += 1
                self._sources[path] = Source(dev, ui, time.monotonic() + SETTLE)
            except ImportError:
                raise
            except Exception as ex:
                if dev:        # a mouse we could not take over: worth showing
                    self.error = f"Cannot take over {dev.name}: {ex}"
                    log.warning(self.error)
                    try: dev.close()
                    except Exception: pass
                self._ignored.add(path)

    def _drop(self, path, why):
        source = self._sources.pop(path, None)
        if source:
            log.info("releasing %s: %s", source.dev.name, why)
            source.close()

    def _close_all(self):
        for path in list(self._sources):
            self._drop(path, "stopped")
        self._ignored.clear()

    def _loop(self):
        next_scan = time.monotonic() + RESCAN
        try:
            while not self._stop.is_set():
                now = time.monotonic()
                if now >= next_scan:
                    self._scan()
                    next_scan = now + RESCAN
                for path, source in list(self._sources.items()):
                    try:
                        source.try_grab(now)
                    except Exception as ex:   # e.g. another remapper has it
                        self.error = f"Cannot take over {source.dev.name}: {ex}"
                        self._drop(path, ex)
                        self._ignored.add(path)
                by_fd = {s.dev.fd: (p, s) for p, s in self._sources.items()}
                if not by_fd:
                    self._stop.wait(0.2)
                    continue
                ready, _, _ = select.select(list(by_fd), [], [], 0.1)
                for fd in ready:
                    path, source = by_fd[fd]
                    try:
                        for event in source.dev.read():
                            source.handle(event, self.config)
                    except BlockingIOError:
                        pass
                    except Exception as ex:   # unplugged, or the write failed
                        self._drop(path, ex)
                        if path in self._list_paths():   # still there: don't retake it
                            self.error = f"Released the mouse after an error: {ex}"
                            self._ignored.add(path)
        except Exception as ex:
            self.error = f"Stopped after an error: {ex}"
            log.exception("acceleration loop failed")
        finally:
            self._close_all()


engine = Engine()
