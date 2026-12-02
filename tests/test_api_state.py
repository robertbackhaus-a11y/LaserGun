# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""API-Zustandsübergänge der drei Trainingsprogramme (Referenz 2.0.1) – ohne Kamera, ohne Netzfreigabe."""
import json
import time
import unittest
from unittest import mock

import numpy as np

import app
import storage
from tests.apicase import REMOTE, ApiCase
from tests.support import circle_points, px_of_mm, scale_corners

CENTER = px_of_mm(105.0, 148.5)                      # Kreismitte bei scale_corners()
STATE_KEYS = {"session", "hits", "test_hits", "sim", "sim_result", "game", "game_result", "game_style", "camera",
              "settings", "uvc", "access", "net", "camctl", "expo", "drill", "drill_result", "storage",
              "dsb", "dsb_result"}   # drill*: Reaktionstraining (2.2.5); storage: Speicherwarnung (2.3.0); dsb*: Wettkampf DSB 2.53


def ring_target(r_px=100):
    pts = circle_points(640, 360, r_px, r_px, 0, 8, 1280, 720)
    return {"kind": "ring", "points": pts, "outer": 1}


class IdleState(ApiCase):
    def test_structure(self):
        s = self.state()
        self.assertEqual(set(s), STATE_KEYS)
        self.assertIsNone(s["session"])
        self.assertEqual((s["hits"], s["test_hits"]), ([], []))
        self.assertEqual((s["sim"], s["sim_result"], s["game"], s["game_result"]), (None, None, None, None))
        self.assertEqual((s["drill"], s["drill_result"], s["storage"]), (None, None, None))
        self.assertEqual(s["access"], {"role": "local", "has_pw": False})
        self.assertEqual(s["camera"], {"ok": False, "error": "", "fps": 0.0, "noise": 0, "last_peak": None,
                                       "w": 1280, "h": 720, "index": 0, "reconnects": 0, "device": "", "format": "",
                                       "note": ""})
        self.assertEqual(set(s["camctl"]), {"ok", "name", "hint", "platform"})
        self.assertEqual(s["expo"], {"msg": "", "ok": None, "ts": 0})
        self.assertNotIn("net_pw", s["settings"])
        self.assertEqual(s["settings"]["threshold"], 45)
        self.assertEqual(set(s["net"]), {"enabled", "bound", "has_pw", "urls", "restart", "can_restart"})

    def test_pages_render(self):
        for path in ("/", "/history"):
            r = self.c.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn(b"LaserGun", r.data)
        r = self.c.get("/license")
        self.assertEqual((r.status_code, r.mimetype), (200, "text/plain"))

    def test_frame_jpg_needs_a_frame(self):
        self.assertEqual(self.c.get("/frame.jpg").status_code, 503)
        app.cam._frame = np.zeros((72, 128, 3), np.uint8)
        app.cam._jpeg = b"\xff\xd8\xff\xe0jpg"
        r = self.c.get("/frame.jpg")
        self.assertEqual((r.status_code, r.mimetype), (200, "image/jpeg"))
        app.cam._jpeg = None

    def test_test_hits_when_idle_are_limited_and_clearable(self):
        for i in range(30):
            app.on_hit(0.5, 0.5, 80)
        s = self.state()
        self.assertEqual(len(s["test_hits"]), 25)
        self.assertEqual(set(s["test_hits"][0]), {"id", "x", "y", "target", "score", "peak"})
        self.assertEqual(self.jpost("/api/test/clear")[1], {"ok": True})
        self.assertEqual(self.state()["test_hits"], [])


