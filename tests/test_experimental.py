# Copyright (C) 2026 Robert Backhaus
# SPDX-License-Identifier: GPL-3.0-or-later
"""Erkennungsart ``experimental`` (daylight.py) im Vergleich mit ``classic`` und ``robust``.

ACHTUNG: Alle Szenen hier sind SYNTHETISCH (tests/scenes.py). Sie zeigen, dass die Erkennungsarten in diesem vereinfachten Modell das
tun, was sie sollen – sie sind kein Nachweis für echte Webcams (Rauschen, Kompression, Pulsdauer, Sensor- und Belichtungsverhalten
echter Kameras fehlen). Den Beleg liefern Aufnahmen echter Webcams, ausgewertet mit framelab.py."""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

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
import camera
import daylight
import framelab
from tests import scenes
from tests.apicase import ApiCase

GOLDEN = json.loads((Path(__file__).parent / "golden_detectors_2.4.0.json").read_text(encoding="utf-8"))
BG = scenes.BACKGROUNDS
CACHE = {}


def build(name, size, bg):
    key = (name, size, bg)
    if key not in CACHE:
        CACHE[key] = scenes.SCENES[name](size, BG[bg])
    return CACHE[key]


def measure(name, size, bg, mode):
    sc = build(name, size, bg)
    r = framelab.run_detector(sc.frames, sc.times(), mode)
    m = framelab.score(r["hits"], sc.truth, len(sc.frames), len(sc.frames) / scenes.FPS, size=size)
    m["ms"] = float(np.mean(r["ms"]))
    return m, r["hits"]


class ClassicAndRobustAreUnchanged(unittest.TestCase):
    """Bestehende Erkennungsarten liefern auf denselben Bildfolgen exakt die Ergebnisse von 2.4.0 (eingefroren in
    golden_detectors_2.4.0.json, erzeugt mit dem camera.py aus 2.4.0)."""

    def test_same_hits_as_in_2_4_0(self):
        checked = 0
        for key, want in GOLDEN.items():
            size_s, name, bg, mode = key.split("|")
            size = tuple(int(v) for v in size_s.split("x"))
            if size != (640, 480) or bg == "sehr helle Scheibe":
                continue                                                  # Auswahl wegen der Rechenzeit; die Datei enthält alle
            sc = build(name, size, bg)
            r = framelab.run_detector(sc.frames, sc.times(), mode)
            got = [[h["frame"], round(h["x"], 4), round(h["y"], 4), h["peak"]] for h in r["hits"]]
            self.assertEqual(got, want, key)
            checked += 1
        self.assertGreater(checked, 40)

    def test_robust_stays_the_default(self):
        self.assertEqual(app.DEFAULTS["detector"], "robust")
        self.assertEqual(camera.Detector().mode, "robust")
        self.assertEqual(camera.Camera().detector.mode, "robust")
        self.assertEqual(camera.DETECTORS, ("robust", "classic", "experimental"))
        self.assertEqual(camera.Detector("kaputt").mode, "robust")


