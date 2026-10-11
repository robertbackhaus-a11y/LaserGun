# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""2.3.0 – Stabilität der vier Trainingsprogramme: Programmwechsel, Abbruch und Neustart, Datenbankfehler, verspätete Treffer,
Kamera- und Audioausfall. Kamera und Lautsprecher werden simuliert."""
import sqlite3
import threading
import time
import unittest
from unittest import mock

import app
import camera
import storage
from tests.apicase import ApiCase
from tests.support import scale_corners
from tests.test_drill_api import ZONES, DrillCase

PROGRAMS = ("free", "sim", "game", "drill")
RING = {"kind": "ring", "outer": 1, "points": [[0.4, 0.3], [0.6, 0.3], [0.6, 0.7], [0.4, 0.7]]}
SIM = {"corners": scale_corners(ox=350, oy=100), "real": 5, "sim": 25, "stage": 0, "n": 5}
GAME = {"corners": scale_corners(ox=350, oy=100), "ex": "sau_front", "real": 3, "sim": 10, "n": 5}


class Programs(DrillCase):
    """Alle vier Programme über die API; das Reaktionstraining mit simuliertem Ton und kurzen Zeiten."""

    def start(self, prog):
        if prog == "free":
            return self.jpost("/api/session/start", {"targets": [RING]})
        if prog == "sim":
            return self.jpost("/api/sim/start", SIM)
        if prog == "game":
            return self.jpost("/api/game/start", GAME)
        return self.jpost("/api/drill/start", {"zones": ZONES, "n": 3})

    def stop(self, prog):
        path = {"free": "/api/session/stop", "sim": "/api/sim/stop", "game": "/api/game/stop", "drill": "/api/drill/stop"}[prog]
        return self.jpost(path)

    def active(self, prog):
        return {"free": app.session, "sim": app.sim, "game": app.gm, "drill": app.dr}[prog] is not None

    def only(self, prog):
        return [p for p in PROGRAMS if self.active(p)] == ([prog] if prog else [])

    def finish_drill_thread(self):
        if app.dr:
            self.post("/api/drill/stop")
            self.wait(lambda: app.dr is None)


class Exclusivity(Programs):
    def test_no_second_program_can_start_while_one_runs(self):
        for first in PROGRAMS:
            self.assertEqual(self.start(first)[0], 200, first)
            for second in PROGRAMS:
                code, r = self.start(second)
                self.assertEqual(code, 409, f"{first} → {second}")
                self.assertIn("läuft bereits", r["error"])
                self.assertTrue(self.only(first), f"{first} → {second}")
            self.stop(first)
            self.finish_drill_thread()
            self.assertTrue(self.only(None), first)

    def test_every_program_can_follow_every_other_after_stop(self):
        for first in PROGRAMS:
            for second in PROGRAMS:
                self.assertEqual(self.start(first)[0], 200, first)
                self.stop(first)
                self.finish_drill_thread()
                self.assertEqual(self.start(second)[0], 200, f"{first} → {second}")
                self.stop(second)
                self.finish_drill_thread()
                self.assertTrue(self.only(None), f"{first} → {second}")

    def test_results_of_the_previous_program_do_not_leak_into_the_next(self):
        self.start("sim")
        app.on_hit(0.5, 0.5, 100)
        self.stop("sim")
        self.assertIsNotNone(self.state()["sim_result"])
        self.assertEqual(self.start("game")[0], 200)
        st = self.state()
        self.assertEqual((st["game"]["stats"]["n"], st["hits"], st["test_hits"]), (0, [], []))
        self.assertIsNone(st["drill"])
        self.stop("game")
        self.assertEqual(self.start("free")[0], 200)
        self.assertEqual(self.state()["hits"], [])                             # keine Treffer der Serie davor
        app.on_hit(0.5, 0.5, 100)
        self.assertEqual(len(self.state()["hits"]), 1)
        self.stop("free")

    def test_restart_after_error_without_restarting_the_app(self):
        with mock.patch.object(storage, "create_session", side_effect=sqlite3.OperationalError("disk I/O error")), \
                self.assertLogs("lasergun.app", "ERROR"):
            code, r = self.start("free")
        self.assertEqual(code, 500)
        self.assertIn("Datenbank", r["error"])                               # lesbare Meldung statt leerer 500-Seite
        self.assertTrue(self.only(None))
        self.assertEqual(self.start("free")[0], 200)                         # danach geht es wieder
        self.stop("free")
        for prog, patched in (("sim", "sim_create"), ("game", "game_create"), ("drill", "drill_create")):
            with mock.patch.object(storage, patched, side_effect=sqlite3.OperationalError("locked")), \
                    self.assertLogs("lasergun.app", "ERROR"):
                self.assertEqual(self.start(prog)[0], 500, prog)
            self.assertTrue(self.only(None), prog)
            self.assertEqual(self.start(prog)[0], 200, prog)
            self.stop(prog)
            self.finish_drill_thread()

    def test_resolution_change_is_refused_in_every_program(self):
        for p in (mock.patch.object(app.cam, "switch"), mock.patch.object(app.cam, "set_resolution")):
            p.start()
            self.addCleanup(p.stop)
        for prog in PROGRAMS:
            self.start(prog)
            code, r = self.jpost("/api/camera", {"index": 0, "width": 640, "height": 480})
            self.assertEqual(code, 409, prog)
            self.assertEqual((app.settings["camera_width"], app.settings["camera_height"]), (1280, 720), prog)
            self.assertEqual(self.jpost("/api/camera", {"index": 0, "width": 1280, "height": 720})[0], 200, prog)
            self.stop(prog)
            self.finish_drill_thread()

    def test_stopped_drill_leaves_audio_and_camera_usable(self):
        cam = app.cam
        self.start("drill")
        self.assertTrue(self.wait(lambda: self.beeper.beeps >= 1))
        self.stop("drill")
        self.assertTrue(self.wait(lambda: app.dr is None))
        self.assertIs(app.cam, cam)
        beeps = self.beeper.beeps
        self.assertEqual(self.jpost("/api/drill/beep")[0], 200)              # Ton danach weiter möglich
        self.assertEqual(self.beeper.beeps, beeps + 1)
        self.assertGreaterEqual(self.beeper.stops, 1)
        self.assertEqual(self.start("drill")[0], 200)                        # und ein zweites Training
        self.assertTrue(self.wait(lambda: self.beeper.beeps > beeps + 1))
        self.stop("drill")
        threads = [t for t in threading.enumerate() if t.name == "lasergun-drill" and t.is_alive()]
        self.assertTrue(self.wait(lambda: not any(t.is_alive() for t in threads)))


class Hits(Programs):
    def shots_of(self, prog):
        st = self.state()
        return len(st["hits"]) if prog == "free" else len(st["sim" if prog == "sim" else "game"]["shots"])

    def test_stale_hit_from_before_the_start_is_not_assigned_to_the_new_session(self):
        # Treffer, dessen Bild vor dem Start der neuen Einheit liegt, aber erst danach verarbeitet wird (Kamera-Thread wartete auf lock)
        stale = time.monotonic() - 0.5
        for prog in ("free", "sim", "game"):
            self.start(prog)
            with mock.patch.object(app.cam, "hit_time", stale):
                app.on_hit(0.5, 0.5, 100)
            self.assertEqual(self.shots_of(prog), 0, prog)
            app.on_hit(0.5, 0.5, 100)                                          # ein aktueller Treffer zählt
            self.assertEqual(self.shots_of(prog), 1, prog)
            self.stop(prog)

    def test_stale_hit_does_not_become_a_false_start(self):
        self.start("drill")
        with mock.patch.object(app.cam, "hit_time", time.monotonic() - 3.0):
            app.on_hit(0.5, 0.5, 100)
        time.sleep(0.15)
        self.assertEqual([s for s in app.dr["shots"] if s["early"]] if app.dr else [], [])
        self.stop("drill")

    def test_hits_while_a_program_is_stopped_never_raise_and_are_never_lost_in_the_database(self):
        errors = []
        big = {"sim": dict(SIM, n=100), "game": dict(GAME, n=100)}
        for prog in ("free", "sim", "game"):
            if prog == "free":
                self.start("free")
            else:
                self.jpost("/api/sim/start" if prog == "sim" else "/api/game/start", big[prog])
            stop = threading.Event()

            def shooter():
                while not stop.is_set():
                    try:
                        app.on_hit(0.5, 0.5, 100)
                    except Exception as e:  # noqa: BLE001
                        errors.append(e)
                    time.sleep(0.0005)
            t = threading.Thread(target=shooter, daemon=True)
            t.start()
            try:
                time.sleep(0.05)
                self.assertEqual(self.stop(prog)[0], 200, prog)
                time.sleep(0.05)
            finally:
                stop.set()
                t.join(2)
            self.assertTrue(self.only(None), prog)
            # Treffer nach dem Stopp gehören keiner Einheit mehr: nur noch Testtreffer
            self.assertEqual(self.state()["hits"], [])
            if prog != "free":
                saved = storage.sim_list() if prog == "sim" else storage.game_list()
                self.assertTrue(saved and saved[0]["n_shots"] >= 1, prog)
                self.assertEqual(saved[0]["n_shots"], len(self.state()[f"{prog}_result"]["shots"]), prog)   # Anzeige = Datenbank
        self.assertEqual(errors, [])

    def test_hit_in_a_stopped_state_is_a_test_hit(self):
        app.on_hit(0.2, 0.2, 90)
        self.assertEqual(len(self.state()["test_hits"]), 1)
        self.start("free")
        self.assertEqual(self.state()["test_hits"], [])                      # Start verwirft Testtreffer
        self.stop("free")


class DatabaseFailures(Programs):
    FAIL = sqlite3.OperationalError("database or disk is full")

    def test_series_finish_failure_does_not_block_the_program(self):
        for prog, finish in (("sim", "sim_finish"), ("game", "game_finish")):
            self.start(prog)
            with mock.patch.object(storage, finish, side_effect=self.FAIL), self.assertLogs("lasergun.app", "ERROR"):
                for _ in range(5):
                    app.on_hit(0.5, 0.5, 100)                                   # der fünfte Schuss beendet die Serie
            self.assertTrue(self.only(None), f"{prog}: Serie hängt nach Speicherfehler")
            st = self.state()
            self.assertIsNotNone(st[f"{prog}_result" if prog == "sim" else "game_result"], prog)
            self.assertIn("Speichern", (st["storage"] or {}).get("error", ""), prog)
            self.assertEqual(self.start(prog)[0], 200, prog)                  # sofort wieder startbar
            self.stop(prog)

    def test_stop_with_failing_database_still_ends_the_program(self):
        for prog, finish in (("sim", "sim_finish"), ("game", "game_finish")):
            self.start(prog)
            app.on_hit(0.5, 0.5, 100)
            with mock.patch.object(storage, finish, side_effect=self.FAIL), self.assertLogs("lasergun.app", "ERROR"):
                code, r = self.stop(prog)
            self.assertEqual(code, 200, prog)
            self.assertTrue(self.only(None), prog)

    def test_session_stop_with_failing_database(self):
        self.start("free")
        app.on_hit(0.5, 0.5, 100)
        with mock.patch.object(storage, "end_session", side_effect=self.FAIL), self.assertLogs("lasergun.app", "ERROR"):
            code, r = self.stop("free")
        self.assertEqual(code, 200)
        self.assertTrue(self.only(None))
        self.assertEqual(r["summary"]["shots"], 1)                              # Zusammenfassung aus dem Speicher
        self.assertIn("Speichern", self.state()["storage"]["error"])
        self.assertEqual(self.start("free")[0], 200)
        self.stop("free")

    def test_shot_write_failure_keeps_the_shot_visible_and_reports_it(self):
        self.start("sim")
        with mock.patch.object(storage, "sim_add_shot", side_effect=self.FAIL), self.assertLogs("lasergun.app", "ERROR"):
            app.on_hit(0.5, 0.5, 100)
        st = self.state()
        self.assertEqual(len(st["sim"]["shots"]), 1)                            # Schuss wird angezeigt und gezählt
        self.assertIn("Speichern", st["storage"]["error"])
        app.on_hit(0.5, 0.5, 100)                                              # weiter geht es
        self.assertEqual(len(self.state()["sim"]["shots"]), 2)
        self.stop("sim")

    def test_session_hit_write_failure(self):
        self.start("free")
        with mock.patch.object(storage, "add_hit", side_effect=self.FAIL), self.assertLogs("lasergun.app", "ERROR"):
            app.on_hit(0.5, 0.5, 100)
        self.assertEqual(len(self.state()["hits"]), 1)
        self.assertEqual(self.jpost("/api/hit/delete_last")[0], 200)           # Löschen ohne Datenbankzeile geht
        self.assertEqual(self.state()["hits"], [])
        self.stop("free")

    def test_drill_write_failure_does_not_block(self):
        self.start("drill")
        self.assertTrue(self.wait(lambda: app.dr and app.dr["engine"].phase == "live"))
        t0 = app.dr["engine"]._t_beep
        with mock.patch.object(storage, "drill_add_shot", side_effect=self.FAIL), \
                mock.patch.object(storage, "drill_finish", side_effect=self.FAIL), self.assertLogs("lasergun.app", "ERROR"):
            with mock.patch.object(app.cam, "hit_time", t0 + 0.1):
                app.on_hit(0.5, 0.5, 100)
            self.assertTrue(self.wait(lambda: app.dr and len(app.dr["shots"]) == 1))
            self.stop("drill")
            self.assertTrue(self.wait(lambda: app.dr is None))
        self.assertTrue(self.only(None))
        self.assertIsNotNone(self.state()["drill_result"])
        self.assertEqual(self.start("drill")[0], 200)
        self.stop("drill")

    def test_storage_warning_is_cleared_by_the_next_successful_start(self):
        self.start("sim")
        with mock.patch.object(storage, "sim_add_shot", side_effect=self.FAIL), self.assertLogs("lasergun.app", "ERROR"):
            app.on_hit(0.5, 0.5, 100)
        self.stop("sim")
        self.assertIsNotNone(self.state()["storage"])
        self.start("sim")
        self.assertIsNone(self.state()["storage"])
        self.stop("sim")

    def test_history_routes_report_database_errors_as_json(self):
        with mock.patch.object(storage, "list_sessions", side_effect=self.FAIL), self.assertLogs("lasergun.app", "ERROR"):
            r = self.c.get("/api/sessions")
        self.assertEqual(r.status_code, 500)
        self.assertIn("Datenbank", r.get_json()["error"])
        with mock.patch.object(storage, "drill_delete", side_effect=self.FAIL), self.assertLogs("lasergun.app", "ERROR"):
            r = self.c.delete("/api/drill/series/1")
        self.assertEqual((r.status_code, "Datenbank" in r.get_json()["error"]), (500, True))


class StartupDatabase(unittest.TestCase):
    def setUp(self):
        from tests.support import tmp_dir
        self.dir = tmp_dir()
        self._old, storage.DB = storage.DB, self.dir / "t.db"
        self.addCleanup(self._restore)

    def _restore(self):
        import shutil
        storage.DB = self._old
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_fresh_install_creates_everything(self):
        self.assertFalse(storage.DB.exists())
        app._init_storage()
        con = sqlite3.connect(storage.DB)
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        con.close()
        self.assertLessEqual({"sessions", "hits", "sim_series", "sim_shots", "game_series", "game_shots", "drill_series",
                              "drill_shots"}, names)

    def test_unreadable_database_is_kept_aside_and_replaced(self):
        storage.DB.write_bytes(b"das ist keine SQLite-Datenbank" * 50)
        with self.assertLogs("lasergun.app", "ERROR"):
            app._init_storage()
        kept = list(self.dir.glob("t.db.corrupt-*"))
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0].read_bytes().startswith(b"das ist keine"))     # Original unverändert erhalten
        self.assertEqual(storage.list_sessions(), [])                           # neue, nutzbare Datenbank

    def test_a_locked_database_is_not_moved_aside(self):
        with mock.patch.object(storage, "init", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(sqlite3.OperationalError), self.assertLogs("lasergun.app", "ERROR"):
                app._init_storage()
        self.assertEqual(list(self.dir.glob("*.corrupt-*")), [])


class CameraAndSettings(Programs):
    def test_missing_camera_does_not_break_state_or_training(self):
        with mock.patch.object(app.cam, "ok", False), mock.patch.object(app.cam, "error", "Kamera 0 lässt sich nicht öffnen"):
            st = self.state()
            self.assertEqual((st["camera"]["ok"], st["camera"]["error"]), (False, "Kamera 0 lässt sich nicht öffnen"))
            for prog in PROGRAMS:
                self.assertEqual(self.start(prog)[0], 200, prog)
                self.assertEqual(self.stop(prog)[0], 200 if prog != "drill" else 200, prog)
                self.finish_drill_thread()

    def test_camera_reconnect_keeps_running_programs(self):
        self.start("sim")
        with mock.patch.object(app.cam, "switch") as sw:
            self.assertEqual(self.jpost("/api/camera", {"index": 0})[0], 200)       # „Kamera neu verbinden“
        sw.assert_called_once_with(0)
        self.assertTrue(self.active("sim"))
        self.stop("sim")

    def test_settings_survive_program_runs_and_failures(self):
        app.settings.update(threshold=61, min_area=4, cooldown_ms=300, detector="classic", camera_width=640, camera_height=480)
        app.save_settings()
        for prog in PROGRAMS:
            self.start(prog)
            self.stop(prog)
            self.finish_drill_thread()
        with mock.patch.object(storage, "sim_create", side_effect=sqlite3.OperationalError("x")), self.assertLogs("lasergun.app", "ERROR"):
            self.start("sim")
        import json
        saved = json.loads(app.SETTINGS_FILE.read_text())
        self.assertEqual((saved["threshold"], saved["min_area"], saved["cooldown_ms"], saved["detector"],
                          saved["camera_width"], saved["camera_height"]), (61, 4, 300, "classic", 640, 480))
        self.assertEqual(len(saved["drill_zones"]), 3)                           # vom Reaktionstraining gemerkte Zonen
        again = app.load_settings()
        self.assertEqual((again["threshold"], again["detector"]), (61, "classic"))


class Persistence(Programs):
    """Vollständigkeit und Konsistenz der gespeicherten Daten aller vier Programme, Wiederöffnen und Löschen."""

    def rows(self, sql, *args):
        con = sqlite3.connect(storage.DB)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def run_all(self):
        """Je Programm eine reguläre Einheit mit festen Schüssen; liefert die gemeldeten Ergebnisse."""
        out = {}
        self.assertEqual(self.start("free")[0], 200)
        for x in (0.5, 0.45, 0.62):                                          # Treffer, Treffer, Fehlschuss im Rand des Zielbereichs
            app.on_hit(x, 0.5, 100)
        self.assertEqual(self.stop("free")[0], 200)
        self.assertEqual(self.start("sim")[0], 200)
        for _ in range(5):
            app.on_hit(0.5, 0.5, 100)
        out["sim"] = self.state()["sim_result"]
        self.assertEqual(self.start("game")[0], 200)
        for _ in range(5):
            app.on_hit(0.5, 0.5, 100)
        out["game"] = self.state()["game_result"]
        self.assertEqual(self.start("drill")[0], 200)
        for after in (0.2, 0.3, 0.4):
            self.assertTrue(self.wait(lambda: app.dr and app.dr["engine"].phase == "live"))
            with mock.patch.object(app.cam, "hit_time", app.dr["engine"]._t_beep + after):
                app.on_hit(0.5, 0.5, 100)
            self.assertTrue(self.wait(lambda: app.dr is None or app.dr["engine"].phase != "live"))
        self.assertTrue(self.wait(lambda: app.dr is None))
        out["drill"] = self.state()["drill_result"]
        return out

    def test_regular_completion_is_stored_completely(self):
        res = self.run_all()
        sess = storage.list_sessions()[0]
        self.assertEqual(sess["shots"], 3)
        self.assertIsNotNone(sess["ended"])
        for key, lister, n in (("sim", storage.sim_list, 5), ("game", storage.game_list, 5)):
            row = lister()[0]
            self.assertEqual((row["n_shots"], row["complete"]), (n, 1), key)
            self.assertEqual(row["n_shots"], len(res[key]["shots"]), key)
            self.assertIsNotNone(row["ended"], key)
        row = storage.drill_list()[0]
        self.assertEqual((row["n_shots"], row["complete"], row["n_planned"]), (3, 1, 3))
        full = storage.drill_get(row["id"])
        self.assertEqual(len(full["shots"]), 3)
        self.assertEqual([x["rt"] for x in full["shots"]], [x["rt"] for x in res["drill"]["shots"]])

    def test_drill_series_row_matches_its_shots(self):
        self.run_all()
        for row in storage.drill_list():
            full = storage.drill_get(row["id"])
            valid = [x for x in full["shots"] if not x["early"]]
            rts = [x["rt"] for x in valid if x["rt"] is not None]
            self.assertEqual(row["n_shots"], len(valid))
            self.assertEqual(row["n_early"], len(full["shots"]) - len(valid))
            self.assertEqual(row["n_a"] + row["n_c"] + row["n_d"] + row["n_miss"], len(valid))
            self.assertAlmostEqual(row["mean_rt"], sum(rts) / len(rts), places=3)
            self.assertEqual(row["best_rt"], min(rts))

    def test_data_survive_reopening_and_a_second_start_of_the_application(self):
        self.run_all()
        paths = (("sessions", "/api/sessions"), ("sim", "/api/sim/series"), ("game", "/api/game/series"), ("drill", "/api/drill/series"))
        before = {name: self.jget(path)[1] for name, path in paths}
        self.assertTrue(all(len(v) == 1 for v in before.values()), before)
        app._init_storage()                                                 # Neustart der Anwendung mit derselben Datenbank
        app._init_storage()
        self.assertEqual(before, {name: self.jget(path)[1] for name, path in paths})

    def test_delete_removes_everything_of_a_series_and_nothing_else(self):
        self.run_all()
        self.run_all()
        tables = ("hits", "sessions", "sim_shots", "sim_series", "game_shots", "game_series", "drill_shots", "drill_series")
        counts = lambda: [self.rows(f"SELECT COUNT(*) FROM {t}")[0][0] for t in tables]  # noqa: E731
        self.assertEqual(counts(), [6, 2, 10, 2, 10, 2, 6, 2])
        self.assertEqual(self.c.delete(f"/api/sessions/{storage.list_sessions()[0]['id']}").status_code, 200)
        self.assertEqual(self.c.delete(f"/api/sim/series/{storage.sim_list()[0]['id']}").status_code, 200)
        self.assertEqual(self.c.delete(f"/api/game/series/{storage.game_list()[0]['id']}").status_code, 200)
        self.assertEqual(self.c.delete(f"/api/drill/series/{storage.drill_list()[0]['id']}").status_code, 200)
        self.assertEqual(counts(), [3, 1, 5, 1, 5, 1, 3, 1])                # genau je eine Einheit weniger, keine Waisen
        for shots, series in (("hits", "sessions"), ("sim_shots", "sim_series"), ("game_shots", "game_series"),
                              ("drill_shots", "drill_series")):
            col = "session_id" if shots == "hits" else "series_id"
            self.assertEqual(self.rows(f"SELECT COUNT(*) FROM {shots} WHERE {col} NOT IN (SELECT id FROM {series})")[0][0], 0, shots)

    def test_unexpected_end_closes_open_units_on_the_next_start(self):
        self.start("free")
        app.on_hit(0.5, 0.5, 100)
        sid = app.session["id"]
        gid = storage.game_create(1.0, {"ex": "sau_front", "real": 3, "sim": 10, "n": 5, "sim_req": 10})
        storage.game_add_shot(gid, {"ts": 2.0, "x": 0.5, "y": 0.5, "wx": 0, "wy": 0, "zone": "A", "points": 5})
        did = storage.drill_create(1.0, {"distance": 3, "n": 5})
        storage.drill_add_shot(did, {"idx": 1, "ts": 5.0, "delay": 2.0, "rt": 0.4, "zone": "A", "penalty": 0.0, "total": 0.4,
                                     "x": 0.5, "y": 0.5, "early": False})
        app.session = None                                                   # Programmende ohne sauberen Abschluss
        app._init_storage()                                                  # nächster Start
        self.assertIsNotNone(storage.get_summary(sid)["ended"])
        self.assertEqual(storage.get_summary(sid)["shots"], 1)               # Treffer bleiben erhalten
        g = [r for r in storage.game_list() if r["id"] == gid][0]
        self.assertEqual((g["complete"], g["n_shots"], g["n_a"]), (0, 1, 1))
        d = [r for r in storage.drill_list() if r["id"] == did][0]
        self.assertEqual((d["complete"], d["n_shots"]), (0, 1))

    def test_2_2_5_database_is_opened_and_extended_without_loss(self):
        # Datenbank im Stand 2.2.5 (Tabellen und Spalten wie heute): Sie wird unverändert weiterverwendet
        self.run_all()
        tables = ("sessions", "hits", "sim_series", "sim_shots", "game_series", "game_shots", "drill_series", "drill_shots")
        cols = {t: [r[1] for r in self.rows(f"PRAGMA table_info({t})")] for t in tables}
        app._init_storage()
        self.assertEqual(cols, {t: [r[1] for r in self.rows(f"PRAGMA table_info({t})")] for t in tables})   # kein neues Schema
        self.assertEqual(len(storage.list_sessions()), 1)
        self.assertEqual(len(storage.drill_list()), 1)


class NoSecondCamera(Programs):
    def test_programs_never_create_or_restart_a_camera(self):
        with mock.patch.object(app, "_new_camera") as new, mock.patch.object(app.cam, "start") as start, \
                mock.patch.object(app.cam, "stop") as stop:
            for prog in PROGRAMS:
                self.start(prog)
                self.stop(prog)
                self.finish_drill_thread()
        new.assert_not_called()
        start.assert_not_called()
        stop.assert_not_called()


class UnexpectedErrors(ApiCase):
    def test_unexpected_exception_in_an_api_route_is_json(self):
        with mock.patch.object(app, "_state_snapshot", side_effect=RuntimeError("kaputt")), self.assertLogs("lasergun.app", "ERROR"):
            r = self.c.get("/api/state")
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.mimetype, "application/json")
        self.assertIn("error", r.get_json())
        self.assertNotIn("kaputt", r.get_json()["error"])                       # keine internen Details nach außen

    def test_pages_keep_their_default_error_response(self):
        r = self.c.get("/gibt-es-nicht")
        self.assertEqual(r.status_code, 404)


if __name__ == "__main__":
    unittest.main()
