# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Distanzsimulation: Kreisstufen, Papier-Homographie (mm), Druck-PDF, Auswertung, Empfehlung.

Skalierung: Ø_real = Ø_sim × (real / sim)
Papier: A4 hochkant, Eckmarken 1–4 an CORNERS_MM, Kreis in CENTER_MM.
Treffer-Koordinaten: mm relativ zur Kreismitte, x rechts +, y hoch +.
"""
import math

import cv2
import numpy as np

STAGES = [150, 120, 100, 80, 70, 60, 50]      # Ø in mm auf simulierter Distanz
REAL_DISTS = [3, 5, 7]
SIM_DISTS = [10, 15, 25]
PAGE_W, PAGE_H = 210.0, 297.0
CORNERS_MM = [(15.0, 15.0), (195.0, 15.0), (195.0, 282.0), (15.0, 282.0)]  # 1 OL, 2 OR, 3 UR, 4 UL
CENTER_MM = (105.0, 148.5)
MIN_CIRCLE_PX = 10          # darunter ist die Stufe mit dieser Kamera/Distanz nicht auswertbar
MIN_QUAD_AREA_PX = 4.0       # Fläche des Eckenvierecks im Bild, darunter gilt die Kalibrierung als entartet

# Empfehlungslogik
UP_RATE, UP_SERIES, UP_MIN_SHOTS = 0.85, 3, 60
DOWN_RATE, DOWN_SERIES = 0.60, 2


def config():
    return {"stages": STAGES, "real": REAL_DISTS, "sim": SIM_DISTS,
            "min_px": MIN_CIRCLE_PX, "up_rate": UP_RATE, "up_series": UP_SERIES,
            "up_min_shots": UP_MIN_SHOTS, "down_rate": DOWN_RATE, "down_series": DOWN_SERIES}


def clamp_stage(stage):
    return max(0, min(len(STAGES) - 1, int(stage)))


def d_real(stage, real, sim):
    return STAGES[clamp_stage(stage)] * float(real) / float(sim)


def r_eff(stage, real, sim, caliber=9.0, cal_on=True):
    """Trefferradius real: Kreisradius + halbes Kaliber (Loch berührt Linie), beides skaliert."""
    r = d_real(stage, real, sim) / 2
    if cal_on:
        r += float(caliber) / 2 * float(real) / float(sim)
    return r


# ---------------------------------------------------------------------------
# Geometrie
# ---------------------------------------------------------------------------
class PaperGeometry:
    """Homographie Kamerabild (normalisiert 0..1) <-> Papier-mm."""

    def __init__(self, corners_norm, fw, fh):
        if len(corners_norm) != 4:
            raise ValueError("Genau 4 Eckpunkte nötig.")
        self.fw, self.fh = int(fw), int(fh)
        self.corners = [[float(x), float(y)] for x, y in corners_norm]
        px = np.float32([[x * self.fw, y * self.fh] for x, y in self.corners])
        if not np.isfinite(px).all():
            raise ValueError("Eckpunkte müssen endliche Zahlen sein.")
        if not cv2.isContourConvex(px.reshape(-1, 1, 2)):
            raise ValueError("Ecken ergeben kein konvexes Viereck – Reihenfolge 1→2→3→4 prüfen.")
        if abs(cv2.contourArea(px.reshape(-1, 1, 2))) < MIN_QUAD_AREA_PX:
            raise ValueError("Die vier Ecken liegen zu eng beieinander oder auf einer Linie.")
        try:
            self.H = cv2.getPerspectiveTransform(px, np.float32(CORNERS_MM))
            self.Hi = np.linalg.inv(self.H)
        except (cv2.error, np.linalg.LinAlgError) as e:
            raise ValueError("Ecken ergeben keine gültige Abbildung.") from e
        if not (np.isfinite(self.H).all() and np.isfinite(self.Hi).all()):
            raise ValueError("Ecken ergeben keine gültige Abbildung.")

    def to_mm(self, nx, ny):
        p = cv2.perspectiveTransform(np.float32([[[nx * self.fw, ny * self.fh]]]), self.H)[0, 0]
        return float(p[0] - CENTER_MM[0]), float(CENTER_MM[1] - p[1])

    def _to_px(self, pts_mm):
        a = np.float32(pts_mm).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(a, self.Hi).reshape(-1, 2)

    def to_norm(self, pts_mm):
        return [[round(float(x) / self.fw, 5), round(float(y) / self.fh, 5)] for x, y in self._to_px(pts_mm)]

    def px_per_mm(self):
        cx, cy = CENTER_MM
        c, ex, ey = self._to_px([(cx, cy), (cx + 1, cy), (cx, cy + 1)])
        return float((np.linalg.norm(ex - c) + np.linalg.norm(ey - c)) / 2)

    def circle_norm(self, r_mm, n=72):
        cx, cy = CENTER_MM
        return self.to_norm([(cx + r_mm * math.cos(2 * math.pi * k / n),
                              cy + r_mm * math.sin(2 * math.pi * k / n)) for k in range(n)])

    def check(self, stage, real, sim, caliber, cal_on):
        ppm = self.px_per_mm()
        d = d_real(stage, real, sim)
        cpx = d * ppm
        return {"mm_per_px": round(1 / ppm, 3) if ppm > 0 else None,
                "circle_px": round(cpx, 1), "d_real": round(d, 1),
                "r_eff": round(r_eff(stage, real, sim, caliber, cal_on), 2),
                "allowed": cpx >= MIN_CIRCLE_PX,
                "min_stage_ok": max([i for i in range(len(STAGES))
                                     if d_real(i, real, sim) * ppm >= MIN_CIRCLE_PX], default=None)}

    def geom(self, stage, real, sim, caliber, cal_on):
        return {"corners": self.corners,
                "center": self.to_norm([CENTER_MM])[0],
                "circle": self.circle_norm(d_real(stage, real, sim) / 2),
                "circle_eff": self.circle_norm(r_eff(stage, real, sim, caliber, cal_on))}


# ---------------------------------------------------------------------------
# Auswertung
# ---------------------------------------------------------------------------
def _direction(dx, dy):
    mag = math.hypot(dx, dy)
    if mag == 0:
        return "zentral"
    parts = []
    if abs(dx) >= 0.38 * mag:
        parts.append("rechts" if dx > 0 else "links")
    if abs(dy) >= 0.38 * mag:
        parts.append("hoch" if dy > 0 else "tief")
    return " ".join(parts)


def _hint(dx, dy, hand):
    """Typische Ursache der dominanten Ablage (Kurzwaffe, beidhändig)."""
    side = "Rechtshand" if hand != "L" else "Linkshand"
    xo = dx if hand != "L" else -dx          # >0 = weg von der Schusshand-Innenseite gespiegelt
    if abs(dy) >= abs(xo):
        if dy < 0:
            return "tief → Mucken / Abzug reißen. Abzug gleichmäßig durchziehen, Schussabgabe nicht erwarten."
        return "hoch → Nachdrücken mit dem Handballen oder Kopf/Visier wird zu früh angehoben."
    if xo < 0:
        return f"{'links' if hand != 'L' else 'rechts'} ({side}) → zu viel Finger im Abzug oder Schusshand drückt mit."
    return f"{'rechts' if hand != 'L' else 'links'} ({side}) → zu wenig Finger im Abzug oder Daumendruck."


def series_stats(shots, stage, real, sim, caliber, cal_on, hand="R"):
    n = len(shots)
    r_real = d_real(stage, real, sim) / 2
    out = {"n": n, "hits": sum(1 for s in shots if s["hit"]), "rate": None,
           "mpi_x": None, "mpi_y": None, "mean_dev": None, "tendency": None}
    if not n:
        return out
    xs = np.array([s["dx"] for s in shots], float)
    ys = np.array([s["dy"] for s in shots], float)
    mx, my = float(xs.mean()), float(ys.mean())
    out.update(rate=round(out["hits"] / n, 3), mpi_x=round(mx, 2), mpi_y=round(my, 2),
               mean_dev=round(float(np.hypot(xs, ys).mean()), 2))
    mag = math.hypot(mx, my)
    if n >= 2:
        se = math.sqrt((xs.var(ddof=1) + ys.var(ddof=1)) / 2 / n)
    else:
        se = float("inf")
    systematic = n >= 5 and mag >= 0.25 * r_real and mag >= 2 * se
    k = float(sim) / float(real)
    out["tendency"] = {"dir": _direction(mx, my), "mm": round(mag, 1), "sim_mm": round(mag * k, 0),
                       "systematic": bool(systematic),
                       "hint": _hint(mx, my, hand) if systematic else None}
    return out


def recommend(series, sim_m):
    """series: abgeschlossene Serien, neueste zuerst (dict mit stage, sim_m, n_shots, n_hits)."""
    ss = [s for s in series if int(s["sim_m"]) == int(sim_m) and s["n_shots"]]
    if not ss:
        return {"stage": 0, "action": "start",
                "text": f"Noch keine Serie auf {float(sim_m):g} m – Start mit Stufe 1 (Ø {STAGES[0] // 10} cm)."}
    cur = clamp_stage(ss[0]["stage"])
    same = [s for s in ss if s["stage"] == cur]
    rate = lambda s: s["n_hits"] / s["n_shots"]  # noqa: E731
    shots = sum(s["n_shots"] for s in same)
    rates = ", ".join(f"{rate(s) * 100:.0f} %" for s in same[:UP_SERIES])
    if len(same) >= UP_SERIES and all(rate(s) >= UP_RATE for s in same[:UP_SERIES]) and shots >= UP_MIN_SHOTS:
        if cur < len(STAGES) - 1:
            return {"stage": cur + 1, "action": "down",
                    "text": f"Kleiner: Stufe {cur + 2} (Ø {STAGES[cur + 1] / 10:g} cm). Letzte Serien {rates}, {shots} Schuss."}
        return {"stage": cur, "action": "max",
                "text": f"Kleinste Stufe gemeistert ({rates}). Nächster Schritt: größere simulierte Distanz."}
    if len(same) >= DOWN_SERIES and all(rate(s) < DOWN_RATE for s in same[:DOWN_SERIES]) and cur > 0:
        return {"stage": cur - 1, "action": "up",
                "text": f"Größer: Stufe {cur} (Ø {STAGES[cur - 1] / 10:g} cm). Letzte Serien {rates}."}
    need = []
    if shots < UP_MIN_SHOTS:
        need.append(f"{UP_MIN_SHOTS - shots} Schuss")
    return {"stage": cur, "action": "hold",
            "text": f"Stufe {cur + 1} halten (Ø {STAGES[cur] / 10:g} cm). Letzte: {rates}"
                    + (f" · bis Freigabe noch mind. {need[0]}" if need else "") + "."}


# ---------------------------------------------------------------------------
# PDF (ohne Zusatzpakete, A4, maßhaltig bei 100 % Druck)
# ---------------------------------------------------------------------------
PT = 72 / 25.4
_K = 0.5522847498


def _esc(s):
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _page_stream(stage, real, sim):
    ops = []
    X = lambda mm: mm * PT                  # noqa: E731
    Y = lambda mm: (PAGE_H - mm) * PT       # noqa: E731

    def text(x, y, s, size=10, font="F1"):
        ops.append(f"BT /{font} {size} Tf {X(x):.2f} {Y(y):.2f} Td ({_esc(s)}) Tj ET")

    def line(x1, y1, x2, y2):
        ops.append(f"{X(x1):.2f} {Y(y1):.2f} m {X(x2):.2f} {Y(y2):.2f} l S")

    def circle(cx, cy, r, op):
        c = r * _K
        pts = [(cx + r, cy), (cx + r, cy - c, cx + c, cy - r, cx, cy - r),
               (cx - c, cy - r, cx - r, cy - c, cx - r, cy),
               (cx - r, cy + c, cx - c, cy + r, cx, cy + r),
               (cx + c, cy + r, cx + r, cy + c, cx + r, cy)]
        s = f"{X(pts[0][0]):.3f} {Y(pts[0][1]):.3f} m "
        for p in pts[1:]:
            s += " ".join(f"{X(p[i]):.3f} {Y(p[i + 1]):.3f}" for i in (0, 2, 4)) + " c "
        ops.append(s + op)

    d = d_real(stage, real, sim)
    # Eckmarken
    for i, (mx, my) in enumerate(CORNERS_MM):
        ops.append("1 0 0 rg")
        circle(mx, my, 3.0, "f")
        ops.append("0 0 0 RG 0.2 w")
        line(mx - 6, my, mx + 6, my)
        line(mx, my - 6, mx, my + 6)
        ops.append("0 0 0 rg")
        text(mx + (4 if mx < 105 else -8), my + (9 if my < 148 else -5), str(i + 1), 11, "F2")
    # Kreis
    ops.append(f"0 0 0 RG {max(0.25, min(0.8, d / 40)) * PT:.3f} w")
    circle(CENTER_MM[0], CENTER_MM[1], d / 2, "S")
    # Beschriftung
    ops.append("0 0 0 rg")
    text(28, 30, f"LaserGun Distanzsimulation - Stufe {stage + 1} von {len(STAGES)}", 13, "F2")
    text(28, 37, f"Simuliert: Ø {STAGES[stage] / 10:g} cm auf {sim} m   |   Real: Ø {d:.1f} mm auf {real} m", 10)
    text(28, 43, "Ecken 1-4 in dieser Reihenfolge im Kamerabild anklicken.", 9)
    # Kontrolllinie
    ops.append(f"0 0 0 RG {0.3 * PT:.3f} w")
    line(55, 262, 155, 262)
    for x in (55, 155):
        line(x, 259, x, 265)
    for x in range(65, 155, 10):
        line(x, 260.5, x, 263.5)
    text(55, 270, "Kontrolllinie 100 mm - nachmessen. Drucken mit 100 % / 'Tatsächliche Größe'.", 8.5)
    return "\n".join(ops).encode("cp1252")


def pdf(real, sim, stages):
    """Mehrseitiges PDF, eine Seite je Stufe."""
    objs = {}
    n_pages = len(stages)
    page_ids, next_id = [], 5
    for st in stages:
        body = _page_stream(clamp_stage(st), real, sim)
        cid, pid = next_id, next_id + 1
        next_id += 2
        objs[cid] = b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream"
        objs[pid] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W * PT:.2f} {PAGE_H * PT:.2f}] "
                     f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {cid} 0 R >>").encode()
        page_ids.append(pid)
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[2] = (f"<< /Type /Pages /Count {n_pages} /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] >>").encode()
    objs[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    objs[4] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offs = {}
    for i in sorted(objs):
        offs[i] = len(out)
        out += b"%d 0 obj\n" % i + objs[i] + b"\nendobj\n"
    xref = len(out)
    n = max(objs) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % n
    for i in range(1, n):
        out += b"%010d 00000 n \n" % offs[i]
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (n, xref)
    return bytes(out)
