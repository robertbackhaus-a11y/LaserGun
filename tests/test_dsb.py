# Copyright (C) 2026 Robert Backhaus
# SPDX-License-Identifier: GPL-3.0-or-later
"""Wettkampf DSB 2.53: virtuelle Wertung (Visierbild), Serienwertung mit Abzügen, vollständiger Ablauf über die API mit
automatischem Serien-, Phasen- und Scheibenwechsel, Speicherung und Abbruch. Ton, Kamera und Zeiten simuliert."""
import time
import unittest
from unittest import mock

import app
import dsb
from tests.apicase import ApiCase
from tests.support import px_of_mm, scale_corners

CORNERS = scale_corners(k=2.0)


def laser_at(tid, lx, ly):
    """Normierte Bildkoordinate eines Laserpunkts (Scheiben-mm auf 25 m, y hoch) auf Scheibe tid."""
    cx, cy = dsb.TARGETS[tid]["center"]
    return px_of_mm(cx + lx * dsb.K, cy - ly * dsb.K)


def aim(tid, dx=0.0, dy=0.0):
    """Laserpunkt so, dass der virtuelle Treffer bei (dx, dy) liegt (Haltepunkt am unteren Spiegelrand)."""
    return laser_at(tid, dx, dy - dsb.TARGETS[tid]["mirror"])


class Scoring(unittest.TestCase):
    def setUp(self):
        self.geo = dsb.Geometry(CORNERS, 1280, 720)

    def test_six_oclock_hold_gives_ten(self):
        for tid in ("prec", "duel"):
            s = self.geo.shot(*aim(tid), tid, "6uhr")
            self.assertEqual(s["ring"], 10, tid)
            self.assertAlmostEqual(s["vx"], 0, delta=0.5)
            self.assertAlmostEqual(s["vy"], 0, delta=0.5)
            self.assertAlmostEqual(s["ly"], -dsb.TARGETS[tid]["mirror"], delta=0.5)   # Laserpunkt bleibt, wo er war

    def test_laser_in_centre_is_not_a_ten(self):
        self.assertEqual(self.geo.shot(*laser_at("prec", 0, 0), "prec", "6uhr")["ring"], 7)    # 100 mm hoch, Rand berührt die 7
        self.assertEqual(self.geo.shot(*laser_at("duel", 0, 0), "duel", "6uhr")["ring"], 5)

    def test_ring_edges_with_caliber(self):
        half = dsb.CALIBER_MM / 2
        self.assertEqual(dsb.ring("prec", 0, 25 + half), 10)          # Schusslochrand berührt die Zehn
        self.assertEqual(dsb.ring("prec", 0, 25 + half + 0.1), 9)
        self.assertEqual(dsb.ring("prec", 0, 250 + half + 0.1), 0)
        self.assertEqual(dsb.ring("duel", 0, 50 + half), 10)          # breiterer Zehner der Duellscheibe
        self.assertEqual(dsb.ring("duel", 0, 90 + half), 9)
        self.assertEqual(dsb.ring("duel", 0, 250 + half + 0.1), 0)

    def test_unknown_sight(self):
        with self.assertRaises(ValueError):
            dsb.virtual("prec", "zentrum", 0, 0)


def shots(*rings, status="ok"):
    return [{"ring": r, "status": status} for r in rings]


class SeriesRules(unittest.TestCase):
    def test_normal(self):
        r = dsb.series_eval(shots(10, 9, 9, 8, 7))
        self.assertEqual((r["total"], r["penalty"], r["missing"]), (43, 0, 0))

    def test_too_many_shots(self):
        r = dsb.series_eval(shots(10, 9, 9, 8, 7, 10))               # höchste streichen, 2 Ringe Abzug
        self.assertEqual(r["rings"], [7, 8, 9, 9, 10])
        self.assertEqual((r["extra"], r["penalty"], r["total"]), (1, 2, 41))

    def test_early_and_missing(self):
        r = dsb.series_eval(shots(10, 10, 10) + shots(9, status="early"))
        self.assertEqual((r["sum"], r["early"], r["penalty"], r["total"], r["missing"]), (30, 1, 2, 28, 2))

    def test_probe_without_penalty(self):
        r = dsb.series_eval(shots(10, 10, 10, 10, 10, 10) + shots(9, status="early"), scored=False)
        self.assertEqual((r["penalty"], r["total"]), (0, 50))


FAST = {"load": 0.02, "attn": 0.01, "count": 1, "tick": 0.01, "grace": 0.05}


class FakeSignals:
    def __init__(self):
        self.log, self.stops = [], 0
        self.start_beeper = mock.Mock(mode="Test")

    def start(self):
        self.log.append("start")
        return time.monotonic()

    def cmd(self, name):
        self.log.append(name)

    def stop(self):
        self.stops += 1


class CompetitionBase(ApiCase):
    def setUp(self):
        super().setUp()
        self.sig = FakeSignals()
        prog = [dict(b, time=0.15) for b in dsb.PROGRAM]
        orig = app._ds_prepare

        def fast(b):
            cfg, geo, chk, geom = orig(b)
            cfg.update(FAST, program=[x for x in prog if cfg["probe"] or x["phase"] != "probe"])
            return cfg, geo, chk, geom
        for p in (mock.patch.object(app, "dsb_signals", lambda: self.sig), mock.patch.object(app, "_ds_prepare", fast),
                  mock.patch.object(app.cam, "size", (1280, 720))):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        if app.ds:
            self.post("/api/dsb/stop")
        super().tearDown()

    def wait(self, cond, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.002)
        return False

    def live(self, phase, serie):
        return self.wait(lambda: app.ds and app.ds["engine"].public()["block"] == phase
                         and app.ds["engine"].public()["serie"] == serie and app.ds["engine"].phase == "live")

    def fire(self, pos, n=1):
        for _ in range(n):
            with mock.patch.object(app.cam, "hit_time", time.monotonic()):
                app.on_hit(pos[0], pos[1], 150)



