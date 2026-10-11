# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""circles – Distanzrechnung, Homographie, Serienstatistik, Stufenempfehlung, PDF (Referenz 2.0.1)."""
import re
import unittest

from tests.support import FH, FW, px_of_mm, scale_corners
import circles


class Distances(unittest.TestCase):
    def test_real_diameter_per_stage_5_to_25(self):
        got = [circles.d_real(i, 5, 25) for i in range(len(circles.STAGES))]
        self.assertEqual(got, [30.0, 24.0, 20.0, 16.0, 14.0, 12.0, 10.0])

    def test_hit_radius_with_and_without_caliber(self):
        self.assertAlmostEqual(circles.r_eff(0, 5, 25, 9.0, True), 15.9)
        self.assertAlmostEqual(circles.r_eff(0, 5, 25, 9.0, False), 15.0)
        self.assertAlmostEqual(circles.r_eff(6, 3, 10, 9.0, True), 50 * 0.3 / 2 + 4.5 * 0.3)

    def test_clamp_stage(self):
        self.assertEqual([circles.clamp_stage(v) for v in (-3, 0, 6, 7, 99, "2")], [0, 0, 6, 6, 6, 2])

    def test_config_keys(self):
        self.assertEqual(set(circles.config()), {"stages", "real", "sim", "min_px", "up_rate", "up_series",
                                                 "up_min_shots", "down_rate", "down_series"})


class Homography(unittest.TestCase):
    def setUp(self):
        self.geo = circles.PaperGeometry(scale_corners(), FW, FH)          # 2 px je mm

    def test_center_maps_to_origin(self):
        x, y = self.geo.to_mm(*px_of_mm(*circles.CENTER_MM))
        self.assertAlmostEqual(x, 0, delta=0.01)
        self.assertAlmostEqual(y, 0, delta=0.01)

    def test_axes_right_plus_up_plus(self):
        x, y = self.geo.to_mm(*px_of_mm(circles.CENTER_MM[0] + 10, circles.CENTER_MM[1]))
        self.assertAlmostEqual(x, 10, delta=0.01)
        self.assertAlmostEqual(y, 0, delta=0.01)
        x, y = self.geo.to_mm(*px_of_mm(circles.CENTER_MM[0], circles.CENTER_MM[1] - 10))   # Papier-y nach oben = kleiner
        self.assertAlmostEqual(x, 0, delta=0.01)
        self.assertAlmostEqual(y, 10, delta=0.01)

    def test_px_per_mm(self):
        self.assertAlmostEqual(self.geo.px_per_mm(), 2.0, places=3)

    def test_roundtrip_corners(self):
        norm = self.geo.to_norm(circles.CORNERS_MM)
        for got, want in zip(norm, scale_corners()):
            self.assertAlmostEqual(got[0], want[0], places=4)
            self.assertAlmostEqual(got[1], want[1], places=4)

    def test_check_values(self):
        c = self.geo.check(0, 5, 25, 9.0, True)
        self.assertEqual(c["mm_per_px"], 0.5)
        self.assertEqual(c["circle_px"], 60.0)
        self.assertEqual(c["d_real"], 30.0)
        self.assertEqual(c["r_eff"], 15.9)
        self.assertTrue(c["allowed"])
        self.assertEqual(c["min_stage_ok"], 6)
        self.assertEqual(set(c), {"mm_per_px", "circle_px", "d_real", "r_eff", "allowed", "min_stage_ok"})

    def test_too_small_circle_not_allowed(self):
        geo = circles.PaperGeometry(scale_corners(k=0.2, ox=100, oy=60), FW, FH)
        c = geo.check(6, 5, 25, 9.0, True)                       # 10 mm · 0,2 = 2 px < 10 px
        self.assertFalse(c["allowed"])
        self.assertIsNone(c["min_stage_ok"])

    def test_geom_structure(self):
        g = self.geo.geom(0, 5, 25, 9.0, True)
        self.assertEqual(set(g), {"corners", "center", "circle", "circle_eff"})
        self.assertEqual((len(g["corners"]), len(g["circle"]), len(g["circle_eff"])), (4, 72, 72))
        cx, cy = px_of_mm(*circles.CENTER_MM)
        self.assertAlmostEqual(g["center"][0], cx, places=4)
        self.assertAlmostEqual(g["center"][1], cy, places=4)

    def test_perspective_trapezoid_roundtrip(self):
        corners = [[0.2, 0.15], [0.8, 0.2], [0.75, 0.9], [0.25, 0.85]]
        geo = circles.PaperGeometry(corners, FW, FH)
        for (nx, ny), mm in zip(corners, circles.CORNERS_MM):
            dx, dy = geo.to_mm(nx, ny)
            self.assertAlmostEqual(dx, mm[0] - circles.CENTER_MM[0], delta=0.01)
            self.assertAlmostEqual(dy, circles.CENTER_MM[1] - mm[1], delta=0.01)

    def test_wrong_corner_count_and_nonconvex_rejected(self):
        with self.assertRaises(ValueError):
            circles.PaperGeometry(scale_corners()[:3], FW, FH)
        c = scale_corners()
        c[0], c[1] = c[1], c[0]                                  # 2-1-3-4 → sich kreuzend
        with self.assertRaises(ValueError) as cm:
            circles.PaperGeometry(c, FW, FH)
        self.assertIn("konvex", str(cm.exception))


