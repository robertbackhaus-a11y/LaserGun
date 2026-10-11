#!/usr/bin/env python3
# LaserGun – Dry-Fire-Lasertrainer
# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation, either version 3 of the
# License, or (at your option) any later version. This program is distributed WITHOUT ANY WARRANTY;
# see the GNU General Public License (LICENSE) for details.
"""LaserGun – Dry-Fire-Lasertrainer (macOS / Windows / Linux). Start: python run.py"""
import hashlib
import ipaddress
import json
import logging
import logging.handlers
import platform
import re
import sqlite3
import math
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import cv2
import numpy as np
from flask import Flask, Response, abort, jsonify, redirect, render_template, request, send_file
from flask import session as fsession
from werkzeug.exceptions import HTTPException, InternalServerError

import circles
import audio
import drill as drillmod
import game as wild
import storage
import camctl
import camdev
from camera import DETECTORS, Camera
from scoring import Target

BASE = Path(__file__).resolve().parent
VERSION = (BASE / "VERSION").read_text().strip() if (BASE / "VERSION").exists() else "dev"
DATA = BASE / "data"
SNAP = DATA / "snapshots"
SNAP.mkdir(parents=True, exist_ok=True)
SETTINGS_FILE = DATA / "settings.json"

DEFAULTS = {
    "camera_index": 0,     # AVFoundation-Index (0 = oft FaceTime-Kamera, C-400 dann 1)
    "camera_name": "",     # gewähltes Gerät per Name – Index wird bei jedem Öffnen neu gesucht
    "camera_uid": "",
    "camera_width": 1280,  # gewünschte Kameraauflösung (aus CAMERA_RESOLUTIONS); fehlt der Eintrag: 1280×720 wie bisher
    "camera_height": 720,
    "detector": "robust",  # Treffererkennung: "robust" (ab 2.2.0) oder "classic" (Verhalten von 2.1.0, Rückfall per Hand in settings.json)
    "threshold": 45,       # Empfindlichkeit: kleiner = empfindlicher
    "min_area": 3,         # min. Blobgröße in px
    "cooldown_ms": 250,    # Sperrzeit gegen Doppelzählung
    "uvc_device": 0,       # uvc-util Geräteindex (uvc-util -d)
    "auto_exposure": True,
    "exposure": 400,       # x 0,1 ms -> 400 = 40 ms
    "gain": 40,
    # Distanzsimulation
    "sim_real": 5, "sim_sim": 25, "sim_n": 20, "sim_caliber": 9.0, "sim_cal_on": True,
    "sim_hand": "R", "sim_corners": None,
    # Fangschuss
    "game_ex": "sau_front", "game_real": 3, "game_sim": 10, "game_n": 10, "game_corners": None,
    "game_style": None,
    # Darstellung des gestrichelten Zielbereichsrahmens im Kamerabild – nur Anzeige, der Zielbereich selbst ist fest
    "area_frame_show": True,       # Rahmen anzeigen (Treffer außerhalb des Bereichs werden unabhängig davon ignoriert)
    "area_frame_color": "#ffffff",
    "area_frame_alpha": 47,        # Deckkraft in % (47 % = Alpha 120 von 255, wie bisher)
    "area_frame_width": 1.2,       # Linienstärke in Bildpunkten
    "area_frame_style": "dash",    # solid · dash (Standard) · long · dot
    # Reaktionstraining (Zufalls-Beep)
    "drill_zones": [], "drill_distance": 3, "drill_n": 10, "drill_dmin": 2.0, "drill_dmax": 5.0,
    "drill_timeout": 4.0, "drill_pause": 3.0, "drill_comp_ms": 0, "drill_pen": None,
    # Netzwerk
    "net_enabled": False,  # andere Rechner im Netz dürfen zugreifen (gilt nach Neustart)
    "net_pw": None,        # salt$pbkdf2 – Passwort für Bedienung; ohne = nur Zuschauen
}


# --- Protokoll (data/lasergun.log, rotierend) – für Diagnose von Kamera-/Startproblemen ---
LOG_FILE = DATA / "lasergun.log"
_fh = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
_fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
logging.getLogger("lasergun").addHandler(_fh)
logging.getLogger("lasergun").setLevel(logging.INFO)
log = logging.getLogger("lasergun.app")


# --- Einstellungen (data/settings.json) ---------------------------------------------------------------------
# Schreiben: temporäre Datei im selben Ordner → flush/fsync → os.replace (atomar); der vorherige gültige Stand bleibt
# als settings.json.bak erhalten. Lesen: eine beschädigte Datei wird nie stillschweigend durch Standardwerte ersetzt –
# sie wird protokolliert, als settings.json.corrupt-<Zeit> gesichert und, falls möglich, aus der .bak wiederhergestellt.
_settings_lock = threading.RLock()