class SyntheticComparison(unittest.TestCase):
    """SYNTHETISCH: erwartete Ergebnisse der Erkennungsarten auf den Szenen (640×480)."""
    SIZE = (640, 480)

    def test_red_dot_on_every_background(self):
        for bg in BG:
            for mode in ("classic", "robust", "experimental"):
                m, _ = measure("roter Punkt", self.SIZE, bg, mode)
                self.assertEqual((m["tp"], m["fp"]), (3, 0), (bg, mode))
                self.assertLess(m["pos_err_px"], 1.0, (bg, mode))

    def test_white_dot_experimental_finds_what_robust_cannot_on_white_paper(self):
        for bg in BG:
            m, _ = measure("weißer Punkt", self.SIZE, bg, "experimental")
            self.assertEqual((m["tp"], m["fp"]), (3, 0), bg)
            self.assertLess(m["pos_err_px"], 1.0, bg)
        for mode, want in (("classic", 0), ("robust", 0)):
            m, _ = measure("weißer Punkt", self.SIZE, "weiße Scheibe", mode)
            self.assertEqual(m["tp"], want, mode)                           # dokumentiert die Ausgangslage (synthetisch)
        self.assertEqual(measure("weißer Punkt", self.SIZE, "Wand", "robust")[0]["tp"], 3)

    def test_white_core_with_red_halo(self):
        for bg in BG:
            m, _ = measure("Punkt mit weißem Kern", self.SIZE, bg, "experimental")
            self.assertEqual((m["tp"], m["fp"]), (3, 0), bg)

    def test_motion_and_light_changes_do_not_trigger(self):
        for bg in BG:
            for name in ("Bewegung", "Licht an + Spiegelung", "Ruhe"):
                m, _ = measure(name, self.SIZE, bg, "experimental")
                self.assertEqual(m["fp"], 0, (name, bg))

    def test_a_laser_dot_during_motion_is_still_found(self):
        for bg in BG:
            m, hits = measure("Bewegung + Punkt", self.SIZE, bg, "experimental")
            self.assertEqual((m["tp"], m["fp"]), (1, 0), bg)

    def test_slow_auto_exposure_is_compensated(self):
        for bg in ("dunkel", "Wand", "weiße Scheibe"):
            m, _ = measure("Autobelichtung + weißer Punkt", self.SIZE, bg, "experimental")
            self.assertEqual((m["tp"], m["fp"]), (3, 0), bg)
        m, _ = measure("Autobelichtung + weißer Punkt", self.SIZE, "sehr helle Scheibe", "experimental")
        self.assertEqual(m["fp"], 0)                                          # keine Fehlauslösung, auch wenn die Scheibe fast weiß ist
        self.assertGreaterEqual(m["tp"], 2)                                   # Grenze: dort sinkt die Reserve zur Sättigung

    def test_known_limit_a_small_persistent_reflection_counts_once(self):
        # Ohne Lichtwechsel nicht von einem Laserpunkt zu unterscheiden (dokumentierte Grenze): genau ein Treffer beim Auftauchen,
        # danach nimmt der Hintergrund die Stelle auf und es gibt keine weiteren.
        for bg in ("dunkel", "Wand", "weiße Scheibe"):
            m, hits = measure("Spiegelung ohne Licht", self.SIZE, bg, "experimental")
            self.assertEqual(m["fp"], 1, bg)
        self.assertEqual(measure("Spiegelung ohne Licht", self.SIZE, "sehr helle Scheibe", "experimental")[0]["fp"], 0)

    def test_experimental_never_finds_less_than_robust_on_shots(self):
        for name in ("roter Punkt", "weißer Punkt", "Punkt mit weißem Kern", "Bewegung + Punkt", "Autobelichtung + weißer Punkt"):
            for bg in BG:
                e, r = measure(name, self.SIZE, bg, "experimental")[0], measure(name, self.SIZE, bg, "robust")[0]
                self.assertGreaterEqual(e["tp"], r["tp"], (name, bg))

    def test_processing_time_stays_within_the_frame_budget(self):
        m, _ = measure("roter Punkt", self.SIZE, "weiße Scheibe", "experimental")
        self.assertLess(m["ms"], 33.0)                                        # unter einer Bildzeit bei 30 fps (großzügig, Testrechner)


class Resolutions(unittest.TestCase):
    """SYNTHETISCH: die angebotenen Auflösungen; gearbeitet wird bei großen Bildern verkleinert, gemeldet wird im Originalbild."""

    def test_all_offered_resolutions(self):
        for size in scenes.SIZES:
            for name, bg, want in (("weißer Punkt", "weiße Scheibe", (3, 0)), ("Bewegung + Punkt", "Wand", (1, 0))):
                m, hits = measure(name, size, bg, "experimental")
                self.assertEqual((m["tp"], m["fp"]), want, (size, name))
                if m["tp"]:
                    self.assertLess(m["pos_err_px"], 2.5, (size, name))        # Position in Pixeln des Originalbildes
            CACHE.clear()                                                       # Speicher freigeben


