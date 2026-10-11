# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reaktionstraining über die API: Validierung, Sicherheit, Ablauf, Speicherung und Verlauf (Audio und Kamera simuliert)."""
import sqlite3
import threading
import time
import unittest
from unittest import mock

import app
import camera
import drill
import storage
from tests.apicase import REMOTE, ApiCase
from tests.support import scale_corners
from tests.test_drill import A_ZONE, C_ZONE, D_ZONE, FakeBeeper

ZONES = [A_ZONE, C_ZONE, D_ZONE]
EVIL = {"Origin": "http://evil.example"}


class FastDrill(drill.Drill):
    """Wie drill.Drill, aber mit kurzen Wartezeiten (die API begrenzt Pause und Signalverzögerung nach unten)."""

    LEAD = 0.0

    def __init__(self, cfg, *a, **kw):
        cfg.update(dmin=0.02, dmax=0.04, pause=0.02, lead=self.LEAD, timeout=min(cfg["timeout"], 0.5))
        super().__init__(cfg, *a, **kw)


class DrillCase(ApiCase):
    def setUp(self):
        super().setUp()
        self.beeper = FakeBeeper()
        for p in (mock.patch.object(app, "beeper", lambda: self.beeper), mock.patch.object(app.drillmod, "Drill", FastDrill)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._stop)

    def _stop(self):
        if app.dr:
            self.post("/api/drill/stop")

    def start(self, **kw):
        body = {"zones": ZONES, "n": 2}
        body.update(kw)
        return self.jpost("/api/drill/start", body)

    def wait(self, cond, timeout=4.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.005)
        return False

    def shoot(self, pos, after=0.1):
        """Treffer wie aus der Kamera: Bildzeit = Startsignal + after."""
        self.assertTrue(self.wait(lambda: app.dr and app.dr["engine"].phase == "live"), "kein Startsignal")
        t0 = app.dr["engine"]._t_beep
        with mock.patch.object(app.cam, "hit_time", t0 + after):
            app.on_hit(pos[0], pos[1], 150)


class Validation(DrillCase):
    def bad(self, body, fragment=""):
        code, r = self.jpost("/api/drill/start", body)
        self.assertEqual(code, 400, body)
        self.assertIn(fragment, r["error"], body)
        self.assertIsNone(app.dr)
        return r

    def test_needs_zones(self):
        self.bad({}, "Trefferzonen")
        self.bad({"zones": []}, "Trefferzonen")
        self.bad({"zones": [{"cls": "A", "points": [[0.1, 0.1], [0.2, 0.2]]}]}, "Trefferzonen")      # < 3 Punkte zählt nicht

    def test_zone_fields(self):
        self.bad({"zones": "x"}, "Liste")
        self.bad({"zones": [1]}, "Objekt")
        self.bad({"zones": [{"cls": "B", "points": A_ZONE["points"]}]}, "A, C oder D")
        self.bad({"zones": [{"cls": "A", "points": "x"}]}, "points")
        self.bad({"zones": [{"cls": "A", "points": [[0.1, 0.1], [0.2, 2.0], [0.3, 0.3]]}]}, "zwischen 0 und 1")
        self.bad({"zones": [{"cls": "A", "points": [[0.1, 0.1], [0.2, 0.2], [0.3, 0.3]]}]}, "Linie")
        self.bad({"zones": [A_ZONE] * (app.MAX_DRILL_ZONES + 1)}, "höchstens")

    def test_numbers_are_checked_not_clamped(self):
        for field, value, frag in (("n", 0, "n"), ("n", 101, "n"), ("n", 1.5, "ganze Zahl"), ("n", "x", "n"), ("n", True, "n"),
                                   ("dmin", 0.1, "dmin"), ("dmax", 31, "dmax"), ("timeout", 0.5, "timeout"),
                                   ("pause", 99, "pause"), ("distance", 0, "distance"), ("distance", "x", "distance"),
                                   ("comp_ms", 501, "comp_ms"), ("comp_ms", 1.5, "ganze Zahl"), ("dmin", float("inf"), None)):
            if frag is None:
                continue
            self.bad({"zones": ZONES, field: value}, frag)

    def test_penalties(self):
        self.bad({"zones": ZONES, "pen": {"B": 1}}, "unbekannte Zone")
        self.bad({"zones": ZONES, "pen": {"A": -1}}, "pen.A")
        self.bad({"zones": ZONES, "pen": {"D": 31}}, "pen.D")
        self.bad({"zones": ZONES, "pen": "viel"}, "Objekt")
        self.bad({"zones": ZONES, "pen": {"C": "x"}}, "pen.C")

    def test_nothing_is_started_or_saved_after_a_rejection(self):
        self.bad({"zones": ZONES, "n": 0}, "n")
        self.assertEqual(storage.drill_list(), [])
        self.assertEqual(app.settings["drill_zones"], [])
        self.assertEqual(self.beeper.beeps, 0)

    def test_swapped_signal_limits_are_put_in_order(self):
        code, r = self.start(dmin=4, dmax=2)
        self.assertEqual(code, 200)
        self.assertEqual((app.dr["cfg"]["dmin"], app.dr["cfg"]["dmax"]), (0.02, 0.04))      # FastDrill überschreibt, s. o.
        self.post("/api/drill/stop")


