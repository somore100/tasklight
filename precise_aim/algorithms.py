# TaskLight · precise_aim/algorithms.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
Algorithm framework.

Every algorithm turns the recent movement (a `Features` snapshot) into a
confidence in 0..1 that the player is TURNING (1 = raise sensitivity,
0 = stay precise). The pipeline is causal: it only uses past samples, so the
same code can drive a live system later.

Thresholds are in raw mouse counts and assume roughly 800 DPI; scale them if
you use a very different DPI.
"""
import math
from collections import deque
from dataclasses import dataclass

BIN_S = 0.008          # samples are merged into 8 ms bins to hide count quantisation
WINDOW_S = 0.100       # feature window
BURST_GAP_S = 0.040    # silence longer than this ends a movement burst
MIN_BIN_MAG = 2.0      # ignore bins smaller than this for reversal counting


def clamp01(x):
    return 0.0 if x < 0 else 1.0 if x > 1 else x

def ramp(x, lo, hi):
    return clamp01((x - lo) / (hi - lo)) if hi > lo else float(x >= hi)


@dataclass
class Features:
    t: float = 0.0
    speed: float = 0.0          # counts/s over the window
    path: float = 0.0           # distance travelled in the window (counts)
    net: float = 0.0            # straight-line displacement in the window
    straightness: float = 1.0   # net / path
    reversals: int = 0          # direction reversals between consecutive bins
    burst_dist: float = 0.0     # distance travelled in the current burst
    burst_age: float = 0.0


class FeatureExtractor:
    """Maintains the sliding window and burst state; call update() per sample."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._win = deque()            # (t, dx, dy)
        self._burst_start = None
        self._burst_dist = 0.0
        self._last_t = None

    def update(self, s):
        if self._last_t is not None and s.t - self._last_t > BURST_GAP_S:
            self._burst_start, self._burst_dist = None, 0.0
            self._win.clear()
        if self._burst_start is None:
            self._burst_start = s.t
        self._last_t = s.t
        self._burst_dist += math.hypot(s.dx, s.dy)
        self._win.append((s.t, s.dx, s.dy))
        while self._win and s.t - self._win[0][0] > WINDOW_S:
            self._win.popleft()

        # bin the window
        bins, cur, cur_t0 = [], [0, 0], None
        for t, dx, dy in self._win:
            if cur_t0 is None: cur_t0 = t
            if t - cur_t0 >= BIN_S:
                bins.append(tuple(cur)); cur, cur_t0 = [0, 0], t
            cur[0] += dx; cur[1] += dy
        bins.append(tuple(cur))

        path = sum(math.hypot(x, y) for x, y in bins)
        nx, ny = sum(x for x, _ in bins), sum(y for _, y in bins)
        net = math.hypot(nx, ny)
        vecs = [(x, y) for x, y in bins if math.hypot(x, y) >= MIN_BIN_MAG]
        rev = sum(1 for (ax, ay), (bx, by) in zip(vecs, vecs[1:]) if ax*bx + ay*by < 0)
        span = max(s.t - self._win[0][0], 0.030)
        return Features(
            t=s.t, speed=path / span, path=path, net=net,
            straightness=(net / path) if path > 0 else 1.0, reversals=rev,
            burst_dist=self._burst_dist, burst_age=s.t - self._burst_start)


class Algorithm:
    """Base class. Subclasses fill in the descriptive fields and confidence()."""
    name = "base"
    description = ""
    strengths = ()
    weaknesses = ()
    complexity = 5            # 1 (trivial) .. 10 (heavy), static estimate

    def __init__(self, **params):
        for k, v in params.items():
            if not hasattr(self, k): raise TypeError(f"unknown parameter {k!r}")
            setattr(self, k, v)

    def reset(self): pass

    def confidence(self, f):
        raise NotImplementedError


class Velocity(Algorithm):
    name = "velocity"
    description = "Higher mouse speed raises sensitivity."
    strengths = ("Simple", "Fast", "Low CPU")
    weaknesses = ("Cannot tell flicks from turns",)
    complexity = 2
    v_lo = 1500.0
    v_hi = 7000.0

    def confidence(self, f):
        return ramp(f.speed, self.v_lo, self.v_hi)


