# TaskLight · precise_aim/tune.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
Random-search tuner for the hybrid model.

Features are computed once per recording and reused for every candidate, so a
few thousand candidates run in about a minute. Candidates are scored on TRAIN
recordings; the winner is re-scored on separate VALIDATION recordings so you can
see overfitting. Scores come from synthetic data: treat the result as a better
starting point, not as truth about your hands.
"""
import json, random
from . import analyzer, synth
from .algorithms import FeatureExtractor, Hybrid

TRAIN_SEEDS = (1, 2, 3, 4, 5)
VAL_SEEDS = (101, 102, 103, 104, 105)

# Guard rails so the winner stays predictable instead of exploiting the
# synthetic data (a razor-thin gate or near-instant release would flicker on
# real, noisier movement).
MIN_GATE_WIDTH = 800.0
MIN_ATTACK_S = 0.003
MIN_RELEASE_S = 0.060


def _prepare(seeds, seconds):
    out = []
    for sd in seeds:
        rec = synth.generate(seconds, sd)
        fx = FeatureExtractor()
        out.append((rec, [fx.update(s) for s in rec.samples]))
    return out


def _score(cfg, data):
    ms = []
    for rec, feats in data:
        h = Hybrid.from_config(cfg)
        ms.append(analyzer.evaluate(rec, [h.confidence(f) for f in feats]))
    avg = {k: sum(m[k] for m in ms) / len(ms) for k in ms[0]}
    r = analyzer.rate(avg, 8)
    return r["Overall"], r


def _random_config(rng):
    w = {n: rng.random() for n in ("velocity", "distance", "straightness", "corrections")}
    w = {n: round(v, 3) for n, v in w.items() if v > 0.08}
    v_lo = rng.uniform(500, 2500); g_lo = rng.uniform(300, 1500)
    d_lo = rng.uniform(50, 400); s_lo = rng.uniform(0.3, 0.7)
    return {
        "weights": w or {"velocity": 1.0},
        "child_params": {
            "velocity": {"v_lo": v_lo, "v_hi": v_lo + rng.uniform(2000, 8000)},
            "distance": {"d_lo": d_lo, "d_hi": d_lo + rng.uniform(400, 1800)},
            "straightness": {"s_lo": s_lo, "s_hi": min(1.0, s_lo + rng.uniform(0.2, 0.5))},
            "corrections": {"max_reversals": rng.randint(2, 5)},
        },
        "gate_lo": g_lo, "gate_hi": g_lo + rng.uniform(MIN_GATE_WIDTH, 4000),
        "attack_s": rng.uniform(MIN_ATTACK_S, 0.03), "release_s": rng.uniform(MIN_RELEASE_S, 0.3),
    }


def _round(x):
    if isinstance(x, dict): return {k: _round(v) for k, v in x.items()}
    return round(x, 4) if isinstance(x, float) else x


def tune(iterations=1500, seed=0, seconds=20.0, progress=None):
    rng = random.Random(seed)
    train, val = _prepare(TRAIN_SEEDS, seconds), _prepare(VAL_SEEDS, seconds)
    best, best_s = None, -1.0
    for i in range(iterations):
        cfg = _random_config(rng)
        s, _ = _score(cfg, train)
        if s > best_s:
            best, best_s = cfg, s
            if progress: progress(i, s)
    # local refinement: jitter the best config
    for i in range(iterations // 3):
        cfg = _perturb(best, rng)
        s, _ = _score(cfg, train)
        if s > best_s: best, best_s = cfg, s
    train_s, train_r = _score(best, train)
    val_s, val_r = _score(best, val)
    return {"config": _round(best), "train": _round(train_r), "validation": _round(val_r),
            "train_overall": round(train_s, 3), "validation_overall": round(val_s, 3)}


def _perturb(cfg, rng, amt=0.15):
    def j(v): return v * (1 + rng.uniform(-amt, amt)) if isinstance(v, float) else v
    new = json.loads(json.dumps(cfg))
    new["weights"] = {k: max(0.01, j(v)) for k, v in new["weights"].items()}
    for sub in new["child_params"].values():
        for k, v in list(sub.items()): sub[k] = j(v)
    for k in ("gate_lo", "gate_hi", "attack_s", "release_s"): new[k] = j(new[k])
    new["gate_hi"] = max(new["gate_hi"], new["gate_lo"] + MIN_GATE_WIDTH)
    new["attack_s"] = max(new["attack_s"], MIN_ATTACK_S)
    new["release_s"] = max(new["release_s"], MIN_RELEASE_S)
    for sub, (lo, hi) in (("velocity", ("v_lo", "v_hi")), ("distance", ("d_lo", "d_hi")),
                          ("straightness", ("s_lo", "s_hi"))):
        p = new["child_params"][sub]
        if p[hi] <= p[lo]: p[hi] = p[lo] + (0.05 if sub == "straightness" else 100)
    return new
