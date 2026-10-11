# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""CV-08 / CV-09 – Treffererkennung mit künstlichen Bildfolgen (ohne Kamera, ohne Thread).

Jede Szene läuft mit dem bisherigen Verfahren ("classic", Erkennung aus 2.1.0) und mit dem neuen ("robust") über dieselben
Bilder und bei den in 2.1.0 angebotenen Auflösungen. So ist der Unterschied nachvollziehbar: Die Tests halten fest, was
beide Verfahren erkennen und wo sie sich unterscheiden. Die Bilder haben leichtes Sensorrauschen (±3, feste Startwerte)."""
import unittest

import numpy as np

import app
import camera
from tests.apicase import ApiCase

SIZES = ((640, 480), (1280, 720), (1920, 1080))
THRESHOLD, MIN_AREA = 45, 3
RED = (40, 40, 255)                 # BGR
WHITE = (255, 255, 255)
NEARLY_WHITE = (225, 235, 255)      # gesättigter roter Laserpunkt: Rot-Dominanz nur 20


def noisy(img, rng):
    return np.clip(img.astype(np.int16) + rng.integers(-3, 4, img.shape, dtype=np.int16), 0, 255).astype(np.uint8)


def canvas(size, bg):
    w, h = size
    img = np.empty((h, w, 3), np.uint8)
    img[:] = bg
    return img


def disc(img, cx, cy, radius, color):
    yy, xx = np.ogrid[:img.shape[0], :img.shape[1]]
    img[(xx - cx) ** 2 + (yy - cy) ** 2 <= radius ** 2] = color


def dot_radius(size):
    return max(2, round(size[0] * 0.004))          # 1280 Pixel Breite: Durchmesser ca. 11 Pixel


def run(mode, frames, threshold=THRESHOLD, min_area=MIN_AREA, armed=True):
    """Alle Bilder durchlaufen lassen; Rückgabe: Liste der Treffer (x, y, peak) in Pixeln."""
    det = camera.Detector(mode)
    hits = []
    for f in frames:
        _, hit = det.step(f, threshold, min_area, armed)
        if hit:
            hits.append(hit)
    return hits


class Scenes:
    """Bildfolgen: jeweils Hintergrund, Ereignis, Hintergrund. Rückgabe (Bilder, Sollposition oder None)."""

    def __init__(self, size, bg, seed=1):
        self.size, self.bg, self.rng = size, bg, np.random.default_rng(seed)
        self.w, self.h = size
        self.at = (int(self.w * 0.6), int(self.h * 0.4))

    def frames(self, event=None, lead=5, tail=3):
        base = canvas(self.size, self.bg)
        out = [noisy(base, self.rng) for _ in range(lead)]
        for img in (event or []):
            out.append(noisy(img, self.rng))
        out += [noisy(base, self.rng) for _ in range(tail)]
        return out

    def with_dot(self, color, extra=None):
        img = canvas(self.size, self.bg)
        if extra:
            extra(img)
        disc(img, *self.at, dot_radius(self.size), color)
        return img

    def dot(self, color):
        return self.frames([self.with_dot(color)]), self.at

    def moving_object(self, color, with_dot=None):
        """Ein Rechteck (ca. 15 % Bildbreite, 35 % Bildhöhe) wandert über 6 Bilder durchs Bild."""
        seq = []
        bw, bh = int(self.w * 0.15), int(self.h * 0.35)
        for k in range(6):
            img = canvas(self.size, self.bg)
            x = int(self.w * 0.05) + k * int(self.w * 0.06)
            img[int(self.h * 0.1):int(self.h * 0.1) + bh, x:x + bw] = color
            if with_dot is not None and k == 3:
                disc(img, *self.at, dot_radius(self.size), with_dot)
            seq.append(img)
        return self.frames(seq), (self.at if with_dot is not None else None)

    def brightness_change(self, delta):
        """Das ganze Bild wird plötzlich heller (Licht an / Wolke / Autobelichtung), mit leichtem Rotstich."""
        img = canvas(self.size, self.bg).astype(np.int16) + np.array(delta, np.int16)
        return self.frames([np.clip(img, 0, 255).astype(np.uint8)] * 3), None

    def speck(self):
        """Kleine weiße Spiegelung (3 Pixel Durchmesser)."""
        img = canvas(self.size, self.bg)
        disc(img, *self.at, 1, WHITE)
        return self.frames([img]), self.at


def near(hit, truth, size):
    return abs(hit[0] - truth[0]) <= size[0] * 0.01 and abs(hit[1] - truth[1]) <= size[0] * 0.01


class EachSceneBothModes(unittest.TestCase):
    """Vergleich classic / robust. Gerechnet wird je Auflösung und Hintergrundhelligkeit."""

    BACKGROUNDS = {"dunkel": (20, 20, 20), "Wand mittel": (110, 115, 120), "hell": (190, 195, 200)}

    def each(self):
        for size in SIZES:
            for name, bg in self.BACKGROUNDS.items():
                yield size, name, Scenes(size, bg)

    def check_hits(self, hits, truth, size, label):
        self.assertEqual(len(hits), 1, f"{label}: {hits}")
        self.assertTrue(near(hits[0], truth, size), f"{label}: Treffer {hits[0][:2]} statt {truth}")

    # --- Rote Laserpunkte: beide Verfahren unverändert -----------------------------------------------------------------
    def test_red_dot_is_found_by_both_with_the_same_position(self):
        for size, name, sc in self.each():
            frames, truth = sc.dot(RED)
            classic, robust = run("classic", frames), run("robust", frames)
            self.check_hits(classic, truth, size, f"classic {size} {name}")
            self.check_hits(robust, truth, size, f"robust {size} {name}")
            self.assertEqual(classic[0][:2], robust[0][:2], f"{size} {name}: Schwerpunkt muss identisch bleiben")
            self.assertEqual(classic[0][2], robust[0][2], f"{size} {name}: gemeldeter Peak identisch")

    def test_sub_threshold_and_single_pixel_are_still_ignored(self):
        for mode in ("classic", "robust"):
            sc = Scenes((1280, 720), (20, 20, 20))
            weak = sc.with_dot((20, 20, 40))                        # Rotanstieg 20 < Schwelle
            self.assertEqual(run(mode, sc.frames([weak])), [], mode)
            single = canvas(sc.size, sc.bg)
            single[sc.at[1], sc.at[0]] = RED
            self.assertEqual(run(mode, sc.frames([single])), [], mode)

    # --- CV-08: gesättigte, nahezu weiße Laserpunkte -----------------------------------------------------------------
    def test_saturated_dot_is_missed_by_classic_and_found_by_robust(self):
        for color in (WHITE, NEARLY_WHITE):
            for size, name, sc in self.each():
                if name == "hell" and color == NEARLY_WHITE:
                    continue                                        # Helligkeitsanstieg auf heller Wand zu klein, siehe unten
                frames, truth = sc.dot(color)
                self.assertEqual(run("classic", frames), [], f"classic {size} {name} {color}")
                self.check_hits(run("robust", frames), truth, size, f"robust {size} {name} {color}")

    def test_saturated_dot_on_a_white_wall_cannot_be_seen(self):
        # Grenze: Wo die Wand selbst schon gesättigt ist, gibt es keinen Helligkeitsanstieg – kein Verfahren kann etwas sehen.
        sc = Scenes((1280, 720), (255, 255, 255))
        frames, _ = sc.dot(WHITE)
        for mode in ("classic", "robust"):
            self.assertEqual(run(mode, frames), [], mode)

    def test_a_merely_bright_area_is_not_a_hit(self):
        # Ein heller (nicht gesättigter) Fleck ist kein Laserpunkt: der Kern muss nahezu gesättigt sein
        for size, name, sc in self.each():
            frames, _ = sc.dot((150, 150, 150) if name == "dunkel" else (170, 175, 180))
            self.assertEqual(run("robust", frames), [], f"{size} {name}")

    # --- CV-09: Bewegung und Helligkeitswechsel ------------------------------------------------------------------------
    def test_moving_red_object_triggers_classic_but_not_robust(self):
        for size, name, sc in self.each():
            if name == "hell":
                continue                                            # roter Gegenstand auf heller Wand hat weniger Rot-Anstieg
            frames, _ = sc.moving_object((60, 70, 220))
            self.assertGreater(len(run("classic", frames)), 0, f"classic {size} {name}")
            self.assertEqual(run("robust", frames), [], f"robust {size} {name}")

    def test_moving_neutral_object_is_never_a_hit(self):
        for size, name, sc in self.each():
            frames, _ = sc.moving_object((235, 235, 235) if name != "hell" else (255, 255, 255))
            self.assertEqual(run("robust", frames), [], f"{size} {name}")

    def test_global_brightness_change_triggers_classic_but_not_robust(self):
        for size, name, sc in self.each():
            frames, _ = sc.brightness_change((60, 25, 25))          # Bild heller und rötlich (BGR-Offsets: R +60, G/B +25)
            frames_red = sc.brightness_change((15, 15, 90))[0]      # starker Rotstich
            self.assertEqual(run("robust", frames), [], f"robust {size} {name}")
            self.assertEqual(run("robust", frames_red), [], f"robust Rotstich {size} {name}")
            if name != "hell":                                      # auf heller Wand sättigt der Kanal, kein Rotanstieg
                self.assertGreater(len(run("classic", frames_red)), 0, f"classic Rotstich {size} {name}")

    def test_dot_during_background_movement_is_found_at_the_right_place(self):
        for color in (RED, WHITE):
            for size, name, sc in self.each():
                if name == "hell" and color == WHITE:
                    continue
                frames, truth = sc.moving_object((60, 70, 220), with_dot=color)
                hits = run("robust", frames)
                self.assertTrue(any(near(h, truth, size) for h in hits), f"robust {size} {name} {color}: {hits}")
                self.assertTrue(all(near(h, truth, size) for h in hits), f"robust {size} {name} {color}: Fehltreffer {hits}")

    def test_classic_reports_the_moving_object_instead_of_the_dot(self):
        # Der bisherige Fehler: der flächengrößte Blob gewinnt – das bewegte Objekt statt des Laserpunkts
        sc = Scenes((1280, 720), (20, 20, 20))
        frames, truth = sc.moving_object((60, 70, 220), with_dot=RED)
        hits = run("classic", frames)
        self.assertTrue(hits)
        self.assertFalse(all(near(h, truth, sc.size) for h in hits))

    def test_lamp_switched_on_with_a_reflection_is_not_a_hit(self):
        # Licht an: das ganze Bild wird heller und ein Bildglas spiegelt als kleiner heller Fleck (Praxisbefund 2.2.0)
        for size, name, sc in self.each():
            for color in (WHITE, RED):
                lit = canvas(size, sc.bg).astype(np.int16) + np.array((20, 20, 30), np.int16)
                lit = np.clip(lit, 0, 255).astype(np.uint8)
                disc(lit, *sc.at, dot_radius(size), color)
                frames = sc.frames([lit] * 3)
                self.assertEqual(run("robust", frames), [], f"robust {size} {name} {color}")

    def test_the_light_guard_does_not_touch_the_laser(self):
        for size, name, sc in self.each():
            for color in (WHITE, RED):
                if name == "hell" and color == WHITE:
                    continue
                frames, truth = sc.dot(color)
                self.check_hits(run("robust", frames), truth, size, f"{size} {name} {color}")

    def test_ring_shaped_dot_with_a_saturated_core_is_accepted(self):
        # Gesättigter Kern: in der Rot-Differenz bleibt nur ein Ring (mit Loch) übrig – er zählt als kompakter Punkt
        for size, name, sc in self.each():
            for outer, inner in ((8, 6), (12, 9)):
                img = canvas(size, sc.bg)
                disc(img, *sc.at, outer, (170, 170, 255))
                disc(img, *sc.at, inner, WHITE)
                self.check_hits(run("robust", sc.frames([img])), sc.at, size, f"{size} {name} {(outer, inner)}")

    # --- Grenzen -------------------------------------------------------------------------------------------------------
    def test_known_limit_small_white_reflection_is_reported(self):
        # Eine kleine, gesättigte Spiegelung ist von einem weißen Laserpunkt nicht zu unterscheiden (dokumentierte Grenze)
        sc = Scenes((1280, 720), (20, 20, 20))
        frames, truth = sc.speck()
        self.assertEqual(run("classic", frames), [])
        self.assertEqual(len(run("robust", frames)), 1)

    def test_cooldown_gate_is_respected(self):
        sc = Scenes((1280, 720), (20, 20, 20))
        frames, _ = sc.dot(WHITE)
        self.assertEqual(run("robust", frames, armed=False), [])


class Behaviour(unittest.TestCase):
    def test_rejection_reasons_are_reported(self):
        sc = Scenes((1280, 720), (20, 20, 20))
        det = camera.Detector()
        det.step(sc.frames()[0], 45, 3)
        big = canvas(sc.size, sc.bg)
        big[100:160, 100:160] = (60, 70, 220)             # 3600 Pixel: größer als 0,3 % der Bildfläche, ändert den Mittelwert kaum
        _, hit = det.step(big, 45, 3)
        self.assertIsNone(hit)
        self.assertEqual(det.rejected[0], "zu groß")
        det.step(canvas(sc.size, sc.bg), 45, 3)
        lit = canvas(sc.size, sc.bg) + np.uint8(30)
        disc(lit, 600, 300, 6, RED)
        _, hit = det.step(lit, 45, 3)
        self.assertIsNone(hit)
        self.assertIn("Lichtwechsel", det.rejected[0])
        det.step(canvas(sc.size, sc.bg), 45, 3)
        _, hit = det.step(sc.with_dot(RED), 45, 3)
        self.assertIsNotNone(hit)
        self.assertIsNone(det.rejected)


    def test_unknown_mode_falls_back_to_robust(self):
        self.assertEqual(camera.Detector("kaputt").mode, "robust")
        self.assertEqual(camera.Detector("classic").mode, "classic")

    def test_first_frame_and_size_change_report_nothing(self):
        det = camera.Detector()
        self.assertEqual(det.step(canvas((640, 480), (0, 0, 0)), 45, 3), (None, None))
        self.assertEqual(det.step(canvas((1280, 720), (0, 0, 0)), 45, 3), (None, None))
        self.assertEqual(det.step(canvas((1280, 720), (0, 0, 0)), 45, 3), (0, None))

    def test_peak_is_the_red_rise_of_the_frame(self):
        sc = Scenes((640, 480), (20, 20, 20))
        det = camera.Detector()
        det.step(sc.frames()[0], 45, 3)
        peak, hit = det.step(sc.with_dot(RED), 45, 3)
        self.assertGreaterEqual(peak, 200)
        self.assertEqual(hit[2], peak)


class DetectorSetting(ApiCase):
    def test_default_is_robust_and_missing_entry_keeps_it(self):
        self.assertEqual(app.DEFAULTS["detector"], "robust")
        app.SETTINGS_FILE.write_text("{}", encoding="utf-8")
        self.assertEqual(app.load_settings()["detector"], "robust")

    def test_classic_is_restored_from_the_settings_file_and_given_to_the_camera(self):
        app.SETTINGS_FILE.write_text('{"detector": "classic"}', encoding="utf-8")
        app.settings["detector"] = app.load_settings()["detector"]
        self.assertEqual(app._new_camera().detector.mode, "classic")
        self.assertEqual(app.cam.detector.mode, "robust")

    def test_unknown_value_is_reported_in_the_log_and_replaced(self):
        app.settings["detector"] = "magisch"
        with self.assertLogs("lasergun.app", "WARNING"):
            app._sanitize_detector()
        self.assertEqual(app.settings["detector"], "robust")
        app._sanitize_detector()                                    # gültiger Wert: still

    def test_diag_shows_the_detector(self):
        body = self.c.get("/diag").get_data(as_text=True)
        self.assertIn('"detector": "robust"', body)


if __name__ == "__main__":
    unittest.main()
