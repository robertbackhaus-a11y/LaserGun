# Copyright (C) 2026 Robert Backhaus
# SPDX-License-Identifier: GPL-3.0-or-later
"""Wettkampfmodus DSB 2.53 – 25 m Pistole 9 mm Luger, simuliert auf 4 m.

Regelgrundlage: DSB-Sportordnung Teil 2 (Pistole), Stand 01.01.2021, Regel 2.21 und Durchgangstabelle 2.21:
Probeserie 5 Schuss in 150 s auf die Präzisionsscheibe (2.21.2), Durchgang 1 Präzision 4 × 5 Schuss je 150 s
(Präzisionsscheibe), Durchgang 2 Duell 4 × 5 Schuss je 20 s (Duellscheibe), Kommandos LADEN (eine Minute) –
ACHTUNG – 3-2-1-START – STOP (2.21.6). Abzüge nach 2.5.2: je Schuss zu viel die höchsten Werte streichen und
2 Ringe Abzug, Schuss nach LADEN vor dem Serienbeginn nicht gewertet und 2 Ringe Abzug (nicht in der Probe).
Nicht in der Regel festgelegt und hier gesetzt: Abstand ACHTUNG → 3 (ATTN_S) und 1 s je Zählschritt.

Scheibenmaße nach DSB-Sportordnung Anhang 0.20 (Zielscheiben, Stand 2014): Präzision = Scheibe Nr. 4
(Ringe 1-10, Ø 50 bis 500 mm in 50-mm-Schritten, Spiegel Ø 200 mm), Duell = Scheibe Nr. 9 (Ringe 5-10,
Ø 100/180/260/340/420/500 mm, Spiegel Ø 500 mm). Innenzehner (Ø 25 bzw. 50 mm) wird nicht ausgewertet.

Wertung: Der Laserpunkt (Haltepunkt) wird unverändert erfasst (nx, ny). Daraus entsteht ein virtueller
Wertungstreffer nach dem Visierbild: „Spiegel aufsitzend“ = Haltepunkt am unteren Spiegelrand, Treffpunkt in der
Scheibenmitte, der virtuelle Treffer liegt also um den Spiegelradius über dem Laserpunkt. Nur dieser Treffer wird
gewertet (Ringwert, Schusslochrand 9 mm berührt den Ring = höherer Wert). Keine ballistische Korrektur.

Papier: je Scheibe ein A4-Blatt (hochkant), Scheibe mittig, Eckmarken wie Distanzsimulation (circles.CORNERS_MM). Beide
Blätter sind gleich aufgebaut: Eine Kalibrierung gilt für beide; beim automatischen Scheibenwechsel schaltet die Wertung
auf das Duellprofil, das Blatt wird in der LADEN-Zeit vor Duell 1 an derselben Stelle getauscht. Maßstab 4/25: 500 mm → 80 mm.
"""
import json
import logging
import math
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import audio
import circles
import storage
from game import _Page

log = logging.getLogger("lasergun.dsb")

REF_M, SIM_M = 25.0, 4.0
K = SIM_M / REF_M                        # Papier-mm je Scheiben-mm
CALIBER_MM = 9.0                         # 9 mm Luger (Kalibertabelle zu 2.21)
SHOTS = 5
LOAD_S = 60.0                            # LADEN: eine Minute (2.21.6)
ATTN_S = 2.0                             # ACHTUNG bis „3“ – in der Regel nicht festgelegt
COUNT = 3                                # 3-2-1, je 1 s
GRACE_S = 0.5                            # nach STOP: Kamerabilder aus der Schießzeit, die noch unterwegs sind
PENALTY = 2                              # Ringe je Schuss zu viel / je Schuss vor dem Start (2.5.2)
MIN_TEN_PX = circles.MIN_CIRCLE_PX       # Zehn der Präzisionsscheibe mindestens so groß im Kamerabild

