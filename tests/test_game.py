# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""game – Übungen, Zonenklassifikation, Geometrie, Statistik, Empfehlung, PDF (Referenz 2.0.1).

tests/golden_game_v2.0.1.json wurde mit dem unveränderten Code von v2.0.1 erzeugt (sim_options, eff_sim und eine
1-cm-Rasterklassifikation je Übung). Änderungen an Scheibengeometrien oder Zonen fallen dadurch auf.
"""
import hashlib
import json
import math
import re
import unittest
from pathlib import Path

import numpy as np

from tests.support import FH, FW, px_of_mm, scale_corners
import game

GOLDEN = json.loads((Path(__file__).parent / "golden_game_v2.0.1.json").read_text(encoding="utf-8"))


class Catalogue(unittest.TestCase):
    def test_nine_exercises_in_order(self):
        self.assertEqual(len(game.ORDER), 9)
        self.assertEqual(game.ORDER[0], "sau_front")
        self.assertEqual(set(game.ORDER), set(game.EXERCISES))
        self.assertEqual(sorted(GOLDEN), sorted(game.ORDER))

    def test_every_exercise_has_an_A_zone_and_C_zone(self):
        for ex_id, ex in game.EXERCISES.items():
            ids = {z["id"] for z in ex["zones"]}
            self.assertIn("A", ids, ex_id)
            self.assertIn("C", ids, ex_id)
            self.assertTrue(ids <= {"A", "B", "C"}, ex_id)

    def test_unknown_exercise(self):
        with self.assertRaises(ValueError):
            game.get("gibt_es_nicht")

    def test_config_structure(self):
        c = game.config()
        self.assertEqual(set(c), {"real", "sim", "species", "views", "order", "min_px", "points", "style", "exercises"})
        self.assertEqual(c["points"], {"A": 5, "B": 3, "C": 0})
        self.assertEqual(len(c["exercises"]), 9)
        for e in c["exercises"].values():
            self.assertEqual(set(e), {"title", "species", "view", "tip", "zones"})

    def test_bbox_and_anchor_match_golden(self):
        for ex_id, row in GOLDEN.items():
            ex = game.get(ex_id)
            self.assertEqual([round(v, 4) for v in ex["bbox"]], row["bbox"], ex_id)
            self.assertEqual([round(v, 4) for v in ex["anchor"]], row["anchor"], ex_id)


class GoldenGeometry(unittest.TestCase):
    def test_sim_options_and_effective_distance(self):
        for ex_id, row in GOLDEN.items():
            ex = game.get(ex_id)
            for real, opts in row["sim_options"].items():
                self.assertEqual(game.sim_options(ex, float(real)), opts, f"{ex_id} {real}")
            for key, want in row["eff"].items():
                real, sim = key.split("/")
                self.assertEqual(game.eff_sim(ex, float(real), float(sim)), want, f"{ex_id} {key}")

    def test_grid_classification_matches_golden(self):
        for ex_id, row in GOLDEN.items():
            ex = game.get(ex_id)
            x0, y0, x1, y1 = ex["bbox"]
            xs = np.arange(math.floor(x0) - 2, math.ceil(x1) + 3, 1.0)
            ys = np.arange(math.floor(y0) - 2, math.ceil(y1) + 3, 1.0)
            self.assertEqual([len(xs), len(ys)], row["grid_n"], ex_id)
            cnt, h = {}, hashlib.sha256()
            for y in ys:
                for x in xs:
                    z = game.classify(ex, float(x), float(y))[0] or "-"
                    cnt[z] = cnt.get(z, 0) + 1
                    h.update(z.encode())
            self.assertEqual(cnt, row["grid"], ex_id)
            self.assertEqual(h.hexdigest(), row["grid_sha"], ex_id)


class Classification(unittest.TestCase):
    def test_front_head(self):
        ex = game.get("sau_front")
        self.assertEqual(game.classify(ex, 0, 4)[:2], ("A", 5))
        self.assertEqual(game.classify(ex, 0, 6.5)[:2], ("A", 5))        # Rand der Ellipse zählt (<= 1)
        self.assertEqual(game.classify(ex, 0, 6.51)[:2], ("C", 0))
        self.assertEqual(game.classify(ex, 30, 30), (None, 0, "Fehlschuss"))

    def test_side_head_zones_and_priority(self):
        ex = game.get("sau_side")
        self.assertEqual(game.classify(ex, -8, -1)[:2], ("A", 5))
        self.assertEqual(game.classify(ex, -16, -0.5)[:2], ("B", 3))
        self.assertEqual(game.classify(ex, 0, 3)[:2], ("C", 0))

    def test_body_shot(self):
        ex = game.get("sau_kammer")
        self.assertEqual(game.classify(ex, 104, 66)[:2], ("A", 5))
        self.assertEqual(game.classify(ex, 100, 31)[:2], ("B", 3))
        self.assertEqual(game.classify(ex, 60, 60)[:2], ("C", 0))
        self.assertEqual(game.classify(ex, 105, 95)[:2], ("C", 0))

    def test_a_center_and_min_size(self):
        ex = game.get("sau_front")
        self.assertEqual(game.a_center(ex), (0, 4))
        self.assertAlmostEqual(game.a_min_mm(ex, 0.3), 15.0)              # 2 · 2,5 cm · 10 · 0,3

    def test_world_paper_roundtrip(self):
        ex = game.get("reh_kammer")
        k = game.scale(3, 10)
        px, py = game.w2p(ex, k, [(50.0, 40.0)])[0]
        wx, wy = game.p2w(ex, k, px, py)
        self.assertAlmostEqual(wx, 50.0, places=9)
        self.assertAlmostEqual(wy, 40.0, places=9)


class Geometry(unittest.TestCase):
    def geo(self, ex="sau_front", real=3, sim=10):
        return game.GameGeometry(ex, scale_corners(), FW, FH, real, sim)

    def test_check_values(self):
        c = self.geo().check()
        self.assertEqual(c["scale"], 3.33)
        self.assertEqual(c["a_mm"], 15.0)
        self.assertEqual(c["a_px"], 30.0)
        self.assertEqual(c["mm_per_px"], 0.5)
        self.assertTrue(c["fits"])
        self.assertTrue(c["allowed"])

    def test_sim_smaller_than_real_rejected(self):
        with self.assertRaises(ValueError):
            self.geo(real=10, sim=3)

    def test_shot_in_a_center_and_offset(self):
        g = self.geo()
        ex, k = g.ex, g.k
        px, py = game.w2p(ex, k, [(0.0, 4.0)])[0]                         # A-Mitte auf dem Papier
        s = g.shot(*px_of_mm(px, py))
        self.assertEqual((s["zone"], s["points"]), ("A", 5))
        self.assertAlmostEqual(s["dx"], 0, delta=0.05)
        self.assertAlmostEqual(s["dy"], 0, delta=0.05)
        px2, py2 = game.w2p(ex, k, [(1.0, 5.0)])[0]                       # 1 cm rechts, 1 cm höher (Welt-y nach unten!)
        s = g.shot(*px_of_mm(px2, py2))
        self.assertAlmostEqual(s["dx"], 1.0, delta=0.05)
        self.assertAlmostEqual(s["dy"], -1.0, delta=0.05)                 # dy = cy − wy: tiefer = negativ

    def test_shot_outside_frame_is_miss(self):
        g = self.geo()
        s = g.shot(*px_of_mm(105, 20))                                    # oberhalb des Zeichenfelds (y < 50)
        self.assertEqual((s["zone"], s["points"], s["label"]), (None, 0, "Fehlschuss"))

    def test_geom_structure(self):
        gm = self.geo().geom()
        self.assertEqual(set(gm), {"corners", "frame", "zones", "a_center"})
        self.assertEqual(len(gm["frame"]), 4)
        self.assertEqual(len(gm["zones"]), len(game.get("sau_front")["zones"]))

    def test_mpi_norm(self):
        g = self.geo()
        self.assertIsNone(g.mpi_norm({"mpi_x": None}))
        n = g.mpi_norm({"mpi_x": 0.0, "mpi_y": 0.0})
        px, py = game.w2p(g.ex, g.k, [game.a_center(g.ex)])[0]
        self.assertAlmostEqual(n[0], px_of_mm(px, py)[0], places=3)
        self.assertAlmostEqual(n[1], px_of_mm(px, py)[1], places=3)


class Statistics(unittest.TestCase):
    def test_empty(self):
        s = game.series_stats([])
        self.assertEqual((s["n"], s["points"], s["max"], s["rate_a"], s["dir"]), (0, 0, 0, None, None))
        self.assertEqual(s["count"], {"A": 0, "B": 0, "C": 0, "miss": 0})

    def test_points_and_rates(self):
        shots = [{"zone": "A", "points": 5, "dx": 1.0, "dy": 0.0}, {"zone": "A", "points": 5, "dx": 1.0, "dy": 0.0},
                 {"zone": "B", "points": 3, "dx": 1.0, "dy": 2.0}, {"zone": "C", "points": 0, "dx": 3.0, "dy": 2.0},
                 {"zone": None, "points": 0, "dx": 4.0, "dy": -4.0}]
        s = game.series_stats(shots)
        self.assertEqual((s["n"], s["points"], s["max"]), (5, 13, 25))
        self.assertEqual(s["count"], {"A": 2, "B": 1, "C": 1, "miss": 1})
        self.assertEqual((s["rate_a"], s["rate_kill"]), (0.4, 0.6))
        self.assertEqual((s["mpi_x"], s["mpi_y"]), (2.0, 0.0))
        self.assertEqual(s["dir"], "rechts")


def gseries(a, n=10, sim=10, ex="sau_front"):
    return {"exercise": ex, "n_shots": n, "n_a": a, "sim_m": sim}


class Advice(unittest.TestCase):
    def test_first_series(self):
        self.assertEqual(game.advice([], "sau_front", 3, 10), "Erste Serie auf dieser Übung.")

    def test_three_safe_series_suggest_next_distance(self):
        txt = game.advice([gseries(10)] * 3, "sau_front", 3, 10)
        self.assertEqual(txt, "A-Quote 100 %, 100 %, 100 % – sicher. Nächster Schritt: 15 m simuliert.")

    def test_hold_with_low_rate(self):
        txt = game.advice([gseries(5)] * 3, "sau_front", 3, 10)
        self.assertEqual(txt, "A-Quote 50 %, 50 %, 50 % – Distanz halten, Haltepunkt/Abzug sauber, bis ≥ 90 % in 3 Serien.")

    def test_hold_with_good_rate_but_not_enough_series(self):
        txt = game.advice([gseries(9)] * 2, "sau_front", 3, 10)
        self.assertEqual(txt, "A-Quote 90 %, 90 % – halten, Ziel ≥ 90 % in 3 Serien.")

    def test_other_exercise_ignored(self):
        self.assertEqual(game.advice([gseries(10, ex="reh_front")] * 3, "sau_front", 3, 10), "Erste Serie auf dieser Übung.")


class StyleAndPdf(unittest.TestCase):
    def test_style_defaults_and_clamps(self):
        self.assertEqual(game.style_norm(None), game.STYLE)
        s = game.style_norm({"line": "rot", "line_w": 99, "ov_w": 0, "fill_on": 0, "fill": "#ABCDEF"})
        self.assertEqual(s["line"], game.STYLE["line"])
        self.assertEqual((s["line_w"], s["ov_w"], s["fill_on"], s["fill"]), (3.0, 1, False, "#abcdef"))

    def test_pdf_pages(self):
        data = game.pdf(["sau_front", "reh_side"], 3, 10)
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertIn(b"/Count 2", data)
        start = int(re.search(rb"startxref\n(\d+)\n", data).group(1))
        self.assertEqual(data[start:start + 4], b"xref")

    def test_pdf_without_page_is_error(self):
        with self.assertRaises(ValueError):
            game.pdf([], 3, 10)


if __name__ == "__main__":
    unittest.main()