class SeriesStats(unittest.TestCase):
    def shots(self, dxdy, hit=True):
        return [{"dx": dx, "dy": dy, "hit": hit} for dx, dy in dxdy]

    def test_empty(self):
        s = circles.series_stats([], 0, 5, 25, 9.0, True)
        self.assertEqual((s["n"], s["hits"], s["rate"], s["mpi_x"], s["tendency"]), (0, 0, None, None, None))

    def test_basic_numbers(self):
        s = circles.series_stats(self.shots([(3, 4), (0, 0), (-3, -4)]), 0, 5, 25, 9.0, True)
        self.assertEqual((s["n"], s["hits"], s["rate"]), (3, 3, 1.0))
        self.assertEqual((s["mpi_x"], s["mpi_y"]), (0.0, 0.0))
        self.assertAlmostEqual(s["mean_dev"], (5 + 0 + 5) / 3, places=2)
        self.assertFalse(s["tendency"]["systematic"])            # n < 5

    def test_systematic_right_offset_right_hand(self):
        s = circles.series_stats(self.shots([(5, 0)] * 6), 0, 5, 25, 9.0, True, "R")
        t = s["tendency"]
        self.assertTrue(t["systematic"])
        self.assertEqual((t["dir"], t["mm"], t["sim_mm"]), ("rechts", 5.0, 25.0))
        self.assertEqual(t["hint"], "rechts (Rechtshand) → zu wenig Finger im Abzug oder Daumendruck.")

    def test_systematic_right_offset_left_hand_is_mirrored(self):
        s = circles.series_stats(self.shots([(5, 0)] * 6), 0, 5, 25, 9.0, True, "L")
        self.assertEqual(s["tendency"]["hint"], "rechts (Linkshand) → zu viel Finger im Abzug oder Schusshand drückt mit.")

    def test_low_offset_is_not_systematic(self):
        s = circles.series_stats(self.shots([(2, 0)] * 6), 0, 5, 25, 9.0, True)      # 2 mm < ¼ · 15 mm
        self.assertFalse(s["tendency"]["systematic"])
        self.assertIsNone(s["tendency"]["hint"])

    def test_vertical_hints(self):
        low = circles.series_stats(self.shots([(0, -6)] * 6), 0, 5, 25, 9.0, True)["tendency"]
        high = circles.series_stats(self.shots([(0, 6)] * 6), 0, 5, 25, 9.0, True)["tendency"]
        self.assertEqual((low["dir"], high["dir"]), ("tief", "hoch"))
        self.assertTrue(low["hint"].startswith("tief → Mucken"))
        self.assertTrue(high["hint"].startswith("hoch → Nachdrücken"))

    def test_hits_counted_from_flag(self):
        shots = self.shots([(0, 0)] * 3) + self.shots([(9, 9)] * 2, hit=False)
        s = circles.series_stats(shots, 0, 5, 25, 9.0, True)
        self.assertEqual((s["hits"], s["rate"]), (3, 0.6))

    def test_direction_table(self):
        d = circles._direction
        self.assertEqual([d(0, 0), d(5, 0), d(-5, 0), d(0, 5), d(0, -5), d(5, 5), d(-5, -5)],
                         ["zentral", "rechts", "links", "hoch", "tief", "rechts hoch", "links tief"])


