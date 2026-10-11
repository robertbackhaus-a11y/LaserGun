# Copyright (C) 2026 Robert Backhaus
# SPDX-License-Identifier: GPL-3.0-or-later
"""SYNTHETISCHE Szenen für die Erkennungstests (keine echten Kameraaufnahmen!).

Sie bilden typische Bedingungen nach: roter und gesättigter/weißer Laserpunkt, heller und dunkler Hintergrund, Bewegung, Lichtwechsel,
Autobelichtung, Spiegelung. Sie ersetzen keine Aufnahmen einer echten Webcam: Rauschen, Kompression, Pulsdauer und Sensorverhalten sind
vereinfacht. Ergebnisse auf diesen Szenen belegen nur, dass eine Erkennungsart in diesem Modell funktioniert."""
import numpy as np

FPS = 30.0
SIZES = ((640, 480), (1280, 720), (1920, 1080))
BACKGROUNDS = {"dunkel": (25, 25, 25), "Wand": (115, 118, 122), "weiße Scheibe": (205, 208, 210), "sehr helle Scheibe": (236, 238, 240)}
RED = (30, 30, 255)          # BGR
WHITE = (255, 255, 255)
SKIN = (110, 140, 190)


def dot_radius(size):
    return max(2, round(size[0] * 0.004))


def disc(img, cx, cy, r, color):
    yy, xx = np.ogrid[:img.shape[0], :img.shape[1]]
    img[(xx - cx) ** 2 + (yy - cy) ** 2 <= r * r] = color


class Scene:
    def __init__(self, size, bg, seed=1, n_lead=45):
        self.size, self.w, self.h = size, size[0], size[1]
        self.rng = np.random.default_rng(seed)
        base = np.empty((self.h, self.w, 3), np.float32)
        base[:] = bg
        grad = np.linspace(-4, 4, self.w, dtype=np.float32)[None, :, None]        # leichter Helligkeitsverlauf der Scheibe
        self.base = np.clip(base + grad, 0, 255)
        self.frames, self.truth = [], []
        self.gain = 1.0
        self.add(n_lead)

    def noise(self, img):
        return np.clip(img * self.gain + self.rng.integers(-3, 4, img.shape), 0, 255).astype(np.uint8)

    def add(self, n=1, overlay=None):
        for _ in range(n):
            img = self.base.copy()
            if overlay:
                overlay(img)
            self.frames.append(self.noise(img))

    def shot(self, color, pos, radius=None, ring=False):
        """Ein Bild mit Laserpunkt (bekannte Wahrheit)."""
        r = radius or dot_radius(self.size)
        cx, cy = int(pos[0] * self.w), int(pos[1] * self.h)

        def ov(img):
            if ring:
                disc(img, cx, cy, r + 2, (170, 170, 255))
                disc(img, cx, cy, r - 1, WHITE)
            else:
                disc(img, cx, cy, r, color)
        self.truth.append({"frame": len(self.frames), "x": pos[0], "y": pos[1]})
        self.add(1, ov)
        self.add(4)

    def times(self):
        return [i / FPS for i in range(len(self.frames))]


def red_dots(size, bg, seed=1):
    s = Scene(size, bg, seed)
    for p in ((0.45, 0.45), (0.58, 0.52), (0.5, 0.6)):
        s.shot(RED, p)
        s.add(15)
    return s


def white_dots(size, bg, seed=1):
    s = Scene(size, bg, seed)
    for p in ((0.45, 0.45), (0.58, 0.52), (0.5, 0.6)):
        s.shot(WHITE, p)
        s.add(15)
    return s


def ring_dots(size, bg, seed=1):
    s = Scene(size, bg, seed)
    for p in ((0.45, 0.45), (0.58, 0.52), (0.5, 0.6)):
        s.shot(None, p, ring=True)
        s.add(15)
    return s


def motion(size, bg, seed=1, dot=None):
    """Ein Gegenstand (Hand/Person) quert das Bild; optional ein Laserpunkt mittendrin."""
    s = Scene(size, bg, seed)
    bw, bh = int(s.w * 0.16), int(s.h * 0.4)
    for k in range(36):
        x = int(s.w * 0.02) + k * int(s.w * 0.025)

        def ov(img, x=x):
            img[int(s.h * 0.1):int(s.h * 0.1) + bh, x:x + bw] = SKIN
        if dot and k == 18:
            pos = dot

            def ov2(img, x=x, pos=pos):
                ov(img, x)
                disc(img, int(pos[0] * s.w), int(pos[1] * s.h), dot_radius(size), RED)
            s.truth.append({"frame": len(s.frames), "x": pos[0], "y": pos[1]})
            s.add(1, ov2)
        else:
            s.add(1, ov)
    s.add(10)
    return s


def lamp(size, bg, seed=1):
    """Licht an: gesamtes Bild wird heller (leicht warm), gleichzeitig spiegelt ein Glas als kleiner heller Fleck."""
    s = Scene(size, bg, seed)
    cx, cy = int(s.w * 0.9), int(s.h * 0.4)
    s.base = np.clip(s.base + np.array([30, 40, 50], np.float32), 0, 255)
    s.add(1, lambda img: disc(img, cx, cy, 3, WHITE))
    s.add(30)
    return s


def autoexposure(size, bg, seed=1):
    """Die Kamera regelt langsam heller (Autobelichtung), danach drei weiße Laserpunkte."""
    s = Scene(size, bg, seed)
    top = min(1.29, 245.0 / (max(bg) + 4))                  # die Scheibe soll durch die Regelung nicht weiß werden
    for k in range(30):
        s.gain = 1.0 + (top - 1.0) * k / 29
        s.add(1)
    for p in ((0.45, 0.45), (0.58, 0.52), (0.5, 0.6)):
        s.shot(WHITE, p)
        s.add(15)
    return s


def reflection(size, bg, seed=1):
    """Kleine helle Spiegelung (zum Beispiel Bildglas), die einmal aufblitzt und bleibt: ohne Lichtwechsel nicht von einem Laserpunkt zu
    unterscheiden (dokumentierte Grenze)."""
    s = Scene(size, bg, seed)
    cx, cy = int(s.w * 0.9), int(s.h * 0.4)
    s.base = s.base.copy()
    disc(s.base, cx, cy, 3, WHITE)
    s.add(30)
    return s


def static(size, bg, seed=1):
    """Nichts passiert."""
    s = Scene(size, bg, seed)
    s.add(100)
    return s


SCENES = {"roter Punkt": red_dots, "weißer Punkt": white_dots, "Punkt mit weißem Kern": ring_dots, "Bewegung": motion,
          "Bewegung + Punkt": lambda size, bg, seed=1: motion(size, bg, seed, dot=(0.6, 0.55)), "Licht an + Spiegelung": lamp,
          "Autobelichtung + weißer Punkt": autoexposure, "Spiegelung ohne Licht": reflection, "Ruhe": static}
