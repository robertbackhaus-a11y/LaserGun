# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""SQLite-Ablage für Sessions und Treffer (data/lasergun.db)."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB = Path(__file__).resolve().parent / "data" / "lasergun.db"


@contextmanager
def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS sessions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started REAL NOT NULL, ended REAL, note TEXT,
            targets TEXT, frame_w INTEGER, frame_h INTEGER);
        CREATE TABLE IF NOT EXISTS hits(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL, ts REAL,
            x REAL, y REAL, target INTEGER, score INTEGER, peak INTEGER);
        CREATE INDEX IF NOT EXISTS hits_session ON hits(session_id);
        CREATE TABLE IF NOT EXISTS sim_series(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started REAL NOT NULL, ended REAL,
            real_m REAL, sim_m REAL, stage INTEGER, d_sim REAL, d_real REAL, r_eff REAL,
            caliber REAL, cal_on INTEGER, hand TEXT, n_planned INTEGER,
            n_shots INTEGER DEFAULT 0, n_hits INTEGER DEFAULT 0,
            mpi_x REAL, mpi_y REAL, mean_dev REAL, tendency TEXT, complete INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS sim_shots(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            series_id INTEGER NOT NULL, ts REAL, nx REAL, ny REAL,
            x_mm REAL, y_mm REAL, hit INTEGER);
        CREATE INDEX IF NOT EXISTS sim_shots_series ON sim_shots(series_id);
        CREATE TABLE IF NOT EXISTS game_series(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started REAL NOT NULL, ended REAL, exercise TEXT, real_m REAL, sim_m REAL, n_planned INTEGER,
            n_shots INTEGER DEFAULT 0, n_a INTEGER DEFAULT 0, n_b INTEGER DEFAULT 0, n_c INTEGER DEFAULT 0,
            n_miss INTEGER DEFAULT 0, points INTEGER DEFAULT 0,
            mpi_x REAL, mpi_y REAL, mean_dev REAL, dir TEXT, complete INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS game_shots(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            series_id INTEGER NOT NULL, ts REAL, nx REAL, ny REAL,
            wx REAL, wy REAL, zone TEXT, points INTEGER);
        CREATE INDEX IF NOT EXISTS game_shots_series ON game_shots(series_id);
        CREATE TABLE IF NOT EXISTS drill_series(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started REAL NOT NULL, ended REAL, distance REAL, n_planned INTEGER, cfg TEXT,
            n_shots INTEGER DEFAULT 0, n_a INTEGER DEFAULT 0, n_c INTEGER DEFAULT 0, n_d INTEGER DEFAULT 0,
            n_miss INTEGER DEFAULT 0, n_early INTEGER DEFAULT 0, mean_rt REAL, median_rt REAL, best_rt REAL,
            sd_rt REAL, mean_total REAL, sum_total REAL, complete INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS drill_shots(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            series_id INTEGER NOT NULL, idx INTEGER, ts REAL, delay REAL, rt REAL, zone TEXT,
            penalty REAL, total REAL, nx REAL, ny REAL, early INTEGER);
        CREATE INDEX IF NOT EXISTS drill_shots_series ON drill_shots(series_id);
        """)
        # Nach Absturz offene Sessions schließen
        c.execute("""UPDATE sessions SET ended = COALESCE(
                        (SELECT MAX(ts) FROM hits WHERE session_id = sessions.id), started)
                     WHERE ended IS NULL""")
        c.execute("""UPDATE sim_series SET complete=0, ended=COALESCE(
                        (SELECT MAX(ts) FROM sim_shots WHERE series_id = sim_series.id), started),
                        n_shots=(SELECT COUNT(*) FROM sim_shots WHERE series_id = sim_series.id),
                        n_hits=(SELECT COALESCE(SUM(hit),0) FROM sim_shots WHERE series_id = sim_series.id)
                     WHERE ended IS NULL""")
        c.execute("""UPDATE game_series SET complete=0, ended=COALESCE(
                        (SELECT MAX(ts) FROM game_shots WHERE series_id = game_series.id), started),
                        n_shots=(SELECT COUNT(*) FROM game_shots WHERE series_id = game_series.id),
                        n_a=(SELECT COUNT(*) FROM game_shots WHERE series_id = game_series.id AND zone='A'),
                        n_b=(SELECT COUNT(*) FROM game_shots WHERE series_id = game_series.id AND zone='B'),
                        n_c=(SELECT COUNT(*) FROM game_shots WHERE series_id = game_series.id AND zone='C'),
                        n_miss=(SELECT COUNT(*) FROM game_shots WHERE series_id = game_series.id AND zone IS NULL),
                        points=(SELECT COALESCE(SUM(points),0) FROM game_shots WHERE series_id = game_series.id)
                     WHERE ended IS NULL""")
        # Reaktionstraining: nach einem Absturz offene Serien abschließen (ohne Schüsse: entfernen)
        c.execute("""DELETE FROM drill_series WHERE ended IS NULL
                     AND NOT EXISTS (SELECT 1 FROM drill_shots WHERE series_id = drill_series.id)""")
        c.execute("""UPDATE drill_series SET complete=0, ended=COALESCE(
                        (SELECT MAX(ts) FROM drill_shots WHERE series_id = drill_series.id), started),
                        n_shots=(SELECT COUNT(*) FROM drill_shots WHERE series_id = drill_series.id AND early=0),
                        n_early=(SELECT COUNT(*) FROM drill_shots WHERE series_id = drill_series.id AND early=1)
                     WHERE ended IS NULL""")


def create_session(started, note, targets, fw, fh):
    with db() as c:
        cur = c.execute("INSERT INTO sessions(started, note, targets, frame_w, frame_h) VALUES(?,?,?,?,?)",
                        (started, note, json.dumps(targets), fw, fh))
        return cur.lastrowid


def end_session(sid, ended):
    with db() as c:
        c.execute("UPDATE sessions SET ended=? WHERE id=?", (ended, sid))


def add_hit(sid, h):
    with db() as c:
        cur = c.execute("INSERT INTO hits(session_id, ts, x, y, target, score, peak) VALUES(?,?,?,?,?,?,?)",
                        (sid, h["ts"], h["x"], h["y"], h["target"], h["score"], h["peak"]))
        return cur.lastrowid


def delete_hit(hid):
    with db() as c:
        c.execute("DELETE FROM hits WHERE id=?", (hid,))


def delete_session(sid):
    with db() as c:
        c.execute("DELETE FROM hits WHERE session_id=?", (sid,))
        c.execute("DELETE FROM sessions WHERE id=?", (sid,))


_SUMMARY = """
SELECT s.id, s.started, s.ended, s.note, s.targets,
       COUNT(h.id) AS shots,
       COALESCE(SUM(h.score), 0) AS total,
       SUM(CASE WHEN h.score IS NOT NULL THEN 1 ELSE 0 END) AS scored,
       SUM(CASE WHEN h.id IS NOT NULL AND h.target IS NULL THEN 1 ELSE 0 END) AS misses
FROM sessions s LEFT JOIN hits h ON h.session_id = s.id
"""


def _row(r):
    d = dict(r)
    targets = json.loads(d.pop("targets") or "[]")
    has_ring = any(t.get("kind") == "ring" for t in targets)
    denom = (d["scored"] or 0) + ((d["misses"] or 0) if has_ring else 0)
    d["avg"] = round(d["total"] / denom, 2) if has_ring and denom else None
    d["n_targets"] = len(targets)
    return d


def list_sessions():
    with db() as c:
        return [_row(r) for r in c.execute(_SUMMARY + " GROUP BY s.id ORDER BY s.started DESC")]


def get_summary(sid):
    with db() as c:
        r = c.execute(_SUMMARY + " WHERE s.id=? GROUP BY s.id", (sid,)).fetchone()
        return _row(r) if r else None


def get_session(sid):
    with db() as c:
        s = c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if not s:
            return None
        d = dict(s)
        d["targets"] = json.loads(d["targets"] or "[]")
        d["hits"] = [dict(h) for h in c.execute(
            "SELECT id, ts, x, y, target, score, peak FROM hits WHERE session_id=? ORDER BY ts", (sid,))]
    d["summary"] = get_summary(sid)
    return d


def last_targets():
    with db() as c:
        r = c.execute("SELECT targets FROM sessions ORDER BY started DESC LIMIT 1").fetchone()
        return json.loads(r["targets"]) if r and r["targets"] else []


# --- Distanzsimulation ----------------------------------------------------------
def sim_create(started, c):
    with db() as con:
        cur = con.execute("""INSERT INTO sim_series(started, real_m, sim_m, stage, d_sim, d_real, r_eff,
                             caliber, cal_on, hand, n_planned) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                          (started, c["real"], c["sim"], c["stage"], c["d_sim"], c["d_real"], c["r_eff"],
                           c["caliber"], int(c["cal_on"]), c["hand"], c["n"]))
        return cur.lastrowid


def sim_add_shot(series_id, s):
    with db() as con:
        cur = con.execute("INSERT INTO sim_shots(series_id, ts, nx, ny, x_mm, y_mm, hit) VALUES(?,?,?,?,?,?,?)",
                          (series_id, s["ts"], s["x"], s["y"], s["dx"], s["dy"], int(s["hit"])))
        return cur.lastrowid


def sim_delete_shot(shot_id):
    with db() as con:
        con.execute("DELETE FROM sim_shots WHERE id=?", (shot_id,))


def sim_finish(series_id, ended, st, complete):
    with db() as con:
        con.execute("""UPDATE sim_series SET ended=?, n_shots=?, n_hits=?, mpi_x=?, mpi_y=?, mean_dev=?,
                       tendency=?, complete=? WHERE id=?""",
                    (ended, st["n"], st["hits"], st["mpi_x"], st["mpi_y"], st["mean_dev"],
                     json.dumps(st["tendency"]), int(complete), series_id))


def sim_list(complete_only=False):
    q = "SELECT * FROM sim_series WHERE ended IS NOT NULL"
    if complete_only:
        q += " AND complete=1"
    with db() as con:
        rows = [dict(r) for r in con.execute(q + " ORDER BY started DESC")]
    for r in rows:
        r["tendency"] = json.loads(r["tendency"]) if r["tendency"] else None
    return rows


def sim_get(series_id):
    with db() as con:
        r = con.execute("SELECT * FROM sim_series WHERE id=?", (series_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["tendency"] = json.loads(d["tendency"]) if d["tendency"] else None
        d["shots"] = [dict(x) for x in con.execute(
            "SELECT id, ts, nx, ny, x_mm, y_mm, hit FROM sim_shots WHERE series_id=? ORDER BY ts", (series_id,))]
    return d


def sim_delete(series_id):
    with db() as con:
        con.execute("DELETE FROM sim_shots WHERE series_id=?", (series_id,))
        con.execute("DELETE FROM sim_series WHERE id=?", (series_id,))


# --- Fangschuss / Wild ----------------------------------------------------------
def game_create(started, c):
    with db() as con:
        return con.execute("INSERT INTO game_series(started, exercise, real_m, sim_m, n_planned) VALUES(?,?,?,?,?)",
                           (started, c["ex"], c["real"], c["sim"], c["n"])).lastrowid


def game_add_shot(series_id, s):
    with db() as con:
        return con.execute("""INSERT INTO game_shots(series_id, ts, nx, ny, wx, wy, zone, points)
                              VALUES(?,?,?,?,?,?,?,?)""",
                           (series_id, s["ts"], s["x"], s["y"], s["wx"], s["wy"], s["zone"], s["points"])).lastrowid


def game_delete_shot(shot_id):
    with db() as con:
        con.execute("DELETE FROM game_shots WHERE id=?", (shot_id,))


def game_finish(series_id, ended, st, complete):
    c = st["count"]
    with db() as con:
        con.execute("""UPDATE game_series SET ended=?, n_shots=?, n_a=?, n_b=?, n_c=?, n_miss=?, points=?,
                       mpi_x=?, mpi_y=?, mean_dev=?, dir=?, complete=? WHERE id=?""",
                    (ended, st["n"], c["A"], c["B"], c["C"], c["miss"], st["points"], st["mpi_x"], st["mpi_y"],
                     st["mean_dev"], st["dir"], int(complete), series_id))


def game_list(complete_only=False):
    q = "SELECT * FROM game_series WHERE ended IS NOT NULL" + (" AND complete=1" if complete_only else "")
    with db() as con:
        return [dict(r) for r in con.execute(q + " ORDER BY started DESC")]


def game_delete(series_id):
    with db() as con:
        con.execute("DELETE FROM game_shots WHERE series_id=?", (series_id,))
        con.execute("DELETE FROM game_series WHERE id=?", (series_id,))


# --- Reaktionstraining -----------------------------------------------------------
def drill_create(started, cfg):
    with db() as con:
        return con.execute("INSERT INTO drill_series(started, distance, n_planned, cfg) VALUES(?,?,?,?)",
                           (started, cfg["distance"], cfg["n"], json.dumps(cfg))).lastrowid


def drill_add_shot(series_id, s):
    with db() as con:
        return con.execute("""INSERT INTO drill_shots(series_id, idx, ts, delay, rt, zone, penalty, total, nx, ny, early)
                              VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                           (series_id, s["idx"], s["ts"], s["delay"], s["rt"], s["zone"], s["penalty"], s["total"],
                            s["x"], s["y"], int(bool(s.get("early"))))).lastrowid


def drill_finish(series_id, ended, st, complete):
    c = st["count"]
    with db() as con:
        con.execute("""UPDATE drill_series SET ended=?, n_shots=?, n_a=?, n_c=?, n_d=?, n_miss=?, n_early=?,
                       mean_rt=?, median_rt=?, best_rt=?, sd_rt=?, mean_total=?, sum_total=?, complete=? WHERE id=?""",
                    (ended, st["n"], c["A"], c["C"], c["D"], c["miss"], st["early"], st["mean_rt"], st["median_rt"],
                     st["best_rt"], st["sd_rt"], st["mean_total"], st["sum_total"], int(complete), series_id))


def drill_list(complete_only=False):
    q = "SELECT * FROM drill_series WHERE ended IS NOT NULL" + (" AND complete=1" if complete_only else "")
    with db() as con:
        rows = [dict(r) for r in con.execute(q + " ORDER BY started DESC")]
    for r in rows:
        r.pop("cfg", None)
    return rows


def drill_get(series_id):
    with db() as con:
        r = con.execute("SELECT * FROM drill_series WHERE id=?", (series_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["cfg"] = json.loads(d["cfg"] or "{}")
        d["shots"] = [dict(x) for x in con.execute("SELECT * FROM drill_shots WHERE series_id=? ORDER BY id", (series_id,))]
    return d


def drill_delete(series_id):
    with db() as con:
        con.execute("DELETE FROM drill_shots WHERE series_id=?", (series_id,))
        con.execute("DELETE FROM drill_series WHERE id=?", (series_id,))


# --- Wiederherstellung nicht gespeicherter Einheiten (siehe recovery.py) ---------------------------------------------
# Art → (Einheitentabelle, Schusstabelle, Fremdschlüssel, Zeit-, X-, Y-Spalte)
_KINDS = {"session": ("sessions", "hits", "session_id", "ts", "x", "y"),
          "sim": ("sim_series", "sim_shots", "series_id", "ts", "nx", "ny"),
          "game": ("game_series", "game_shots", "series_id", "ts", "nx", "ny"),
          "drill": ("drill_series", "drill_shots", "series_id", "ts", "nx", "ny"),
          "dsb": ("dsb_series", "dsb_shots", "series_id", "ts", "nx", "ny")}


def unit_exists(kind, uid, started):
    """Gibt es diese Einheit (gleiche Nummer und gleicher Startzeitpunkt)? Eine Nummer allein genügt nicht: Nach einer neuen Datenbank
    kann sie zu einer anderen Einheit gehören."""
    table = _KINDS[kind][0]
    with db() as con:
        return con.execute(f"SELECT 1 FROM {table} WHERE id=? AND started=?", (uid, started)).fetchone() is not None


def shot_keys(kind, uid):
    """Gespeicherte Schüsse einer Einheit als {(Zeit, x, y): Zeilennummer} – zum Vermeiden doppelter Schüsse beim erneuten Speichern."""
    _, table, fk, ts, x, y = _KINDS[kind]
    with db() as con:
        return {(round(r[1], 6), None if r[2] is None else round(r[2], 5), None if r[3] is None else round(r[3], 5)): r[0]
                for r in con.execute(f"SELECT id, {ts}, {x}, {y} FROM {table} WHERE {fk}=?", (uid,))}


def shot_key(s):
    """Dasselbe für einen Schuss im Speicher."""
    return (round(s["ts"], 6), None if s.get("x") is None else round(s["x"], 5), None if s.get("y") is None else round(s["y"], 5))