class Competition(CompetitionBase):
    def test_full_match_automatic(self):
        code, r = self.jpost("/api/dsb/start", {"corners": CORNERS})
        self.assertEqual(code, 200, r)
        self.assertTrue(self.live("probe", 1))
        self.fire(aim("prec"), 5)                                     # Probe: zählt nicht zur Wertung
        for nr in range(1, 5):
            self.assertTrue(self.live("prec", nr))
            self.fire(aim("prec"), 5)
        for nr in range(1, 5):
            self.assertTrue(self.live("duel", nr))
            st = self.state()["dsb"]
            self.assertEqual(st["state"]["target"], "duel")           # Scheibenwechsel automatisch
            if nr == 1:
                self.assertEqual(st["stats"]["prec"], 200)            # Zwischenergebnis nach der Präzision
            self.fire(aim("duel"), 5)
        self.assertTrue(self.wait(lambda: app.ds is None))
        res = self.state()["dsb_result"]
        self.assertTrue(res["complete"])
        st = res["stats"]
        self.assertEqual((st["probe"], st["prec"], st["duel"], st["total"], st["max"], st["n"]), (50, 200, 200, 400, 400, 40))
        self.assertEqual(len(st["series"]), 9)
        self.assertEqual(self.sig.log.count("start"), 9)
        self.assertEqual(self.sig.log.count("laden"), 9)
        self.assertEqual(self.sig.log.count("stop"), 9)
        rows = self.jget("/api/dsb/series")[1]
        self.assertEqual((rows[0]["total"], rows[0]["prec"], rows[0]["duel"], rows[0]["probe"], rows[0]["complete"]),
                         (400, 200, 200, 50, 1))
        one = self.jget(f"/api/dsb/series/{rows[0]['id']}")[1]
        self.assertEqual(len(one["shots"]), 45)
        s = one["shots"][0]
        self.assertAlmostEqual(s["nx"], aim("prec")[0], places=4)     # Erfassung unverändert gespeichert
        self.assertAlmostEqual(s["ly"], -100, delta=0.5)
        self.assertAlmostEqual(s["vy"], 0, delta=0.5)
        self.assertEqual((s["ring"], s["sight"], s["target"]), (10, "6uhr", "prec"))

    def test_early_shot_and_abort(self):
        code, r = self.jpost("/api/dsb/start", {"corners": CORNERS, "probe": False})
        self.assertEqual(code, 200, r)
        self.assertTrue(self.wait(lambda: app.ds and app.ds["engine"].phase == "laden"))
        self.fire(aim("prec"))                                        # nach LADEN, vor START
        self.assertTrue(self.live("prec", 1))
        self.fire(aim("prec"), 2)
        self.assertEqual(self.state()["dsb"]["current"]["total"], 18)
        self.assertEqual(self.jpost("/api/dsb/stop")[0], 200)
        res = self.state()["dsb_result"]
        self.assertFalse(res["complete"])
        self.assertIsNone(app.ds)
        rows = self.jget("/api/dsb/series")[1]
        self.assertEqual(rows[0]["complete"], 0)
        self.assertEqual(self.jpost("/api/sim/stop")[0], 400)         # nichts blockiert: anderes Programm startbar
        self.assertGreater(self.sig.stops, 0)

    def test_busy_and_calibration(self):
        self.assertEqual(self.jpost("/api/dsb/start", {"corners": []})[0], 400)
        self.assertEqual(self.jpost("/api/dsb/start", {"corners": CORNERS, "sight": "x"})[0], 400)
        self.assertEqual(self.jpost("/api/dsb/start", {"corners": CORNERS})[0], 200)
        self.assertEqual(self.jpost("/api/sim/start", {"corners": CORNERS})[0], 409)

    def test_pdf(self):
        for tid in ("prec", "duel"):
            r = self.c.get(f"/dsb/pdf?target={tid}")
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.data.startswith(b"%PDF"))
        self.assertEqual(self.c.get("/dsb/pdf?target=x").status_code, 400)



try:
    import os
    _cwd = os.getcwd()
    from PySide6.QtWidgets import QApplication
    import desktop
    from tests.test_ui_flows import StubWeb
    HAVE_QT = True
    os.chdir(_cwd)
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class QtCompetition(CompetitionBase):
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

    def test_ui_flow(self):
        w = self.w
        w.prog.setCurrentIndex(w.prog.findData("dsb"))
        w.prog_changed()
        self.assertEqual(w.mode, "dsbsetup")
        w.dsb.probe.setChecked(False)
        for x, y in CORNERS:
            w.on_click(x, y)
        self.assertTrue(w.dsb.bstart.isEnabled(), w.dsb.err.text())
        w.dsb.start()
        self.assertEqual(w.mode, "dsbrun")
        for ph, tid in (("prec", "prec"), ("duel", "duel")):
            for nr in range(1, 5):
                self.assertTrue(self.live(ph, nr))
                self.fire(aim(tid), 5)
                w.poll()
                self.assertIn(dsb.TARGETS[tid]["title"], w.dsb.k_target.text())
        end = time.monotonic() + 10
        while w.mode != "dsbresult" and time.monotonic() < end:
            w.poll()
            time.sleep(0.01)
        self.assertEqual(w.mode, "dsbresult")
        self.assertEqual(w.dsb.r_tot.text(), "400 / 400")
        h = desktop.History(w)
        self.addCleanup(h.close)
        self.assertEqual(h.load_msg.text(), "")


if __name__ == "__main__":
    unittest.main()
