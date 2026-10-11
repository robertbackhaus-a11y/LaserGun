# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""scoring.Target – Referenzverhalten von 2.0.1 (Ringe, Ellipsen, Polygone, Randfälle)."""
import unittest

from tests import support  # noqa: F401  (stellt die Sandbox sicher)
import scoring
from tests.support import circle_points

FW = FH = 1000


def circle_target(r_px=100, outer=1, kind="ring"):
    """4 Punkte → exakte Kreisnäherung (Mittelpunkt 500|500)."""
    c = 500
    pts = [[(c + r_px) / FW, c / FH], [(c - r_px) / FW, c / FH], [c / FW, (c + r_px) / FH], [c / FW, (c - r_px) / FH]]
    return scoring.Target(kind, pts, FW, FH, outer)


def at(r_px, dx_unit=1.0):
    """Normierte Koordinate im Abstand r_px (Pixel) vom Mittelpunkt (nach rechts)."""
    return (500 + r_px * dx_unit) / FW, 500 / FH


class TargetBasics(unittest.TestCase):
    def test_kind_is_coerced_to_zone(self):
        self.assertEqual(scoring.Target("quatsch", [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]], FW, FH).kind, "zone")

    def test_outer_is_clamped_and_rings_derived(self):
        pts = [[0.4, 0.5], [0.6, 0.5], [0.5, 0.6], [0.5, 0.4]]
        for given, expected in ((0, 1), (1, 1), (5, 5), (10, 10), (99, 10)):
            t = scoring.Target("ring", pts, FW, FH, given)
            self.assertEqual(t.outer, expected)
            self.assertEqual(t.rings, 11 - expected)

    def test_valid_needs_three_points(self):
        self.assertFalse(scoring.Target("zone", [[0.1, 0.1], [0.2, 0.2]], FW, FH).valid)
        self.assertTrue(scoring.Target("zone", [[0.1, 0.1], [0.2, 0.2], [0.3, 0.1]], FW, FH).valid)

    def test_four_points_give_exact_circle(self):
        t = circle_target(100)
        cx, cy, a, b, ang = t.ellipse
        self.assertAlmostEqual(cx, 500, places=3)
        self.assertAlmostEqual(cy, 500, places=3)
        self.assertAlmostEqual(a, 100, places=3)
        self.assertAlmostEqual(b, 100, places=3)
        self.assertEqual(ang, 0.0)


class RingScoring(unittest.TestCase):
    """Wertung = min(10, outer + int((1 − r)·rings)); 0 außerhalb; Randwerte bewusst nicht festgelegt."""

    def test_outer_one(self):
        t = circle_target(100, outer=1)
        expected = {0: 10, 5: 10, 15: 9, 25: 8, 35: 7, 45: 6, 55: 5, 65: 4, 75: 3, 85: 2, 95: 1, 105: 0, 300: 0}
        for r_px, score in expected.items():
            self.assertEqual(t.score(*at(r_px)), score, f"r={r_px}px")

    def test_outer_five_has_six_rings(self):
        t = circle_target(100, outer=5)
        expected = {0: 10, 55: 7, 95: 5, 105: 0}
        for r_px, score in expected.items():
            self.assertEqual(t.score(*at(r_px)), score, f"r={r_px}px")

    def test_score_is_symmetric_in_all_directions(self):
        t = circle_target(100)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            self.assertEqual(t.score((500 + 55 * dx) / FW, (500 + 55 * dy) / FH), 5)

    def test_zone_target_has_no_score(self):
        t = circle_target(100, kind="zone")
        self.assertIsNone(t.score(*at(0)))

    def test_ring_contains_via_ellipse_even_outside_polygon(self):
        t = circle_target(100)                       # Polygon = Raute, Ellipse = Kreis
        diag = (500 + 63.6) / FW, (500 + 63.6) / FH  # Abstand ≈ 90 px, außerhalb der Raute
        self.assertTrue(t.contains(*diag))
        self.assertEqual(t.score(*diag), 2)

    def test_point_in_polygon_but_outside_ellipse_scores_zero(self):
        # Zonen-/Polygonbereich enthält den Punkt, die Ringellipse nicht → Treffer auf das Ziel mit Wert 0
        pts = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]
        t = scoring.Target("ring", pts, FW, FH, 1)
        t.ellipse = (500.0, 500.0, 100.0, 100.0, 0.0)        # kleine Ringellipse in großem Polygon (Whitebox)
        corner_near = (0.12, 0.12)
        self.assertTrue(t.contains(*corner_near))
        self.assertEqual(t.score(*corner_near), 0)


class RotatedEllipse(unittest.TestCase):
    def setUp(self):
        pts = circle_points(500, 400, 150, 60, 30, 12, FW, FH)
        self.t = scoring.Target("ring", pts, FW, FH, 1)

    def test_fit_parameters(self):
        cx, cy, a, b, _ = self.t.ellipse
        self.assertAlmostEqual(cx, 500, delta=0.5)
        self.assertAlmostEqual(cy, 400, delta=0.5)
        self.assertAlmostEqual(max(a, b), 150, delta=0.5)
        self.assertAlmostEqual(min(a, b), 60, delta=0.5)

    def test_score_is_anisotropic(self):
        import math
        t = math.radians(30)
        major = (500 + 82.5 * math.cos(t)) / FW, (400 + 82.5 * math.sin(t)) / FH          # 0,55 · a
        minor = (500 - 33 * math.sin(t)) / FW, (400 + 33 * math.cos(t)) / FH              # 0,55 · b
        beyond = (500 - 82.5 * math.sin(t)) / FW, (400 + 82.5 * math.cos(t)) / FH         # 82,5 px quer → außerhalb
        self.assertEqual(self.t.score(*major), 5)
        self.assertEqual(self.t.score(*minor), 5)
        self.assertEqual(self.t.score(*beyond), 0)


class ZonePolygon(unittest.TestCase):
    def setUp(self):
        self.t = scoring.Target("zone", [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]], FW, FH)

    def test_inside_outside(self):
        self.assertTrue(self.t.contains(0.5, 0.5))
        self.assertFalse(self.t.contains(0.1, 0.5))
        self.assertFalse(self.t.contains(0.5, 0.85))

    def test_vertex_and_edge_count_as_inside(self):          # pointPolygonTest >= 0
        self.assertTrue(self.t.contains(0.2, 0.2))
        self.assertTrue(self.t.contains(0.5, 0.2))

    def test_invalid_target_contains_nothing(self):
        t = scoring.Target("zone", [[0.1, 0.1], [0.2, 0.2]], FW, FH)
        self.assertFalse(t.contains(0.15, 0.15))


class Serialization(unittest.TestCase):
    def test_to_dict_keys_and_roundtrip(self):
        t = circle_target(100, outer=3)
        d = t.to_dict()
        self.assertEqual(set(d), {"kind", "points", "outer", "rings", "name", "fw", "fh", "ellipse"})
        self.assertEqual(set(d["ellipse"]), {"cx", "cy", "a", "b", "angle"})
        self.assertEqual((d["kind"], d["outer"], d["rings"], d["fw"], d["fh"]), ("ring", 3, 8, FW, FH))
        again = scoring.Target.from_dict(d, FW, FH)
        self.assertEqual(again.to_dict(), d)

    def test_zone_has_no_ellipse(self):
        d = circle_target(100, kind="zone").to_dict()
        self.assertIsNone(d["ellipse"])

    def test_from_dict_defaults(self):
        t = scoring.Target.from_dict({}, FW, FH)
        self.assertEqual((t.kind, t.outer, t.valid), ("zone", 1, False))


if __name__ == "__main__":
    unittest.main()
