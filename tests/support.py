# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Gemeinsame Hilfen für die Tests (synthetische, reproduzierbare Daten)."""
import math
import tempfile
from pathlib import Path

FW, FH = 1280, 720


def scale_corners(k=2.0, ox=100.0, oy=60.0, fw=FW, fh=FH):
    """Normierte Eckpunkte 1–4 für eine reine Skalierung+Verschiebung Papier-mm → Pixel.

    Pixel = (ox + k·(x_mm − 15), oy + k·(y_mm − 15)); k = Pixel je mm."""
    import circles
    return [[(ox + k * (x - 15.0)) / fw, (oy + k * (y - 15.0)) / fh] for x, y in circles.CORNERS_MM]


def px_of_mm(x_mm, y_mm, k=2.0, ox=100.0, oy=60.0, fw=FW, fh=FH):
    """Normierte Bildkoordinate für einen Papierpunkt (passend zu scale_corners)."""
    return (ox + k * (x_mm - 15.0)) / fw, (oy + k * (y_mm - 15.0)) / fh


def circle_points(cx, cy, rx, ry, angle_deg, n, fw, fh):
    """n Punkte auf einer (gedrehten) Ellipse, als normierte Koordinaten."""
    t = math.radians(angle_deg)
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = rx * math.cos(a), ry * math.sin(a)
        pts.append([(cx + x * math.cos(t) - y * math.sin(t)) / fw, (cy + x * math.sin(t) + y * math.cos(t)) / fh])
    return pts


def tmp_dir():
    return Path(tempfile.mkdtemp(prefix="lasergun-case-"))