class Security(DrillCase):
    ROUTES = ("/api/drill/start", "/api/drill/stop", "/api/drill/beep", "/api/drill/result/clear")

    def test_content_type_and_json(self):
        r = self.c.post("/api/drill/start", data="{}", content_type="text/plain")
        self.assertEqual(r.status_code, 415)
        for body in ("[]", "{", "null", "42"):
            self.assertEqual(self.c.post("/api/drill/start", data=body, content_type="application/json").status_code, 400, body)
        self.assertEqual(self.c.post("/api/drill/start", data='{"n": NaN}', content_type="application/json").status_code, 400)

    def test_foreign_origin_is_rejected_everywhere(self):
        for path in self.ROUTES:
            r = self.c.post(path, json={}, headers=EVIL)
            self.assertEqual(r.status_code, 403, path)
        self.assertEqual(self.c.delete("/api/drill/series/1", headers=EVIL).status_code, 403)
        self.assertIsNone(app.dr)
        self.assertEqual(self.beeper.beeps, 0)

    def test_viewers_may_look_but_not_operate(self):
        app.settings["net_enabled"] = True
        for path in self.ROUTES:
            self.assertEqual(self.c.post(path, json={}, environ_overrides=REMOTE).status_code, 403, path)
        self.assertEqual(self.c.delete("/api/drill/series/1", environ_overrides=REMOTE).status_code, 403)
        self.assertEqual(self.c.get("/api/drill/series", environ_overrides=REMOTE).status_code, 200)
        self.assertEqual(self.c.get("/api/drill/series/1", environ_overrides=REMOTE).status_code, 404)

    def test_disabled_network_blocks_remote_access(self):
        self.assertEqual(self.c.get("/api/drill/series", environ_overrides=REMOTE).status_code, 403)

    def test_unknown_ids(self):
        self.assertEqual(self.c.get("/api/drill/series/999").status_code, 404)
        self.assertEqual(self.c.delete("/api/drill/series/999").status_code, 200)       # wie bei Sim und Fangschuss
        self.assertEqual(self.c.get("/api/drill/series/abc").status_code, 404)


