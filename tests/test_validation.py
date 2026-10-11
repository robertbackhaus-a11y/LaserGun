# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""API-02 – Eingabevalidierung: ungültige Eingaben ergeben 400 statt 500/NaN; gültige Anfragen bleiben unverändert."""
import json
import unittest

import app
import circles
from tests.apicase import ApiCase
from tests.support import FH, FW, circle_points, px_of_mm, scale_corners


def ring(points=None, **kw):
    d = {"kind": "ring", "points": points or circle_points(640, 360, 100, 100, 0, 8, FW, FH), "outer": 1}
    d.update(kw)
    return d


class ValidationCase(ApiCase):
    def raw(self, path, text, ct="application/json"):
        return self.c.post(path, data=text, content_type=ct)

    def bad(self, path, body, fragment=None, code=400):
        r = self.c.post(path, data=json.dumps(body), content_type="application/json")
        self.assertEqual(r.status_code, code, f"{path} {body}")
        err = r.get_json()["error"]
        if fragment:
            self.assertIn(fragment, err)
        return err


class StrictJson(ValidationCase):
    def test_nan_and_infinity_are_rejected(self):
        for text in ('{"threshold": NaN}', '{"threshold": Infinity}', '{"threshold": -Infinity}', '{"threshold": 1e999}'):
            r = self.raw("/api/settings", text)
            self.assertEqual(r.status_code, 400, text)
            self.assertIn("nicht endliche Zahl", r.get_json()["error"])
        self.assertEqual(app.settings["threshold"], 45)

    def test_huge_integer_and_deep_nesting(self):
        self.assertEqual(self.raw("/api/settings", '{"threshold": ' + "9" * 5000 + "}").status_code, 400)
        self.assertEqual(self.raw("/api/settings", "[" * 100000).status_code, 400)

    def test_body_size_limit(self):
        r = self.raw("/api/settings", '{"x": "' + "a" * (app.MAX_BODY_BYTES + 10) + '"}')
        self.assertEqual(r.status_code, 413)
        self.assertEqual(r.mimetype, "application/json")


class Fit(ValidationCase):
    def test_valid_requests_unchanged(self):
        code, t = self.jpost("/api/fit", ring())
        self.assertEqual(code, 200)
        self.assertAlmostEqual(t["ellipse"]["a"], 100, delta=0.5)
        code, z = self.jpost("/api/fit", {"kind": "zone", "points": [[0.1, 0.1], [0.5, 0.1], [0.3, 0.6]]})
        self.assertEqual((code, z["kind"], z["ellipse"]), (200, "zone", None))
        self.assertEqual(self.jpost("/api/fit", {"points": []})[0], 200)           # leer: wie in 2.0.1 ein wirkungsloses Ziel
        self.assertEqual(self.jpost("/api/fit", ring(outer=99))[1]["outer"], 10)    # bekannte Klemmung bleibt
        self.assertEqual(self.jpost("/api/fit", ring(outer="3"))[1]["outer"], 3)    # Zahlentext ist eindeutig
        self.assertEqual(self.jpost("/api/fit", ring(outer=2.0))[1]["outer"], 2)

    def test_collinear_and_identical_points(self):
        line = [[0.1 + 0.1 * i, 0.5] for i in range(5)]
        self.bad("/api/fit", ring(line), "auf einer Linie")
        self.bad("/api/fit", ring([[0.5, 0.5]] * 5), "auf einer Linie")
        self.bad("/api/fit", ring([[0.1, 0.5], [0.2, 0.5], [0.3, 0.5]]), "auf einer Linie")
        self.bad("/api/fit", {"kind": "zone", "points": [[0.1, 0.1], [0.2, 0.2], [0.3, 0.3]]}, "auf einer Linie")

    def test_tiny_shape(self):
        self.bad("/api/fit", {"kind": "zone", "points": [[0.5, 0.5], [0.5005, 0.5], [0.5, 0.5005]]}, "zu eng")

    def test_wrong_types_and_shapes(self):
        pts = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]]
        cases = [
            ({"kind": "ring", "points": "abc"}, "Liste"),
            ({"kind": "ring", "points": 5}, "Liste"),
            ({"kind": "ring", "points": None}, "Liste"),
            ({"kind": "ring", "points": [[0.1], [0.2], [0.3]]}, "[x, y]"),
            ({"kind": "ring", "points": [[0.1, 0.2, 0.3]] * 3}, "[x, y]"),
            ({"kind": "ring", "points": [["a", 1], [2, 3], [4, 5]]}, "Zahl"),
            ({"kind": "ring", "points": [[None, 1], [0.2, 0.3], [0.4, 0.5]]}, "Zahl"),
            ({"kind": "ring", "points": [[True, 0.1], [0.2, 0.3], [0.4, 0.5]]}, "Zahl"),
            ({"kind": "ring", "points": [[1e30, 0.1]] + pts[1:]}, "zwischen 0 und 1"),
            ({"kind": "ring", "points": [[-0.5, 0.1]] + pts[1:]}, "zwischen 0 und 1"),
            ({"kind": "ring", "points": pts, "outer": "x"}, "outer"),
            ({"kind": "ring", "points": pts, "outer": None}, "outer"),
            ({"kind": "ring", "points": pts, "outer": 2.5}, "ganze Zahl"),
            ({"kind": "kreis", "points": pts}, "kind"),
            ({"kind": ["ring"], "points": pts}, "kind"),
            ({"kind": "ring", "points": pts, "name": 5}, "name"),
            ({"kind": "ring", "points": pts, "name": "x" * 101}, "name"),
        ]
        for body, frag in cases:
            self.bad("/api/fit", body, frag)

    def test_too_many_points(self):
        self.bad("/api/fit", ring([[0.1, 0.1]] * 501), "höchstens 500")

    def test_coordinates_on_the_edge_are_fine(self):
        self.assertEqual(self.jpost("/api/fit", {"kind": "zone", "points": [[0, 0], [1, 0], [1, 1]]})[0], 200)