def _read_settings_file(path):
    """(dict, None) bei Erfolg, sonst (None, Fehlertext). utf-8-sig toleriert ein BOM (z. B. von Notepad)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:             # JSONDecodeError und UnicodeDecodeError sind ValueError
        return None, f"{type(e).__name__}: {e}"
    if not isinstance(data, dict):
        return None, f"JSON-Objekt erwartet, gefunden: {type(data).__name__}"
    return data, None


def _preserve_corrupt(path):
    kept = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        shutil.copy2(path, kept)
        return kept
    except OSError:
        log.exception("Beschädigte Einstellungsdatei konnte nicht gesichert werden")
        return None


def load_settings(path=None):
    path = Path(SETTINGS_FILE if path is None else path)
    s = dict(DEFAULTS)
    if not path.exists():
        return s
    data, err = _read_settings_file(path)
    if data is None:
        kept = _preserve_corrupt(path)
        log.error("Einstellungsdatei %s ist nicht lesbar (%s); Kopie: %s", path, err, kept)
        bak = path.with_name(path.name + ".bak")
        if bak.exists():
            data, err2 = _read_settings_file(bak)
            if data is not None:
                log.warning("Einstellungen aus der Sicherung %s wiederhergestellt", bak)
            else:
                log.error("Auch die Sicherung %s ist nicht lesbar (%s)", bak, err2)
        if data is None:
            log.error("Es werden Standardwerte verwendet (Passwort, Kalibrierung und Kameraauswahl müssen neu gesetzt werden)")
            return s
    s.update(data)
    return s


def _replace_file(src, dst):
    """os.replace mit kurzen Wiederholungen: Unter Windows blockieren Virenscanner/Editoren das Ziel manchmal kurz."""
    for attempt in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)


def save_settings():
    """settings.json atomar schreiben. True = gespeichert, False = Fehler (protokolliert, alte Datei unverändert)."""
    with _settings_lock:
        path = Path(SETTINGS_FILE)
        tmp = path.with_name(f"{path.name}.tmp-{os.getpid()}-{threading.get_ident()}")
        try:
            data = json.dumps(dict(settings), indent=2)         # Kopie: andere Threads dürfen weiter ändern
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if path.exists() and _read_settings_file(path)[0] is not None:       # nur gültigen Stand sichern
                bak_tmp = tmp.with_name(tmp.name + ".bak")
                shutil.copyfile(path, bak_tmp)
                _replace_file(bak_tmp, path.with_name(path.name + ".bak"))
            _replace_file(tmp, path)
            return True
        except Exception:  # noqa: BLE001
            log.exception("Einstellungen konnten nicht gespeichert werden (%s)", path)
            for leftover in (tmp, tmp.with_name(tmp.name + ".bak")):
                try:
                    leftover.unlink(missing_ok=True)
                except OSError:
                    pass
            return False


def _save_failed():
    return jsonify(error="Einstellungen konnten nicht gespeichert werden (siehe Protokoll)."), 500


# Wählbare Kameraauflösungen (Breite, Höhe). Gemessen mit einer USB-Kamera als MJPG: 640×480 und 1280×720 mit 30 fps,
# 1920×1080 mit etwa 25–27 fps. Nicht unterstützte Größen ersetzt der Treiber durch einen anderen Modus; LaserGun übernimmt
# dann den tatsächlich gelieferten und zeigt ihn an.
CAMERA_RESOLUTIONS = ((640, 480), (1280, 720), (1920, 1080))
DEFAULT_RESOLUTION = (1280, 720)
FRAME_STYLES = ("solid", "dash", "long", "dot")   # Strichmuster des Zielbereichsrahmens
FRAME_WIDTH = (0.5, 6.0)                          # Linienstärke von … bis (Bildpunkte)


settings = load_settings()


def _sanitize_camera_settings():
    """Unbrauchbare Auflösung in den Einstellungen (von Hand geändert, beschädigt) durch den Standard ersetzen."""
    try:
        res = (int(settings["camera_width"]), int(settings["camera_height"]))
        valid = res in CAMERA_RESOLUTIONS and not isinstance(settings["camera_width"], bool)
    except (KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        log.warning("Ungültige Kameraauflösung in den Einstellungen (%r × %r) – Standard %d×%d",
                    settings.get("camera_width"), settings.get("camera_height"), *DEFAULT_RESOLUTION)
        settings["camera_width"], settings["camera_height"] = DEFAULT_RESOLUTION


_sanitize_camera_settings()


def _sanitize_detector():
    if settings.get("detector") not in DETECTORS:
        log.warning("Ungültige Erkennungsart in den Einstellungen (%r) – Standard %s", settings.get("detector"), DEFAULTS["detector"])
        settings["detector"] = DEFAULTS["detector"]


_sanitize_detector()


def _sanitize_drill_settings():
    """Unbrauchbare Werte des Reaktionstrainings in den Einstellungen (von Hand geändert, beschädigt) durch Standardwerte ersetzen."""
    def num(key, lo, hi, cast=float):
        v = settings.get(key)
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi
        if not ok:
            log.warning("Ungültiger Wert für %s in den Einstellungen (%r) – Standard %r", key, v, DEFAULTS[key])
            settings[key] = DEFAULTS[key]
        else:
            settings[key] = cast(v)
    for key, lo, hi, cast in (("drill_distance", 1, 50, float), ("drill_n", 1, 100, int), ("drill_dmin", 0.5, 20, float),
                              ("drill_dmax", 0.5, 30, float), ("drill_timeout", 1, 15, float), ("drill_pause", 1, 15, float),
                              ("drill_comp_ms", -500, 500, int)):
        num(key, lo, hi, cast)
    pen = settings.get("drill_pen")
    if pen is not None and not (isinstance(pen, dict) and set(pen) <= set(drillmod.PEN_DEFAULT) and
                                all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= 30
                                    for v in pen.values())):
        log.warning("Ungültige Strafzeiten in den Einstellungen – Standard")
        settings["drill_pen"] = None
    zones = settings.get("drill_zones")
    try:
        good = isinstance(zones, list) and all(
            z["cls"] in drillmod.ZONES and len(z["points"]) >= 3 and
            all(len(pt) == 2 and all(isinstance(c, (int, float)) and not isinstance(c, bool) and 0 <= c <= 1 for c in pt)
                for pt in z["points"]) for z in zones)
    except (KeyError, TypeError):
        good = False
    if not good:
        if zones:
            log.warning("Ungültige Trefferzonen in den Einstellungen – verworfen")
        settings["drill_zones"] = []


_sanitize_drill_settings()


def _sanitize_frame_settings():
    """Unbrauchbare Werte der Rahmendarstellung in den Einstellungen durch die Standardwerte ersetzen."""
    def bad(key):
        log.warning("Ungültiger Wert für %s (%r) – Standard %r", key, settings.get(key), DEFAULTS[key])
        settings[key] = DEFAULTS[key]
    if not isinstance(settings.get("area_frame_show"), bool):
        bad("area_frame_show")
    c = settings.get("area_frame_color")
    if not (isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c)):
        bad("area_frame_color")
    else:
        settings["area_frame_color"] = c.lower()
    a = settings.get("area_frame_alpha")
    if isinstance(a, bool) or not isinstance(a, (int, float)) or not math.isfinite(a) or not 0 <= a <= 100:
        bad("area_frame_alpha")
    else:
        settings["area_frame_alpha"] = int(round(a))
    w = settings.get("area_frame_width")
    if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or not FRAME_WIDTH[0] <= w <= FRAME_WIDTH[1]:
        bad("area_frame_width")
    else:
        settings["area_frame_width"] = round(float(w), 1)
    if settings.get("area_frame_style") not in FRAME_STYLES:
        bad("area_frame_style")


_sanitize_frame_settings()


def _init_storage():
    """Datenbank anlegen bzw. öffnen. Eine unlesbare Datei (keine SQLite-Datenbank, beschädigt) wird nicht gelöscht, sondern als
    ``lasergun.db.corrupt-<Zeit>`` beiseitegelegt, danach beginnt eine neue Datenbank – sonst ließe sich LaserGun nicht mehr starten.
    Andere Fehler (gesperrt, Datenträger voll, keine Rechte) bewegen nichts und laufen zum Aufrufer."""
    try:
        storage.init()
    except sqlite3.DatabaseError as e:
        msg = str(e).lower()
        if "not a database" not in msg and "malformed" not in msg:
            log.error("Datenbank lässt sich nicht öffnen: %s", e)
            raise
        aside = storage.DB.with_name(f"{storage.DB.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
        log.error("Datenbank %s ist unlesbar (%s) – sie wird als %s beiseitegelegt, eine neue Datenbank beginnt", storage.DB, e, aside.name)
        os.replace(storage.DB, aside)
        storage.init()


_init_storage()

lock = threading.Lock()
session = None   # {"id", "started", "note", "targets": [Target]}
hits = []        # Treffer der laufenden Session
test_hits = []   # Treffer ohne Session (zum Einstellen)
_seq = 0
sim = None         # laufende Serie Distanzsimulation
sim_result = None  # letzte abgeschlossene Serie (für Ergebnisanzeige)
gm = None          # laufende Fangschuss-Serie
gm_result = None
dr = None          # laufendes Reaktionstraining {"id", "cfg", "engine", "shots"}
dr_result = None
_epoch_t = 0.0     # time.monotonic() des letzten Starts/Endes einer Einheit: Treffer, deren Bild davor liegt, gehören nicht mehr dazu
_storage_error = None   # {"error", "ts"}: letzter Speicherfehler während einer Einheit; bis zum nächsten erfolgreichen Start sichtbar


def _mark_epoch():
    global _epoch_t
    _epoch_t = time.monotonic()


def _area_of_points(*point_lists):
    """Zielbereich einer Einheit (Rechteck um die Punkte plus Rand, siehe drill.hit_area); Treffer außerhalb zählen nicht."""
    return drillmod.hit_area([{"points": pts} for pts in point_lists])


def _outside(area, nx, ny):
    return bool(area) and not (area[0] <= nx <= area[2] and area[1] <= ny <= area[3])


def _stored(fn, *args, default=None):
    """Datenbankzugriff während einer laufenden Einheit. Ein Fehler wird protokolliert und gemeldet (``storage`` im Zustand),
    bricht die Einheit aber nicht ab und lässt keinen halb beendeten Zustand zurück: Die Daten bleiben im Speicher sichtbar."""
    global _storage_error
    try:
        return fn(*args)
    except sqlite3.Error:
        log.exception("Speichern fehlgeschlagen (%s)", getattr(fn, "__name__", fn))
        _storage_error = {"error": "Speichern fehlgeschlagen – die Daten dieser Einheit sind möglicherweise nicht dauerhaft "
                                   "gesichert (Details im Protokoll).", "ts": time.time()}
        return default


def _memory_summary(sess, hs, ended):
    """Zusammenfassung einer Session aus dem Speicher (wie storage.get_summary), falls die Datenbank sie nicht liefert."""
    scored = sum(1 for h in hs if h["score"] is not None)
    misses = sum(1 for h in hs if h["target"] is None)
    has_ring = any(t.kind == "ring" for t in sess["targets"])
    denom = scored + (misses if has_ring else 0)
    total = sum(h["score"] for h in hs if h["score"] is not None)
    return {"id": sess["id"], "started": sess["started"], "ended": ended, "note": sess["note"], "shots": len(hs), "total": total,
            "scored": scored, "misses": misses, "avg": round(total / denom, 2) if has_ring and denom else None,
            "n_targets": len(sess["targets"])}
_beeper = None
_beeper_lock = threading.Lock()


def beeper():
    """Startsignal-Ausgabe (einmalig, erst beim ersten Bedarf). Fehler (kein Audiogerät, Datei nicht schreibbar) laufen
    zum Aufrufer – nie unter ``lock``, damit der Kamera-Thread nicht blockiert."""
    global _beeper
    with _beeper_lock:
        if _beeper is None:
            _beeper = audio.Beeper(DATA / "sounds")
        return _beeper


def classify(nx, ny):
    """Treffer dem Ziel mit dem höchsten Wert zuordnen (bei Überlappung)."""
    best_i, best_s = None, None
    for i, t in enumerate(session["targets"]):
        if t.contains(nx, ny):
            s = t.score(nx, ny)
            if best_i is None or (s is not None and (best_s is None or s > best_s)):
                best_i, best_s = i, s
    return best_i, best_s


def on_hit(nx, ny, peak):
    global _seq
    t = cam.hit_time if cam.hit_time is not None else time.monotonic()      # Bildzeitpunkt (monoton), auch für die Reaktionszeit
    with lock:
        if t < _epoch_t:
            log.debug("Verspäteter Treffer verworfen (Bild lag %.3f s vor dem Start/Ende der Einheit)", _epoch_t - t)
            return
        _seq += 1
        h = {"id": _seq, "x": round(nx, 5), "y": round(ny, 5), "ts": time.time(),
             "peak": peak, "target": None, "score": None, "t": t}
        unit = None if dr else (sim or gm or session)
        if unit and _outside(unit.get("area"), nx, ny):
            test_hits.append(h)                        # außerhalb des Zielbereichs (meist Spiegelung): nur anzeigen, nicht werten
            del test_hits[:-25]
            return
        if dr:
            if not dr["engine"].hit(h):                # Pause/Ende: wie ein Treffer ohne Session nur anzeigen
                test_hits.append(h)
                del test_hits[:-25]
        elif sim:
            sim_shot(h)
        elif gm:
            gm_shot(h)
        elif session:
            h["target"], h["score"] = classify(nx, ny)
            h["db_id"] = _stored(storage.add_hit, session["id"], h)
            hits.append(h)
        else:
            test_hits.append(h)
            del test_hits[:-25]


def sim_shot(h):
    """Schuss der laufenden Simulations-Serie verbuchen (lock gehalten)."""
    c = sim["cfg"]
    dx, dy = sim["geo"].to_mm(h["x"], h["y"])
    s = {"id": h["id"], "x": h["x"], "y": h["y"], "ts": h["ts"],
         "dx": round(dx, 2), "dy": round(dy, 2), "hit": math.hypot(dx, dy) <= c["r_eff"]}
    s["db_id"] = _stored(storage.sim_add_shot, sim["id"], s)
    sim["shots"].append(s)
    if len(sim["shots"]) >= c["n"]:
        sim_close(True)


def gm_shot(h):
    """Schuss der laufenden Fangschuss-Serie verbuchen (lock gehalten)."""
    s = {"id": h["id"], "x": h["x"], "y": h["y"], "ts": h["ts"], "peak": h["peak"], **gm["geo"].shot(h["x"], h["y"])}
    s["db_id"] = _stored(storage.game_add_shot, gm["id"], s)
    gm["shots"].append(s)
    if len(gm["shots"]) >= gm["cfg"]["n"]:
        gm_close(True)


def gm_pub(s):
    return {k: s.get(k) for k in ("id", "x", "y", "zone", "points", "label", "dx", "dy", "peak")}


def gm_stats(g=None):
    g = gm if g is None else g
    st = wild.series_stats(g["shots"])
    st["mpi_norm"] = g["geo"].mpi_norm(st)
    return st


def gm_close(complete):
    global gm, gm_result
    c = gm["cfg"]
    st = gm_stats()
    _stored(storage.game_finish, gm["id"], time.time(), st, complete)
    gm_result = {"id": gm["id"], "cfg": c, "stats": st, "complete": complete, "geom": gm["geom"],
                 "shots": [gm_pub(x) for x in gm["shots"]],
                 "advice": wild.advice(_stored(storage.game_list, True, default=[]), c["ex"], c["real"], c["sim"])}
    gm = None
    _mark_epoch()


def gm_public(g=None):
    g = gm if g is None else g
    if not g:
        return None
    return {"id": g["id"], "cfg": g["cfg"], "geom": g["geom"], "stats": gm_stats(g),
            "shots": [gm_pub(s) for s in g["shots"]]}


def dr_pub(s):
    return {k: s.get(k) for k in ("id", "idx", "x", "y", "rt", "zone", "penalty", "total", "early", "label", "delay")}


def dr_shot(s):
    """Vom Ablaufthread des Reaktionstrainings: Schuss speichern und anzeigen."""
    with lock:
        if not dr:
            return
        s["id"] = len(dr["shots"]) + 1
        s["db_id"] = _stored(storage.drill_add_shot, dr["id"], s)
        dr["shots"].append(s)


def dr_done(complete):
    """Vom Ablaufthread am Ende (fertig, abgebrochen oder Fehler)."""
    global dr, dr_result
    with lock:
        if not dr:
            return
        st = drillmod.stats(dr["shots"], dr["cfg"]["pen"])
        error = dr["engine"].error
        if dr["shots"]:
            _stored(storage.drill_finish, dr["id"], time.time(), st, complete)
        else:
            _stored(storage.drill_delete, dr["id"])
        dr_result = ({"id": dr["id"], "cfg": dr["cfg"], "stats": st, "complete": complete, "error": error,
                      "shots": [dr_pub(x) for x in dr["shots"]]}
                     if dr["shots"] or error else None)
        dr = None
        _mark_epoch()


def dr_public(d=None):
    d = dr if d is None else d
    if not d:
        return None
    return {"id": d["id"], "cfg": d["cfg"], "state": d["engine"].public(),
            "stats": drillmod.stats(d["shots"], d["cfg"]["pen"]), "shots": [dr_pub(x) for x in d["shots"]]}


def sim_stats(shots, c):
    return circles.series_stats(shots, c["stage"], c["real"], c["sim"], c["caliber"], c["cal_on"], c["hand"])


def sim_close(complete):
    """Serie beenden, speichern, Ergebnis + Empfehlung bereitstellen (lock gehalten)."""
    global sim, sim_result
    c = sim["cfg"]
    st = sim_stats(sim["shots"], c)
    st["mpi_norm"] = mpi_norm(sim["geo"], st)
    _stored(storage.sim_finish, sim["id"], time.time(), st, complete)
    rec = circles.recommend(_stored(storage.sim_list, True, default=[]), c["sim"])
    sim_result = {"id": sim["id"], "cfg": c, "stats": st, "rec": rec, "complete": complete,
                  "geom": sim["geom"], "shots": [sim_pub(x) for x in sim["shots"]]}
    sim = None
    _mark_epoch()


def mpi_norm(geo, st):
    if st["mpi_x"] is None:
        return None
    cx, cy = circles.CENTER_MM
    return geo.to_norm([(cx + st["mpi_x"], cy - st["mpi_y"])])[0]


def sim_pub(s):
    return {k: s[k] for k in ("id", "x", "y", "dx", "dy", "hit")}


def sim_cfg(b):
    """Serien-Konfiguration aus Request + Settings."""
    real = _distance(b.get("real", settings["sim_real"]), "real")
    simd = _distance(b.get("sim", settings["sim_sim"]), "sim")
    if simd <= real:
        raise ValueError("Simulierte Distanz muss größer als die reale sein.")
    stage = circles.clamp_stage(_int(b.get("stage", 0), "stage"))
    cal_on = _bool(b.get("cal_on", settings["sim_cal_on"]), "cal_on")
    caliber = max(4.0, min(12.0, _num(b.get("caliber", settings["sim_caliber"]), "caliber")))
    hand = b.get("hand", settings["sim_hand"])
    if hand not in ("L", "R"):
        raise ApiError(400, "hand: 'L' oder 'R' erwartet.")
    return {"real": real, "sim": simd, "stage": stage, "cal_on": cal_on, "caliber": caliber,
            "hand": hand,
            "n": max(5, min(100, int(_num(b.get("n", settings["sim_n"]), "n")))),
            "d_sim": circles.STAGES[stage], "d_real": round(circles.d_real(stage, real, simd), 2),
            "r_eff": circles.r_eff(stage, real, simd, caliber, cal_on)}


EXPO = {"msg": "", "ok": None, "ts": 0}     # letzter Belichtungsstatus (für die Anzeige)


def _expo_apply(tag):
    ok, msg = apply_exposure()
    vok, vmsg = camctl.verify(settings, cam)
    EXPO.update(ok=ok if vok is None else (ok and vok), ts=time.time(),
                msg=f"{msg[:120]} · {vmsg}" if vok is not None else msg[:160])
    log.info("Belichtung (%s): %s | %s", tag, msg[:200], vmsg)
    return ok, vok


def _on_cam_open():
    """Nach jedem (Neu-)Verbinden: manuelle Belichtung setzen und prüfen.
    AVFoundation/Treiber setzen die Kamera beim Start teils zurück -> nach 1,5 s und 4 s erneut, bis sie sitzt."""
    if settings["auto_exposure"] or not camctl.tool()[0]:
        return

    def run():
        for i, delay in enumerate((0, 1.5, 4.0)):
            time.sleep(delay)
            if not cam.ok:
                return
            ok, vok = _expo_apply(f"Start {i + 1}")
            if ok and vok is not False and i >= 1:
                return
    threading.Thread(target=run, daemon=True).start()


def _resolve_cam():
    idx, found, devs = camdev.resolve(settings.get("camera_name"), settings.get("camera_uid"), settings["camera_index"])
    name = next((d["name"] for d in devs if d["index"] == idx), "")
    if found is False:
        log.warning("Gespeicherte Kamera '%s' nicht gefunden – nutze Index %s. Geräte: %s",
                    settings.get("camera_name"), idx, [d["name"] for d in devs])
    return idx, name


def _new_camera():
    return Camera(settings["camera_index"], width=settings["camera_width"], height=settings["camera_height"],
                  detector=settings["detector"], on_hit=on_hit, on_open=_on_cam_open, resolver=_resolve_cam)


cam = _new_camera()


def apply_detection():
    cam.threshold = int(settings["threshold"])
    cam.min_area = int(settings["min_area"])
    cam.cooldown = int(settings["cooldown_ms"]) / 1000


def apply_exposure():
    return camctl.apply(settings, cam)


apply_detection()
app = Flask(__name__)
BIND = {"host": "127.0.0.1", "port": 5001}      # tatsächlich gebundene Adresse (main)
SECRET_FILE = DATA / "secret.key"
if not SECRET_FILE.exists():
    SECRET_FILE.write_bytes(secrets.token_bytes(32))
app.secret_key = SECRET_FILE.read_bytes()
app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True)


# --- Netzwerkzugriff -----------------------------------------------------------
def is_local():
    try:
        ip = ipaddress.ip_address((request.remote_addr or "").split("%")[0])
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip       # ::ffff:127.0.0.1 (Dual-Stack) gilt als lokal
    return ip.is_loopback


# --- Browser-Schutz (SEC-01) ---------------------------------------------------------
# Schützt die Schreib-API vor fremden Webseiten im Browser des Nutzers (Cross-Site-Anfragen) und vor DNS-Rebinding.
# Die Qt-Oberfläche (Flask-Testclient), run.py (urllib) und Werkzeuge wie curl senden keinen Origin-Header und
# bleiben unberührt. Erlaubte Host-Namen: localhost, IP-Adressen, Rechnername (auch .local) und die Liste in der
# Umgebungsvariablen LASERGUN_ALLOWED_HOSTS (kommagetrennt, z. B. für einen DNS-Namen im Heimnetz).
STATE_CHANGING = ("POST", "PUT", "PATCH", "DELETE")
DEFAULT_PORT = {"http": 80, "https": 443}


class ApiError(Exception):
    """Fehler mit HTTP-Status; wird als {"error": "..."} ausgeliefert."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _split_authority(value):
    """(Hostname klein, Port|None) aus 'host[:port]'; None bei ungültiger Angabe."""
    if not value or any(ch in value for ch in "@/\\ \t\r\n"):
        return None
    try:
        parts = urlsplit("//" + value)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if not host:
        return None
    return host.rstrip(".").lower(), port