# Ringradien in mm auf der 25-m-Scheibe (DSB SpO Anhang 0.20, Scheibe Nr. 4 / Nr. 9), Spiegelradius, Lage der Mitte auf dem Blatt (mm)
TARGETS = {
    "prec": {"title": "Präzisionsscheibe", "rings": [(v, 25.0 * (11 - v)) for v in range(10, 0, -1)],
             "mirror": 100.0, "center": circles.CENTER_MM},
    "duel": {"title": "Duellscheibe", "rings": [(10, 50.0)] + [(v, 50.0 + 40.0 * (10 - v)) for v in range(9, 4, -1)],
             "mirror": 250.0, "center": circles.CENTER_MM},
}
SHEET = {"prec": 4, "duel": 9}       # Nummer im DSB-Scheibenblatt (Anhang 0.20)
SIGHTS = {"6uhr": "Spiegel aufsitzend"}
PROGRAM = [
    {"phase": "probe", "title": "Probe", "target": "prec", "series": 1, "time": 150.0, "scored": False},
    {"phase": "prec", "title": "Präzision", "target": "prec", "series": 4, "time": 150.0, "scored": True},
    {"phase": "duel", "title": "Duell", "target": "duel", "series": 4, "time": 20.0, "scored": True},
]
MAX_TOTAL = sum(b["series"] for b in PROGRAM if b["scored"]) * SHOTS * 10      # 400


def config():
    return {"ref_m": REF_M, "sim_m": SIM_M, "program": PROGRAM, "sights": SIGHTS, "load_s": LOAD_S, "max": MAX_TOTAL,
            "targets": {k: {"title": t["title"]} for k, t in TARGETS.items()}}


def program(probe=True):
    return [dict(b) for b in PROGRAM if probe or b["phase"] != "probe"]


# ---------------------------------------------------------------------------
# Wertung
# ---------------------------------------------------------------------------
def virtual(tid, sight, lx, ly):
    """Virtueller Wertungstreffer (Scheiben-mm, y hoch) aus dem Laserpunkt nach dem Visierbild."""
    if sight != "6uhr":
        raise ValueError(f"Unbekanntes Visierbild: {sight}")
    return lx, ly + TARGETS[tid]["mirror"]


def ring(tid, vx, vy):
    """Ringwert; der Schusslochrand berührt den Ring = höherer Wert. 0 außerhalb der Wertungsringe."""
    r = math.hypot(vx, vy) - CALIBER_MM / 2
    for v, rad in TARGETS[tid]["rings"]:
        if r <= rad:
            return v
    return 0


def series_eval(shots, scored=True):
    """Ergebnis einer Serie aus ihren Schüssen (Reihenfolge der Erfassung)."""
    ok = [s["ring"] for s in shots if s["status"] == "ok"]
    early = sum(1 for s in shots if s["status"] == "early") if scored else 0
    extra = max(0, len(ok) - SHOTS)
    kept = sorted(ok)[:len(ok) - extra] if extra else ok          # zu viele: die höchsten Werte streichen
    pen = PENALTY * (extra + early) if scored else 0
    return {"rings": kept, "sum": sum(kept), "extra": extra, "early": early, "missing": max(0, SHOTS - len(ok)),
            "penalty": pen, "total": sum(kept) - pen}


def evaluate(shots, prog, closed=None):
    """Serienergebnisse und Summen. closed: abgeschlossene Serien [(phase, nr)]; None = alle mit Schüssen."""
    keys = [(b["phase"], i) for b in prog for i in range(1, b["series"] + 1)]
    if closed is not None:
        keys = [k for k in keys if list(k) in [list(c) for c in closed]]
    else:
        have = {(s["phase"], s["serie"]) for s in shots}
        keys = [k for k in keys if k in have]
    scored = {b["phase"]: b["scored"] for b in prog}
    series = []
    for ph, nr in keys:
        r = series_eval([s for s in shots if s["phase"] == ph and s["serie"] == nr], scored[ph])
        series.append({"phase": ph, "serie": nr, **r})
    tot = {ph: sum(x["total"] for x in series if x["phase"] == ph) for ph in ("probe", "prec", "duel")}
    return {"series": series, "probe": tot["probe"], "prec": tot["prec"], "duel": tot["duel"],
            "total": tot["prec"] + tot["duel"], "max": MAX_TOTAL,
            "n": sum(1 for s in shots if s["status"] == "ok" and scored.get(s["phase"]))}


