# TaskLight · player.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

import logging
import time, state, settings, humanizer, duplicator, injector
from duplicator import dup_state

log = logging.getLogger("tasklight.player")
MIN_HOLD = 0.03   # shortest press a game reliably notices (seconds)

def _sleep(secs, pausable=False):
    """Interruptible sleep — wakes every 20ms to check stop_flag. A pausable one
    doesn't count the time spent paused, and doesn't end while paused."""
    left = secs
    while left > 0 or (pausable and state.pause_flag):
        if state.stop_flag or state.quit_flag: return
        since = time.perf_counter()
        time.sleep(min(0.02, left) if left > 0 else 0.02)
        if not (pausable and state.pause_flag):
            left -= time.perf_counter() - since

def _halted():
    """For long actions: waits here while paused, then says whether to give up."""
    _sleep(0, pausable=True)
    return state.stop_flag or state.quit_flag

def _return_to_start():
    """Move mouse back to recording start position."""
    if state.start_pos:
        try:
            sx, sy = state.start_pos
            # older recordings start in the top-left hot corner: stop just short
            if sx < 3 and sy < 3: sx = sy = 3
            injector.move(sx, sy)
            time.sleep(0.05)
        except: pass

def play(speed=1.0, loop=1):
    try:
        _play(speed, loop)
    finally:
        try: injector.release_all()
        except Exception: pass
        state.is_playing = False
        state.pause_flag = False


def _play(speed=1.0, loop=1):
    if not state.events: return
    events = list(state.events)
    if not events: return

    # if stop was pressed before we even started, bail immediately
    if state.stop_flag or state.quit_flag: return

    state.is_playing = True
    state.stop_flag  = False   # clear only after the check above
    speed     = max(float(speed), 0.01)
    infinite  = (loop == 0)
    run_count = 0

    human      = settings.get("human_enabled")
    do_jitter  = human and settings.get("jitter_addon")
    do_delay   = human and settings.get("delay_addon")
    do_clicker = human and settings.get("clicker_addon")
    do_smooth  = human and settings.get("smooth_addon")
    do_dup     = settings.get("dup_enabled") and settings.get("dup_addon")
    last_click_t = 0.0
    started = time.perf_counter()
    log.info("playback started: %d events, speed=%s loops=%s backend=%s start_pos=%s",
             len(events), speed, loop or "infinite", injector.get_backend(), state.start_pos)
    failed = set()
    held = {}   # button -> (press time, jitter x, jitter y) while it is down
    keys_down = set()

    def _duplicate(x, y, btn, i):
        if not do_dup or state.stop_flag or state.quit_flag: return
        gap_ms = 80
        if i + 1 < len(events):
            gap_ms = max(20, (events[i+1][-1] - events[i][-1]) * 1000 / speed * 0.8)
        duplicator.addon_duplicate(x, y, button=btn, after_delay_ms=gap_ms)

    while True:
        if state.stop_flag or state.quit_flag: break
        if not infinite and run_count >= loop: break

        run_count += 1

        # ── return to start position at beginning of each loop ──
        if not any(ev[0] in ("rmove", "rclick") for ev in events[:50]):
            _return_to_start()   # raw-delta (game) recordings have no start position
        if state.stop_flag or state.quit_flag: break

        if not events: break
        base_time = events[0][-1]

        for i, event in enumerate(events):
            if state.stop_flag or state.quit_flag: break

            delay = (event[-1] - base_time) / speed
            base_time = event[-1]
            # never pause with something held down: it would stay stuck
            _sleep(delay, pausable=not (held or keys_down))

            if state.stop_flag or state.quit_flag: break

            kind = event[0]
            try:
                if kind in ("move", "glide_from", "glide"):
                    _, x, y, _ = event
                    if do_jitter: x, y = humanizer.addon_jitter(x, y)
                    if do_smooth: injector.move_smooth(x, y, int(settings.get("smooth_steps") or 8))
                    else:         injector.move(x, y)
                    if do_delay:  humanizer.addon_delay()

                elif kind == "click":
                    _, x, y, button, pressed, _ = event
                    btn = button if isinstance(button, str) else "left"
                    if pressed:
                        ox = oy = 0
                        if do_jitter:
                            jx, jy = humanizer.addon_jitter(x, y)
                            ox, oy = jx - x, jy - y
                        px, py = x + ox, y + oy

                        if state.ghost_mode_active:
                            # ghost mode: move to the click position but
                            # never actually press the mouse button
                            injector.move(px, py)
                        elif do_clicker:
                            # the clicker does its own press + release, so
                            # drags are not reproduced in this mode
                            now = time.time()
                            gap = humanizer.cps_interval()
                            elapsed = now - last_click_t
                            if elapsed < gap: _sleep(gap - elapsed)
                            if state.stop_flag: break
                            humanizer.addon_click(px, py, button=btn, use_jitter=False)
                            last_click_t = time.time()
                            _duplicate(px, py, btn, i)
                        else:
                            injector.mouse_down(px, py, btn)
                            held[btn] = (time.perf_counter(), ox, oy)
                    elif btn in held:
                        # release only what we pressed: the button stays down
                        # for the moves in between, which is what makes a drag
                        since, ox, oy = held.pop(btn)
                        _sleep(MIN_HOLD - (time.perf_counter() - since))
                        injector.move(x + ox, y + oy)
                        injector.mouse_up(x + ox, y + oy, btn)
                        _duplicate(x + ox, y + oy, btn, i)

                elif kind == "rmove":
                    _, dx, dy, _ = event
                    injector.rel_move(dx, dy)

                elif kind == "rclick":
                    _, btn, pressed, _ = event
                    if not state.ghost_mode_active:
                        injector.rel_button(btn, pressed)

                elif kind == "key":
                    _, key, _ = event
                    injector.key_press(key, hold_s=0.05)

                elif kind == "type":
                    injector.type_text(event[1], event[4], _halted)

                elif kind == "key_down":
                    _, key, _ = event
                    injector.key_down(key)
                    keys_down.add(key)

                elif kind == "key_up":
                    _, key, _ = event
                    injector.key_up(key)
                    keys_down.discard(key)

            except Exception as ex:
                if kind not in failed:   # log once per kind, not per event
                    failed.add(kind)
                    log.exception("playback: %s event failed: %s", kind, ex)

        for btn, (_, ox, oy) in list(held.items()):
            injector.mouse_up(None, None, btn)
        held.clear()

    log.info("playback %s after %.1fs, %d loop(s)",
             "stopped" if state.stop_flag or state.quit_flag else "finished",
             time.perf_counter() - started, run_count)

    # release all held keys
    try: injector.release_all()
    except: pass

    state.is_playing = False
