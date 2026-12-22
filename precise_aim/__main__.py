# TaskLight · precise_aim/__main__.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
python -m precise_aim synth OUT.json [--seconds 30] [--seed 1]
python -m precise_aim record OUT.json [--seconds 20]
python -m precise_aim analyze FILE.json [--algo hybrid:balanced]
python -m precise_aim benchmark
python -m precise_aim view FILE.json
python -m precise_aim tune [--iterations 1500] [--save]
python -m precise_aim live [--dry-run] [--max-mult 2.0] [--algo hybrid:tuned] [--max-seconds N]
python -m precise_aim selftest
"""
import argparse, sys
from . import analyzer, synth
from .model import Recording


def main(argv=None):
    ap = argparse.ArgumentParser(prog="precise_aim")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("synth");  p.add_argument("out"); p.add_argument("--seconds", type=float, default=30); p.add_argument("--seed", type=int, default=1)
    p = sub.add_parser("record"); p.add_argument("out"); p.add_argument("--seconds", type=float, default=20)
    p = sub.add_parser("analyze");p.add_argument("file"); p.add_argument("--algo", default=None)
    sub.add_parser("benchmark")
    p = sub.add_parser("tune");   p.add_argument("--iterations", type=int, default=1500); p.add_argument("--seed", type=int, default=0); p.add_argument("--save", action="store_true")
    p = sub.add_parser("live")
    p.add_argument("--algo", default=None); p.add_argument("--max-mult", type=float, default=2.0)
    p.add_argument("--dry-run", action="store_true"); p.add_argument("--max-seconds", type=float, default=None)
    p.add_argument("--toggle-key", default="KEY_SCROLLLOCK")
    sub.add_parser("selftest")
    p = sub.add_parser("view");   p.add_argument("file")
    a = ap.parse_args(argv)

    if a.cmd == "synth":
        r = synth.generate(a.seconds, a.seed); r.save(a.out)
        print(f"wrote {len(r.samples)} samples ({r.duration:.1f}s) to {a.out}")
    elif a.cmd == "record":
        from . import recorder
        print(f"Recording {a.seconds:.0f}s — move the mouse normally (Ctrl+C to stop early)…")
        r = recorder.record(a.seconds); r.save(a.out)
        print(f"wrote {len(r.samples)} samples ({r.duration:.1f}s) to {a.out}")
    elif a.cmd == "analyze":
        r = Recording.load(a.file)
        for n in ([a.algo] if a.algo else analyzer.all_names()):
            confs = analyzer.run(r, analyzer.build(n))
            print(f"\n== {n} ==")
            print(analyzer.describe(r, confs))
            if r.labels:
                m = analyzer.evaluate(r, confs)
                print(f"turn conf {m['turn_conf']:.2f}  aim conf {m['aim_conf']:.2f}  "
                      f"latency {m['latency_s']*1000:.0f} ms  flips/s {m['flips_per_s']:.1f}")
    elif a.cmd == "benchmark":
        print(analyzer.format_benchmark(analyzer.benchmark()))
    elif a.cmd == "tune":
        import json
        from . import tune
        res = tune.tune(a.iterations, a.seed, progress=lambda i, sc: print(f"  iter {i}: {sc:.2f}"))
        print(f"\ntrain overall {res['train_overall']}   validation overall {res['validation_overall']}")
        for k in ("Precision", "Turn speed", "Smoothness", "Latency"):
            print(f"  {k:<11} train {res['train'][k]:.1f}   validation {res['validation'][k]:.1f}")
        if a.save:
            with open(analyzer.TUNED_PATH, "w") as f: json.dump(res, f, indent=2)
            print(f"saved to {analyzer.TUNED_PATH} (use algorithm 'hybrid:tuned')")
    elif a.cmd == "live":
        from . import live
        live.run(a.algo, a.max_mult, a.dry_run, a.toggle_key, a.max_seconds)
    elif a.cmd == "selftest":
        from . import live
        per, gain = live.selftest()
        print(f"{per*1e6:.0f} µs per input frame  (~{1/per:,.0f} frames/s capacity); "
              f"average gain on synthetic movement ×{gain:.2f}")
    elif a.cmd == "view":
        from . import viewer
        viewer.show(Recording.load(a.file))

if __name__ == "__main__":
    main()
