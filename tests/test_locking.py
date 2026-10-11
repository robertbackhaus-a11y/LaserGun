# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""ARCH-01 – Lock-Hygiene: langsame Arbeit läuft nicht unter dem globalen Zustands-Lock.

Die Tests blockieren absichtlich einzelne Schritte (Netzabfrage, JPEG-Schreiben) und prüfen, dass Treffer
(app.on_hit, aufgerufen vom Kamera-Thread) währenddessen verarbeitet werden können.
"""
import threading
import time
import unittest
from unittest import mock

import cv2
import numpy as np

import app
import camctl
import storage
from tests.apicase import ApiCase
from tests.support import circle_points, px_of_mm, scale_corners


def ring():
    return {"kind": "ring", "points": circle_points(640, 360, 100, 100, 0, 8, 1280, 720), "outer": 1}


def run_in_thread(fn, *a, **kw):
    box = {}

    def target():
        try:
            box["result"] = fn(*a, **kw)
        except BaseException as e:  # noqa: BLE001
            box["error"] = e
    t = threading.Thread(target=target, daemon=True)
    t.start()
    return t, box


class LockHygiene(ApiCase):
    def setUp(self):
        super().setUp()
        app._LAN_CACHE.update(t=0.0, port=None, urls=[])

    def test_hit_is_processed_while_network_lookup_blocks(self):
        entered, release = threading.Event(), threading.Event()

        def slow_lan_urls():
            entered.set()
            release.wait(5)
            return ["http://192.168.1.2:5001"]
        self.addCleanup(release.set)
        app.BIND["host"] = "0.0.0.0"                                     # damit net_public() die Adressen abfragt
        with mock.patch.object(app, "lan_urls", slow_lan_urls):
            poller, box = run_in_thread(lambda: app.app.test_client().get("/api/state"))
            self.assertTrue(entered.wait(2), "Netzabfrage wurde nicht erreicht")
            hit, _ = run_in_thread(app.on_hit, 0.5, 0.5, 90)
            hit.join(2)
            self.assertFalse(hit.is_alive(), "on_hit blockiert, solange /api/state die Netzadressen ermittelt")
            self.assertEqual(len(app.test_hits), 1)
            release.set()
            poller.join(3)
        self.assertEqual(box["result"].status_code, 200)

    def test_state_is_consistent_snapshot_even_if_a_hit_arrives_during_serialisation(self):
        self.jpost("/api/session/start", {"targets": [self.jpost("/api/fit", ring())[1]]})
        app.on_hit(0.5, 0.5, 100)
        entered, release = threading.Event(), threading.Event()
        real_pub = app.pub

        def slow_pub(h):
            entered.set()
            release.wait(5)
            return real_pub(h)
        self.addCleanup(release.set)
        with mock.patch.object(app, "pub", slow_pub):
            poller, box = run_in_thread(lambda: app.app.test_client().get("/api/state"))
            self.assertTrue(entered.wait(2))
            hit, _ = run_in_thread(app.on_hit, 0.5, 0.5, 100)           # während der Serialisierung
            hit.join(2)
            self.assertFalse(hit.is_alive())
            release.set()
            poller.join(3)
        state = box["result"].get_json()
        self.assertEqual(len(state["hits"]), 1)                          # Momentaufnahme: der spätere Treffer fehlt noch
        self.assertEqual(len(self.state()["hits"]), 2)

    def test_snapshot_file_is_written_outside_the_lock_for_the_new_session(self):
        app.cam._frame = np.zeros((72, 128, 3), np.uint8)
        entered, release = threading.Event(), threading.Event()
        real_imwrite = cv2.imwrite

        def slow_imwrite(path, img, *a):
            entered.set()
            release.wait(5)
            return real_imwrite(path, img, *a)
        self.addCleanup(release.set)
        target = self.jpost("/api/fit", ring())[1]
        with mock.patch.object(cv2, "imwrite", slow_imwrite):
            starter, box = run_in_thread(lambda: app.app.test_client().post("/api/session/start", json={"targets": [target]}))
            self.assertTrue(entered.wait(3), "Schnappschuss wurde nicht geschrieben")
            hit, _ = run_in_thread(app.on_hit, 640 / 1280, 360 / 720, 100)
            hit.join(2)
            self.assertFalse(hit.is_alive(), "on_hit blockiert während der Schnappschuss geschrieben wird")
            release.set()
            starter.join(3)
        sid = box["result"].get_json()["id"]
        got = storage.get_session(sid)["hits"]
        self.assertEqual((len(got), got[0]["score"]), (1, 10))           # Treffer gehört zur neuen Einheit
        with storage.db() as c:
            self.assertEqual(c.execute("SELECT session_id FROM hits").fetchall()[0][0], sid)
        self.assertTrue((app.SNAP / f"{sid}.jpg").exists())

    def test_snapshot_error_does_not_fail_the_start(self):
        app.cam._frame = np.zeros((72, 128, 3), np.uint8)
        target = self.jpost("/api/fit", ring())[1]
        with mock.patch.object(cv2, "imwrite", side_effect=OSError("Datenträger voll")), \
                self.assertLogs("lasergun.app", "ERROR") as logs:
            code, body = self.jpost("/api/session/start", {"targets": [target]})
        self.assertEqual(code, 200)
        self.assertIn("Schnappschuss der Session", "\n".join(logs.output))
        self.assertIsNotNone(self.state()["session"])

    def test_snapshot_false_result_is_logged(self):
        app.cam._frame = np.zeros((72, 128, 3), np.uint8)
        target = self.jpost("/api/fit", ring())[1]
        with mock.patch.object(cv2, "imwrite", return_value=False), self.assertLogs("lasergun.app", "ERROR"):
            self.assertEqual(self.jpost("/api/session/start", {"targets": [target]})[0], 200)

    def test_camctl_tool_is_queried_once_per_state_request(self):
        with mock.patch.object(camctl, "tool", return_value=(True, "X", "")) as tool:
            self.state()
        self.assertEqual(tool.call_count, 1)

    def test_running_series_cannot_be_deleted(self):
        body = {"corners": scale_corners(), "real": 5, "sim": 25, "stage": 0, "n": 5}
        sid = self.jpost("/api/sim/start", body)[1]["id"]
        self.assertEqual(self.c.delete(f"/api/sim/series/{sid}").status_code, 409)
        self.jpost("/api/sim/stop")
        gbody = {"corners": scale_corners(), "ex": "sau_front", "real": 3, "sim": 10, "n": 2}
        gid = self.jpost("/api/game/start", gbody)[1]["id"]
        self.assertEqual(self.c.delete(f"/api/game/series/{gid}").status_code, 409)


class LanUrlCache(ApiCase):
    def setUp(self):
        super().setUp()
        app._LAN_CACHE.update(t=0.0, port=None, urls=[])

    def test_cached_within_ttl_and_refreshed_after(self):
        with mock.patch.object(app, "_lan_urls", return_value=["http://a:5001"]) as raw:
            for _ in range(5):
                self.assertEqual(app.lan_urls(), ["http://a:5001"])
            self.assertEqual(raw.call_count, 1)
            with mock.patch.object(app, "LAN_CACHE_S", 0.0):
                app.lan_urls()
            self.assertEqual(raw.call_count, 2)

    def test_port_change_invalidates_the_cache(self):
        with mock.patch.object(app, "_lan_urls", side_effect=[["http://a:5001"], ["http://a:6000"]]) as raw:
            self.assertEqual(app.lan_urls(), ["http://a:5001"])
            app.BIND["port"] = 6000
            self.assertEqual(app.lan_urls(), ["http://a:6000"])
        self.assertEqual(raw.call_count, 2)

    def test_returned_list_is_a_copy(self):
        with mock.patch.object(app, "_lan_urls", return_value=["http://a:5001"]):
            app.lan_urls().append("manipuliert")
            self.assertEqual(app.lan_urls(), ["http://a:5001"])

    def test_real_lookup_uses_current_port(self):
        app.BIND["port"] = 5555
        urls = app.lan_urls()
        self.assertTrue(urls and all(u.endswith(":5555") for u in urls))


class ConcurrentAccess(ApiCase):
    def test_pollers_and_hits_in_parallel(self):
        target = self.jpost("/api/fit", ring())[1]
        self.jpost("/api/session/start", {"targets": [target]})
        errors, seen = [], []
        stop = threading.Event()

        def poller():
            c = app.app.test_client()
            last = 0
            try:
                while not stop.is_set():
                    r = c.get("/api/state")
                    if r.status_code != 200:
                        errors.append(("status", r.status_code))
                        return
                    ids = [h["id"] for h in r.get_json()["hits"]]
                    if ids != sorted(ids) or len(set(ids)) != len(ids) or len(ids) < last:
                        errors.append(("inconsistent", ids[-5:], last))
                        return
                    last = len(ids)
                seen.append(last)
            except Exception as e:  # noqa: BLE001
                errors.append(("exception", repr(e)))

        pollers = [threading.Thread(target=poller, daemon=True) for _ in range(4)]
        for t in pollers:
            t.start()

        def shooter():
            for i in range(120):
                app.on_hit((640 + (i % 50)) / 1280, 360 / 720, 100)
        shooters = [threading.Thread(target=shooter, daemon=True) for _ in range(2)]
        for t in shooters:
            t.start()
        for t in shooters:
            t.join(30)
        time.sleep(0.05)
        stop.set()
        for t in pollers:
            t.join(10)
        self.assertEqual(errors, [])
        hits = self.state()["hits"]
        self.assertEqual(len(hits), 240)
        self.assertEqual(len({h["id"] for h in hits}), 240)
        sid = self.state()["session"]["id"]
        self.assertEqual(len(storage.get_session(sid)["hits"]), 240)         # alle Treffer wurden gespeichert
        self.assertTrue(all(n <= 240 for n in seen))

    def test_stop_while_hits_arrive_keeps_database_and_state_consistent(self):
        target = self.jpost("/api/fit", ring())[1]
        sid = self.jpost("/api/session/start", {"targets": [target]})[1]["id"]

        def shooter():
            for _ in range(200):
                app.on_hit(0.5, 0.5, 100)
        t = threading.Thread(target=shooter, daemon=True)
        t.start()
        time.sleep(0.02)
        code, body = self.jpost("/api/session/stop")
        t.join(30)
        self.assertEqual(code, 200)
        stored = len(storage.get_session(sid)["hits"])
        self.assertEqual(body["summary"]["shots"], stored)                   # Zusammenfassung = gespeicherter Stand beim Stoppen
        self.assertIsNone(self.state()["session"])
        self.assertEqual(self.state()["hits"], [])                           # danach nur noch Testtreffer
        self.assertTrue(len(self.state()["test_hits"]) <= 25)


if __name__ == "__main__":
    unittest.main()
