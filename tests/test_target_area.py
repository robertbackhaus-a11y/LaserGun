# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Zielbereich in allen vier Programmen: Treffer außerhalb (Spiegelungen im Bild) zählen nicht und werden nur als Testtreffer angezeigt;
Treffer im Zielbereich (auch daneben, im Rand) zählen wie bisher als Fehlschuss."""
import os
import unittest
from unittest import mock

_cwd = os.getcwd()
try:
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication
    import desktop
    HAVE_QT = True
except ImportError:
    HAVE_QT = False
finally:
    os.chdir(_cwd)

import app
import drill
from tests.support import scale_corners
from tests.test_drill_api import ZONES
from tests.test_stability import PROGRAMS, Programs

PAPER = scale_corners(ox=350, oy=100)                       # Blatt links der Mitte; Bereich ca. 0,2–0,6 × 0,0–1,0
RING = {"kind": "ring", "outer": 1, "points": [[0.4, 0.3], [0.6, 0.3], [0.6, 0.7], [0.4, 0.7]]}     # Bereich 0,35–0,65 × 0,2–0,8
FAR = (0.98, 0.5)                                           # Spiegelung am rechten Bildrand
SIM = {"corners": PAPER, "real": 5, "sim": 25, "stage": 0, "n": 50}
GAME = {"corners": PAPER, "ex": "sau_front", "real": 3, "sim": 10, "n": 50}


class Area(Programs):
    def begin(self, prog):
        body = {"free": ("/api/session/start", {"targets": [RING]}), "sim": ("/api/sim/start", SIM),
                "game": ("/api/game/start", GAME)}[prog]
        self.assertEqual(self.jpost(*body)[0], 200, prog)

    def shots(self, prog):
        st = self.state()
        return len(st["hits"]) if prog == "free" else len(st["sim" if prog == "sim" else "game"]["shots"])

    def test_area_is_set_at_the_start_of_each_unit(self):
        self.begin("free")
        self.assertEqual([round(v, 2) for v in app.session["area"]], [0.35, 0.2, 0.65, 0.8])
        self.stop("free")
        for prog, unit in (("sim", lambda: app.sim), ("game", lambda: app.gm)):
            self.begin(prog)
            self.assertEqual(unit()["area"], drill.hit_area([{"points": PAPER}]), prog)
            self.assertTrue(0 <= unit()["area"][0] < 0.3 and 0.5 < unit()["area"][2] < 0.7, prog)
            self.stop(prog)

    def test_reflection_outside_the_area_is_only_a_test_hit(self):
        for prog in ("free", "sim", "game"):
            self.begin(prog)
            app.on_hit(*FAR, 120)
            self.assertEqual(self.shots(prog), 0, prog)                    # nicht gewertet
            self.assertEqual(len(self.state()["test_hits"]), 1, prog)      # aber sichtbar
            app.on_hit(0.5, 0.5, 120)                                      # im Zielbereich: wie bisher
            self.assertEqual(self.shots(prog), 1, prog)
            self.stop(prog)

    def test_a_miss_inside_the_margin_still_counts(self):
        self.begin("free")
        app.on_hit(0.40, 0.72, 100)                                        # unter dem Ziel, aber im Rand
        hits = self.state()["hits"]
        self.assertEqual([(h["target"], h["score"]) for h in hits], [(None, None)])      # Fehlschuss wie bisher
        self.stop("free")
        self.begin("sim")
        mid_x = (PAPER[0][0] + PAPER[1][0]) / 2
        app.on_hit(PAPER[1][0] + 0.05, 0.5, 100)                           # rechts neben dem Blatt, im Rand
        self.assertEqual(self.shots(prog="sim"), 1)
        self.assertFalse(self.state()["sim"]["shots"][0]["hit"])           # daneben = Fehlschuss
        self.assertTrue(mid_x < PAPER[1][0])
        self.stop("sim")

    def test_hit_on_the_edge_of_the_area_counts(self):
        self.begin("free")
        x0, y0, x1, y1 = app.session["area"]
        app.on_hit(x1, y1, 100)
        app.on_hit(x0, y0, 100)
        self.assertEqual(self.shots("free"), 2)
        app.on_hit(x1 + 0.01, y1, 100)
        self.assertEqual(self.shots("free"), 2)
        self.stop("free")

    def test_series_length_counts_only_valid_shots(self):
        self.jpost("/api/sim/start", dict(SIM, n=5))
        for _ in range(10):
            app.on_hit(*FAR, 100)                                          # beliebig viele Spiegelungen beenden die Serie nicht
        self.assertEqual(self.state()["sim"]["stats"]["n"], 0)
        for _ in range(5):
            app.on_hit(0.5, 0.5, 100)
        self.assertIsNone(self.state()["sim"])
        self.assertEqual(self.state()["sim_result"]["stats"]["n"], 5)

    def test_without_a_running_unit_everything_is_a_test_hit(self):
        app.on_hit(*FAR, 100)
        app.on_hit(0.5, 0.5, 100)
        self.assertEqual(len(self.state()["test_hits"]), 2)

    def test_stopped_unit_leaves_no_area_behind(self):
        self.begin("free")
        self.stop("free")
        app.on_hit(*FAR, 100)
        self.assertEqual(len(self.state()["test_hits"]), 1)
        self.assertEqual(self.state()["hits"], [])

    def test_drill_keeps_its_own_area(self):
        self.assertEqual(self.jpost("/api/drill/start", {"zones": [ZONES[0]], "n": 1})[0], 200)
        self.assertTrue(self.wait(lambda: app.dr and app.dr["engine"].phase in ("wait", "live")))
        app.on_hit(*FAR, 100)
        self.assertEqual(app.dr["shots"], [])
        self.post("/api/drill/stop")


@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class AreaDrawing(Programs):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_area_is_drawn_in_all_programs(self):
        from tests.test_ui_flows import StubWeb
        w = desktop.Main(StubWeb())
        self.addCleanup(w.close)
        self.addCleanup(w.t_poll.stop)
        self.addCleanup(w.t_video.stop)
        w.poll()
        img = QImage(640, 360, QImage.Format_RGB32)
        r = QRectF(0, 0, 640, 360)
        w.free.targets = [{"kind": "ring", "points": RING["points"], "outer": 1, "rings": [], "name": "", "ellipse": None}]
        w.sim.corners = [list(c) for c in PAPER]
        w.game.corners = [list(c) for c in PAPER]
        w.drill.zones = [dict(z) for z in ZONES]
        painter = QPainter(img)
        try:
            with mock.patch.object(desktop, "draw_area") as draw:
                for mode in ("setup", "simsetup", "gamesetup", "drillsetup"):
                    draw.reset_mock()
                    w.mode = mode
                    w.overlay(painter, r)
                    self.assertEqual(draw.call_count, 1, mode)
                    area = draw.call_args[0][2]
                    self.assertEqual(len(area), 4, mode)
                    self.assertTrue(0 <= area[0] < area[2] <= 1 and 0 <= area[1] < area[3] <= 1, mode)
            for mode in ("setup", "simsetup", "gamesetup", "drillsetup"):          # und wirklich zeichnen: keine Ausnahme
                w.mode = mode
                w.overlay(painter, r)
        finally:
            painter.end()

    def test_nothing_is_drawn_without_targets_or_corners(self):
        self.assertIsNone(desktop.area_of([]))
        self.assertIsNone(desktop.area_of([[0.1, 0.1], [0.2, 0.2]]))


class AreaSettings(Programs):
    """Der Rand und das Ein-/Ausschalten des Zielbereichs sind Einstellungen (settings.json, /api/settings, Qt-Karte „Zielbereich“)."""

    def set_area(self, **kw):
        code, r = self.jpost("/api/settings", kw)
        self.assertEqual(code, 200, (kw, r))
        return r

    def test_defaults(self):
        self.assertEqual((app.DEFAULTS["area_enabled"], app.DEFAULTS["area_margin"], app.DEFAULTS["area_min_margin"]), (True, 25, 5))
        app.SETTINGS_FILE.write_text("{}", encoding="utf-8")
        s = app.load_settings()
        self.assertEqual((s["area_enabled"], s["area_margin"], s["area_min_margin"]), (True, 25, 5))     # Installation ohne Eintrag

    def test_margin_changes_the_area_of_the_next_unit(self):
        pts = RING["points"]                                                   # 0,4–0,6 × 0,3–0,7
        self.assertEqual([round(v, 2) for v in app.area_for(pts)], [0.35, 0.2, 0.65, 0.8])
        self.set_area(area_margin=50)
        self.assertEqual([round(v, 2) for v in app.area_for(pts)], [0.3, 0.1, 0.7, 0.9])
        self.set_area(area_margin=0, area_min_margin=0)
        self.assertEqual([round(v, 2) for v in app.area_for(pts)], [0.4, 0.3, 0.6, 0.7])          # genau die Zielgröße
        self.set_area(area_min_margin=10)
        self.assertEqual([round(v, 2) for v in app.area_for(pts)], [0.3, 0.2, 0.7, 0.8])          # Mindestrand 10 % des Bildes

    def test_unit_keeps_the_area_it_started_with(self):
        self.set_area(area_margin=0, area_min_margin=0)
        self.assertEqual(self.jpost("/api/session/start", {"targets": [RING]})[0], 200)
        started = app.session["area"]
        self.set_area(area_margin=100)                                          # gilt erst ab dem nächsten Start
        self.assertEqual(app.session["area"], started)
        app.on_hit(0.62, 0.5, 100)                                              # außerhalb des damaligen Rechtecks
        self.assertEqual(self.state()["hits"], [])
        self.post("/api/session/stop")

    def test_wider_margin_counts_more_shots_as_misses(self):
        self.set_area(area_margin=100)
        self.jpost("/api/session/start", {"targets": [RING]})
        app.on_hit(0.75, 0.5, 100)                                              # 0,15 neben dem Ziel: bei 100 % Rand noch drin
        self.assertEqual([(h["target"]) for h in self.state()["hits"]], [None])
        self.post("/api/session/stop")

    def test_switching_the_area_off_counts_everything(self):
        self.set_area(area_enabled=False)
        for prog in ("free", "sim", "game"):
            body = {"free": ("/api/session/start", {"targets": [RING]}), "sim": ("/api/sim/start", SIM),
                    "game": ("/api/game/start", GAME)}[prog]
            self.assertEqual(self.jpost(*body)[0], 200)
            self.assertIsNone((app.session or app.sim or app.gm)["area"], prog)
            app.on_hit(*FAR, 100)
            st = self.state()
            shots = len(st["hits"]) if prog == "free" else len(st["sim" if prog == "sim" else "game"]["shots"])
            self.assertEqual((shots, st["test_hits"]), (1, []), prog)             # Spiegelung zählt wieder (Bereich aus)
            self.stop(prog)

    def test_drill_uses_the_settings_and_stores_the_area(self):
        self.set_area(area_margin=0, area_min_margin=0)
        self.assertEqual(self.jpost("/api/drill/start", {"zones": [ZONES[0]], "n": 1})[0], 200)
        self.assertEqual([round(v, 2) for v in app.dr["cfg"]["area"]], [0.4, 0.4, 0.6, 0.6])
        self.assertEqual([round(v, 2) for v in app.dr["engine"].area], [0.4, 0.4, 0.6, 0.6])
        self.assertEqual(storage_cfg_area(app.dr["id"]), app.dr["cfg"]["area"])      # mit der Serie gespeichert
        self.post("/api/drill/stop")
        self.set_area(area_enabled=False)
        self.assertEqual(self.jpost("/api/drill/start", {"zones": [ZONES[0]], "n": 1})[0], 200)
        self.assertIsNone(app.dr["cfg"]["area"])
        self.assertIsNone(app.dr["engine"].area)
        self.post("/api/drill/stop")

    def test_api_validation(self):
        self.assertEqual(self.set_area(area_margin=500)["settings"]["area_margin"], app.AREA_MARGIN_MAX)      # wie die anderen Werte begrenzt
        self.assertEqual(self.set_area(area_margin=-4)["settings"]["area_margin"], 0)
        self.assertEqual(self.set_area(area_min_margin=99)["settings"]["area_min_margin"], app.AREA_MIN_MARGIN_MAX)
        for body in ({"area_enabled": "ja"}, {"area_enabled": 1}, {"area_margin": "viel"}, {"area_margin": True},
                     {"area_min_margin": None}):
            code, r = self.jpost("/api/settings", body)
            self.assertEqual(code, 400, body)
            self.assertIn("error", r)

    def test_settings_are_saved_and_restored(self):
        self.set_area(area_enabled=False, area_margin=40, area_min_margin=2)
        again = app.load_settings()
        self.assertEqual((again["area_enabled"], again["area_margin"], again["area_min_margin"]), (False, 40, 2))

    def test_invalid_values_in_the_file_fall_back(self):
        for key, bad in (("area_margin", -1), ("area_margin", 101), ("area_margin", "x"), ("area_margin", None), ("area_margin", True),
                         ("area_min_margin", 51), ("area_enabled", "ja"), ("area_enabled", 1)):
            app.settings[key] = bad
            with self.assertLogs("lasergun.app", "WARNING"):
                app._sanitize_area_settings()
            self.assertEqual(app.settings[key], app.DEFAULTS[key], (key, bad))
        app.settings.update(area_margin=33.4, area_min_margin=7, area_enabled=False)
        app._sanitize_area_settings()
        self.assertEqual((app.settings["area_margin"], app.settings["area_min_margin"], app.settings["area_enabled"]), (33, 7, False))

    def test_hit_area_function_arguments(self):
        self.assertEqual([round(v, 3) for v in drill.hit_area([{"points": RING["points"]}], 0.5, 0.0)], [0.3, 0.1, 0.7, 0.9])
        self.assertEqual(drill.hit_area([{"points": RING["points"]}], 0.0, 0.0), (0.4, 0.3, 0.6, 0.7))


def storage_cfg_area(did):
    import storage
    return storage.drill_get(did)["cfg"]["area"]


@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class AreaCard(Programs):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def make(self):
        from tests.test_ui_flows import StubWeb
        w = desktop.Main(StubWeb())
        self.addCleanup(w.close)
        self.addCleanup(w.t_poll.stop)
        self.addCleanup(w.t_video.stop)
        w.poll()
        return w

    def test_card_shows_the_settings(self):
        app.settings.update(area_enabled=False, area_margin=40, area_min_margin=2)
        w = self.make()
        self.assertEqual((w.zb_on.isChecked(), w.zb_margin.value(), w.zb_min.value()), (False, 40, 2))

    def test_card_changes_the_settings(self):
        w = self.make()
        self.assertEqual((w.zb_on.isChecked(), w.zb_margin.value(), w.zb_min.value()), (True, 25, 5))
        w.zb_margin.setValue(60)
        w.zb_margin.editingFinished.emit()
        w.zb_min.setValue(8)
        w.zb_min.editingFinished.emit()
        w.zb_on.setChecked(False)
        self.assertEqual((app.settings["area_margin"], app.settings["area_min_margin"], app.settings["area_enabled"]), (60, 8, False))
        w.zb_on.setChecked(True)
        self.assertTrue(app.settings["area_enabled"])

    def test_overlay_follows_the_settings(self):
        w = self.make()
        pts = [[0.4, 0.3], [0.6, 0.3], [0.5, 0.7]]
        app.settings.update(area_margin=50, area_min_margin=0)
        self.assertEqual([round(v, 2) for v in desktop.area_of(pts)], [0.3, 0.1, 0.7, 0.9])
        app.settings["area_enabled"] = False
        self.assertIsNone(desktop.area_of(pts))


if __name__ == "__main__":
    unittest.main()
