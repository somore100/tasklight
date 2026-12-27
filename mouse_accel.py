# TaskLight · mouse_accel.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
mouse_accel.py — the adaptive acceleration curve (pure math, no input devices).

The output multiplier depends on how fast the mouse is physically moving:

    multiplier = sensitivity * (1 + (max_multiplier - 1) * f(t))
    t          = clamp((speed - threshold) * strength / REFERENCE_SPEED, 0, 1)

so movement slower than `threshold` gets exactly `sensitivity`, and the maximum
is reached at threshold + REFERENCE_SPEED / strength. Speeds are in mouse
counts per second, measured from event timestamps (no fixed polling rate).

mouse_accel_input.py feeds this from the real mouse.
"""
import math
from dataclasses import dataclass

CURVES = ("smooth", "linear", "power")
REFERENCE_SPEED = 4000.0   # counts/s above the threshold to reach max at strength 1
IDLE_RESET = 0.1           # s without movement → the speed estimate starts again
MIN_DT = 0.000125          # s, one report at 8000 Hz

# setting key, default, lowest, highest
_LIMITS = {
    "sensitivity":    ("accel_sensitivity", 1.0, 0.1, 5.0),
    "strength":       ("accel_strength",    1.0, 0.0, 10.0),
    "max_multiplier": ("accel_max",         2.0, 1.0, 10.0),
    "threshold":      ("accel_threshold", 400.0, 0.0, 50000.0),
    "smoothing_ms":   ("accel_smoothing",  20.0, 0.0, 200.0),
}


@dataclass(frozen=True)
class AccelConfig:
    sensitivity: float = 1.0
    strength: float = 1.0
    max_multiplier: float = 2.0
    curve: str = "smooth"
    threshold: float = 400.0
    smoothing_ms: float = 20.0

    @classmethod
    def from_settings(cls, get):
        """Build from a `get(key)` function. Unreadable values become the
        default, out-of-range values are clamped."""
        values = {}
        for name, (key, default, lo, hi) in _LIMITS.items():
            try:
                v = float(get(key))
            except (TypeError, ValueError, OverflowError):
                v = default
            values[name] = max(lo, min(hi, v)) if math.isfinite(v) else default
        curve = get("accel_curve")
        values["curve"] = curve if curve in CURVES else "smooth"
        return cls(**values)

    def multiplier(self, speed):
        t = (speed - self.threshold) * self.strength / REFERENCE_SPEED
        t = max(0.0, min(1.0, t))
        if self.curve == "linear":
            f = t
        elif self.curve == "power":
            f = t * t
        else:                       # smooth: no corner at either end
            f = t * t * (3.0 - 2.0 * t)
        return self.sensitivity * (1.0 + (self.max_multiplier - 1.0) * f)


class Accelerator:
    """State for one mouse: speed estimate and the sub-count remainder."""

    def __init__(self):
        self.speed = 0.0
        self._last = None
        self._rx = self._ry = 0.0

    def process(self, dx, dy, timestamp, config):
        """One input report (dx, dy, seconds) → accelerated (dx, dy)."""
        if not dx and not dy:
            return 0, 0
        gap = None if self._last is None else timestamp - self._last
        self._last = timestamp
        if gap is None or gap > IDLE_RESET or gap < 0:
            self.speed = 0.0        # first report after a pause: no speed yet
        else:
            dt = max(gap, MIN_DT)
            tau = config.smoothing_ms / 1000.0
            alpha = 1.0 - math.exp(-dt / tau) if tau > 0 else 1.0
            self.speed += alpha * (math.hypot(dx, dy) / dt - self.speed)
        m = config.multiplier(self.speed)
        ox, self._rx = _whole(dx * m + self._rx)
        oy, self._ry = _whole(dy * m + self._ry)
        return ox, oy


def _whole(value):
    """Split into whole counts to emit now and the fraction to carry over, so
    slow movement is never lost and nothing drifts."""
    whole = int(value + math.copysign(1e-9, value))   # 0.999999999 → 1
    return whole, value - whole
