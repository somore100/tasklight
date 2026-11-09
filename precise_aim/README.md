# precise_aim — intent-aware sensitivity (Phases 1–2: analyzer + tuned hybrid)

Research toolkit for the "Intent-Aware Mouse Acceleration" idea. Phase 1 only
records and analyzes mouse movement; it never changes your sensitivity.
Stdlib-only; the viewer needs Tk, recording needs `evdev` and Linux.

```
python -m precise_aim synth  data.json            # labelled synthetic movement
python -m precise_aim record mine.json --seconds 30   # your real mouse (dx, dy)
python -m precise_aim analyze mine.json           # all algorithms side by side
python -m precise_aim benchmark                   # 0-10 ratings on synthetic data
python -m precise_aim view   data.json            # path coloured by confidence
python -m precise_aim tune --save                 # random-search the hybrid → 'hybrid:tuned'
python -m unittest precise_aim.test_precise_aim
```

Pipeline: samples → `FeatureExtractor` (speed, straightness, reversals, burst
distance) → algorithms (each returns 0..1 "turning" confidence) → `Hybrid`
(weighted, attack/release smoothed) → `multiplier(conf)` (1.0×–2.5× sensitivity).
Everything is causal, so the same code can drive a live loop in Phase 3.

Add an algorithm: subclass `Algorithm` in `algorithms.py`, implement
`confidence(features)`, register it in `ALGORITHMS`. Thresholds assume ~800 DPI.

Ratings come from `benchmark()` on labelled synthetic data (flicks count as
"aim"), so treat them as relative; judge real feel with `record` + `view`.

## Phase 2: gated hybrid and tuning

The hybrid multiplies its blend by a speed gate (`gate_lo`/`gate_hi`), so slow,
steady tracking can no longer pass as a turn. `tune` random-searches weights,
thresholds, gate and smoothing on synthetic train data and re-scores the winner
on separate validation data; guard rails (minimum gate width, attack/release
times) keep the result predictable. The saved `tuned.json` is a starting point:
it is fitted to synthetic movement, so re-check it on your own recordings with
`analyze` / `view` before trusting it.

## Phase 3: live mode (Linux)

```
python -m precise_aim live --dry-run              # watch the decisions, grab nothing
python -m precise_aim live --max-mult 2.0 --max-seconds 120
python -m precise_aim selftest                    # per-frame CPU cost
```

Grabs the real mouse and re-emits it through a virtual one (`precise_aim-virtual-mouse`)
with dx/dy scaled 1.0 to `--max-mult` by the hybrid's confidence; sub-count remainders
are carried so no movement is lost. **Scroll Lock** toggles exact pass-through,
**Ctrl+Alt+End** releases the mouse and exits, a watchdog releases it if the loop stalls,
and the kernel drops the grab if the process dies. Needs `/dev/input` read and
`/dev/uinput` write access (same as TaskLight). Online multiplayer anti-cheat may object
to input re-injection: use at your own risk.