class Run(DrillCase):
    def test_full_run_is_saved_and_shown(self):
        code, r = self.start(n=2)
        self.assertEqual(code, 200)
        self.assertTrue(r["ok"])
        st = self.state()
        self.assertEqual(st["drill"]["state"]["n"], 2)
        self.assertEqual(st["drill"]["cfg"]["audio"], "Test")
        self.shoot((0.5, 0.5), 0.2)
        self.assertTrue(self.wait(lambda: app.dr and len(app.dr["shots"]) == 1))
        self.shoot((0.35, 0.5), 0.3)
        self.assertTrue(self.wait(lambda: app.dr is None))
        st = self.state()
        self.assertIsNone(st["drill"])
        res = st["drill_result"]
        self.assertTrue(res["complete"])
        self.assertEqual([s["zone"] for s in res["shots"]], ["A", "C"])
        self.assertEqual(res["stats"]["count"], {"A": 1, "C": 1, "D": 0, "miss": 0})
        self.assertAlmostEqual(res["stats"]["mean_rt"], 0.25, places=2)
        self.assertAlmostEqual(res["shots"][1]["total"], 0.8, places=2)                 # 0,3 s + 0,5 s Strafe C
        # gespeichert und im Verlauf
        series = self.jget("/api/drill/series")[1]
        self.assertEqual(len(series), 1)
        self.assertEqual((series[0]["n_shots"], series[0]["n_a"], series[0]["n_c"], series[0]["complete"]), (2, 1, 1, 1))
        full = self.jget(f"/api/drill/series/{series[0]['id']}")[1]
        self.assertEqual(len(full["shots"]), 2)
        self.assertEqual(full["cfg"]["pen"]["C"], 0.5)
        self.assertAlmostEqual(full["shots"][0]["rt"], 0.2, places=2)
        # Zonen und Einstellungen sind gemerkt
        self.assertEqual(len(app.settings["drill_zones"]), 3)
        self.assertEqual(self.jpost("/api/drill/result/clear")[0], 200)
        self.assertIsNone(self.state()["drill_result"])

    def test_false_start_through_the_camera_callback(self):
        self.start(n=1, **{})
        self.assertTrue(self.wait(lambda: app.dr and app.dr["engine"].phase in ("wait", "live")))
        app.on_hit(0.5, 0.5, 100)                                       # Schuss im Warten, Bild nach dem Start des Trainings
        self.assertTrue(self.wait(lambda: app.dr and any(s["early"] for s in app.dr["shots"])))
        self.shoot((0.5, 0.5), 0.1)
        self.assertTrue(self.wait(lambda: app.dr is None))
        res = self.state()["drill_result"]
        self.assertEqual(res["stats"]["early"], 1)
        self.assertEqual(res["stats"]["n"], 1)

    def test_reflection_outside_the_target_area_stays_a_test_hit(self):
        small = [A_ZONE]
        with mock.patch.object(FastDrill, "LEAD", 0.3):
            self.assertEqual(self.jpost("/api/drill/start", {"zones": small, "n": 1})[0], 200)
            self.assertTrue(self.wait(lambda: app.dr and app.dr["engine"].phase in ("wait", "live")))
            app.on_hit(0.99, 0.5, 100)                               # Spiegelung am Rand
            self.assertEqual(len(app.test_hits), 1)                  # nur angezeigt
            self.assertEqual(app.dr["shots"], [])
            self.shoot((0.5, 0.5), 0.1)
            self.assertTrue(self.wait(lambda: app.dr is None))
        res = self.state()["drill_result"]
        self.assertEqual((res["stats"]["early"], res["stats"]["n"], res["complete"]), (0, 1, True))

    def test_hit_time_comes_from_the_camera_and_is_cleared_afterwards(self):
        seen = []
        app.cam.on_hit = lambda x, y, p: seen.append(app.cam.hit_time)
        self.addCleanup(setattr, app.cam, "on_hit", app.on_hit)
        self.addCleanup(setattr, app.cam, "last_peak", app.cam.last_peak)       # _report setzt last_peak
        app.cam._report((10.0, 10.0, 99), 100, 100, 12.5)
        self.assertEqual(seen, [12.5])
        self.assertIsNone(app.cam.hit_time)
        app.cam._report((10.0, 10.0, 99), 100, 100)
        self.assertEqual(seen[-1], None)

    def test_hit_gets_a_monotonic_time_without_a_camera_value(self):
        app.on_hit(0.2, 0.2, 90)
        self.assertEqual(len(app.test_hits), 1)
        self.assertIn("t", app.test_hits[0])
        self.assertLessEqual(app.test_hits[0]["t"], time.monotonic())

    def test_stop_saves_what_exists_and_discards_an_empty_run(self):
        self.start(n=5)
        self.assertEqual(self.jpost("/api/drill/stop")[0], 200)
        self.assertIsNone(app.dr)
        self.assertEqual(storage.drill_list(), [])                      # keine Schüsse → nichts gespeichert
        self.assertIsNone(self.state()["drill_result"])
        self.start(n=5)
        self.shoot((0.5, 0.5), 0.1)
        self.assertTrue(self.wait(lambda: app.dr and len(app.dr["shots"]) == 1))
        self.jpost("/api/drill/stop")
        res = self.state()["drill_result"]
        self.assertFalse(res["complete"])
        self.assertEqual(len(storage.drill_list()), 1)
        self.assertEqual(storage.drill_list()[0]["complete"], 0)
        self.assertGreaterEqual(self.beeper.stops, 1)

    def test_stop_without_a_run(self):
        code, r = self.jpost("/api/drill/stop")
        self.assertEqual(code, 400)

    def test_programs_exclude_each_other(self):
        self.start(n=3)
        corners = scale_corners()
        for path, body in (("/api/session/start", {"targets": [{"kind": "zone", "points": [[0.2, 0.2], [0.8, 0.2], [0.5, 0.8]]}]}),
                           ("/api/sim/start", {"corners": corners, "real": 5, "sim": 25, "stage": 0, "n": 5}),
                           ("/api/game/start", {"corners": corners, "ex": "sau_front", "real": 3, "sim": 10, "n": 5}),
                           ("/api/drill/start", {"zones": ZONES})):
            code, r = self.jpost(path, body)
            self.assertEqual(code, 409, path)
        self.assertEqual(self.jpost("/api/camera", {"index": 0, "width": 640, "height": 480})[0], 409)
        self.assertIsNotNone(app.dr)
        self.post("/api/drill/stop")

    def test_other_programs_block_the_drill(self):
        self.assertEqual(self.jpost("/api/sim/start", {"corners": scale_corners(), "real": 5, "sim": 25, "stage": 0, "n": 5})[0], 200)
        self.assertEqual(self.start()[0], 409)
        self.post("/api/sim/stop")

    def test_running_series_cannot_be_deleted(self):
        code, r = self.start(n=3)
        self.assertEqual(self.c.delete(f"/api/drill/series/{r['id']}").status_code, 409)
        self.post("/api/drill/stop")

    def test_delete_removes_series_and_shots(self):
        self.start(n=1)
        self.shoot((0.5, 0.5), 0.1)
        self.assertTrue(self.wait(lambda: app.dr is None))
        sid = storage.drill_list()[0]["id"]
        self.assertEqual(self.c.delete(f"/api/drill/series/{sid}").status_code, 200)
        self.assertEqual(storage.drill_list(), [])
        con = sqlite3.connect(storage.DB)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM drill_shots").fetchone()[0], 0)
        con.close()

    def test_hits_outside_a_round_are_test_hits(self):
        with mock.patch.object(FastDrill, "LEAD", 0.6):
            self.start(n=2)
            self.assertEqual(app.dr["engine"].phase, "pause")              # Anfangspause: noch keine Runde
            app.on_hit(0.5, 0.5, 100)
            self.assertEqual(len(app.test_hits), 1)                        # wie ohne Training: nur anzeigen
            self.assertEqual(app.dr["shots"], [])
            self.post("/api/drill/stop")