class Internals(unittest.TestCase):
    def test_first_frame_and_size_change(self):
        det = camera.Detector("experimental")
        img = np.full((480, 640, 3), 100, np.uint8)
        self.assertEqual(det.step(img, 45, 3), (None, None))
        self.assertEqual(det.step(img, 45, 3), (0, None))
        self.assertEqual(det.step(np.full((720, 1280, 3), 100, np.uint8), 45, 3), (None, None))     # neue Größe: neu lernen

    def test_armed_false_reports_nothing_but_keeps_learning(self):
        det = camera.Detector("experimental")
        base = np.full((480, 640, 3), 60, np.uint8)
        det.step(base, 45, 3)
        det.step(base, 45, 3)
        dot = base.copy()
        dot[240:246, 320:326] = (30, 30, 255)
        peak, hit = det.step(dot, 45, 3, armed=False)
        self.assertGreater(peak, 100)
        self.assertIsNone(hit)

    def test_rejection_reasons(self):
        det = camera.Detector("experimental")
        base = np.full((480, 640, 3), 60, np.uint8)
        for _ in range(3):
            det.step(base, 45, 3)
        lamp = np.clip(base.astype(int) + 90, 0, 255).astype(np.uint8)
        self.assertEqual(det.step(lamp, 45, 3)[1], None)
        self.assertIn("Lichtwechsel", det.rejected[0])
        for _ in range(3):
            det.step(lamp, 45, 3)                                              # neues Normal gelernt
        blob = lamp.copy()
        blob[100:200, 100:260] = (40, 40, 250)
        self.assertIsNone(det.step(blob, 45, 3)[1])
        self.assertEqual(det.rejected[0], "zu groß")

    def test_hit_shape_checks(self):
        det = camera.Detector("experimental")
        base = np.full((480, 640, 3), 60, np.uint8)
        for _ in range(3):
            det.step(base, 45, 3)
        line = base.copy()
        line[100:103, 100:200] = (255, 255, 255)                               # lange dünne Linie
        self.assertIsNone(det.step(line, 45, 3)[1])
        self.assertEqual(det.rejected[0], "keine runde, dichte Form")

    def test_background_absorbs_a_persistent_change_slowly(self):
        det = camera.Detector("experimental")
        base = np.full((480, 640, 3), 60, np.uint8)
        det.step(base, 45, 3)
        det.step(base, 45, 3)
        img = base.copy()
        img[200:204, 300:304] = (255, 255, 255)
        hits = 0
        for _ in range(60):
            if det.step(img, 45, 3)[1]:
                hits += 1
        self.assertEqual(hits, 1)                                              # nur beim Auftauchen

    def test_noise_does_not_trigger(self):
        rng = np.random.default_rng(5)
        det = camera.Detector("experimental")
        base = np.full((480, 640, 3), 140, np.float32)
        hits = 0
        for _ in range(150):
            frame = np.clip(base + rng.normal(0, 3, base.shape), 0, 255).astype(np.uint8)
            hits += bool(det.step(frame, 45, 3)[1])
        self.assertEqual(hits, 0)


class FlickerNearSaturation(unittest.TestCase):
    """Fehlerfall aus der Aufnahme schuss-hell-01 (2.5.0, Praxistest): ein hell flackernder Bereich nahe der Sättigung und starkes
    Bildrauschen mit Ausreißern lösten über 100 Fehlauslöser in 30 s aus („neu gesättigt“ ohne Schwellenprüfung, zu niedrige Schwelle
    bei Rauschspitzen). SYNTHETISCHER Nachbau, kein Ersatz für die echte Aufnahme."""

    def scene(self, laser):
        rng = np.random.default_rng(7)
        h, w = 360, 640
        base = np.full((h, w, 3), 120, np.float32)
        base[:, 440:] = 238                                                    # heller Bereich (Vorhang/Fenster) knapp unter der Sättigung
        frames = []
        for i in range(240):
            img = base + rng.normal(0, 2.5, base.shape)
            img[:, 440:] += rng.normal(0, 7, (h, 200, 1))                      # flackernde Helligkeit im hellen Bereich (±7, wird bei 255 gekappt)
            spikes = rng.random((h, w)) < 0.0006                               # Rauschspitzen mit schweren Ausläufern
            img[spikes] += rng.uniform(20, 40, (int(spikes.sum()), 1))
            frames.append(np.clip(img, 0, 255).astype(np.uint8))
        if laser:
            for i in (60, 120, 180):
                frames[i][100:104, 200:204] = (40, 40, 255)                    # echter roter Laserpunkt im ruhigen Bereich
        return frames

    def run_mode(self, frames):
        return [h["frame"] for h in framelab.run_detector(frames, [i / 30.0 for i in range(len(frames))], "experimental")["hits"]]

    def test_no_false_hits(self):
        self.assertEqual(self.run_mode(self.scene(False)), [])

    def test_the_old_behaviour_reproduces_the_failure(self):
        with mock.patch.object(daylight, "TAIL_K", 0.0), mock.patch.object(daylight, "SAT_D_FRAC", 0.0),                 mock.patch.object(daylight, "HOLD_MAX", 1000.0):
            self.assertGreater(len(self.run_mode(self.scene(False))), 10)

    def test_real_laser_dots_are_still_found(self):
        self.assertEqual(self.run_mode(self.scene(True)), [60, 120, 180])