def _own_host_names():
    names = set()
    try:
        own = socket.gethostname().strip().lower()
    except OSError:
        own = ""
    if own:
        names.update((own, own + ".local"))
    extra = os.environ.get("LASERGUN_ALLOWED_HOSTS", "")
    names.update(x.strip().lower().rstrip(".") for x in extra.split(",") if x.strip())
    return names


def _host_allowed(host):
    if host == "localhost":
        return True
    try:
        ipaddress.ip_address(host)                    # IP-Adressen können nicht per DNS umgebogen werden
        return True
    except ValueError:
        return host in _own_host_names()


def _deny(status, message):
    if request.path.startswith("/api/") or request.method not in ("GET", "HEAD"):
        return jsonify(error=message), status
    return Response(message, status, mimetype="text/plain; charset=utf-8")


def _browser_guard():
    """None = zulässig, sonst Fehlerantwort."""
    auth = _split_authority(request.host)
    if auth is None:
        return _deny(400, "Ungültiger Host-Header.")
    host, port = auth
    if not _host_allowed(host) or (port is not None and port != BIND["port"]):
        return _deny(403, "Host nicht erlaubt (weitere Namen: Umgebungsvariable LASERGUN_ALLOWED_HOSTS).")
    if request.method not in STATE_CHANGING:
        return None
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return _deny(403, "Anfrage von fremder Webseite abgelehnt.")
    origin = request.headers.get("Origin")
    if origin is not None:                            # Browser senden Origin bei jeder schreibenden Anfrage
        try:
            o = urlsplit(origin)
            o_host, o_port = (o.hostname or "").rstrip(".").lower(), o.port
        except ValueError:
            return _deny(403, "Ungültiger Origin-Header.")
        scheme = o.scheme if o.scheme in DEFAULT_PORT else None
        if (scheme is None or o_host != host
                or (o_port or DEFAULT_PORT[scheme]) != (port or DEFAULT_PORT[scheme])):
            return _deny(403, "Anfrage von fremdem Origin abgelehnt.")
    if request.content_length or request.headers.get("Transfer-Encoding"):
        wanted = "application/x-www-form-urlencoded" if request.path == "/login" else "application/json"
        if request.mimetype != wanted:
            return _deny(415, f"Content-Type {wanted} erforderlich.")
    return None