class FreeTraining(ApiCase):
    def start(self, note="Probe"):
        code, body = self.jpost("/api/fit", ring_target())
        self.assertEqual(code, 200)
        return self.jpost("/api/session/start", {"targets": [body], "note": note})

    def test_fit_result(self):
        code, t = self.jpost("/api/fit", ring_target())
        self.assertEqual(code, 200)
        self.assertEqual((t["kind"], t["outer"], t["rings"], t["fw"], t["fh"]), ("ring", 1, 10, 1280, 720))
        self.assertAlmostEqual(t["ellipse"]["cx"], 640, delta=0.5)
        self.assertAlmostEqual(t["ellipse"]["a"], 100, delta=0.5)

    def test_full_session_flow(self):
        app.cam._frame = np.zeros((72, 128, 3), np.uint8)
        code, body = self.start()
        self.assertEqual(code, 200)
        sid = body["id"]
        self.assertTrue((app.SNAP / f"{sid}.jpg").exists())
        s = self.state()
        self.assertEqual((s["session"]["id"], s["session"]["note"]), (sid, "Probe"))
        self.assertEqual(len(s["session"]["targets"]), 1)

        app.on_hit(640 / 1280, 360 / 720, 120)                       # Mitte → 10
        app.on_hit((640 + 55) / 1280, 360 / 720, 110)                # r ≈ 0,55 → 5
        app.on_hit(0.60, 0.50, 90)                                   # daneben (im Zielbereich) → kein Ziel; weit außerhalb wäre nur ein Testtreffer
        hits = self.state()["hits"]
        self.assertEqual([(h["target"], h["score"]) for h in hits], [(0, 10), (0, 5), (None, None)])
        self.assertEqual(set(hits[0]), {"id", "x", "y", "target", "score", "peak"})
        self.assertEqual(self.state()["test_hits"], [])

        self.assertEqual(self.jpost("/api/hit/delete_last")[1], {"ok": True})
        self.assertEqual(len(self.state()["hits"]), 2)
        self.assertEqual(len(storage.get_session(sid)["hits"]), 2)

        code, stop = self.jpost("/api/session/stop")
        self.assertEqual(code, 200)
        self.assertEqual((stop["summary"]["total"], stop["summary"]["shots"], stop["summary"]["avg"]), (15, 2, 7.5))
        self.assertEqual(stop["targets"][0]["kind"], "ring")
        s = self.state()
        self.assertIsNone(s["session"])
        self.assertEqual(s["hits"], [])

        code, lst = self.jget("/api/sessions")
        self.assertEqual([x["id"] for x in lst], [sid])
        code, one = self.jget(f"/api/sessions/{sid}")
        self.assertEqual(len(one["hits"]), 2)
        r = self.c.get(f"/snapshot/{sid}")
        self.assertEqual((r.status_code, r.mimetype), (200, "image/jpeg"))
        r.close()                                                     # Dateihandle freigeben (Windows)
        self.assertEqual(self.c.delete(f"/api/sessions/{sid}").get_json(), {"ok": True})
        self.assertEqual(self.c.get(f"/snapshot/{sid}").status_code, 404)
        self.assertEqual(self.jget(f"/api/sessions/{sid}")[0], 404)

    def test_second_start_conflicts_and_running_session_cannot_be_deleted(self):
        sid = self.start()[1]["id"]
        code, body = self.start()
        self.assertEqual(code, 409)
        self.assertIn("läuft bereits", body["error"])
        self.assertEqual(self.c.delete(f"/api/sessions/{sid}").status_code, 409)

    def test_start_without_valid_target_is_rejected(self):
        code, body = self.jpost("/api/session/start", {"targets": [], "note": ""})
        self.assertEqual(code, 400)
        self.assertEqual(body["error"], "Kein gültiges Ziel (mind. 3 Punkte).")
        code, _ = self.jpost("/api/session/start", {"targets": [{"kind": "zone", "points": [[0.1, 0.1], [0.2, 0.2]]}]})
        self.assertEqual(code, 400)

    def test_stop_without_session(self):
        code, body = self.jpost("/api/session/stop")
        self.assertEqual(code, 400)
        self.assertEqual(body["error"], "Keine Session aktiv.")

    def test_last_targets(self):
        self.assertEqual(self.jget("/api/targets/last")[1], [])
        self.start()
        t = self.jget("/api/targets/last")[1]
        self.assertEqual(len(t), 1)
        self.assertEqual(t[0]["kind"], "ring")

    def test_note_is_truncated_to_200_chars(self):
        sid = self.start(note="x" * 500)[1]["id"]
        self.assertEqual(len(storage.get_session(sid)["note"]), 200)


