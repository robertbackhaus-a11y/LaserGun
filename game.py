# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fangschuss / Wildscheiben: Schwarzwild, Reh, Rotwild – je Haupt frontal, Haupt seitlich, Kammer.

Geometrie in Welt-cm (Wildkörper in Originalgröße, x rechts, y unten).
Papier: A4 hochkant, gleiche Eckmarken wie Distanzsimulation (circles.CORNERS_MM).
Maßstab k = real / sim  ->  Papier-mm = PC + (Welt-cm - Anker) * 10 * k
Schwarzwild Haupt frontal/seitlich = ermittelte Vorlage scheiben/fangschuss_schwarzwild.* (1 Einheit = 0,25 cm).
Alle Zonen schematisch / Richtwerte.
"""
import math

import numpy as np

import circles

PC = (105.0, 150.0)                 # Papier-Mittelpunkt des Zeichenfelds
FRAME = (20.0, 50.0, 190.0, 248.0)  # Zeichenfeld x0, y0, x1, y1 (mm), wird geclippt
REAL_DISTS = [3, 5, 7]
SIM_DISTS = [3, 5, 7, 10, 15, 20, 25, 35, 50, 75, 100]
MIN_ZONE_PX = 10
STYLE = {"line": "#000000", "line_w": 0.8, "fill": "#f0f0f0", "fill_on": True, "ov": "#00e5ff", "ov_w": 3}
POINTS = {"A": 5, "B": 3, "C": 0}
SPECIES = {"sau": "Schwarzwild", "reh": "Rehwild", "rot": "Rotwild"}
VIEWS = {"front": "Haupt frontal", "side": "Haupt seitlich", "kammer": "Kammer (breit)"}


# ---------------------------------------------------------------------------
# Form-Helfer
# ---------------------------------------------------------------------------
def T(pts, f=1.0, ox=0.0, oy=0.0):
    return [((x - ox) * f, (y - oy) * f) for x, y in pts]


def mirror(pts):
    return [(-x, y) for x, y in pts]


def poly(pts, fill=0.86, width=0.3):
    return {"t": "poly", "pts": pts, "fill": fill, "w": width}


def ell(cx, cy, rx, ry, fill=0.0):
    return {"t": "ell", "c": (cx, cy), "r": (rx, ry), "fill": fill}


def pl(pts, width=0.35, dash=None, gray=0.0):
    return {"t": "pl", "pts": pts, "w": width, "dash": dash, "gray": gray}


def zell(zid, label, cx, cy, rx, ry):
    return {"id": zid, "label": label, "shape": "ell", "c": (cx, cy), "r": (rx, ry)}


def zpoly(zid, label, pts):
    return {"id": zid, "label": label, "shape": "poly", "pts": pts}


# ---------------------------------------------------------------------------
# Schwarzwild (ermittelt, Keiler)
# ---------------------------------------------------------------------------
def _sau_front():
    f = 0.25
    t = lambda p: T(p, f, 60, 50)  # noqa: E731
    head = t([(45, 50), (75, 50), (92, 70), (98, 88), (88, 120), (80, 158), (40, 158), (32, 120), (22, 88), (28, 70)])
    earl, earr = t([(28, 70), (20, 38), (42, 52)]), t([(92, 70), (100, 38), (78, 52)])
    tusk = t([(40, 150), (30, 146), (26, 134)])
    return {
        "shapes": [poly(earl, .72), poly(earr, .72), poly(head),
                   ell(0, 28.75, 5, 2.75, .8), ell(-1.75, 28.75, .75, 1), ell(1.75, 28.75, .75, 1),
                   pl(tusk, .6, gray=.35), pl(mirror(tusk), .6, gray=.35),
                   ell(-5.5, 7, .75, .75), ell(5.5, 7, .75, .75),
                   pl([(-10.5, 7), (10.5, 7)], .2, (2, 1.5), .35)],
        "zones": [zell("A", "Hirn Ø 5 cm", 0, 4, 2.5, 2.5),
                  zpoly("C", "Haupt – Gebrech/Wurf-Risiko", head)],
        "anchor": (0, 8),
        "tip": ["Mitte zwischen den Lichtern, 2–4 cm über der Augenlinie.",
                "Richtung Wirbelsäule halten. Starkes Stirnbein – Winkel beachten."],
        "notes": [("Augenlinie", (10.8, 7))],
    }


def _sau_side():
    f = 0.25
    t = lambda p: T(p, f, 200, 84)  # noqa: E731
    head = t([(95, 64), (125, 62), (150, 55), (185, 62), (230, 88), (276, 116), (282, 120), (282, 142), (262, 146),
              (225, 152), (185, 160), (150, 172), (125, 180), (95, 190)])
    return {
        "shapes": [poly(head), poly(t([(150, 60), (142, 28), (168, 58)]), .72),
                   pl(t([(258, 140), (264, 132), (260, 120)]), .6, gray=.35),
                   ell(0, 0, .75, .75), ell(20.75, 11.75, .75, 2.5, .8),
                   pl([(-8, -1), (0, 0)], .25, (2, 1.5), .3)],
        "zones": [zell("A", "Hirn 7×5 cm", -8, -1, 3.5, 2.5),
                  zell("B", "Träger (Halswirbel)", -16, -.5, 2.25, 3.25),
                  zpoly("C", "Haupt/Hals – kein Sofort-Tod", head)],
        "anchor": (-6, 3),
        "tip": ["Hirn zwischen Licht und Teller, Richtung gegenüberliegendes Licht.",
                "B Träger: Halswirbel direkt hinter dem Schädel."],
    }


def _sau_kammer():
    body = [(0, 45), (12, 36), (50, 31), (85, 25), (104, 21), (118, 27), (130, 38), (150, 50), (166, 60), (172, 64),
            (173, 75), (166, 78), (148, 77), (132, 76), (122, 80), (114, 86), (102, 88), (80, 86), (55, 84),
            (30, 82), (12, 78), (2, 66)]
    legs = [[(100, 84), (113, 84), (111, 100), (103, 100)], [(8, 68), (28, 78), (24, 100), (16, 100)]]
    return {
        "shapes": [poly(legs[0], .8), poly(legs[1], .8), poly(body),
                   poly([(128, 34), (122, 23), (134, 31)], .72), ell(150, 53, .9, .9),
                   pl([(1, 48), (-4, 57)], .5), pl([(165, 73), (170, 68)], .6, gray=.35),
                   pl([(106.5, 60), (106.5, 100)], .2, (2, 1.5), .45)],
        "zones": [zell("A", "Kammer (Herz/Lunge)", 104, 66, 12, 10),
                  zpoly("B", "Wirbelsäule (Hochblatt)", [(78, 30), (104, 26), (118, 32), (119, 39), (104, 34), (78, 37)]),
                  zpoly("C", "Wildkörper – weidwund/Nachsuche", body),
                  zpoly("C", "Lauf – Nachsuche", legs[0]), zpoly("C", "Lauf – Nachsuche", legs[1])],
        "anchor": (95, 58),
        "tip": ["Kammer liegt bei Sauen tief und weit vorn:",
                "Vorderlauf hoch, unteres Rumpfdrittel."],
    }


# ---------------------------------------------------------------------------
# Rehwild (Bock)
# ---------------------------------------------------------------------------
REH_HEAD_F = [(-5, 0), (5, 0), (7, 4), (7.5, 8), (5.5, 14), (3.5, 20), (2.8, 24), (-2.8, 24), (-3.5, 20),
              (-5.5, 14), (-7.5, 8), (-7, 4)]
REH_SIDE = [(-20, 4), (-8, 1), (0, 0), (6, -1), (11, 0), (18, 5), (23, 9), (24.5, 12), (22, 14), (14, 14),
            (6, 13), (0, 14), (-6, 18), (-20, 22)]
REH_BODY = [(0, 40), (6, 32), (20, 30), (50, 32), (72, 30), (82, 27), (90, 18), (94, 6), (98, -1), (106, -2),
            (118, 6), (120, 10), (116, 12), (104, 10), (102, 16), (100, 30), (98, 44), (94, 54), (86, 62),
            (60, 63), (30, 61), (12, 58), (4, 52)]
REH_LEGS = [[(84, 56), (93, 55), (92, 100), (88, 100)], [(6, 48), (22, 58), (19, 100), (14, 100)]]
REH_SPINE = [(55, 34), (72, 32), (82, 29), (89, 21), (92, 24), (84, 33), (72, 37), (55, 39)]


def _intersect_y(eye, ear):
    """y bei x=0 auf der Linie Licht -> gegenüberliegende Lauscherwurzel."""
    (x1, y1), (x2, y2) = eye, ear
    return y1 + (y2 - y1) * (0 - x1) / (x2 - x1)


def _front(head, ear, eye, ear_base, antler, muzzle, brain_r, label, anchor, c_label, eye_r):
    ex, ey = eye
    by = _intersect_y((-ex, ey), ear_base)
    return {
        "shapes": [poly(ear, .72), poly(mirror(ear), .72), poly(head)]
                  + [pl(a, .7, gray=.3) for a in antler] + [pl(mirror(a), .7, gray=.3) for a in antler]
                  + [ell(0, muzzle[0], muzzle[1], muzzle[2], .45),
                     ell(-ex, ey, eye_r[0], eye_r[1]), ell(ex, ey, eye_r[0], eye_r[1]),
                     pl([(-ex * 1.6, ey), (ex * 1.6, ey)], .2, (2, 1.5), .35),
                     pl([(-ex, ey), ear_base], .2, (1, 1), .5), pl([(ex, ey), (-ear_base[0], ear_base[1])], .2, (1, 1), .5)],
        "zones": [zell("A", label, 0, round(by, 2), brain_r, brain_r), zpoly("C", c_label, head)],
        "anchor": anchor,
        "notes": [("Augenlinie", (ex * 1.6 + .5, ey))],
    }


def _reh_front():
    d = _front(REH_HEAD_F, [(-5.5, 3), (-15, -6), (-14, -1), (-7, 6)], (6.6, 9), (6.3, 4.5),
               [[(-2.5, .5), (-3.5, -8), (-3, -16)], [(-3.4, -8), (-6, -11)]], (23, 2.8, 1.8),
               2.0, "Hirn Ø 4 cm", (0, 7), "Haupt – Äser/Kiefer-Risiko", (1.1, .9))
    d["tip"] = ["Kreuzungspunkt der Linien Licht → gegenüberliegende Lauscherwurzel,",
                "knapp über der Augenlinie. Rehhaupt ist klein – kein Spielraum."]
    return d


def _reh_side():
    return {
        "shapes": [poly(REH_SIDE), poly([(1, .5), (-5, -11), (-1, -10.5), (4, -.5)], .72),
                   pl([(5, -.5), (5.5, -9), (4.5, -17)], .7, gray=.3), pl([(5.4, -8), (8, -11)], .7, gray=.3),
                   ell(10, 4, 1.2, .9), ell(24, 11.5, .8, 1.2, .45), pl([(18, 13.5), (23.5, 13)], .25)],
        "zones": [zell("A", "Hirn ~4 cm", 4.5, 3.5, 2.2, 1.9),
                  zell("B", "Träger (Genick)", -5, 5.5, 1.6, 2.4),
                  zpoly("C", "Haupt/Hals – Äser-Risiko/Nachsuche", REH_SIDE)],
        "anchor": (2, 4),
        "tip": ["Hirn zwischen Licht und Lauscherwurzel, auf/knapp über Lichthöhe.",
                "B Träger: direkt hinter dem Haupt, oberes Halsdrittel."],
    }


def _kammer(f, a_c, a_r, anchor, antler, tip):
    body, legs, spine = T(REH_BODY, f), [T(l, f) for l in REH_LEGS], T(REH_SPINE, f)
    return {
        "shapes": [poly(legs[0], .8), poly(legs[1], .8), poly(body),
                   poly(T([(99, 0), (93, -11), (97, -11), (102, -1)], f), .72), ell(107 * f, 2 * f, .9 * f, .8 * f)]
                  + [pl(T(a, f), .7, gray=.3) for a in antler]
                  + [pl(T([(88.5, 40), (88.5, 100)], f), .2, (2, 1.5), .45)],
        "zones": [zell("A", "Kammer (Herz/Lunge)", a_c[0], a_c[1], a_r[0], a_r[1]),
                  zpoly("B", "Wirbelsäule (Hochblatt)", spine),
                  zpoly("C", "Wildkörper – weidwund/Nachsuche", body),
                  zpoly("C", "Lauf – Nachsuche", legs[0]), zpoly("C", "Lauf – Nachsuche", legs[1])],
        "anchor": anchor, "tip": tip,
    }


def _reh_kammer():
    return _kammer(1.0, (84, 47), (8, 7), (75, 40), [[(101, -2), (102, -10), (100, -17)]],
                   ["Vorderlauf hoch, knapp unter Rumpfmitte (Ø ~15 cm).",
                    "Nicht zu weit hinten – Leber/Pansen = Nachsuche."])


# ---------------------------------------------------------------------------
# Rotwild (Hirsch)
# ---------------------------------------------------------------------------
ROT_HEAD_F = [(-9, 0), (9, 0), (12.5, 7), (13.5, 14), (10, 24), (6.5, 36), (5, 44), (-5, 44), (-6.5, 36),
              (-10, 24), (-13.5, 14), (-12.5, 7)]


def _rot_front():
    d = _front(ROT_HEAD_F, [(-10, 5), (-26, -8), (-25, -1), (-12.5, 11)], (12, 16), (11.5, 8),
               [[(-4, 0), (-10, -14), (-16, -34), (-20, -50)], [(-9, -12), (-18, -10)], [(-14, -28), (-24, -26)]],
               (42, 5, 3), 3.5, "Hirn Ø 7 cm", (0, 14), "Haupt – Äser/Kiefer-Risiko", (1.8, 1.4))
    d["tip"] = ["Kreuzungspunkt der Linien Licht → gegenüberliegende Lauscherwurzel,",
                "gut handbreit über dem Windfang, knapp über der Augenlinie."]
    return d


def _rot_side():
    f = 1.9
    side = T(REH_SIDE, f)
    return {
        "shapes": [poly(side), poly(T([(1, .5), (-5, -11), (-1, -10.5), (4, -.5)], f), .72),
                   pl([(9.5, -1), (6, -20), (0, -45), (-6, -70)], .8, gray=.3),
                   pl([(8, -8), (18, -12)], .8, gray=.3), pl([(3.5, -32), (14, -38)], .8, gray=.3),
                   ell(19, 7.6, 1.8, 1.4), ell(24 * f, 11.5 * f, 1.4, 2.2, .45), pl(T([(18, 13.5), (23.5, 13)], f), .3)],
        "zones": [zell("A", "Hirn ~7 cm", 8.5, 6.6, 3.6, 3.0),
                  zell("B", "Träger (Genick)", -9.5, 10.5, 3.0, 4.0),
                  zpoly("C", "Haupt/Hals – Äser-Risiko/Nachsuche", side)],
        "anchor": (4, 8),
        "tip": ["Hirn zwischen Licht und Lauscherwurzel, auf/knapp über Lichthöhe.",
                "B Träger: direkt hinter dem Haupt, oberes Halsdrittel."],
    }


def _rot_kammer():
    f = 1.8
    return _kammer(f, (84 * f, 47 * f), (14, 12), (75 * f, 40 * f),
                   [[(101, -2), (99, -20), (92, -40), (86, -55)], [(100, -8), (106, -12)], [(96, -28), (103, -34)]],
                   ["Vorderlauf hoch, knapp unter Rumpfmitte (Ø ~30 cm).",
                    "Nicht zu weit hinten – Leber/Pansen = Nachsuche."])


_BUILD = {("sau", "front"): _sau_front, ("sau", "side"): _sau_side, ("sau", "kammer"): _sau_kammer,
          ("reh", "front"): _reh_front, ("reh", "side"): _reh_side, ("reh", "kammer"): _reh_kammer,
          ("rot", "front"): _rot_front, ("rot", "side"): _rot_side, ("rot", "kammer"): _rot_kammer}

EXERCISES = {}
for (sp, vw), fn in _BUILD.items():
    d = fn()
    d.update(id=f"{sp}_{vw}", species=sp, view=vw, title=f"{SPECIES[sp]} – {VIEWS[vw]}")
    # Silhouette immer vollständig aufs Blatt: Anker = Mitte der Umriss-Flächen (Kopf/Körper/Ohren/Läufe)
    _p = [p for sh in d["shapes"] if sh["t"] == "poly" for p in sh["pts"]]
    d["bbox"] = (min(x for x, _ in _p), min(y for _, y in _p), max(x for x, _ in _p), max(y for _, y in _p))
    d["anchor"] = ((d["bbox"][0] + d["bbox"][2]) / 2, (d["bbox"][1] + d["bbox"][3]) / 2)
    EXERCISES[d["id"]] = d
ORDER = [f"{s}_{v}" for s in SPECIES for v in VIEWS]


def get(ex):
    if ex not in EXERCISES:
        raise ValueError("Unbekannte Übung.")
    return EXERCISES[ex]


def _zone_pts(z, n=48):
    if z["shape"] == "ell":
        (cx, cy), (rx, ry) = z["c"], z["r"]
        return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]
    return z["pts"]


def _in_poly(x, y, pts):
    inside, j = False, len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _in_zone(z, x, y):
    if z["shape"] == "ell":
        (cx, cy), (rx, ry) = z["c"], z["r"]
        return ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0
    return _in_poly(x, y, z["pts"])


def classify(ex, wx, wy):
    """Welt-cm -> (Zone-ID oder None, Punkte, Label). A vor B vor C."""
    for zid in ("A", "B", "C"):
        for z in ex["zones"]:
            if z["id"] == zid and _in_zone(z, wx, wy):
                return zid, POINTS[zid], z["label"]
    return None, 0, "Fehlschuss"


def a_center(ex):
    z = next(z for z in ex["zones"] if z["id"] == "A")
    return z["c"]


def config():
    return {"real": REAL_DISTS, "sim": SIM_DISTS, "species": list(SPECIES.items()), "views": list(VIEWS.items()),
            "order": ORDER,
            "min_px": MIN_ZONE_PX, "points": POINTS, "style": STYLE,
            "exercises": {k: {"title": v["title"], "species": v["species"], "view": v["view"], "tip": v["tip"],
                              "zones": [[z["id"], z["label"]] for z in v["zones"]]} for k, v in EXERCISES.items()}}


# ---------------------------------------------------------------------------
# Maßstab / Papier
# ---------------------------------------------------------------------------
def scale(real, sim):
    return float(real) / float(sim)


def w2p(ex, k, pts):
    ax, ay = ex["anchor"]
    return [(PC[0] + (x - ax) * 10 * k, PC[1] + (y - ay) * 10 * k) for x, y in pts]


def p2w(ex, k, px, py):
    ax, ay = ex["anchor"]
    return ax + (px - PC[0]) / (10 * k), ay + (py - PC[1]) / (10 * k)


def fit(ex, k):
    """Ganze Silhouette und A/B-Zonen müssen im Zeichenfeld liegen (2 mm Rand)."""
    x0, y0, x1, y1 = FRAME[0] + 2, FRAME[1] + 2, FRAME[2] - 2, FRAME[3] - 2
    bx0, by0, bx1, by1 = ex["bbox"]
    for px, py in w2p(ex, k, [(bx0, by0), (bx1, by1)]):
        if not (x0 <= px <= x1 and y0 <= py <= y1):
            return False
    for z in ex["zones"]:
        if z["id"] in ("A", "B"):
            for px, py in w2p(ex, k, _zone_pts(z, 24)):
                if not (x0 <= px <= x1 and y0 <= py <= y1):
                    return False
    return True


def a_min_mm(ex, k):
    z = next(z for z in ex["zones"] if z["id"] == "A")
    return 2 * min(z["r"]) * 10 * k


def eff_sim(ex, real, sim):
    """Wirksame Sim-Distanz: gewünschte, oder nächstgrößere, bei der die Zonen aufs Blatt passen.
    Gleiche Regel für PDF und Auswertung – Blatt und Wertung passen immer zusammen."""
    opts = sim_options(ex, real)
    return next((s for s in opts if s >= float(sim)), opts[-1] if opts else None)


def _hexcol(v, default):
    v = str(v or "").strip()
    if len(v) == 7 and v[0] == "#":
        try:
            int(v[1:], 16)
            return v.lower()
        except ValueError:
            pass
    return default


def style_norm(d):
    d = d or {}
    out = dict(STYLE)
    out["line"] = _hexcol(d.get("line"), STYLE["line"])
    out["fill"] = _hexcol(d.get("fill"), STYLE["fill"])
    out["ov"] = _hexcol(d.get("ov"), STYLE["ov"])
    out["fill_on"] = bool(d.get("fill_on", STYLE["fill_on"]))
    try:
        out["line_w"] = round(max(0.1, min(3.0, float(d.get("line_w", STYLE["line_w"])))), 2)
        out["ov_w"] = int(max(1, min(10, int(d.get("ov_w", STYLE["ov_w"])))))
    except (TypeError, ValueError, OverflowError):
        pass
    return out


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))


def sim_options(ex, real):
    """Zulässige Sim-Distanzen (>= real, Zonen passen aufs Blatt)."""
    return [s for s in SIM_DISTS if s >= real and fit(ex, scale(real, s))]


class GameGeometry:
    def __init__(self, ex_id, corners_norm, fw, fh, real, sim):
        self.ex = get(ex_id)
        self.real, self.sim = float(real), float(sim)
        if self.sim < self.real:
            raise ValueError("Simulierte Distanz muss ≥ reale sein.")
        self.k = scale(real, sim)
        self.paper = circles.PaperGeometry(corners_norm, fw, fh)
        self.corners = self.paper.corners

    def to_page(self, nx, ny):
        dx, dy = self.paper.to_mm(nx, ny)
        return circles.CENTER_MM[0] + dx, circles.CENTER_MM[1] - dy

    def to_world(self, nx, ny):
        px, py = self.to_page(nx, ny)
        x0, y0, x1, y1 = FRAME
        wx, wy = p2w(self.ex, self.k, px, py)
        return wx, wy, (x0 <= px <= x1 and y0 <= py <= y1)

    def shot(self, nx, ny):
        wx, wy, in_frame = self.to_world(nx, ny)
        zid, pts, label = classify(self.ex, wx, wy) if in_frame else (None, 0, "Fehlschuss")
        cx, cy = a_center(self.ex)
        return {"wx": round(wx, 2), "wy": round(wy, 2), "dx": round(wx - cx, 2), "dy": round(cy - wy, 2),
                "zone": zid, "points": pts, "label": label}

    def check(self):
        ppm = self.paper.px_per_mm()
        amm = a_min_mm(self.ex, self.k)
        return {"mm_per_px": round(1 / ppm, 3) if ppm > 0 else None, "scale": round(1 / self.k, 2),
                "a_mm": round(amm, 1), "a_px": round(amm * ppm, 1),
                "fits": fit(self.ex, self.k), "allowed": amm * ppm >= MIN_ZONE_PX and fit(self.ex, self.k)}

    def _norm(self, pts_world):
        return self.paper.to_norm(w2p(self.ex, self.k, pts_world))

    def geom(self):
        x0, y0, x1, y1 = FRAME
        return {"corners": self.corners,
                "frame": self.paper.to_norm([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]),
                "zones": [{"id": z["id"], "pts": self._norm(_zone_pts(z))} for z in self.ex["zones"]],
                "a_center": self._norm([a_center(self.ex)])[0]}

    def mpi_norm(self, st):
        if st.get("mpi_x") is None:
            return None
        cx, cy = a_center(self.ex)
        return self._norm([(cx + st["mpi_x"], cy - st["mpi_y"])])[0]


# ---------------------------------------------------------------------------
# Auswertung
# ---------------------------------------------------------------------------
def series_stats(shots):
    n = len(shots)
    cnt = {"A": 0, "B": 0, "C": 0, "miss": 0}
    for s in shots:
        cnt[s["zone"] or "miss"] += 1
    out = {"n": n, "points": sum(s["points"] for s in shots), "max": 5 * n, "count": cnt,
           "rate_a": None, "rate_kill": None, "mpi_x": None, "mpi_y": None, "mean_dev": None, "dir": None}
    if not n:
        return out
    xs = np.array([s["dx"] for s in shots], float)
    ys = np.array([s["dy"] for s in shots], float)
    mx, my = float(xs.mean()), float(ys.mean())
    out.update(rate_a=round(cnt["A"] / n, 3), rate_kill=round((cnt["A"] + cnt["B"]) / n, 3),
               mpi_x=round(mx, 1), mpi_y=round(my, 1), mean_dev=round(float(np.hypot(xs, ys).mean()), 1),
               dir=circles._direction(mx, my))
    return out


def advice(series, ex_id, real, sim):
    """series: abgeschlossene Serien, neueste zuerst."""
    ss = [s for s in series if s["exercise"] == ex_id and s["n_shots"]][:3]
    if not ss:
        return "Erste Serie auf dieser Übung."
    rates = [s["n_a"] / s["n_shots"] for s in ss]
    txt = ", ".join(f"{r * 100:.0f} %" for r in rates)
    if len(ss) >= 3 and all(r >= .9 for r in rates) and all(s["sim_m"] == ss[0]["sim_m"] for s in ss):
        nxt = [d for d in sim_options(get(ex_id), real) if d > ss[0]["sim_m"]]
        return f"A-Quote {txt} – sicher. " + (f"Nächster Schritt: {nxt[0]} m simuliert." if nxt
                                              else "Kleinster Maßstab erreicht – Zeitdruck/Anschlag variieren.")
    if any(r < .7 for r in rates):
        return f"A-Quote {txt} – Distanz halten, Haltepunkt/Abzug sauber, bis ≥ 90 % in 3 Serien."
    return f"A-Quote {txt} – halten, Ziel ≥ 90 % in 3 Serien."


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------
_K = 0.5522847498
PT = circles.PT
ZCOL = {"A": ((.78, .93, .78), (0, .5, 0)), "B": ((1, .9, .62), (.75, .5, 0))}


class _Page:
    def __init__(self):
        self.ops = []

    X = staticmethod(lambda mm: mm * PT)
    Y = staticmethod(lambda mm: (circles.PAGE_H - mm) * PT)

    def gray(self, g, stroke=False):
        self.ops.append(f"{g:.3f} {'G' if stroke else 'g'}")

    def rgb(self, c, stroke=False):
        self.ops.append(f"{c[0]:.3f} {c[1]:.3f} {c[2]:.3f} {'RG' if stroke else 'rg'}")

    def width(self, mm, dash=None):
        d = f"[{' '.join(f'{v * PT:.2f}' for v in dash)}] 0 d" if dash else "[] 0 d"
        self.ops.append(f"{mm * PT:.3f} w {d}")

    def path(self, pts, closed=True):
        s = f"{self.X(pts[0][0]):.3f} {self.Y(pts[0][1]):.3f} m "
        s += " ".join(f"{self.X(x):.3f} {self.Y(y):.3f} l" for x, y in pts[1:])
        self.ops.append(s + (" h" if closed else ""))

    def ellipse(self, cx, cy, rx, ry):
        a, b = rx * _K, ry * _K
        X, Y = self.X, self.Y
        segs = [((cx + rx, cy - b), (cx + a, cy - ry), (cx, cy - ry)),
                ((cx - a, cy - ry), (cx - rx, cy - b), (cx - rx, cy)),
                ((cx - rx, cy + b), (cx - a, cy + ry), (cx, cy + ry)),
                ((cx + a, cy + ry), (cx + rx, cy + b), (cx + rx, cy))]
        s = f"{X(cx + rx):.3f} {Y(cy):.3f} m "
        for seg in segs:
            s += " ".join(f"{X(x):.3f} {Y(y):.3f}" for x, y in seg) + " c "
        self.ops.append(s + "h")

    def text(self, x, y, s, size=10, bold=False, col=None):
        c = f"{col[0]} {col[1]} {col[2]} rg " if col else "0 g "
        s = s.replace("→", "->").replace("≥", ">=").replace("≤", "<=")
        self.ops.append(f"BT {c}/{'F2' if bold else 'F1'} {size} Tf {self.X(x):.2f} {self.Y(y):.2f} Td ({circles._esc(s)}) Tj ET")

    def line(self, x1, y1, x2, y2):
        self.path([(x1, y1), (x2, y2)], False)
        self.ops.append("S")


def _page_stream(ex, real, sim, style=None):
    st = style_norm(style)
    line, fill = _rgb(st["line"]), _rgb(st["fill"]) if st["fill_on"] else (1, 1, 1)
    lw = st["line_w"]
    k = scale(real, sim)
    pg = _Page()
    W = lambda pts: w2p(ex, k, pts)  # noqa: E731
    mm = lambda cm: cm * 10 * k      # noqa: E731
    # Eckmarken
    for i, (mx, my) in enumerate(circles.CORNERS_MM):
        pg.rgb((1, 0, 0))
        pg.ellipse(mx, my, 3, 3)
        pg.ops.append("f")
        pg.gray(0, True)
        pg.width(.2)
        pg.line(mx - 6, my, mx + 6, my)
        pg.line(mx, my - 6, mx, my + 6)
        pg.text(mx + (4 if mx < 105 else -8), my + (9 if my < 148 else -5), str(i + 1), 11, True)
    # Kopf
    pg.text(28, 27, f"LaserGun Fangschuss - {ex['title']}", 13, True)
    pg.text(28, 33, f"Maßstab 1:{1 / k:.3g}  |  real {real:g} m entspricht {sim:g} m  |  Zonen schematisch", 9.5)
    for i, t in enumerate(ex["tip"]):
        pg.text(28, 39 + i * 4.5, t, 8.5)
    # Zeichenfeld (Clip)
    x0, y0, x1, y1 = FRAME
    pg.ops.append("q")
    pg.path([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    pg.ops.append("W n")
    for s in ex["shapes"]:
        if s["t"] == "poly":
            shade = s["fill"] / 0.86 if st["fill_on"] else 1.0      # Ohren/Läufe etwas dunkler
            pg.rgb(tuple(max(0, min(1, c * shade)) for c in fill))
            pg.rgb(line, True)
            pg.width(lw)
            pg.path(W(s["pts"]))
            pg.ops.append("B")
        elif s["t"] == "ell":
            (cx, cy), = W([s["c"]])
            pg.gray(s["fill"])
            pg.ellipse(cx, cy, mm(s["r"][0]), mm(s["r"][1]))
            pg.ops.append("f")
        elif s["t"] == "pl":
            if s["dash"]:
                pg.gray(s["gray"], True)
                pg.width(s["w"], s["dash"])
            else:                                                     # Geweih, Gewaff, Pürzel
                pg.rgb(line, True)
                pg.width(max(s["w"], lw), None)
            pg.path(W(s["pts"]), False)
            pg.ops.append("S")
    for z in ex["zones"]:
        if z["id"] not in ZCOL:
            continue
        fill, stroke = ZCOL[z["id"]]
        pg.rgb(fill)
        pg.rgb(stroke, True)
        pg.width(max(.35, lw * .6))
        if z["shape"] == "ell":
            (cx, cy), = W([z["c"]])
            pg.ellipse(cx, cy, mm(z["r"][0]), mm(z["r"][1]))
        else:
            pg.path(W(z["pts"]))
        pg.ops.append("B")
    # Haltepunkt-Kreuz in A
    (cx, cy), = W([a_center(ex)])
    r = max(1.2, min(4, a_min_mm(ex, k) / 4))
    pg.gray(0, True)
    pg.width(.15)
    pg.line(cx - r, cy, cx + r, cy)
    pg.line(cx, cy - r, cx, cy + r)
    for z in ex["zones"]:
        if z["id"] in ZCOL:
            pts = W(_zone_pts(z, 24))
            lx, ly = max(p[0] for p in pts) + 1.2, sum(p[1] for p in pts) / len(pts) + 1.3
            if x0 < lx < x1 - 4:
                pg.text(lx, ly, z["id"], 8, True, ZCOL[z["id"]][1])
    for label, pos in ex.get("notes", []):
        (lx, ly), = W([pos])
        pg.text(lx, ly + 1, label, 7)
    pg.ops.append("Q")
    pg.gray(.5, True)
    pg.width(.2, (1, 1))
    pg.path([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    pg.ops.append("S")
    # Legende
    leg = [f"{z['id']} {z['label']} ({POINTS[z['id']]} P.)" for z in ex["zones"] if z["id"] in ZCOL]
    leg.append("Übriges Wild 0 P. (kein Fangschuss) - außerhalb = Fehlschuss")
    for i, t in enumerate(leg):
        pg.text(22, 253 + i * 4, t, 8.5, i < len(leg) - 1, ZCOL[t[0]][1] if t[0] in ZCOL and i < len(leg) - 1 else None)
    # Kontrolllinie
    pg.gray(0, True)
    pg.width(.3)
    pg.line(55, 268, 155, 268)
    for x in (55, 155):
        pg.line(x, 265, x, 271)
    for x in range(65, 155, 10):
        pg.line(x, 266.5, x, 269.5)
    pg.text(55, 275, "Kontrolllinie 100 mm - nachmessen. Drucken mit 100 % / 'Tatsächliche Größe'.", 8)
    return "\n".join(pg.ops).encode("cp1252")


def pdf(ex_ids, real, sim, style=None):
    """Eine Seite je Übung, jeweils mit der wirksamen Sim-Distanz (eff_sim, steht im Seitenkopf)."""
    pages = []
    for e in ex_ids:
        s_eff = eff_sim(get(e), real, sim)
        if s_eff is not None:
            pages.append(_page_stream(get(e), real, s_eff, style))
    if not pages:
        raise ValueError("Bei diesem Maßstab passt die Übung nicht aufs Blatt – größere simulierte Distanz.")
    objs, page_ids, nid = {}, [], 5
    for body in pages:
        cid, pid = nid, nid + 1
        nid += 2
        objs[cid] = b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream"
        objs[pid] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {circles.PAGE_W * PT:.2f} {circles.PAGE_H * PT:.2f}] "
                     f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {cid} 0 R >>").encode()
        page_ids.append(pid)
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[2] = f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] >>".encode()
    objs[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    objs[4] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    out, offs = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), {}
    for i in sorted(objs):
        offs[i] = len(out)
        out += b"%d 0 obj\n" % i + objs[i] + b"\nendobj\n"
    xref, n = len(out), max(objs) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % n
    for i in range(1, n):
        out += b"%010d 00000 n \n" % offs[i]
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (n, xref)
    return bytes(out)