# ---------------------------------------------------------------------------
# Geometrie (Kamerabild ↔ Blatt ↔ 25-m-Scheibe)
# ---------------------------------------------------------------------------
class Geometry:
    def __init__(self, corners_norm, fw, fh):
        self.paper = circles.PaperGeometry(corners_norm, fw, fh)
        self.corners = self.paper.corners

    def to_page(self, nx, ny):
        dx, dy = self.paper.to_mm(nx, ny)
        return circles.CENTER_MM[0] + dx, circles.CENTER_MM[1] - dy

    def _page_of(self, tid, x, y):
        cx, cy = TARGETS[tid]["center"]
        return cx + x * K, cy - y * K

    def shot(self, nx, ny, tid, sight):
        """Laserpunkt (unverändert) und virtueller Wertungstreffer auf der aktiven Scheibe."""
        px, py = self.to_page(nx, ny)
        cx, cy = TARGETS[tid]["center"]
        lx, ly = (px - cx) / K, (cy - py) / K
        vx, vy = virtual(tid, sight, lx, ly)
        vn = self.paper.to_norm([self._page_of(tid, vx, vy)])[0]
        return {"lx": round(lx, 1), "ly": round(ly, 1), "vx": round(vx, 1), "vy": round(vy, 1),
                "vnx": vn[0], "vny": vn[1], "ring": ring(tid, vx, vy), "target": tid}

    def check(self):
        ppm = self.paper.px_per_mm()
        ten = 2 * TARGETS["prec"]["rings"][0][1] * K * ppm
        return {"mm_per_px": round(1 / ppm, 3) if ppm > 0 else None, "ten_px": round(ten, 1), "allowed": ten >= MIN_TEN_PX}

    def _circle(self, tid, r, n=72):
        return self.paper.to_norm([self._page_of(tid, r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n))
                                   for i in range(n)])

    def geom(self):
        out = {"corners": self.corners, "targets": {}}
        for tid, t in TARGETS.items():
            out["targets"][tid] = {"rings": [self._circle(tid, rad, 48) for _, rad in t["rings"]],
                                   "mirror": self._circle(tid, t["mirror"]),
                                   "aim": self.paper.to_norm([self._page_of(tid, 0.0, -t["mirror"])])[0]}
        return out


# ---------------------------------------------------------------------------
# Kommandos (Töne). START ist das Startsignal mit Zeitstempel (audio.Beeper der Anwendung); die übrigen Kommandos
# sind eigene Töne ohne Zeitbezug – fällt einer aus, läuft der Wettkampf weiter.
# ---------------------------------------------------------------------------
TONES = {"laden": (500.0, 0.6), "achtung": (800.0, 0.4), "tick": (1200.0, 0.08), "stop": (350.0, 0.8)}


class Signals:
    def __init__(self, start_beeper, folder):
        self.start_beeper, self.folder = start_beeper, Path(folder)
        self._b = {}

    def start(self):
        return self.start_beeper.beep()

    def cmd(self, name):
        try:
            if name not in self._b:
                f, d = TONES[name]
                self._b[name] = audio.Beeper(self.folder, freq=f, dur=d, name=f"dsb_{name}")
            self._b[name].beep()
        except Exception:  # noqa: BLE001
            log.warning("Kommando-Ton %s nicht ausgegeben", name, exc_info=True)

    def stop(self):
        for b in [self.start_beeper, *self._b.values()]:
            try:
                b.stop()
            except Exception:  # noqa: BLE001
                log.debug("Ton konnte nicht gestoppt werden", exc_info=True)

    def close(self):
        for b in self._b.values():
            try:
                b.close()
            except Exception:  # noqa: BLE001
                log.debug("Ton konnte nicht freigegeben werden", exc_info=True)
        self._b.clear()


