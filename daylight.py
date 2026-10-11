# Copyright (C) 2026 Robert Backhaus
# SPDX-License-Identifier: GPL-3.0-or-later
"""Experimenteller Tageslicht-Detektor (Erkennungsart ``experimental``).

Ziel: Laserimpulse auf hellen, auch weißen Scheiben bei normaler Raumbeleuchtung erkennen, mit normalen USB- und Laptop-Webcams. Die
Kamera regelt Belichtung und Weißabgleich oft selbst; der Detektor setzt nicht voraus, dass sich beides festlegen lässt, sondern
arbeitet mit dem Bild, das die Kamera liefert. Eigenständig implementiert; ShootOFF dient nur als technische Referenz.

Verfahren (je Bild):
 1. Hintergrundmodell: gleitende Helligkeits- und Rötungsreferenz pro Pixel (an Kandidaten nur langsam gelernt) und ein gleitender
    Rauschwert pro Pixel; dazu eine Langzeit-Referenz, damit eine hinter einem bewegten Gegenstand wieder sichtbare Scheibe nicht als
    neuer Lichtpunkt zählt.
 2. Belichtungsausgleich: Ändert die Kamera ihre Helligkeit gleichmäßig (Autobelichtung), wird die Referenz mitskaliert.
 3. Dynamische Schwelle je Pixel: ``max(Schwelle * MIN_T_FRAC, NOISE_K * Rauschen)`` statt einer festen Rot- oder Helligkeitsschwelle.
 4. Kandidaten aus drei Kanälen: Helligkeitsanstieg, Rötungsanstieg und „neu gesättigt“ (ein Pixel wird weiß, das vorher nicht
    weiß war – auch wenn der Helligkeitsanstieg klein ist, etwa weißer Punkt auf heller Scheibe).
 5. Bewegungs- und Lichtwechselunterdrückung: Verändert sich ein großer Bildanteil oder die gesamte Helligkeit sprunghaft, wird das Bild
    nicht ausgewertet und die Referenz neu gelernt.
 6. Clusteranalyse: Größe (kleine Punkte streng, größere nur wenn rund und dicht), Dichte im Umgebungsrechteck, Elongation aus den
    Momenten, Löcher im gesättigten Kern zählen mit, ruhige Umgebung.
 7. Überbelichtungsdiagnose: Anteil nahezu weißer Pixel im Zielbereich, mit Hinweis.

Grenzen: Sieht die Kamera den Impuls nicht (zu kurz, zu schwach), kann Software ihn nicht erkennen. Auf einer bereits vollständig weißen,
überbelichteten Fläche gibt es keinen Anstieg mehr. Eine kleine Spiegelung ohne gleichzeitigen Lichtwechsel ist von einem Laserpunkt nicht
zu unterscheiden. Alle Zahlen unten sind Anfangswerte; gemessen wird mit framelab.py an echten Aufnahmen."""
import cv2
import numpy as np