class Distance(Algorithm):
    name = "distance"
    description = "The farther the current movement burst has travelled, the higher the sensitivity."
    strengths = ("More stable than speed", "Small adjustments stay precise")
    weaknesses = ("Needs good burst detection", "Reacts late at the start of a turn")
    complexity = 3
    d_lo = 150.0
    d_hi = 1200.0

    def confidence(self, f):
        return ramp(f.burst_dist, self.d_lo, self.d_hi)


class Straightness(Algorithm):
    name = "straightness"
    description = "Straight, committed movement raises sensitivity; wobbly movement lowers it."
    strengths = ("Separates corrections from turns",)
    weaknesses = ("More calculation", "Needs tuning", "Noisy at very low speed")
    complexity = 6
    s_lo = 0.55
    s_hi = 0.95
    min_path = 80.0     # below this much movement there is nothing to judge

    def confidence(self, f):
        return ramp(f.straightness, self.s_lo, self.s_hi) * ramp(f.path, 0.0, self.min_path)


class Corrections(Algorithm):
    name = "corrections"
    description = "Frequent direction reversals mean fine aiming; none means a committed turn."
    strengths = ("Detects micro-adjust / tracking behaviour",)
    weaknesses = ("Needs a few samples to see reversals", "Slow movement has no reversals either")
    complexity = 5
    max_reversals = 3
    min_path = 80.0

    def confidence(self, f):
        return (1.0 - clamp01(f.reversals / self.max_reversals)) * ramp(f.path, 0.0, self.min_path)


PROFILES = {
    "aggressive": {"velocity": 0.40, "straightness": 0.40, "corrections": 0.20},
    "precision":  {"velocity": 0.20, "straightness": 0.30, "corrections": 0.50},
    "balanced":   {"velocity": 0.25, "distance": 0.20, "straightness": 0.30, "corrections": 0.25},
}


class Hybrid(Algorithm):
    """Weighted blend of several algorithms, speed-gated and smoothed.

    The blend alone lets slow-but-straight tracking pass as a turn, so the
    result is multiplied by a speed gate: below gate_lo counts/s the output is
    0, above gate_hi it is unaffected. Set gate_hi = 0 to disable the gate.
    """
    name = "hybrid"
    description = "Weighted combination of the other algorithms, gated by speed."
    strengths = ("Robust", "Adjustable per user")
    weaknesses = ("Most tuning knobs",)
    complexity = 8
    profile = "balanced"
    attack_s = 0.010     # how fast confidence may rise
    release_s = 0.120    # how slowly it may fall (avoids sensitivity flicker)
    gate_lo = 800.0
    gate_hi = 2500.0

    def __init__(self, weights=None, child_params=None, **params):
        super().__init__(**params)
        self.weights = dict(weights or PROFILES[self.profile])
        child_params = child_params or {}
        self.children = [ALGORITHMS[n](**child_params.get(n, {})) for n in self.weights]
        self._out, self._last_t = 0.0, None

    @classmethod
    def from_config(cls, cfg):
        """Build from a plain dict: {weights, child_params, gate_lo, ...}."""
        cfg = dict(cfg)
        return cls(weights=cfg.pop("weights"), child_params=cfg.pop("child_params", None), **cfg)

    def reset(self):
        for c in self.children: c.reset()
        self._out, self._last_t = 0.0, None

    def confidence(self, f):
        total = sum(self.weights.values()) or 1.0
        target = sum(self.weights[c.name] * c.confidence(f) for c in self.children) / total
        if self.gate_hi > 0:
            target *= ramp(f.speed, self.gate_lo, self.gate_hi)
        dt = 0.001 if self._last_t is None else max(f.t - self._last_t, 1e-4)
        self._last_t = f.t
        tau = self.attack_s if target > self._out else self.release_s
        self._out += (target - self._out) * (1.0 - math.exp(-dt / tau))
        return self._out


ALGORITHMS = {a.name: a for a in (Velocity, Distance, Straightness, Corrections)}
