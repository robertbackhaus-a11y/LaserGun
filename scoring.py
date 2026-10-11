# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ziel-Geometrie und Wertung.

Koordinaten kommen normalisiert (0..1) vom Browser, gerechnet wird in Pixeln,
damit die Ellipsen-Geometrie bei jedem Seitenverhältnis stimmt.
"""
import math

import cv2
import numpy as np


class Target:
    def __init__(self, kind, points, fw, fh, outer=1, name=""):
        self.kind = kind if kind in ("ring", "zone") else "zone"
        self.outer = int(max(1, min(10, outer)))      # Wert des äußersten Rings
        self.rings = 11 - self.outer                  # Anzahl Ringe bis zur 10
        self.points = [[float(x), float(y)] for x, y in points]
        self.fw, self.fh = int(fw), int(fh)
        self.name = name or ""
        self.px = np.array([[x * self.fw, y * self.fh] for x, y in self.points], dtype=np.float32)
        self.ellipse = None
        if self.kind == "ring" and len(self.px) >= 3:
            if len(self.px) >= 5:
                (cx, cy), (w, h), ang = cv2.fitEllipse(self.px)
            else:  # zu wenig Punkte für Ellipse -> Kreis-Näherung
                cx, cy = self.px.mean(axis=0)
                r = float(np.linalg.norm(self.px - [cx, cy], axis=1).mean())
                w = h = 2 * r
                ang = 0.0
            self.ellipse = (float(cx), float(cy), float(w) / 2, float(h) / 2, float(ang))

    @classmethod
    def from_dict(cls, d, fw, fh):
        return cls(d.get("kind", "zone"), d.get("points", []), fw, fh,
                   d.get("outer", 1), d.get("name", ""))

    @property
    def valid(self):
        return len(self.points) >= 3

    def _radius(self, nx, ny):
        """Normierter Ellipsenradius: 0 = Zentrum, 1 = Außenkante äußerster Ring."""
        cx, cy, a, b, ang = self.ellipse
        t = math.radians(ang)
        dx, dy = nx * self.fw - cx, ny * self.fh - cy
        xr = dx * math.cos(t) + dy * math.sin(t)
        yr = -dx * math.sin(t) + dy * math.cos(t)
        return math.hypot(xr / max(a, 1e-6), yr / max(b, 1e-6))

    def contains(self, nx, ny):
        if not self.valid:
            return False
        if self.ellipse and self._radius(nx, ny) <= 1.0:
            return True
        return cv2.pointPolygonTest(self.px.reshape(-1, 1, 2),
                                    (nx * self.fw, ny * self.fh), False) >= 0

    def score(self, nx, ny):
        """Ringwert (outer..10), 0 außerhalb der Ringe, None bei Zonen."""
        if self.kind != "ring" or not self.ellipse:
            return None
        r = self._radius(nx, ny)
        if r > 1.0:
            return 0
        return min(10, self.outer + int((1.0 - r) * self.rings))

    def to_dict(self):
        e = None
        if self.ellipse:
            cx, cy, a, b, ang = self.ellipse
            e = {"cx": cx, "cy": cy, "a": a, "b": b, "angle": ang}
        return {"kind": self.kind, "points": self.points, "outer": self.outer,
                "rings": self.rings, "name": self.name,
                "fw": self.fw, "fh": self.fh, "ellipse": e}
