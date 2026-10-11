# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Zielbereich in allen vier Programmen: Treffer außerhalb (Spiegelungen im Bild) zählen nicht und werden nur als Testtreffer angezeigt;
Treffer im Zielbereich (auch daneben, im Rand) zählen wie bisher als Fehlschuss."""
import os
import unittest
from unittest import mock

_cwd = os.getcwd()
try:
    from PySide6.QtCore import QRectF, Qt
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


class FrameSettings(Programs):
    """Darstellung des Zielbereichsrahmens: Standardwerte, API, Persistenz, ungültige Werte – und keinerlei Einfluss auf die Wertung."""

    DEFAULT_LOOK = {"area_frame_show": True, "area_frame_color": "#ffffff", "area_frame_alpha": 47, "area_frame_width": 1.2,
                    "area_frame_style": "dash"}

    def set_frame(self, **kw):
        code, r = self.jpost("/api/settings", kw)
        self.assertEqual(code, 200, (kw, r))
        return r["settings"]

    def test_defaults_are_the_previous_look(self):
        for k, v in self.DEFAULT_LOOK.items():
            self.assertEqual(app.DEFAULTS[k], v, k)
        app.SETTINGS_FILE.write_text("{}", encoding="utf-8")
        s = app.load_settings()
        self.assertEqual({k: s[k] for k in self.DEFAULT_LOOK}, self.DEFAULT_LOOK)       # Installation ohne Eintrag

    def test_the_computed_area_itself_has_no_settings(self):
        # Zielbereich (25 % Rand, mindestens 5 % des Bildes) ist fest und nicht einstellbar
        for key in ("area_enabled", "area_margin", "area_min_margin"):
            self.assertNotIn(key, app.DEFAULTS)
        self.assertEqual((drill.AREA_MARGIN, drill.AREA_MIN_MARGIN), (0.25, 0.05))
        self.set_frame(area_frame_show=False, area_frame_width=5)
        self.assertEqual([round(v, 2) for v in app._area_of_points(RING["points"])], [0.35, 0.2, 0.65, 0.8])
        code, r = self.jpost("/api/settings", {"area_margin": 80})
        self.assertEqual(code, 200)
        self.assertNotIn("area_margin", r["settings"])                           # unbekannte Schlüssel ändern nichts

    @unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
    def test_default_pen_equals_the_previous_hard_coded_pen(self):
        p = desktop.frame_pen()
        self.assertEqual((p.color().red(), p.color().green(), p.color().blue(), p.color().alpha()), (255, 255, 255, 120))
        self.assertAlmostEqual(p.widthF(), 1.2)
        self.assertEqual(list(p.dashPattern()), [2.0, 5.0])

    @unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
    def test_changes_are_visible_immediately(self):
        self.set_frame(area_frame_color="#ff8000", area_frame_alpha=80, area_frame_width=3.5, area_frame_style="dot")
        p = desktop.frame_pen()
        self.assertEqual(p.color().name(), "#ff8000")
        self.assertEqual(p.color().alpha(), 204)
        self.assertAlmostEqual(p.widthF(), 3.5)
        self.assertEqual(list(p.dashPattern()), [1.0, 3.0])
        self.set_frame(area_frame_style="solid")
        self.assertEqual(desktop.frame_pen().style(), Qt.SolidLine)
        self.assertEqual(list(desktop.frame_pen().dashPattern()), [])

    @unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
    def test_switching_the_frame_off_and_on_while_the_preview_runs(self):
        calls = []

        class Painter:
            def setBrush(self, *a): calls.append("brush")
            def setPen(self, *a): calls.append("pen")
            def drawRect(self, *a): calls.append("rect")
        r = QRectF(0, 0, 640, 360)
        area = (0.2, 0.2, 0.8, 0.8)
        desktop.draw_area(Painter(), r, area)
        self.assertIn("rect", calls)
        calls.clear()
        self.set_frame(area_frame_show=False)
        desktop.draw_area(Painter(), r, area)
        self.assertEqual(calls, [])                                              # unsichtbar
        self.set_frame(area_frame_show=True)
        desktop.draw_area(Painter(), r, area)
        self.assertIn("rect", calls)

    def test_api_validation(self):
        self.assertEqual(self.set_frame(area_frame_color="#AABBCC")["area_frame_color"], "#aabbcc")
        self.assertEqual(self.set_frame(area_frame_alpha=500)["area_frame_alpha"], 100)            # Zahlen werden begrenzt
        self.assertEqual(self.set_frame(area_frame_alpha=-3)["area_frame_alpha"], 0)
        self.assertEqual(self.set_frame(area_frame_width=99)["area_frame_width"], 6.0)
        self.assertEqual(self.set_frame(area_frame_width=0.01)["area_frame_width"], 0.5)
        self.assertEqual(self.set_frame(area_frame_width=2.26)["area_frame_width"], 2.3)
        before = {k: app.settings[k] for k in self.DEFAULT_LOOK}
        for body in ({"area_frame_color": "rot"}, {"area_frame_color": "#fff"}, {"area_frame_color": "#gggggg"},
                     {"area_frame_color": 123}, {"area_frame_color": None}, {"area_frame_style": "wellig"},
                     {"area_frame_style": 1}, {"area_frame_show": "ja"}, {"area_frame_show": 1}, {"area_frame_alpha": "viel"},
                     {"area_frame_alpha": True}, {"area_frame_width": None}, {"area_frame_width": "dick"}, {"area_frame_width": False}):
            code, r = self.jpost("/api/settings", body)
            self.assertEqual(code, 400, body)
            self.assertIn("error", r)
        self.assertEqual({k: app.settings[k] for k in self.DEFAULT_LOOK}, before)   # nichts halb übernommen

    def test_persistence(self):
        self.set_frame(area_frame_show=False, area_frame_color="#00ff00", area_frame_alpha=10, area_frame_width=4, area_frame_style="long")
        again = app.load_settings()
        self.assertEqual({k: again[k] for k in self.DEFAULT_LOOK},
                         {"area_frame_show": False, "area_frame_color": "#00ff00", "area_frame_alpha": 10, "area_frame_width": 4.0,
                          "area_frame_style": "long"})

    def test_invalid_values_in_the_file_fall_back_with_a_warning(self):
        for key, bad in (("area_frame_show", "ja"), ("area_frame_show", 1), ("area_frame_color", "rot"), ("area_frame_color", "#12"),
                         ("area_frame_color", 5), ("area_frame_alpha", 101), ("area_frame_alpha", -1), ("area_frame_alpha", "x"),
                         ("area_frame_alpha", True), ("area_frame_alpha", float("nan")), ("area_frame_width", 0.1),
                         ("area_frame_width", 7), ("area_frame_width", None), ("area_frame_style", "wellig"), ("area_frame_style", None)):
            app.settings[key] = bad
            with self.assertLogs("lasergun.app", "WARNING"):
                app._sanitize_frame_settings()
            self.assertEqual(app.settings[key], app.DEFAULTS[key], (key, bad))
        app.settings.update(area_frame_color="#ABCDEF", area_frame_alpha=33.6, area_frame_width=2.04, area_frame_show=False,
                            area_frame_style="dot")
        app._sanitize_frame_settings()
        self.assertEqual((app.settings["area_frame_color"], app.settings["area_frame_alpha"], app.settings["area_frame_width"],
                          app.settings["area_frame_show"], app.settings["area_frame_style"]), ("#abcdef", 34, 2.0, False, "dot"))

    def test_hiding_the_frame_changes_nothing_in_detection_counting_or_scoring(self):
        def run(show):
            self.set_frame(area_frame_show=show)
            out = {}
            self.assertEqual(self.jpost("/api/session/start", {"targets": [RING]})[0], 200)
            for pos in ((0.5, 0.5), (0.45, 0.5), (0.62, 0.5), FAR, (0.1, 0.1)):         # Treffer, Treffer, Fehlschuss im Rand, 2× außerhalb
                app.on_hit(*pos, 100)
            st = self.state()
            out["free"] = ([(h["target"], h["score"]) for h in st["hits"]], len(st["test_hits"]))
            self.stop("free")
            self.assertEqual(self.jpost("/api/sim/start", dict(SIM, n=5))[0], 200)
            for pos in ((0.5, 0.5), (0.5, 0.52), FAR, (0.1, 0.1), (0.3, 0.5), (0.5, 0.6), (0.5, 0.45)):
                app.on_hit(*pos, 100)
            res = self.state()["sim_result"]
            out["sim"] = ([x["hit"] for x in res["shots"]], res["stats"]["n"], res["stats"]["hits"], len(self.state()["test_hits"]))
            self.assertEqual(self.jpost("/api/game/start", dict(GAME, n=5))[0], 200)
            for pos in ((0.5, 0.5), FAR, (0.5, 0.52), (0.1, 0.1), (0.3, 0.5), (0.5, 0.6), (0.5, 0.45)):
                app.on_hit(*pos, 100)
            res = self.state()["game_result"]
            out["game"] = ([x["zone"] for x in res["shots"]], res["stats"]["n"], len(self.state()["test_hits"]))
            self.assertEqual(self.jpost("/api/drill/start", {"zones": [ZONES[0]], "n": 1})[0], 200)
            self.assertTrue(self.wait(lambda: app.dr and app.dr["engine"].phase in ("wait", "live")))
            app.on_hit(*FAR, 100)                                                       # außerhalb: kein Fehlstart
            self.shoot((0.5, 0.5), 0.1)
            self.assertTrue(self.wait(lambda: app.dr is None))
            res = self.state()["drill_result"]
            out["drill"] = (res["stats"]["early"], res["stats"]["n"], [x["zone"] for x in res["shots"]], res["complete"])
            return out

        shown, hidden = run(True), run(False)
        self.assertEqual(shown, hidden)
        self.assertEqual(hidden["free"][1], 2)                                          # die zwei weit außen bleiben ignoriert
        self.assertEqual(hidden["drill"][:2], (0, 1))

    def test_hiding_the_frame_does_not_touch_the_area_used_by_a_unit(self):
        self.set_frame(area_frame_show=False)
        self.jpost("/api/session/start", {"targets": [RING]})
        self.assertEqual([round(v, 2) for v in app.session["area"]], [0.35, 0.2, 0.65, 0.8])
        self.post("/api/session/stop")


@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class FrameCard(Programs):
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

    def test_card_shows_the_defaults(self):
        w = self.make()
        self.assertEqual((w.fr_show.isChecked(), w.fr_alpha.value(), round(w.fr_width.value(), 1), w.fr_style.currentData()),
                         (True, 47, 1.2, "dash"))
        self.assertIn("#ffffff", w.fr_color.text())

    def test_card_shows_saved_values(self):
        app.settings.update(area_frame_show=False, area_frame_color="#336699", area_frame_alpha=20, area_frame_width=3.0,
                            area_frame_style="long")
        w = self.make()
        self.assertEqual((w.fr_show.isChecked(), w.fr_alpha.value(), round(w.fr_width.value(), 1), w.fr_style.currentData()),
                         (False, 20, 3.0, "long"))
        self.assertIn("#336699", w.fr_color.text())

    def test_card_changes_are_saved_and_visible(self):
        w = self.make()
        w.fr_width.setValue(4.0)
        w.fr_alpha.setValue(90)
        w.fr_style.setCurrentIndex(w.fr_style.findData("dot"))
        w.fr_show.setChecked(False)
        self.assertEqual((app.settings["area_frame_width"], app.settings["area_frame_alpha"], app.settings["area_frame_style"],
                          app.settings["area_frame_show"]), (4.0, 90, "dot", False))
        self.assertEqual(desktop.frame_pen().style(), Qt.CustomDashLine)
        self.assertAlmostEqual(desktop.frame_pen().widthF(), 4.0)
        import json
        saved = json.loads(app.SETTINGS_FILE.read_text())                           # dauerhaft gespeichert
        self.assertEqual((saved["area_frame_width"], saved["area_frame_show"], saved["area_frame_style"]), (4.0, False, "dot"))

    def test_color_dialog(self):
        w = self.make()
        with mock.patch.object(desktop.QColorDialog, "getColor", return_value=desktop.QColor("#ff0000")):
            w.frame_pick()
        self.assertEqual(app.settings["area_frame_color"], "#ff0000")
        self.assertIn("#ff0000", w.fr_color.text())
        with mock.patch.object(desktop.QColorDialog, "getColor", return_value=desktop.QColor()):       # abgebrochen
            w.frame_pick()
        self.assertEqual(app.settings["area_frame_color"], "#ff0000")

    def test_reset_restores_the_defaults(self):
        w = self.make()
        w.fr_width.setValue(5.5)
        w.fr_show.setChecked(False)
        w.frame_reset()
        self.assertEqual({k: app.settings[k] for k in FrameSettings.DEFAULT_LOOK}, FrameSettings.DEFAULT_LOOK)
        self.assertEqual((w.fr_show.isChecked(), round(w.fr_width.value(), 1)), (True, 1.2))

    def test_a_rejected_change_resets_the_card(self):
        w = self.make()
        with mock.patch.object(desktop, "POST", return_value={"error": "abgelehnt"}):
            w.fr_alpha.setValue(10)
        self.assertEqual(w.fr_alpha.value(), 47)                                   # zurück auf den gültigen Stand
        self.assertIn("abgelehnt", w.msg.text())


if __name__ == "__main__":
    unittest.main()