MAX_BODY_BYTES = 1_000_000
app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES        # größere Anfragen: 413


def _reject_constant(name):
    raise ValueError(f"nicht endliche Zahl {name}")


def _finite_float(text):
    v = float(text)
    if not math.isfinite(v):
        raise ValueError("nicht endliche Zahl")
    return v


def json_body():
    """Erwartet einen JSON-Objekt-Body mit Content-Type application/json (ohne NaN/Infinity)."""
    if request.mimetype != "application/json":
        raise ApiError(415, "Content-Type application/json erforderlich.")
    try:
        data = json.loads(request.get_data(as_text=True), parse_constant=_reject_constant, parse_float=_finite_float)
    except (ValueError, RecursionError) as e:             # JSONDecodeError ist ein ValueError
        raise ApiError(400, f"Ungültiges JSON: {e}")
    if not isinstance(data, dict):
        raise ApiError(400, "Ungültiges JSON: ein Objekt wird erwartet.")
    return data


# --- Eingabevalidierung (API-02) -----------------------------------------------------
# Prüft nur eindeutig falsche Eingaben und antwortet mit 400 (ApiError). Vorhandene Begrenzungen (z. B. Schusszahl,
# Kaliber, Schwellen) bleiben wie in 2.0.1 bestehende Klemmungen; sonst wird nichts stillschweigend korrigiert.
MAX_DISTANCE_M = 1000.0
COORD_EPS = 1e-6                                           # Rundungstoleranz für normierte Koordinaten 0..1
MIN_SHAPE_AREA_PX = 4.0                                    # Fläche, unter der Zielpolygone als entartet gelten


def _num(v, name):
    """Endliche Zahl (int/float oder Zahlentext) → float; sonst ApiError 400. Wahrheitswerte sind keine Zahlen."""
    if isinstance(v, bool) or v is None or not isinstance(v, (int, float, str)):
        raise ApiError(400, f"{name}: Zahl erwartet.")
    try:
        x = float(v.strip() if isinstance(v, str) else v)
    except (ValueError, OverflowError):
        raise ApiError(400, f"{name}: Zahl erwartet.")
    if not math.isfinite(x):
        raise ApiError(400, f"{name}: endliche Zahl erwartet.")
    return x


def _int(v, name, lo=None, hi=None):
    x = _num(v, name)
    if x != int(x):
        raise ApiError(400, f"{name}: ganze Zahl erwartet.")
    x = int(x)
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        raise ApiError(400, f"{name}: Wert zwischen {lo} und {hi} erwartet.")
    return x


def _bool(v, name):
    if not isinstance(v, bool):
        raise ApiError(400, f"{name}: true oder false erwartet.")
    return v


def _text(v, name, maxlen):
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ApiError(400, f"{name}: Text erwartet.")
    if len(v) > maxlen:
        raise ApiError(400, f"{name}: höchstens {maxlen} Zeichen.")
    return v


def _pairs(v, name, max_n):
    """Liste von [x, y]-Paaren mit normierten Koordinaten (0..1) → Liste von Float-Listen."""
    if not isinstance(v, (list, tuple)):
        raise ApiError(400, f"{name}: Liste von [x, y]-Paaren erwartet.")
    if len(v) > max_n:
        raise ApiError(400, f"{name}: höchstens {max_n} Punkte.")
    out = []
    for i, pt in enumerate(v):
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise ApiError(400, f"{name}[{i}]: [x, y] erwartet.")
        x, y = _num(pt[0], f"{name}[{i}].x"), _num(pt[1], f"{name}[{i}].y")
        if not (-COORD_EPS <= x <= 1 + COORD_EPS and -COORD_EPS <= y <= 1 + COORD_EPS):
            raise ApiError(400, f"{name}[{i}]: Koordinaten müssen zwischen 0 und 1 liegen.")
        out.append([x, y])
    return out


def _corners(v):
    """Eckpunkte der Kalibrierung. Fehlend/leer bleibt leer (die Geometrie meldet dann „Genau 4 Eckpunkte nötig.“)."""
    return _pairs(v or [], "corners", 8)


def _query_num(name, default):
    raw = request.args.get(name)
    return _num(default if raw is None else raw, name)


def _distance(v, name):
    x = _num(v, name)
    if not 0 < x <= MAX_DISTANCE_M:
        raise ValueError(f"{name}: Distanz zwischen 0 und {MAX_DISTANCE_M:g} m erwartet.")
    return x


def _target_from_json(d, fw, fh, name="Ziel"):
    """Target aus einem JSON-Objekt. ApiError 400 bei unzulässigen Werten oder entarteter Geometrie.
    Weniger als 3 Punkte ergeben wie in 2.0.1 ein Target ohne Wirkung (valid == False)."""
    if not isinstance(d, dict):
        raise ApiError(400, f"{name}: Objekt erwartet.")
    kind = d.get("kind", "zone")
    if kind not in ("ring", "zone"):
        raise ApiError(400, f"{name}.kind: 'ring' oder 'zone' erwartet.")
    pts = _pairs(d.get("points", []), f"{name}.points", 500)
    outer = _int(d.get("outer", 1), f"{name}.outer")
    label = _text(d.get("name", ""), f"{name}.name", 100)
    if len(pts) >= 3:
        area = abs(float(cv2.contourArea(np.float32([[x * fw, y * fh] for x, y in pts]))))
        if area < MIN_SHAPE_AREA_PX:
            raise ApiError(400, f"{name}: Die Punkte liegen auf einer Linie oder zu eng beieinander.")
    try:
        t = Target(kind, pts, fw, fh, outer, label)
    except (cv2.error, ValueError) as e:
        raise ApiError(400, f"{name}: Die Punkte ergeben keine gültige Form ({type(e).__name__}).")
    if t.ellipse is not None:
        cx, cy, a, b, ang = t.ellipse
        if not all(math.isfinite(v) for v in (cx, cy, a, b, ang)) or min(a, b) < 0.5:
            raise ApiError(400, f"{name}: Die Punkte ergeben keine gültige Ellipse.")
    return t


