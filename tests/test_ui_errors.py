# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""2.3.0 – Qt-Oberfläche und fehlerhafte API-Antworten: HTTP 400/403/409/500, kein JSON, unvollständige oder falsche JSON-Antworten,
nicht erreichbarer lokaler Dienst, Fehler beim Laden des Verlaufs und bei Start, Stopp und Löschen. Die Oberfläche darf nicht
abstürzen, zeigt eine verständliche Meldung und arbeitet nach Behebung des Fehlers wieder normal (Qt offscreen, ohne Hardware)."""
import os
import time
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
from tests.test_drill_api import ZONES, DrillCase
from tests.test_ui_flows import StubWeb


class Resp:
    def __init__(self, status=200, body=None, html=False, bad_json=False):
        self.status_code, self.body, self.html, self.bad_json = status, body, html, bad_json
        self.data = b"<html>Fehler</html>" if html else b""

    def get_json(self, silent=False):
        if self.bad_json:
            raise ValueError("kaputt")
        return None if self.html else self.body

    def get_data(self, as_text=False):
        return "<html>Fehler</html>"


class Fake:
    """Ersetzt desktop._client: Antworten je (Methode, Pfadanfang) vorgeben, alles andere geht an die echte Anwendung."""

    def __init__(self, real):
        self.real, self.rules, self.calls = real, [], []

    def on(self, method, prefix, resp):
        self.rules.insert(0, (method, prefix, resp))

    def clear(self):
        self.rules = []

    def open(self, path, method="GET", json=None):
        self.calls.append((method, path))
        for m, prefix, resp in self.rules:
            if m == method and path.startswith(prefix):
                if isinstance(resp, Exception):
                    raise resp
                return resp
        return self.real.open(path, method=method, json=json)

    def get(self, path, **kw):
        return self.open(path, "GET")


@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class UiErrors(DrillCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.fake = Fake(desktop._client)
        p = mock.patch.object(desktop, "_client", self.fake)
        p.start()
        self.addCleanup(p.stop)
        self.w = desktop.Main(StubWeb())
        self.addCleanup(self.w.close)
        self.addCleanup(self.w.t_poll.stop)
        self.addCleanup(self.w.t_video.stop)
        self.w.poll()
        self.assertTrue(self.w.loaded)
        self.good_state = self.w.state
        self.base_info = self.w.cam_info.text()                                  # ohne Kamera: „⚠ Kamera startet …“ ist der Normalfall

    def normal(self):
        return self.w.cam_info.text() == self.base_info and self.w.api_fail == 0


class Helpers(UiErrors):
    def test_error_statuses_become_messages(self):
        for code, frag in ((400, "abgelehnt"), (403, "Nicht erlaubt"), (404, "Nicht gefunden"), (409, "nicht möglich"),
                           (500, "HTTP 500")):
            self.fake.on("POST", "/x", Resp(code, html=True))
            r = desktop.POST("/x")
            self.assertIn(frag, r["error"], code)
            self.fake.on("POST", "/x", Resp(code, {"error": "Genauer Grund"}))
            self.assertEqual(desktop.POST("/x"), {"error": "Genauer Grund"}, code)

    def test_post_results(self):
        self.fake.on("POST", "/x", Resp(200, None))
        self.assertEqual(desktop.POST("/x"), {})
        self.fake.on("POST", "/x", Resp(200, {"ok": True}))
        self.assertEqual(desktop.POST("/x"), {"ok": True})
        self.fake.on("POST", "/x", Resp(200, [1, 2]))
        self.assertIn("Unerwartete Antwort", desktop.POST("/x")["error"])
        self.fake.on("POST", "/x", Resp(200, bad_json=True))
        self.assertEqual(desktop.POST("/x"), {})
        self.fake.on("POST", "/x", ConnectionError("weg"))
        self.assertIn("antwortet nicht", desktop.POST("/x")["error"])

    def test_get_variants(self):
        self.fake.on("GET", "/x", Resp(500, html=True))
        self.assertIsNone(desktop.GET("/x"))
        self.assertIn("HTTP 500", desktop.LAST_API_ERROR)
        self.assertEqual(desktop.GETL("/x"), [])
        self.fake.on("GET", "/x", Resp(200, {"a": 1}))
        self.assertEqual(desktop.GETL("/x"), [])                                # Objekt statt Liste
        self.assertIn("Unerwartete", desktop.LAST_API_ERROR)
        self.assertEqual(desktop.GETD("/x"), {"a": 1})
        self.assertEqual(desktop.LAST_API_ERROR, "")
        self.fake.on("GET", "/x", Resp(200, [1]))
        self.assertIsNone(desktop.GETD("/x"))
        self.fake.on("GET", "/x", Resp(200, None))
        self.assertIsNone(desktop.GET("/x"))
        self.assertIn("Leere", desktop.LAST_API_ERROR)

    def test_delete(self):
        self.fake.on("DELETE", "/x", Resp(409, {"error": "Serie läuft noch."}))
        self.assertEqual(desktop.DELETE("/x"), {"error": "Serie läuft noch."})
        self.fake.on("DELETE", "/x", Resp(200, {"ok": True}))
        self.assertEqual(desktop.DELETE("/x"), {"ok": True})

    def test_notify_shows_and_clears_itself(self):
        self.w.notify("Es ist etwas schiefgegangen", 0.05)
        self.assertIn("schiefgegangen", self.w.msg.text())
        end = time.monotonic() + 2
        while self.w.msg.text() and time.monotonic() < end:
            self.qt.processEvents()
            time.sleep(0.01)
        self.assertEqual(self.w.msg.text(), "")

    def test_newer_message_is_not_cleared_by_an_older_timer(self):
        self.w.notify("alt", 0.05)
        self.w.notify("neu", 5)
        time.sleep(0.12)
        self.qt.processEvents()
        self.assertIn("neu", self.w.msg.text())


class Polling(UiErrors):
    def broken(self, resp):
        before = self.w.state
        self.fake.on("GET", "/api/state", resp)
        self.w.poll()                                                           # darf nicht werfen
        self.assertFalse(self.normal())
        self.assertIs(self.w.state, before)                                     # letzte gültige Anzeige bleibt

    def recover(self):
        self.fake.clear()
        self.w.poll()
        self.assertTrue(self.normal(), self.w.cam_info.text())

    def test_every_kind_of_broken_state_response(self):
        full = dict(self.good_state)
        for label, resp in (("HTTP 500 ohne JSON", Resp(500, html=True)), ("HTTP 500 mit JSON", Resp(500, {"error": "Interner Fehler"})),
                            ("HTTP 403", Resp(403, {"error": "Nur am Rechner selbst."})), ("HTTP 409", Resp(409, {"error": "x"})),
                            ("Liste statt Objekt", Resp(200, [])), ("null", Resp(200, None)), ("leeres Objekt", Resp(200, {})),
                            ("Schlüssel fehlt", Resp(200, {k: v for k, v in full.items() if k != "camera"})),
                            ("kein JSON", Resp(200, html=True)), ("JSON-Fehler", Resp(200, bad_json=True)),
                            ("Verbindungsfehler", ConnectionError("weg")), ("Zeitüberschreitung", TimeoutError("zu langsam"))):
            with self.subTest(label):
                self.broken(resp)
                self.recover()

    def test_message_names_the_reason(self):
        self.fake.on("GET", "/api/state", Resp(500, {"error": "Datenbankfehler"}))
        self.w.poll()
        self.assertIn("Datenbankfehler", self.w.cam_info.text())
        self.fake.on("GET", "/api/state", Resp(200, {"session": None}))
        self.w.poll()
        self.assertIn("Unvollständige", self.w.cam_info.text())

    def test_unexpected_content_in_a_valid_looking_state(self):
        bad = dict(self.good_state)
        bad["camera"] = {"ok": True}                                            # w, h, fps, index … fehlen
        with self.assertLogs("lasergun.app", "ERROR"):
            self.broken(Resp(200, bad))
        self.assertIn("Details im Protokoll", self.w.cam_info.text())
        self.recover()

    def test_failure_counter_and_log_are_limited(self):
        self.fake.on("GET", "/api/state", Resp(500, html=True))
        with self.assertLogs("lasergun.app", "WARNING") as logs:
            for _ in range(30):
                self.w.poll()
        self.assertEqual(len(logs.output), 1)                                   # nicht jede 120-ms-Abfrage ins Protokoll
        self.assertEqual(self.w.api_fail, 30)

    def test_running_program_survives_an_interruption(self):
        self.w.free.cur = [[0.3, 0.3], [0.7, 0.3], [0.5, 0.7]]
        self.w.free.finish_current()
        self.w.free.start()
        self.assertEqual(self.w.mode, "run")
        self.fake.on("GET", "/api/state", Resp(500, html=True))
        for _ in range(5):
            self.w.poll()
        self.assertEqual(self.w.mode, "run")                                    # keine falsche Umschaltung
        self.assertIsNotNone(app.session)
        self.fake.clear()
        app.on_hit(0.5, 0.5, 100)
        self.w.poll()
        self.assertEqual(self.w.mode, "run")
        self.assertTrue(self.normal())
        self.assertEqual(self.w.free.k_shots.text(), "1")
        self.w.free.stop()
        self.assertEqual(self.w.mode, "result")

    def test_storage_warning_is_shown_and_cleared(self):
        st = dict(self.good_state)
        st["storage"] = {"error": "Speichern fehlgeschlagen – bitte prüfen.", "ts": 1.0}
        self.fake.on("GET", "/api/state", Resp(200, st))
        self.w.poll()
        self.assertIn("Speichern fehlgeschlagen", self.w.store_info.text())
        self.assertIn("bitte prüfen", self.w.store_info.toolTip())
        self.fake.clear()
        self.w.poll()
        self.assertEqual(self.w.store_info.text(), "")

    def test_real_storage_failure_reaches_the_window(self):
        import sqlite3
        self.w.free.cur = [[0.3, 0.3], [0.7, 0.3], [0.5, 0.7]]
        self.w.free.finish_current()
        self.w.free.start()
        with mock.patch.object(storage, "add_hit", side_effect=sqlite3.OperationalError("voll")), \
                self.assertLogs("lasergun.app", "ERROR"):
            app.on_hit(0.5, 0.5, 100)
        self.w.poll()
        self.assertIn("Speichern fehlgeschlagen", self.w.store_info.text())
        self.w.free.stop()


class Actions(UiErrors):
    def test_collinear_target_is_not_accepted_and_does_not_poison_the_session(self):
        self.w.prog.setCurrentIndex(0)
        free = self.w.free
        free.cur = [[0.1, 0.1], [0.2, 0.2], [0.3, 0.3]]
        self.assertFalse(free.finish_current())
        self.assertEqual(free.targets, [])                                      # kein Fehlerobjekt in der Zielliste
        self.assertEqual(free.cur, [[0.1, 0.1], [0.2, 0.2], [0.3, 0.3]])        # Punkte bleiben zum Korrigieren
        self.assertIn("Linie", free.err.text())
        free.start()
        self.assertEqual(self.w.mode, "setup")
        self.assertIsNone(app.session)
        free.cur = [[0.3, 0.3], [0.7, 0.3], [0.5, 0.7]]                         # korrigiert → geht wieder
        free.start()
        self.assertEqual(self.w.mode, "run")
        free.stop()

    def test_fit_with_a_broken_answer(self):
        self.fake.on("POST", "/api/fit", Resp(200, {"unsinn": 1}))
        self.w.free.cur = [[0.3, 0.3], [0.7, 0.3], [0.5, 0.7]]
        self.assertFalse(self.w.free.finish_current())
        self.assertEqual(self.w.free.targets, [])
        self.assertIn("Unvollständige", self.w.free.err.text())

    def test_start_errors_are_shown_and_the_mode_stays(self):
        free = self.w.free
        free.cur = [[0.3, 0.3], [0.7, 0.3], [0.5, 0.7]]
        free.finish_current()
        for code, resp in ((500, Resp(500, html=True)), (409, Resp(409, {"error": "Session/Serie läuft bereits."})),
                           (403, Resp(403, {"error": "Nur Zuschauer – für Bedienung anmelden."}))):
            self.fake.on("POST", "/api/session/start", resp)
            free.start()
            self.assertEqual(self.w.mode, "setup", code)
            self.assertNotEqual(free.err.text(), "", code)
        self.fake.clear()
        free.start()
        self.assertEqual(self.w.mode, "run")
        free.stop()

    def test_stop_errors_do_not_lose_the_running_session(self):
        free = self.w.free
        free.cur = [[0.3, 0.3], [0.7, 0.3], [0.5, 0.7]]
        free.finish_current()
        free.start()
        for resp in (Resp(500, html=True), Resp(200, {"ok": True}), Resp(200, {"summary": {"total": 1}, "targets": []})):
            self.fake.on("POST", "/api/session/stop", resp)
            free.stop()
            self.assertEqual(self.w.mode, "run")
            self.assertNotEqual(self.w.msg.text(), "")
            self.w.msg.setText("")
        self.assertIsNotNone(app.session)                                       # weiterhin aktiv, nichts verloren
        self.fake.clear()
        free.stop()
        self.assertEqual(self.w.mode, "result")

    def test_again_error_is_shown(self):
        free = self.w.free
        free.targets = [{"kind": "zone", "points": [[0.3, 0.3], [0.7, 0.3], [0.5, 0.7]], "outer": 1, "name": ""}]
        self.fake.on("POST", "/api/session/start", Resp(500, html=True))
        self.w.set_mode("result")
        free.again()
        self.assertEqual(self.w.mode, "result")
        self.assertIn("HTTP 500", self.w.msg.text())

    def test_series_start_errors(self):
        self.fake.on("POST", "/api/sim/start", Resp(500, html=True))
        self.w.prog.setCurrentIndex(self.w.prog.findData("sim"))
        self.w.prog_changed()
        self.w.sim.start()
        self.assertEqual(self.w.mode, "simsetup")
        self.assertIn("HTTP 500", self.w.sim.err.text())
        self.fake.on("POST", "/api/game/start", Resp(409, {"error": "Session/Serie läuft bereits."}))
        self.w.prog.setCurrentIndex(self.w.prog.findData("game"))
        self.w.prog_changed()
        self.w.game.start()
        self.assertEqual(self.w.mode, "gamesetup")
        self.assertIn("läuft bereits", self.w.game.err.text())
        self.fake.on("POST", "/api/drill/start", Resp(503, {"error": "Audio nicht verfügbar (OSError) – Reaktionstraining nicht möglich."}))
        self.w.prog.setCurrentIndex(self.w.prog.findData("drill"))
        self.w.prog_changed()
        self.w.drill.zones = [dict(z) for z in ZONES]
        self.w.drill.start()
        self.assertEqual(self.w.mode, "drillsetup")
        self.assertIn("Audio nicht verfügbar", self.w.drill.err.text())

    def test_previews_with_broken_answers(self):
        self.w.prog.setCurrentIndex(self.w.prog.findData("sim"))
        self.w.prog_changed()
        self.fake.on("POST", "/api/sim/preview", Resp(200, {"ok": True}))      # geom/check fehlen
        self.w.sim.corners = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]
        self.w.sim.preview()
        self.assertIn("Unvollständige", self.w.sim.err.text())
        self.assertFalse(self.w.sim.bstart.isEnabled())
        self.fake.on("GET", "/api/sim/recommend", Resp(500, html=True))
        self.w.sim.load_rec()                                                   # darf nicht werfen
        self.assertNotEqual(self.w.sim.err.text(), "")
        self.fake.on("GET", "/api/game/options", Resp(200, {"nicht": "liste"}))
        self.w.prog.setCurrentIndex(self.w.prog.findData("game"))
        self.w.prog_changed()
        self.assertEqual(self.w.game.sim.count(), 0)

    def test_hit_buttons_report_failures(self):
        self.fake.on("POST", "/api/hit/delete_last", Resp(500, html=True))
        desktop.post_ui("/api/hit/delete_last")
        self.assertIn("HTTP 500", self.w.msg.text())

    def test_drill_stop_error_is_reported(self):
        self.fake.on("POST", "/api/drill/stop", Resp(500, html=True))
        self.w.drill.stop()
        self.assertIn("HTTP 500", self.w.msg.text())

    def test_camera_list_with_a_broken_answer(self):
        self.fake.on("GET", "/api/cameras", Resp(200, [{"index": 0}, "x", {"index": 1, "name": "A", "uid": "u"}]))
        self.w.load_cams()
        self.assertEqual([d["index"] for d in self.w.cams], [1])
        self.fake.on("GET", "/api/cameras", Resp(500, html=True))
        self.w.load_cams()
        self.assertEqual(self.w.cam_sel.count(), 4)                              # Rückfall: Indizes 0–3

    def test_diag_and_pdf_errors(self):
        self.fake.on("GET", "/diag", Resp(500, html=True))
        self.w.diag()                                                           # darf nicht werfen
        self.fake.on("GET", "/sim/pdf", Resp(500, html=True))
        self.w.open_pdf("/sim/pdf?x=1", "x.pdf")
        self.assertNotEqual(self.w.stage_hint.text(), "")


class History(UiErrors):
    def make(self):
        self.parent = self.w
        h = desktop.History(self.w)
        self.addCleanup(h.close)
        return h

    def test_lists_that_fail_are_reported_not_shown_as_empty(self):
        for path in ("/api/sessions", "/api/sim/series", "/api/game/series", "/api/drill/series"):
            self.fake.on("GET", path, Resp(500, {"error": "Datenbankfehler – Details im Protokoll."}))
        h = self.make()
        self.assertIn("nicht vollständig geladen", h.load_msg.text())
        self.assertIn("Datenbankfehler", h.load_msg.text())
        self.assertEqual((h.t_sess.rowCount(), h.t_sim.rowCount(), h.t_gm.rowCount(), h.t_dr.rowCount()), (0, 0, 0, 0))
        self.fake.clear()
        h.reload()                                                              # nach Behebung wieder normal
        self.assertEqual(h.load_msg.text(), "")

    def test_unexpected_rows_do_not_crash(self):
        self.fake.on("GET", "/api/sessions", Resp(200, [{"id": 1}]))            # Felder fehlen
        self.fake.on("GET", "/api/sim/series", Resp(200, {"keine": "liste"}))
        self.fake.on("GET", "/api/game/series", Resp(200, [1, "x", None]))
        h = self.make()
        self.assertIn("nicht vollständig geladen", h.load_msg.text())
        self.assertEqual(h.t_gm.rowCount(), 0)
        self.assertEqual(h.t_dr.rowCount(), 0)                                   # der Reiter Reaktion lädt trotzdem

    def test_one_failing_section_does_not_hide_the_others(self):
        storage.drill_create(1.0, {"distance": 3, "n": 1, "pen": {}})
        sid = storage.drill_create(2.0, {"distance": 3, "n": 1, "pen": {}})
        storage.drill_finish(sid, 3.0, __import__("drill").stats([]), True)
        self.fake.on("GET", "/api/sessions", Resp(500, html=True))
        h = self.make()
        self.assertEqual(h.t_dr.rowCount(), 1)
        self.assertIn("HTTP 500", h.load_msg.text())

    def test_session_detail_errors(self):
        sid = storage.create_session(1.0, "n", [{"kind": "zone", "points": [[0.1, 0.1], [0.2, 0.2], [0.3, 0.1]], "outer": 1}], 1280, 720)
        storage.end_session(sid, 2.0)
        h = self.make()
        self.assertEqual(h.t_sess.rowCount(), 1)
        for resp in (Resp(500, html=True), Resp(200, {"nur": "ein Teil"}), Resp(404, {"error": "nicht gefunden"})):
            self.fake.on("GET", f"/api/sessions/{sid}", resp)
            h.t_sess.clearSelection()
            h.t_sess.selectRow(0)
            h.show_session()
            self.assertIn("nicht geladen", h.d_info.text())
        self.fake.clear()
        h.show_session()
        self.assertIn("Summe", h.d_info.text())

    def test_delete_errors_are_shown(self):
        sid = storage.create_session(1.0, "n", [{"kind": "zone", "points": [[0.1, 0.1], [0.2, 0.2], [0.3, 0.1]], "outer": 1}], 1280, 720)
        storage.end_session(sid, 2.0)
        h = self.make()
        h.t_sess.selectRow(0)
        h.show_session()
        self.fake.on("DELETE", "/api/sessions", Resp(409, {"error": "Session läuft noch."}))
        with mock.patch.object(desktop, "confirm_delete", return_value=True):
            h.del_session()
        self.assertIn("Session läuft noch", h.load_msg.text())
        self.assertEqual(len(storage.list_sessions()), 1)                        # nichts gelöscht
        self.fake.clear()
        h.t_sess.selectRow(0)
        h.show_session()
        with mock.patch.object(desktop, "confirm_delete", return_value=True):
            h.del_session()
        self.assertEqual(storage.list_sessions(), [])

    def test_series_delete_errors(self):
        for create, finish, table, path in ((storage.sim_create, None, "t_sim", "/api/sim/series"),):
            pass
        sid = storage.drill_create(1.0, {"distance": 3, "n": 1, "pen": {}})
        storage.drill_finish(sid, 2.0, __import__("drill").stats([]), True)
        h = self.make()
        h.t_dr.selectRow(0)
        self.fake.on("DELETE", "/api/drill/series", Resp(500, html=True))
        with mock.patch.object(desktop, "confirm_delete", return_value=True):
            h.del_drill()
        self.assertIn("Löschen nicht möglich", h.load_msg.text())
        self.assertEqual(len(storage.drill_list()), 1)

    def test_drill_detail_error(self):
        sid = storage.drill_create(1.0, {"distance": 3, "n": 1, "pen": {}})
        storage.drill_finish(sid, 2.0, __import__("drill").stats([]), True)
        h = self.make()
        self.fake.on("GET", f"/api/drill/series/{sid}", Resp(500, html=True))
        h.t_dr.selectRow(0)
        self.assertIn("nicht geladen", h.dr_detail.text())


class RealRoutes(UiErrors):
    """Die echten Fehlerantworten der Anwendung (kein Fake): sie erreichen die Oberfläche als lesbare Meldung."""

    def test_database_error_in_a_real_route(self):
        import sqlite3
        with mock.patch.object(storage, "list_sessions", side_effect=sqlite3.OperationalError("voll")), \
                self.assertLogs("lasergun.app", "ERROR"):
            h = desktop.History(self.w)
        self.addCleanup(h.close)
        self.assertIn("Datenbankfehler", h.load_msg.text())

    def test_unexpected_error_in_state_route_does_not_kill_the_window(self):
        with mock.patch.object(app, "_state_snapshot", side_effect=RuntimeError("kaputt")), \
                self.assertLogs("lasergun.app", "ERROR"):
            self.w.poll()
            self.assertFalse(self.normal())
            self.assertIn("Interner Fehler", self.w.cam_info.text())
        self.w.poll()
        self.assertTrue(self.normal())

    def test_audio_failure_in_a_running_drill_is_shown_and_restart_works(self):
        d = self.w.drill
        self.w.prog.setCurrentIndex(self.w.prog.findData("drill"))
        self.w.prog_changed()
        d.zones = [dict(z) for z in ZONES]
        self.beeper.fail = True
        with self.assertLogs("lasergun.drill", "ERROR"):
            d.start()
            end = time.monotonic() + 4
            while self.w.mode == "drillrun" and time.monotonic() < end:
                self.w.poll()
                time.sleep(0.01)
        self.assertEqual(self.w.mode, "drillresult")
        self.assertIn("Startsignal", d.r_err.text())
        self.beeper.fail = False
        d.back()
        d.start()                                                                # ohne Neustart der Anwendung wieder möglich
        self.assertEqual(self.w.mode, "drillrun")
        d.stop()


if __name__ == "__main__":
    unittest.main()
