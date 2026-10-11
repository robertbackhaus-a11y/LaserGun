# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Wählbare Kameraauflösung: Einstellungen, Speichern/Wiederherstellen und die Route /api/camera."""
import json
import unittest
from unittest import mock

import app
from tests.apicase import ApiCase
from tests.support import scale_corners


class Stored(ApiCase):
    def test_defaults_contain_the_standard_resolution(self):
        self.assertEqual((app.DEFAULTS["camera_width"], app.DEFAULTS["camera_height"]), (1280, 720))
        self.assertEqual(app.DEFAULT_RESOLUTION, (1280, 720))
        self.assertIn((640, 480), app.CAMERA_RESOLUTIONS)

    def test_settings_file_without_resolution_keeps_the_default(self):
        app.SETTINGS_FILE.write_text(json.dumps({"camera_index": 1, "threshold": 50}), encoding="utf-8")
        s = app.load_settings()
        self.assertEqual((s["camera_index"], s["camera_width"], s["camera_height"]), (1, 1280, 720))

    def test_save_and_restore(self):
        app.settings["camera_width"], app.settings["camera_height"] = 640, 480
        self.assertTrue(app.save_settings())
        s = app.load_settings()
        self.assertEqual((s["camera_width"], s["camera_height"]), (640, 480))
        with mock.patch("app.Camera") as C:
            app._new_camera()
        self.assertEqual((C.call_args.kwargs["width"], C.call_args.kwargs["height"]), (640, 480))

    def test_invalid_stored_values_fall_back_to_the_default(self):
        for w, h in ((123, 456), ("x", 720), (None, None), (True, 720), (1280, 721)):
            app.settings["camera_width"], app.settings["camera_height"] = w, h
            with self.assertLogs("lasergun.app", "WARNING"):
                app._sanitize_camera_settings()
            self.assertEqual((app.settings["camera_width"], app.settings["camera_height"]), (1280, 720), (w, h))

    def test_valid_stored_values_are_kept_silently(self):
        app.settings["camera_width"], app.settings["camera_height"] = 1920, 1080
        app._sanitize_camera_settings()
        self.assertEqual((app.settings["camera_width"], app.settings["camera_height"]), (1920, 1080))


class Route(ApiCase):
    def pick(self, body):
        with mock.patch.object(app.cam, "switch") as sw, mock.patch.object(app.cam, "set_resolution") as sr:
            code, r = self.jpost("/api/camera", body)
        return code, r, sw, sr

    def test_change_is_applied_and_saved(self):
        code, r, sw, sr = self.pick({"index": 0, "width": 640, "height": 480})
        self.assertEqual(code, 200)
        self.assertTrue(r["ok"])
        self.assertIn("neu markieren", r["note"])
        sr.assert_called_once_with(640, 480)
        sw.assert_called_once_with(0)
        saved = json.loads(app.SETTINGS_FILE.read_text())
        self.assertEqual((saved["camera_width"], saved["camera_height"]), (640, 480))

    def test_same_resolution_has_no_note(self):
        code, r, sw, sr = self.pick({"index": 1, "width": 1280, "height": 720})
        self.assertEqual((code, r), (200, {"ok": True}))
        sw.assert_called_once_with(1)

    def test_index_only_keeps_the_resolution(self):
        app.settings["camera_width"], app.settings["camera_height"] = 1920, 1080
        code, r, sw, sr = self.pick({"index": 2})
        self.assertEqual((code, r), (200, {"ok": True}))
        sr.assert_not_called()
        self.assertEqual((app.settings["camera_width"], app.settings["camera_height"]), (1920, 1080))

    def test_rejects_bad_input(self):
        for body in ({"index": 0, "width": 800, "height": 600}, {"index": 0, "width": 1280},
                     {"index": 0, "height": 720}, {"index": 0, "width": "abc", "height": 720},
                     {"index": 0, "width": 1280.5, "height": 720}, {"index": 0, "width": True, "height": 720}):
            code, r, sw, sr = self.pick(body)
            self.assertEqual(code, 400, body)
            sw.assert_not_called()
            sr.assert_not_called()
            self.assertEqual((app.settings["camera_width"], app.settings["camera_height"]), (1280, 720))

    def test_refused_while_a_series_runs(self):
        body = {"corners": scale_corners(), "real": 5, "sim": 25, "stage": 0, "n": 5}
        self.assertEqual(self.jpost("/api/sim/start", body)[0], 200)
        code, r, sw, sr = self.pick({"index": 0, "width": 640, "height": 480})
        self.assertEqual(code, 409)
        sw.assert_not_called()
        sr.assert_not_called()
        self.assertEqual((app.settings["camera_width"], app.settings["camera_height"]), (1280, 720))
        # dieselbe Auflösung ist während der Serie unkritisch
        self.assertEqual(self.pick({"index": 0, "width": 1280, "height": 720})[0], 200)


class WebPage(ApiCase):
    def test_start_page_offers_the_resolutions_in_the_camera_card(self):
        html = self.c.get("/").get_data(as_text=True)
        self.assertIn('id="camRes"', html)
        for w, h in app.CAMERA_RESOLUTIONS:
            self.assertIn(f'<option value="{w}x{h}">{w}×{h}</option>', html)
        self.assertIn('id="camNote"', html)
        self.assertIn("width: w, height: h", html)                       # Auswahl geht mit /api/camera an den Server
        self.assertIn("c.format", html)                                  # Statusanzeige zeigt das Format


if __name__ == "__main__":
    unittest.main()