def _pw_hash(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    return f"{salt}${hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), 200_000).hex()}"


def _pw_ok(pw):
    stored = settings.get("net_pw")
    return bool(stored) and secrets.compare_digest(_pw_hash(pw, stored.split("$", 1)[0]), stored)


def role():
    """local = am Rechner selbst · control = im Netz angemeldet · viewer = im Netz, nur Zuschauen."""
    if is_local():
        return "local"
    pw = settings.get("net_pw")
    if pw and fsession.get("auth") == pw[-16:]:
        return "control"
    return "viewer"


_LAN_CACHE = {"t": 0.0, "port": None, "urls": []}
LAN_CACHE_S = 5.0                            # Rechnername/Adressen ändern sich selten; /api/state fragt alle 120 ms


def lan_urls():
    c = _LAN_CACHE
    now = time.monotonic()
    if c["port"] == BIND["port"] and now - c["t"] < LAN_CACHE_S:
        return list(c["urls"])
    urls = _lan_urls()
    c.update(t=now, port=BIND["port"], urls=urls)
    return list(urls)


def _lan_urls():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))          # kein Paket – nur Routing-Auswahl
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    urls = [f"http://{ip}:{BIND['port']}" for ip in sorted(ips) if not ip.startswith(("127.", "169.254."))]
    host = socket.gethostname()
    if host and "." not in host and sys.platform == "darwin":
        host += ".local"
    return urls + ([f"http://{host}:{BIND['port']}"] if host else [])


def net_public():
    lan_bound = BIND["host"] not in ("127.0.0.1", "localhost", "::1")
    return {"enabled": bool(settings.get("net_enabled")), "bound": BIND["host"], "has_pw": bool(settings.get("net_pw")),
            "urls": lan_urls() if lan_bound else [], "restart": bool(settings.get("net_enabled")) != lan_bound,
            "can_restart": True}


def settings_public():
    return {k: v for k, v in settings.items() if k not in ("net_pw",)}


@app.errorhandler(ApiError)
def _api_error(e):
    return jsonify(error=e.message), e.status


@app.errorhandler(sqlite3.Error)
def _db_failure(e):
    log.exception("Datenbankfehler bei %s %s", request.method, request.path)
    return jsonify(error="Datenbankfehler – die Daten konnten nicht gelesen oder gespeichert werden (Details im Protokoll)."), 500


@app.errorhandler(Exception)
def _unexpected(e):
    log.exception("Unerwarteter Fehler bei %s %s", request.method, request.path)
    if request.path.startswith("/api/"):
        return jsonify(error="Interner Fehler (Details im Protokoll)."), 500
    return InternalServerError()


@app.errorhandler(HTTPException)
def _http_error(e):
    if request.path.startswith("/api/"):
        return jsonify(error=e.description or e.name), e.code
    return e


@app.before_request
def guard():
    denied = _browser_guard()
    if denied is not None:
        return denied
    if is_local():
        return None
    if not settings.get("net_enabled"):
        return Response("LaserGun: Netzwerkzugriff ist deaktiviert (am Rechner unter 'Netzwerk' freigeben).",
                        403, mimetype="text/plain; charset=utf-8")
    if request.path in ("/login", "/logout") or request.path.startswith("/static/"):
        return None
    if request.path in ("/api/net", "/api/restart"):
        return jsonify(error="Nur am Rechner selbst."), 403
    if role() == "control" or request.method in ("GET", "HEAD"):
        return None
    return jsonify(error="Nur Zuschauer – für Bedienung anmelden."), 403


app.context_processor(lambda: {"version": VERSION, "role": role(), "has_pw": bool(settings.get("net_pw"))})


@app.route("/login", methods=["GET", "POST"])
def login():
    err = ""
    if request.method == "POST":
        if _pw_ok(request.form.get("pw", "")):
            fsession["auth"] = settings["net_pw"][-16:]
            fsession.permanent = True
            return redirect("/")
        time.sleep(1.0)                               # Bremse gegen Durchprobieren
        err = "Falsches Passwort." if settings.get("net_pw") else "Kein Passwort gesetzt – nur Zuschauen möglich."
    return render_template("login.html", err=err)


@app.get("/logout")
def logout():
    fsession.pop("auth", None)
    return redirect("/")


@app.get("/license")
def license_page():
    p = BASE / "LICENSE"
    return Response(p.read_text(encoding="utf-8") if p.exists() else "GPL-3.0-or-later",
                    mimetype="text/plain; charset=utf-8")


@app.post("/api/net")
def api_net():
    b = json_body()
    enabled = _bool(b["enabled"], "enabled") if "enabled" in b else None
    clear_pw = _bool(b["clear_pw"], "clear_pw") if "clear_pw" in b else False
    pw = _text(b.get("password"), "password", 256) if not clear_pw else ""
    if pw and len(pw) < 4:
        return jsonify(error="Passwort mindestens 4 Zeichen."), 400
    if enabled is not None:
        settings["net_enabled"] = enabled
    if clear_pw:
        settings["net_pw"] = None
    elif pw:
        settings["net_pw"] = _pw_hash(pw)
    if not save_settings():
        return _save_failed()
    return jsonify(ok=True, net=net_public())


