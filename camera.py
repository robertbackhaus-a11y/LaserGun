# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Kamera-Thread + Laser-Erkennung (macOS AVFoundation / Windows DirectShow / Linux V4L2).

Erkennung (Detector): Rot-Dominanz (R - max(G,B)), positive Differenz zum Vorframe, Schwelle -> Blob -> intensitätsgewichteter
Schwerpunkt. Seit 2.2.0 zusätzlich (Modus "robust"): nur punktförmige Blobs (Größe relativ zur Bildfläche, kompakt, isoliert)
und ein Helligkeitspfad für gesättigte, nahezu weiße Laserpunkte. Modus "classic" ist die Erkennung aus 2.1.0.
"""
import logging
import sys
import threading
import time
from collections import deque

import cv2
import numpy as np

from daylight import DaylightDetector

log = logging.getLogger("lasergun.cam")

LOW_FPS = 10.0          # darunter weist die Statusanzeige darauf hin, dass die Treffererkennung beeinträchtigt sein kann


class FpsMeter:
    """Bildrate aus den tatsächlichen Zeitpunkten gelesener Frames (gleitendes Fenster, monotone Zeit).

    Nicht aus CAP_PROP_FPS: Der Treiber meldet dort oft den angeforderten statt des gelieferten Wertes. Das Fenster
    umfasst mindestens die letzten `min_frames` Bilder, damit auch sehr langsame Kameras eine Rate anzeigen."""

    def __init__(self, window=2.0, min_frames=5):
        self.window, self.min_frames = window, min_frames
        self._t = deque()

    def reset(self):
        self._t.clear()

    def add(self, t):
        self._t.append(t)
        while len(self._t) > self.min_frames and t - self._t[0] > self.window:
            self._t.popleft()

    def fps(self):
        if len(self._t) < self.min_frames:
            return 0.0
        span = self._t[-1] - self._t[0]
        return (len(self._t) - 1) / span if span > 0 else 0.0


DETECTORS = ("robust", "classic", "experimental")
# Kriterien des Modus "robust" (alle relativ zur Bildgröße, damit sie für 640×480 bis 1920×1080 gelten)
MAX_BLOB_FRACTION = 0.003       # ein Laserpunkt ist höchstens 0,3 % der Bildfläche groß (1280×720: ca. 2800 Pixel)
MIN_MAX_BLOB = 64               # …mindestens aber 64 Pixel (sehr kleine Bilder)
MIN_FILL = 0.35                 # Fläche / Umgebungsrechteck: Punkte sind kompakt, Kanten und Linien nicht
MAX_ASPECT = 4.0                # längste / kürzeste Seite des Umgebungsrechtecks
ISOLATION = 0.5                 # Änderung im Umfeld des Blobs höchstens so stark wie diese Schwellenfraktion
SATURATED = 235                 # Helligkeitspfad: der Blob muss im Kern (nahezu) gesättigt sein
LIGHT_JUMP = 2.0                # springt die mittlere Bildhelligkeit um so viele Stufen, ist es ein Lichtwechsel, kein Laserpunkt
                                # (ein Laserpunkt ändert den Mittelwert um höchstens ca. 0,1 Stufen, ein Lichtschalter um viele)


class Detector:
    """Trefferfindung aus aufeinanderfolgenden Bildern. Ohne Kamera und Thread aufrufbar (Tests).

    mode "classic": Verhalten von 2.0.x/2.1.0 – größter Blob der Rot-Differenz.
    mode "robust":  wie classic, aber Blobs müssen punktförmig sein (kein großflächiger Bewegungs-/Lichtwechsel); gibt es
                    keinen roten Treffer, wird ein neu aufleuchtender, gesättigter Lichtpunkt über den lokalen
                    Helligkeitsanstieg gesucht (Laserpunkt, der im Bild nahezu weiß erscheint)."""

    def __init__(self, mode="robust"):
        self.mode = mode if mode in DETECTORS else "robust"
        self._impl = DaylightDetector() if self.mode == "experimental" else None      # mode "experimental": daylight.py
        self.reset()

    def set_region(self, area):
        """Zielbereich (x0, y0, x1, y1) für die Überbelichtungsdiagnose (nur Modus experimental)."""
        if self._impl is not None:
            self._impl.region = tuple(area) if area else None

    def overexposure_note(self):
        return self._impl.overexposure_note() if self._impl is not None else ""

    def reset(self):
        if self._impl is not None:
            self._impl.reset()
        self._red = None
        self._val = None
        self._mean = None
        self.rejected = None            # (Grund, Fläche, Breite, Höhe) des zuletzt verworfenen Kandidaten im letzten Bild

    def step(self, frame, threshold, min_area, armed=True):
        """Ein Bild auswerten. Rückgabe (peak, hit): peak = größter Rot-Anstieg (None beim ersten Bild), hit = (x, y, peak)
        in Pixeln oder None. `armed` False (Sperrzeit läuft): es wird nichts gemeldet, der Zustand aber fortgeschrieben."""
        if self._impl is not None:
            out = self._impl.step(frame, threshold, min_area, armed)
            self.rejected = self._impl.rejected
            return out
        h, w = frame.shape[:2]
        self.rejected = None
        b, g, r = cv2.split(frame)
        red = cv2.GaussianBlur(cv2.subtract(r, cv2.max(g, b)), (3, 3), 0)
        robust = self.mode == "robust"
        raw = cv2.max(cv2.max(b, g), r) if robust else None
        val = cv2.GaussianBlur(raw, (3, 3), 0) if robust else None
        prev_red, prev_val, prev_mean = self._red, self._val, self._mean
        self._red, self._val = red, val
        self._mean = float(cv2.mean(raw)[0]) if robust else None
        if prev_red is None or prev_red.shape != red.shape:
            return None, None
        diff = cv2.subtract(red, prev_red)              # nur neu auftauchendes Rot
        peak = int(diff.max())
        if not armed:
            return peak, None
        if robust and prev_mean is not None and abs(self._mean - prev_mean) >= LIGHT_JUMP:
            if peak >= threshold:
                self.rejected = (f"Lichtwechsel (Mittelwert {self._mean - prev_mean:+.1f})", 0, 0, 0)
            return peak, None                           # Licht an/aus, Autobelichtung, großer Gegenstand: kein Treffer in diesem Bild
        hit = None
        if peak >= threshold:
            hit = self._blob(diff, threshold, min_area, w, h, diff) if robust else self._classic(diff, threshold, min_area)
        if hit is None and robust and prev_val is not None and prev_val.shape == val.shape:
            dv = cv2.subtract(val, prev_val)            # neu auftauchende Helligkeit (weiß oder farbig)
            if int(dv.max()) >= threshold:
                k = max(15, int(0.05 * w)) | 1          # Umgebung: globale und großflächige Änderungen herausrechnen
                local = cv2.subtract(dv, cv2.blur(dv, (k, k)))
                hit = self._blob(local, threshold, min_area, w, h, dv, sat=raw)
        return peak, hit

    @staticmethod
    def _centroid(score, labels, stats, cents, i):
        x, y, bw, bh = (int(v) for v in stats[i, :4])
        roi = score[y:y + bh, x:x + bw].astype(np.float32) * (labels[y:y + bh, x:x + bw] == i)
        m = roi.sum()
        if m > 0:
            ys, xs = np.mgrid[0:bh, 0:bw]
            return x + (roi * xs).sum() / m, y + (roi * ys).sum() / m
        return cents[i]

    @staticmethod
    def _filled(sel, area):
        """Fläche des Blobs einschließlich innerer Löcher."""
        cnts, _ = cv2.findContours(sel.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            return area
        filled = np.zeros(sel.shape, np.uint8)
        cv2.drawContours(filled, cnts, -1, 1, thickness=-1)
        return max(area, int(filled.sum()))

    def _classic(self, diff, threshold, min_area):
        _, mask = cv2.threshold(diff, threshold - 1, 255, cv2.THRESH_BINARY)
        n, labels, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if n <= 1:
            return None
        i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        if stats[i, cv2.CC_STAT_AREA] < min_area:
            return None
        cx, cy = self._centroid(diff, labels, stats, cents, i)
        return float(cx), float(cy), int(diff.max())

    def _blob(self, score, threshold, min_area, w, h, around, sat=None):
        """Größter punktförmiger Blob von `score`. `around` ist die ungefilterte Änderung für die Isolationsprüfung."""
        _, mask = cv2.threshold(score, threshold - 1, 255, cv2.THRESH_BINARY)
        n, labels, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if n <= 1:
            return None
        max_area = max(MIN_MAX_BLOB, MAX_BLOB_FRACTION * w * h)
        for i in 1 + np.argsort(-stats[1:, cv2.CC_STAT_AREA], kind="stable"):
            area = int(stats[i, cv2.CC_STAT_AREA])
            if area < min_area:
                break                                   # absteigend sortiert: alle weiteren sind kleiner
            x, y, bw, bh = (int(v) for v in stats[i, :4])
            sel = labels[y:y + bh, x:x + bw] == i
            full = self._filled(sel, area)              # Löcher zählen mit: ein gesättigter Kern lässt nur einen Ring übrig
            reason = ("zu groß" if full > max_area else "zu zerfranst" if full < MIN_FILL * bw * bh
                      else "zu länglich" if max(bw, bh) > MAX_ASPECT * min(bw, bh) else None)
            if reason:
                self.rejected = (reason, area, bw, bh)
                continue                                # kein Laserpunkt
            pad = max(3, bw, bh)
            y0, y1, x0, x1 = max(0, y - pad), min(h, y + bh + pad), max(0, x - pad), min(w, x + bw + pad)
            outer = (y1 - y0) * (x1 - x0) - bw * bh
            ring = int(around[y0:y1, x0:x1].sum(dtype=np.int64)) - int(around[y:y + bh, x:x + bw].sum(dtype=np.int64))
            if outer > 0 and ring / outer >= ISOLATION * threshold:
                self.rejected = ("Umgebung ändert sich auch", area, bw, bh)
                continue                                # Blob sitzt in/an einer ausgedehnten Bildänderung
            if sat is not None and int(sat[y:y + bh, x:x + bw][sel].max()) < SATURATED:
                self.rejected = ("nicht gesättigt", area, bw, bh)
                continue                                # Helligkeitspfad: nur gesättigte Punkte
            cx, cy = self._centroid(score, labels, stats, cents, i)
            return float(cx), float(cy), int(score[y:y + bh, x:x + bw][sel].max())
        return None


class Camera:
    def __init__(self, index=0, width=1280, height=720, fps=30, on_hit=None, on_open=None, resolver=None, detector="robust"):
        self.index = int(index)
        self.detector = Detector(detector)
        self.frame_tap = None       # optional: Funktion (frame, t_monotonic) – unveränderte Bilder, z. B. für framelab.py (Aufzeichnung)
        self.resolver = resolver    # liefert vor jedem Öffnen den aktuellen Index (Gerät per Name)
        self.device = ""            # Name des geöffneten Geräts (falls bekannt)
        self.req = (width, height, fps)
        self.on_hit = on_hit
        self.on_open = on_open      # nach jedem (Neu-)Verbinden, z. B. Belichtung wieder setzen
        self.reconnects = 0
        self.stall_s = 3.0
        self.threshold = 45
        self.min_area = 3
        self.cooldown = 0.25
        self.size = (width, height)
        self.ok = False
        self.error = ""
        self.fps = 0.0                  # gemessen aus den Zeitpunkten tatsächlich gelesener Frames (FpsMeter)
        self._meter = FpsMeter()
        self.noise = 0
        self.last_peak = None
        # Zeitpunkt (time.monotonic) des Bildes, das den gerade gemeldeten Treffer enthält – nur während des on_hit-Aufrufs gesetzt.
        # Es ist der Zeitpunkt, zu dem cap.read() das Bild geliefert hat, nicht der Belichtungszeitpunkt (Kamera-Puffer und
        # Belichtungsdauer liegen davor). Das Reaktionstraining misst damit; die Unsicherheit ist dort dokumentiert.
        self.hit_time = None
        self._peaks = deque(maxlen=30)
        self._lock = threading.Lock()
        self._frame = None
        self._jpeg = None
        self._stop = threading.Event()
        self._thread = None
        self._props = {}        # ausstehende OpenCV-Properties (im Kamera-Thread gesetzt)
        # Zeitverhalten (Instanzattribute, damit Tests es verkürzen können)
        self.join_timeout = 3.0         # Wartezeit auf den Kamera-Thread beim Stoppen
        self.warmup_timeout = 6.0       # so lange auf die ersten Bilder warten
        self.open_retry = (0.5, 5.0)    # Wartezeit nach misslungenem Öffnen: 0,5 s · Versuch, höchstens 5 s
        self.crash_backoff = (1.0, 30.0)  # nach unerwartetem Fehler: 1 s, verdoppelt sich je Fehlversuch, höchstens 30 s
        self.stable_s = 10.0            # so lange muss ein Durchlauf fehlerfrei laufen, damit die Wartezeit zurückgesetzt wird
        self.crashes = 0                # Anzahl unerwarteter Fehler im Kamera-Thread (Diagnose)
        self.mode = None                # tatsächlicher Kameramodus (Format, Größe, Rate), für Statusanzeige, /diag und Protokoll

    # --- Steuerung -------------------------------------------------------
    def start(self):
        prev = self._thread
        if prev is not None and prev.is_alive() and not self._stop.is_set():
            log.warning("Kamera-Thread läuft bereits – Start ignoriert")
            return
        self._stop = threading.Event()          # eigenes Stop-Signal je Thread (alter Thread bleibt gestoppt)
        # Ein nicht beendeter Vorgänger (z. B. hängender read/open) wird abgewartet, bevor das Gerät erneut geöffnet wird.
        self._thread = threading.Thread(target=self._run, args=(self._stop, prev), daemon=True, name="lasergun-camera")
        self._thread.start()

    def stop(self):
        """Kamera-Thread stoppen. True = beendet, False = reagiert nicht (Gerät ist evtl. noch belegt)."""
        self._stop.set()
        t = self._thread
        if t is None or t is threading.current_thread():
            return True
        t.join(timeout=self.join_timeout)
        if t.is_alive():
            log.warning("Kamera-Thread beendet sich nicht innerhalb von %.1fs – Gerät evtl. noch belegt", self.join_timeout)
            return False
        return True

    def set_detector(self, mode):
        """Erkennungsart wechseln (wirkt ab dem nächsten Bild; der Hintergrund wird neu gelernt)."""
        old = self.detector
        self.detector = Detector(mode)
        self.detector.set_region(getattr(old._impl, "region", None) if old._impl is not None else None)

    def set_resolution(self, width, height):
        """Neue Wunschauflösung. Wirkt beim nächsten Öffnen der Kamera (z. B. durch switch())."""
        self.req = (int(width), int(height), self.req[2])

    def switch(self, index):
        self.stop()
        self.index = int(index)
        with self._lock:
            self._frame = self._jpeg = None
        self.start()

    def set_props(self, props):
        with self._lock:
            self._props.update(props)

    def get_jpeg(self):
        with self._lock:
            return self._jpeg

    def get_frame(self):
        with self._lock:
            return None if self._frame is None else self._frame.copy()

    def status(self):
        fourcc = (self.mode or {}).get("fourcc", "")
        return {"ok": self.ok, "error": self.error, "fps": round(self.fps, 1),
                "noise": self.noise, "last_peak": self.last_peak,
                "w": self.size[0], "h": self.size[1], "index": self.index, "reconnects": self.reconnects,
                "device": self.device, "format": "" if fourcc == "?" else fourcc, "note": self._note()}

    def _note(self):
        """Kurzer Hinweis für die Anzeige (leer = nichts auffällig). Ändert keine Kameraeinstellung."""
        if not self.ok:
            return ""
        parts = []
        rw, rh = self.req[0], self.req[1]
        if self.size != (rw, rh):
            parts.append(f"Angefordert {rw}×{rh}, die Kamera liefert {self.size[0]}×{self.size[1]}.")
        if self.mode and self.mode.get("ok") is False:
            parts.append(f"Kein MJPG ({self.mode.get('fourcc') or '?'}) – die Bildrate kann bei hoher Auflösung stark begrenzt sein.")
        ov = self.detector.overexposure_note()
        if ov:
            parts.append(ov)
        fps = self.fps
        if 0 < fps < LOW_FPS:
            parts.append(f"Nur {fps:.1f} fps – die Treffererkennung kann dadurch beeinträchtigt sein.")
        return " ".join(parts)

    # --- Loop ------------------------------------------------------------
    def _open(self):
        if self.resolver:
            try:
                self.index, self.device = self.resolver()
            except Exception as e:  # noqa: BLE001
                log.warning("Geräteauflösung fehlgeschlagen: %s", e)
        if sys.platform == "darwin":
            backend = cv2.CAP_AVFOUNDATION
        elif sys.platform.startswith("win"):
            backend = cv2.CAP_DSHOW
        else:
            backend = cv2.CAP_V4L2
        t0 = time.time()
        self.mode = None
        self.fps = 0.0
        self._meter.reset()
        cap = self._open_capture(backend)
        try:
            log.info("Öffne Kamera %s (%s): %s in %.2fs", self.index, self.device or "?",
                     "ok" if cap.isOpened() else "FEHLER", time.time() - t0)
            if not cap.isOpened():
                return cap
            if sys.platform.startswith("win"):
                return self._configure_windows(cap, backend)
            w, h, fps = self.req
            if sys.platform != "darwin":
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
                cap.set(cv2.CAP_PROP_FPS, fps)
            # macOS: kein FPS setzen – AVFoundation sperrt dafür das Gerät und kollidiert mit langer Belichtung
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
            return cap
        except Exception:
            self._release(cap)                  # Gerät nicht belegt lassen, wenn die Konfiguration scheitert
            raise

    def _open_capture(self, backend):
        cap = cv2.VideoCapture(self.index, backend)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(self.index)
        return cap

    # Windows/DirectShow: Wird das Format (MJPG) vor der Auflösung gesetzt, handelt der Treiber unkomprimiertes YUY2 aus
    # (gemessen mit einer USB-Kamera: 1280×720 nur 4,2 fps statt 30 fps), obwohl cap.set() jedes Mal True meldet.
    # Deshalb: Breite, Höhe, Bildrate, zuletzt MJPG – und danach den ausgehandelten Modus zurücklesen.
    WIN_ORDERS = (("Breite", "Höhe", "Bildrate", "MJPG"),            # Versuch 1
                  ("MJPG", "Bildrate", "Breite", "Höhe"))            # Versuch 2: bisherige Reihenfolge (bis 2.0.1)

    def _apply_order(self, cap, order):
        w, h, fps = self.req
        steps = {"Breite": (cv2.CAP_PROP_FRAME_WIDTH, w), "Höhe": (cv2.CAP_PROP_FRAME_HEIGHT, h),
                 "Bildrate": (cv2.CAP_PROP_FPS, fps), "MJPG": (cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))}
        for name in order:
            cap.set(*steps[name])           # Rückgabewert bewusst nicht ausgewertet: meldet auch bei Misserfolg True

    @staticmethod
    def _negotiated(cap):
        code = int(cap.get(cv2.CAP_PROP_FOURCC) or 0)
        fourcc = "".join(chr((code >> (8 * i)) & 0xFF) for i in range(4)) if code > 0 else "?"
        if not fourcc.isprintable() or not fourcc.strip("?"):
            fourcc = "?"
        return {"fourcc": fourcc, "w": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
                "h": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0), "fps": round(float(cap.get(cv2.CAP_PROP_FPS) or 0), 1)}

    def _configure_windows(self, cap, backend):
        w, h, fps = self.req
        attempts = []
        for n, order in enumerate(self.WIN_ORDERS, start=1):
            if n > 1:                        # genau ein weiterer Versuch, mit frisch geöffnetem Gerät
                self._release(cap)
                cap = self._open_capture(backend)
                if not cap.isOpened():
                    log.warning("Kamera %s lässt sich für Versuch %d nicht erneut öffnen", self.index, n)
                    self.mode = {"ok": False, "attempts": attempts, "note": "erneutes Öffnen fehlgeschlagen"}
                    return cap
            try:
                self._apply_order(cap, order)
                got = self._negotiated(cap)
            except Exception:
                self._release(cap)
                raise
            reached = got["fourcc"] == "MJPG"
            attempts.append({"versuch": n, "reihenfolge": "→".join(order), "ausgehandelt": got, "mjpg": reached})
            log.info("Kamera-Initialisierung, Versuch %d (%s): angefordert MJPG %dx%d@%d → ausgehandelt %s %dx%d@%g → %s",
                     n, "→".join(order), w, h, fps, got["fourcc"], got["w"], got["h"], got["fps"],
                     "MJPG erreicht" if reached else "MJPG nicht erreicht")
            if reached:
                self.mode = {"ok": True, **got, "reihenfolge": "→".join(order), "attempts": attempts}
                if (got["w"], got["h"]) != (w, h):
                    log.warning("Kamera liefert %dx%d statt der angeforderten %dx%d", got["w"], got["h"], w, h)
                return cap
        got = attempts[-1]["ausgehandelt"]
        self.mode = {"ok": False, **got, "reihenfolge": attempts[-1]["reihenfolge"], "attempts": attempts}
        msg = (f"Kamera {self.index} liefert kein MJPG, sondern {got['fourcc']} {got['w']}x{got['h']} (gemeldet {got['fps']:g} fps). "
               "Unkomprimierte Bilder in dieser Auflösung sind über USB oft stark gebremst (wenige Bilder pro Sekunde); "
               "Treffer können dadurch übersehen werden. Abhilfe: anderen USB-Port (möglichst USB 3, kein Hub) oder "
               "eine MJPG-fähige Kamera verwenden. Die Kamera läuft weiter im bisherigen Modus.")
        log.warning(msg)
        try:
            print("WARNUNG:", msg)
        except (UnicodeEncodeError, OSError):       # Konsole kann die Zeichen nicht ausgeben; die Meldung steht im Protokoll
            pass
        return cap

    def _read_mode(self, cap):
        """Tatsächlichen Modus nur lesen (Linux/macOS; unter Windows setzt _configure_windows ihn bereits). Keine Änderung."""
        try:
            got = self._negotiated(cap)
        except Exception:  # noqa: BLE001
            log.debug("Kameramodus konnte nicht gelesen werden", exc_info=True)
            return
        self.mode = {"ok": None, **got, "reihenfolge": "unverändert (keine Rückprüfung außerhalb von Windows)"}
        log.info("Kameramodus (gelesen): %s %dx%d@%g", got["fourcc"], got["w"], got["h"], got["fps"])

    @staticmethod
    def _release(cap):
        """Kamera freigeben; Fehler dabei werden protokolliert und nie weitergereicht."""
        if cap is None:
            return
        try:
            cap.release()
        except Exception:  # noqa: BLE001
            log.exception("Freigabe der Kamera fehlgeschlagen")

    def _fail_hint(self):
        return {"darwin": "Kamerazugriff für Terminal erlaubt? Andere App (FaceTime, Teams, Photo Booth) nutzt die Kamera?",
                "win32": "Windows: Einstellungen › Datenschutz › Kamera › Desktop-Apps erlauben."}.get(
            sys.platform, "Linux: Benutzer in Gruppe 'video'? (neu anmelden)")

    def _await_previous(self, prev, stop):
        """Wartet, bis ein nicht beendeter Vorgänger-Thread das Gerät freigegeben hat. False = inzwischen gestoppt."""
        if not prev.is_alive():
            return True
        log.warning("Warte auf Freigabe der Kamera durch den vorherigen Kamera-Thread")
        self.ok, self.error = False, "Kamera wird freigegeben …"
        while prev.is_alive():
            if stop.is_set():
                return False
            prev.join(0.2)
        return True

    def _run(self, stop, prev=None):
        """Öffnen mit Wiederholung + Watchdog: bleibt der Stream hängen, wird neu verbunden.

        Unerwartete Fehler (Ausnahmen in Öffnen, Aufwärmen oder Bildschleife) werden protokolliert, die Kamera wird
        freigegeben und nach einer wachsenden Pause (crash_backoff) erneut geöffnet – nie ohne Pause in Dauerschleife."""
        if prev is not None and not self._await_previous(prev, stop):
            return
        tries = 0
        failures = 0
        while not stop.is_set():
            tries += 1
            cap = None
            started = time.monotonic()
            stalled = crashed = False
            try:
                cap = self._open()
                if not cap.isOpened() or not self._warmup(cap, stop, self.warmup_timeout):
                    self._release(cap)
                    cap = None
                    if stop.is_set():
                        break
                    self.ok = False
                    self.error = (f"Kamera {self.index} startet nicht (Versuch {tries}) – {self._fail_hint()} "
                                  "Neuer Versuch läuft automatisch …")
                    stop.wait(min(self.open_retry[1], self.open_retry[0] * tries))
                    continue
                if self.mode is None:
                    self._read_mode(cap)
                self.ok, self.error = True, ""
                if tries > 1 or self.reconnects:
                    msg = f"Kamera {self.index} verbunden (Versuch {tries}, Neuverbindungen {self.reconnects})"
                    print(msg)
                    log.info(msg)
                tries = 0
                if self.on_open:
                    try:
                        self.on_open()
                    except Exception:  # noqa: BLE001
                        log.exception("on_open-Fehler")
                started = time.monotonic()
                stalled = self._loop(cap, stop)
            except Exception as e:  # noqa: BLE001
                crashed = True
                self.crashes += 1
                log.error("Kamera-Thread: unerwarteter Fehler (%s: %s)", type(e).__name__, e, exc_info=True)
                self.error = f"Kamerafehler ({type(e).__name__}: {e}) – neuer Versuch läuft automatisch …"
            finally:
                self._release(cap)                      # Gerät freigeben, auch bei Fehlern
            self.fps = 0.0                              # keine veraltete Rate anzeigen, solange keine Bilder kommen
            if stop.is_set():
                break
            self.ok = False
            if crashed:
                failures = 1 if time.monotonic() - started >= self.stable_s else failures + 1
                wait = min(self.crash_backoff[1], self.crash_backoff[0] * 2 ** (failures - 1))
                log.warning("Kamera wird in %.1fs neu geöffnet (Fehler %d in Folge)", wait, failures)
                stop.wait(wait)
            elif stalled:
                log.warning("Kamerabild hängt seit %.0fs – neu verbinden", self.stall_s)
                self.reconnects += 1
                self.error = "Kamerabild hängt – verbinde neu …"
                stop.wait(1.0)

    def _warmup(self, cap, stop, timeout=6.0):
        """Erst ok, wenn wirklich Bilder kommen (macOS liefert nach dem Öffnen oft erst nichts)."""
        t_end, good = time.time() + timeout, 0
        while time.time() < t_end and not stop.is_set():
            ok, frame = cap.read()
            if ok and frame is not None and frame.size:
                good += 1
                if good >= 3:
                    log.info("Kamera %s liefert Bilder %dx%d", self.index, frame.shape[1], frame.shape[0])
                    return True
            else:
                time.sleep(0.05)
        log.warning("Kamera %s geöffnet, aber keine Bilder in %.0fs (%d gültig)", self.index, timeout, good)
        return False

    def _loop(self, cap, stop):
        """Bildschleife. Rückgabe True = Stream hängt (Neuverbindung nötig), False = gestoppt."""
        last_hit = 0.0
        self._reject_log = 0.0
        last_ok = time.time()
        self._meter.reset()
        self.detector.reset()
        while not stop.is_set():
            if self._props:
                with self._lock:
                    props, self._props = self._props, {}
                for k, v in props.items():
                    cap.set(k, v)
            ok, frame = cap.read()
            if not ok or frame is None:
                if time.time() - last_ok > self.stall_s:
                    return True
                time.sleep(0.02)
                continue
            last_ok = time.time()
            t_frame = time.monotonic()                  # Bildzeitpunkt: gleiche Uhr wie das Startsignal des Reaktionstrainings
            self._meter.add(t_frame)
            tap = self.frame_tap
            if tap is not None:
                try:
                    tap(frame, t_frame)
                except Exception:  # noqa: BLE001
                    log.exception("frame_tap fehlgeschlagen – Aufzeichnung beendet")
                    self.frame_tap = None
            self.fps = self._meter.fps()
            h, w = frame.shape[:2]
            self.size = (w, h)
            now = time.time()
            peak, found = self.detector.step(frame, self.threshold, self.min_area, now - last_hit >= self.cooldown)
            if found:
                last_hit = now
                self._report(found, w, h, t_frame)
            elif peak is not None:
                if now - self._reject_log >= 2.0 and (self.detector.rejected or peak >= self.threshold):
                    self._reject_log = now
                    if self.detector.rejected:
                        why, area, bw, bh = self.detector.rejected
                        log.info("Kandidat verworfen: %s (Fläche %d, %d×%d, Peak %d, Bild %dx%d)", why, area, bw, bh, peak, w, h)
                    else:
                        log.info("Rotanstieg ohne Treffer (Peak %d, Schwelle %d): Bereich kleiner als die Mindestgröße %d",
                                 peak, self.threshold, self.min_area)
                self._peaks.append(peak)
                self.noise = int(np.percentile(self._peaks, 95))

            ok2, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
            with self._lock:
                self._frame = frame
                if ok2:
                    self._jpeg = jpg.tobytes()
        return False

    def _report(self, found, w, h, t_frame=None):
        cx, cy, hit_peak = found
        self.last_peak = hit_peak
        if self.on_hit:
            self.hit_time = t_frame
            try:
                self.on_hit(float(cx) / w, float(cy) / h, hit_peak)
            except Exception:  # noqa: BLE001
                log.exception("on_hit-Fehler (Treffer bei %.4f|%.4f nicht verarbeitet)", float(cx) / w, float(cy) / h)
            finally:
                self.hit_time = None