class SessionStart(ValidationCase):
    def test_bad_targets(self):
        self.bad("/api/session/start", {"targets": "x"}, "Liste")
        self.bad("/api/session/start", {"targets": [5]}, "Objekt")
        self.bad("/api/session/start", {"targets": [{"points": [["a", 1], [2, 3], [4, 5]]}]}, "Zahl")
        self.bad("/api/session/start", {"targets": [{"kind": "ring", "points": [[0.1, 0.5]] * 5}]}, "Linie")
        self.bad("/api/session/start", {"targets": [{}] * 51}, "50")
        self.assertIsNone(self.state()["session"])

    def test_bad_note(self):
        t = self.jpost("/api/fit", ring())[1]
        self.bad("/api/session/start", {"targets": [t], "note": 5}, "note")
        self.bad("/api/session/start", {"targets": [t], "note": ["x"]}, "note")
        self.assertIsNone(self.state()["session"])

    def test_valid_start_and_incomplete_targets_still_ignored(self):
        t = self.jpost("/api/fit", ring())[1]
        short = {"kind": "zone", "points": [[0.1, 0.1], [0.2, 0.2]]}
        code, r = self.jpost("/api/session/start", {"targets": [t, short], "note": "ok"})
        self.assertEqual(code, 200)
        self.assertEqual(len(self.state()["session"]["targets"]), 1)               # wie in 2.0.1 gefiltert


