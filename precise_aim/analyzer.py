# TaskLight · precise_aim/analyzer.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""Run algorithms over a recording; compare and rate them."""
import json, math, os
from .algorithms import FeatureExtractor, ALGORITHMS, Hybrid, PROFILES
from . import synth


TUNED_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tuned.json")

def tuned_config():
    """The saved result of `python -m precise_aim tune`, or None."""
    try:
        with open(TUNED_PATH) as f: return json.load(f)
    except (OSError, ValueError): return None

def build(name):
    """'velocity', 'distance', ..., 'hybrid:aggressive', 'hybrid:tuned'."""
    if name.startswith("hybrid"):
        prof = name.split(":", 1)[1] if ":" in name else "balanced"
        if prof == "tuned":
            h = Hybrid.from_config(tuned_config()["config"])
        else:
            h = Hybrid(weights=PROFILES[prof])
        h.name = f"hybrid:{prof}"
        return h
    return ALGORITHMS[name]()

def all_names():
    names = list(ALGORITHMS) + [f"hybrid:{p}" for p in PROFILES]
    return names + (["hybrid:tuned"] if tuned_config() else [])


def run(recording, algo):
    """Per-sample confidence list for one algorithm."""
    fx = FeatureExtractor(); algo.reset()
    return [algo.confidence(fx.update(s)) for s in recording.samples]


def multiplier(conf, low=1.0, high=2.5):
    """Sensitivity multiplier for a confidence value."""
    return low + (high - low) * conf


def adjusted_path(recording, confs, low=1.0, high=2.5):
    """Integrated (raw, adjusted) positions, to visualise the effect."""
    rx = ry = ax = ay = 0.0
    raw, adj = [], []
    for s, c in zip(recording.samples, confs):
        m = multiplier(c, low, high)
        rx += s.dx; ry += s.dy; ax += s.dx * m; ay += s.dy * m
        raw.append((rx, ry)); adj.append((ax, ay))
    return raw, adj


def _mean(xs): xs = list(xs); return sum(xs) / len(xs) if xs else 0.0

def _segments(labels, want):
    out, start = [], None
    for i, l in enumerate(labels + [None]):
        if l == want and start is None: start = i
        elif l != want and start is not None: out.append((start, i)); start = None
    return out


def evaluate(recording, confs):
    """Metrics against labelled data (needs recording.labels)."""
    labels = recording.labels
    turn_c = [c for c, l in zip(confs, labels) if l == "turn"]
    aim_c  = [c for c, l in zip(confs, labels) if l == "aim"]
    # unwanted changes: threshold crossings per second
    flips = sum(1 for a, b in zip(confs, confs[1:]) if (a >= .5) != (b >= .5))
    # reaction time: start of each turn segment until confidence >= 0.5
    lats = []
    for a, b in _segments(labels, "turn"):
        hit = next((recording.samples[i].t for i in range(a, b) if confs[i] >= .5), None)
        lats.append((hit - recording.samples[a].t) if hit is not None else 0.3)
    return {
        "turn_conf": _mean(turn_c), "aim_conf": _mean(aim_c),
        "flips_per_s": flips / max(recording.duration, 1e-9),
        "latency_s": _mean(lats),
    }


def rate(metrics, complexity):
    """Map metrics to the 0-10 scores from the design doc."""
    precision  = 10 * (1 - metrics["aim_conf"])
    turn_speed = 10 * metrics["turn_conf"]
    smooth     = 10 * max(0.0, 1 - metrics["flips_per_s"] / 20)
    latency    = 10 * max(0.0, 1 - metrics["latency_s"] / 0.15)
    r = {"Precision": precision, "Turn speed": turn_speed,
         "Smoothness": smooth, "Latency": latency, "Complexity": complexity}
    r["Overall"] = _mean([precision, turn_speed, smooth, latency])
    return r


def benchmark(names=None, seeds=(1, 2, 3, 4, 5), seconds=30.0):
    """Rate algorithms on synthetic labelled recordings. Returns {name: ratings}."""
    out = {}
    for n in (names or all_names()):
        ms = []
        for sd in seeds:
            rec = synth.generate(seconds, sd)
            a = build(n)
            ms.append(evaluate(rec, run(rec, a)))
        avg = {k: _mean(m[k] for m in ms) for k in ms[0]}
        out[n] = rate(avg, build(n).complexity); out[n]["_metrics"] = avg
    return out


def format_benchmark(res):
    cols = ["Precision", "Turn speed", "Smoothness", "Latency", "Complexity", "Overall"]
    lines = [f"{'algorithm':<22}" + "".join(f"{c:>12}" for c in cols)]
    for n, r in sorted(res.items(), key=lambda kv: -kv[1]["Overall"]):
        lines.append(f"{n:<22}" + "".join(f"{r[c]:>9.1f}/10" for c in cols))
    return "\n".join(lines)


def describe(recording, confs):
    """Plain stats for an unlabelled (real) recording."""
    moving = len(confs) or 1
    hi = sum(c >= .5 for c in confs)
    flips = sum(1 for a, b in zip(confs, confs[1:]) if (a >= .5) != (b >= .5))
    return (f"samples: {len(confs)}   duration: {recording.duration:.1f}s\n"
            f"mean confidence: {_mean(confs):.2f}   time in 'turning' (>=0.5): {100*hi/moving:.0f}%\n"
            f"threshold crossings: {flips} ({flips/max(recording.duration,1e-9):.1f}/s)")