def _restart():
    time.sleep(0.6)
    cam.stop()
    args = [sys.executable, str(BASE / "run.py"), "--no-browser", "--restart"]
    if os.name == "nt":
        subprocess.Popen(args, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        os._exit(0)
    for fd in range(3, 4096):              # Server-Socket (von Werkzeug vererbbar gesetzt) nicht mitnehmen
        try:
            os.set_inheritable(fd, False)
        except OSError:
            pass
    os.execv(sys.executable, args)


@app.post("/api/restart")
def api_restart():
    threading.Thread(target=_restart, daemon=True).start()
    return jsonify(ok=True)


def session_public(sess=None):
    sess = session if sess is None else sess
    if not sess:
        return None
    return {"id": sess["id"], "started": sess["started"], "note": sess["note"],
            "targets": [t.to_dict() for t in sess["targets"]]}


def sim_public(s=None):
    s = sim if s is None else s
    if not s:
        return None
    st = sim_stats(s["shots"], s["cfg"])
    st["mpi_norm"] = mpi_norm(s["geo"], st)
    return {"id": s["id"], "cfg": s["cfg"], "geom": s["geom"], "stats": st,
            "shots": [sim_pub(x) for x in s["shots"]]}


def _state_snapshot():
    """Konsistente Momentaufnahme des Trainingszustands. Nur mit gehaltenem lock aufrufen.

    Kopiert ausschließlich Listen und Verweise (Schüsse, Treffer, Konfiguration und Ergebnisse werden nach dem Anlegen
    nie verändert); Berechnung und JSON-Aufbau erfolgen danach außerhalb des Locks."""
    def series(x):
        return None if not x else {"id": x["id"], "cfg": x["cfg"], "geo": x["geo"], "geom": x["geom"],
                                   "shots": list(x["shots"])}
    return {"session": None if not session else {**session, "targets": list(session["targets"])},
            "hits": list(hits), "test_hits": list(test_hits),
            "sim": series(sim), "sim_result": sim_result, "gm": series(gm), "gm_result": gm_result,
            "dr": None if not dr else {"id": dr["id"], "cfg": dr["cfg"], "engine": dr["engine"], "shots": list(dr["shots"])},
            "dr_result": dr_result,
            "storage": dict(_storage_error) if _storage_error else None}


def pub(h):
    return {k: h[k] for k in ("id", "x", "y", "target", "score", "peak")}


# --- Seiten ----------------------------------------------------------------
@app.get("/")
def index():
    return render_template("index.html", sim_cfg=circles.config(), game_cfg=wild.config(), cam_res=CAMERA_RESOLUTIONS)


@app.get("/history")
def history():
    return render_template("history.html", game_cfg=wild.config())


@app.get("/frame.jpg")
def frame_jpg():
    """Einzelbild – zuverlässiger als MJPEG (Safari/WLAN)."""
    jpg = cam.get_jpeg()
    if not jpg:
        abort(503)
    return Response(jpg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/video")
def video():
    def gen():
        while True:
            jpg = cam.get_jpeg()
            if jpg:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
            time.sleep(1 / 30)
    return Response(gen(), mimetype="multipart/x-mixed-replace; boundary=frame")


# --- Live-API ----------------------------------------------------------------
@app.get("/api/state")
def api_state():
    with lock:
        snap = _state_snapshot()             # nur kopieren; alles Weitere läuft außerhalb des Locks
    tool = camctl.tool()
    return jsonify(session=session_public(snap["session"]),
                   hits=[pub(h) for h in snap["hits"]],
                   test_hits=[pub(h) for h in snap["test_hits"]],
                   sim=sim_public(snap["sim"]), sim_result=snap["sim_result"],
                   game=gm_public(snap["gm"]), game_result=snap["gm_result"],
                   drill=dr_public(snap["dr"]), drill_result=snap["dr_result"], storage=snap["storage"],
                   game_style=wild.style_norm(settings.get("game_style")),
                   camera=cam.status(), settings=settings_public(), uvc=tool[0],
                   access={"role": role(), "has_pw": bool(settings.get("net_pw"))},
                   net=net_public() if is_local() else None,
                   camctl={"ok": tool[0], "name": tool[1], "hint": tool[2], "platform": camctl.PLATFORM},
                   expo=EXPO)


@app.post("/api/fit")
def api_fit():
    fw, fh = cam.size
    return jsonify(_target_from_json(json_body(), fw, fh).to_dict())


@app.get("/api/targets/last")
def api_last_targets():
    fw, fh = cam.size
    return jsonify([Target.from_dict(d, fw, fh).to_dict() for d in storage.last_targets()])


def _save_snapshot(sid, frame):
    """Kamerabild der Session ablegen; ein Fehler dabei darf den Start nicht verhindern."""
    if frame is None:
        return
    try:
        if not cv2.imwrite(str(SNAP / f"{sid}.jpg"), frame):
            log.error("Schnappschuss der Session %s konnte nicht geschrieben werden", sid)
    except Exception:  # noqa: BLE001
        log.exception("Schnappschuss der Session %s konnte nicht geschrieben werden", sid)


@app.post("/api/session/start")
def api_start():
    global session, _storage_error
    body = json_body()
    fw, fh = cam.size
    raw_targets = body.get("targets", [])
    if not isinstance(raw_targets, list) or len(raw_targets) > 50:
        raise ApiError(400, "targets: Liste mit höchstens 50 Zielen erwartet.")
    tl = [t for t in (_target_from_json(d, fw, fh, f"Ziel {i + 1}") for i, d in enumerate(raw_targets)) if t.valid]
    note = body.get("note")
    if note is not None and not isinstance(note, str):
        raise ApiError(400, "note: Text erwartet.")
    if not tl:
        return jsonify(error="Kein gültiges Ziel (mind. 3 Punkte)."), 400
    with lock:
        if session or sim or gm or dr:
            return jsonify(error="Session/Serie läuft bereits."), 409
        note = (note or "").strip()[:200]
        started = time.time()
        sid = storage.create_session(started, note, [t.to_dict() for t in tl], fw, fh)
        frame = cam.get_frame()              # Bild genau zum Start dieser Einheit (Kopie)
        session = {"id": sid, "started": started, "note": note, "targets": tl, "area": _area_of_points(*(t.points for t in tl))}
        hits.clear()
        test_hits.clear()
        _storage_error = None
        _mark_epoch()
    _save_snapshot(sid, frame)               # JPEG-Kodierung und Schreiben außerhalb des Locks
    return jsonify(ok=True, id=sid)


@app.post("/api/session/stop")
def api_stop():
    global session
    with lock:
        if not session:
            return jsonify(error="Keine Session aktiv."), 400
        sid, ended = session["id"], time.time()
        targets = [t.to_dict() for t in session["targets"]]
        _stored(storage.end_session, sid, ended)
        summary = _stored(storage.get_summary, sid) or _memory_summary(session, hits, ended)
        session = None
        hits.clear()
        _mark_epoch()
    return jsonify(ok=True, summary=summary, targets=targets)


@app.post("/api/hit/delete_last")
def api_delete_last():
    with lock:
        if sim and sim["shots"]:
            _stored(storage.sim_delete_shot, sim["shots"].pop()["db_id"])
        elif gm and gm["shots"]:
            _stored(storage.game_delete_shot, gm["shots"].pop()["db_id"])
        elif session and hits:
            _stored(storage.delete_hit, hits.pop()["db_id"])
        elif test_hits:
            test_hits.pop()
    return jsonify(ok=True)


@app.post("/api/test/clear")
def api_test_clear():
    with lock:
        test_hits.clear()
    return jsonify(ok=True)


@app.post("/api/settings")
def api_settings():
    b = json_body()
    values = {key: max(lo, min(hi, int(_num(b[key], key))))
              for key, lo, hi in (("threshold", 5, 255), ("min_area", 1, 500), ("cooldown_ms", 50, 2000)) if key in b}
    if "area_frame_show" in b:
        values["area_frame_show"] = _bool(b["area_frame_show"], "area_frame_show")
    if "area_frame_color" in b:
        c = b["area_frame_color"]
        if not (isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c)):
            raise ApiError(400, "area_frame_color: Farbe als #rrggbb erwartet.")
        values["area_frame_color"] = c.lower()
    if "area_frame_style" in b:
        if b["area_frame_style"] not in FRAME_STYLES:
            raise ApiError(400, "area_frame_style: " + ", ".join(FRAME_STYLES) + " erwartet.")
        values["area_frame_style"] = b["area_frame_style"]
    if "area_frame_alpha" in b:
        values["area_frame_alpha"] = max(0, min(100, int(round(_num(b["area_frame_alpha"], "area_frame_alpha")))))
    if "area_frame_width" in b:
        values["area_frame_width"] = round(max(FRAME_WIDTH[0], min(FRAME_WIDTH[1], _num(b["area_frame_width"], "area_frame_width"))), 1)
    settings.update(values)
    apply_detection()
    if not save_settings():
        return _save_failed()
    return jsonify(ok=True, settings=settings_public())


@app.get("/api/cameras")
def api_cameras():
    return jsonify(camdev.list_devices())


@app.post("/api/camera")
def api_camera():
    b = json_body()
    idx = _int(b.get("index", settings["camera_index"]), "index", 0, 255)
    name = _text(b.get("name"), "name", 200) if "name" in b else None
    uid = _text(b.get("uid"), "uid", 200) if "name" in b else None
    res = None
    if "width" in b or "height" in b:
        if not ("width" in b and "height" in b):
            raise ApiError(400, "width und height müssen gemeinsam angegeben werden.")
        res = (_int(b["width"], "width"), _int(b["height"], "height"))
        if res not in CAMERA_RESOLUTIONS:
            raise ApiError(400, "Auflösung nicht unterstützt (möglich: "
                           + ", ".join(f"{w}×{h}" for w, h in CAMERA_RESOLUTIONS) + ").")
    changed = res is not None and res != (settings["camera_width"], settings["camera_height"])
    if changed:
        with lock:
            busy = bool(session or sim or gm or dr)
        if busy:
            return jsonify(error="Die Auflösung lässt sich nicht während einer laufenden Session oder Serie ändern."), 409
    settings["camera_index"] = idx
    if name is not None:
        settings["camera_name"] = name
        settings["camera_uid"] = uid
    if res is not None:
        settings["camera_width"], settings["camera_height"] = res
    if not save_settings():
        return _save_failed()
    log.info("Kamera gewählt: Index %s %s, Auflösung %dx%d", idx, settings.get("camera_name") or "",
             settings["camera_width"], settings["camera_height"])
    if res is not None:
        cam.set_resolution(*res)
    cam.switch(idx)
    if changed:
        return jsonify(ok=True, note="Auflösung geändert. Bei anderem Seitenverhältnis Ziele und Eckmarken neu markieren.")
    return jsonify(ok=True)


@app.get("/diag")
def diag():
    if not is_local():
        abort(403)
    lines = [f"LaserGun {VERSION} · {platform.platform()} · Python {platform.python_version()} · OpenCV {cv2.__version__}",
             f"Kamera: {json.dumps(cam.status(), ensure_ascii=False)}",
             f"Kameramodus: {json.dumps(cam.mode, ensure_ascii=False) if cam.mode else 'nicht ermittelt (nur Windows/DirectShow)'}",
             f"Geräte: {json.dumps(camdev.list_devices(), ensure_ascii=False)}",
             f"Belichtung: {json.dumps(EXPO, ensure_ascii=False)} · Steuerung {camctl.tool()}",
             "Einstellungen: " + json.dumps({k: settings.get(k) for k in ("camera_index", "camera_name", "uvc_device",
                                            "auto_exposure", "exposure", "gain", "threshold", "min_area",
                                            "cooldown_ms", "camera_width", "camera_height", "detector")}, ensure_ascii=False),
             "", "---- Protokoll (letzte 300 Zeilen) ----"]
    tail = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-300:] if LOG_FILE.exists() else []
    return Response("\n".join(lines + tail), mimetype="text/plain; charset=utf-8")


@app.post("/api/exposure")
def api_exposure():
    b = json_body()
    auto = _bool(b["auto"], "auto") if "auto" in b else settings["auto_exposure"]
    limits = {"exposure": (1, 20000), "gain": (0, 255), "uvc_device": (0, 99)}
    values = {key: _int(b[key], key, *limits[key]) for key in limits if key in b}
    settings["auto_exposure"] = auto
    settings.update(values)
    if not save_settings():
        return _save_failed()
    ok, vok = _expo_apply("manuell")
    return jsonify(ok=bool(ok and vok is not False), msg=EXPO["msg"])