class SimInputs(ValidationCase):
    def body(self, **kw):
        b = {"corners": scale_corners(), "real": 5, "sim": 25, "stage": 0, "n": 5}
        b.update(kw)
        return b

    def test_valid_variants(self):
        for kw in ({}, {"real": "5", "sim": "25"}, {"stage": "2"}, {"n": 7.0}, {"hand": "L"}, {"cal_on": False},
                   {"caliber": 7.5}, {"stage": 99}, {"n": 3}, {"n": 500}, {"caliber": 99}):
            r = self.jpost("/api/sim/preview", self.body(**kw))[1]
            self.assertTrue(r["ok"], kw)
        r = self.jpost("/api/sim/preview", self.body(stage=99, n=3, caliber=99))[1]
        self.assertEqual((r["cfg"]["stage"], r["cfg"]["n"], r["cfg"]["caliber"]), (6, 5, 12.0))      # Klemmungen wie 2.0.1

    def test_type_errors_are_400(self):
        for kw, frag in (({"real": "x"}, "real"), ({"real": None}, "real"), ({"sim": []}, "sim"), ({"stage": "abc"}, "stage"),
                         ({"stage": 1.5}, "ganze Zahl"), ({"n": "x"}, "n"), ({"caliber": "x"}, "caliber"),
                         ({"cal_on": "nein"}, "cal_on"), ({"cal_on": 1}, "cal_on"), ({"hand": "X"}, "hand"),
                         ({"hand": None}, "hand"), ({"real": True}, "real")):
            for path in ("/api/sim/preview", "/api/sim/start"):
                self.bad(path, self.body(**kw), frag)

    def test_distance_ranges_are_reported_as_error_text(self):
        for kw in ({"real": 0}, {"real": -5}, {"sim": 1e6}, {"real": 2000, "sim": 3000}):
            r = self.jpost("/api/sim/preview", self.body(**kw))[1]
            self.assertFalse(r["ok"], kw)
            self.assertIn("Distanz", r["error"])
            code, r = self.jpost("/api/sim/start", self.body(**kw))
            self.assertEqual(code, 400, kw)
        self.assertIsNone(self.state()["sim"])

    def test_bad_corners(self):
        for corners, frag in (("abc", "Liste"), (5, "Liste"), ([["a", 1]] * 4, "Zahl"), ([[0.1, 0.1, 0.5]] * 4, "[x, y]"),
                              ([[5, 5], [100, 5], [100, 100], [5, 100]], "zwischen 0 und 1"),
                              ([[0.1, 0.1]] * 9, "höchstens 8"), ([[None, 0.1]] * 4, "Zahl")):
            self.bad("/api/sim/preview", self.body(corners=corners), frag)
            self.bad("/api/sim/start", self.body(corners=corners), frag)

    def test_degenerate_corners_report_a_message(self):
        for corners in ([[0.1, 0.1]] * 4,
                        [[0.1, 0.1], [0.2, 0.2], [0.3, 0.3], [0.4, 0.4]],
                        [[0.5, 0.5], [0.5001, 0.5], [0.5001, 0.5001], [0.5, 0.5001]]):
            r = self.jpost("/api/sim/preview", self.body(corners=corners))[1]
            self.assertFalse(r["ok"])
            self.assertTrue(r["error"], corners)
            self.assertEqual(self.jpost("/api/sim/start", self.body(corners=corners))[0], 400)
        self.assertIsNone(self.state()["sim"])

    def test_missing_corners_keep_the_known_message(self):
        r = self.jpost("/api/sim/preview", {"real": 5, "sim": 25})[1]
        self.assertEqual((r["ok"], r["error"]), (False, "Genau 4 Eckpunkte nötig."))


class GameInputs(ValidationCase):
    def body(self, **kw):
        b = {"corners": scale_corners(), "ex": "sau_front", "real": 3, "sim": 10, "n": 2}
        b.update(kw)
        return b

    def test_type_errors_are_400(self):
        for kw, frag in (({"ex": ["x"]}, "ex"), ({"ex": None}, "ex"), ({"ex": 5}, "ex"), ({"real": "x"}, "real"),
                         ({"sim": None}, "sim"), ({"n": "x"}, "n"), ({"corners": "x"}, "corners"),
                         ({"corners": [["a", 1]] * 4}, "Zahl")):
            for path in ("/api/game/preview", "/api/game/start"):
                self.bad(path, self.body(**kw), frag)

    def test_known_semantics_unchanged(self):
        r = self.jpost("/api/game/preview", self.body(ex="gibtsnicht"))[1]
        self.assertEqual((r["ok"], r["error"]), (False, "Unbekannte Übung."))
        self.assertEqual(self.jpost("/api/game/start", self.body(ex="gibtsnicht"))[0], 400)
        r = self.jpost("/api/game/preview", self.body(n=500))[1]
        self.assertEqual(r["cfg"]["n"], 50)                                          # Klemmung wie 2.0.1
        r = self.jpost("/api/game/preview", self.body(real=-3))[1]
        self.assertFalse(r["ok"])

    def test_degenerate_corners(self):
        r = self.jpost("/api/game/preview", self.body(corners=[[0.1, 0.1]] * 4))[1]
        self.assertFalse(r["ok"])
        self.assertEqual(self.jpost("/api/game/start", self.body(corners=[[0.1, 0.1]] * 4))[0], 400)

    def test_style_with_non_finite_numbers(self):
        self.assertEqual(self.raw("/api/game/style", '{"ov_w": Infinity}').status_code, 400)
        self.assertEqual(self.raw("/api/game/style", '{"line_w": NaN}').status_code, 400)
        self.assertEqual(self.jpost("/api/game/style", {"ov_w": "x", "line_w": "x"})[0], 200)        # tolerant wie 2.0.1