class Overexposure(unittest.TestCase):
    def blown(self, size=(640, 480), value=253, region=None, x_split=0.5):
        img = np.full((size[1], size[0], 3), 90, np.uint8)
        img[:, :int(size[0] * x_split)] = value
        return img

    def feed(self, det, img, n=20):
        for _ in range(n):
            det.step(img, 45, 3)

    def test_white_fraction(self):
        img = self.blown()
        self.assertAlmostEqual(daylight.white_fraction(img), 0.5, delta=0.03)
        self.assertAlmostEqual(daylight.white_fraction(img, (0.0, 0.0, 0.5, 1.0)), 1.0, delta=0.01)
        self.assertAlmostEqual(daylight.white_fraction(img, (0.5, 0.0, 1.0, 1.0)), 0.0, delta=0.01)
        self.assertEqual(daylight.white_fraction(np.full((10, 10, 3), 244, np.uint8)), 0.0)           # 244 gilt nicht als weiß
        self.assertEqual(daylight.white_fraction(np.full((10, 10, 3), 245, np.uint8)), 1.0)

    def test_note_for_a_blown_out_target_area(self):
        det = camera.Detector("experimental")
        det.set_region((0.0, 0.0, 0.5, 1.0))
        self.feed(det, self.blown())
        note = det.overexposure_note()
        self.assertIn("überbelichtet", note)
        self.assertIn("100 %", note)
        self.assertIn("Laserpunkt", note)

    def test_only_the_target_area_counts(self):
        det = camera.Detector("experimental")
        det.set_region((0.5, 0.0, 1.0, 1.0))                                   # die weiße Hälfte liegt außerhalb des Zielbereichs
        self.feed(det, self.blown())
        self.assertEqual(det.overexposure_note(), "")
        det2 = camera.Detector("experimental")
        self.feed(det2, self.blown())                                          # ohne Zielbereich: ganzes Bild
        self.assertIn("50 %", det2.overexposure_note())

    def test_no_note_for_a_normal_picture_or_a_small_white_part(self):
        det = camera.Detector("experimental")
        self.feed(det, np.full((480, 640, 3), 120, np.uint8))
        self.assertEqual(det.overexposure_note(), "")
        det = camera.Detector("experimental")
        self.feed(det, self.blown(x_split=0.1))
        self.assertEqual(det.overexposure_note(), "")                          # 10 % < Schwelle 20 %

    def test_note_goes_away_when_the_exposure_is_lowered(self):
        det = camera.Detector("experimental")
        self.feed(det, self.blown(), 20)
        self.assertNotEqual(det.overexposure_note(), "")
        self.feed(det, np.full((480, 640, 3), 140, np.uint8), 40)
        self.assertEqual(det.overexposure_note(), "")

    def test_classic_and_robust_have_no_diagnosis(self):
        for mode in ("classic", "robust"):
            det = camera.Detector(mode)
            det.set_region((0, 0, 1, 1))
            self.feed(det, self.blown())
            self.assertEqual(det.overexposure_note(), "", mode)

    def test_shown_in_the_camera_status_only_in_experimental_mode(self):
        for mode, shown in (("experimental", True), ("robust", False)):
            cam = camera.Camera(detector=mode)
            cam.ok = True
            self.feed(cam.detector, self.blown(), 20)
            self.assertEqual("überbelichtet" in cam.status()["note"], shown, mode)

    def test_a_dot_on_a_fully_white_target_cannot_be_seen_and_does_not_raise_false_alarms(self):
        det = camera.Detector("experimental")
        white = np.full((480, 640, 3), 255, np.uint8)
        hits = 0
        for i in range(30):
            frame = white.copy()
            if i == 15:
                frame[240:246, 320:326] = (255, 255, 255)
            hits += bool(det.step(frame, 45, 3)[1])
        self.assertEqual(hits, 0)
        self.assertIn("überbelichtet", det.overexposure_note())