class DistanceSimulation(ApiCase):
    def body(self, **kw):
        b = {"corners": scale_corners(), "real": 5, "sim": 25, "stage": 0, "n": 5, "caliber": 9.0, "cal_on": True, "hand": "R"}
        b.update(kw)
        return b

    def test_preview(self):
        code, r = self.jpost("/api/sim/preview", self.body())
        self.assertEqual(code, 200)
        self.assertTrue(r["ok"])
        self.assertEqual(r["check"]["circle_px"], 60.0)
        self.assertEqual(r["cfg"]["d_real"], 30.0)
        self.assertEqual(set(r), {"ok", "cfg", "check", "geom"})

    def test_preview_errors_are_reported_in_body(self):
        code, r = self.jpost("/api/sim/preview", self.body(corners=scale_corners()[:3]))
        self.assertEqual((code, r["ok"]), (200, False))
        self.assertIn("4 Eckpunkte", r["error"])
        code, r = self.jpost("/api/sim/preview", self.body(sim=5))
        self.assertEqual(r["error"], "Simulierte Distanz muss größer als die reale sein.")

    def test_start_errors(self):
        code, r = self.jpost("/api/sim/start", self.body(sim=3))
        self.assertEqual(code, 400)
        code, r = self.jpost("/api/sim/start", self.body(corners=scale_corners(k=0.2), stage=6))
        self.assertEqual(code, 400)
        self.assertIn("Kreis nur", r["error"])

    def test_series_runs_until_n_shots_and_produces_result(self):
        code, r = self.jpost("/api/sim/start", self.body())
        self.assertEqual(code, 200)
        sid = r["id"]
        s = self.state()
        self.assertEqual((s["sim"]["id"], s["sim"]["cfg"]["n"]), (sid, 5))
        # Treffer in der Mitte, 10 mm daneben (außerhalb r_eff = 15,9 mm? nein: innerhalb) und 30 mm daneben (Fehler)
        app.on_hit(*CENTER, 100)
        app.on_hit(*px_of_mm(105 + 10, 148.5), 100)
        app.on_hit(*px_of_mm(105 + 30, 148.5), 100)
        app.on_hit(*px_of_mm(105, 148.5 - 5), 100)
        mid = self.state()["sim"]
        self.assertEqual((mid["stats"]["n"], mid["stats"]["hits"]), (4, 3))
        self.assertEqual([x["hit"] for x in mid["shots"]], [True, True, False, True])
        app.on_hit(*px_of_mm(105 - 4, 148.5), 100)                   # 5. Schuss schließt die Serie
        s = self.state()
        self.assertIsNone(s["sim"])
        res = s["sim_result"]
        self.assertTrue(res["complete"])
        self.assertEqual((res["stats"]["n"], res["stats"]["hits"], res["stats"]["rate"]), (5, 4, 0.8))
        self.assertEqual(set(res), {"id", "cfg", "stats", "rec", "complete", "geom", "shots"})
        self.assertEqual(res["rec"]["action"], "hold")
        self.assertEqual(self.jget("/api/sim/series")[1][0]["n_hits"], 4)
        self.assertEqual(self.jget("/api/sim/recommend?sim=25")[1]["stage"], 0)
        self.assertEqual(self.jpost("/api/sim/result/clear")[1], {"ok": True})
        self.assertIsNone(self.state()["sim_result"])
        self.assertEqual(self.c.delete(f"/api/sim/series/{sid}").get_json(), {"ok": True})
        self.assertEqual(self.jget("/api/sim/series")[1], [])

    def test_abort_without_shots_deletes_series_with_shots_keeps_it(self):
        self.jpost("/api/sim/start", self.body())
        self.assertEqual(self.jpost("/api/sim/stop")[1], {"ok": True})
        self.assertEqual(storage.sim_list(), [])
        self.assertIsNone(self.state()["sim_result"])
        self.jpost("/api/sim/start", self.body())
        app.on_hit(*CENTER, 100)
        self.assertEqual(self.jpost("/api/sim/stop")[1], {"ok": True})
        res = self.state()["sim_result"]
        self.assertFalse(res["complete"])
        self.assertEqual(len(storage.sim_list()), 1)

    def test_delete_last_shot(self):
        self.jpost("/api/sim/start", self.body())
        app.on_hit(*CENTER, 100)
        app.on_hit(*CENTER, 100)
        self.jpost("/api/hit/delete_last")
        self.assertEqual(len(self.state()["sim"]["shots"]), 1)

    def test_settings_are_remembered_after_start(self):
        self.jpost("/api/sim/start", self.body(real=3, sim=10, n=7, hand="L", caliber=7.5, cal_on=False))
        s = self.state()["settings"]
        self.assertEqual((s["sim_real"], s["sim_sim"], s["sim_n"], s["sim_hand"], s["sim_caliber"], s["sim_cal_on"]),
                         (3.0, 10.0, 7, "L", 7.5, False))
        self.assertEqual(len(s["sim_corners"]), 4)
        saved = json.loads(app.SETTINGS_FILE.read_text())
        self.assertEqual(saved["sim_n"], 7)

    def test_pdf_downloads(self):
        r = self.c.get("/sim/pdf?real=5&sim=25&stage=all")
        self.assertEqual((r.status_code, r.mimetype), (200, "application/pdf"))
        self.assertIn(b"/Count 7", r.data)
        r = self.c.get("/sim/pdf?real=5&sim=25&stage=2")
        self.assertIn(b"/Count 1", r.data)
        self.assertIn("lasergun_5m_sim25m_stufe3.pdf", r.headers["Content-Disposition"])
        self.assertEqual(self.c.get("/sim/pdf?real=25&sim=5").status_code, 400)