class SettingsInputs(ValidationCase):
    def test_settings(self):
        for body in ({"threshold": "x"}, {"threshold": None}, {"min_area": []}, {"cooldown_ms": True}, {"threshold": {}}):
            self.bad("/api/settings", body, "Zahl")
        self.assertEqual(app.settings["threshold"], 45)

    def test_settings_is_all_or_nothing(self):
        self.bad("/api/settings", {"threshold": 100, "min_area": "x"}, "min_area")
        self.assertEqual(app.settings["threshold"], 45)                              # nichts halb übernommen

    def test_settings_valid_values_and_clamps(self):
        code, r = self.jpost("/api/settings", {"threshold": "80", "min_area": 5.9, "cooldown_ms": 99999})
        self.assertEqual((code, r["settings"]["threshold"], r["settings"]["min_area"], r["settings"]["cooldown_ms"]),
                         (200, 80, 5, 2000))
        self.jpost("/api/settings", {"threshold": 45, "min_area": 3, "cooldown_ms": 250})

    def test_camera(self):
        for body, frag in (({"index": "x"}, "index"), ({"index": -1}, "zwischen"), ({"index": 999}, "zwischen"),
                           ({"index": 1.5}, "ganze Zahl"), ({"index": 1, "name": 5}, "name"),
                           ({"index": 1, "name": "x", "uid": []}, "uid"), ({"index": 1, "name": "x" * 201}, "name")):
            self.bad("/api/camera", body, frag)
        self.assertEqual(app.settings["camera_index"], 0)

    def test_exposure(self):
        for body, frag in (({"exposure": "x"}, "exposure"), ({"exposure": -5}, "zwischen"), ({"exposure": 0}, "zwischen"),
                           ({"gain": 1e9}, "gain"), ({"gain": -1}, "gain"), ({"uvc_device": 100}, "uvc_device"),
                           ({"auto": "ja"}, "auto"), ({"auto": 1}, "auto")):
            self.bad("/api/exposure", body, frag)
        self.assertEqual((app.settings["exposure"], app.settings["gain"]), (400, 40))
        self.assertTrue(app.settings["auto_exposure"])

    def test_net(self):
        for body, frag in (({"enabled": "ja"}, "enabled"), ({"enabled": 1}, "enabled"), ({"password": 123456}, "Text"),
                           ({"password": ["a"]}, "Text"), ({"password": "x" * 257}, "256"), ({"clear_pw": "ja"}, "clear_pw")):
            self.bad("/api/net", body, frag)
        self.assertFalse(app.settings["net_enabled"])
        self.assertIsNone(app.settings["net_pw"])
        self.assertEqual(self.jpost("/api/net", {"enabled": True, "password": "abcd"})[0], 200)
        self.assertEqual(self.jpost("/api/net", {"password": "abc"})[0], 400)         # Mindestlänge wie 2.0.1


class QueryInputs(ValidationCase):
    def test_sim_pdf(self):
        for q in ("real=x&sim=25", "real=5&sim=nan", "real=-5&sim=25", "real=0&sim=25", "real=5&sim=inf",
                  "real=5&sim=25&stage=x", "real=25&sim=5", "real=5&sim=5", "real=5&sim=999999"):
            r = self.c.get("/sim/pdf?" + q)
            self.assertEqual(r.status_code, 400, q)
            self.assertEqual(r.mimetype, "text/plain", q)
            self.assertTrue(r.get_data(as_text=True), q)

    def test_sim_pdf_valid(self):
        for q in ("real=5&sim=25", "real=5&sim=25&stage=all", "real=5&sim=25&stage=3", "real=5.5&sim=25", "real=5&sim=25&stage=99"):
            r = self.c.get("/sim/pdf?" + q)
            self.assertEqual((r.status_code, r.mimetype), (200, "application/pdf"), q)
        r = self.c.get("/sim/pdf?real=5&sim=25&stage=2")
        self.assertIn("lasergun_5m_sim25m_stufe3.pdf", r.headers["Content-Disposition"])
        self.assertIn(b"/Count 1", r.data)

    def test_game_pdf(self):
        for q in ("real=x&sim=10&ex=sau_front", "real=3&sim=nan&ex=sau_front", "real=-3&sim=10&ex=sau_front",
                  "real=3&sim=10&ex=", "real=3&sim=10&ex=gibtsnicht", "real=3&sim=0&ex=sau_front"):
            r = self.c.get("/game/pdf?" + q)
            self.assertEqual(r.status_code, 400, q)
            self.assertEqual(r.mimetype, "text/plain", q)

    def test_game_pdf_valid_and_default_settings(self):
        self.assertEqual(self.c.get("/game/pdf?real=3&sim=10&ex=sau_front").status_code, 200)
        self.assertEqual(self.c.get("/game/pdf").status_code, 200)                    # Parameter aus den Einstellungen

    def test_options_and_recommend(self):
        self.assertEqual(self.c.get("/api/game/options?ex=nix&real=3").status_code, 400)
        self.assertEqual(self.c.get("/api/game/options?ex=sau_front&real=x").status_code, 400)
        self.assertEqual(self.c.get("/api/game/options?ex=sau_front&real=-1").status_code, 400)
        self.assertEqual(self.c.get("/api/game/options?ex=sau_front&real=3").status_code, 200)
        for q in ("sim=x", "sim=nan", "sim=-1", "sim=0", "sim=99999"):
            r = self.c.get("/api/sim/recommend?" + q)
            self.assertEqual((r.status_code, r.mimetype), (400, "application/json"), q)
        self.assertEqual(self.c.get("/api/sim/recommend?sim=25").status_code, 200)
        self.assertEqual(self.c.get("/api/sim/recommend").status_code, 200)