class Beep(DrillCase):
    def test_test_tone(self):
        code, r = self.jpost("/api/drill/beep")
        self.assertEqual(code, 200)
        self.assertEqual((r["audio"], r["latency_ms"]), ("Test", 0.0))
        self.assertIn("uncertainty_ms", r)
        self.assertEqual(self.beeper.beeps, 1)

    def test_no_sound_is_reported(self):
        self.beeper.fail = True
        code, r = self.jpost("/api/drill/beep")
        self.assertEqual(code, 503)
        self.assertIn("Kein Ton", r["error"])

    def test_missing_audio_device_blocks_the_start(self):
        with mock.patch.object(app, "beeper", side_effect=OSError("kein Gerät")), self.assertLogs("lasergun.app", "ERROR"):
            code, r = self.start()
            self.assertEqual(code, 503)
            self.assertIn("Audio nicht verfügbar", r["error"])
            self.assertEqual(self.jpost("/api/drill/beep")[0], 503)
        self.assertIsNone(app.dr)
        self.assertEqual(storage.drill_list(), [])

    def test_no_tone_during_a_run(self):
        self.start(n=3)
        self.assertEqual(self.jpost("/api/drill/beep")[0], 409)
        self.post("/api/drill/stop")

    def test_audio_failure_during_a_run_ends_it_with_an_error(self):
        self.beeper.fail = True
        with self.assertLogs("lasergun.drill", "ERROR"):
            self.assertEqual(self.start(n=2)[0], 200)
            self.assertTrue(self.wait(lambda: app.dr is None))
        res = self.state()["drill_result"]
        self.assertIsNotNone(res)
        self.assertIn("Startsignal", res["error"])
        self.assertFalse(res["complete"])
        self.assertEqual(storage.drill_list(), [])                      # nichts gemessen, nichts gespeichert


class SettingsSanity(ApiCase):
    def test_defaults_and_old_settings_file(self):
        self.assertEqual(app.DEFAULTS["drill_zones"], [])
        app.SETTINGS_FILE.write_text('{"threshold": 50}', encoding="utf-8")
        s = app.load_settings()
        self.assertEqual((s["drill_n"], s["drill_dmin"], s["drill_dmax"], s["drill_pen"]), (10, 2.0, 5.0, None))

    def test_invalid_values_are_replaced_with_a_warning(self):
        app.settings.update(drill_n=0, drill_dmin="x", drill_dmax=float("nan"), drill_timeout=99, drill_pause=True,
                            drill_comp_ms=9999, drill_distance=None, drill_pen={"A": -1}, drill_zones=[{"cls": "X"}])
        with self.assertLogs("lasergun.app", "WARNING"):
            app._sanitize_drill_settings()
        for k in ("drill_n", "drill_dmin", "drill_dmax", "drill_timeout", "drill_pause", "drill_comp_ms", "drill_distance",
                  "drill_pen", "drill_zones"):
            self.assertEqual(app.settings[k], app.DEFAULTS[k], k)

    def test_valid_values_are_kept_silently(self):
        app.settings.update(drill_n=5, drill_dmin=1.5, drill_dmax=6, drill_pen={"A": 0, "miss": 3}, drill_zones=[A_ZONE])
        app._sanitize_drill_settings()
        self.assertEqual((app.settings["drill_n"], app.settings["drill_dmin"], app.settings["drill_dmax"]), (5, 1.5, 6.0))
        self.assertEqual(app.settings["drill_pen"], {"A": 0, "miss": 3})
        self.assertEqual(app.settings["drill_zones"], [A_ZONE])


