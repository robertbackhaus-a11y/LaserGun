# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reaktionstraining: Zufalls-Beep (z. B. 2–5 s), Zeit bis zum Lasertreffer, Zonen mit Strafzeit.

Zonen werden auf der echten Scheibe im Kamerabild aufgezogen (Polygone, normiert 0..1).
Klassen und Vorrang: A > C > D. Gesamtzeit je Schuss = Reaktionszeit + Strafzeit der Zone.
Voreinstellung wie VTAC-Scheibe: A +0 s, C +0,5 s, D +1,5 s; Fehlschuss +2,5 s (anpassbar).

Zeitmessung (alle Zeiten auf ``time.monotonic()``): Beginn des Startsignals (audio.Beeper) bis zum Zeitpunkt, zu dem die
Kamera das Bild mit dem Laserpunkt geliefert hat, abzüglich halber Belichtungszeit (Sollwert) und optionalem manuellem
Ausgleich. Das ist eine anwendungsseitige Zeitmessung, keine kalibrierte: Der Bildzeitpunkt ist der von cap.read(), nicht der
Belichtungszeitpunkt; Kamera-Puffer und Treiberlaufzeit sind nicht enthalten (siehe README, Abschnitt Reaktion).

Zusammenspiel der Threads: Der Trainingsablauf läuft in einem eigenen Thread; ``hit()`` wird vom Kamera-Thread aufgerufen.
Der gemeinsame Zustand (Phase, Startzeit, erster Treffer, Abbruch) liegt hinter einer Condition. Rückrufe (``on_shot``,
``on_done``) und das Abspielen des Tons laufen nie unter dieser Sperre – sonst könnte ein Treffer (Kamera-Thread, hält die
Sperre der Anwendung) den Ablauf (will diese Sperre) blockieren. Ob ein Treffer vor oder nach dem Startsignal liegt, entscheiden
die Zeitstempel, nicht die Reihenfolge, in der die Threads laufen.
"""
import logging
import random
import statistics
import threading
import time

log = logging.getLogger("lasergun.drill")

ZONES = ("A", "C", "D")
PEN_DEFAULT = {"A": 0.0, "C": 0.5, "D": 1.5, "miss": 2.5}
DISTANCES = [3, 5]
EDGE_EPS = 1e-9
AREA_MARGIN = 0.25      # Rand um die Zonen (Anteil der Zonenbreite/-höhe), innerhalb dessen ein Treffer vor dem Signal ein Fehlstart ist
AREA_MIN_MARGIN = 0.05  # …mindestens so viel (normierte Bildkoordinaten)


def hit_area(zones, margin=AREA_MARGIN, min_margin=AREA_MIN_MARGIN):
    """Zielbereich (x0, y0, x1, y1) in normierten Bildkoordinaten: das Rechteck um alle Zonen (bzw. Punkte) plus Rand
    (`margin` = Anteil der Breite/Höhe, mindestens `min_margin` des Bildes). Treffer außerhalb – meist Spiegelungen im Bild –
    zählen nicht. None, wenn es keine Zone gibt."""
    pts = [p for z in zones if len(z["points"]) >= 3 for p in z["points"]]
    if not pts:
        return None
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    mx, my = max(min_margin, margin * (x1 - x0)), max(min_margin, margin * (y1 - y0))
    return max(0.0, x0 - mx), max(0.0, y0 - my), min(1.0, x1 + mx), min(1.0, y1 + my)


def _on_segment(x, y, x1, y1, x2, y2):
    cross = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
    if abs(cross) > EDGE_EPS:
        return False
    return min(x1, x2) - EDGE_EPS <= x <= max(x1, x2) + EDGE_EPS and min(y1, y2) - EDGE_EPS <= y <= max(y1, y2) + EDGE_EPS


def in_poly(x, y, pts):
    """Punkt im Polygon; Punkte auf Kante oder Ecke zählen als innen."""
    inside, j = False, len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if _on_segment(x, y, xi, yi, xj, yj):
            return True
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def classify(zones, x, y):
    """Getroffene Zone ("A", "C", "D") oder None. Vorrang A vor C vor D, unabhängig von der Reihenfolge der Zonen."""
    for cls in ZONES:
        for z in zones:
            if z["cls"] == cls and len(z["points"]) >= 3 and in_poly(x, y, z["points"]):
                return cls
    return None


def stats(shots, pen=None):
    valid = [s for s in shots if not s.get("early")]
    rts = [s["rt"] for s in valid if s["rt"] is not None]
    cnt = {k: sum(1 for s in valid if (s["zone"] or "miss") == k) for k in ("A", "C", "D", "miss")}
    tot = [s["total"] for s in valid if s["total"] is not None]
    return {"n": len(valid), "early": sum(1 for s in shots if s.get("early")), "count": cnt,
            "mean_rt": round(statistics.mean(rts), 3) if rts else None,
            "median_rt": round(statistics.median(rts), 3) if rts else None,
            "best_rt": round(min(rts), 3) if rts else None,
            "sd_rt": round(statistics.stdev(rts), 3) if len(rts) >= 2 else None,
            "mean_total": round(statistics.mean(tot), 3) if tot else None,
            "sum_total": round(sum(tot), 2) if tot else None,
            "rate_a": round(cnt["A"] / len(valid), 3) if valid else None}


class Drill:
    """Ein Reaktionstraining (Serie von Runden). ``start()`` startet den Ablaufthread, ``hit()`` meldet Treffer,
    ``stop()`` bricht ab. ``on_shot(schuss)`` je Runde und ``on_done(vollständig)`` am Ende laufen im Ablaufthread."""

    def __init__(self, cfg, beeper, on_shot, on_done, exposure_s=0.0, clock=time.monotonic, rng=None):
        self.cfg, self.beeper = cfg, beeper
        self.on_shot, self.on_done = on_shot, on_done
        self.comp = exposure_s / 2 + cfg["comp_ms"] / 1000.0
        self.clock = clock
        self.rng = rng or random.uniform
        self.shots = []                          # nur vom Ablaufthread beschrieben
        self.error = None                        # Grund eines Abbruchs durch einen Fehler (z. B. kein Ton)
        # Treffer außerhalb zählen vor dem Signal nicht (Spiegelungen); die Anwendung gibt den Bereich nach ihren Einstellungen
        # vor (cfg["area"], None = aus), ohne Angabe gelten die Standardwerte
        self.area = (tuple(cfg["area"]) if cfg["area"] else None) if "area" in cfg else hit_area(cfg["zones"])
        self._cv = threading.Condition()
        self._phase = "pause"                    # pause · wait · live · done
        self._round = 0                          # abgeschlossene Runden
        self._stopped = False
        self._t_beep = None
        self._queue = []                         # Treffer, die vor dem bekannten Startsignal eintrafen: (Zeit, Treffer)
        self._first = None                       # erster gültiger Treffer nach dem Startsignal
        self._early = None                       # Treffer vor dem Startsignal (Fehlstart)
        self.thread = threading.Thread(target=self._run, daemon=True, name="lasergun-drill")

    # --- Steuerung ---------------------------------------------------------------------------------------------
    def start(self):
        self.thread.start()

    def stop(self):
        with self._cv:
            self._stopped = True
            self._cv.notify_all()
        try:
            self.beeper.stop()                   # laufenden Ton beenden – nicht unter der Sperre
        except Exception:  # noqa: BLE001
            log.debug("Ton konnte nicht gestoppt werden", exc_info=True)

    @property
    def phase(self):
        with self._cv:
            return self._phase

    # --- Kamera-Thread -----------------------------------------------------------------------------------------
    def hit(self, h):
        """Treffer aus dem Kamera-Thread. ``h["t"]`` ist der Bildzeitpunkt (time.monotonic); fehlt er, gilt jetzt.
        Rückgabe True, wenn der Treffer zu diesem Training gehört (auch ein überzähliger in derselben Runde), False, wenn
        gerade keine Runde läuft (Pause, Ende) – der Treffer ist dann ein gewöhnlicher Testtreffer."""
        t = h.get("t")
        if t is None:
            t = self.clock()
        inside = self._inside(h)
        with self._cv:
            if self._stopped:
                return False
            if self._phase == "wait":
                if not inside:
                    return False                 # außerhalb des Zielbereichs (Spiegelung): kein Fehlstart, nur Testtreffer
                self._queue.append((t, h))       # ob vor oder nach dem Signal, steht erst fest, wenn dessen Zeit bekannt ist
                self._cv.notify_all()
                return True
            if self._phase == "live":
                if t < self._t_beep:
                    if not inside:
                        return False             # Bild vor dem Signal, außerhalb des Zielbereichs: wie oben
                    if self._early is None:
                        self._early = h
                elif self._first is None:
                    self._first = h
                self._cv.notify_all()
                return True
            return False

    def _inside(self, h):
        a = self.area
        return a is None or (a[0] <= h["x"] <= a[2] and a[1] <= h["y"] <= a[3])

    # --- Ablaufthread ------------------------------------------------------------------------------------------
    def _set(self, phase):
        with self._cv:
            self._phase = phase
            self._queue.clear()
            self._first = self._early = None

    def _sleep(self, seconds):
        """Warten; True, wenn währenddessen abgebrochen wurde."""
        with self._cv:
            self._cv.wait_for(lambda: self._stopped, timeout=max(0.0, seconds))
            return self._stopped

    def _record(self, s):
        self.shots.append(s)
        try:
            self.on_shot(s)
        except Exception:  # noqa: BLE001
            log.exception("Schuss konnte nicht verarbeitet werden")

    def _early_shot(self, h, delay):
        return {"idx": self._round + 1, "ts": h["ts"], "delay": round(delay, 2), "rt": None,
                "zone": classify(self.cfg["zones"], h["x"], h["y"]), "penalty": None, "total": None,
                "x": h["x"], "y": h["y"], "early": True, "label": "Fehlstart – Runde wird wiederholt"}

    def _run(self):
        c = self.cfg
        early_in_row = 0
        try:
            while self._round < c["n"]:
                self._set("pause")
                if self._sleep(c["pause"] if self.shots else c.get("lead", 2.0)):
                    break
                delay = self.rng(c["dmin"], c["dmax"])
                with self._cv:
                    if self._stopped:
                        break
                    self._phase = "wait"
                    self._cv.wait_for(lambda: self._stopped or self._queue, timeout=delay)
                    if self._stopped:
                        break
                    waiting = list(self._queue)
                if waiting:                                          # Schuss vor dem Signal
                    self._set("pause")
                    self._record(self._early_shot(waiting[0][1], delay))
                    early_in_row += 1
                    if early_in_row >= 3 and self._sleep(2.0):
                        break
                    continue
                early_in_row = 0
                t_beep = self.beeper.beep()                          # nicht unter der Sperre; Treffer landen währenddessen in der Warteschlange
                if t_beep is None:
                    with self._cv:
                        aborted = self._stopped
                    if not aborted:                                  # bei einem Abbruch durch den Anwender ist es kein Audiofehler
                        self.error = "Das Startsignal konnte nicht ausgegeben werden (Audio). Training abgebrochen."
                        log.error(self.error)
                    break
                with self._cv:
                    if self._stopped:
                        break
                    self._t_beep = t_beep
                    for t, h in self._queue:                         # während der Tonausgabe eingetroffene Treffer einordnen
                        if t < t_beep:
                            self._early = self._early or h
                        elif self._first is None:
                            self._first = h
                    self._queue.clear()
                    self._phase = "live"
                    self._cv.wait_for(lambda: self._stopped or self._first or self._early,
                                      timeout=max(0.1, t_beep - self.clock()) + c["timeout"])
                    stopped, first, early = self._stopped, self._first, self._early
                    self._phase = "pause"                            # Runde geschlossen: weitere Treffer zählen nicht mehr dazu
                    self._first = self._early = None
                if stopped:
                    break
                if early is not None:                                # Treffer, dessen Bild vor dem Signal liegt
                    self._record(self._early_shot(early, delay))
                    early_in_row += 1
                    if early_in_row >= 3 and self._sleep(2.0):
                        break
                    continue
                self._round += 1
                rt = None if first is None else max(0.0, first.get("t", self.clock()) - t_beep - self.comp)
                if first is None or rt > c["timeout"]:
                    self._record({"idx": self._round, "ts": time.time(), "delay": round(delay, 2), "rt": None,
                                  "zone": None, "penalty": c["pen"]["miss"],
                                  "total": round(c["timeout"] + c["pen"]["miss"], 3),
                                  "x": None, "y": None, "early": False, "label": "Zeit überschritten"})
                    continue
                zone = classify(c["zones"], first["x"], first["y"])
                pen = c["pen"][zone or "miss"]
                self._record({"idx": self._round, "ts": first["ts"], "delay": round(delay, 2), "rt": round(rt, 3),
                              "zone": zone, "penalty": pen, "total": round(rt + pen, 3), "x": first["x"], "y": first["y"],
                              "early": False, "peak": first.get("peak"),
                              "label": f"Zone {zone}" if zone else "Fehlschuss"})
        except Exception as e:  # noqa: BLE001
            self.error = f"Unerwarteter Fehler im Training: {type(e).__name__}"
            log.exception("Reaktionstraining abgestürzt")
        finally:
            with self._cv:
                self._phase = "done"
                complete = self._round >= c["n"] and not self._stopped and self.error is None
                cut = self._stopped or self.error is not None
            if cut:
                try:
                    self.beeper.stop()                               # kein Ton darf nach einem Abbruch weiterlaufen
                except Exception:  # noqa: BLE001
                    log.debug("Ton konnte nicht gestoppt werden", exc_info=True)
            try:
                self.on_done(complete)
            except Exception:  # noqa: BLE001
                log.exception("Abschluss des Trainings fehlgeschlagen")

    # --- Anzeige -----------------------------------------------------------------------------------------------
    def public(self):
        with self._cv:
            phase, rnd, t_beep = self._phase, self._round, self._t_beep
        return {"phase": phase, "round": rnd, "n": self.cfg["n"],
                "since_beep": round(self.clock() - t_beep, 3) if phase == "live" and t_beep else None,
                "error": self.error}