# ---------------------------------------------------------------------------
# Ablauf
# ---------------------------------------------------------------------------
class Match:
    """Ein zusammenhängender Wettkampf. ``start()`` startet den Ablaufthread, ``hit()`` (Kamera-Thread) ordnet einen
    Treffer ein und gibt den Schuss zurück (oder None: kein Wettkampfschuss, nur Testtreffer), ``stop()`` bricht ab.
    ``on_series(ergebnis)`` nach jeder Serie und ``on_done(vollständig)`` am Ende laufen im Ablaufthread."""

    def __init__(self, cfg, geo, signals, on_series, on_done, clock=time.monotonic):
        self.cfg, self.geo, self.signals = cfg, geo, signals
        self.on_series, self.on_done, self.clock = on_series, on_done, clock
        self.prog = cfg["program"]
        self.error = None
        self.closed = []                          # abgeschlossene Serien [(phase, nr)]
        self._cv = threading.Condition()
        self._phase = "pause"                     # pause · laden · achtung · count · live · grace · done
        self._block, self._serie = 0, 0
        self._t_start = self._t_end = self._t_phase = None
        self._idx = 0
        self._stopped = False
        self.thread = threading.Thread(target=self._run, daemon=True, name="lasergun-dsb")

    def start(self):
        self.thread.start()

    def stop(self):
        with self._cv:
            self._stopped = True
            self._cv.notify_all()
        self.signals.stop()

    @property
    def phase(self):
        with self._cv:
            return self._phase

    # --- Kamera-Thread -----------------------------------------------------------------------------------------
    def hit(self, h):
        t = h.get("t")
        if t is None:
            t = self.clock()
        with self._cv:
            ph = self._phase
            if self._stopped or ph in ("pause", "done"):
                return None
            if ph in ("live", "grace") and self._t_start is not None and t > self._t_end:
                return None                       # nach STOP: zählt nicht
            b = self.prog[self._block]
            early = ph in ("laden", "achtung", "count") or (ph == "live" and t < self._t_start)
            self._idx += 1
            s = {"ts": h["ts"], "x": h["x"], "y": h["y"], "t": t, "phase": b["phase"], "serie": self._serie,
                 "idx": self._idx, "status": "early" if early else "ok", "sight": self.cfg["sight"]}
        s.update(self.geo.shot(h["x"], h["y"], b["target"], self.cfg["sight"]))
        return s

    # --- Ablaufthread ------------------------------------------------------------------------------------------
    def _set(self, phase, until=None):
        with self._cv:
            self._phase, self._t_phase = phase, until

    def _sleep_until(self, t):
        with self._cv:
            self._cv.wait_for(lambda: self._stopped, timeout=max(0.0, t - self.clock()))
            return self._stopped

    def _run(self):
        complete = False
        try:
            for bi, b in enumerate(self.prog):
                for nr in range(1, b["series"] + 1):
                    with self._cv:
                        if self._stopped:
                            break
                        self._block, self._serie = bi, nr
                        self._t_start = self._t_end = None
                    t = self.clock()
                    self._set("laden", t + self.cfg["load"])
                    self.signals.cmd("laden")
                    if self._sleep_until(t + self.cfg["load"]):
                        break
                    t = self.clock()
                    self._set("achtung", t + self.cfg["attn"])
                    self.signals.cmd("achtung")
                    if self._sleep_until(t + self.cfg["attn"]):
                        break
                    t = self.clock()
                    tick = self.cfg.get("tick", 1.0)
                    self._set("count", t + self.cfg["count"] * tick)
                    stopped = False
                    for i in range(self.cfg["count"]):
                        self.signals.cmd("tick")
                        if self._sleep_until(t + (i + 1) * tick):
                            stopped = True
                            break
                    if stopped:
                        break
                    t0 = self.signals.start()
                    if t0 is None:
                        with self._cv:
                            aborted = self._stopped
                        if not aborted:
                            self.error = "Das Startsignal konnte nicht ausgegeben werden (Audio). Wettkampf abgebrochen."
                            log.error(self.error)
                        break
                    with self._cv:
                        self._t_start, self._t_end = t0, t0 + b["time"]
                        self._phase, self._t_phase = "live", self._t_end
                    if self._sleep_until(t0 + b["time"]):
                        break
                    self.signals.cmd("stop")
                    self._set("grace")
                    if self._sleep_until(self.clock() + self.cfg["grace"]):
                        break
                    self._set("pause")
                    self.closed.append((b["phase"], nr))
                    try:
                        self.on_series((b["phase"], nr))
                    except Exception:  # noqa: BLE001
                        log.exception("Serienergebnis konnte nicht verarbeitet werden")
                else:
                    continue
                break
            else:
                complete = True
        except Exception as e:  # noqa: BLE001
            self.error = f"Unerwarteter Fehler im Wettkampf: {type(e).__name__}"
            log.exception("DSB-Wettkampf abgestürzt")
        finally:
            with self._cv:
                self._phase = "done"
                complete = complete and not self._stopped and self.error is None
                cut = not complete
            if cut:
                self.signals.stop()
            try:
                self.on_done(complete)
            except Exception:  # noqa: BLE001
                log.exception("Abschluss des Wettkampfs fehlgeschlagen")

    def public(self):
        with self._cv:
            ph, bi, nr, tp = self._phase, self._block, self._serie, self._t_phase
        b = self.prog[bi]
        return {"phase": ph, "block": b["phase"], "title": b["title"], "serie": nr, "series": b["series"],
                "target": b["target"], "time": b["time"], "scored": b["scored"],
                "left": round(max(0.0, tp - self.clock()), 1) if tp is not None else None, "error": self.error}