def series(stage, hits, shots=20, sim=25):
    return {"stage": stage, "sim_m": sim, "n_shots": shots, "n_hits": hits}


class Recommendation(unittest.TestCase):
    def test_no_series_starts_at_stage_zero(self):
        r = circles.recommend([], 25)
        self.assertEqual((r["stage"], r["action"]), (0, "start"))
        self.assertIn("Noch keine Serie auf 25 m", r["text"])

    def test_other_distance_is_ignored(self):
        r = circles.recommend([series(3, 20, sim=15)], 25)
        self.assertEqual(r["action"], "start")

    def test_three_good_series_with_enough_shots_go_smaller(self):
        r = circles.recommend([series(0, 20)] * 3, 25)
        self.assertEqual((r["stage"], r["action"]), (1, "down"))
        self.assertTrue(r["text"].startswith("Kleiner: Stufe 2"))

    def test_two_good_series_hold(self):
        r = circles.recommend([series(0, 20)] * 2, 25)
        self.assertEqual((r["stage"], r["action"]), (0, "hold"))

    def test_too_few_shots_hold_with_hint(self):
        r = circles.recommend([series(0, 10, shots=10)] * 3, 25)
        self.assertEqual(r["action"], "hold")
        self.assertIn("noch mind. 30 Schuss", r["text"])

    def test_two_bad_series_go_larger(self):
        r = circles.recommend([series(2, 5)] * 2, 25)
        self.assertEqual((r["stage"], r["action"]), (1, "up"))
        self.assertTrue(r["text"].startswith("Größer: Stufe 2"))

    def test_bad_series_on_first_stage_stay(self):
        self.assertEqual(circles.recommend([series(0, 5)] * 2, 25)["action"], "hold")

    def test_smallest_stage_mastered(self):
        r = circles.recommend([series(6, 20)] * 3, 25)
        self.assertEqual((r["stage"], r["action"]), (6, "max"))

    def test_current_stage_is_that_of_newest_series(self):
        r = circles.recommend([series(1, 20), series(0, 20), series(0, 20), series(0, 20)], 25)
        self.assertEqual(r["stage"], 1)
        self.assertEqual(r["action"], "hold")


class Pdf(unittest.TestCase):
    def test_structure_and_offsets(self):
        data = circles.pdf(5, 25, [0, 1, 2])
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertTrue(data.endswith(b"%%EOF\n"))
        self.assertIn(b"/Count 3", data)
        start = int(re.search(rb"startxref\n(\d+)\n", data).group(1))
        self.assertEqual(data[start:start + 4], b"xref")
        n = int(re.search(rb"xref\n0 (\d+)\n", data).group(1))
        offs = re.findall(rb"(\d{10}) 00000 n \n", data)
        self.assertEqual(len(offs), n - 1)
        for i, off in enumerate(offs, start=1):
            self.assertEqual(data[int(off):int(off) + len(b"%d 0 obj" % i)], b"%d 0 obj" % i)

    def test_pages_for_all_stages(self):
        data = circles.pdf(3, 10, list(range(len(circles.STAGES))))
        self.assertIn(b"/Count 7", data)

    def test_deterministic(self):
        self.assertEqual(circles.pdf(5, 25, [0]), circles.pdf(5, 25, [0]))


if __name__ == "__main__":
    unittest.main()