class NoServerErrors(ValidationCase):
    """Fuzz: kein JSON-Endpunkt darf bei fremden Werten mit 500 antworten."""

    ROUTES = ("/api/net", "/api/fit", "/api/session/start", "/api/settings", "/api/camera", "/api/exposure",
              "/api/sim/preview", "/api/sim/start", "/api/game/style", "/api/game/preview", "/api/game/start",
              "/api/drill/start")
    VALUES = [None, True, False, 0, -1, 1, 1.5, 10 ** 12, "", "x", "5", [], [1, 2], [[0.1, 0.2]] * 4, {}, {"a": 1}]

    def test_every_field_with_every_value(self):
        fields = ["kind", "points", "outer", "name", "targets", "note", "threshold", "min_area", "cooldown_ms", "index", "uid",
                  "auto", "exposure", "gain", "uvc_device", "corners", "real", "sim", "stage", "n", "caliber", "cal_on",
                  "hand", "ex", "enabled", "password", "clear_pw", "line_w", "ov_w", "line", "zones", "dmin", "dmax", "timeout", "pause",
                  "comp_ms", "distance", "pen"]
        from unittest import mock
        with mock.patch.object(app.cam, "switch"), mock.patch("camctl.apply", return_value=(True, "ok")), \
                mock.patch("camctl.verify", return_value=(None, "-")):
            for route in self.ROUTES:
                for f in fields:
                    for v in self.VALUES:
                        app.settings.clear()
                        app.settings.update(app.DEFAULTS)
                        r = self.c.post(route, data=json.dumps({f: v}), content_type="application/json")
                        self.assertLess(r.status_code, 500, f"{route} {f}={v!r}")
                        self.jpost("/api/sim/stop")
                        self.jpost("/api/game/stop")
                        self.jpost("/api/drill/stop")
                        self.jpost("/api/session/stop")


class PaperGeometryHardening(unittest.TestCase):
    def test_valid_corners_unchanged(self):
        g = circles.PaperGeometry(scale_corners(), FW, FH)
        x, y = g.to_mm(*px_of_mm(105, 148.5))
        self.assertAlmostEqual(x, 0, delta=0.01)
        self.assertAlmostEqual(y, 0, delta=0.01)

    def test_degenerate_corners_raise_value_error(self):
        for corners in ([[0.1, 0.1]] * 4, [[0.5, 0.5], [0.5001, 0.5], [0.5001, 0.5001], [0.5, 0.5001]],
                        [[0.1, 0.1], [0.2, 0.2], [0.3, 0.3], [0.4, 0.4]]):
            with self.assertRaises(ValueError):
                circles.PaperGeometry(corners, FW, FH)

    def test_non_finite_corners_raise_value_error(self):
        for bad in (float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                circles.PaperGeometry([[bad, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]], FW, FH)

    def test_existing_messages_are_kept(self):
        with self.assertRaises(ValueError) as cm:
            circles.PaperGeometry(scale_corners()[:3], FW, FH)
        self.assertEqual(str(cm.exception), "Genau 4 Eckpunkte nötig.")


if __name__ == "__main__":
    unittest.main()
