# TaskLight · precise_aim/recorder.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""Record raw relative mouse movement (dx, dy) from evdev. Linux only.

Reads /dev/input/event* (needs the 'input' group or a udev rule). The mouse is
NOT grabbed: movement still reaches the game/desktop normally.
"""
import select, time
from .model import Sample, Recording


def _pointer_devices():
    import evdev
    from evdev import ecodes as e
    out = []
    for p in evdev.list_devices():
        try:
            d = evdev.InputDevice(p)
            caps = d.capabilities()
            rel = caps.get(e.EV_REL, [])
            if e.REL_X in rel and e.REL_Y in rel and e.BTN_LEFT in caps.get(e.EV_KEY, []) \
                    and not d.name.startswith(("tasklight-", "precise_aim")):
                out.append(d)
            else:
                d.close()
        except Exception:
            continue
    return out


def record(seconds=None, on_progress=None):
    """Record until `seconds` elapse or KeyboardInterrupt. Returns a Recording."""
    from evdev import ecodes as e
    devs = _pointer_devices()
    if not devs:
        raise RuntimeError("no readable mouse found in /dev/input (check 'input' group membership)")
    by_fd = {d.fd: d for d in devs}
    rec = Recording(meta={"devices": [d.name for d in devs]})
    t0 = None
    dx = dy = 0
    try:
        end = time.monotonic() + seconds if seconds else None
        while end is None or time.monotonic() < end:
            ready, _, _ = select.select(list(by_fd), [], [], 0.1)
            for fd in ready:
                for ev in by_fd[fd].read():
                    if ev.type == e.EV_REL and ev.code == e.REL_X: dx += ev.value
                    elif ev.type == e.EV_REL and ev.code == e.REL_Y: dy += ev.value
                    elif ev.type == e.EV_SYN and (dx or dy):
                        ts = ev.timestamp()
                        if t0 is None: t0 = ts
                        rec.samples.append(Sample(ts - t0, dx, dy)); dx = dy = 0
            if on_progress: on_progress(len(rec.samples))
    except KeyboardInterrupt:
        pass
    finally:
        for d in devs:
            try: d.close()
            except Exception: pass
    return rec