class FangSchuss(ApiCase):
    def body(self, **kw):
        b = {"corners": scale_corners(), "ex": "sau_front", "real": 3, "sim": 10, "n": 2}
        b.update(kw)
        return b

    def a_center(self, ex="sau_front", real=3, sim=10):
        import game
        e = game.get(ex)
        px, py = game.w2p(e, game.scale(real, sim), [game.a_center(e)])[0]
        return px_of_mm(px, py)

    def test_options(self):
        code, opts = self.jget("/api/game/options?ex=sau_front&real=3")
        self.assertEqual(code, 200)
        self.assertEqual([o["sim"] for o in opts][:3], [3, 5, 7])
        self.assertEqual({o["sim"]: o["eff"] for o in opts}[10], 10)

    def test_preview_and_style(self):
        code, r = self.jpost("/api/game/preview", self.body())
        self.assertEqual((code, r["ok"]), (200, True))
        self.assertEqual(r["check"]["a_px"], 30.0)
        self.assertEqual(set(r), {"ok", "cfg", "check", "geom"})
        code, st = self.jpost("/api/game/style", {"line": "#112233", "line_w": 1.2})
        self.assertEqual((st["ok"], st["style"]["line"], st["style"]["line_w"]), (True, "#112233", 1.2))
        self.assertEqual(self.state()["game_style"]["line"], "#112233")

    def test_series_flow_with_result_and_advice(self):
        code, r = self.jpost("/api/game/start", self.body())
        self.assertEqual(code, 200)
        a = self.a_center()
        app.on_hit(*a, 100)
        g = self.state()["game"]
        self.assertEqual((g["stats"]["count"]["A"], g["stats"]["points"]), (1, 5))
        self.assertEqual(g["shots"][0]["zone"], "A")
        app.on_hit(*px_of_mm(105, 20), 100)                          # außerhalb des Zeichenfelds
        s = self.state()
        self.assertIsNone(s["game"])
        res = s["game_result"]
        self.assertTrue(res["complete"])
        self.assertEqual((res["stats"]["points"], res["stats"]["count"]["miss"]), (5, 1))
        self.assertIn("A-Quote 50 %", res["advice"])
        self.assertEqual(self.jget("/api/game/series")[1][0]["n_a"], 1)
        self.assertEqual(self.jpost("/api/game/result/clear")[1], {"ok": True})
        gid = r["id"]
        self.assertEqual(self.c.delete(f"/api/game/series/{gid}").get_json(), {"ok": True})

    def test_start_validation(self):
        code, r = self.jpost("/api/game/start", self.body(ex="gibtsnicht"))
        self.assertEqual((code, r["error"]), (400, "Unbekannte Übung."))
        code, r = self.jpost("/api/game/start", self.body(corners=scale_corners()[:3]))
        self.assertEqual(code, 400)
        self.jpost("/api/game/stop")
        code, r = self.jpost("/api/game/start", self.body(sim=2))      # zu klein → wirksame Distanz wird angehoben
        self.assertEqual(code, 200)
        self.assertEqual(self.state()["game"]["cfg"]["sim"], 5)
        self.jpost("/api/game/stop")
        code, r = self.jpost("/api/game/start", self.body(corners=scale_corners(k=0.1)))
        self.assertEqual(code, 400)
        self.assertIn("Zone A nur", r["error"])

    def test_abort(self):
        self.jpost("/api/game/start", self.body())
        self.assertEqual(self.jpost("/api/game/stop")[1], {"ok": True})
        self.assertEqual(storage.game_list(), [])
        self.assertEqual(self.jpost("/api/game/stop")[0], 400)

    def test_pdf(self):
        r = self.c.get("/game/pdf?real=3&sim=10&ex=sau_front")
        self.assertEqual((r.status_code, r.mimetype), (200, "application/pdf"))
        self.assertIn(b"/Count 1", r.data)
        r = self.c.get("/game/pdf?real=3&sim=10&ex=sau")                  # alle Ansichten der Wildart
        self.assertIn(b"/Count 3", r.data)
        r = self.c.get("/game/pdf?real=3&sim=10&ex=all")
        self.assertIn(b"/Count 9", r.data)
        self.assertEqual(self.c.get("/game/pdf?real=3&sim=10&ex=gibtsnicht").status_code, 400)