# --- Distanzsimulation -------------------------------------------------------------
def _sim_prepare(b):
    cfg = sim_cfg(b)
    fw, fh = cam.size
    geo = circles.PaperGeometry(_corners(b.get("corners")), fw, fh)
    chk = geo.check(cfg["stage"], cfg["real"], cfg["sim"], cfg["caliber"], cfg["cal_on"])
    geom = geo.geom(cfg["stage"], cfg["real"], cfg["sim"], cfg["caliber"], cfg["cal_on"])
    return cfg, geo, chk, geom


@app.post("/api/sim/preview")
def api_sim_preview():
    try:
        cfg, _, chk, geom = _sim_prepare(json_body())
    except ValueError as e:
        return jsonify(ok=False, error=str(e))
    return jsonify(ok=True, cfg=cfg, check=chk, geom=geom)


@app.post("/api/sim/start")
def api_sim_start():
    global sim, sim_result, _storage_error
    b = json_body()
    try:
        cfg, geo, chk, geom = _sim_prepare(b)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not chk["allowed"]:
        return jsonify(error=f"Kreis nur {chk['circle_px']} px groß (min. {circles.MIN_CIRCLE_PX} px). "
                             "Kamera näher/zoomen oder größere Stufe."), 400
    with lock:
        if session or sim or gm or dr:
            return jsonify(error="Session/Serie läuft bereits."), 409
        settings.update(sim_real=cfg["real"], sim_sim=cfg["sim"], sim_n=cfg["n"], sim_caliber=cfg["caliber"],
                        sim_cal_on=cfg["cal_on"], sim_hand=cfg["hand"], sim_corners=geo.corners)
        sid = storage.sim_create(time.time(), cfg)
        sim = {"id": sid, "cfg": cfg, "geo": geo, "geom": geom, "shots": [], "area": _area_of_points(geo.corners)}
        sim_result = None
        test_hits.clear()
        _storage_error = None
        _mark_epoch()
    save_settings()                          # Kalibrierung merken; ein Speicherfehler (protokolliert) stoppt die Serie nicht
    return jsonify(ok=True, id=sid, check=chk)


@app.post("/api/sim/stop")
def api_sim_stop():
    global sim
    with lock:
        if not sim:
            return jsonify(error="Keine Serie aktiv."), 400
        if sim["shots"]:
            sim_close(False)
        else:
            _stored(storage.sim_delete, sim["id"])
            sim = None
            _mark_epoch()
    return jsonify(ok=True)


@app.post("/api/sim/result/clear")
def api_sim_result_clear():
    global sim_result
    with lock:
        sim_result = None
    return jsonify(ok=True)


@app.get("/api/sim/recommend")
def api_sim_recommend():
    try:
        simd = _distance(_query_num("sim", settings["sim_sim"]), "sim")
    except ValueError as e:
        raise ApiError(400, str(e))
    return jsonify(circles.recommend(storage.sim_list(True), simd))


@app.get("/api/sim/series")
def api_sim_series():
    return jsonify(storage.sim_list())


@app.get("/api/sim/series/<int:sid>")
def api_sim_series_one(sid):
    s = storage.sim_get(sid)
    return jsonify(s) if s else (jsonify(error="nicht gefunden"), 404)


@app.delete("/api/sim/series/<int:sid>")
def api_sim_series_delete(sid):
    with lock:
        running = bool(sim and sim["id"] == sid)
    if running:
        return jsonify(error="Serie läuft noch."), 409
    storage.sim_delete(sid)
    return jsonify(ok=True)


@app.get("/sim/pdf")
def sim_pdf():
    try:
        real = _distance(_query_num("real", settings["sim_real"]), "real")
        simd = _distance(_query_num("sim", settings["sim_sim"]), "sim")
        if simd <= real:
            raise ValueError("sim: Simulierte Distanz muss größer als die reale sein.")
        st = request.args.get("stage", "all")
        stages = list(range(len(circles.STAGES))) if st == "all" else [circles.clamp_stage(_int(st, "stage"))]
    except (ApiError, ValueError) as e:
        return Response(getattr(e, "message", None) or str(e), 400, mimetype="text/plain; charset=utf-8")
    real = int(real) if real == int(real) else real
    simd = int(simd) if simd == int(simd) else simd
    name = f"lasergun_{real}m_sim{simd}m_{'alle' if st == 'all' else 'stufe' + str(stages[0] + 1)}.pdf"
    return Response(circles.pdf(real, simd, stages), mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}"'})


# --- Reaktionstraining (Zufalls-Beep) ---------------------------------------------------
MAX_DRILL_ZONES = 20
MAX_ZONE_POINTS = 100


def _range(v, name, lo, hi):
    x = _num(v, name)
    if not lo <= x <= hi:
        raise ApiError(400, f"{name}: Wert zwischen {lo:g} und {hi:g} erwartet.")
    return x


def _drill_zones(v, fw, fh):
    """Trefferzonen [{cls, points}] prüfen. Zonen mit weniger als 3 Punkten zählen nicht (wie bei Zielen)."""
    if not isinstance(v, list):
        raise ApiError(400, "zones: Liste erwartet.")
    if len(v) > MAX_DRILL_ZONES:
        raise ApiError(400, f"zones: höchstens {MAX_DRILL_ZONES} Zonen.")
    out = []
    for i, z in enumerate(v):
        if not isinstance(z, dict):
            raise ApiError(400, f"zones[{i}]: Objekt erwartet.")
        if z.get("cls") not in drillmod.ZONES:
            raise ApiError(400, f"zones[{i}].cls: A, C oder D erwartet.")
        pts = _pairs(z.get("points", []), f"zones[{i}].points", MAX_ZONE_POINTS)
        if len(pts) < 3:
            continue
        area = abs(float(cv2.contourArea(np.float32([[x * fw, y * fh] for x, y in pts]))))
        if area < MIN_SHAPE_AREA_PX:
            raise ApiError(400, f"zones[{i}]: Die Punkte liegen auf einer Linie oder zu eng beieinander.")
        out.append({"cls": z["cls"], "points": pts})
    return out


@app.post("/api/drill/start")
def api_drill_start():
    global dr, dr_result, _storage_error
    b = json_body()
    fw, fh = cam.size
    zones = _drill_zones(b.get("zones", settings["drill_zones"]), fw, fh)
    if not zones:
        return jsonify(error="Erst Trefferzonen aufziehen (mind. eine Zone, je ≥ 3 Punkte)."), 400
    dmin = _range(b.get("dmin", settings["drill_dmin"]), "dmin", 0.5, 20)
    dmax = _range(b.get("dmax", settings["drill_dmax"]), "dmax", 0.5, 30)
    if dmax < dmin:
        dmin, dmax = dmax, dmin
    pen = dict(drillmod.PEN_DEFAULT, **(settings.get("drill_pen") or {}))
    given = b.get("pen")
    if given is not None:
        if not isinstance(given, dict):
            raise ApiError(400, "pen: Objekt erwartet.")
        for k, v in given.items():
            if k not in pen:
                raise ApiError(400, f"pen.{k}: unbekannte Zone (A, C, D oder miss).")
            pen[k] = _range(v, f"pen.{k}", 0, 30)
    cfg = {"zones": zones, "distance": _range(b.get("distance", settings["drill_distance"]), "distance", 1, 50),
           "n": _int(b.get("n", settings["drill_n"]), "n", 1, 100), "dmin": round(dmin, 2), "dmax": round(dmax, 2),
           "timeout": _range(b.get("timeout", settings["drill_timeout"]), "timeout", 1, 15),
           "pause": _range(b.get("pause", settings["drill_pause"]), "pause", 1, 15),
           "comp_ms": _int(b.get("comp_ms", settings["drill_comp_ms"]), "comp_ms", -500, 500), "pen": pen}
    try:
        bp = beeper()                                    # nicht unter lock: öffnet ggf. das Audiogerät
    except Exception as e:  # noqa: BLE001
        log.exception("Audio nicht verfügbar")
        return jsonify(error=f"Audio nicht verfügbar ({type(e).__name__}) – Reaktionstraining nicht möglich."), 503
    exp_s = 0.0 if settings["auto_exposure"] else int(settings["exposure"]) / 10000
    fps = cam.fps
    cfg.update(audio=bp.mode, audio_latency_ms=round(bp.latency * 1000, 1), audio_uncertainty_ms=round(bp.uncertainty_s * 1000),
               exposure_comp_ms=round(exp_s * 500, 1), frame_ms=round(1000 / fps) if fps else None)
    with lock:
        if session or sim or gm or dr:
            return jsonify(error="Session/Serie läuft bereits."), 409
        settings.update(drill_zones=zones, drill_distance=cfg["distance"], drill_n=cfg["n"], drill_dmin=cfg["dmin"],
                        drill_dmax=cfg["dmax"], drill_timeout=cfg["timeout"], drill_pause=cfg["pause"],
                        drill_comp_ms=cfg["comp_ms"], drill_pen=pen)
        did = storage.drill_create(time.time(), cfg)
        eng = drillmod.Drill(cfg, bp, dr_shot, dr_done, exposure_s=exp_s)
        dr = {"id": did, "cfg": cfg, "engine": eng, "shots": []}
        dr_result = None
        test_hits.clear()
        _storage_error = None
        _mark_epoch()
    save_settings()                          # Zonen und Einstellungen merken; ein Speicherfehler (protokolliert) stoppt das Training nicht
    eng.start()
    log.info("Reaktionstraining gestartet: %s Runden, Startsignal nach %s–%s s, Audio %s", cfg["n"], cfg["dmin"], cfg["dmax"], bp.mode)
    return jsonify(ok=True, id=did, audio=bp.mode)