ALPHA = 0.06            # Lernrate des Hintergrunds
NOISE_ALPHA = 0.05      # Lernrate des Rauschwerts
NOISE_K = 5.0           # Schwelle mindestens so viele Rauschwerte über dem Hintergrund
MIN_T_FRAC = 0.35       # …und mindestens so viel von der eingestellten Schwelle (Standard 45 → ca. 16 Stufen)
MIN_T_ABS = 8.0         # absolute Untergrenze der Schwelle
GLOBAL_FRAC = 0.25      # mehr als ein Viertel der Pixel im Kandidatenfeld: das ganze Bild hat sich geändert (Lichtwechsel)
SLOW = 0.15             # an Kandidaten lernt der Hintergrund mit diesem Bruchteil der Lernrate (bleibende Änderungen werden aufgenommen)
LT_ALPHA = 0.005        # Lernrate der Langzeit-Referenz (nur an Pixeln, die gerade ruhig sind)
LT_FRAC = 0.5           # ein Kandidat muss auch so viel über der Langzeit-Referenz liegen (wieder freigegebene Scheibe ist kein Impuls)
WORK_WIDTH = 640        # Arbeitsbreite; größere Bilder werden verkleinert (Rechenzeit, weniger Rauschen)
RATIO_LIGHT = (0.8, 1.25)   # gesamte Helligkeit ändert sich so stark in einem Bild: Lichtwechsel statt Autobelichtung
SAT = 250               # ab diesem Wert gilt ein Pixel als gesättigt
SAT_BG = 241            # „neu gesättigt“ nur, wenn der Hintergrund höchstens so hell war (sonst reicht das Rauschen)
SAT_D_FRAC = 0.5        # „neu gesättigt“ zählt nur, wenn der Helligkeitsanstieg wenigstens so viel der Schwelle erreicht (Rauschen an der Sättigungsgrenze)
TAIL_STEP = 2           # zur Schätzung der Rauschspitzen jeden n-ten Pixel in Zeile und Spalte auswerten
TAIL_Q = 99.8           # Perzentil des Helligkeitsanstiegs im Bild: die Rauschspitzen (ein Laserpunkt ist viel kleiner und stört es nicht)
TAIL_K = 3.0            # Schwelle mindestens so viele Rauschspitzen hoch (starkes, ungleichmäßiges Bildrauschen, zum Beispiel flackerndes Licht)
HOLD_MAX = 246.0        # „neu gesättigt“ nur, wenn der Pixel (samt Umgebung) zuletzt höchstens so hell war: ein flackernder heller Bereich ist nichts Neues
HOLD_DECAY = 0.15       # so viele Helligkeitsstufen je Bild fällt das gemerkte Maximum (255 → 246 in etwa 2 s)
SAT_ALL = 245           # alle Kanäle ≥ SAT_ALL: Pixel ist weiß (Überbelichtungsdiagnose)
SMALL_MAX = 0.0015      # größte Fläche eines „kleinen“ Punktes (Anteil der Bildfläche)
LARGE_MAX = 0.004       # größte Fläche überhaupt
SMALL = {"fill": 0.40, "elong": 3.0}     # Dichte im Umgebungsrechteck, Elongation (Größen-/Achsenverhältnis)
LARGE = {"fill": 0.55, "elong": 1.8}
ISOLATION = 0.5         # Änderung im Umfeld höchstens so stark wie diese Schwellenfraktion
OVEREXPOSED_WARN = 0.2  # ab diesem Anteil weißer Pixel im Zielbereich gibt es den Hinweis
OVEREXPOSED_EVERY = 5   # Überbelichtung nur jedes n-te Bild bestimmen


