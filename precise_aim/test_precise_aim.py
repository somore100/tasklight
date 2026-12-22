# TaskLight · precise_aim/test_precise_aim.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""Run: python -m unittest precise_aim.test_precise_aim"""
import os, tempfile, unittest
from . import analyzer, synth
from .algorithms import FeatureExtractor, Velocity
from .model import Recording, Sample


class Tests(unittest.TestCase):
    def test_synth_deterministic_and_labelled(self):
        a, b = synth.generate(10, 3), synth.generate(10, 3)
        self.assertEqual([(s.t, s.dx, s.dy) for s in a.samples], [(s.t, s.dx, s.dy) for s in b.samples])
        self.assertEqual(len(a.samples), len(a.labels))
        self.assertTrue({"turn", "aim"} <= set(a.labels))

    def test_save_load_roundtrip(self):
        r = synth.generate(5, 1)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.json"); r.save(p); r2 = Recording.load(p)
        self.assertEqual(len(r.samples), len(r2.samples)); self.assertEqual(r.labels, r2.labels)

    def test_velocity_orders_fast_above_slow(self):
        def conf(speed):  # constant horizontal speed in counts/s, 1 kHz
            fx, v, c = FeatureExtractor(), Velocity(), 0
            for i in range(200):
                c = v.confidence(fx.update(Sample(i / 1000, int(speed / 1000), 0)))
            return c
        self.assertLess(conf(500), conf(4000)); self.assertLess(conf(4000), conf(9000))

    def test_hybrid_separates_turns_from_aiming(self):
        for name in ("hybrid:aggressive", "hybrid:balanced", "hybrid:precision"):
            rec = synth.generate(30, 7)
            m = analyzer.evaluate(rec, analyzer.run(rec, analyzer.build(name)))
            self.assertGreater(m["turn_conf"], m["aim_conf"] + 0.3, name)

    def test_speed_gate_blocks_slow_tracking(self):
        from .algorithms import Hybrid
        def conf(gate_hi):
            h, fx, c = Hybrid(weights={"straightness": 1.0}, gate_hi=gate_hi), FeatureExtractor(), 0
            for i in range(300):   # slow, perfectly straight movement: ~800 counts/s
                c = h.confidence(fx.update(Sample(i / 1000, 1 if i % 5 else 0, 0)))
            return c
        self.assertGreater(conf(0), 0.5)      # ungated: looks like a turn
        self.assertLess(conf(2500), 0.05)     # gated: stays precise

    def test_tuned_config_loads(self):
        if analyzer.tuned_config():
            rec = synth.generate(5, 9)
            self.assertEqual(len(analyzer.run(rec, analyzer.build("hybrid:tuned"))), len(rec.samples))

    def test_confidence_in_range(self):
        rec = synth.generate(10, 2)
        for n in analyzer.all_names():
            self.assertTrue(all(0.0 <= c <= 1.0 for c in analyzer.run(rec, analyzer.build(n))), n)

class EngineTests(unittest.TestCase):
    def _engine(self, **kw):
        from .live import SensitivityEngine
        return SensitivityEngine(analyzer.build("hybrid:balanced"), **kw)

    def test_bypass_is_exact(self):
        eng = self._engine(); eng.bypass = True
        rec = synth.generate(5, 4)
        for s in rec.samples:
            self.assertEqual(eng.process(s.t, s.dx, s.dy), (s.dx, s.dy))

    def test_gain_bounded_and_no_lost_counts(self):
        eng = self._engine(max_mult=2.0)
        rec = synth.generate(20, 5); ox = oy = ix = iy = 0
        for s in rec.samples:
            a, b = eng.process(s.t, s.dx, s.dy); ox += a; oy += b; ix += s.dx; iy += s.dy
        self.assertGreaterEqual(abs(ox) + abs(oy), (abs(ix) + abs(iy)) * 0.99)
        self.assertLessEqual(eng.out_total, eng.in_total * 2.0 + 5)

    def test_turn_amplified_micro_adjust_not(self):
        import random
        for func, expect_high in ((synth.turn, True), (synth.micro_adjust, False)):
            eng = self._engine(); rec = synth.Recording(labels=[])
            func(rec, 0.0, random.Random(3))
            for s in rec.samples: eng.process(s.t, s.dx, s.dy)
            gain = eng.out_total / eng.in_total
            (self.assertGreater if expect_high else self.assertLess)(gain, 1.4 if expect_high else 1.15)

    def test_speed_budget(self):
        from . import live
        per, _ = live.selftest(10)
        self.assertLess(per, 0.0005)   # < 0.5 ms per frame leaves headroom at 1 kHz

if __name__ == "__main__":
    unittest.main()
