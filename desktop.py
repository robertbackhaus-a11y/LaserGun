#!/usr/bin/env python3
# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""LaserGun Desktop-Oberfläche (Qt / PySide6) – ohne Browser.

Die Logik bleibt in app.py. Die Oberfläche ruft dieselben API-Funktionen im eigenen
Prozess auf (Flask-Testclient: kein Netzwerk, kein Browser). Ein kleiner Webserver
läuft zusätzlich auf 127.0.0.1 (Einzelinstanz, Browser-Zugriff am Rechner) bzw. auf
0.0.0.0, wenn „Im Netzwerk freigeben“ aktiv ist (Zuschauer / Fernbedienung).
"""
import math
import os
import shutil
import struct
import subprocess
import sys
import threading
import time
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent
os.chdir(BASE)
sys.path.insert(0, str(BASE))

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, Signal  # noqa: E402
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QFont, QIcon, QImage, QKeySequence,  # noqa: E402
                           QPainter, QPen, QPolygonF, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox,  # noqa: E402
                               QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QSlider, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

import app as core  # noqa: E402

# ---------------------------------------------------------------------------
# Kern-API im eigenen Prozess
# ---------------------------------------------------------------------------
_client = core.app.test_client()


LAST_API_ERROR = ""        # Meldung der letzten fehlgeschlagenen Anfrage von GET/GETL/GETD ("" = letzte Anfrage in Ordnung)
UI_NOTIFY = None           # wird vom Hauptfenster gesetzt: Fehlermeldung kurz in der Statusleiste anzeigen
HTTP_TEXT = {400: "Die Anfrage wurde abgelehnt.", 403: "Nicht erlaubt.", 404: "Nicht gefunden.", 409: "Das ist gerade nicht möglich (läuft bereits).",
             415: "Die Anfrage wurde abgelehnt."}


def _api(method, path, body=None):
    """Anfrage an die Anwendung stellen. Rückgabe (JSON oder None, Fehlermeldung oder ""). Wirft nie: Eine nicht erreichbare oder
    fehlerhafte Antwort (HTTP 4xx/5xx, kein JSON) wird zu einer verständlichen Meldung statt zu einer Ausnahme in der Oberfläche."""
    try:
        r = _client.open(path, method=method, json=body if method == "POST" else None)
        code = r.status_code
        try:
            data = r.get_json(silent=True)
        except Exception:  # noqa: BLE001
            data = None
    except Exception as e:  # noqa: BLE001
        core.log.warning("API %s %s: %s", method, path, e)
        return None, "Der Anwendungsdienst antwortet nicht."
    if code >= 400:
        msg = data.get("error") if isinstance(data, dict) else None
        if not isinstance(msg, str) or not msg:
            msg = HTTP_TEXT.get(code) or f"Der Anwendungsdienst meldet einen Fehler (HTTP {code}, Details im Protokoll)."
        return data if isinstance(data, dict) else None, msg
    return data, ""


def GET(path):
    """JSON der Antwort oder None, wenn die Anfrage fehlschlug (dann steht der Grund in LAST_API_ERROR)."""
    global LAST_API_ERROR
    data, err = _api("GET", path)
    if not err and data is None:
        err = "Leere oder unlesbare Antwort des Anwendungsdienstes."
    LAST_API_ERROR = err
    return None if err else data


def GETL(path):
    """Liste aus der Antwort; bei Fehler oder falschem Typ eine leere Liste (Grund in LAST_API_ERROR)."""
    global LAST_API_ERROR
    data = GET(path)
    if data is None:
        return []
    if not isinstance(data, list):
        LAST_API_ERROR = "Unerwartete Antwort des Anwendungsdienstes."
        return []
    return data


def GETD(path):
    """Objekt (dict) aus der Antwort oder None."""
    global LAST_API_ERROR
    data = GET(path)
    if data is not None and not isinstance(data, dict):
        LAST_API_ERROR = "Unerwartete Antwort des Anwendungsdienstes."
        return None
    return data


def POST(path, body=None):
    """Objekt der Antwort; bei Fehler {"error": Meldung}. Eine erfolgreiche Antwort ohne Inhalt ergibt {}."""
    data, err = _api("POST", path, body or {})
    if err:
        return {"error": err}
    if data is None:
        return {}
    return data if isinstance(data, dict) else {"error": "Unerwartete Antwort des Anwendungsdienstes."}


def DELETE(path):
    data, err = _api("DELETE", path)
    if err:
        return {"error": err}
    return data if isinstance(data, dict) else {}


def post_ui(path, body=None):
    """POST für Knöpfe ohne eigene Anzeige: Fehler erscheinen kurz in der Statusleiste."""
    r = POST(path, body)
    if r.get("error") and UI_NOTIFY:
        UI_NOTIFY(r["error"])
    return r


def RAW(path):
    return _client.get(path)


SHOW = threading.Event()


@core.app.post("/api/ui/show")
def _ui_show():
    """Zweiter Start (run.py) holt das vorhandene Fenster nach vorn statt eine zweite Instanz zu öffnen."""
    if not core.is_local():
        return core.jsonify(error="nur lokal"), 403
    SHOW.set()
    return core.jsonify(ok=True, ui="desktop")


# ---------------------------------------------------------------------------
# Aussehen
# ---------------------------------------------------------------------------
C = dict(bg="#0e1013", panel="#171a1f", panel2="#1f232a", line="#2c313a", ink="#e6e8eb", dim="#8a929e",
         acc="#ff2d3b", blue="#3fb6ff", yel="#ffd23f", good="#28d17c", orange="#ff8a3d")
MONO = "Menlo, Consolas, 'DejaVu Sans Mono', monospace"
QSS = f"""
QWidget {{ background:{C['bg']}; color:{C['ink']}; font-size:13px; }}
QFrame#card {{ background:{C['panel']}; border:1px solid {C['line']}; border-radius:6px; }}
QFrame#card QWidget {{ background:transparent; }}
QLabel {{ background:transparent; }}
QLabel#cardTitle {{ color:{C['dim']}; font-family:{MONO}; font-size:11px; letter-spacing:2px; }}
QLabel#hint {{ color:{C['dim']}; font-size:12px; }}
QLabel#err {{ color:{C['acc']}; }}
QLabel#big {{ font-family:{MONO}; font-size:32px; font-weight:700; }}
QLabel#kvk, QLabel#kvv {{ font-family:{MONO}; font-size:12px; }}
QLabel#kvv {{ font-weight:600; }}
QLabel#rec {{ background:{C['panel2']}; border-left:3px solid {C['yel']}; padding:6px; }}
QLabel#shots {{ font-family:{MONO}; font-size:13px; }}
QPushButton {{ background:{C['panel2']}; border:1px solid {C['line']}; border-radius:5px; padding:6px 10px; }}
QPushButton:hover {{ border-color:{C['acc']}; }}
QPushButton#primary {{ background:#5a1117; border-color:{C['acc']}; }}
QPushButton#primary:hover {{ background:{C['acc']}; }}
QPushButton:checked {{ background:#5a1117; border-color:{C['acc']}; }}
QPushButton:disabled {{ color:#555; border-color:{C['line']}; }}
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QListWidget, QPlainTextEdit {{
  background:{C['panel2']}; border:1px solid {C['line']}; border-radius:5px; padding:4px 6px; }}
QComboBox QAbstractItemView {{ background:{C['panel2']}; selection-background-color:#5a1117; }}
QTabWidget::pane {{ border:0; }}
QTabBar::tab {{ background:{C['panel']}; color:{C['dim']}; padding:7px 16px; border:1px solid {C['line']};
  border-bottom:0; border-top-left-radius:5px; border-top-right-radius:5px; }}
QTabBar::tab:selected {{ background:{C['panel2']}; color:{C['ink']}; }}
QTableWidget {{ background:{C['panel']}; gridline-color:{C['line']}; font-family:{MONO}; font-size:12px; }}
QTableWidget::item:selected {{ background:#5a1117; }}
QHeaderView::section {{ background:{C['panel2']}; color:{C['dim']}; border:0; padding:4px; }}
QScrollArea {{ border:0; }}
QSlider::groove:horizontal {{ height:4px; background:{C['line']}; }}
QSlider::handle:horizontal {{ background:{C['acc']}; width:14px; margin:-6px 0; border-radius:7px; }}
QCheckBox::indicator {{ width:15px; height:15px; }}
QStatusBar {{ color:{C['dim']}; }}
"""


def fmt1(v):
    return f"{v:.1f}".replace(".", ",")


def pct(v):
    return "–" if v is None else f"{round(v * 100)} %"


def fdate(ts):
    return datetime.fromtimestamp(ts).strftime("%d.%m.%y %H:%M")


def card(title=""):
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(12, 10, 12, 12)
    lay.setSpacing(6)
    if title:
        t = QLabel(title.upper())
        t.setObjectName("cardTitle")
        lay.addWidget(t)
    return f, lay


def hrow(*items, stretch=None):
    h = QHBoxLayout()
    h.setSpacing(6)
    for i, it in enumerate(items):
        if isinstance(it, QWidget):
            h.addWidget(it, (stretch or [0] * len(items))[i])
        else:
            h.addLayout(it)
    return h


def kv(lay, label):
    h = QHBoxLayout()
    k = QLabel(label)
    k.setObjectName("kvk")
    v = QLabel("–")
    v.setObjectName("kvv")
    v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    v.setWordWrap(True)
    h.addWidget(k)
    h.addWidget(v, 1)
    lay.addLayout(h)
    return v


def lab(text="", name="hint"):
    lb = QLabel(text)
    lb.setObjectName(name)
    lb.setWordWrap(True)
    return lb


def btn(text, cb=None, primary=False, checkable=False):
    b = QPushButton(text)
    if primary:
        b.setObjectName("primary")
    b.setCheckable(checkable)
    if cb:
        b.clicked.connect(lambda *_: cb())
    return b


def set_combo(c, data):
    i = c.findData(data)
    if i >= 0:
        c.setCurrentIndex(i)


def qpt(r, x, y):
    return QPointF(r.x() + x * r.width(), r.y() + y * r.height())


def qpoly(r, pts):
    return QPolygonF([qpt(r, x, y) for x, y in pts])


def pen(color, w=1.5, dash=None):
    p = QPen(QColor(color))
    p.setWidthF(w)
    p.setJoinStyle(Qt.RoundJoin)
    if dash:
        p.setDashPattern(dash)
    return p


def mono(size=10, bold=True):
    f = QFont()
    f.setFamilies(["Menlo", "Consolas", "DejaVu Sans Mono", "monospace"])
    f.setPointSize(size)
    f.setBold(bold)
    return f


def draw_target(p, r, t, idx):
    pts = t.get("points") or []
    if len(pts) < 2:
        return
    p.setBrush(Qt.NoBrush)
    p.setPen(pen(C["blue"], 2))
    p.drawPolygon(qpoly(r, pts))
    e = t.get("ellipse")
    if e and t.get("fw"):
        sx, sy = r.width() / t["fw"], r.height() / t["fh"]
        p.save()
        p.translate(r.x() + e["cx"] * sx, r.y() + e["cy"] * sy)
        p.rotate(e["angle"])
        p.setPen(pen(QColor(255, 255, 255, 90), 1))
        for k in range(1, t["rings"] + 1):
            f = k / t["rings"]
            p.drawEllipse(QPointF(0, 0), max(1, e["a"] * f * sx), max(1, e["b"] * f * sy))
        p.restore()
    p.setPen(QColor(C["blue"]))
    p.setFont(mono(10))
    p.drawText(qpt(r, *pts[0]) + QPointF(6, -6), f"Z{idx + 1}")


def draw_hit(p, r, h, latest):
    q = qpt(r, h["x"], h["y"])
    col = QColor(C["acc"] if latest else C["yel"])
    p.setPen(pen(QColor(0, 0, 0, 180), 2))
    p.setBrush(col)
    rad = 8 if latest else 5
    p.drawEllipse(q, rad, rad)
    if latest:
        p.setBrush(Qt.NoBrush)
        p.setPen(pen(col, 2))
        p.drawEllipse(q, 15, 15)


def draw_shot(p, r, s, latest, color):
    q = qpt(r, s["x"], s["y"])
    p.setPen(pen(QColor(0, 0, 0, 180), 1.5))
    p.setBrush(QColor(color))
    rad = 6 if latest else 4
    p.drawEllipse(q, rad, rad)
    if latest:
        p.setBrush(Qt.NoBrush)
        p.setPen(pen(color, 1.5))
        p.drawEllipse(q, 12, 12)


FRAME_DASH = {"solid": None, "dash": [2, 5], "long": [6, 4], "dot": [1, 3]}        # Strichmuster (Vielfache der Linienstärke)
FRAME_STYLE_NAMES = (("dash", "Gestrichelt"), ("long", "Lang gestrichelt"), ("dot", "Gepunktet"), ("solid", "Durchgezogen"))


def frame_pen():
    """Stift des Zielbereichsrahmens nach den Anzeigeeinstellungen (nur Darstellung). Standard: weiß, 47 % Deckkraft (Alpha 120),
    1,2 Bildpunkte, Muster [2, 5] – wie vor der Parametrierung."""
    s = core.settings
    col = QColor(s.get("area_frame_color", "#ffffff"))
    if not col.isValid():
        col = QColor("#ffffff")
    col.setAlpha(int(round(max(0, min(100, s.get("area_frame_alpha", 47))) * 255 / 100)))
    return pen(col, float(s.get("area_frame_width", 1.2)), FRAME_DASH.get(s.get("area_frame_style", "dash"), FRAME_DASH["dash"]))


def draw_area(p, r, area):
    """Zielbereich als Rechteck zeichnen. Nur die Anzeige: Der Bereich selbst (Treffer außerhalb zählen nicht, Spiegelungen) gilt
    unabhängig davon, ob der Rahmen sichtbar ist."""
    if area and core.settings.get("area_frame_show", True):
        p.setBrush(Qt.NoBrush)
        p.setPen(frame_pen())
        p.drawRect(QRectF(qpt(r, area[0], area[1]), qpt(r, area[2], area[3])))


def area_of(*point_lists):
    return core.drillmod.hit_area([{"points": pts} for pts in point_lists if len(pts) >= 3])


def draw_corners(p, r, corners):
    p.setFont(mono(10))
    for i, (x, y) in enumerate(corners):
        q = qpt(r, x, y)
        p.setBrush(Qt.NoBrush)
        p.setPen(pen(C["blue"], 1.5))
        p.drawEllipse(q, 7, 7)
        p.drawText(q + QPointF(9, -9), str(i + 1))
    if len(corners) > 1:
        p.setPen(pen(QColor(63, 182, 255, 130), 1, [4, 4]))
        if len(corners) == 4:
            p.drawPolygon(qpoly(r, corners))
        else:
            p.drawPolyline(qpoly(r, corners))


def draw_cross(p, q, color, s=8):
    p.setPen(pen(color, 2))
    p.drawLine(q + QPointF(-s, 0), q + QPointF(s, 0))
    p.drawLine(q + QPointF(0, -s), q + QPointF(0, s))


# ---------------------------------------------------------------------------
# Ton (WAV erzeugen, Systemplayer – ohne Browser-Sperre)
# ---------------------------------------------------------------------------
class Sound:
    SPECS = {"good": [880, 1320], "mid": [660], "poor": [330]}

    def __init__(self, folder):
        self.enabled = True
        self.files = {}
        folder.mkdir(parents=True, exist_ok=True)
        for k, freqs in self.SPECS.items():
            p = folder / f"beep_{k}.wav"
            if not p.exists():
                self._write(p, freqs)
            self.files[k] = p
        if sys.platform == "darwin":
            self.player = shutil.which("afplay")
        elif sys.platform.startswith("win"):
            self.player = "winsound"
        else:
            self.player = shutil.which("paplay") or shutil.which("aplay") or shutil.which("pw-play")

    @staticmethod
    def _write(p, freqs):
        sr, data = 44100, bytearray()
        for f in freqs:
            n = int(sr * 0.11)
            for j in range(n):
                env = (1 - j / n) ** 2
                ph = (f * j / sr) % 1.0
                tri = 4 * abs(ph - 0.5) - 1                           # Dreieck wie in der Web-Version
                data += struct.pack("<h", int(32767 * 0.45 * env * tri))
            data += b"\x00\x00" * int(sr * 0.02)
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(bytes(data))

    def play(self, score):
        if not self.enabled:
            return
        k = "mid" if score is None else "good" if score >= 9 else "mid" if score >= 5 else "poor"
        f = str(self.files[k])
        try:
            if self.player == "winsound":
                import winsound
                winsound.PlaySound(f, winsound.SND_FILENAME | winsound.SND_ASYNC)
            elif self.player:
                subprocess.Popen([self.player, f], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                QApplication.beep()
        except Exception:  # noqa: BLE001
            QApplication.beep()


# ---------------------------------------------------------------------------
# Webserver (Einzelinstanz, Netzwerkfreigabe)
# ---------------------------------------------------------------------------
class WebServer:
    def __init__(self):
        self.srv = None
        self.host = None
        self.port = int(os.environ.get("PORT", 5001))
        self.error = ""

    def bind(self, lan):
        host = "0.0.0.0" if lan else "127.0.0.1"
        if self.srv and self.host == host:
            return
        self.stop()
        from werkzeug.serving import make_server
        try:
            self.srv = make_server(host, self.port, core.app, threaded=True)
        except OSError as e:
            self.error = f"Port {self.port} belegt ({e}) – Netzwerkzugriff/Browser nicht verfügbar."
            core.log.warning(self.error)
            self.srv = None
            return
        self.host, self.error = host, ""
        core.BIND.update(host=host, port=self.port)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        core.log.info("Webserver auf %s:%s", host, self.port)

    def stop(self):
        if self.srv:
            self.srv.shutdown()
            self.srv.server_close()
            self.srv = None
            core.BIND.update(host="127.0.0.1")


# ---------------------------------------------------------------------------
# Videoanzeige
# ---------------------------------------------------------------------------
class VideoView(QWidget):
    clicked = Signal(float, float)

    def __init__(self, overlay):
        super().__init__()
        self.overlay = overlay
        self.img = None
        self._arr = None
        self.draw_mode = False
        self.setMinimumSize(480, 270)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_frame(self, arr):
        if arr is None:
            return
        self._arr = np.ascontiguousarray(arr)
        h, w = self._arr.shape[:2]
        self.img = QImage(self._arr.data, w, h, self._arr.strides[0], QImage.Format.Format_BGR888)
        self.update()

    def target_rect(self):
        fw, fh = (self.img.width(), self.img.height()) if self.img else core.cam.size
        s = min(self.width() / fw, self.height() / fh)
        w, h = fw * s, fh * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def set_draw(self, on):
        if on != self.draw_mode:
            self.draw_mode = on
            self.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#000"))
        r = self.target_rect()
        if self.img is not None:
            p.drawImage(r, self.img)
        else:
            p.setPen(QColor(C["dim"]))
            p.drawText(self.rect(), Qt.AlignCenter, "Kamera startet …")
        p.setRenderHint(QPainter.Antialiasing)
        try:
            self.overlay(p, r)
        except Exception as e:  # noqa: BLE001
            core.log.warning("Overlay: %s", e)
        p.end()

    def mousePressEvent(self, e):
        r = self.target_rect()
        pos = e.position()
        if r.contains(pos):
            self.clicked.emit((pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height())


# ---------------------------------------------------------------------------
# Programme
# ---------------------------------------------------------------------------
class FreeMode:
    def __init__(self, w):
        self.w = w
        self.targets, self.cur = [], []
        # Setup
        self.setup, L = card("Ziele markieren")
        self.kind = QComboBox()
        self.kind.addItem("Ringscheibe (Wertung)", "ring")
        self.kind.addItem("Zone (nur Treffer zählen)", "zone")
        self.kind.currentIndexChanged.connect(lambda *_: self.refresh())
        L.addWidget(self.kind)
        self.outer = QSpinBox()
        self.outer.setRange(1, 10)
        self.outer_lbl = lab("Äußerster Ring =")
        L.addLayout(hrow(self.outer_lbl, self.outer, stretch=[1, 0]))
        self.hint = lab()
        L.addWidget(self.hint)
        L.addLayout(hrow(btn("Punkt zurück", self.undo), btn("Nächstes Ziel", self.next_target)))
        self.tlist = QListWidget()
        self.tlist.setMaximumHeight(90)
        L.addWidget(self.tlist)
        L.addLayout(hrow(btn("Ziel löschen", self.del_target), btn("Letzte Ziele laden", self.load_last),
                         btn("Alle löschen", self.clear)))
        self.note = QLineEdit()
        self.note.setPlaceholderText("Notiz (z.B. PDP 5 m, stehend)")
        L.addWidget(self.note)
        self.bstart = btn("OK – Übung starten", self.start, primary=True)
        L.addWidget(self.bstart)
        self.err = lab("", "err")
        L.addWidget(self.err)
        # Lauf
        self.run, L = card("Session läuft")
        self.total = lab("0", "big")
        L.addWidget(self.total)
        self.k_shots, self.k_avg, self.k_miss = kv(L, "Schüsse"), kv(L, "Ø Ring"), kv(L, "Fehler (kein Ziel)")
        self.per = lab()
        L.addWidget(self.per)
        self.shots = lab("", "shots")
        L.addWidget(self.shots)
        L.addWidget(btn("Letzten Treffer löschen", lambda: post_ui("/api/hit/delete_last")))
        L.addWidget(btn("Session beenden", self.stop, primary=True))
        # Ergebnis
        self.res, L = card("Ergebnis")
        self.r_total = lab("0", "big")
        L.addWidget(self.r_total)
        self.r_shots, self.r_avg, self.r_dur = kv(L, "Schüsse"), kv(L, "Ø Ring"), kv(L, "Dauer")
        L.addWidget(btn("Gleiche Ziele, neue Session", self.again))
        L.addLayout(hrow(btn("Neue Ziele", self.new), btn("Verlauf", self.w.open_history)))
        self.refresh()

    def cards(self):
        return [self.setup, self.run, self.res]

    def click(self, x, y):
        self.cur.append([x, y])
        self.refresh()

    def refresh(self):
        ring = self.kind.currentData() == "ring"
        self.outer.setVisible(ring)
        self.outer_lbl.setVisible(ring)
        self.hint.setText(f"Punkte rund um den äußersten Wertungsring klicken (≥5 empfohlen). Aktuell: {len(self.cur)}"
                          if ring else f"Umriss der Zone per Klick setzen (≥3 Punkte). Aktuell: {len(self.cur)}")
        self.tlist.clear()
        for i, t in enumerate(self.targets):
            self.tlist.addItem(f"Z{i + 1} · {'Ring ' + str(t['outer']) + '–10' if t['kind'] == 'ring' else 'Zone'}"
                               f" · {len(t['points'])} Pkt")
        self.bstart.setEnabled(bool(self.targets) or len(self.cur) >= 3)

    def undo(self):
        if self.cur:
            self.cur.pop()
        self.refresh()

    def finish_current(self):
        if len(self.cur) < 3:
            return len(self.cur) == 0
        t = POST("/api/fit", {"kind": self.kind.currentData(), "points": self.cur, "outer": self.outer.value()})
        if t.get("error") or not isinstance(t.get("points"), list) or "kind" not in t:
            self.err.setText(t.get("error") or "Unvollständige Antwort des Anwendungsdienstes.")      # Ziel nicht übernommen, Punkte bleiben
            return False
        self.err.setText("")
        self.targets.append(t)
        self.cur = []
        self.refresh()
        return True

    def next_target(self):
        if len(self.cur) < 3:
            self.err.setText("Mindestens 3 Punkte.")
            return
        self.err.setText("")
        self.finish_current()

    def del_target(self):
        i = self.tlist.currentRow()
        if 0 <= i < len(self.targets):
            self.targets.pop(i)
        self.refresh()

    def load_last(self):
        self.targets = [t for t in GETL("/api/targets/last") if isinstance(t, dict)]
        self.cur = []
        self.err.setText(LAST_API_ERROR if LAST_API_ERROR else "" if self.targets else "Keine gespeicherten Ziele.")
        self.refresh()

    def clear(self):
        self.targets, self.cur = [], []
        self.refresh()

    def start(self):
        if self.cur and len(self.cur) < 3:
            self.err.setText("Aktuelles Ziel hat < 3 Punkte.")
            return
        if not self.finish_current():
            return
        r = POST("/api/session/start", {"targets": self.targets, "note": self.note.text()})
        if r.get("error"):
            self.err.setText(r["error"])
            return
        self.err.setText("")
        self.w.last_hit = 0
        self.w.set_mode("run")

    def update_run(self, st):
        hs, tl = st["hits"], st["session"]["targets"]
        scored = [h for h in hs if h["score"] is not None]
        total = sum(h["score"] for h in scored)
        miss = sum(1 for h in hs if h["target"] is None)
        has_ring = any(t["kind"] == "ring" for t in tl)
        self.total.setText(str(total))
        self.k_shots.setText(str(len(hs)))
        self.k_miss.setText(str(miss))
        denom = len(scored) + (miss if has_ring else 0)
        self.k_avg.setText(f"{total / denom:.2f}" if has_ring and denom else "–")
        lines = []
        for i, t in enumerate(tl):
            th = [h for h in hs if h["target"] == i]
            lines.append(f"Z{i + 1}: {len(th)} Sch." + (f" · {sum(h['score'] or 0 for h in th)} Ringe"
                                                         if t["kind"] == "ring" else ""))
        self.per.setText("\n".join(lines))
        self.shots.setText("  ".join(str(h["score"]) if h["score"] is not None else
                                     (f"Z{h['target'] + 1}" if h["target"] is not None else "✕") for h in hs[-40:]))

    def stop(self):
        r = POST("/api/session/stop")
        s = r.get("summary")
        if r.get("error") or not isinstance(s, dict) or not all(k in s for k in ("total", "shots", "avg", "started")) \
                or not isinstance(r.get("targets"), list):
            self.w.notify(r.get("error") or "Unvollständige Antwort beim Beenden der Session.")
            return
        self.r_total.setText(str(s["total"]))
        self.r_shots.setText(str(s["shots"]))
        self.r_avg.setText(str(s["avg"] if s["avg"] is not None else "–"))
        dur = round((s["ended"] or s["started"]) - s["started"])
        self.r_dur.setText(f"{dur // 60}:{dur % 60:02d} min")
        self.targets = r["targets"]
        self.w.set_mode("result")

    def again(self):
        r = POST("/api/session/start", {"targets": self.targets, "note": self.note.text()})
        if r.get("error"):
            self.w.notify(r["error"])
            return
        self.w.last_hit = 0
        self.w.set_mode("run")

    def new(self):
        self.targets, self.cur = [], []
        self.w.set_mode("setup")
        self.refresh()

    def overlay(self, p, r, mode, st):
        tl = st["session"]["targets"] if (mode == "run" and st and st.get("session")) else self.targets
        for i, t in enumerate(tl):
            draw_target(p, r, t, i)
        draw_area(p, r, area_of(*(t["points"] for t in tl if isinstance(t, dict) and isinstance(t.get("points"), list))))
        if mode == "setup" and self.cur:
            p.setPen(pen("#ffffff", 1.5, [5, 4]))
            p.setBrush(Qt.NoBrush)
            if len(self.cur) > 2:
                p.drawPolygon(qpoly(r, self.cur))
            else:
                p.drawPolyline(qpoly(r, self.cur))
            p.setBrush(QColor("#ffffff"))
            for x, y in self.cur:
                p.drawEllipse(qpt(r, x, y), 3, 3)
        if st:
            hs = st["hits"] if mode == "run" else st["test_hits"]
            for i, h in enumerate(hs):
                draw_hit(p, r, h, i == len(hs) - 1)


class SimMode:
    def __init__(self, w):
        self.w = w
        self.cfg = core.circles.config()
        self.corners, self.geom, self.rec_stage = [], None, None
        # Setup
        self.setup, L = card("Distanzsimulation")
        self.real, self.sim = QComboBox(), QComboBox()
        for v in self.cfg["real"]:
            self.real.addItem(f"{v} m", v)
        for v in self.cfg["sim"]:
            self.sim.addItem(f"{v} m", v)
        L.addLayout(hrow(lab("Real"), self.real, lab("Sim"), self.sim, stretch=[0, 1, 0, 1]))
        self.stage = QComboBox()
        L.addLayout(hrow(lab("Stufe"), self.stage, stretch=[0, 1]))
        self.rec = lab()
        L.addWidget(self.rec)
        self.n = QSpinBox()
        self.n.setRange(5, 100)
        L.addLayout(hrow(lab("Schuss/Serie"), self.n, stretch=[1, 0]))
        self.cal_on = QCheckBox("Kaliberzuschlag")
        self.cal = QDoubleSpinBox()
        self.cal.setRange(4, 12)
        self.cal.setSingleStep(0.1)
        self.cal.setSuffix(" mm")
        L.addLayout(hrow(self.cal_on, self.cal, stretch=[1, 0]))
        self.hand = QComboBox()
        self.hand.addItem("rechts", "R")
        self.hand.addItem("links", "L")
        L.addLayout(hrow(lab("Schusshand"), self.hand, stretch=[1, 0]))
        L.addLayout(hrow(btn("PDF Stufe", lambda: self.pdf(False)), btn("PDF alle Stufen", lambda: self.pdf(True))))
        self.calhint = lab()
        L.addWidget(self.calhint)
        L.addLayout(hrow(btn("Ecke zurück", self.undo), btn("Letzte Kalibrierung", self.last_cal)))
        self.k_mmpx, self.k_cpx, self.k_reff = kv(L, "Auflösung"), kv(L, "Kreis im Bild"), kv(L, "Trefferradius real")
        self.bstart = btn("Serie starten", lambda: self.start(), primary=True)
        L.addWidget(self.bstart)
        self.err = lab("", "err")
        L.addWidget(self.err)
        # Lauf
        self.run, L = card("Serie läuft")
        self.run_title = lab()
        L.addWidget(self.run_title)
        self.s_hits = lab("0", "big")
        L.addWidget(self.s_hits)
        self.s_n, self.s_rate, self.s_mpi, self.s_dev = (kv(L, "Schuss"), kv(L, "Trefferquote"),
                                                         kv(L, "Treffpunktlage"), kv(L, "Ø Abweichung"))
        self.s_shots = lab("", "shots")
        L.addWidget(self.s_shots)
        L.addWidget(btn("Letzten Schuss löschen", lambda: post_ui("/api/hit/delete_last")))
        L.addWidget(btn("Serie abbrechen", lambda: post_ui("/api/sim/stop"), primary=True))
        # Ergebnis
        self.res, L = card("Serienergebnis")
        self.r_title = lab()
        L.addWidget(self.r_title)
        self.r_rate = lab("–", "big")
        L.addWidget(self.r_rate)
        self.r_hits, self.r_mpi, self.r_dev = kv(L, "Treffer"), kv(L, "Treffpunktlage"), kv(L, "Ø Abweichung")
        self.r_tend = lab()
        L.addWidget(self.r_tend)
        self.r_rec = lab("", "rec")
        L.addWidget(self.r_rec)
        self.bnext = btn("Nächste Serie (Empfehlung)", self.next, primary=True)
        L.addWidget(self.bnext)
        L.addLayout(hrow(btn("Gleiche Stufe", self.same), btn("Einstellungen", self.back)))
        self.real.currentIndexChanged.connect(lambda *_: (self.stage_options(), self.preview()))
        self.sim.currentIndexChanged.connect(lambda *_: self.load_rec())
        self.stage.currentIndexChanged.connect(lambda *_: self.preview())
        for wdg in (self.n, self.cal):
            wdg.valueChanged.connect(lambda *_: self.preview())
        self.cal_on.toggled.connect(lambda *_: self.preview())
        self.hand.currentIndexChanged.connect(lambda *_: self.preview())

    def cards(self):
        return [self.setup, self.run, self.res]

    def init(self, s):
        for wdg in (self.real, self.sim, self.stage):
            wdg.blockSignals(True)
        set_combo(self.real, int(round(s["sim_real"])))
        set_combo(self.sim, int(round(s["sim_sim"])))
        self.n.setValue(int(s["sim_n"]))
        self.cal.setValue(float(s["sim_caliber"]))
        self.cal_on.setChecked(bool(s["sim_cal_on"]))
        set_combo(self.hand, s["sim_hand"])
        self.stage_options()
        for wdg in (self.real, self.sim, self.stage):
            wdg.blockSignals(False)

    def enter(self):
        c = self.w.state and self.w.state["settings"].get("sim_corners")
        if not self.corners and c and len(c) == 4:
            self.corners = [list(p) for p in c]
        self.load_rec()

    def stage_options(self):
        real, sim = self.real.currentData(), self.sim.currentData()
        cur = self.stage.currentData()
        self.stage.blockSignals(True)
        self.stage.clear()
        for i, d in enumerate(self.cfg["stages"]):
            self.stage.addItem(f"{i + 1} · Ø {d / 10:g} cm → {fmt1(d * real / sim)} mm{'  ★' if i == self.rec_stage else ''}", i)
        if cur is not None:
            set_combo(self.stage, cur)
        self.stage.blockSignals(False)

    def load_rec(self):
        r = GETD(f"/api/sim/recommend?sim={self.sim.currentData()}")
        if not r or "stage" not in r or "text" not in r:
            self.err.setText(LAST_API_ERROR or "Empfehlung nicht verfügbar.")
            return
        self.rec_stage = r["stage"]
        self.rec.setText("★ " + r["text"])
        self.stage_options()
        self.stage.blockSignals(True)
        set_combo(self.stage, r["stage"])
        self.stage.blockSignals(False)
        self.preview()

    def body(self, stage=None):
        return {"corners": self.corners, "real": self.real.currentData(), "sim": self.sim.currentData(),
                "stage": self.stage.currentData() if stage is None else stage, "n": self.n.value(),
                "caliber": self.cal.value(), "cal_on": self.cal_on.isChecked(), "hand": self.hand.currentData()}

    def click(self, x, y):
        if len(self.corners) < 4:
            self.corners.append([x, y])
            self.preview()

    def undo(self):
        if self.corners:
            self.corners.pop()
        self.preview()

    def last_cal(self):
        c = self.w.state and self.w.state["settings"].get("sim_corners")
        if c and len(c) == 4:
            self.corners = [list(p) for p in c]
            self.preview()
        else:
            self.err.setText("Keine gespeicherte Kalibrierung.")

    def preview(self):
        self.w.update_draw()
        self.calhint.setText(f"Scheibe drucken (100 %), aufhängen, dann Eckmarken 1–4 im Bild anklicken "
                             f"({len(self.corners)}/4)." if len(self.corners) < 4 else
                             "Kalibriert. Stufe/Distanz ändern aktualisiert die Vorschau.")
        self.err.setText("")
        if len(self.corners) < 4:
            self.geom = None
            self.bstart.setEnabled(False)
            for k in (self.k_mmpx, self.k_cpx, self.k_reff):
                k.setText("–")
            return
        r = POST("/api/sim/preview", self.body())
        if not r.get("ok") or "geom" not in r or "check" not in r:
            self.err.setText(r.get("error") or "Unvollständige Antwort des Anwendungsdienstes.")
            self.geom = None
            self.bstart.setEnabled(False)
            return
        self.geom, c = r["geom"], r["check"]
        self.k_mmpx.setText(f"{c['mm_per_px']} mm/px")
        self.k_cpx.setText(f"{c['circle_px']} px" if c["allowed"] else f"{c['circle_px']} px (min. {self.cfg['min_px']})")
        self.k_reff.setText(f"{fmt1(c['r_eff'])} mm (Kreis {fmt1(c['d_real'] / 2)} mm)")
        if not c["allowed"]:
            self.err.setText("Keine Stufe auswertbar – Kamera näher an die Scheibe." if c["min_stage_ok"] is None
                             else f"Mit dieser Kamera max. Stufe {c['min_stage_ok'] + 1}.")
        self.bstart.setEnabled(bool(c["allowed"]))

    def pdf(self, all_):
        st = "all" if all_ else self.stage.currentData()
        self.w.open_pdf(f"/sim/pdf?real={self.real.currentData()}&sim={self.sim.currentData()}&stage={st}",
                        f"lasergun_sim_{self.real.currentData()}m_{self.sim.currentData()}m_{st}.pdf")

    def start(self, stage=None):
        r = POST("/api/sim/start", self.body(stage))
        if r.get("error"):
            self.err.setText(r["error"])
            self.w.set_mode("simsetup")
            return
        self.w.last_hit = 0
        self.w.set_mode("simrun")

    @staticmethod
    def mpi_text(st, c):
        if st["mpi_x"] is None:
            return "–"
        t = st["tendency"]
        return f"{t['dir']} {fmt1(t['mm'])} mm (≈ {t['sim_mm']:g} mm @ {c['sim']:g} m)"

    def update_run(self, s):
        st, c = s["stats"], s["cfg"]
        self.run_title.setText(f"Stufe {c['stage'] + 1} · Ø {c['d_sim'] / 10:g} cm @ {c['sim']:g} m "
                               f"(real {fmt1(c['d_real'])} mm @ {c['real']:g} m)")
        self.s_hits.setText(f"{st['hits']} / {st['n']}")
        self.s_n.setText(f"{st['n']} / {c['n']}")
        self.s_rate.setText(pct(st["rate"]))
        self.s_mpi.setText(self.mpi_text(st, c))
        self.s_dev.setText("–" if st["mean_dev"] is None else f"{fmt1(st['mean_dev'])} mm")
        self.s_shots.setText(" ".join("●" if x["hit"] else "✕" for x in s["shots"]))

    def show_result(self, r):
        st, c, t = r["stats"], r["cfg"], r["stats"]["tendency"]
        self.r_title.setText(f"{'Serienergebnis' if r['complete'] else 'Serie abgebrochen'} · Stufe {c['stage'] + 1}"
                             f" · {c['real']:g}→{c['sim']:g} m")
        self.r_rate.setText(pct(st["rate"]))
        self.r_hits.setText(f"{st['hits']} / {st['n']}")
        self.r_mpi.setText(self.mpi_text(st, c))
        self.r_dev.setText("–" if st["mean_dev"] is None else f"{fmt1(st['mean_dev'])} mm (Kreisradius {fmt1(c['d_real'] / 2)} mm)")
        self.r_tend.setText((f"Systematische Ablage {t['dir']}. Deutet auf Abzugs-/Griffehler hin. Typisch: {t['hint']}"
                             if t and t["systematic"] else "Keine systematische Ablage – Streuung um die Mitte.") if t else "")
        self.r_rec.setText("★ " + r["rec"]["text"])
        self.rec_stage = r["rec"]["stage"]
        self.bnext.setText("Nächste Serie (Stufe halten)" if r["rec"]["stage"] == c["stage"]
                           else f"Nächste Serie: Stufe {r['rec']['stage'] + 1}")

    def next(self):
        set_combo(self.stage, self.rec_stage)
        self.start(self.rec_stage)

    def same(self):
        r = self.w.state and self.w.state.get("sim_result")
        self.start(r["cfg"]["stage"] if r else None)

    def back(self):
        post_ui("/api/sim/result/clear")
        self.w.set_mode("simsetup")
        self.load_rec()

    def overlay(self, p, r, mode, st):
        g, shots, stats = None, [], None
        if mode == "simsetup":
            g = self.geom
        elif st and st.get("sim"):
            g, shots, stats = st["sim"]["geom"], st["sim"]["shots"], st["sim"]["stats"]
        elif st and st.get("sim_result"):
            g, shots, stats = st["sim_result"]["geom"], st["sim_result"]["shots"], st["sim_result"]["stats"]
        corners = self.corners if mode == "simsetup" else (g["corners"] if g else [])
        draw_corners(p, r, corners)
        draw_area(p, r, area_of(corners) if len(corners) == 4 else None)
        if g:
            p.setBrush(Qt.NoBrush)
            p.setPen(pen(C["blue"], 1.5))
            p.drawPolygon(qpoly(r, g["circle"]))
            p.setPen(pen(QColor(255, 255, 255, 115), 1.5, [3, 3]))
            p.drawPolygon(qpoly(r, g["circle_eff"]))
            if stats and stats.get("mpi_norm") and shots:
                draw_cross(p, qpt(r, *stats["mpi_norm"]), C["yel"])
        if mode == "simsetup" and st:
            for i, h in enumerate(st["test_hits"]):
                draw_hit(p, r, h, i == len(st["test_hits"]) - 1)
        for i, s in enumerate(shots):
            draw_shot(p, r, s, i == len(shots) - 1, C["good"] if s["hit"] else C["acc"])


class GameMode:
    ZC = {"A": C["good"], "B": C["yel"]}

    def __init__(self, w):
        self.w = w
        self.cfg = core.wild.config()
        self.corners, self.geom, self.view, self.eff = [], None, "front", {}
        self.style = dict(self.cfg["style"])
        self.sim_wanted = None
        # Setup
        self.setup, L = card("Fangschuss")
        self.sp = QComboBox()
        for k, v in self.cfg["species"]:
            self.sp.addItem(v, k)
        L.addLayout(hrow(lab("Wildart"), self.sp, stretch=[0, 1]))
        self.vgroup = QButtonGroup(self.setup)
        vb = []
        for k, v in self.cfg["views"]:
            b = btn(v, checkable=True)
            b.setProperty("view", k)
            self.vgroup.addButton(b)
            vb.append(b)
        self.vgroup.buttonClicked.connect(lambda b: self.set_view(b.property("view")))
        L.addLayout(hrow(*vb))
        self.tip = lab()
        self.tip.setTextFormat(Qt.RichText)
        L.addWidget(self.tip)
        self.real, self.sim = QComboBox(), QComboBox()
        for v in self.cfg["real"]:
            self.real.addItem(f"{v} m", v)
        L.addLayout(hrow(lab("Real"), self.real, lab("Sim"), self.sim, stretch=[0, 1, 0, 2]))
        self.n = QSpinBox()
        self.n.setRange(1, 50)
        L.addLayout(hrow(lab("Schuss/Serie"), self.n, stretch=[1, 0]))
        # Darstellung
        self.bstyle = btn("▸ Darstellung Silhouette", self.toggle_style)
        L.addWidget(self.bstyle)
        self.stylebox = QWidget()
        S = QVBoxLayout(self.stylebox)
        S.setContentsMargins(0, 0, 0, 0)
        self.c_line, self.c_fill, self.c_ov = (btn("", lambda: self.pick("line")), btn("", lambda: self.pick("fill")),
                                               btn("", lambda: self.pick("ov")))
        for b in (self.c_line, self.c_fill, self.c_ov):
            b.setFixedWidth(44)
        self.w_line = QDoubleSpinBox()
        self.w_line.setRange(0.2, 2.5)
        self.w_line.setSingleStep(0.1)
        self.w_line.setSuffix(" mm")
        self.fill_on = QCheckBox("Füllung")
        self.w_ov = QSpinBox()
        self.w_ov.setRange(1, 10)
        self.w_ov.setSuffix(" px")
        S.addLayout(hrow(lab("Druck Umriss"), self.c_line, self.w_line, stretch=[1, 0, 0]))
        S.addLayout(hrow(self.fill_on, self.c_fill, stretch=[1, 0]))
        S.addLayout(hrow(lab("Bildschirm"), self.c_ov, self.w_ov, stretch=[1, 0, 0]))
        S.addWidget(lab("Helle Füllung + dunkler Umriss. Keine roten oder sehr dunklen Flächen im Trefferbereich – "
                        "sie schlucken den Laserpunkt. Nach Änderung PDF neu drucken."))
        S.addWidget(btn("Standard", self.style_reset))
        self.stylebox.setVisible(False)
        L.addWidget(self.stylebox)
        L.addLayout(hrow(btn("PDF Übung", lambda: self.pdf(self.ex())), btn("PDF Wildart", lambda: self.pdf(self.sp.currentData())),
                         btn("PDF alle", lambda: self.pdf("all"))))
        self.calhint = lab()
        L.addWidget(self.calhint)
        L.addLayout(hrow(btn("Ecke zurück", self.undo), btn("Letzte Kalibrierung", self.last_cal)))
        self.k_scale, self.k_mmpx, self.k_apx = kv(L, "Maßstab"), kv(L, "Auflösung"), kv(L, "Zone A im Bild")
        self.bstart = btn("Serie starten", self.start, primary=True)
        L.addWidget(self.bstart)
        self.err = lab("", "err")
        L.addWidget(self.err)
        # Lauf
        self.run, L = card("Serie läuft")
        self.run_title = lab()
        L.addWidget(self.run_title)
        self.g_pts = lab("0", "big")
        L.addWidget(self.g_pts)
        self.g_n = kv(L, "Schuss")
        self.g_a = kv(L, "A")
        self.g_b = kv(L, "B")
        self.g_c, self.g_m = kv(L, "Wild, kein Fangschuss"), kv(L, "Fehlschuss")
        self.g_mpi, self.g_noise = kv(L, "Treffpunktlage zu A"), kv(L, "Rauschen / Schwelle")
        self.g_last = lab()
        L.addWidget(self.g_last)
        self.g_shots = lab("", "shots")
        L.addWidget(self.g_shots)
        L.addWidget(btn("Letzten Schuss löschen", lambda: post_ui("/api/hit/delete_last")))
        L.addWidget(btn("Serie abbrechen", lambda: post_ui("/api/game/stop"), primary=True))
        # Ergebnis
        self.res, L = card("Ergebnis")
        self.r_title = lab()
        L.addWidget(self.r_title)
        self.r_rate = lab("–", "big")
        L.addWidget(self.r_rate)
        self.r_pts, self.r_cnt, self.r_kill = kv(L, "Punkte"), kv(L, "A / B / Wild / Fehl"), kv(L, "Sofort tödlich (A+B)")
        self.r_mpi, self.r_dev = kv(L, "Treffpunktlage zu A"), kv(L, "Ø Abstand zu A-Mitte")
        self.r_adv = lab("", "rec")
        L.addWidget(self.r_adv)
        L.addWidget(btn("Nächste Serie (gleiche Übung)", self.again, primary=True))
        L.addWidget(btn("Andere Übung / Einstellungen", self.back))
        self.sp.currentIndexChanged.connect(lambda *_: self.options())
        self.real.currentIndexChanged.connect(lambda *_: self.options())
        self.sim.currentIndexChanged.connect(lambda *_: self.preview())
        self.n.valueChanged.connect(lambda *_: self.preview())
        self.w_line.editingFinished.connect(self.style_save)
        self.w_ov.valueChanged.connect(lambda *_: self.style_save())
        self.fill_on.toggled.connect(lambda *_: self.style_save())

    def cards(self):
        return [self.setup, self.run, self.res]

    def ex(self):
        return f"{self.sp.currentData()}_{self.view}"

    def init(self, s, style):
        sp, vw = (s.get("game_ex") or "sau_front").split("_")
        self.sp.blockSignals(True)
        self.real.blockSignals(True)
        set_combo(self.sp, sp)
        set_combo(self.real, int(round(s["game_real"])))
        self.sp.blockSignals(False)
        self.real.blockSignals(False)
        self.view = vw
        self.n.setValue(int(s["game_n"]))
        self.sim_wanted = s["game_sim"]
        self.style_load(style or self.cfg["style"])

    def enter(self):
        s = self.w.state and self.w.state["settings"]
        c = s and (s.get("game_corners") or s.get("sim_corners"))
        if not self.corners and c and len(c) == 4:
            self.corners = [list(p) for p in c]
        self.options()

    # Darstellung
    def toggle_style(self):
        v = not self.stylebox.isVisible()
        self.stylebox.setVisible(v)
        self.bstyle.setText(("▾" if v else "▸") + " Darstellung Silhouette")

    def style_load(self, st):
        self.style = dict(self.cfg["style"], **(st or {}))
        for b, k in ((self.c_line, "line"), (self.c_fill, "fill"), (self.c_ov, "ov")):
            b.setStyleSheet(f"background:{self.style[k]}; border:1px solid {C['line']};")
        for wdg, val in ((self.w_line, self.style["line_w"]), (self.w_ov, self.style["ov_w"]),
                         (self.fill_on, self.style["fill_on"])):
            wdg.blockSignals(True)
            if isinstance(wdg, QCheckBox):
                wdg.setChecked(bool(val))
            else:
                wdg.setValue(val)
            wdg.blockSignals(False)

    def pick(self, key):
        col = QColorDialog.getColor(QColor(self.style[key]), self.w, "Farbe wählen")
        if col.isValid():
            self.style[key] = col.name()
            self.style_save()

    def style_save(self):
        self.style.update(line_w=self.w_line.value(), ov_w=self.w_ov.value(), fill_on=self.fill_on.isChecked())
        r = POST("/api/game/style", self.style)
        if r.get("ok") and isinstance(r.get("style"), dict):
            self.style_load(r["style"])
        elif r.get("error"):
            self.w.notify(r["error"])

    def style_reset(self):
        self.style = dict(self.cfg["style"])
        self.style_load(self.style)
        self.style_save()

    # Übung / Distanz
    def set_view(self, v):
        self.view = v
        self.options()

    def options(self):
        for b in self.vgroup.buttons():
            b.setChecked(b.property("view") == self.view)
        ex = self.cfg["exercises"][self.ex()]
        zs = " · ".join(f"<b style='color:{self.ZC[z[0]]}'>{z[0]}</b> {z[1]} ({self.cfg['points'][z[0]]} P.)"
                        for z in ex["zones"] if z[0] != "C")
        self.tip.setText(" ".join(ex["tip"]) + "<br>" + zs)
        want = self.sim_wanted if self.sim_wanted is not None else (self.sim.currentData() or 10)
        opts = [o for o in GETL(f"/api/game/options?ex={self.ex()}&real={self.real.currentData()}")
                if isinstance(o, dict) and "sim" in o and "eff" in o]
        self.eff = {o["sim"]: o["eff"] for o in opts}
        self.sim.blockSignals(True)
        self.sim.clear()
        for o in opts:
            self.sim.addItem(f"{o['sim']} m ✕" if o["eff"] is None else
                             f"{o['sim']} → {o['eff']} m" if o["eff"] != o["sim"] else f"{o['sim']} m", o["sim"])
        sims = [o["sim"] for o in opts]
        pick = want if want in sims else next((v for v in sims if v >= want), sims[-1] if sims else None)
        set_combo(self.sim, pick)
        self.sim.blockSignals(False)
        self.sim_wanted = None
        self.preview()

    def body(self):
        return {"corners": self.corners, "ex": self.ex(), "real": self.real.currentData(),
                "sim": self.sim.currentData(), "n": self.n.value()}

    def click(self, x, y):
        if len(self.corners) < 4:
            self.corners.append([x, y])
            self.preview()

    def undo(self):
        if self.corners:
            self.corners.pop()
        self.preview()

    def last_cal(self):
        s = self.w.state and self.w.state["settings"]
        c = s and (s.get("game_corners") or s.get("sim_corners"))
        if c and len(c) == 4:
            self.corners = [list(p) for p in c]
            self.preview()
        else:
            self.err.setText("Keine gespeicherte Kalibrierung.")

    def preview(self):
        self.w.update_draw()
        self.calhint.setText(f"PDF drucken (100 %), aufhängen, dann Eckmarken 1–4 im Bild anklicken ({len(self.corners)}/4)."
                             if len(self.corners) < 4 else "Kalibriert. Übung/Distanz wechseln aktualisiert die Vorschau.")
        self.err.setText("")
        sim = self.sim.currentData()
        eff = self.eff.get(sim, sim)
        real = self.real.currentData()
        self.k_scale.setText("passt nicht" if eff is None or not real else f"1:{fmt1(eff / real)} · {real} m ≙ {eff} m")
        if len(self.corners) < 4:
            self.geom = None
            self.bstart.setEnabled(False)
            self.k_mmpx.setText("–")
            self.k_apx.setText("–")
            return
        r = POST("/api/game/preview", self.body())
        if not r.get("ok") or "geom" not in r or "check" not in r:
            self.err.setText(r.get("error") or "Unvollständige Antwort des Anwendungsdienstes.")
            self.geom = None
            self.bstart.setEnabled(False)
            return
        self.geom, c = r["geom"], r["check"]
        self.k_mmpx.setText(f"{c['mm_per_px']} mm/px")
        self.k_apx.setText(f"{c['a_px']} px ({fmt1(c['a_mm'])} mm)" if c["allowed"] else f"{c['a_px']} px (min. {self.cfg['min_px']})")
        if not c["fits"]:
            self.err.setText("Zonen passen nicht aufs Blatt – größere Sim-Distanz.")
        elif not c["allowed"]:
            self.err.setText("Zone A zu klein im Kamerabild – Kamera näher oder kleinere Sim-Distanz.")
        self.bstart.setEnabled(bool(c["allowed"]))

    def pdf(self, ex):
        self.w.open_pdf(f"/game/pdf?real={self.real.currentData()}&sim={self.sim.currentData()}&ex={ex}",
                        f"lasergun_fangschuss_{ex}_{self.real.currentData()}m_{self.sim.currentData()}m.pdf")

    def start(self):
        r = POST("/api/game/start", self.body())
        if r.get("error"):
            self.err.setText(r["error"])
            self.w.set_mode("gamesetup")
            return
        self.w.last_hit = 0
        self.w.set_mode("gamerun")

    def zname(self, ex, zid):
        return next((z[1] for z in self.cfg["exercises"][ex]["zones"] if z[0] == zid), zid)

    @staticmethod
    def mpi(st):
        if st["mpi_x"] is None:
            return "–"
        return (f"{st['dir']} · {'rechts' if st['mpi_x'] >= 0 else 'links'} {fmt1(abs(st['mpi_x']))} cm, "
                f"{'hoch' if st['mpi_y'] >= 0 else 'tief'} {fmt1(abs(st['mpi_y']))} cm")

    def update_run(self, g, cam, thr):
        st, c, n = g["stats"], g["cfg"], g["stats"]["count"]
        self.run_title.setText(f"{c['title']} · {c['real']:g}→{c['sim']:g} m")
        self.g_pts.setText(f"{st['points']} / {st['max']}")
        self.g_n.setText(f"{st['n']} / {c['n']}")
        self.g_a.setText(f"{n['A']}  ({self.zname(c['ex'], 'A')})")
        has_b = any(z[0] == "B" for z in self.cfg["exercises"][c["ex"]]["zones"])
        self.g_b.setText(f"{n['B']}  ({self.zname(c['ex'], 'B')})" if has_b else "–")
        self.g_c.setText(str(n["C"]))
        self.g_m.setText(str(n["miss"]))
        self.g_mpi.setText(self.mpi(st))
        self.g_noise.setText(f"{cam['noise']} / {thr}")
        last = g["shots"][-1] if g["shots"] else None
        self.g_last.setText(f"Letzter: {(last['zone'] + ' – ') if last['zone'] else ''}{last['label']} · Peak {last.get('peak') or '–'}"
                            if last else "")
        self.g_shots.setText(" ".join(x["zone"] or "✕" for x in g["shots"]))

    def show_result(self, r):
        st, c, n = r["stats"], r["cfg"], r["stats"]["count"]
        self.r_title.setText(f"{'Ergebnis' if r['complete'] else 'Abgebrochen'} · {c['title']} · {c['real']:g}→{c['sim']:g} m")
        self.r_rate.setText("A " + pct(st["rate_a"]))
        self.r_pts.setText(f"{st['points']} / {st['max']}")
        self.r_cnt.setText(f"{n['A']} / {n['B']} / {n['C']} / {n['miss']}")
        self.r_kill.setText(pct(st["rate_kill"]))
        self.r_mpi.setText(self.mpi(st))
        self.r_dev.setText("–" if st["mean_dev"] is None else f"{fmt1(st['mean_dev'])} cm (am Stück)")
        self.r_adv.setText("★ " + r["advice"])

    def again(self):
        post_ui("/api/game/result/clear")
        self.start()

    def back(self):
        post_ui("/api/game/result/clear")
        self.w.set_mode("gamesetup")
        self.options()

    def overlay(self, p, r, mode, st):
        g, shots, stats = None, [], None
        if mode == "gamesetup":
            g = self.geom
        elif st and st.get("game"):
            g, shots, stats = st["game"]["geom"], st["game"]["shots"], st["game"]["stats"]
        elif st and st.get("game_result"):
            g, shots, stats = st["game_result"]["geom"], st["game_result"]["shots"], st["game_result"]["stats"]
        corners = self.corners if mode == "gamesetup" else (g["corners"] if g else [])
        draw_corners(p, r, corners)
        draw_area(p, r, area_of(corners) if len(corners) == 4 else None)
        if g:
            p.setBrush(Qt.NoBrush)
            p.setPen(pen(QColor(63, 182, 255, 130), 1, [4, 4]))
            p.drawPolygon(qpoly(r, g["frame"]))
            p.save()
            clip = qpoly(r, g["frame"])
            from PySide6.QtGui import QPainterPath
            path = QPainterPath()
            path.addPolygon(clip)
            p.setClipPath(path)
            w = self.style.get("ov_w", 3)
            for z in g["zones"]:
                if z["id"] == "C":
                    p.setPen(pen(QColor(0, 0, 0, 150), w + 2))
                    p.drawPolygon(qpoly(r, z["pts"]))
                    p.setPen(pen(self.style.get("ov", "#00e5ff"), w))
                    p.drawPolygon(qpoly(r, z["pts"]))
            for z in g["zones"]:
                if z["id"] != "C":
                    ww = max(2, w - 1)
                    p.setPen(pen(QColor(0, 0, 0, 150), ww + 2))
                    p.drawPolygon(qpoly(r, z["pts"]))
                    p.setPen(pen(self.ZC[z["id"]], ww))
                    p.drawPolygon(qpoly(r, z["pts"]))
            p.restore()
            if stats and stats.get("mpi_norm") and shots:
                draw_cross(p, qpt(r, *stats["mpi_norm"]), C["blue"])
        if mode == "gamesetup" and st:
            for i, h in enumerate(st["test_hits"]):
                draw_hit(p, r, h, i == len(st["test_hits"]) - 1)
        col = {"A": C["good"], "B": C["yel"], "C": C["orange"]}
        for i, s in enumerate(shots):
            draw_shot(p, r, s, i == len(shots) - 1, col.get(s["zone"], C["acc"]))


class DrillMode:
    """Reaktion: Zonen auf der echten Scheibe aufziehen, Zufalls-Startsignal, Zeit bis zum Treffer."""
    ZCOL = {"A": C["good"], "C": C["yel"], "D": C["orange"]}

    def __init__(self, w):
        self.w = w
        self.zones, self.cur, self.cls = [], [], "D"
        # Einstellungen
        self.setup, L = card("Reaktion (Zufalls-Startsignal)")
        self.dist = QComboBox()
        for d in core.drillmod.DISTANCES:
            self.dist.addItem(f"{d} m", d)
        L.addLayout(hrow(lab("Distanz"), self.dist, stretch=[1, 0]))
        L.addWidget(lab("Trefferzonen auf der aufgehängten Scheibe aufziehen: Klasse wählen, Eckpunkte anklicken, "
                        "„Zone abschließen“. Vorrang A vor C vor D – Reihenfolge egal."))
        self.cgroup = QButtonGroup(self.setup)
        cb = []
        for k, txt in (("A", "A  +0"), ("C", "C  +0,5"), ("D", "D  +1,5")):
            b = btn(txt, checkable=True)
            b.setProperty("cls", k)
            b.setStyleSheet(f"QPushButton:checked {{ background:{self.ZCOL[k]}; color:#000; border-color:{self.ZCOL[k]}; }}")
            self.cgroup.addButton(b)
            cb.append(b)
        self.cgroup.buttonClicked.connect(lambda b: self.set_cls(b.property("cls")))
        L.addLayout(hrow(*cb))
        self.hint = lab()
        L.addWidget(self.hint)
        L.addWidget(lab("Der gestrichelte Rahmen um die Zonen ist der Zielbereich: Treffer außerhalb (zum Beispiel Spiegelungen) "
                        "gelten vor dem Startsignal nicht als Fehlstart und werden nur als Testtreffer angezeigt."))
        L.addLayout(hrow(btn("Punkt zurück", self.undo), btn("Zone abschließen", self.finish_zone, primary=True)))
        self.zlist = QListWidget()
        self.zlist.setMaximumHeight(100)
        L.addWidget(self.zlist)
        L.addLayout(hrow(btn("Zone löschen", self.del_zone), btn("Letzte", self.load_last), btn("Alle weg", self.clear)))
        self.dmin, self.dmax, self.tout, self.pause = (QDoubleSpinBox(), QDoubleSpinBox(), QDoubleSpinBox(),
                                                       QDoubleSpinBox())
        for sp, lo, hi in ((self.dmin, 0.5, 20), (self.dmax, 0.5, 30), (self.tout, 1, 15), (self.pause, 1, 15)):
            sp.setRange(lo, hi)
            sp.setSingleStep(0.5)
            sp.setDecimals(1)
            sp.setSuffix(" s")
        L.addLayout(hrow(lab("Signal nach"), self.dmin, lab("bis"), self.dmax, stretch=[0, 1, 0, 1]))
        L.addLayout(hrow(lab("Zeitlimit je Schuss"), self.tout, stretch=[1, 0]))
        L.addLayout(hrow(lab("Pause zwischen Runden"), self.pause, stretch=[1, 0]))
        self.n = QSpinBox()
        self.n.setRange(1, 100)
        L.addLayout(hrow(lab("Schuss/Serie"), self.n, stretch=[1, 0]))
        self.pen = {}
        for k in ("A", "C", "D", "miss"):
            sp = QDoubleSpinBox()
            sp.setRange(0, 30)
            sp.setSingleStep(0.5)
            sp.setDecimals(1)
            sp.setSuffix(" s")
            self.pen[k] = sp
        L.addWidget(lab("Strafzeit je Zone"))
        L.addLayout(hrow(lab("A"), self.pen["A"], lab("C"), self.pen["C"], stretch=[0, 1, 0, 1]))
        L.addLayout(hrow(lab("D"), self.pen["D"], lab("Fehl"), self.pen["miss"], stretch=[0, 1, 0, 1]))
        self.comp = QSpinBox()
        self.comp.setRange(-500, 500)
        self.comp.setSuffix(" ms")
        L.addLayout(hrow(lab("Zusätzlicher Zeitausgleich"), self.comp, stretch=[1, 0]))
        self.timing = lab()
        L.addWidget(self.timing)
        L.addWidget(btn("Ton testen", self.test_beep))
        self.bstart = btn("Serie starten  (Leertaste)", self.start, primary=True)
        L.addWidget(self.bstart)
        self.err = lab("", "err")
        L.addWidget(self.err)
        # Lauf
        self.run, L = card("Reaktion läuft")
        self.phase = lab("Bereit …", "big")
        L.addWidget(self.phase)
        self.k_round, self.k_last = kv(L, "Runde"), kv(L, "Letzter Schuss")
        self.k_mean, self.k_best, self.k_tot = kv(L, "Ø Reaktion"), kv(L, "Bestzeit"), kv(L, "Ø Gesamt (inkl. Strafe)")
        self.k_cnt, self.k_early = kv(L, "A / C / D / Fehl"), kv(L, "Fehlstarts")
        self.shots = lab("", "shots")
        L.addWidget(self.shots)
        L.addWidget(btn("Serie abbrechen  (Esc)", self.stop, primary=True))
        # Ergebnis
        self.res, L = card("Ergebnis Reaktion")
        self.r_title = lab()
        L.addWidget(self.r_title)
        self.r_mean = lab("–", "big")
        L.addWidget(self.r_mean)
        self.r_best, self.r_med, self.r_sd = kv(L, "Bestzeit"), kv(L, "Median"), kv(L, "Streuung (σ)")
        self.r_tot, self.r_sum = kv(L, "Ø Gesamt (inkl. Strafe)"), kv(L, "Summe Gesamtzeit")
        self.r_cnt, self.r_early = kv(L, "A / C / D / Fehl"), kv(L, "Fehlstarts")
        self.r_list = lab("", "shots")
        L.addWidget(self.r_list)
        self.r_info = lab()
        L.addWidget(self.r_info)
        self.r_err = lab("", "err")
        L.addWidget(self.r_err)
        L.addWidget(btn("Nächste Serie  (Leertaste)", self.again, primary=True))
        L.addWidget(btn("Zonen / Einstellungen", self.back))
        self.set_cls("D")

    def cards(self):
        return [self.setup, self.run, self.res]

    def init(self, s):
        set_combo(self.dist, int(round(s.get("drill_distance", 3))))
        self.dmin.setValue(float(s.get("drill_dmin", 2)))
        self.dmax.setValue(float(s.get("drill_dmax", 5)))
        self.tout.setValue(float(s.get("drill_timeout", 4)))
        self.pause.setValue(float(s.get("drill_pause", 3)))
        self.n.setValue(int(s.get("drill_n", 10)))
        pen = dict(core.drillmod.PEN_DEFAULT, **(s.get("drill_pen") or {}))
        for k, sp in self.pen.items():
            sp.setValue(float(pen[k]))
        self.comp.setValue(int(s.get("drill_comp_ms", 0)))
        if not self.zones and s.get("drill_zones"):
            self.zones = [dict(z) for z in s["drill_zones"]]
        self.refresh()

    def enter(self):
        self.refresh()

    def set_cls(self, k):
        self.cls = k
        for b in self.cgroup.buttons():
            b.setChecked(b.property("cls") == k)
        self.refresh()

    def click(self, x, y):
        self.cur.append([x, y])
        self.refresh()

    def undo(self):
        if self.cur:
            self.cur.pop()
        self.refresh()

    def finish_zone(self):
        if len(self.cur) < 3:
            self.err.setText("Mindestens 3 Punkte je Zone (Rechteck: 4 Ecken).")
            return False
        self.zones.append({"cls": self.cls, "points": self.cur})
        self.cur = []
        self.err.setText("")
        self.refresh()
        return True

    def del_zone(self):
        i = self.zlist.currentRow()
        if 0 <= i < len(self.zones):
            self.zones.pop(i)
        self.refresh()

    def load_last(self):
        z = (self.w.state or {}).get("settings", {}).get("drill_zones") or core.settings.get("drill_zones") or []
        self.zones, self.cur = [dict(x) for x in z], []
        self.err.setText("" if z else "Keine gespeicherten Zonen.")
        self.refresh()

    def clear(self):
        self.zones, self.cur = [], []
        self.refresh()

    def refresh(self):
        self.hint.setText(f"Zone {self.cls}: Punkte im Bild klicken – aktuell {len(self.cur)}. "
                          f"Gesamt {len(self.zones)} Zone(n).")
        self.zlist.clear()
        for i, z in enumerate(self.zones):
            self.zlist.addItem(f"{i + 1}. Zone {z['cls']} · {len(z['points'])} Punkte")
        cam = (self.w.state or {}).get("camera", {})
        s = (self.w.state or {}).get("settings", core.settings)
        exp = 0 if s.get("auto_exposure") else int(s.get("exposure", 0)) / 20
        fps = cam.get("fps") or 0
        res = f"Bildabstand {1000 / fps:.0f} ms ({fps:.0f} fps)" if fps else "Bildabstand von der Bildrate abhängig"
        self.timing.setText(
            f"Anwendungsseitige Zeitmessung, nicht kalibriert: Startsignal → Zeitpunkt, zu dem die Kamera das Bild mit dem "
            f"Laserpunkt geliefert hat, abzüglich halber Belichtung ({exp:.0f} ms){' und Ausgleich' if self.comp.value() else ''}. "
            f"{res}. Verzögerungen von Kamera, Treiber und Lautsprecher sind nicht enthalten und lassen sich nur über den "
            f"Zeitausgleich berücksichtigen.")
        self.w.update_draw()

    def body(self):
        return {"zones": self.zones, "distance": self.dist.currentData(), "n": self.n.value(),
                "dmin": self.dmin.value(), "dmax": self.dmax.value(), "timeout": self.tout.value(),
                "pause": self.pause.value(), "comp_ms": self.comp.value(),
                "pen": {k: sp.value() for k, sp in self.pen.items()}}

    def test_beep(self):
        r = POST("/api/drill/beep")
        self.err.setText(r.get("error", ""))
        if r.get("ok") and all(k in r for k in ("audio", "latency_ms", "uncertainty_ms")):
            self.timing.setText(f"Ton: {r['audio']} · Ausgabelatenz {r['latency_ms']} ms · geschätzte Unsicherheit des "
                                f"Startzeitpunkts ± {r['uncertainty_ms']} ms (Schätzwert, nicht gemessen)"
                                + ("" if r["audio"] == "präzise" else " – sounddevice fehlt, Systemplayer mit geschätzter Latenz"))

    def start(self):
        if self.cur and not self.finish_zone():
            return
        r = POST("/api/drill/start", self.body())
        if r.get("error"):
            self.err.setText(r["error"])
            self.w.set_mode("drillsetup")
            return
        self.err.setText("")
        self.w.last_hit = 0
        self.w.set_mode("drillrun")

    def stop(self):
        post_ui("/api/drill/stop")

    def again(self):
        post_ui("/api/drill/result/clear")
        self.start()

    def back(self):
        post_ui("/api/drill/result/clear")
        self.w.set_mode("drillsetup")
        self.refresh()

    @staticmethod
    def sec(v):
        return "–" if v is None else f"{v:.3f} s".replace(".", ",")

    def update_run(self, d):
        st, s, c = d["stats"], d["state"], d["cfg"]
        ph = s["phase"]
        last = next((x for x in reversed(d["shots"])), None)
        if ph == "live":
            self.phase.setText("SIGNAL!")
            self.phase.setStyleSheet(f"color:{C['acc']}")
        elif ph == "wait":
            self.phase.setText("Achtung …")
            self.phase.setStyleSheet(f"color:{C['yel']}")
        else:
            self.phase.setText(self.sec(last["rt"]) if last and last["rt"] is not None else "Bereit …")
            self.phase.setStyleSheet("")
        self.k_round.setText(f"{s['round']} / {s['n']} · {c['distance']:g} m")
        self.k_last.setText(self.shot_text(last) if last else "–")
        self.k_mean.setText(self.sec(st["mean_rt"]))
        self.k_best.setText(self.sec(st["best_rt"]))
        self.k_tot.setText(self.sec(st["mean_total"]))
        n = st["count"]
        self.k_cnt.setText(f"{n['A']} / {n['C']} / {n['D']} / {n['miss']}")
        self.k_early.setText(str(st["early"]))
        self.shots.setText(self.list_text(d["shots"]))

    def shot_text(self, x):
        if x["early"]:
            return "Fehlstart"
        if x["rt"] is None:
            return f"Zeit überschritten (+{x['penalty']:g} s)"
        return f"{self.sec(x['rt'])} · {x['zone'] or 'Fehl'} +{x['penalty']:g} = {self.sec(x['total'])}"

    def list_text(self, shots):
        out = []
        for x in shots[-30:]:
            out.append("FS" if x["early"] else ("—" if x["rt"] is None else f"{x['rt']:.2f}{x['zone'] or '✕'}"))
        return "  ".join(out)

    def show_result(self, r):
        st, c, n = r["stats"], r["cfg"], r["stats"]["count"]
        self.r_title.setText(f"{'Ergebnis' if r['complete'] else 'Abgebrochen'} · {c['distance']:g} m · "
                             f"{st['n']} Schuss · Signal {c['dmin']:g}–{c['dmax']:g} s")
        self.r_mean.setText("Ø " + self.sec(st["mean_rt"]))
        self.r_best.setText(self.sec(st["best_rt"]))
        self.r_med.setText(self.sec(st["median_rt"]))
        self.r_sd.setText(self.sec(st["sd_rt"]))
        self.r_tot.setText(self.sec(st["mean_total"]))
        self.r_sum.setText(self.sec(st["sum_total"]))
        self.r_cnt.setText(f"{n['A']} / {n['C']} / {n['D']} / {n['miss']}")
        self.r_early.setText(str(st["early"]))
        self.r_list.setText(self.list_text(r["shots"]))
        frame = f"Bildabstand {c['frame_ms']} ms" if c.get("frame_ms") else "Bildabstand unbekannt"
        self.r_info.setText(f"Ton: {c.get('audio', '?')} (Unsicherheit ca. ± {c.get('audio_uncertainty_ms', '?')} ms, geschätzt) · "
                            f"{frame} · Belichtungsausgleich {c.get('exposure_comp_ms', 0):g} ms"
                            + (f" · Ausgleich {c['comp_ms']} ms" if c.get("comp_ms") else "")
                            + " · anwendungsseitige Messung, nicht kalibriert")
        self.r_err.setText(r.get("error") or "")

    def overlay(self, p, r, mode, st):
        zones = self.zones
        if mode != "drillsetup" and st:
            src = st.get("drill") or st.get("drill_result")
            if src:
                zones = src["cfg"]["zones"]
        for cls in ("D", "C", "A"):
            for z in zones:
                if z["cls"] != cls:
                    continue
                col = QColor(self.ZCOL[cls])
                fillc = QColor(col)
                fillc.setAlpha(40)
                p.setBrush(fillc)
                p.setPen(pen(QColor(0, 0, 0, 150), 4))
                p.drawPolygon(qpoly(r, z["points"]))
                p.setPen(pen(col, 2))
                p.drawPolygon(qpoly(r, z["points"]))
                cx = sum(x for x, _ in z["points"]) / len(z["points"])
                ys = [y for _, y in z["points"]]
                p.setFont(mono(11))
                p.drawText(qpt(r, cx, min(ys)) + QPointF(-4, 16), cls)
        draw_area(p, r, core.drillmod.hit_area(zones))              # Treffer außerhalb zählen vor dem Signal nicht (Spiegelungen)
        if mode == "drillsetup" and self.cur:
            col = QColor(self.ZCOL[self.cls])
            p.setBrush(Qt.NoBrush)
            p.setPen(pen(col, 1.5, [5, 4]))
            if len(self.cur) > 2:
                p.drawPolygon(qpoly(r, self.cur))
            else:
                p.drawPolyline(qpoly(r, self.cur))
            p.setBrush(col)
            for x, y in self.cur:
                p.drawEllipse(qpt(r, x, y), 3, 3)
        if st and mode in ("drillsetup", "drillrun"):
            th = st["test_hits"]
            for i, h in enumerate(th):
                draw_hit(p, r, h, i == len(th) - 1)
        src = (st or {}).get("drill") or (st or {}).get("drill_result") if mode != "drillsetup" else None
        if src:
            shots = [x for x in src["shots"] if x["x"] is not None]
            col = {"A": C["good"], "C": C["yel"], "D": C["orange"]}
            for i, x in enumerate(shots):
                draw_shot(p, r, x, i == len(shots) - 1, C["dim"] if x["early"] else col.get(x["zone"], C["acc"]))


# ---------------------------------------------------------------------------
# Verlauf
# ---------------------------------------------------------------------------
class Chart(QWidget):
    def __init__(self):
        super().__init__()
        self.pts = []
        self.setMinimumHeight(180)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        L, R, T, B = 34, 10, 10, 24
        pw, ph = W - L - R, H - T - B
        p.setFont(mono(9, False))
        for v in range(0, 11, 2):
            y = T + ph - v / 10 * ph
            p.setPen(QColor(C["line"]))
            p.drawLine(QPointF(L, y), QPointF(W - R, y))
            p.setPen(QColor(C["dim"]))
            p.drawText(QPointF(8, y + 4), str(v))
        pts = self.pts
        if not pts:
            p.setPen(QColor(C["dim"]))
            p.drawText(self.rect(), Qt.AlignCenter, "Ab 2 Sessions mit Ringscheibe wird ein Verlauf angezeigt.")
            return
        X = lambda i: L + (pw / 2 if len(pts) == 1 else i / (len(pts) - 1) * pw)  # noqa: E731
        Y = lambda v: T + ph - v / 10 * ph  # noqa: E731
        p.setPen(pen(C["acc"], 2))
        p.drawPolyline(QPolygonF([QPointF(X(i), Y(s["avg"])) for i, s in enumerate(pts)]))
        if len(pts) >= 5:
            mv = []
            for i in range(len(pts)):
                w = pts[max(0, i - 4):i + 1]
                mv.append(QPointF(X(i), Y(sum(s["avg"] for s in w) / len(w))))
            p.setPen(pen(C["yel"], 1.5, [4, 4]))
            p.drawPolyline(QPolygonF(mv))
        p.setBrush(QColor(C["acc"]))
        p.setPen(Qt.NoPen)
        for i, s in enumerate(pts):
            p.drawEllipse(QPointF(X(i), Y(s["avg"])), 3, 3)


class Snapshot(QWidget):
    def __init__(self):
        super().__init__()
        self.img, self.sess = None, None
        self.setMinimumHeight(220)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#000"))
        if not self.sess:
            return
        fw, fh = (self.img.width(), self.img.height()) if self.img else (self.sess.get("frame_w") or 1280,
                                                                         self.sess.get("frame_h") or 720)
        s = min(self.width() / fw, self.height() / fh)
        r = QRectF((self.width() - fw * s) / 2, (self.height() - fh * s) / 2, fw * s, fh * s)
        if self.img:
            p.drawImage(r, self.img)
        p.setRenderHint(QPainter.Antialiasing)
        for i, t in enumerate(self.sess["targets"]):
            draw_target(p, r, t, i)
        hs = self.sess["hits"]
        for i, h in enumerate(hs):
            draw_hit(p, r, h, i == len(hs) - 1)


def table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    return t


def fill(t, rows):
    t.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            t.setItem(i, j, QTableWidgetItem(str(v)))


def confirm_delete(parent, title, text):
    """Sicherheitsabfrage vor dem endgültigen Löschen. True nur bei ausdrücklichem „Löschen“; Abbrechen ist Vorgabe."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle(title)
    box.setText(text)
    yes = box.addButton("Löschen", QMessageBox.DestructiveRole)
    no = box.addButton("Abbrechen", QMessageBox.RejectRole)
    box.setDefaultButton(no)
    box.setEscapeButton(no)
    box.exec()
    return box.clickedButton() is yes


class History(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("LaserGun – Verlauf")
        self.resize(1100, 720)
        tabs = QTabWidget()
        lay = QVBoxLayout(self)
        self.load_msg = lab("", "err")
        lay.addWidget(self.load_msg)
        lay.addWidget(tabs)
        self._errs = []
        # Sessions
        w1 = QWidget()
        h = QHBoxLayout(w1)
        left = QVBoxLayout()
        self.chart = Chart()
        left.addWidget(lab("Entwicklung Ø Ring pro Session (rot), gleitender Schnitt über 5 (gelb)"))
        left.addWidget(self.chart)
        self.t_sess = table(["Datum", "Notiz", "Ziele", "Schüsse", "Summe", "Ø"])
        self.t_sess.itemSelectionChanged.connect(self.show_session)
        left.addWidget(self.t_sess, 1)
        h.addLayout(left, 3)
        det, D = card("Session")
        self.snap = Snapshot()
        D.addWidget(self.snap)
        self.d_info = lab()
        D.addWidget(self.d_info)
        D.addWidget(btn("Session löschen", self.del_session))
        D.addStretch(1)
        h.addWidget(det, 2)
        tabs.addTab(w1, "Sessions")
        # Distanzsimulation
        w2 = QWidget()
        v2 = QVBoxLayout(w2)
        self.sim_recs = lab("", "rec")
        v2.addWidget(self.sim_recs)
        self.t_sim = table(["Datum", "Real→Sim", "Stufe", "Treffer", "Quote", "Lage", "Ø Abw."])
        v2.addWidget(self.t_sim, 1)
        v2.addWidget(btn("Ausgewählte Serie löschen", self.del_sim))
        tabs.addTab(w2, "Distanzsimulation")
        # Fangschuss
        w3 = QWidget()
        v3 = QVBoxLayout(w3)
        self.gm_sum = lab()
        v3.addWidget(self.gm_sum)
        self.t_gm = table(["Datum", "Übung", "Real→Sim", "A / B / Wild / Fehl", "A-Quote", "Punkte", "Lage"])
        v3.addWidget(self.t_gm, 1)
        v3.addWidget(btn("Ausgewählte Serie löschen", self.del_game))
        tabs.addTab(w3, "Fangschuss")
        # Reaktion
        w4 = QWidget()
        v4 = QVBoxLayout(w4)
        self.dr_sum = lab()
        v4.addWidget(self.dr_sum)
        self.t_dr = table(["Datum", "Distanz", "Schuss", "Ø Reaktion", "Best", "Median", "Ø Gesamt", "A / C / D / Fehl", "Fehlstart"])
        self.t_dr.itemSelectionChanged.connect(self.show_drill)
        v4.addWidget(self.t_dr, 1)
        self.dr_detail = lab("", "shots")
        v4.addWidget(self.dr_detail)
        v4.addWidget(btn("Ausgewählte Serie löschen", self.del_drill))
        tabs.addTab(w4, "Reaktion")
        import dsb_ui
        w5, self.reload_dsb = dsb_ui.history_tab(self, sys.modules[__name__])
        tabs.addTab(w5, "DSB 2.53")
        self.reload()

    def lst(self, path):
        """Liste für den Verlauf laden; ein Fehler wird gesammelt und oben angezeigt statt eine leere Liste still zu zeigen."""
        rows = GETL(path)
        if LAST_API_ERROR:
            self._errs.append(LAST_API_ERROR)
        return [r for r in rows if isinstance(r, dict)]

    def section(self, what, fn):
        try:
            fn()
        except Exception:  # noqa: BLE001
            core.log.exception("Verlauf: %s lässt sich nicht anzeigen", what)
            self._errs.append(f"{what}: unerwartete Daten")

    def reload(self):
        self._errs = []
        self.section("Sessions", self.reload_sessions)
        self.section("Distanzsimulation", self.reload_sims)
        self.section("Fangschuss", self.reload_games)
        self.section("Reaktion", self.reload_drill)
        self.section("DSB 2.53", self.reload_dsb)
        self.load_msg.setText(("Der Verlauf konnte nicht vollständig geladen werden: " + "; ".join(dict.fromkeys(self._errs)))
                              if self._errs else "")

    def reload_sessions(self):
        self.sessions = self.lst("/api/sessions")
        fill(self.t_sess, [[fdate(s["started"]), s["note"] or "", s["n_targets"], s["shots"], s["total"],
                            s["avg"] if s["avg"] is not None else "–"] for s in self.sessions])
        self.chart.pts = [s for s in reversed(self.sessions) if s["avg"] is not None]
        self.chart.update()

    def reload_sims(self):
        self.sims = self.lst("/api/sim/series")
        fill(self.t_sim, [[fdate(s["started"]), f"{s['real_m']:g}→{s['sim_m']:g} m", f"{s['stage'] + 1} · Ø {s['d_sim'] / 10:g} cm",
                           f"{s['n_hits']}/{s['n_shots']}" + ("" if s["complete"] else " (abgebr.)"),
                           f"{round(s['n_hits'] / s['n_shots'] * 100)} %" if s["n_shots"] else "–",
                           (("⚠ " if s["tendency"]["systematic"] else "") + f"{s['tendency']['dir']} {s['tendency']['mm']} mm")
                           if s.get("tendency") else "–", f"{s['mean_dev']} mm" if s["mean_dev"] is not None else "–"]
                          for s in self.sims])
        dists = sorted({s["sim_m"] for s in self.sims if s["complete"]})
        lines = []
        for d in dists:
            r = GETD(f"/api/sim/recommend?sim={d}")
            lines.append(f"{d:g} m: " + (r["text"] if r and isinstance(r.get("text"), str) else "Empfehlung nicht verfügbar."))
        self.sim_recs.setText("\n".join(lines) or "Noch keine abgeschlossenen Serien.")

    def reload_games(self):
        self.games = self.lst("/api/game/series")
        ex = core.wild.config()["exercises"]
        title = lambda e: ex.get(e, {}).get("title", e)  # noqa: E731
        fill(self.t_gm, [[fdate(s["started"]), title(s["exercise"]), f"{s['real_m']:g}→{s['sim_m']:g} m",
                          f"{s['n_a']} / {s['n_b']} / {s['n_c']} / {s['n_miss']}" + ("" if s["complete"] else " (abgebr.)"),
                          f"{round(s['n_a'] / s['n_shots'] * 100)} %" if s["n_shots"] else "–", f"{s['points']}/{5 * s['n_shots']}",
                          f"{s['dir']} {math.hypot(s['mpi_x'], s['mpi_y']):.1f} cm" if s.get("dir") else "–"]
                         for s in self.games])
        by = {}
        for s in self.games:
            if s["complete"] and s["n_shots"]:
                b = by.setdefault(s["exercise"], [0, 0, 0, 0])
                b[0] += 1
                b[1] += s["n_shots"]
                b[2] += s["n_a"]
                b[3] += s["n_a"] + s["n_b"]
        self.gm_sum.setText("\n".join(f"{title(e)}: {b[0]} Serien · A {round(b[2] / b[1] * 100)} % · tödlich {round(b[3] / b[1] * 100)} %"
                                      for e, b in by.items()) or "Noch keine abgeschlossenen Serien.")

    @staticmethod
    def dsec(v):
        return "–" if v is None else f"{v:.3f}".replace(".", ",")

    def reload_drill(self):
        sec = self.dsec
        self.drills = self.lst("/api/drill/series")
        fill(self.t_dr, [[fdate(s["started"]), f"{s['distance']:g} m", f"{s['n_shots']}/{s['n_planned']}"
                          + ("" if s["complete"] else " (abgebr.)"), sec(s["mean_rt"]), sec(s["best_rt"]),
                          sec(s["median_rt"]), sec(s["mean_total"]),
                          f"{s['n_a']} / {s['n_c']} / {s['n_d']} / {s['n_miss']}", s["n_early"]] for s in self.drills])
        lines = []
        for d in sorted({s["distance"] for s in self.drills if s["complete"] and s["mean_rt"] is not None}):
            ss = [s for s in self.drills if s["distance"] == d and s["complete"] and s["mean_rt"] is not None]
            last5 = ss[:5]
            tot = [s["mean_total"] for s in last5 if s["mean_total"] is not None]
            lines.append(f"{d:g} m: {len(ss)} Serien · letzte {len(last5)}: Ø Reaktion "
                         f"{sec(sum(s['mean_rt'] for s in last5) / len(last5))} s · Bestzeit {sec(min(s['best_rt'] for s in ss))} s"
                         + (f" · Ø Gesamt {sec(sum(tot) / len(tot))} s" if tot else ""))
        self.dr_sum.setText("\n".join(lines) or "Noch keine abgeschlossenen Reaktions-Serien.")
        self.dr_detail.setText("")

    def show_drill(self):
        i = self.t_dr.currentRow()
        if not (0 <= i < len(self.drills)):
            return
        d = GETD(f"/api/drill/series/{self.drills[i]['id']}")
        if not d or not isinstance(d.get("shots"), list) or not isinstance(d.get("cfg"), dict):
            self.dr_detail.setText(("Serie konnte nicht geladen werden: " + LAST_API_ERROR) if LAST_API_ERROR else "")
            return
        pen = d["cfg"].get("pen", {})
        rows = []
        for x in d["shots"]:
            if x["early"]:
                rows.append(f"{x['idx']:>2}  Fehlstart")
            elif x["rt"] is None:
                rows.append(f"{x['idx']:>2}  Zeit überschritten  +{x['penalty']:g} s = {self.dsec(x['total'])} s")
            else:
                rows.append(f"{x['idx']:>2}  {self.dsec(x['rt'])} s  Zone {x['zone'] or 'Fehl'}  +{x['penalty']:g} s = {self.dsec(x['total'])} s")
        c = d["cfg"]
        self.dr_detail.setText("\n".join(rows) + f"\nTon: {c.get('audio', '?')} · anwendungsseitige Messung, nicht kalibriert"
                               + (f" · Strafzeiten A {pen.get('A', 0):g} / C {pen.get('C', 0):g} / D {pen.get('D', 0):g} / Fehl {pen.get('miss', 0):g} s"
                                  if pen else ""))

    def del_drill(self):
        i = self.t_dr.currentRow()
        if 0 <= i < len(self.drills):
            s = self.drills[i]
            what = (f"Reaktionstraining vom {fdate(s['started'])}\n{s['distance']:g} m · {s['n_shots']}/{s['n_planned']} Schuss"
                    f"{'' if s['complete'] else ' (abgebrochen)'}")
            if not confirm_delete(self, "Serie löschen",
                                  f"Diese Serie wirklich löschen?\n\n{what}\n\nAlle Schüsse der Serie werden endgültig gelöscht."):
                return
            r = DELETE(f"/api/drill/series/{s['id']}")
            self.reload()
            self.deleted(r)

    def deleted(self, r):
        """Ergebnis eines Löschens: ein Fehler (zum Beispiel „läuft noch“, Datenbank) wird oben angezeigt."""
        if r.get("error"):
            self.load_msg.setText("Löschen nicht möglich: " + r["error"])

    def show_session(self):
        i = self.t_sess.currentRow()
        if not (0 <= i < len(self.sessions)):
            return
        sid = self.sessions[i]["id"]
        sess = GETD(f"/api/sessions/{sid}")
        if not sess or not isinstance(sess.get("summary"), dict) or "started" not in sess:
            self.snap.sess = None
            self.snap.img = None
            self.snap.update()
            self.d_info.setText("Session konnte nicht geladen werden" + (f": {LAST_API_ERROR}" if LAST_API_ERROR else "."))
            self.cur_sid = None
            return
        try:
            r = RAW(f"/snapshot/{sid}")
            img = QImage.fromData(r.data) if r.status_code == 200 else None
        except Exception:  # noqa: BLE001
            img = None
        self.snap.img = img if img and not img.isNull() else None
        self.snap.sess = sess
        self.snap.update()
        s = sess["summary"]
        dur = round((sess["ended"] or sess["started"]) - sess["started"])
        self.d_info.setText(f"{fdate(sess['started'])}{' · ' + sess['note'] if sess['note'] else ''}\n"
                            f"Summe {s['total']} · Schüsse {s['shots']} · Ø {s['avg'] if s['avg'] is not None else '–'}"
                            f" · {dur // 60}:{dur % 60:02d} min")
        self.cur_sid = sid

    def del_session(self):
        sid = getattr(self, "cur_sid", None)
        if not sid:
            return
        s = next((x for x in self.sessions if x["id"] == sid), None)
        what = (f"Session vom {fdate(s['started'])}{' · ' + s['note'] if s['note'] else ''}\n"
                f"{s['shots']} Schüsse · Summe {s['total']}") if s else f"Session {sid}"
        if not confirm_delete(self, "Session löschen",
                              f"Diese Session wirklich löschen?\n\n{what}\n\nAlle Treffer der Session werden endgültig gelöscht."):
            return
        r = DELETE(f"/api/sessions/{sid}")
        self.cur_sid, self.snap.sess = None, None
        self.snap.update()
        self.d_info.setText("")
        self.reload()
        self.deleted(r)

    def del_sim(self):
        i = self.t_sim.currentRow()
        if 0 <= i < len(self.sims):
            s = self.sims[i]
            what = (f"Distanzsimulation vom {fdate(s['started'])}\n"
                    f"{s['real_m']:g}→{s['sim_m']:g} m · Stufe {s['stage'] + 1} · Treffer {s['n_hits']}/{s['n_shots']}"
                    f"{'' if s['complete'] else ' (abgebrochen)'}")
            if not confirm_delete(self, "Serie löschen",
                                  f"Diese Serie wirklich löschen?\n\n{what}\n\nAlle Schüsse der Serie werden endgültig gelöscht."):
                return
            r = DELETE(f"/api/sim/series/{s['id']}")
            self.reload()
            self.deleted(r)

    def del_game(self):
        i = self.t_gm.currentRow()
        if 0 <= i < len(self.games):
            s = self.games[i]
            ex = core.wild.config()["exercises"].get(s["exercise"], {}).get("title", s["exercise"])
            what = (f"Fangschuss vom {fdate(s['started'])}\n{ex} · {s['real_m']:g}→{s['sim_m']:g} m\n"
                    f"A / B / Wild / Fehl: {s['n_a']} / {s['n_b']} / {s['n_c']} / {s['n_miss']}"
                    f"{'' if s['complete'] else ' (abgebrochen)'}")
            if not confirm_delete(self, "Serie löschen",
                                  f"Diese Serie wirklich löschen?\n\n{what}\n\nAlle Schüsse der Serie werden endgültig gelöscht."):
                return
            r = DELETE(f"/api/game/series/{s['id']}")
            self.reload()
            self.deleted(r)


# ---------------------------------------------------------------------------
# Hauptfenster
# ---------------------------------------------------------------------------
class Main(QMainWindow):
    def __init__(self, web):
        super().__init__()
        self.web = web
        self.state, self.mode, self.last_hit, self.loaded = None, "setup", 0, False
        self.last_hit_test = 0
        self.cam_msg = ""                       # Meldung zur Auflösungswahl (Hinweis oder Fehler), bis ein Kamerahinweis sie ersetzt
        self.expo_ts, self.cams = 0, []
        self.sound = Sound(core.DATA / "sounds")
        self.setWindowTitle(f"LaserGun {core.VERSION}")
        self.resize(1400, 860)
        # Links: Video
        self.view = VideoView(self.overlay)
        self.view.clicked.connect(self.on_click)
        self.stage_hint = lab()
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(8, 8, 4, 8)
        lv.addWidget(self.view, 1)
        lv.addWidget(self.stage_hint)
        # Rechts: Tabs
        self.free, self.sim, self.game, self.drill = FreeMode(self), SimMode(self), GameMode(self), DrillMode(self)
        import dsb_ui
        self.dsb = dsb_ui.DsbMode(self, sys.modules[__name__])
        tabs = QTabWidget()
        tabs.addTab(self.scroll(self.training_panel()), "Training")
        tabs.addTab(self.scroll(self.settings_panel()), "Einstellungen")
        rw = QWidget()
        rv = QVBoxLayout(rw)
        rv.setContentsMargins(4, 8, 8, 8)
        rv.addWidget(tabs, 1)
        rv.addWidget(btn("Verlauf öffnen", self.open_history))
        foot = lab(f"LaserGun {core.VERSION} · © 2026 Christian Holz · GPL-3.0-or-later · ohne Gewährleistung")
        foot.setAlignment(Qt.AlignCenter)
        rv.addWidget(foot)
        rw.setMinimumWidth(360)
        rw.setMaximumWidth(460)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(rw)
        split.setStretchFactor(0, 1)
        self.setCentralWidget(split)
        self.cam_info = QLabel()
        self.statusBar().addWidget(self.cam_info, 1)
        self.msg = QLabel()                                    # kurze Fehlermeldungen (zum Beispiel einer Aktion ohne eigene Anzeige)
        self.msg.setStyleSheet(f"color:{C['acc']}")
        self.statusBar().addPermanentWidget(self.msg)
        self.store_info = QLabel()                             # Speicherwarnung der Anwendung
        self.store_info.setStyleSheet(f"color:{C['acc']}")
        self.statusBar().addPermanentWidget(self.store_info)
        self.store_btn = btn("Erneut speichern", self.store_retry)
        self.store_btn.setVisible(False)
        self.statusBar().addPermanentWidget(self.store_btn)
        self.api_fail = 0
        global UI_NOTIFY
        UI_NOTIFY = self.notify
        self.set_mode("setup")
        # Tasten für das Reaktionstraining; nur in dessen Modi aktiv (set_mode), damit Leertaste/Enter sonst unverändert bleiben
        self.keys = {}
        for name, key, fn in (("space", Qt.Key_Space, self.key_space), ("esc", Qt.Key_Escape, self.key_escape),
                              ("enter", Qt.Key_Return, self.key_enter)):
            sc = QShortcut(QKeySequence(key), self, activated=fn)
            sc.setEnabled(False)
            self.keys[name] = sc
        self.set_mode(self.mode)
        # Timer
        self.t_poll = QTimer(self)
        self.t_poll.timeout.connect(self.poll)
        self.t_poll.start(120)
        self.t_video = QTimer(self)
        self.t_video.timeout.connect(lambda: self.view.set_frame(core.cam.get_frame()))
        self.t_video.start(33)

    @staticmethod
    def scroll(w):
        s = QScrollArea()
        s.setWidgetResizable(True)
        s.setWidget(w)
        s.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return s

    def training_panel(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(10)
        self.prog_card, L = card("Programm")
        self.prog = QComboBox()
        self.prog.addItem("Freies Training (Ring/Zone)", "free")
        self.prog.addItem("Distanzsimulation (Kreisstufen)", "sim")
        self.prog.addItem("Fangschuss (Wild)", "game")
        self.prog.addItem("Reaktion (Zufalls-Startsignal)", "drill")
        self.prog.addItem("DSB 2.53 GK-Pistole (4 m)", "dsb")
        self.prog.currentIndexChanged.connect(lambda *_: self.prog_changed())
        L.addWidget(self.prog)
        v.addWidget(self.prog_card)
        for m in (self.free, self.sim, self.game, self.drill, self.dsb):
            for c in m.cards():
                v.addWidget(c)
        v.addStretch(1)
        return w

    def settings_panel(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(10)
        # Empfindlichkeit
        c, L = card("Empfindlichkeit")
        self.thr, self.area, self.cd = QSlider(Qt.Horizontal), QSlider(Qt.Horizontal), QSlider(Qt.Horizontal)
        self.thr.setRange(5, 200)
        self.area.setRange(1, 60)
        self.cd.setRange(50, 1500)
        self.cd.setSingleStep(50)
        self.k_thr, self.k_area, self.k_cd = QLabel(), QLabel(), QLabel()
        for sl, k, key, txt in ((self.thr, self.k_thr, "threshold", "Schwelle (klein = empfindlich)"),
                                (self.area, self.k_area, "min_area", "Min. Punktgröße px"),
                                (self.cd, self.k_cd, "cooldown_ms", "Sperrzeit ms")):
            k.setObjectName("kvv")
            L.addLayout(hrow(lab(txt), k, stretch=[1, 0]))
            L.addWidget(sl)
            sl.valueChanged.connect(lambda val, k=k: k.setText(str(val)))
            sl.sliderReleased.connect(lambda sl=sl, key=key: post_ui("/api/settings", {key: sl.value()}))
        self.k_noise = kv(L, "Rauschen / letzter Peak")
        self.det = QComboBox()
        for key, name in (("robust", "Robust (Standard)"), ("classic", "Klassisch (wie 2.1.0)"), ("experimental", "Experimentell (Tageslicht)")):
            self.det.addItem(name, key)
        self.det.currentIndexChanged.connect(lambda *_: self.det_changed())
        L.addLayout(hrow(lab("Erkennungsart"), self.det, stretch=[1, 0]))
        L.addWidget(lab("„Experimentell“ ist eine Erprobung für helle Scheiben bei Tageslicht; Robust bleibt der bewährte Standard."))
        self.snd = QCheckBox("Ton bei Treffer")
        self.snd.setChecked(True)
        self.snd.toggled.connect(lambda on: setattr(self.sound, "enabled", on))
        L.addLayout(hrow(self.snd, btn("Ton testen", self.sound_test), stretch=[1, 0]))
        L.addWidget(lab("Ohne laufende Session werden Treffer als Test angezeigt – zum Einstellen."))
        L.addWidget(btn("Testtreffer löschen", lambda: post_ui("/api/test/clear")))
        v.addWidget(c)
        # Anzeige des Zielbereichsrahmens
        c, L = card("Anzeige Zielbereichsrahmen")
        L.addWidget(lab("Der gestrichelte Rahmen im Kamerabild zeigt den Zielbereich: Treffer außerhalb zählen nicht (Spiegelungen). "
                        "Hier ändert sich nur die Darstellung. Der Bereich selbst und die Wertung bleiben gleich, auch wenn der Rahmen "
                        "ausgeblendet ist."))
        self.fr_show = QCheckBox("Rahmen anzeigen")
        L.addWidget(self.fr_show)
        self.fr_color = btn("Farbe …", self.frame_pick)
        self.fr_alpha, self.fr_width, self.fr_style = QSpinBox(), QDoubleSpinBox(), QComboBox()
        self.fr_alpha.setRange(0, 100)
        self.fr_alpha.setSuffix(" %")
        self.fr_width.setRange(core.FRAME_WIDTH[0], core.FRAME_WIDTH[1])
        self.fr_width.setSingleStep(0.1)
        self.fr_width.setDecimals(1)
        for key, name in FRAME_STYLE_NAMES:
            self.fr_style.addItem(name, key)
        L.addLayout(hrow(lab("Linienfarbe"), self.fr_color, stretch=[1, 0]))
        L.addLayout(hrow(lab("Deckkraft"), self.fr_alpha, stretch=[1, 0]))
        L.addLayout(hrow(lab("Linienstärke"), self.fr_width, stretch=[1, 0]))
        L.addLayout(hrow(lab("Strichmuster"), self.fr_style, stretch=[1, 0]))
        L.addWidget(btn("Standard wiederherstellen", self.frame_reset))
        self.fr_show.toggled.connect(lambda on: self.frame_set(area_frame_show=bool(on)))
        self.fr_alpha.valueChanged.connect(lambda v_: self.frame_set(area_frame_alpha=v_))
        self.fr_width.valueChanged.connect(lambda v_: self.frame_set(area_frame_width=round(v_, 1)))
        self.fr_style.currentIndexChanged.connect(lambda *_: self.frame_set(area_frame_style=self.fr_style.currentData()))
        v.addWidget(c)
        # Kamera
        c, L = card("Kamera")
        self.cam_sel = QComboBox()
        self.cam_sel.activated.connect(lambda *_: self.cam_choose())
        L.addLayout(hrow(lab("Gerät"), self.cam_sel, stretch=[0, 1]))
        self.cam_res = QComboBox()
        for w_, h_ in core.CAMERA_RESOLUTIONS:
            self.cam_res.addItem(f"{w_}×{h_}", f"{w_}x{h_}")
        self.cam_res.activated.connect(lambda *_: self.cam_choose())
        L.addLayout(hrow(lab("Auflösung"), self.cam_res, stretch=[0, 1]))
        self.cam_note = lab()
        L.addWidget(self.cam_note)
        self.auto = QCheckBox("Auto-Belichtung")
        L.addWidget(self.auto)
        self.exp, self.gain = QSlider(Qt.Horizontal), QSlider(Qt.Horizontal)
        self.exp.setRange(10, 2000)
        self.exp.setSingleStep(10)
        self.gain.setRange(0, 255)
        self.k_exp, self.k_gain = QLabel(), QLabel()
        self.k_exp.setObjectName("kvv")
        self.k_gain.setObjectName("kvv")
        self.exp.valueChanged.connect(lambda v_: self.k_exp.setText(f"{v_} ({v_ / 10:.0f} ms)"))
        self.gain.valueChanged.connect(lambda v_: self.k_gain.setText(str(v_)))
        L.addLayout(hrow(lab("Belichtung (×0,1 ms)"), self.k_exp, stretch=[1, 0]))
        L.addWidget(self.exp)
        L.addLayout(hrow(lab("Gain"), self.k_gain, stretch=[1, 0]))
        L.addWidget(self.gain)
        self.uvc = QSpinBox()
        self.uvc.setRange(0, 9)
        self.uvc_row = hrow(lab("uvc-util Gerät"), self.uvc, stretch=[1, 0])
        L.addLayout(self.uvc_row)
        L.addWidget(btn("Belichtung anwenden", self.exp_apply, primary=True))
        L.addWidget(btn("Kamera neu verbinden", self.cam_reconnect))
        self.exp_msg = lab()
        L.addWidget(self.exp_msg)
        L.addWidget(btn("Diagnose / Protokoll anzeigen", self.diag))
        v.addWidget(c)
        # Netzwerk
        c, L = card("Netzwerk")
        self.net_on = QCheckBox("Im Netzwerk freigeben (andere Rechner, Tablet, Handy)")
        self.net_on.toggled.connect(self.net_toggle)
        L.addWidget(self.net_on)
        self.net_pw = QLineEdit()
        self.net_pw.setEchoMode(QLineEdit.Password)
        self.net_pw.setPlaceholderText("Passwort für Bedienung")
        L.addLayout(hrow(self.net_pw, btn("Setzen", self.net_set_pw), stretch=[1, 0]))
        self.k_pw = kv(L, "Passwort")
        L.addWidget(lab("Ohne Passwort können andere Geräte nur zuschauen. Mit Passwort nach Anmeldung volle Bedienung. "
                        "Unverschlüsseltes HTTP – nur im eigenen Netz."))
        self.b_pw_clear = btn("Passwort entfernen", lambda: self.net_post({"clear_pw": True}))
        L.addWidget(self.b_pw_clear)
        self.net_urls = lab()
        self.net_urls.setTextInteractionFlags(Qt.TextSelectableByMouse)
        L.addWidget(self.net_urls)
        v.addWidget(c)
        v.addStretch(1)
        return w

    # --- Modus -------------------------------------------------------------
    def set_mode(self, m):
        self.mode = m
        self.prog_card.setVisible(m in ("setup", "simsetup", "gamesetup", "drillsetup", "dsbsetup"))
        self.prog.blockSignals(True)
        set_combo(self.prog, "sim" if m.startswith("sim") else "game" if m.startswith("game")
                  else "drill" if m.startswith("drill") else "dsb" if m.startswith("dsb") else "free")
        self.prog.blockSignals(False)
        if hasattr(self, "keys"):
            self.keys["space"].setEnabled(m in ("drillsetup", "drillresult"))
            self.keys["esc"].setEnabled(m == "drillrun")
            self.keys["enter"].setEnabled(m == "drillsetup")
        vis = {"setup": self.free.setup, "run": self.free.run, "result": self.free.res,
               "simsetup": self.sim.setup, "simrun": self.sim.run, "simresult": self.sim.res,
               "gamesetup": self.game.setup, "gamerun": self.game.run, "gameresult": self.game.res,
               "drillsetup": self.drill.setup, "drillrun": self.drill.run, "drillresult": self.drill.res,
               "dsbsetup": self.dsb.setup, "dsbrun": self.dsb.run, "dsbresult": self.dsb.res}
        for k, c in vis.items():
            c.setVisible(k == m)
        self.update_draw()

    def prog_changed(self):
        p = self.prog.currentData()
        if p == "sim":
            self.set_mode("simsetup")
            self.sim.enter()
        elif p == "game":
            self.set_mode("gamesetup")
            self.game.enter()
        elif p == "drill":
            self.set_mode("drillsetup")
            self.drill.enter()
        elif p == "dsb":
            self.set_mode("dsbsetup")
            self.dsb.enter()
        else:
            self.set_mode("setup")

    def update_draw(self):
        m = self.mode
        draw = m in ("setup", "drillsetup") or (m == "simsetup" and len(self.sim.corners) < 4) or (m == "gamesetup" and len(self.game.corners) < 4) \
            or (m == "dsbsetup" and len(self.dsb.corners) < 4)
        self.view.set_draw(draw)
        if m == "setup":
            self.stage_hint.setText("Klick ins Bild setzt Polygonpunkte.")
        elif m == "drillsetup":
            self.stage_hint.setText(f"Klick ins Bild setzt Eckpunkte der Zone {self.drill.cls} ({len(self.drill.cur)}).")
        elif m == "simsetup" and len(self.sim.corners) < 4:
            self.stage_hint.setText(f"Eckmarke {len(self.sim.corners) + 1} der Scheibe anklicken.")
        elif m == "gamesetup" and len(self.game.corners) < 4:
            self.stage_hint.setText(f"Eckmarke {len(self.game.corners) + 1} der Scheibe anklicken.")
        elif m == "dsbsetup" and len(self.dsb.corners) < 4:
            self.stage_hint.setText(f"Eckmarke {len(self.dsb.corners) + 1} der Scheibe anklicken.")
        else:
            self.stage_hint.setText("")

    def on_click(self, x, y):
        if self.mode == "setup":
            self.free.click(x, y)
        elif self.mode == "simsetup":
            self.sim.click(x, y)
        elif self.mode == "gamesetup":
            self.game.click(x, y)
        elif self.mode == "drillsetup":
            self.drill.click(x, y)
        elif self.mode == "dsbsetup":
            self.dsb.click(x, y)
        self.update_draw()

    def key_space(self):
        if isinstance(QApplication.focusWidget(), (QLineEdit, QSpinBox, QDoubleSpinBox)):
            return
        if self.mode == "drillsetup":
            self.drill.start()
        elif self.mode == "drillresult":
            self.drill.again()

    def key_escape(self):
        if self.mode == "drillrun":
            self.drill.stop()

    def key_enter(self):
        if self.mode == "drillsetup" and len(self.drill.cur) >= 3:
            self.drill.finish_zone()

    def overlay(self, p, r):
        m, st = self.mode, self.state
        if m.startswith("sim"):
            self.sim.overlay(p, r, m, st)
        elif m.startswith("game"):
            self.game.overlay(p, r, m, st)
        elif m.startswith("drill"):
            self.drill.overlay(p, r, m, st)
        elif m.startswith("dsb"):
            self.dsb.overlay(p, r, m, st)
        else:
            self.free.overlay(p, r, m, st)

    def store_retry(self):
        """Nicht gespeicherte Ergebnisse noch einmal in die Datenbank schreiben."""
        r = POST("/api/storage/retry")
        if r.get("error"):
            self.notify(r["error"])
        elif r.get("ok"):
            self.notify("Alles gespeichert.", 5)
        else:
            self.notify(f"Speichern weiter nicht möglich – noch {r.get('pending', '?')} Teile offen.")
        self.poll()

    def notify(self, text, seconds=10):
        """Kurze Fehlermeldung in der Statusleiste; verschwindet nach einigen Sekunden von selbst."""
        self.msg.setText("⚠ " + text)
        self.msg.setToolTip(text)
        QTimer.singleShot(int(seconds * 1000), lambda t=text: self.msg.setText("") if self.msg.toolTip() == t else None)

    # --- Polling -----------------------------------------------------------
    STATE_KEYS = ("session", "hits", "test_hits", "sim", "sim_result", "game", "game_result", "camera", "settings", "camctl", "access")

    def api_down(self, text):
        """Zustand nicht lesbar: letzte gültige Anzeige bleibt, die Meldung steht in der Statusleiste; die nächste gute Antwort
        stellt alles wieder her."""
        self.api_fail += 1
        if self.api_fail in (1, 50) or self.api_fail % 500 == 0:
            core.log.warning("Zustand nicht lesbar (%d× in Folge): %s", self.api_fail, text)
        self.cam_info.setText(f"⚠ {text}")
        self.cam_info.setStyleSheet(f"color:{C['acc']}")

    def poll(self):
        if SHOW.is_set():
            SHOW.clear()
            self.showNormal()
            self.raise_()
            self.activateWindow()
        st = GETD("/api/state")
        if st is None:
            self.api_down(LAST_API_ERROR or "Der Anwendungsdienst antwortet nicht.")
            return
        missing = [k for k in self.STATE_KEYS if k not in st]
        if missing:
            self.api_down("Unvollständige Antwort des Anwendungsdienstes (" + ", ".join(missing[:3]) + " fehlt).")
            return
        prev = self.state
        try:
            self.apply_state(st)
        except Exception:  # noqa: BLE001
            self.state = prev                                                  # ein unbrauchbarer Zustand darf nicht stehen bleiben
            core.log.exception("Zustand lässt sich nicht anzeigen")
            self.api_down("Der Zustand lässt sich nicht anzeigen (Details im Protokoll).")
            return
        self.api_fail = 0

    def apply_state(self, st):
        self.state = st
        if not self.loaded:
            self.load_settings(st)
            self.loaded = True
            if st["session"]:
                self.set_mode("run")
            elif st["sim"]:
                self.set_mode("simrun")
            elif st["game"]:
                self.set_mode("gamerun")
            elif st.get("drill"):
                self.set_mode("drillrun")
            elif st.get("dsb"):
                self.set_mode("dsbrun")
        c = st["camera"]
        dev = f" ({c['device']})" if c.get("device") else ""
        fmt = f" · {c['format']}" if c.get("format") else ""
        self.cam_info.setText(f"Kamera {c['index']}{dev} · {c['w']}×{c['h']}{fmt} · {c['fps']} fps"
                              + (f" · {c['reconnects']}× neu verbunden" if c.get("reconnects") else "")
                              if c["ok"] else f"⚠ {c['error'] or 'Kamera startet …'}")
        self.cam_info.setStyleSheet("" if c["ok"] else f"color:{C['acc']}")
        if c.get("note") or not self.cam_msg:
            self.cam_note.setText(c.get("note", ""))
            self.cam_note.setObjectName("hint")
            self.cam_note.setStyleSheet("")
            self.cam_msg = ""
        self.k_noise.setText(f"{c['noise']} / {c['last_peak'] if c['last_peak'] is not None else '–'}")
        if st.get("expo") and st["expo"]["ts"] > self.expo_ts:
            self.expo_ts = st["expo"]["ts"]
            self.exp_msg.setText(("✕ " if st["expo"]["ok"] is False else "✓ ") + st["expo"]["msg"])
            self.exp_msg.setObjectName("err" if st["expo"]["ok"] is False else "hint")
            self.exp_msg.setStyleSheet(f"color:{C['acc'] if st['expo']['ok'] is False else C['dim']}")
        self.update_net(st.get("net"))
        warn = st.get("storage")
        pend = warn.get("pending") if isinstance(warn, dict) else None
        self.store_info.setText(("⚠ Speichern fehlgeschlagen" + (f" ({pend} offen)" if pend else "")) if warn else "")
        self.store_info.setToolTip(warn.get("error", "") if isinstance(warn, dict) else "")
        self.store_btn.setVisible(bool(warn and pend))
        m = self.mode
        if m == "run":
            if not st["session"]:
                self.set_mode("setup")
            else:
                self.free.update_run(st)
        if m == "simrun":
            if st["sim"]:
                self.sim.update_run(st["sim"])
            elif st["sim_result"]:
                self.sim.show_result(st["sim_result"])
                self.set_mode("simresult")
            else:
                self.set_mode("simsetup")
        if m == "gamerun":
            if st["game"]:
                self.game.update_run(st["game"], c, self.thr.value())
            elif st["game_result"]:
                self.game.show_result(st["game_result"])
                self.set_mode("gameresult")
            else:
                self.set_mode("gamesetup")
        if m == "drillrun":
            if st.get("drill"):
                self.drill.update_run(st["drill"])
            elif st.get("drill_result"):
                self.drill.show_result(st["drill_result"])
                self.set_mode("drillresult")
            else:
                self.set_mode("drillsetup")
        if m == "dsbrun":
            if st.get("dsb"):
                self.dsb.update_run(st["dsb"])
            elif st.get("dsb_result"):
                self.dsb.show_result(st["dsb_result"])
                self.set_mode("dsbresult")
            else:
                self.set_mode("dsbsetup")
        self.beeps(st)

    def beeps(self, st):
        m = self.mode
        if m.startswith("dsb"):
            return                                   # Wettkampf: keine Trefferansage, nur die Kommandotöne
        if m in ("drillrun", "drillresult"):
            hs = (st.get("drill") or st.get("drill_result") or {}).get("shots", [])
            last = hs[-1] if hs else None
            if last and last["id"] > self.last_hit:
                if last["rt"] is not None or last["early"]:
                    z = None if last["early"] else last["zone"]
                    self.sound.play(10 if z == "A" else 6 if z == "C" else 0)
                self.last_hit = last["id"]
            if m == "drillrun" and not last:
                th = st["test_hits"]
                if th and th[-1]["id"] > self.last_hit_test:
                    self.last_hit_test = th[-1]["id"]
            return
        if m in ("gamerun", "gameresult"):
            hs = (st["game"] or st["game_result"] or {}).get("shots", [])
            last = hs[-1] if hs else None
            if last and last["id"] > self.last_hit:
                self.sound.play(10 if last["zone"] == "A" else 6 if last["zone"] == "B" else 0)
                self.last_hit = last["id"]
        elif m in ("simrun", "simresult"):
            hs = (st["sim"] or st["sim_result"] or {}).get("shots", [])
            last = hs[-1] if hs else None
            if last and last["id"] > self.last_hit:
                self.sound.play(10 if last["hit"] else 0)
                self.last_hit = last["id"]
        else:
            hs = st["hits"] if m == "run" else st["test_hits"]
            last = hs[-1] if hs else None
            if last and last["id"] > self.last_hit:
                self.sound.play(last["score"] if m == "run" else None)
                self.last_hit = last["id"]
        if not last and m not in ("simresult", "gameresult"):
            self.last_hit = 0

    def det_changed(self):
        if getattr(self, "det_loading", False):
            return
        r = post_ui("/api/settings", {"detector": self.det.currentData()})
        if r.get("error"):
            self.det_load(core.settings)

    def det_load(self, s):
        self.det_loading = True
        try:
            set_combo(self.det, s.get("detector", "robust"))
        finally:
            self.det_loading = False

    def load_settings(self, st):
        s = st["settings"]
        self.det_load(s)
        for sl, key in ((self.thr, "threshold"), (self.area, "min_area"), (self.cd, "cooldown_ms")):
            sl.setValue(int(s[key]))
        self.frame_load(s)
        self.auto.setChecked(bool(s["auto_exposure"]))
        self.exp.setValue(int(s["exposure"]))
        self.gain.setValue(int(s["gain"]))
        self.uvc.setValue(int(s["uvc_device"]))
        for i in range(self.uvc_row.count()):
            wd = self.uvc_row.itemAt(i).widget()
            if wd:
                wd.setVisible(st["camctl"]["platform"] == "mac")
        ctl = st["camctl"]
        self.exp_msg.setText(ctl["hint"] if not ctl["ok"] else f"Steuerung: {ctl['name']}")
        set_combo(self.cam_res, f"{s['camera_width']}x{s['camera_height']}")
        self.load_cams()
        self.sim.init(s)
        self.game.init(s, st.get("game_style"))
        self.drill.init(s)
        self.dsb.init(s)
        self.net_on.blockSignals(True)
        self.net_on.setChecked(bool(s.get("net_enabled")))
        self.net_on.blockSignals(False)

    # --- Kamera ------------------------------------------------------------
    def load_cams(self):
        s = (self.state or {}).get("settings", core.settings)
        self.cams = [d for d in GETL("/api/cameras") if isinstance(d, dict) and {"index", "name", "uid"} <= set(d)]
        self.cam_sel.clear()
        if self.cams:
            for d in self.cams:
                self.cam_sel.addItem(f"{d['index']} · {d['name']}", d["index"])
            m = next((d for d in self.cams if s.get("camera_uid") and d["uid"] == s["camera_uid"]), None) or \
                next((d for d in self.cams if s.get("camera_name") and d["name"] == s["camera_name"]), None)
            set_combo(self.cam_sel, m["index"] if m else s["camera_index"])
        else:
            for i in range(4):
                self.cam_sel.addItem(str(i), i)
            set_combo(self.cam_sel, s["camera_index"])

    def cam_body(self):
        idx = self.cam_sel.currentData()
        d = next((x for x in self.cams if x["index"] == idx), None)
        res = {"width": int(self.cam_res.currentData().split("x")[0]), "height": int(self.cam_res.currentData().split("x")[1])}
        return {"index": idx, "name": d["name"], "uid": d["uid"], **res} if d else {"index": idx, "name": "", "uid": "", **res}

    def cam_choose(self):
        r = POST("/api/camera", self.cam_body())
        if r.get("error"):                              # z. B. während einer Session: Auswahl zurücksetzen und erklären
            s = (self.state or {}).get("settings", core.settings)
            set_combo(self.cam_res, f"{s['camera_width']}x{s['camera_height']}")
            self.cam_msg = r["error"]
            self.cam_note.setText("✕ " + r["error"])
            self.cam_note.setStyleSheet(f"color:{C['acc']}")
        else:
            self.cam_msg = r.get("note", "")
            self.cam_note.setText(self.cam_msg)
            self.cam_note.setStyleSheet("")

    def cam_reconnect(self):
        cur = self.cam_sel.currentData()
        self.load_cams()
        set_combo(self.cam_sel, cur)
        POST("/api/camera", self.cam_body())

    def exp_apply(self):
        r = POST("/api/exposure", {"auto": self.auto.isChecked(), "exposure": self.exp.value(),
                                   "gain": self.gain.value(), "uvc_device": self.uvc.value()})
        self.exp_msg.setText(("✓ " if r.get("ok") else "✕ ") + (r.get("msg") or ""))
        self.exp_msg.setStyleSheet(f"color:{C['dim'] if r.get('ok') else C['acc']}")

    def diag(self):
        d = QDialog(self)
        d.setWindowTitle("LaserGun – Diagnose")
        d.resize(900, 600)
        v = QVBoxLayout(d)
        try:
            r = RAW("/diag")
            text = r.get_data(as_text=True) if r.status_code == 200 else f"Diagnose nicht verfügbar (HTTP {r.status_code})."
        except Exception as e:  # noqa: BLE001
            text = f"Diagnose nicht verfügbar ({type(e).__name__})."
        t = QPlainTextEdit(text)
        t.setReadOnly(True)
        t.setFont(mono(10, False))
        v.addWidget(t)
        v.addWidget(btn("In Zwischenablage kopieren", lambda: QApplication.clipboard().setText(t.toPlainText())))
        d.show()

    def frame_set(self, **kw):
        """Darstellung des Rahmens ändern: sofort gespeichert; die Kameravorschau zeichnet beim nächsten Bild damit."""
        if getattr(self, "fr_loading", False):
            return
        r = post_ui("/api/settings", kw)
        if r.get("error"):
            self.frame_load(core.settings)                          # Anzeige auf den gültigen Stand zurücksetzen

    def frame_load(self, s):
        self.fr_loading = True
        try:
            self.fr_show.setChecked(bool(s.get("area_frame_show", True)))
            self.fr_alpha.setValue(int(s.get("area_frame_alpha", 47)))
            self.fr_width.setValue(float(s.get("area_frame_width", 1.2)))
            set_combo(self.fr_style, s.get("area_frame_style", "dash"))
            col = s.get("area_frame_color", "#ffffff")
            self.fr_color.setText(f"Farbe … {col}")
            self.fr_color.setStyleSheet(f"QPushButton {{ border-left: 14px solid {col}; }}")
        finally:
            self.fr_loading = False

    def frame_pick(self):
        col = QColorDialog.getColor(QColor(core.settings.get("area_frame_color", "#ffffff")), self, "Farbe des Zielbereichsrahmens")
        if col.isValid():
            self.frame_set(area_frame_color=col.name())
            self.frame_load(core.settings)

    def frame_reset(self):
        d = core.DEFAULTS
        self.frame_set(**{k: d[k] for k in ("area_frame_show", "area_frame_color", "area_frame_alpha", "area_frame_width",
                                            "area_frame_style")})
        self.frame_load(core.settings)

    def sound_test(self):
        self.sound.play(10)
        QTimer.singleShot(350, lambda: self.sound.play(6))
        QTimer.singleShot(700, lambda: self.sound.play(0))

    # --- Netzwerk ----------------------------------------------------------
    def net_post(self, body):
        r = POST("/api/net", body)
        if r.get("error"):
            self.net_urls.setText(r["error"])
            return
        self.web.bind(bool(core.settings.get("net_enabled")))
        st = GETD("/api/state")
        if st is not None:
            self.update_net(st.get("net"))

    def net_toggle(self, on):
        self.net_post({"enabled": on})

    def net_set_pw(self):
        self.net_post({"password": self.net_pw.text()})
        self.net_pw.clear()

    def update_net(self, n):
        if not n:
            return
        self.k_pw.setText("gesetzt – Bedienung mit Anmeldung" if n["has_pw"] else "keins (nur Zuschauen)")
        self.b_pw_clear.setVisible(n["has_pw"])
        if self.web.error:
            self.net_urls.setText(self.web.error)
        elif n["enabled"] and n["urls"]:
            self.net_urls.setText("Erreichbar unter:\n" + "\n".join(n["urls"]))
        else:
            self.net_urls.setText(f"Nur an diesem Rechner (Browser: http://127.0.0.1:{self.web.port}).")

    # --- Sonstiges ---------------------------------------------------------
    def open_pdf(self, path, name):
        try:
            r = RAW(path)
        except Exception as e:  # noqa: BLE001
            self.notify(f"PDF nicht verfügbar ({type(e).__name__}).")
            return
        if r.status_code != 200:
            self.stage_hint.setText(r.get_data(as_text=True)[:200])
            return
        out = core.DATA / "print"
        out.mkdir(parents=True, exist_ok=True)
        f = out / name
        f.write_bytes(r.data)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(f)))

    def open_history(self):
        h = History(self)
        h.show()

    def closeEvent(self, e):
        """Kontrolliertes Programmende: laufende Einheit beenden (als abgebrochen), Ungespeichertes sichern, Ton und Kamera freigeben."""
        self.t_poll.stop()
        self.t_video.stop()
        try:
            res = core.shutdown("Fenster geschlossen")
        except Exception:  # noqa: BLE001
            core.log.exception("Kontrolliertes Beenden fehlgeschlagen")
            res = None
        if res and res.get("unsaved"):
            if res.get("file"):
                QMessageBox.warning(self, "LaserGun", f"{res['unsaved']} Teile des Trainings konnten nicht in die Datenbank geschrieben "
                                    f"werden. Sie wurden in der Datei {res['file']} gesichert und werden beim nächsten Start "
                                    "übernommen.")
            else:
                QMessageBox.critical(self, "LaserGun", f"{res['unsaved']} Teile des Trainings konnten weder in die Datenbank noch in "
                                     "die Wiederherstellungsdatei geschrieben werden und gehen verloren. Freien Speicherplatz und "
                                     "Schreibrechte für den Ordner data prüfen.")
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("LaserGun")
    app.setWindowIcon(QIcon(str(BASE / "assets" / "icon.png")))
    app.setStyleSheet(QSS)
    print(f"LaserGun {core.VERSION} – © 2026 Christian Holz – GPL-3.0-or-later, ohne Gewährleistung (siehe LICENSE)")
    core.log.info("Start Desktop %s · OpenCV %s", core.VERSION, core.cv2.__version__)
    core.log.info("Kameras: %s", core.camdev.list_devices())
    core.cam.start()
    web = WebServer()
    web.bind(bool(core.settings.get("net_enabled")))
    w = Main(web)
    w.show()
    rc = app.exec()
    core.shutdown("Ende")                                  # nach dem Schließen des Fensters bereits erledigt; hier als Absicherung
    web.stop()
    sys.exit(rc)


if __name__ == "__main__":
    main()
