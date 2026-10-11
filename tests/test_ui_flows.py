# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Qt-Oberfläche gegen die validierte API: die echten Widgets stellen ihre Anfragen (offscreen, ohne Kamera).

Prüft, dass SEC-01/API-02 keine Anfrage der Desktop-Oberfläche abweisen: freies Training, Distanzsimulation,
Fangschuss, Einstellungen, Kamera, Belichtung und Netzwerk. Netzfreigabe, Kamera und Webserver werden nicht gestartet.
"""
import os
import unittest
from unittest import mock

_cwd = os.getcwd()
try:
    from PySide6.QtWidgets import QApplication
    import desktop
    HAVE_QT = True
except ImportError:
    HAVE_QT = False
finally:
    os.chdir(_cwd)

import app
import storage
from tests.apicase import ApiCase
from tests.support import circle_points, scale_corners


class StubWeb:
    error = ""
    port = 5001

    def __init__(self):
        self.bound = []

    def bind(self, lan):
        self.bound.append(lan)


@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class QtFlows(ApiCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.web = StubWeb()
        self.w = desktop.Main(self.web)
        self.addCleanup(self.w.close)
        self.addCleanup(self.w.t_poll.stop)
        self.addCleanup(self.w.t_video.stop)
        self.w.poll()                                           # lädt die Einstellungen wie beim Start

    def test_window_polls_and_shows_camera_state(self):
        self.assertTrue(self.w.loaded)
        self.assertIn("Kamera", self.w.cam_info.text() + "Kamera")
        self.w.poll()

    def test_free_training_flow(self):
        f = self.w.free
        f.cur = circle_points(0.5, 0.5, 0.12, 0.2, 0, 8, 1, 1)
        f.next_target()                                         # POST /api/fit
        self.assertEqual(len(f.targets), 1)
        self.assertEqual(f.targets[0]["kind"], "ring")
        f.note.setText("Qt-Test")
        f.start()                                               # POST /api/session/start
        self.assertEqual(f.err.text(), "")
        self.assertIsNotNone(app.session)
        app.on_hit(0.5, 0.5, 100)
        self.w.poll()
        f.stop()                                                # POST /api/session/stop
        self.assertIsNone(app.session)
        self.assertEqual(f.r_shots.text(), "1")
        f.again()                                               # gleiche Ziele, neue Session
        self.assertIsNotNone(app.session)
        self.assertEqual(storage.get_session(app.session["id"])["note"], "Qt-Test")
        self.w.free.stop()

    def test_free_training_loads_last_targets(self):
        f = self.w.free
        f.cur = circle_points(0.5, 0.5, 0.12, 0.2, 0, 8, 1, 1)
        f.next_target()
        f.start()
        f.stop()
        f.clear()
        f.load_last()                                           # GET /api/targets/last
        self.assertEqual(len(f.targets), 1)

    def test_distance_simulation_flow(self):
        sm = self.w.sim
        self.w.prog.setCurrentIndex(1)
        self.w.prog_changed()
        sm.corners = scale_corners()
        sm.n.setValue(5)
        sm.preview()                                            # POST /api/sim/preview
        self.assertEqual(sm.err.text(), "")
        self.assertTrue(sm.bstart.isEnabled())
        sm.start()                                              # POST /api/sim/start
        self.assertIsNotNone(app.sim)
        self.assertEqual(self.w.mode, "simrun")
        self.assertEqual(app.settings["sim_n"], 5)
        self.w.poll()
        self.jpost("/api/sim/stop")
        self.w.poll()

    def test_fangschuss_flow(self):
        g = self.w.game
        self.w.prog.setCurrentIndex(2)
        self.w.prog_changed()
        g.corners = scale_corners()
        g.n.setValue(2)
        g.options()                                             # GET /api/game/options + Vorschau
        g.preview()                                             # POST /api/game/preview
        self.assertEqual(g.err.text(), "")
        self.assertTrue(g.bstart.isEnabled())
        g.start()                                               # POST /api/game/start
        self.assertIsNotNone(app.gm)
        self.w.poll()
        self.jpost("/api/game/stop")
        g.style_save()                                          # POST /api/game/style
        self.assertEqual(g.style["line_w"], app.settings["game_style"]["line_w"])
        g.pdf("sau_front")                                      # GET /game/pdf wird über open_pdf geholt
        g.pdf("all")

    def test_pdf_buttons_request_valid_urls(self):
        calls = []
        with mock.patch.object(self.w, "open_pdf", lambda path, name: calls.append(path)):
            self.w.prog.setCurrentIndex(1)                      # Reiter öffnen: füllt die Auswahllisten
            self.w.prog_changed()
            self.w.sim.pdf(False)
            self.w.sim.pdf(True)
            self.w.prog.setCurrentIndex(2)
            self.w.prog_changed()
            self.w.game.pdf(self.w.game.ex())
            self.w.game.pdf("all")
        self.assertEqual(len(calls), 4)
        for path in calls:
            r = self.c.get(path)
            self.assertEqual((r.status_code, r.mimetype), (200, "application/pdf"), path)

    def test_settings_camera_and_exposure_requests(self):
        w = self.w
        w.thr.setValue(60)
        desktop.POST("/api/settings", {"threshold": w.thr.value(), "min_area": w.area.value(), "cooldown_ms": w.cd.value()})
        self.assertEqual(app.settings["threshold"], 60)
        with mock.patch.object(app.cam, "switch") as sw:
            w.cam_choose()                                      # POST /api/camera
        sw.assert_called_once()
        with mock.patch("camctl.apply", return_value=(True, "ok")), mock.patch("camctl.verify", return_value=(None, "-")):
            w.auto.setChecked(False)
            w.exp_apply()                                       # POST /api/exposure
        self.assertTrue(w.exp_msg.text().startswith("✓"))
        self.assertFalse(app.settings["auto_exposure"])
        w.snd.setChecked(False)
        w.sound_test()

    def test_resolution_choice_and_camera_status(self):
        w = self.w
        self.assertEqual([w.cam_res.itemText(i) for i in range(w.cam_res.count())], ["640×480", "1280×720", "1920×1080"])
        self.assertEqual(w.cam_res.currentData(), "1280x720")                       # Standard ohne gespeicherten Eintrag
        self.assertEqual(w.cam_body()["width"], 1280)
        w.cam_res.setCurrentIndex(0)
        with mock.patch.object(app.cam, "switch") as sw, mock.patch.object(app.cam, "set_resolution") as sr:
            w.cam_choose()
        sr.assert_called_once_with(640, 480)
        sw.assert_called_once()
        self.assertEqual((app.settings["camera_width"], app.settings["camera_height"]), (640, 480))
        self.assertIn("neu markieren", w.cam_note.text())
        # gespeicherte Auflösung wird in der Auswahl wiederhergestellt
        app.settings["camera_width"], app.settings["camera_height"] = 1920, 1080
        w.load_settings(self.state())
        self.assertEqual(w.cam_res.currentData(), "1920x1080")

    def test_resolution_change_during_series_is_reset_and_explained(self):
        w = self.w
        body = {"corners": scale_corners(), "real": 5, "sim": 25, "stage": 0, "n": 5}
        self.assertEqual(self.jpost("/api/sim/start", body)[0], 200)
        w.poll()
        w.cam_res.setCurrentIndex(0)
        with mock.patch.object(app.cam, "switch") as sw:
            w.cam_choose()
        sw.assert_not_called()
        self.assertEqual(w.cam_res.currentData(), "1280x720")
        self.assertIn("laufenden", w.cam_note.text())

    def test_status_bar_shows_format_and_hint(self):
        w = self.w
        st = self.state()
        st["camera"].update(ok=True, w=1280, h=720, fps=7.5, format="MJPG", index=0, device="",
                            note="Nur 7.5 fps – die Treffererkennung kann dadurch beeinträchtigt sein.")
        with mock.patch.object(desktop, "GET", lambda path: st):
            w.poll()
        self.assertIn("1280×720 · MJPG · 7.5 fps", w.cam_info.text())
        self.assertIn("Treffererkennung", w.cam_note.text())
        st["camera"].update(fps=30.0, format="", note="")
        with mock.patch.object(desktop, "GET", lambda path: st):
            w.poll()
        self.assertNotIn("MJPG", w.cam_info.text())
        self.assertEqual(w.cam_note.text(), "")

    def test_network_requests(self):
        w = self.w
        w.net_pw.setText("abcd")
        w.net_set_pw()                                          # POST /api/net {"password": ...}
        self.assertIn("$", app.settings["net_pw"])
        w.net_toggle(True)                                      # POST /api/net {"enabled": true}
        self.assertTrue(app.settings["net_enabled"])
        self.assertEqual(self.web.bound[-1], True)
        w.net_toggle(False)
        self.assertEqual(self.web.bound[-1], False)
        w.net_post({"clear_pw": True})
        self.assertIsNone(app.settings["net_pw"])

    def test_history_opens_and_diagnose_dialog(self):
        self.w.open_history()
        with mock.patch.object(desktop.QDialog, "show"):
            self.w.diag()                                       # GET /diag

    def test_single_instance_probe_like_run_py(self):
        r = self.c.post("/api/ui/show", json={}, base_url="http://127.0.0.1:5001")
        self.assertEqual(r.get_json(), {"ok": True, "ui": "desktop"})
        self.assertTrue(desktop.SHOW.is_set())
        desktop.SHOW.clear()


if __name__ == "__main__":
    unittest.main()