class Exclusivity(ApiCase):
    def test_only_one_program_at_a_time(self):
        t = self.jpost("/api/fit", ring_target())[1]
        self.jpost("/api/session/start", {"targets": [t]})
        sim = {"corners": scale_corners(), "real": 5, "sim": 25, "stage": 0, "n": 5}
        game_body = {"corners": scale_corners(), "ex": "sau_front", "real": 3, "sim": 10, "n": 2}
        self.assertEqual(self.jpost("/api/sim/start", sim)[0], 409)
        self.assertEqual(self.jpost("/api/game/start", game_body)[0], 409)
        self.jpost("/api/session/stop")
        self.assertEqual(self.jpost("/api/sim/start", sim)[0], 200)
        self.assertEqual(self.jpost("/api/session/start", {"targets": [t]})[0], 409)
        self.assertEqual(self.jpost("/api/game/start", game_body)[0], 409)


class SettingsRoute(ApiCase):
    def test_clamping_and_persistence(self):
        code, r = self.jpost("/api/settings", {"threshold": 9999, "min_area": 0, "cooldown_ms": 10})
        self.assertEqual(code, 200)
        self.assertEqual((r["settings"]["threshold"], r["settings"]["min_area"], r["settings"]["cooldown_ms"]), (255, 1, 50))
        self.assertEqual((app.cam.threshold, app.cam.min_area, app.cam.cooldown), (255, 1, 0.05))
        self.assertEqual(json.loads(app.SETTINGS_FILE.read_text())["threshold"], 255)
        self.jpost("/api/settings", {"threshold": 45, "min_area": 3, "cooldown_ms": 250})

    def test_camera_switch_uses_cam_switch(self):
        with mock.patch.object(app.cam, "switch") as sw:
            code, r = self.jpost("/api/camera", {"index": 2, "name": "Test", "uid": "u1"})
        self.assertEqual((code, r), (200, {"ok": True}))
        sw.assert_called_once_with(2)
        s = app.settings
        self.assertEqual((s["camera_index"], s["camera_name"], s["camera_uid"]), (2, "Test", "u1"))
        app.settings["camera_index"] = 0

    def test_exposure_route_answers(self):
        with mock.patch.object(app.cam, "set_props"), mock.patch("camctl.apply", return_value=(True, "ok")), \
                mock.patch("camctl.verify", return_value=(None, "nicht prüfbar")):
            code, r = self.jpost("/api/exposure", {"auto": False, "exposure": 300, "gain": 20, "uvc_device": 1})
        self.assertEqual(code, 200)
        self.assertEqual(set(r), {"ok", "msg"})
        self.assertEqual((app.settings["exposure"], app.settings["gain"], app.settings["auto_exposure"]), (300, 20, False))

    def test_cameras_list(self):
        self.assertIsInstance(self.jget("/api/cameras")[1], list)


