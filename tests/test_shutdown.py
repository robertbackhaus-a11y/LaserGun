# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""2.4.0 – kontrollierter Shutdown, erneutes Speichern nach Speicherfehlern, Wiederherstellungsdatei und Neustart.
Kamera, Lautsprecher und Datenbankausfälle werden simuliert."""
import json
import os
import sqlite3
import threading
import time
import unittest
from pathlib import Path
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
import recovery
import storage
from tests.test_drill import FakeBeeper
from tests.test_stability import GAME, PROGRAMS, SIM, RING, Programs

DOWN = sqlite3.OperationalError("database or disk is full")


class Beeper(FakeBeeper):
    closed = 0

    def close(self):
        self.closed += 1


def db_down():
    """Alle Datenbankzugriffe schlagen fehl (storage.db wirft)."""
    return mock.patch.object(storage, "db", side_effect=DOWN)


class Base(Programs):
    def setUp(self):
        super().setUp()
        self.beeper = Beeper()
        app._beeper = self.beeper
        self.addCleanup(setattr, app, "_beeper", None)
        for p in (mock.patch.object(app, "beeper", lambda: self.beeper), mock.patch.object(app.cam, "stop", return_value=True)):
            p.start()
            self.addCleanup(p.stop)
        self.cam_stop = app.cam.stop

    def rows(self, sql, *args):
        con = sqlite3.connect(storage.DB)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def begin(self, prog):
        self.assertEqual(self.start(prog)[0], 200, prog)

    def fire(self, prog, n=3):
        """n gültige Schüsse in die laufende Einheit (leicht versetzt: gleiche Zeit und Stelle würden als derselbe Schuss gelten)."""
        for i in range(n):
            self.k = getattr(self, "k", 0) + 1
            x = 0.5 + 0.002 * self.k
            if prog == "drill":
                self.assertTrue(self.wait(lambda: app.dr and app.dr["engine"].phase == "live"))
                before = len(app.dr["shots"])
                with mock.patch.object(app.cam, "hit_time", app.dr["engine"]._t_beep + 0.1 + 0.01 * i):
                    app.on_hit(x, 0.5, 100)
                self.assertTrue(self.wait(lambda: app.dr is None or len(app.dr["shots"]) > before))
            else:
                app.on_hit(x, 0.5, 100)

    def count(self, prog):
        t = {"free": "hits", "sim": "sim_shots", "game": "game_shots", "drill": "drill_shots"}[prog]
        return self.rows(f"SELECT COUNT(*) FROM {t}")[0][0]

    def unit_row(self, prog):
        t = {"free": "sessions", "sim": "sim_series", "game": "game_series", "drill": "drill_series"}[prog]
        con = sqlite3.connect(storage.DB)
        con.row_factory = sqlite3.Row
        try:
            return dict(con.execute(f"SELECT * FROM {t} ORDER BY id DESC LIMIT 1").fetchone())
        finally:
            con.close()


class Shutdown(Base):
    def test_a_running_unit_is_ended_and_marked_as_aborted(self):
        for prog in PROGRAMS:
            self.begin(prog)
            self.fire(prog, 2)
            res = app.shutdown("Test")
            row = self.unit_row(prog)
            self.assertEqual(res["stopped"], [{"free": "session", "sim": "sim", "game": "game", "drill": "drill"}[prog]], prog)
            self.assertEqual((res["unsaved"], res["file"]), (0, None), prog)
            self.assertIsNotNone(row["ended"], prog)
            if prog != "free":
                self.assertEqual(row["complete"], 0, f"{prog}: abgebrochene Einheit nicht als regulär abgeschlossen kennzeichnen")
                self.assertEqual(row["n_shots"], 2, prog)
            self.assertEqual(self.count(prog), 2, prog)                        # Ergebnis bleibt erhalten
            self.assertEqual([p for p in PROGRAMS if self.active(p)], [], prog)
            self.assertEqual(app._journal, [], prog)
            app._closing = False                                                 # nächstes Programm im selben Test

    def test_nothing_is_closed_that_was_finished_regularly(self):
        self.begin("sim")
        for _ in range(5):
            app.on_hit(0.5, 0.5, 100)
        self.assertIsNone(app.sim)
        res = app.shutdown()
        self.assertEqual(res["stopped"], [])
        self.assertEqual(self.unit_row("sim")["complete"], 1)                  # bleibt „regulär“, wird nicht überschrieben

    def test_no_new_hits_are_processed_during_and_after_shutdown(self):
        self.begin("free")
        app.on_hit(0.5, 0.5, 100)
        app.shutdown()
        before = (self.count("free"), len(app.test_hits))
        app.on_hit(0.5, 0.5, 100)
        app.on_hit(0.99, 0.5, 100)
        self.assertEqual((self.count("free"), len(app.test_hits)), before)

    def test_audio_camera_and_threads_are_released(self):
        self.begin("drill")
        self.assertTrue(self.wait(lambda: self.beeper.beeps >= 1))
        engine = app.dr["engine"]
        res = app.shutdown()
        self.assertEqual(res["stopped"], ["drill"])
        self.assertFalse(engine.thread.is_alive())                               # Trainings-Thread beendet
        self.assertGreaterEqual(self.beeper.stops, 1)                            # laufender Ton gestoppt
        self.assertEqual(self.beeper.closed, 1)                                  # Audioausgabe freigegeben
        self.cam_stop.assert_called_once()                                       # Kamera freigegeben
        self.assertIsNone(app.dr)
        self.assertIsNone(self.state()["drill"])

    def test_it_is_safe_to_call_twice(self):
        self.begin("sim")
        app.on_hit(0.5, 0.5, 100)
        first = app.shutdown()
        second = app.shutdown()
        self.assertEqual(first["stopped"], ["sim"])
        self.assertEqual(second["stopped"], [])
        self.cam_stop.assert_called_once()
        self.assertEqual(self.beeper.closed, 1)

    def test_nothing_running(self):
        res = app.shutdown()
        self.assertEqual(res, {"stopped": [], "unsaved": 0, "file": None})

    def test_a_stuck_training_thread_does_not_block_the_shutdown(self):
        gate = threading.Event()
        self.beeper.gate = gate                                                  # beep() hängt (Audiogerät antwortet nicht)
        self.begin("drill")
        self.assertTrue(self.wait(lambda: self.beeper.beeps >= 1))
        started = time.monotonic()
        res = app.shutdown()
        elapsed = time.monotonic() - started
        gate.set()
        self.assertLess(elapsed, 5.0)
        self.assertIsNone(app.dr)                                                # Einheit trotzdem abgeschlossen
        self.cam_stop.assert_called_once()

    def test_unsaved_data_are_reported_as_lost_when_the_recovery_file_cannot_be_written(self):
        self.begin("free")
        with db_down(), self.assertLogs("lasergun.app", "ERROR"), mock.patch.object(app.recovery, "write", return_value=False):
            app.on_hit(0.5, 0.5, 100)
            res = app.shutdown()
        self.assertGreater(res["unsaved"], 0)
        self.assertIsNone(res["file"])                                           # nichts behaupten, was nicht gesichert ist
        self.cam_stop.assert_called_once()

    def test_errors_in_audio_or_camera_do_not_abort_the_shutdown(self):
        self.begin("free")
        with mock.patch.object(self.beeper, "close", side_effect=OSError("weg")), \
                mock.patch.object(app.cam, "stop", side_effect=RuntimeError("hängt")), self.assertLogs("lasergun.app", "ERROR"):
            res = app.shutdown()
        self.assertEqual(res["stopped"], ["session"])
        self.assertIsNotNone(self.unit_row("free")["ended"])

    def test_database_down_at_shutdown_saves_to_the_recovery_file(self):
        self.begin("sim")
        self.fire("sim", 2)
        with db_down(), self.assertLogs("lasergun.app", "ERROR"):
            app.on_hit(0.5, 0.5, 100)                                            # dieser Schuss kommt nicht in die Datenbank
            res = app.shutdown()
        self.assertGreaterEqual(res["unsaved"], 2)                                 # Schuss + Abschluss
        self.assertEqual(Path(res["file"]), app.RECOVERY_FILE)
        saved = json.loads(app.RECOVERY_FILE.read_text(encoding="utf-8"))
        self.assertEqual([(u["kind"], len(u["shots"]), u["closed"], u["complete"]) for u in saved["units"]], [("sim", 3, True, False)])
        self.cam_stop.assert_called_once()                                       # Kamera trotzdem freigegeben


@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class WindowClose(Base):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def make(self):
        from tests.test_ui_flows import StubWeb
        w = desktop.Main(StubWeb())
        self.addCleanup(w.t_poll.stop)
        self.addCleanup(w.t_video.stop)
        w.poll()
        return w

    def test_closing_the_window_ends_a_running_unit(self):
        for prog in PROGRAMS:
            w = self.make()
            self.begin(prog)
            self.fire(prog, 1)
            w.close()
            self.assertTrue(w.t_poll.isActive() is False and w.t_video.isActive() is False, prog)
            self.assertEqual([p for p in PROGRAMS if self.active(p)], [], prog)
            row = self.unit_row(prog)
            self.assertIsNotNone(row["ended"], prog)
            if prog != "free":
                self.assertEqual(row["complete"], 0, prog)
            self.assertEqual(self.count(prog), 1, prog)
            app._closing = False
        self.assertEqual(self.cam_stop.call_count, len(PROGRAMS))

    def test_the_window_closes_even_if_the_shutdown_fails(self):
        w = self.make()
        with mock.patch.object(app, "shutdown", side_effect=RuntimeError("kaputt")), self.assertLogs("lasergun.app", "ERROR"):
            w.close()
        self.assertFalse(w.t_poll.isActive())

    def test_unsaved_data_are_announced_when_closing(self):
        w = self.make()
        self.begin("sim")
        with db_down(), self.assertLogs("lasergun.app", "ERROR"), \
                mock.patch.object(desktop.QMessageBox, "warning") as box:
            app.on_hit(0.5, 0.5, 100)
            w.close()
        box.assert_called_once()
        self.assertIn(str(app.RECOVERY_FILE), box.call_args[0][2])

    def test_loss_is_announced_when_even_the_recovery_file_fails(self):
        w = self.make()
        self.begin("sim")
        with db_down(), self.assertLogs("lasergun.app", "ERROR"),                 mock.patch.object(app.recovery, "write", return_value=False),                 mock.patch.object(desktop.QMessageBox, "critical") as crit, mock.patch.object(desktop.QMessageBox, "warning") as warn:
            app.on_hit(0.5, 0.5, 100)
            w.close()
        crit.assert_called_once()
        warn.assert_not_called()
        self.assertIn("gehen verloren", crit.call_args[0][2])

    def test_no_message_when_everything_is_saved(self):
        w = self.make()
        self.begin("free")
        app.on_hit(0.5, 0.5, 100)
        with mock.patch.object(desktop.QMessageBox, "warning") as box:
            w.close()
        box.assert_not_called()


class Retry(Base):
    def fail_adds(self, prog):
        name = {"free": "add_hit", "sim": "sim_add_shot", "game": "game_add_shot", "drill": "drill_add_shot"}[prog]
        return mock.patch.object(storage, name, side_effect=DOWN)

    def test_unsaved_shots_are_saved_again_without_duplicates(self):
        for prog in PROGRAMS:
            self.begin(prog)
            with self.fail_adds(prog), self.assertLogs("lasergun.app", "ERROR"):
                self.fire(prog, 2)
            self.assertEqual(self.count(prog), 0, prog)                         # nichts in der Datenbank
            st = self.state()["storage"]
            self.assertEqual(st["pending"], 2, prog)
            self.assertIn("Speichern fehlgeschlagen", st["error"], prog)
            code, r = self.jpost("/api/storage/retry")
            self.assertEqual((code, r), (200, {"ok": True, "saved": 2, "pending": 0}), prog)
            self.assertEqual(self.count(prog), 2, prog)
            self.assertIsNone(self.state()["storage"], prog)
            self.assertEqual(self.jpost("/api/storage/retry")[1], {"ok": True, "saved": 0, "pending": 0}, prog)    # zweite Wiederholung
            self.assertEqual(self.count(prog), 2, prog)                         # keine Doppelten
            self.stop(prog)
            self.finish_drill_thread()
            self.assertEqual(self.count(prog), 2, prog)

    def test_unsaved_ending_is_saved_again(self):
        fin = {"sim": "sim_finish", "game": "game_finish", "drill": "drill_finish"}
        for prog in PROGRAMS:
            self.begin(prog)
            self.fire(prog, 2)
            target = "end_session" if prog == "free" else fin[prog]
            with mock.patch.object(storage, target, side_effect=DOWN), self.assertLogs("lasergun.app", "ERROR"):
                self.stop(prog)
                self.finish_drill_thread()
            row = self.unit_row(prog)
            self.assertIsNone(row["ended"], prog)                                # Abschluss fehlt noch
            self.assertEqual(self.state()["storage"]["pending"], 1, prog)
            self.assertEqual(self.jpost("/api/storage/retry")[1]["pending"], 0, prog)
            row = self.unit_row(prog)
            self.assertIsNotNone(row["ended"], prog)
            if prog != "free":
                self.assertEqual((row["complete"], row["n_shots"]), (0, 2), prog)
            self.assertEqual(self.count(prog), 2, prog)

    def test_retry_while_the_database_is_still_down(self):
        self.begin("sim")
        with db_down(), self.assertLogs("lasergun.app", "ERROR"):
            app.on_hit(0.5, 0.5, 100)
            code, r = self.jpost("/api/storage/retry")
            self.assertEqual((code, r["ok"], r["saved"], r["pending"]), (200, False, 0, 1))
            self.assertTrue(app.RECOVERY_FILE.exists())                          # Wiederherstellungsdatei, solange etwas fehlt
        self.assertEqual(self.jpost("/api/storage/retry")[1], {"ok": True, "saved": 1, "pending": 0})
        self.assertFalse(app.RECOVERY_FILE.exists())                             # … und weg, sobald alles gespeichert ist
        self.stop("sim")

    def test_the_next_unit_start_saves_what_is_missing(self):
        self.begin("sim")
        with self.fail_adds("sim"), self.assertLogs("lasergun.app", "ERROR"):
            app.on_hit(0.5, 0.5, 100)
        old = app.sim["id"]
        self.stop("sim")
        self.begin("free")                                                       # Datenbank ist wieder da
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sim_shots WHERE series_id=?", old)[0][0], 1)
        self.assertEqual(self.rows("SELECT complete FROM sim_series WHERE id=?", old)[0][0], 0)
        self.assertIsNone(self.state()["storage"])
        self.stop("free")

    def test_a_write_that_arrived_despite_the_error_is_not_written_twice(self):
        real = storage.sim_add_shot

        def arrives_but_reports_failure(uid, s):
            real(uid, s)
            raise DOWN
        self.begin("sim")
        with mock.patch.object(storage, "sim_add_shot", side_effect=arrives_but_reports_failure), self.assertLogs("lasergun.app", "ERROR"):
            app.on_hit(0.5, 0.5, 100)
        self.assertEqual(self.count("sim"), 1)
        self.assertEqual(self.jpost("/api/storage/retry")[1], {"ok": True, "saved": 1, "pending": 0})
        self.assertEqual(self.count("sim"), 1)                                   # nicht doppelt
        self.assertIsNotNone(app.sim["shots"][0]["db_id"])
        self.assertEqual(self.jpost("/api/hit/delete_last")[0], 200)             # und lässt sich löschen
        self.assertEqual(self.count("sim"), 0)
        self.stop("sim")

    def test_deleting_an_unsaved_shot_touches_no_row(self):
        self.begin("sim")
        app.on_hit(0.5, 0.5, 100)
        with self.fail_adds("sim"), self.assertLogs("lasergun.app", "ERROR"):
            app.on_hit(0.5, 0.5, 100)
        with mock.patch.object(storage, "sim_delete_shot") as delete:
            self.jpost("/api/hit/delete_last")                                   # der ungespeicherte Schuss
            delete.assert_not_called()
        self.assertEqual(self.state()["storage"]["pending"], 0)                  # der verworfene Schuss wird nicht mehr erwartet
        self.assertEqual(self.count("sim"), 1)
        self.stop("sim")

    def test_status_bar_and_retry_button(self):
        if not HAVE_QT:
            self.skipTest("PySide6 nicht verfügbar")
        from tests.test_ui_flows import StubWeb
        qt = QApplication.instance() or QApplication([])
        w = desktop.Main(StubWeb())
        self.addCleanup(w.t_poll.stop)
        self.addCleanup(w.t_video.stop)
        w.poll()
        self.assertTrue(w.store_btn.isHidden())
        self.begin("sim")
        with self.fail_adds("sim"), self.assertLogs("lasergun.app", "ERROR"):
            app.on_hit(0.5, 0.5, 100)
        w.poll()
        self.assertIn("1 offen", w.store_info.text())
        self.assertFalse(w.store_btn.isHidden())
        with db_down(), self.assertLogs("lasergun.app", "ERROR"):
            w.store_retry()
        self.assertIn("weiter nicht möglich", w.msg.text())
        w.store_retry()
        self.assertIn("Alles gespeichert", w.msg.text())
        self.assertEqual(w.store_info.text(), "")
        self.assertTrue(w.store_btn.isHidden())
        del qt


class Restart(Base):
    """Neustart nach einem fehlgeschlagenen Speichervorgang: die Wiederherstellungsdatei wird beim Start übernommen."""

    def fresh_start(self):
        """Programmneustart nachstellen: Zustand und Journal weg, Datenbank wird wieder geöffnet, Wiederherstellung läuft."""
        app._journal.clear()
        app._closing = False
        app._storage_error = None
        app._init_storage()
        return app.recover_unsaved()

    def crash_with_unsaved(self, prog, saved=1, lost=2):
        lost = 1 if prog == "drill" and saved + lost >= 3 else lost             # die Reaktionsserie hat 3 Runden: nicht zu Ende schießen
        self.begin(prog)
        self.fire(prog, saved)
        with db_down(), self.assertLogs("lasergun.app", "ERROR"):
            self.fire(prog, lost)
            res = app.shutdown()
        self.assertEqual(res["unsaved"] >= lost, True)
        self.assertTrue(app.RECOVERY_FILE.exists())
        return res

    def test_every_program_is_restored_after_a_restart(self):
        for prog in PROGRAMS:
            self.crash_with_unsaved(prog, saved=1, lost=2)
            total = 2 if prog == "drill" else 3
            self.assertEqual(self.count(prog), 1, prog)                          # in der Datenbank steht nur der erste Schuss
            self.assertEqual(self.fresh_start(), 1, prog)
            self.assertFalse(app.RECOVERY_FILE.exists(), prog)
            self.assertEqual(self.count(prog), total, prog)                      # alle, ohne Doppelte
            row = self.unit_row(prog)
            self.assertIsNotNone(row["ended"], prog)
            if prog != "free":
                self.assertEqual((row["complete"], row["n_shots"]), (0, total), prog)    # als abgebrochen gekennzeichnet
            self.assertEqual(self.fresh_start(), 0, prog)                        # ein zweiter Start findet nichts mehr
            self.assertEqual(self.count(prog), total, prog)

    def test_importing_the_same_file_twice_creates_no_duplicates(self):
        self.crash_with_unsaved("game", saved=1, lost=2)
        backup = app.RECOVERY_FILE.read_bytes()
        self.fresh_start()
        self.assertEqual(self.count("game"), 3)
        app.RECOVERY_FILE.write_bytes(backup)                                    # dieselbe Datei noch einmal
        self.fresh_start()
        self.assertEqual(self.count("game"), 3)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM game_series")[0][0], 1)

    def test_a_replaced_database_gets_the_unit_created_again(self):
        self.crash_with_unsaved("sim", saved=1, lost=2)
        for t in ("sim_shots", "sim_series"):
            con = sqlite3.connect(storage.DB)
            con.execute(f"DELETE FROM {t}")
            con.commit()
            con.close()                                                          # leere (neue) Datenbank
        self.assertEqual(self.fresh_start(), 1)
        self.assertEqual(self.count("sim"), 3)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sim_series")[0][0], 1)

    def test_a_unit_number_of_another_unit_is_not_taken_over(self):
        self.crash_with_unsaved("sim", saved=1, lost=1)
        old_id = json.loads(app.RECOVERY_FILE.read_text())["units"][0]["id"]
        con = sqlite3.connect(storage.DB)
        con.execute("UPDATE sim_series SET started = started + 1000 WHERE id=?", (old_id,))      # gleiche Nummer, andere Einheit
        con.commit()
        con.close()
        self.fresh_start()
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sim_series")[0][0], 2)  # die fremde Einheit bleibt unangetastet
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sim_shots WHERE series_id=?", old_id)[0][0], 1)

    def test_database_still_down_at_restart_keeps_the_file(self):
        self.crash_with_unsaved("free", saved=0, lost=2)
        content = app.RECOVERY_FILE.read_bytes()
        app._journal.clear()
        app._closing = False
        with db_down(), self.assertLogs("lasergun.app", "ERROR"):
            self.assertEqual(app.recover_unsaved(), 0)
        self.assertTrue(app.RECOVERY_FILE.exists())
        self.assertEqual(json.loads(app.RECOVERY_FILE.read_text())["units"], json.loads(content)["units"])
        self.assertIn("nicht übernommen", self.state()["storage"]["error"])
        self.assertEqual(app.recover_unsaved(), 1)                               # später, mit Datenbank
        self.assertEqual(self.count("free"), 2)

    def test_unreadable_recovery_file_is_set_aside(self):
        app.RECOVERY_FILE.write_text("{kein json", encoding="utf-8")
        with self.assertLogs("lasergun.app", "ERROR"):
            self.assertEqual(self.fresh_start(), 0)
        self.assertFalse(app.RECOVERY_FILE.exists())
        self.assertEqual(len(list(app.RECOVERY_FILE.parent.glob("unsaved.json.corrupt-*"))), 1)

    def test_drill_statistics_are_recomputed_for_the_restored_series(self):
        self.crash_with_unsaved("drill", saved=1, lost=1)
        self.fresh_start()
        row = self.unit_row("drill")
        self.assertEqual((row["n_shots"], row["complete"]), (2, 0))
        self.assertIsNotNone(row["mean_rt"])
        self.assertAlmostEqual(row["best_rt"], 0.1, places=2)


class RecoveryFile(unittest.TestCase):
    def setUp(self):
        from tests.support import tmp_dir
        self.dir = tmp_dir()
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)
        self.path = self.dir / "unsaved.json"

    def test_round_trip_and_numpy_values(self):
        import numpy as np
        units = [{"kind": "sim", "id": 1, "shots": [{"x": np.float64(0.5), "n": np.int64(3)}]}]
        self.assertTrue(recovery.write(self.path, units))
        self.assertEqual(recovery.read(self.path), [{"kind": "sim", "id": 1, "shots": [{"x": 0.5, "n": 3}]}])
        self.assertFalse(list(self.dir.glob("*.tmp")))

    def test_failed_write_keeps_the_old_file(self):
        recovery.write(self.path, [{"kind": "a"}])
        with self.assertLogs("lasergun.app", "ERROR"):
            self.assertFalse(recovery.write(self.path, [{"kind": object()}]))
        self.assertEqual(recovery.read(self.path), [{"kind": "a"}])
        self.assertFalse(list(self.dir.glob("*.tmp")))

    def test_missing_wrong_format_and_remove(self):
        self.assertEqual(recovery.read(self.path), [])
        self.path.write_text(json.dumps({"format": 99, "units": []}))
        with self.assertLogs("lasergun.app", "ERROR"):
            self.assertEqual(recovery.read(self.path), [])
        self.assertEqual(len(list(self.dir.glob("unsaved.json.corrupt-*"))), 1)
        recovery.write(self.path, [])
        recovery.remove(self.path)
        recovery.remove(self.path)                                               # fehlende Datei ist kein Fehler
        self.assertFalse(self.path.exists())


class NothingChanges(Programs):
    def test_no_recovery_file_in_normal_operation(self):
        for prog in PROGRAMS:
            self.start(prog)
            if prog != "drill":
                app.on_hit(0.5, 0.5, 100)
            self.stop(prog)
            self.finish_drill_thread()
        self.assertFalse(app.RECOVERY_FILE.exists())
        self.assertEqual(app._journal, [])
        self.assertIsNone(self.state()["storage"])


if __name__ == "__main__":
    unittest.main()
