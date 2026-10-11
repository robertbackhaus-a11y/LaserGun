# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""UI-01 – Qt-Verlauf: Löschen von Sessions und Serien verlangt eine Bestätigung (Qt offscreen, ohne Bildschirm).

desktop.py wird hier importiert, bevor die API-Tests Anfragen stellen: der Import registriert die Route /api/ui/show.
"""
import os
import unittest
from unittest import mock

_cwd = os.getcwd()
try:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    import desktop
    HAVE_QT = True
except ImportError:                                        # PySide6 nicht installiert (z. B. ARM-32-Bit)
    HAVE_QT = False
finally:
    os.chdir(_cwd)                                         # desktop.py wechselt beim Import in sein Verzeichnis

import storage
from tests.apicase import ApiCase

RING = {"kind": "ring", "outer": 1, "rings": 10, "points": [[0.4, 0.5], [0.6, 0.5], [0.5, 0.6]], "name": "", "fw": 1280, "fh": 720}
SIMCFG = {"real": 5.0, "sim": 25.0, "stage": 2, "d_sim": 100, "d_real": 20.0, "r_eff": 10.9, "caliber": 9.0,
          "cal_on": True, "hand": "R", "n": 20}
GAMECFG = {"ex": "sau_front", "real": 3.0, "sim": 10.0, "n": 10}


@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class HistoryDeletion(ApiCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.sid = storage.create_session(1_700_000_000.0, "Probe 5 m", [RING], 1280, 720)
        for i in range(2):
            storage.add_hit(self.sid, {"ts": 1_700_000_001.0 + i, "x": 0.5, "y": 0.5, "target": 0, "score": 9, "peak": 100})
        storage.end_session(self.sid, 1_700_000_060.0)
        self.sim_id = storage.sim_create(1_700_000_100.0, SIMCFG)
        storage.sim_add_shot(self.sim_id, {"ts": 1_700_000_101.0, "x": 0.5, "y": 0.5, "dx": 0.0, "dy": 0.0, "hit": True})
        storage.sim_finish(self.sim_id, 1_700_000_200.0, {"n": 1, "hits": 1, "mpi_x": 0.0, "mpi_y": 0.0, "mean_dev": 0.0,
                                                         "tendency": None}, True)
        self.game_id = storage.game_create(1_700_000_300.0, GAMECFG)
        storage.game_add_shot(self.game_id, {"ts": 1_700_000_301.0, "x": 0.5, "y": 0.5, "wx": 0.0, "wy": 4.0, "zone": "A", "points": 5})
        storage.game_finish(self.game_id, 1_700_000_400.0, {"n": 1, "points": 5, "count": {"A": 1, "B": 0, "C": 0, "miss": 0},
                                                           "mpi_x": 0.0, "mpi_y": 0.0, "mean_dev": 0.0, "dir": "zentral"}, True)
        self.h = desktop.History(None)
        self.addCleanup(self.h.close)

    def rows(self, table):
        with storage.db() as c:
            return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    # --- Sessions ----------------------------------------------------------------
    def test_session_cancel_changes_nothing(self):
        self.h.t_sess.selectRow(0)
        info_before = self.h.d_info.text()
        with mock.patch.object(desktop, "confirm_delete", return_value=False) as ask:
            self.h.del_session()
        ask.assert_called_once()
        self.assertEqual(self.rows("sessions"), 1)
        self.assertEqual(self.rows("hits"), 2)
        self.assertEqual(self.h.cur_sid, self.sid)                         # Auswahl unverändert
        self.assertEqual(self.h.d_info.text(), info_before)
        self.assertEqual(self.h.t_sess.rowCount(), 1)

    def test_session_confirm_deletes(self):
        self.h.t_sess.selectRow(0)
        with mock.patch.object(desktop, "confirm_delete", return_value=True):
            self.h.del_session()
        self.assertEqual((self.rows("sessions"), self.rows("hits")), (0, 0))
        self.assertIsNone(self.h.cur_sid)
        self.assertEqual(self.h.t_sess.rowCount(), 0)
        self.assertEqual(self.h.d_info.text(), "")

    def test_session_question_names_the_unit(self):
        self.h.t_sess.selectRow(0)
        with mock.patch.object(desktop, "confirm_delete", return_value=False) as ask:
            self.h.del_session()
        parent, title, text = ask.call_args.args
        self.assertIs(parent, self.h)
        self.assertEqual(title, "Session löschen")
        self.assertIn(desktop.fdate(1_700_000_000.0), text)
        self.assertIn("Probe 5 m", text)
        self.assertIn("2 Schüsse", text)
        self.assertIn("endgültig", text)

    def test_session_without_selection_does_not_ask(self):
        with mock.patch.object(desktop, "confirm_delete") as ask:
            self.h.del_session()
        ask.assert_not_called()
        self.assertEqual(self.rows("sessions"), 1)

    # --- Distanzsimulation -------------------------------------------------------
    def test_sim_cancel_and_confirm(self):
        self.h.t_sim.selectRow(0)
        with mock.patch.object(desktop, "confirm_delete", return_value=False) as ask:
            self.h.del_sim()
        self.assertEqual((self.rows("sim_series"), self.rows("sim_shots")), (1, 1))
        self.assertEqual(self.h.t_sim.rowCount(), 1)
        text = ask.call_args.args[2]
        self.assertIn(desktop.fdate(1_700_000_100.0), text)
        self.assertIn("5→25 m", text)
        self.assertIn("Stufe 3", text)
        self.assertIn("1/1", text)
        with mock.patch.object(desktop, "confirm_delete", return_value=True):
            self.h.del_sim()
        self.assertEqual((self.rows("sim_series"), self.rows("sim_shots")), (0, 0))
        self.assertEqual(self.h.t_sim.rowCount(), 0)

    def test_sim_without_selection_does_not_ask(self):
        with mock.patch.object(desktop, "confirm_delete") as ask:
            self.h.del_sim()
        ask.assert_not_called()

    # --- Fangschuss --------------------------------------------------------------
    def test_game_cancel_and_confirm(self):
        self.h.t_gm.selectRow(0)
        with mock.patch.object(desktop, "confirm_delete", return_value=False) as ask:
            self.h.del_game()
        self.assertEqual((self.rows("game_series"), self.rows("game_shots")), (1, 1))
        text = ask.call_args.args[2]
        self.assertIn(desktop.fdate(1_700_000_300.0), text)
        self.assertIn("Schwarzwild", text)
        self.assertIn("3→10 m", text)
        self.assertIn("1 / 0 / 0 / 0", text)
        with mock.patch.object(desktop, "confirm_delete", return_value=True):
            self.h.del_game()
        self.assertEqual((self.rows("game_series"), self.rows("game_shots")), (0, 0))
        self.assertEqual(self.h.t_gm.rowCount(), 0)

    def test_game_without_selection_does_not_ask(self):
        with mock.patch.object(desktop, "confirm_delete") as ask:
            self.h.del_game()
        ask.assert_not_called()

    # --- Dialog selbst -----------------------------------------------------------
    def press(self, action):
        """Wartet auf den modalen Dialog und löst dann `action(box)` aus."""
        def run():
            for w in QApplication.topLevelWidgets():
                if isinstance(w, QMessageBox) and w.isVisible():
                    action(w)
                    return
            QTimer.singleShot(20, run)
        QTimer.singleShot(20, run)

    def test_dialog_default_is_cancel(self):
        seen = {}

        def inspect(box):
            seen["default"] = box.defaultButton().text()
            seen["escape"] = box.escapeButton().text()
            seen["buttons"] = sorted(b.text() for b in box.buttons())
            seen["text"] = box.text()
            box.reject()                                                    # Esc / Fenster schließen
        self.press(inspect)
        self.assertFalse(desktop.confirm_delete(self.h, "Titel", "Frage?"))
        self.assertEqual(seen["default"], "Abbrechen")
        self.assertEqual(seen["escape"], "Abbrechen")
        self.assertEqual(seen["buttons"], ["Abbrechen", "Löschen"])
        self.assertEqual(seen["text"], "Frage?")

    def test_dialog_delete_button_confirms(self):
        self.press(lambda box: next(b for b in box.buttons() if b.text() == "Löschen").click())
        self.assertTrue(desktop.confirm_delete(self.h, "Titel", "Frage?"))

    def test_dialog_cancel_button_declines(self):
        self.press(lambda box: next(b for b in box.buttons() if b.text() == "Abbrechen").click())
        self.assertFalse(desktop.confirm_delete(self.h, "Titel", "Frage?"))

    def test_real_dialog_flow_through_the_history_window(self):
        self.h.t_sess.selectRow(0)
        self.press(lambda box: next(b for b in box.buttons() if b.text() == "Abbrechen").click())
        self.h.del_session()
        self.assertEqual(self.rows("sessions"), 1)
        self.press(lambda box: next(b for b in box.buttons() if b.text() == "Löschen").click())
        self.h.del_session()
        self.assertEqual(self.rows("sessions"), 0)


if __name__ == "__main__":
    unittest.main()