class AccessRoles(ApiCase):
    """Rollen- und Passwortlogik von 2.0.1 (ohne reale Netzfreigabe: Fernzugriff per REMOTE_ADDR simuliert)."""

    def test_remote_is_rejected_while_sharing_is_off(self):
        r = self.c.get("/api/state", environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 403)
        self.assertIn("Netzwerkzugriff ist deaktiviert", r.get_data(as_text=True))

    def test_viewer_can_read_but_not_write(self):
        app.settings["net_enabled"] = True
        r = self.c.get("/api/state", environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 200)
        s = r.get_json()
        self.assertEqual(s["access"], {"role": "viewer", "has_pw": False})
        self.assertIsNone(s["net"])
        r = self.c.post("/api/test/clear", json={}, environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 403)
        self.assertIn("Zuschauer", r.get_json()["error"])

    def test_local_only_endpoints(self):
        app.settings["net_enabled"] = True
        for path in ("/api/net", "/api/restart"):
            r = self.c.post(path, json={}, environ_overrides=REMOTE)
            self.assertEqual((r.status_code, r.get_json()["error"]), (403, "Nur am Rechner selbst."), path)
        self.assertEqual(self.c.get("/diag", environ_overrides=REMOTE).status_code, 403)
        self.assertEqual(self.c.get("/diag").status_code, 200)

    def test_password_login_logout_flow(self):
        code, r = self.jpost("/api/net", {"enabled": True, "password": "abcd"})
        self.assertEqual(code, 200)
        self.assertTrue(r["net"]["has_pw"])
        self.assertIn("$", app.settings["net_pw"])
        self.assertNotIn("net_pw", self.state()["settings"])
        with mock.patch.object(app.time, "sleep"):
            r = self.c.post("/login", data={"pw": "falsch"}, environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Falsches Passwort.", r.get_data(as_text=True))
        r = self.c.post("/login", data={"pw": "abcd"}, environ_overrides=REMOTE)
        self.assertEqual((r.status_code, r.headers["Location"]), (302, "/"))
        r = self.c.post("/api/test/clear", json={}, environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.state(environ_overrides=REMOTE)["access"]["role"], "control")
        self.c.get("/logout", environ_overrides=REMOTE)
        self.assertEqual(self.c.post("/api/test/clear", json={}, environ_overrides=REMOTE).status_code, 403)

    def test_short_password_rejected_and_clear(self):
        code, r = self.jpost("/api/net", {"password": "abc"})
        self.assertEqual((code, r["error"]), (400, "Passwort mindestens 4 Zeichen."))
        self.jpost("/api/net", {"password": "abcd"})
        self.jpost("/api/net", {"clear_pw": True})
        self.assertIsNone(app.settings["net_pw"])

    def test_login_without_password_set(self):
        app.settings["net_enabled"] = True
        with mock.patch.object(app.time, "sleep"):
            r = self.c.post("/login", data={"pw": "x"}, environ_overrides=REMOTE)
        self.assertIn("Kein Passwort gesetzt", r.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