# ---------------------------------------------------------------------------
# Speicherung (eigene Tabellen in der LaserGun-Datenbank)
# ---------------------------------------------------------------------------
_SCHEMA = """
CREATE TABLE IF NOT EXISTS dsb_series(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started REAL NOT NULL, ended REAL, cfg TEXT, results TEXT,
    probe INTEGER, prec INTEGER, duel INTEGER, total INTEGER, n_shots INTEGER DEFAULT 0, complete INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS dsb_shots(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    series_id INTEGER NOT NULL, ts REAL, nx REAL, ny REAL, lx REAL, ly REAL, vx REAL, vy REAL,
    ring INTEGER, target TEXT, phase TEXT, serie INTEGER, idx INTEGER, status TEXT, sight TEXT);
CREATE INDEX IF NOT EXISTS dsb_shots_series ON dsb_shots(series_id);
"""
_ready = set()


@contextmanager
def _db():
    if storage.DB not in _ready:
        init_db()
    with storage.db() as c:
        yield c


def init_db():
    """Tabellen anlegen; nach einem Absturz offene Wettkämpfe als abgebrochen abschließen (ohne Schüsse: entfernen)."""
    with storage.db() as c:
        c.executescript(_SCHEMA)
        c.execute("""DELETE FROM dsb_series WHERE ended IS NULL
                     AND NOT EXISTS (SELECT 1 FROM dsb_shots WHERE series_id = dsb_series.id)""")
        c.execute("""UPDATE dsb_series SET complete=0, ended=COALESCE(
                        (SELECT MAX(ts) FROM dsb_shots WHERE series_id = dsb_series.id), started)
                     WHERE ended IS NULL""")
    _ready.add(storage.DB)


def db_create(started, cfg):
    with _db() as c:
        return c.execute("INSERT INTO dsb_series(started, cfg) VALUES(?,?)", (started, json.dumps(cfg))).lastrowid