def white_fraction(frame, region=None):
    """Anteil nahezu weißer (überbelichteter) Pixel im Bereich (x0, y0, x1, y1 normiert; None = ganzes Bild). Jeder 4. Pixel."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = region or (0.0, 0.0, 1.0, 1.0)
    part = frame[int(y0 * h):max(int(y0 * h) + 1, int(y1 * h)):4, int(x0 * w):max(int(x0 * w) + 1, int(x1 * w)):4]
    if part.size == 0:
        return None
    return float((part.min(axis=2) >= SAT_ALL).mean())


class DaylightDetector:
    def __init__(self):
        self.region = None          # Zielbereich (x0, y0, x1, y1) normiert; None = ganzes Bild
        self.trace = None           # Diagnose: Liste, in die jeder Treffer mit seinem Erkennungsweg geschrieben wird (None = aus)
        self.reset()

    def reset(self):
        self.bg = None              # Hintergrund Helligkeit (float32, Arbeitsauflösung)
        self.bgr = None             # Hintergrund Rötung
        self.bgraw = None           # Hintergrund der ungeglätteten Helligkeit (für „neu gesättigt“)
        self.lt = None              # Langzeit-Referenz der Helligkeit
        self.hold = None            # gemerktes, langsam fallendes Helligkeitsmaximum pro Pixel (samt Umgebung)
        self.noise = None           # Rauschwert pro Pixel
        self.rejected = None        # (Grund, Fläche, Breite, Höhe) des zuletzt verworfenen Kandidaten
        self.overexposed = None     # geglätteter Anteil weißer Pixel im Zielbereich (0..1) oder None
        self.frames = 0
        self._last_size = (3, 3)

    # --- Hinweis für die Anzeige -------------------------------------------------------------------------------------------
    def overexposure_note(self):
        if self.overexposed is None or self.overexposed < OVEREXPOSED_WARN:
            return ""
        return (f"{self.overexposed * 100:.0f} % des Zielbereichs sind überbelichtet (weiß) – ein Laserpunkt ist dort nicht zu erkennen. "
                "Kamera dunkler einstellen oder die Scheibe weniger stark beleuchten.")

    def _measure_overexposure(self, frame):
        white = white_fraction(frame, self.region)
        if white is not None:
            self.overexposed = white if self.overexposed is None else 0.7 * self.overexposed + 0.3 * white

    # --- Auswertung eines Bildes -----------------------------------------------------------------------------------------------
    def step(self, frame, threshold, min_area, armed=True):
        """Ein Bild auswerten. Rückgabe (peak, hit) wie Detector.step: peak = größte Abweichung vom Hintergrund (None beim ersten
        Bild), hit = (x, y, peak) in Pixeln des Originalbildes oder None."""
        self.rejected = None
        H, W = frame.shape[:2]
        if self.frames % OVEREXPOSED_EVERY == 0:
            self._measure_overexposure(frame)
        self.frames += 1
        s = max(1, int(round(W / WORK_WIDTH)))                  # bei großen Bildern verkleinert arbeiten (Rechenzeit, Rauschen)
        work = frame if s == 1 else cv2.resize(frame, (W // s, H // s), interpolation=cv2.INTER_AREA)
        b, g, r = cv2.split(work)
        raw = cv2.max(cv2.max(b, g), r)
        v = cv2.GaussianBlur(raw, (3, 3), 0).astype(np.float32)
        red = cv2.GaussianBlur(cv2.subtract(r, cv2.max(g, b)), (3, 3), 0).astype(np.float32)
        rawf = raw.astype(np.float32)
        if self.bg is None or self.bg.shape != v.shape:
            self.bg, self.bgr, self.noise = v.copy(), red.copy(), np.full(v.shape, 2.0, np.float32)
            self.bgraw, self.lt = rawf.copy(), v.copy()
            self.hold = rawf.copy()
            return None, None
        # Belichtungsausgleich: gleichmäßige Helligkeitsänderung der Kamera (Autobelichtung) in die Referenz übernehmen
        vs, bs = v[::8, ::8], self.bg[::8, ::8]
        mid = (bs > 25) & (bs < 247) & (vs < 252)               # ungesättigte Pixel als Maß für die Belichtungsänderung
        ratio = float(np.median(vs[mid] / bs[mid])) if int(mid.sum()) > 100 else 1.0
        light = not (RATIO_LIGHT[0] <= ratio <= RATIO_LIGHT[1])
        if not light and abs(ratio - 1.0) > 0.01:
            self.bg = np.clip(self.bg * ratio, 0, 255)
            self.bgraw = np.clip(self.bgraw * ratio, 0, 255)
            self.lt = np.clip(self.lt * ratio, 0, 255)
        d = v - self.bg
        dr = red - self.bgr
        t = np.maximum(max(threshold * MIN_T_FRAC, MIN_T_ABS), NOISE_K * self.noise)
        t_red = t
        k = int(d[::TAIL_STEP, ::TAIL_STEP].size * TAIL_Q / 100.0)
        tail = float(np.partition(d[::TAIL_STEP, ::TAIL_STEP].ravel(), k)[k])               # Rauschspitzen dieses Bildes (Helligkeit)
        tail_red = float(np.partition(dr[::TAIL_STEP, ::TAIL_STEP].ravel(), k)[k])         # … und der Rötung (Farbrauschen)
        # nie über der eingestellten Schwelle: Bewegung im Bild (große Änderungen) soll die Schwelle nicht für alles anheben
        t = np.maximum(t, min(TAIL_K * tail, float(threshold)))
        t_red = np.maximum(t_red, min(TAIL_K * tail_red, float(threshold)))
        above_lt = (v - self.lt) >= LT_FRAC * t
        sat_new = (raw >= SAT) & (self.bgraw <= SAT_BG) & (self.lt <= SAT_BG + 4) & (d >= SAT_D_FRAC * t) & (self.hold <= HOLD_MAX)
        # Rötung nur zusammen mit gleichbleibender oder steigender Helligkeit: ein roter Gegenstand, der dunkler ist als die Scheibe, ist
        # kein Lichtimpuls (ein Laserpunkt macht die Stelle nie dunkler)
        ch_bright, ch_red = (d >= t) & above_lt, (dr >= t_red) & (d >= -0.25 * t)
        cand = ch_bright | ch_red | sat_new
        peak = int(min(255, max(0.0, float(d.max()), float(dr.max()))))
        n_cand = int(np.count_nonzero(cand))
        if light or n_cand > GLOBAL_FRAC * cand.size:
            self.rejected = ("Lichtwechsel" if light else "großflächige Änderung", n_cand, 0, 0)
            self.bg, self.bgr, self.bgraw, self.lt = v.copy(), red.copy(), rawf.copy(), v.copy()    # neue Beleuchtung: neu lernen
            return peak, None
        hit = self._cluster(cand, d, dr, t, raw, threshold, min_area, s) if armed else None
        trace = None
        if hit is not None and self.trace is not None:          # Zustand vor dem Lernen festhalten
            trace = self._trace(hit, s, d, dr, t, v, raw, ch_bright, ch_red, sat_new)
        # Hintergrund lernen. An Kandidaten nur langsam: ein Laserpunkt soll nicht zum Hintergrund werden, eine bleibende Änderung
        # (stehender Gegenstand) aber nach einiger Zeit schon. Ein gemeldeter Treffer wird sofort aufgenommen, damit eine bleibende
        # Spiegelung nur einmal zählt; wird es dort wieder dunkler, folgt der Hintergrund sofort.
        keep = cv2.dilate(cand.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
        rate = ALPHA * (1.0 - keep + SLOW * keep)
        if hit is not None:
            x, y = int(hit[0] / s), int(hit[1] / s)
            rad = max(3, int(max(self._last_size) / 2) + 2)
            rate[max(0, y - rad):y + rad + 1, max(0, x - rad):x + rad + 1] = 1.0
        down = d < -t                                           # dunkler als der Hintergrund: sofort nachführen
        rate = np.where(down, 1.0, rate)
        self.bg += rate * (v - self.bg)
        self.bgr += rate * (red - self.bgr)
        self.bgraw += rate * (rawf - self.bgraw)
        self.lt += LT_ALPHA * (v - self.lt) * (np.abs(d) < t)
        self.hold = np.maximum(cv2.dilate(rawf, np.ones((5, 5), np.uint8)), self.hold - HOLD_DECAY)
        free = 1.0 - keep
        self.noise += NOISE_ALPHA * (np.clip(np.abs(d), 0.5, 20.0) - self.noise) * free
        if trace is not None:
            x, y = trace.pop("_xy")
            trace["bg_nachher"] = round(float(self.bg[y, x]), 1)
            self.trace.append(trace)
        return peak, hit

    def _trace(self, hit, s, d, dr, t, v, raw, ch_bright, ch_red, sat_new):
        """Diagnose zu einem Treffer: welche Kandidatenwege ihn tragen, Schwelle, Hintergrund, gesättigte Umgebung."""
        h, w = v.shape
        x, y = min(w - 1, max(0, int(round(hit[0] / s)))), min(h - 1, max(0, int(round(hit[1] / s))))
        rad = max(3, int(max(self._last_size)))
        y0, y1, x0, x1 = max(0, y - rad), min(h, y + rad + 1), max(0, x - rad), min(w, x + rad + 1)
        win = (slice(y0, y1), slice(x0, x1))
        return {"_xy": (x, y), "x": x * s, "y": y * s, "peak": hit[2], "groesse": tuple(int(q) for q in self._last_size),
                "d": round(float(d[win].max()), 1), "dr": round(float(dr[win].max()), 1), "schwelle": round(float(t[y, x]), 1),
                "rauschen": round(float(self.noise[y, x]), 2), "wert": int(raw[win].max()), "bg_vorher": round(float(self.bg[y, x]), 1),
                "pixel_hell": int(ch_bright[win].sum()), "pixel_rot": int(ch_red[win].sum()), "pixel_neu_gesaettigt": int(sat_new[win].sum()),
                "gesaettigt_umgebung": round(float((raw[win] >= SAT).mean()), 2)}

    def _cluster(self, cand, d, dr, t, raw, threshold, min_area, s):
        h, w = cand.shape
        mask = cv2.morphologyEx(cand.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, labels, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if n <= 1:
            return None
        score = np.maximum(d, dr)
        small_max, large_max = SMALL_MAX * h * w, LARGE_MAX * h * w
        big = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] > large_max]            # großflächige Änderungen (Bewegung, Gegenstände)
        near_big = None
        if big:                                                 # Reste und Ausläufer daneben sind keine Laserpunkte
            near_big = cv2.dilate(np.isin(labels, big).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
        floor = max(threshold * MIN_T_FRAC, MIN_T_ABS)
        best = None
        for i in 1 + np.argsort(-stats[1:, cv2.CC_STAT_AREA], kind="stable"):
            area = int(stats[i, cv2.CC_STAT_AREA])
            if area < max(1, min_area // (s * s)):
                break
            x, y, bw, bh = (int(q) for q in stats[i, :4])
            sel = labels[y:y + bh, x:x + bw] == i
            if i in big:
                self.rejected = ("zu groß", area, bw * s, bh * s)
                continue
            if near_big is not None and bool(near_big[y:y + bh, x:x + bw][sel].any()):
                self.rejected = ("am Rand einer großen Änderung", area, bw * s, bh * s)
                continue
            full, elong = self._shape(sel, area)
            rule = SMALL if full <= small_max else LARGE if full <= large_max else None
            if rule is None:
                self.rejected = ("zu groß", area, bw * s, bh * s)
                continue
            if full < rule["fill"] * bw * bh or elong > rule["elong"]:
                self.rejected = ("keine runde, dichte Form", area, bw * s, bh * s)
                continue
            pad = max(3, bw, bh)
            y0, y1, x0, x1 = max(0, y - pad), min(h, y + bh + pad), max(0, x - pad), min(w, x + bw + pad)
            outer = (y1 - y0) * (x1 - x0) - bw * bh
            ring = float(np.maximum(score[y0:y1, x0:x1], 0).sum() - np.maximum(score[y:y + bh, x:x + bw], 0).sum())
            if outer > 0 and ring / outer >= ISOLATION * floor:
                self.rejected = ("Umgebung ändert sich auch", area, bw * s, bh * s)
                continue
            wgt = np.maximum(score[y:y + bh, x:x + bw], 0) * sel
            m = float(wgt.sum())
            if m > 0:
                ys, xs = np.mgrid[0:bh, 0:bw]
                cx, cy = x + float((wgt * xs).sum() / m), y + float((wgt * ys).sum() / m)
            else:
                cx, cy = float(cents[i][0]), float(cents[i][1])
            pk = int(min(255, max(0.0, float(score[y:y + bh, x:x + bw][sel].max()))))
            self._last_size = (bw, bh)
            best = ((cx + 0.5) * s - 0.5, (cy + 0.5) * s - 0.5, pk)      # zurück ins Originalbild (Pixelmitte)
            break
        return best

    @staticmethod
    def _shape(sel, area):
        """(Fläche einschließlich Löchern, Elongation) eines Kandidaten."""
        sel8 = sel.astype(np.uint8)
        cnts, _ = cv2.findContours(sel8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if cnts:
            filled = np.zeros(sel8.shape, np.uint8)
            cv2.drawContours(filled, cnts, -1, 1, thickness=-1)
            full = max(area, int(filled.sum()))
        else:
            full = area
        m = cv2.moments(sel8, binaryImage=True)
        mu20, mu02, mu11 = m["mu20"] / max(m["m00"], 1), m["mu02"] / max(m["m00"], 1), m["mu11"] / max(m["m00"], 1)
        common = np.sqrt(max(0.0, (mu20 - mu02) ** 2 / 4 + mu11 ** 2))
        l1, l2 = (mu20 + mu02) / 2 + common, (mu20 + mu02) / 2 - common
        elong = float(np.sqrt(max(l1, 1e-6) / max(l2, 0.08)))                  # 0,08: Rundung kleiner Punkte (1 Pixel breit)
        return full, elong