class Database(unittest.TestCase):
    def setUp(self):
        from tests.support import tmp_dir
        self.dir = tmp_dir()
        self._old, storage.DB = storage.DB, self.dir / "t.db"
        self.addCleanup(self._restore)

    def _restore(self):
        import shutil
        storage.DB = self._old
        shutil.rmtree(self.dir, ignore_errors=True)

    SHOT = {"idx": 1, "ts": 5.0, "delay": 2.5, "rt": 0.4, "zone": "A", "penalty": 0.0, "total": 0.4, "x": 0.5, "y": 0.5, "early": False}

    def test_save_and_reload(self):
        storage.init()
        sid = storage.drill_create(1.0, {"distance": 3, "n": 2, "zones": [], "pen": {}})
        storage.drill_add_shot(sid, self.SHOT)
        storage.drill_add_shot(sid, dict(self.SHOT, idx=2, rt=None, zone=None, penalty=2.5, total=3.0, x=None, y=None))
        storage.drill_add_shot(sid, dict(self.SHOT, early=True, rt=None, penalty=None, total=None))
        st = drill.stats([dict(self.SHOT), dict(self.SHOT, rt=None, zone=None, total=3.0), dict(self.SHOT, early=True)])
        storage.drill_finish(sid, 9.0, st, True)
        row = storage.drill_list()[0]
        self.assertEqual((row["n_shots"], row["n_a"], row["n_miss"], row["n_early"], row["complete"]), (2, 1, 1, 1, 1))
        full = storage.drill_get(sid)
        self.assertEqual([s["rt"] for s in full["shots"]], [0.4, None, None])
        self.assertEqual([s["early"] for s in full["shots"]], [0, 0, 1])
        self.assertEqual(full["cfg"]["distance"], 3)
        self.assertEqual(storage.drill_list(complete_only=True)[0]["id"], sid)
        storage.drill_delete(sid)
        self.assertEqual((storage.drill_list(), storage.drill_get(sid)), ([], None))

    def test_existing_database_keeps_its_data_and_gets_the_new_tables(self):
        con = sqlite3.connect(storage.DB)
        con.executescript("""
            CREATE TABLE sessions(id INTEGER PRIMARY KEY AUTOINCREMENT, started REAL NOT NULL, ended REAL, note TEXT,
                                  targets TEXT, frame_w INTEGER, frame_h INTEGER);
            CREATE TABLE hits(id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER NOT NULL, ts REAL, x REAL, y REAL,
                              target INTEGER, score REAL, peak INTEGER);
            INSERT INTO sessions(started, ended, note, targets, frame_w, frame_h) VALUES (1.0, 2.0, 'alt', '[]', 1280, 720);
            INSERT INTO hits(session_id, ts, x, y, target, score, peak) VALUES (1, 1.5, 0.5, 0.5, 0, 10, 99);
        """)
        con.commit()
        con.close()
        storage.init()                                              # additive Ergänzung beim Start, keine Migration nötig
        storage.init()
        self.assertEqual(storage.get_session(1)["note"], "alt")
        self.assertEqual(len(storage.get_session(1)["hits"]), 1)
        self.assertEqual(storage.drill_list(), [])
        sid = storage.drill_create(3.0, {"distance": 5, "n": 1})
        self.assertEqual(storage.drill_get(sid)["distance"], 5)

    def test_crash_recovery_closes_open_series(self):
        storage.init()
        with_shots = storage.drill_create(1.0, {"distance": 3, "n": 5})
        storage.drill_add_shot(with_shots, self.SHOT)
        storage.drill_add_shot(with_shots, dict(self.SHOT, ts=6.0, early=True))
        empty = storage.drill_create(2.0, {"distance": 3, "n": 5})
        storage.init()                                              # nächster Start nach einem Absturz
        rows = {r["id"]: r for r in storage.drill_list()}
        self.assertNotIn(empty, rows)
        self.assertEqual((rows[with_shots]["complete"], rows[with_shots]["n_shots"], rows[with_shots]["n_early"]), (0, 1, 1))
        self.assertEqual(rows[with_shots]["ended"], 6.0)


if __name__ == "__main__":
    unittest.main()