def db_add_shot(uid, s):
    with _db() as c:
        return c.execute("""INSERT INTO dsb_shots(series_id, ts, nx, ny, lx, ly, vx, vy, ring, target, phase, serie, idx, status, sight)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (uid, s["ts"], s["x"], s["y"], s["lx"], s["ly"], s["vx"], s["vy"], s["ring"], s["target"],
                          s["phase"], s["serie"], s["idx"], s["status"], s["sight"])).lastrowid


def db_finish(uid, ended, st, complete):
    with _db() as c:
        c.execute("""UPDATE dsb_series SET ended=?, results=?, probe=?, prec=?, duel=?, total=?, n_shots=?, complete=?
                     WHERE id=?""",
                  (ended, json.dumps(st["series"]), st["probe"], st["prec"], st["duel"], st["total"], st["n"], int(complete), uid))


def db_list():
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM dsb_series WHERE ended IS NOT NULL ORDER BY started DESC")]
    for r in rows:
        r.pop("cfg", None)
        r["results"] = json.loads(r["results"] or "[]")
    return rows


def db_get(uid):
    with _db() as c:
        r = c.execute("SELECT * FROM dsb_series WHERE id=?", (uid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["cfg"] = json.loads(d["cfg"] or "{}")
        d["results"] = json.loads(d["results"] or "[]")
        d["shots"] = [dict(x) for x in c.execute("SELECT * FROM dsb_shots WHERE series_id=? ORDER BY id", (uid,))]
    return d


def db_delete(uid):
    with _db() as c:
        c.execute("DELETE FROM dsb_shots WHERE series_id=?", (uid,))
        c.execute("DELETE FROM dsb_series WHERE id=?", (uid,))


# ---------------------------------------------------------------------------
# Druckvorlagen (je Scheibe ein A4-Blatt, Scheibe mittig, Maßstab 4 m ≙ 25 m, schwarz-weiß, Vektor)
# Gezeichnet aus TARGETS – dieselben Maße, mit denen gewertet wird.
# ---------------------------------------------------------------------------
def _page(tid):
    t = TARGETS[tid]
    cx, cy = t["center"]
    outer = t["rings"][-1][1] * K
    mirror = t["mirror"] * K
    pg = _Page()
    for i, (mx, my) in enumerate(circles.CORNERS_MM):
        pg.gray(0)
        pg.ellipse(mx, my, 3, 3)
        pg.ops.append("f")
        pg.gray(0, True)
        pg.width(.2)
        pg.line(mx - 6, my, mx + 6, my)
        pg.line(mx, my - 6, mx, my + 6)
        pg.text(mx + (4 if mx < 105 else -8), my + (9 if my < 148 else -5), str(i + 1), 11, True)
    pg.text(28, 30, f"DSB 2.53 - Großkaliberpistole 9 mm  |  {t['title']}", 13, True)
    pg.text(28, 37, f"Simulationsentfernung {SIM_M:g} m (Referenz {REF_M:g} m, Maßstab 1:{1 / K:g})  |  "
                    f"Ringe {t['rings'][-1][0]}-10  |  Visierbild Spiegel aufsitzend", 9)
    pg.text(28, 42.5, f"Maße nach DSB-Sportordnung Anhang 0.20, Scheibe Nr. {SHEET[tid]}, verkleinert auf {SIM_M:g} m.", 8.5)
    pg.gray(1)
    pg.gray(0, True)
    pg.width(.25)
    pg.ellipse(cx, cy, outer, outer)
    pg.ops.append("B")
    pg.gray(0)
    pg.ellipse(cx, cy, mirror, mirror)
    pg.ops.append("f")
    for v, rad in t["rings"]:
        pg.gray(1 if rad <= t["mirror"] + 1e-6 else 0, True)
        pg.width(.2)
        pg.ellipse(cx, cy, rad * K, rad * K)
        pg.ops.append("S")
    pg.gray(0)
    pg.gray(0, True)
    pg.width(.3)
    y = cy + outer + 45                                       # Kontrollmaß 100 mm, außerhalb der Scheibe
    pg.line(55, y, 155, y)
    for x in (55, 155):
        pg.line(x, y - 3, x, y + 3)
    for x in range(65, 155, 10):
        pg.line(x, y - 1.5, x, y + 1.5)
    pg.text(55, y + 8, "Kontrollmaß 100 mm - nach dem Druck nachmessen.", 8.5)
    pg.text(55, y + 13, "Drucken mit 100 % / 'Tatsächliche Größe', keine automatische Seitenanpassung.", 8.5, True)
    return "\n".join(pg.ops).encode("cp1252")


def pdf(tid):
    """Einseitiges A4-PDF der Scheibe tid ("prec" oder "duel")."""
    if tid not in TARGETS:
        raise ValueError("target: prec oder duel erwartet.")
    body = _page(tid)
    objs = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Count 1 /Kids [6 0 R] >>",
            3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
            5: b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream",
            6: (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {circles.PAGE_W * circles.PT:.2f} {circles.PAGE_H * circles.PT:.2f}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents 5 0 R >>").encode()}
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
