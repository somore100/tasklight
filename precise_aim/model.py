# TaskLight · precise_aim/model.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""Data model: raw relative-mouse samples and recordings (save/load as JSON)."""
import json, time
from dataclasses import dataclass, field

FORMAT_VERSION = 1


@dataclass
class Sample:
    t: float    # seconds since recording start
    dx: int     # relative counts (raw mouse units)
    dy: int


@dataclass
class Recording:
    samples: list = field(default_factory=list)
    labels: list = None          # optional per-sample ground truth: "turn" | "aim"
    meta: dict = field(default_factory=dict)

    @property
    def duration(self):
        return self.samples[-1].t if self.samples else 0.0

    def save(self, path):
        data = {
            "version": FORMAT_VERSION,
            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "meta": self.meta,
            "samples": [[round(s.t, 6), s.dx, s.dy] for s in self.samples],
        }
        if self.labels is not None:
            data["labels"] = self.labels
        with open(path, "w") as f:
            json.dump(data, f)

    @classmethod
    def load(cls, path):
        with open(path) as f:
            d = json.load(f)
        return cls([Sample(t, dx, dy) for t, dx, dy in d["samples"]],
                   d.get("labels"), d.get("meta", {}))