class Selection(ApiCase):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(app.cam, "start"), mock.patch.object(app.cam, "stop")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: setattr(app.cam, "detector", camera.Detector(app.settings["detector"])))

    def test_api_accepts_the_three_modes_and_switches_the_camera(self):
        for mode in ("experimental", "classic", "robust"):
            code, r = self.jpost("/api/settings", {"detector": mode})
            self.assertEqual((code, r["settings"]["detector"]), (200, mode))
            self.assertEqual(app.cam.detector.mode, mode)
        self.assertEqual(json.loads(app.SETTINGS_FILE.read_text())["detector"], "robust")

    def test_api_rejects_unknown_modes(self):
        for bad in ("magisch", "", None, 1, ["robust"], "Robust"):
            code, r = self.jpost("/api/settings", {"detector": bad})
            self.assertEqual(code, 400, bad)
        self.assertEqual(app.settings["detector"], "robust")
        self.assertEqual(app.cam.detector.mode, "robust")

    def test_experimental_survives_a_restart_of_the_settings(self):
        self.jpost("/api/settings", {"detector": "experimental"})
        self.assertEqual(app.load_settings()["detector"], "experimental")
        app.settings["detector"] = "experimental"
        app._sanitize_detector()
        self.assertEqual(app.settings["detector"], "experimental")
        with mock.patch("app.Camera") as C:
            app._new_camera()
        self.assertEqual(C.call_args.kwargs["detector"], "experimental")

    def test_region_follows_the_running_unit(self):
        self.jpost("/api/settings", {"detector": "experimental"})
        region = lambda: app.cam.detector._impl.region  # noqa: E731
        self.assertIsNone(region())
        ring = {"kind": "ring", "outer": 1, "points": [[0.4, 0.3], [0.6, 0.3], [0.6, 0.7], [0.4, 0.7]]}
        self.assertEqual(self.jpost("/api/session/start", {"targets": [ring]})[0], 200)
        self.assertEqual([round(v, 2) for v in region()], [0.35, 0.2, 0.65, 0.8])        # derselbe Zielbereich wie für die Wertung
        self.post("/api/session/stop")
        self.assertIsNone(region())

    def test_switching_keeps_the_region_and_resets_learning(self):
        self.jpost("/api/settings", {"detector": "experimental"})
        app.cam.detector.set_region((0.1, 0.1, 0.9, 0.9))
        app.cam.set_detector("experimental")
        self.assertEqual(app.cam.detector._impl.region, (0.1, 0.1, 0.9, 0.9))
        self.assertIsNone(app.cam.detector._impl.bg)



@unittest.skipUnless(HAVE_QT, "PySide6 nicht verfügbar")
class QtSelection(ApiCase):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(app.cam, "start"), mock.patch.object(app.cam, "stop")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: setattr(app.cam, "detector", camera.Detector(app.settings["detector"])))
        QApplication.instance() or QApplication([])
        from tests.test_ui_flows import StubWeb
        self.w = desktop.Main(StubWeb())
        self.addCleanup(self.w.close)
        self.addCleanup(self.w.t_poll.stop)
        self.addCleanup(self.w.t_video.stop)
        self.w.poll()

    def test_combo(self):
        w = self.w
        self.assertEqual([w.det.itemData(i) for i in range(w.det.count())], ["robust", "classic", "experimental"])
        self.assertEqual(w.det.currentData(), "robust")
        w.det.setCurrentIndex(w.det.findData("experimental"))
        self.assertEqual((app.settings["detector"], app.cam.detector.mode), ("experimental", "experimental"))
        with mock.patch.object(desktop, "POST", return_value={"error": "abgelehnt"}):
            w.det.setCurrentIndex(w.det.findData("classic"))
        self.assertEqual(w.det.currentData(), "experimental")                    # zurück auf den gültigen Stand


if __name__ == "__main__":
    unittest.main()
