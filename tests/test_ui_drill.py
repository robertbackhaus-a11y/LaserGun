# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reaktionstraining in der Qt-Oberfläche: Auswahl, Zonenmarkierung, Start, Lauf, Ergebnis, Verlauf (offscreen, ohne Hardware)."""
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


@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class QtDrill(DrillCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.w = desktop.Main(StubWeb())
        self.addCleanup(self.w.close)
        self.addCleanup(self.w.t_poll.stop)
        self.addCleanup(self.w.t_video.stop)
        self.w.poll()
        self.d = self.w.drill

    def pick_drill(self):
        self.w.prog.setCurrentIndex(self.w.prog.findData("drill"))
        self.w.prog_changed()

    def mark(self, cls, pts):
        self.d.set_cls(cls)
        for x, y in pts:
            self.w.on_click(x, y)
        self.assertTrue(self.d.finish_zone())

    def mark_all(self):
        for z in ZONES:
            self.mark(z["cls"], z["points"])

    def poll_until(self, cond, timeout=4.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.w.poll()
            if cond():
                return True
            time.sleep(0.01)
        return False

    # ----------------------------------------------------------------------------------------------------
    def test_program_list_has_the_fourth_mode_and_keeps_the_others(self):
        self.assertEqual([self.w.prog.itemData(i) for i in range(self.w.prog.count())], ["free", "sim", "game", "drill", "dsb"])
        for key, mode in (("sim", "simsetup"), ("game", "gamesetup"), ("free", "setup"), ("drill", "drillsetup")):
            self.w.prog.setCurrentIndex(self.w.prog.findData(key))
            self.w.prog_changed()
            self.assertEqual(self.w.mode, mode)
            shown = {name: not c.isHidden() for name, c in (("free", self.w.free.setup), ("sim", self.w.sim.setup),
                                                            ("game", self.w.game.setup), ("drill", self.d.setup))}
            self.assertEqual(shown, {k: k == key for k in shown}, key)
            self.assertFalse(self.d.run.isHidden() and mode == "drillrun")

    def test_keys_are_only_active_in_the_drill_modes(self):
        k = self.w.keys
        self.assertEqual([k[n].isEnabled() for n in ("space", "esc", "enter")], [False, False, False])
        self.pick_drill()
        self.assertEqual([k[n].isEnabled() for n in ("space", "esc", "enter")], [True, False, True])
        self.w.set_mode("drillrun")
        self.assertEqual([k[n].isEnabled() for n in ("space", "esc", "enter")], [False, True, False])
        self.w.set_mode("drillresult")
        self.assertEqual([k[n].isEnabled() for n in ("space", "esc", "enter")], [True, False, False])
        self.w.set_mode("setup")
        self.assertEqual([k[n].isEnabled() for n in ("space", "esc", "enter")], [False, False, False])

    def test_zone_marking(self):
        self.pick_drill()
        self.assertIn("Klick ins Bild", self.w.stage_hint.text())
        self.d.set_cls("A")
        self.w.on_click(0.4, 0.4)
        self.w.on_click(0.6, 0.4)
        self.assertFalse(self.d.finish_zone())                                  # erst ab 3 Punkten
        self.assertIn("Mindestens 3", self.d.err.text())
        self.w.on_click(0.6, 0.6)
        self.d.undo()
        self.assertEqual(len(self.d.cur), 2)
        self.w.on_click(0.6, 0.6)
        self.w.on_click(0.4, 0.6)
        self.assertTrue(self.d.finish_zone())
        self.mark("C", ZONES[1]["points"])
        self.assertEqual([z["cls"] for z in self.d.zones], ["A", "C"])
        self.assertEqual(self.d.zlist.count(), 2)
        self.d.zlist.setCurrentRow(0)
        self.d.del_zone()
        self.assertEqual([z["cls"] for z in self.d.zones], ["C"])
        self.d.clear()
        self.assertEqual(self.d.zones, [])

    def test_start_needs_zones(self):
        self.pick_drill()
        self.d.start()
        self.assertEqual(self.w.mode, "drillsetup")
        self.assertIn("Trefferzonen", self.d.err.text())
        self.assertIsNone(app.dr)

    def test_complete_training_flow(self):
        self.pick_drill()
        self.mark_all()
        self.d.n.setValue(2)
        self.d.pen["C"].setValue(0.8)
        self.d.start()
        self.assertEqual(self.w.mode, "drillrun")
        self.assertIsNotNone(app.dr)
        self.assertEqual(app.dr["cfg"]["pen"]["C"], 0.8)
        self.assertEqual(len(app.dr["cfg"]["zones"]), 3)
        self.assertTrue(self.poll_until(lambda: self.d.phase.text() in ("SIGNAL!", "Achtung …")))
        self.shoot((0.5, 0.5), 0.25)
        self.assertTrue(self.poll_until(lambda: self.d.k_cnt.text().startswith("1 /")))
        self.assertIn("0,250", self.d.k_mean.text())
        self.shoot((0.35, 0.5), 0.35)
        self.assertTrue(self.poll_until(lambda: self.w.mode == "drillresult"))
        self.assertIn("Ergebnis", self.d.r_title.text())
        self.assertEqual(self.d.r_cnt.text(), "1 / 1 / 0 / 0")
        self.assertIn("0,300", self.d.r_mean.text())                            # Ø der Reaktionszeiten
        self.assertIn("0,700", self.d.r_tot.text())                             # Gesamtzeiten 0,25 und 0,35 + 0,8 → Ø 0,70
        self.assertIn("nicht kalibriert", self.d.r_info.text())
        self.assertEqual(self.d.r_err.text(), "")
        # Nächste Serie startet wieder
        self.d.again()
        self.assertEqual(self.w.mode, "drillrun")
        self.d.stop()
        self.assertTrue(self.poll_until(lambda: self.w.mode in ("drillsetup", "drillresult")))

    def test_abort_with_the_key_and_the_button(self):
        self.pick_drill()
        self.mark_all()
        self.d.start()
        self.assertEqual(self.w.mode, "drillrun")
        self.w.key_escape()
        self.assertTrue(self.poll_until(lambda: app.dr is None))
        self.assertTrue(self.poll_until(lambda: self.w.mode == "drillsetup"))      # keine Schüsse → zurück zu den Einstellungen
        self.assertGreaterEqual(self.beeper.stops, 1)
        self.d.start()
        self.assertTrue(self.poll_until(lambda: app.dr is not None and self.w.mode == "drillrun"))
        self.shoot((0.5, 0.5), 0.2)
        self.assertTrue(self.poll_until(lambda: self.d.k_cnt.text().startswith("1 /")))
        self.d.stop()
        self.assertTrue(self.poll_until(lambda: self.w.mode == "drillresult"))
        self.assertIn("Abgebrochen", self.d.r_title.text())

    def test_space_starts_and_repeats_but_not_while_typing(self):
        self.pick_drill()
        self.mark_all()
        with mock.patch.object(desktop.QApplication, "focusWidget", return_value=self.d.n):
            self.w.key_space()
        self.assertIsNone(app.dr)                                               # Fokus in einem Zahlenfeld: Leertaste gehört dem Feld
        self.w.key_space()
        self.assertIsNotNone(app.dr)
        self.d.stop()

    def test_false_start_is_counted(self):
        self.pick_drill()
        self.mark_all()
        self.d.n.setValue(1)
        self.d.start()
        self.assertTrue(self.wait(lambda: app.dr and app.dr["engine"].phase in ("wait", "live")))
        app.on_hit(0.5, 0.5, 100)                                               # Schuss im Warten, Bild nach dem Start des Trainings
        self.assertTrue(self.poll_until(lambda: self.d.k_early.text() == "1"))
        self.shoot((0.5, 0.5), 0.2)
        self.assertTrue(self.poll_until(lambda: self.w.mode == "drillresult"))
        self.assertEqual(self.d.r_early.text(), "1")

    def test_audio_failure_is_shown(self):
        self.pick_drill()
        self.mark_all()
        self.beeper.fail = True
        with self.assertLogs("lasergun.drill", "ERROR"):
            self.d.start()
            self.assertTrue(self.poll_until(lambda: self.w.mode in ("drillresult", "drillsetup")))
        self.assertEqual(self.w.mode, "drillresult")
        self.assertIn("Startsignal", self.d.r_err.text())
        self.d.back()
        self.assertEqual(self.w.mode, "drillsetup")

    def test_test_tone_messages(self):
        self.pick_drill()
        self.d.test_beep()
        self.assertEqual(self.d.err.text(), "")
        self.assertIn("nicht gemessen", self.d.timing.text())
        self.beeper.fail = True
        self.d.test_beep()
        self.assertIn("Kein Ton", self.d.err.text())

    def test_settings_are_restored_in_the_form(self):
        app.settings.update(drill_n=7, drill_dmin=1.5, drill_dmax=6.0, drill_timeout=5.0, drill_pause=2.0, drill_comp_ms=40,
                            drill_distance=5, drill_pen={"A": 0.2, "C": 0.6, "D": 1.0, "miss": 3.0}, drill_zones=[ZONES[0]])
        self.d.zones = []
        self.d.init(app.settings)
        self.assertEqual((self.d.n.value(), self.d.dmin.value(), self.d.dmax.value(), self.d.tout.value(), self.d.pause.value(),
                          self.d.comp.value(), self.d.dist.currentData()), (7, 1.5, 6.0, 5.0, 2.0, 40, 5))
        self.assertEqual({k: sp.value() for k, sp in self.d.pen.items()}, {"A": 0.2, "C": 0.6, "D": 1.0, "miss": 3.0})
        self.assertEqual(len(self.d.zones), 1)

    def test_existing_programs_still_work_next_to_the_new_one(self):
        # Freies Training: Start und Stopp über die Oberfläche wie bisher
        self.w.free.cur = [[0.3, 0.3], [0.7, 0.3], [0.5, 0.7]]
        self.w.free.finish_current()
        self.w.free.start()
        self.assertEqual(self.w.mode, "run")
        self.assertEqual(self.jpost("/api/drill/start", {"zones": ZONES})[0], 409)       # exklusiv
        self.w.free.stop()
        self.assertIsNone(app.session)
        self.assertEqual(self.jpost("/api/drill/start", {"zones": ZONES})[0], 200)
        self.post("/api/drill/stop")


@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class QtDrillHistory(DrillCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        cfg = {"distance": 3, "n": 2, "pen": {"A": 0, "C": 0.5, "D": 1.5, "miss": 2.5}, "audio": "Test", "zones": []}
        for i, rt in enumerate((0.40, 0.52)):
            sid = storage.drill_create(1_700_000_000.0 + i * 60, cfg)
            shots = [{"idx": 1, "ts": 5.0, "delay": 2.1, "rt": rt, "zone": "A", "penalty": 0.0, "total": rt, "x": 0.5, "y": 0.5, "early": False},
                     {"idx": 2, "ts": 6.0, "delay": 3.0, "rt": None, "zone": None, "penalty": 2.5, "total": 3.5, "x": None, "y": None, "early": False}]
            for s in shots:
                storage.drill_add_shot(sid, s)
            import drill
            storage.drill_finish(sid, 9.0, drill.stats(shots), True)
        self.parent = desktop.Main(StubWeb())
        self.addCleanup(self.parent.close)
        self.addCleanup(self.parent.t_poll.stop)
        self.addCleanup(self.parent.t_video.stop)
        self.h = desktop.History(self.parent)
        self.addCleanup(self.h.close)

    def test_history_lists_and_shows_a_series_again(self):
        self.assertEqual(self.h.t_dr.rowCount(), 2)
        self.assertIn("2 Serien", self.h.dr_sum.text())
        self.assertIn("Bestzeit 0,400", self.h.dr_sum.text())
        self.h.t_dr.selectRow(0)                                                # neueste Serie: 0,52 s
        self.assertIn("0,520 s  Zone A", self.h.dr_detail.text())
        self.assertIn("Zeit überschritten", self.h.dr_detail.text())
        self.assertIn("nicht kalibriert", self.h.dr_detail.text())

    def test_delete_asks_first(self):
        self.h.t_dr.selectRow(0)
        with mock.patch.object(desktop, "confirm_delete", return_value=False) as ask:
            self.h.del_drill()
        ask.assert_called_once()
        self.assertEqual(len(storage.drill_list()), 2)
        with mock.patch.object(desktop, "confirm_delete", return_value=True):
            self.h.del_drill()
        self.assertEqual(len(storage.drill_list()), 1)
        self.assertEqual(self.h.t_dr.rowCount(), 1)

    def test_empty_history(self):
        for s in storage.drill_list():
            storage.drill_delete(s["id"])
        self.h.reload()
        self.assertEqual(self.h.t_dr.rowCount(), 0)
        self.assertIn("Noch keine", self.h.dr_sum.text())


if __name__ == "__main__":
    unittest.main()
