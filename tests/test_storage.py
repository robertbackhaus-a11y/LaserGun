# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""storage – Schema, Sessions, Serien, Aufräumen nach Abbruch (Referenz 2.0.1, temporäre Datenbank)."""
import shutil
import sqlite3
import unittest

from tests.support import tmp_dir
import storage

RING = {"kind": "ring", "outer": 1, "rings": 10, "points": [[0.4, 0.5], [0.6, 0.5], [0.5, 0.6]], "name": "", "fw": 1280, "fh": 720}
ZONE = {"kind": "zone", "outer": 1, "rings": 10, "points": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]], "name": "", "fw": 1280, "fh": 720}


def hit(ts, target, score, x=0.5, y=0.5, peak=100):
    return {"ts": ts, "x": x, "y": y, "target": target, "score": score, "peak": peak}


class StorageCase(unittest.TestCase):
    def setUp(self):
        self.dir = tmp_dir()
        self._old = storage.DB
        storage.DB = self.dir / "t.db"
        storage.init()

    def tearDown(self):
        storage.DB = self._old
        shutil.rmtree(self.dir, ignore_errors=True)

    def rows(self, sql, *args):
        c = sqlite3.connect(storage.DB)
        try:
            return c.execute(sql, args).fetchall()
        finally:
            c.close()