@app.post("/api/drill/stop")
def api_drill_stop():
    with lock:
        eng = dr["engine"] if dr else None
    if not eng:
        return jsonify(error="Kein Reaktionstraining aktiv."), 400
    eng.stop()
    eng.thread.join(2.0)                     # nicht unter lock: der Ablaufthread braucht ihn zum Abschließen
    return jsonify(ok=True)


@app.post("/api/drill/result/clear")
def api_drill_result_clear():
    global dr_result
    with lock:
        dr_result = None
    return jsonify(ok=True)


@app.post("/api/drill/beep")
def api_drill_beep():
    """Testton (nicht während eines laufenden Trainings)."""
    with lock:
        if dr:
            return jsonify(error="Reaktionstraining läuft."), 409
    try:
        bp = beeper()
    except Exception as e:  # noqa: BLE001
        log.exception("Audio nicht verfügbar")
        return jsonify(error=f"Audio nicht verfügbar ({type(e).__name__})."), 503
    if bp.beep() is None:
        return jsonify(error="Kein Ton ausgegeben – Audioausgabe prüfen."), 503
    return jsonify(ok=True, audio=bp.mode, latency_ms=round(bp.latency * 1000, 1),
                   uncertainty_ms=round(bp.uncertainty_s * 1000))


@app.get("/api/drill/series")
def api_drill_series():
    return jsonify(storage.drill_list())


@app.get("/api/drill/series/<int:did>")
def api_drill_series_one(did):
    d = storage.drill_get(did)
    return jsonify(d) if d else (jsonify(error="nicht gefunden"), 404)


@app.delete("/api/drill/series/<int:did>")
def api_drill_series_delete(did):
    with lock:
        running = bool(dr and dr["id"] == did)
    if running:
        return jsonify(error="Serie läuft noch."), 409
    storage.drill_delete(did)
    return jsonify(ok=True)


# --- Fangschuss -------------------------------------------------------------------
def _gm_prepare(b):
    ex = b.get("ex", settings["game_ex"])
    if not isinstance(ex, str):
        raise ApiError(400, "ex: Text erwartet.")
    wild.get(ex)
    real = _distance(b.get("real", settings["game_real"]), "real")
    sim_req = _distance(b.get("sim", settings["game_sim"]), "sim")
    simd = wild.eff_sim(wild.get(ex), real, sim_req)
    if simd is None:
        raise ValueError("Übung passt bei dieser realen Distanz auf keinen Maßstab.")
    fw, fh = cam.size
    geo = wild.GameGeometry(ex, _corners(b.get("corners")), fw, fh, real, simd)
    cfg = {"ex": ex, "title": geo.ex["title"], "real": real, "sim": simd, "sim_req": sim_req,
           "scale": round(1 / geo.k, 2),
           "n": max(1, min(50, int(_num(b.get("n", settings["game_n"]), "n"))))}
    return cfg, geo, geo.check(), geo.geom()


@app.get("/api/game/options")
def api_game_options():
    try:
        ex = wild.get(request.args.get("ex", settings["game_ex"]))
        real = _distance(_query_num("real", settings["game_real"]), "real")
    except ValueError as e:
        raise ApiError(400, str(e))
    return jsonify([{"sim": s, "eff": wild.eff_sim(ex, real, s)} for s in wild.SIM_DISTS if s >= real])


@app.post("/api/game/style")
def api_game_style():
    settings["game_style"] = wild.style_norm(json_body())
    if not save_settings():
        return _save_failed()
    return jsonify(ok=True, style=settings["game_style"])


@app.post("/api/game/preview")
def api_game_preview():
    try:
        cfg, _, chk, geom = _gm_prepare(json_body())
    except ValueError as e:
        return jsonify(ok=False, error=str(e))
    return jsonify(ok=True, cfg=cfg, check=chk, geom=geom)


@app.post("/api/game/start")
def api_game_start():
    global gm, gm_result, _storage_error
    try:
        cfg, geo, chk, geom = _gm_prepare(json_body())
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not chk["fits"]:
        return jsonify(error="Zonen passen bei diesem Maßstab nicht aufs Blatt – größere simulierte Distanz."), 400
    if not chk["allowed"]:
        return jsonify(error=f"Zone A nur {chk['a_px']} px (min. {wild.MIN_ZONE_PX} px). Kamera näher oder kleinere Sim-Distanz."), 400
    with lock:
        if session or sim or gm or dr:
            return jsonify(error="Session/Serie läuft bereits."), 409
        settings.update(game_ex=cfg["ex"], game_real=cfg["real"], game_sim=cfg["sim_req"], game_n=cfg["n"],
                        game_corners=geo.corners)
        gid = storage.game_create(time.time(), cfg)
        gm = {"id": gid, "cfg": cfg, "geo": geo, "geom": geom, "shots": [], "area": _area_of_points(geo.corners)}
        gm_result = None
        test_hits.clear()
        _storage_error = None
        _mark_epoch()
    save_settings()                          # Kalibrierung merken; ein Speicherfehler (protokolliert) stoppt die Serie nicht
    return jsonify(ok=True, id=gid)


@app.post("/api/game/stop")
def api_game_stop():
    global gm
    with lock:
        if not gm:
            return jsonify(error="Keine Serie aktiv."), 400
        if gm["shots"]:
            gm_close(False)
        else:
            _stored(storage.game_delete, gm["id"])
            gm = None
            _mark_epoch()
    return jsonify(ok=True)


@app.post("/api/game/result/clear")
def api_game_result_clear():
    global gm_result
    with lock:
        gm_result = None
    return jsonify(ok=True)


@app.get("/api/game/series")
def api_game_series():
    return jsonify(storage.game_list())


@app.delete("/api/game/series/<int:gid>")
def api_game_series_delete(gid):
    with lock:
        running = bool(gm and gm["id"] == gid)
    if running:
        return jsonify(error="Serie läuft noch."), 409
    storage.game_delete(gid)
    return jsonify(ok=True)


@app.get("/game/pdf")
def game_pdf():
    try:
        real = _distance(_query_num("real", settings["game_real"]), "real")
        simd = _distance(_query_num("sim", settings["game_sim"]), "sim")
    except (ApiError, ValueError) as e:
        return Response(getattr(e, "message", None) or str(e), 400, mimetype="text/plain; charset=utf-8")
    ex = request.args.get("ex", settings["game_ex"])
    ids = wild.ORDER if ex == "all" else [e for e in wild.ORDER if e.startswith(ex + "_")] or [ex]
    try:
        data = wild.pdf(ids, real, simd, settings.get("game_style"))
    except ValueError as e:
        return Response(str(e), status=400, mimetype="text/plain")
    name = f"lasergun_fangschuss_{ex}_{real:g}m_sim{simd:g}m.pdf"
    return Response(data, mimetype="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


# --- Verlauf -------------------------------------------------------------------
@app.get("/api/sessions")
def api_sessions():
    return jsonify(storage.list_sessions())


@app.get("/api/sessions/<int:sid>")
def api_session(sid):
    s = storage.get_session(sid)
    return jsonify(s) if s else (jsonify(error="nicht gefunden"), 404)


@app.delete("/api/sessions/<int:sid>")
def api_session_delete(sid):
    with lock:
        running = bool(session and session["id"] == sid)
    if running:
        return jsonify(error="Session läuft noch."), 409
    storage.delete_session(sid)
    (SNAP / f"{sid}.jpg").unlink(missing_ok=True)
    return jsonify(ok=True)


@app.get("/snapshot/<int:sid>")
def snapshot(sid):
    p = SNAP / f"{sid}.jpg"
    if not p.exists():
        abort(404)
    return send_file(p, mimetype="image/jpeg")


def main():
    log.info("Start LaserGun %s · %s · Python %s · OpenCV %s", VERSION, platform.platform(),
             platform.python_version(), cv2.__version__)
    log.info("Kameras: %s", camdev.list_devices())
    cam.start()          # Belichtung setzt _on_cam_open nach dem Verbinden
    host = os.environ.get("HOST") or ("0.0.0.0" if settings.get("net_enabled") else "127.0.0.1")
    port = int(os.environ.get("PORT", 5001))   # 5000 ist unter macOS von AirPlay belegt
    BIND.update(host=host, port=port)
    print(f"LaserGun {VERSION} – © 2026 Christian Holz – GPL-3.0-or-later, ohne Gewährleistung (siehe LICENSE)")
    print(f"Läuft: http://127.0.0.1:{port}  (Fenster schließen = beenden)")
    if host != "127.0.0.1":
        for u in lan_urls():
            print(f"  im Netzwerk: {u}")
    app.run(host=host, port=port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
