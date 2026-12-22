# TaskLight · precise_aim/synth.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""Deterministic synthetic mouse recordings with ground-truth labels."""
import math, random
from .model import Sample, Recording


def _emit(rec, t0, dur, speed_fn, angle, label, rng, wobble=0.0):
    """Emit 1 kHz samples whose speed follows speed_fn(tau in 0..1) counts/s."""
    ax = ay = 0.0
    n = int(dur * 1000)
    for i in range(n):
        tau = (i + 0.5) / n
        v = speed_fn(tau) / 1000.0                    # counts per ms
        a = angle + (rng.gauss(0, wobble) if wobble else 0.0)
        ax += v * math.cos(a); ay += v * math.sin(a)
        dx, dy = int(round(ax)), int(round(ay))
        if dx or dy:
            rec.samples.append(Sample(t0 + (i + 1) / 1000.0, dx, dy))
            rec.labels.append(label)
            ax -= dx; ay -= dy
    return t0 + dur


def _bell(dist, dur):          # minimum-jerk speed profile
    return lambda tau: dist / dur * 30 * tau**2 * (1 - tau)**2

def _flat(speed):
    return lambda tau: speed


def turn(rec, t, rng):
    dist, dur = rng.uniform(1500, 6000), rng.uniform(0.22, 0.5)
    ang = rng.choice([0, math.pi]) + rng.gauss(0, 0.12)
    return _emit(rec, t, dur, _bell(dist, dur), ang, "turn", rng, wobble=0.04)

def micro_adjust(rec, t, rng):
    ang = rng.uniform(0, 2 * math.pi)
    for _ in range(rng.randint(3, 6)):
        if rng.random() < 0.6: ang += math.pi + rng.gauss(0, 0.5)      # reverse
        else:                  ang += rng.gauss(0, 0.8)
        dist, dur = rng.uniform(8, 60), rng.uniform(0.06, 0.15)
        t = _emit(rec, t, dur, _bell(dist, dur), ang, "aim", rng, wobble=0.1)
        t += rng.uniform(0.04, 0.2)
    return t

def tracking(rec, t, rng):
    ang, dur = rng.uniform(0, 2 * math.pi), rng.uniform(0.4, 0.9)
    return _emit(rec, t, dur, _flat(rng.uniform(300, 900)), ang, "aim", rng, wobble=0.25)

def flick(rec, t, rng):
    """Fast, short move onto a nearby target, then settle. Labelled aim."""
    ang, dist, dur = rng.uniform(0, 2 * math.pi), rng.uniform(300, 800), rng.uniform(0.06, 0.1)
    t = _emit(rec, t, dur, _bell(dist, dur), ang, "aim", rng, wobble=0.05)
    return micro_adjust(rec, t + 0.05, rng)


SCENARIOS = [(turn, 3), (micro_adjust, 3), (tracking, 2), (flick, 2)]


def generate(seconds=30.0, seed=1):
    rng = random.Random(seed)
    rec = Recording(labels=[], meta={"synthetic": True, "seed": seed})
    funcs = [f for f, w in SCENARIOS for _ in range(w)]
    t = 0.2
    while t < seconds:
        t = rng.choice(funcs)(rec, t, rng) + rng.uniform(0.15, 0.6)
    return rec