class Schema(StorageCase):
    def test_tables_and_indexes(self):
        names = {r[0] for r in self.rows("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(names - {"sqlite_sequence"},
                         {"sessions", "hits", "sim_series", "sim_shots", "game_series", "game_shots",
                          "drill_series", "drill_shots"})                # drill_*: Reaktionstraining (2.2.5), additiv
        idx = {r[0] for r in self.rows("SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual(idx, {"hits_session", "sim_shots_series", "game_shots_series", "drill_shots_series"})

    def test_columns_are_unchanged_from_2_0_1(self):
        cols = lambda t: [r[1] for r in self.rows(f"PRAGMA table_info({t})")]  # noqa: E731
        self.assertEqual(cols("sessions"), ["id", "started", "ended", "note", "targets", "frame_w", "frame_h"])
        self.assertEqual(cols("hits"), ["id", "session_id", "ts", "x", "y", "target", "score", "peak"])
        self.assertEqual(cols("sim_shots"), ["id", "series_id", "ts", "nx", "ny", "x_mm", "y_mm", "hit"])
        self.assertEqual(cols("game_shots"), ["id", "series_id", "ts", "nx", "ny", "wx", "wy", "zone", "points"])
        self.assertEqual(len(cols("sim_series")), 20)
        self.assertEqual(len(cols("game_series")), 18)

    def test_init_is_idempotent(self):
        sid = storage.create_session(1.0, "n", [RING], 1280, 720)
        storage.init()
        storage.init()
        self.assertEqual(storage.get_session(sid)["note"], "n")


class FreeSessions(StorageCase):
    def test_lifecycle_and_summary_with_ring(self):
        sid = storage.create_session(100.0, "Notiz", [RING, ZONE], 1280, 720)
        for h in (hit(101, 0, 10), hit(102, 0, 8), hit(103, 1, None), hit(104, None, None)):
            storage.add_hit(sid, h)
        storage.end_session(sid, 160.0)
        s = storage.get_session(sid)
        self.assertEqual((s["note"], s["frame_w"], s["frame_h"], s["ended"]), ("Notiz", 1280, 720, 160.0))
        self.assertEqual([h["score"] for h in s["hits"]], [10, 8, None, None])
        self.assertEqual(s["targets"], [RING, ZONE])
        sm = s["summary"]
        self.assertEqual((sm["shots"], sm["total"], sm["scored"], sm["misses"], sm["n_targets"]), (4, 18, 2, 1, 2))
        self.assertEqual(sm["avg"], 6.0)                     # 18 / (2 gewertet + 1 Fehler)

    def test_summary_without_ring_has_no_average(self):
        sid = storage.create_session(1.0, "", [ZONE], 1280, 720)
        storage.add_hit(sid, hit(2, 0, None))
        sm = storage.get_summary(sid)
        self.assertIsNone(sm["avg"])
        self.assertEqual(sm["shots"], 1)

    def test_empty_session_summary(self):
        sid = storage.create_session(1.0, "", [RING], 1280, 720)
        sm = storage.get_summary(sid)
        self.assertEqual((sm["shots"], sm["total"], sm["avg"]), (0, 0, None))

    def test_unknown_session(self):
        self.assertIsNone(storage.get_session(999))
        self.assertIsNone(storage.get_summary(999))

    def test_list_is_newest_first_and_last_targets(self):
        a = storage.create_session(10.0, "a", [RING], 1280, 720)
        b = storage.create_session(20.0, "b", [ZONE], 1280, 720)
        self.assertEqual([s["id"] for s in storage.list_sessions()], [b, a])
        self.assertEqual(storage.last_targets(), [ZONE])

    def test_last_targets_empty(self):
        self.assertEqual(storage.last_targets(), [])

    def test_delete_hit_and_session(self):
        sid = storage.create_session(1.0, "", [RING], 1280, 720)
        h1 = storage.add_hit(sid, hit(2, 0, 5))
        storage.add_hit(sid, hit(3, 0, 6))
        storage.delete_hit(h1)
        self.assertEqual(len(storage.get_session(sid)["hits"]), 1)
        storage.delete_session(sid)
        self.assertIsNone(storage.get_session(sid))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM hits"), [(0,)])


SIMCFG = {"real": 5.0, "sim": 25.0, "stage": 2, "d_sim": 100, "d_real": 20.0, "r_eff": 10.9, "caliber": 9.0,
          "cal_on": True, "hand": "R", "n": 20}


class SimSeries(StorageCase):
    def test_lifecycle(self):
        sid = storage.sim_create(50.0, SIMCFG)
        for i, hit_ in enumerate((True, True, False)):
            storage.sim_add_shot(sid, {"ts": 51 + i, "x": 0.5, "y": 0.5, "dx": 1.0, "dy": -2.0, "hit": hit_})
        self.assertEqual(storage.sim_list(), [])                      # offene Serie (ended NULL) erscheint nicht
        st = {"n": 3, "hits": 2, "mpi_x": 1.0, "mpi_y": -2.0, "mean_dev": 2.2,
              "tendency": {"dir": "rechts tief", "mm": 2.2}}
        storage.sim_finish(sid, 60.0, st, True)
        rows = storage.sim_list()
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["stage"], r["n_shots"], r["n_hits"], r["complete"], r["hand"], r["cal_on"]), (2, 3, 2, 1, "R", 1))
        self.assertEqual(r["tendency"], {"dir": "rechts tief", "mm": 2.2})
        one = storage.sim_get(sid)
        self.assertEqual([s["hit"] for s in one["shots"]], [1, 1, 0])

    def test_complete_only_filter_and_delete(self):
        a = storage.sim_create(1.0, SIMCFG)
        b = storage.sim_create(2.0, SIMCFG)
        base = {"n": 1, "hits": 1, "mpi_x": 0.0, "mpi_y": 0.0, "mean_dev": 0.0, "tendency": None}
        storage.sim_finish(a, 3.0, base, True)
        storage.sim_finish(b, 4.0, base, False)
        self.assertEqual({r["id"] for r in storage.sim_list()}, {a, b})
        self.assertEqual({r["id"] for r in storage.sim_list(True)}, {a})
        storage.sim_add_shot(a, {"ts": 3, "x": 0, "y": 0, "dx": 0, "dy": 0, "hit": True})
        storage.sim_delete(a)
        self.assertIsNone(storage.sim_get(a))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sim_shots"), [(0,)])

    def test_delete_shot(self):
        sid = storage.sim_create(1.0, SIMCFG)
        s1 = storage.sim_add_shot(sid, {"ts": 2, "x": 0, "y": 0, "dx": 0, "dy": 0, "hit": True})
        storage.sim_add_shot(sid, {"ts": 3, "x": 0, "y": 0, "dx": 0, "dy": 0, "hit": True})
        storage.sim_delete_shot(s1)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sim_shots"), [(1,)])


GAMECFG = {"ex": "sau_front", "real": 3.0, "sim": 10.0, "n": 10}


class GameSeries(StorageCase):
    def test_lifecycle(self):
        gid = storage.game_create(5.0, GAMECFG)
        for i, (z, p) in enumerate((("A", 5), ("B", 3), (None, 0), ("C", 0))):
            storage.game_add_shot(gid, {"ts": 6 + i, "x": 0.5, "y": 0.5, "wx": 1.0, "wy": 2.0, "zone": z, "points": p})
        st = {"n": 4, "points": 8, "count": {"A": 1, "B": 1, "C": 1, "miss": 1}, "mpi_x": 0.5, "mpi_y": 0.5,
              "mean_dev": 1.2, "dir": "rechts hoch"}
        storage.game_finish(gid, 20.0, st, True)
        r = storage.game_list()[0]
        self.assertEqual((r["exercise"], r["n_shots"], r["n_a"], r["n_b"], r["n_c"], r["n_miss"], r["points"], r["complete"]),
                         ("sau_front", 4, 1, 1, 1, 1, 8, 1))
        self.assertEqual(r["dir"], "rechts hoch")

    def test_filters_and_delete(self):
        a = storage.game_create(1.0, GAMECFG)
        b = storage.game_create(2.0, GAMECFG)
        st = {"n": 0, "points": 0, "count": {"A": 0, "B": 0, "C": 0, "miss": 0}, "mpi_x": None, "mpi_y": None,
              "mean_dev": None, "dir": None}
        storage.game_finish(a, 3.0, st, True)
        storage.game_finish(b, 4.0, st, False)
        self.assertEqual({r["id"] for r in storage.game_list(True)}, {a})
        storage.game_add_shot(a, {"ts": 3, "x": 0, "y": 0, "wx": 0, "wy": 0, "zone": "A", "points": 5})
        storage.game_delete(a)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM game_shots"), [(0,)])
        self.assertEqual({r["id"] for r in storage.game_list()}, {b})


class AbortRecovery(StorageCase):
    """Nach einem Abbruch (kein end/finish) schließt init() offene Einheiten."""

    def test_open_session_is_closed_at_last_hit(self):
        sid = storage.create_session(100.0, "", [RING], 1280, 720)
        storage.add_hit(sid, hit(105.0, 0, 7))
        storage.add_hit(sid, hit(130.0, 0, 8))
        storage.init()
        self.assertEqual(storage.get_session(sid)["ended"], 130.0)

    def test_open_session_without_hits_ends_at_start(self):
        sid = storage.create_session(100.0, "", [RING], 1280, 720)
        storage.init()
        self.assertEqual(storage.get_session(sid)["ended"], 100.0)

    def test_closed_session_is_not_touched(self):
        sid = storage.create_session(100.0, "", [RING], 1280, 720)
        storage.add_hit(sid, hit(150.0, 0, 7))
        storage.end_session(sid, 200.0)
        storage.init()
        self.assertEqual(storage.get_session(sid)["ended"], 200.0)

    def test_open_sim_series_is_recalculated_but_not_complete(self):
        sid = storage.sim_create(100.0, SIMCFG)
        for ts, h in ((101.0, True), (102.0, True), (103.0, False)):
            storage.sim_add_shot(sid, {"ts": ts, "x": 0, "y": 0, "dx": 0, "dy": 0, "hit": h})
        storage.init()
        r = storage.sim_list()[0]
        self.assertEqual((r["ended"], r["complete"], r["n_shots"], r["n_hits"]), (103.0, 0, 3, 2))
        # 2.0.1-Verhalten: Kennzahlen werden bei der Wiederherstellung nicht berechnet
        self.assertIsNone(r["mpi_x"])
        self.assertIsNone(r["mean_dev"])
        self.assertIsNone(r["tendency"])

    def test_open_game_series_counts_zones(self):
        gid = storage.game_create(100.0, GAMECFG)
        for i, (z, p) in enumerate((("A", 5), ("A", 5), ("B", 3), ("C", 0), (None, 0))):
            storage.game_add_shot(gid, {"ts": 101.0 + i, "x": 0, "y": 0, "wx": 0, "wy": 0, "zone": z, "points": p})
        storage.init()
        r = storage.game_list()[0]
        self.assertEqual((r["ended"], r["complete"], r["n_shots"], r["n_a"], r["n_b"], r["n_c"], r["n_miss"], r["points"]),
                         (105.0, 0, 5, 2, 1, 1, 1, 13))
        self.assertIsNone(r["dir"])

    def test_failed_transaction_leaves_no_row(self):
        with self.assertRaises(RuntimeError):
            with storage.db() as c:
                c.execute("INSERT INTO sessions(started, note, targets) VALUES(1.0, 'x', '[]')")
                raise RuntimeError("Abbruch mitten in der Transaktion")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sessions"), [(0,)])

    def test_data_survives_reopen(self):
        sid = storage.create_session(1.0, "bleibt", [RING], 1280, 720)
        storage.add_hit(sid, hit(2, 0, 9))
        self.assertEqual(self.rows("SELECT note FROM sessions WHERE id=?", sid), [("bleibt",)])
        self.assertEqual(self.rows("SELECT score FROM hits WHERE session_id=?", sid), [(9,)])


if __name__ == "__main__":
    unittest.main()
