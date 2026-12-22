# TaskLight · precise_aim/live.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
Phase 3 — live intent-aware sensitivity (Linux, evdev/uinput).

The real mouse is grabbed (so nothing else sees it) and every movement is
re-emitted through a virtual mouse with dx/dy scaled by 1.0 .. max_mult
depending on the hybrid model's "turning" confidence. Buttons, wheel and all
other events pass through unchanged.

SAFETY — the grab takes your mouse away from the desktop, so:
  * `live --dry-run` shows what would happen without grabbing anything.
  * Toggle hotkey (default Scroll Lock) switches to exact pass-through at once.
  * Panic combo (default Ctrl+Alt+End) releases the mouse and exits.
  * A watchdog thread releases the grab and exits if the loop ever stalls.
  * --max-seconds gives an automatic exit. The kernel also drops a grab when
    the process dies, so a crash never leaves the mouse stuck.
Needs read access to /dev/input/event* and write access to /dev/uinput.
"""
import math, os, select, signal, sys, threading, time
from . import analyzer
from .algorithms import FeatureExtractor
from .model import Sample

VIRTUAL_NAME = "precise_aim-virtual-mouse"


class SensitivityEngine:
    """Pure logic (no I/O): feed per-frame (t, dx, dy), get scaled (dx, dy)."""

    def __init__(self, algo, max_mult=2.0):
        self.algo, self.max_mult = algo, max_mult
        self.fx = FeatureExtractor()
        self.bypass = False
        self.conf = 0.0
        self.mult = 1.0
        self._rx = self._ry = 0.0     # sub-count remainders, so nothing is lost
        self.in_total = self.out_total = 0.0

    def reset(self):
        self.fx.reset(); self.algo.reset()
        self.conf, self.mult, self._rx, self._ry = 0.0, 1.0, 0.0, 0.0

    def process(self, t, dx, dy):
        self.in_total += math.hypot(dx, dy)
        if self.bypass or (dx == 0 and dy == 0):
            if not (dx or dy):
                return 0, 0
            self.mult = 1.0
            self.out_total += math.hypot(dx, dy)
            return dx, dy
        self.conf = self.algo.confidence(self.fx.update(Sample(t, dx, dy)))
        self.mult = analyzer.multiplier(self.conf, 1.0, self.max_mult)
        vx, vy = dx * self.mult + self._rx, dy * self.mult + self._ry
        ox, oy = int(math.floor(vx + 0.5)), int(math.floor(vy + 0.5))
        self._rx, self._ry = vx - ox, vy - oy
        self.out_total += math.hypot(ox, oy)
        return ox, oy


def _devices(want_keyboards=True):
    import evdev
    from evdev import ecodes as e
    mice, kbs = [], []
    for p in evdev.list_devices():
        try:
            d = evdev.InputDevice(p)
        except Exception:
            continue
        caps = d.capabilities()
        keys, rel = caps.get(e.EV_KEY, []), caps.get(e.EV_REL, [])
        if d.name.startswith(("precise_aim", "tasklight-")):
            d.close()
        elif e.REL_X in rel and e.REL_Y in rel and e.BTN_LEFT in keys:
            mice.append(d)
        elif want_keyboards and e.KEY_A in keys and e.KEY_ENTER in keys:
            kbs.append(d)
        else:
            d.close()
    return mice, kbs


def _key(name):
    from evdev import ecodes as e
    code = getattr(e, name.upper(), None)
    if code is None: raise SystemExit(f"unknown key name {name!r} (use evdev names, e.g. KEY_SCROLLLOCK)")
    return code


def run(algo_name=None, max_mult=2.0, dry_run=False, toggle_key="KEY_SCROLLLOCK",
        max_seconds=None, log=print):
    from evdev import UInput, ecodes as e

    algo_name = algo_name or ("hybrid:tuned" if analyzer.tuned_config() else "hybrid:balanced")
    engine = SensitivityEngine(analyzer.build(algo_name), max_mult)
    mice, kbs = _devices()
    if not mice:
        raise SystemExit("no readable mouse in /dev/input (check 'input' group membership)")
    toggle_code = _key(toggle_key)
    ctrl = {e.KEY_LEFTCTRL, e.KEY_RIGHTCTRL}; alt = {e.KEY_LEFTALT, e.KEY_RIGHTALT}
    held = set()

    ui = None
    if not dry_run:
        try:
            ui = UInput.from_device(*mice, name=VIRTUAL_NAME)   # create BEFORE grabbing
        except Exception as ex:
            raise SystemExit(f"can't create the virtual mouse ({ex}) — need write access to /dev/uinput")
        time.sleep(0.3)   # let the desktop pick up the new device

    state = {"stop": False, "beat": time.monotonic()}
    grabbed = []

    def release_all():
        for d in grabbed:
            try: d.ungrab()
            except Exception: pass
        grabbed.clear()

    def watchdog():
        while not state["stop"]:
            time.sleep(0.5)
            if time.monotonic() - state["beat"] > 2.0:
                release_all()
                sys.stderr.write("precise_aim: main loop stalled — mouse released, exiting\n")
                os._exit(2)
    threading.Thread(target=watchdog, daemon=True).start()

    def _stop(*_): state["stop"] = True
    signal.signal(signal.SIGINT, _stop); signal.signal(signal.SIGTERM, _stop)

    if not dry_run:
        for d in mice:
            d.grab(); grabbed.append(d)
    by_fd = {d.fd: d for d in mice + kbs}
    t0 = None
    pend = {}                      # per mouse fd: [dx, dy, other-events]
    last_print = 0.0
    deadline = time.monotonic() + max_seconds if max_seconds else None
    log(f"precise_aim live: algo={algo_name} max×{max_mult} "
        f"{'DRY RUN (nothing grabbed)' if dry_run else 'GRABBING ' + ', '.join(d.name for d in mice)}")
    log(f"  toggle pass-through: {toggle_key}   panic quit: Ctrl+Alt+End   Ctrl+C also exits")

    try:
        while not state["stop"]:
            state["beat"] = time.monotonic()
            if deadline and state["beat"] > deadline: break
            try:
                ready, _, _ = select.select(list(by_fd), [], [], 0.1)
            except (ValueError, OSError):
                break
            for fd in ready:
                dev = by_fd.get(fd)
                if dev is None: continue
                try:
                    events = list(dev.read())
                except OSError:                       # unplugged
                    by_fd.pop(fd, None)
                    if dev in mice: mice.remove(dev)
                    if not mice: state["stop"] = True
                    continue
                if dev not in mice:                   # keyboard: hotkeys only
                    for ev in events:
                        if ev.type != e.EV_KEY: continue
                        if ev.value == 1: held.add(ev.code)
                        elif ev.value == 0: held.discard(ev.code)
                        if ev.value == 1 and ev.code == toggle_code:
                            engine.bypass = not engine.bypass; engine.reset() if not engine.bypass else None
                            log(f"\n  {'PASS-THROUGH (exact)' if engine.bypass else 'ADAPTIVE sensitivity'}")
                        if ev.value == 1 and ev.code == e.KEY_END and held & ctrl and held & alt:
                            log("\n  panic quit"); state["stop"] = True
                    continue
                st = pend.setdefault(fd, [0, 0, []])
                for ev in events:
                    if ev.type == e.EV_REL and ev.code == e.REL_X: st[0] += ev.value
                    elif ev.type == e.EV_REL and ev.code == e.REL_Y: st[1] += ev.value
                    elif ev.type == e.EV_SYN and ev.code == e.SYN_REPORT:
                        ts = ev.timestamp()
                        if t0 is None: t0 = ts
                        ox, oy = engine.process(ts - t0, st[0], st[1])
                        if ui:
                            for et, ec, ev_val in st[2]: ui.write(et, ec, ev_val)
                            if ox: ui.write(e.EV_REL, e.REL_X, ox)
                            if oy: ui.write(e.EV_REL, e.REL_Y, oy)
                            ui.syn()
                        pend[fd] = st = [0, 0, []]
                    elif ev.type == e.EV_MSC:
                        continue
                    else:
                        st[2].append((ev.type, ev.code, ev.value))
            now = time.monotonic()
            if sys.stdout.isatty() and now - last_print > 0.25:
                last_print = now
                sys.stdout.write(f"\r  conf {engine.conf:4.2f}  ×{engine.mult:4.2f} "
                                 f"{'[pass-through]' if engine.bypass else '              '}   ")
                sys.stdout.flush()
    finally:
        state["stop"] = True
        release_all()
        if ui:
            try: ui.close()
            except Exception: pass
        for d in by_fd.values():
            try: d.close()
            except Exception: pass
    gain = engine.out_total / engine.in_total if engine.in_total else 1.0
    log(f"\nstopped. effective average sensitivity gain: ×{gain:.2f}")


def selftest(seconds=30.0, algo_name=None):
    """Per-frame processing cost on synthetic movement — no devices needed."""
    from . import synth
    algo_name = algo_name or ("hybrid:tuned" if analyzer.tuned_config() else "hybrid:balanced")
    rec = synth.generate(seconds, 1)
    eng = SensitivityEngine(analyzer.build(algo_name))
    t = time.perf_counter()
    for s in rec.samples: eng.process(s.t, s.dx, s.dy)
    per = (time.perf_counter() - t) / len(rec.samples)
    return per, eng.out_total / eng.in_total
