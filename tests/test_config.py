# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""CFG-01 – settings.json: atomar schreiben, beschädigte Datei nicht stillschweigend ersetzen (nur temporäre Ordner)."""
import json
import os
import threading
import unittest
from unittest import mock

import app
from tests.apicase import ApiCase
from tests.support import scale_corners


class SettingsFiles(ApiCase):
    @property
    def path(self):
        return app.SETTINGS_FILE

    @property
    def bak(self):
        return self.path.with_name(self.path.name + ".bak")

    def leftovers(self):
        return sorted(p.name for p in self.dir.iterdir() if ".tmp-" in p.name)

    def corrupt_copies(self):
        return sorted(self.dir.glob("settings.json.corrupt-*"))


class SaveAndLoad(SettingsFiles):
    def test_roundtrip_keeps_format_and_all_values(self):
        app.settings.update(threshold=77, net_enabled=True, net_pw=app._pw_hash("geheim"), camera_index=2,
                            camera_name="Hama C-400", camera_uid="uid-1", sim_corners=scale_corners(),
                            unbekannter_schluessel={"a": [1, 2]})
        self.assertTrue(app.save_settings())
        text = self.path.read_text(encoding="utf-8")
        self.assertEqual(text, json.dumps(app.settings, indent=2))      # Format wie in 2.0.1 (indent=2)
        loaded = app.load_settings()
        self.assertEqual(loaded, app.settings)
        self.assertEqual(loaded["unbekannter_schluessel"], {"a": [1, 2]})
        self.assertTrue(app._pw_ok("geheim"))

    def test_missing_file_gives_defaults_without_noise(self):
        with self.assertNoLogs("lasergun.app", "WARNING"):
            self.assertEqual(app.load_settings(), app.DEFAULTS)
        self.assertEqual(self.corrupt_copies(), [])

    def test_new_default_keys_are_added_to_old_files(self):
        self.path.write_text(json.dumps({"threshold": 12}), encoding="utf-8")
        s = app.load_settings()
        self.assertEqual(s["threshold"], 12)
        self.assertEqual(s["cooldown_ms"], app.DEFAULTS["cooldown_ms"])

    def test_bom_is_tolerated(self):
        self.path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"threshold": 33}).encode())
        self.assertEqual(app.load_settings()["threshold"], 33)

    def test_previous_valid_state_is_kept_as_backup(self):
        app.settings["threshold"] = 50
        app.save_settings()
        app.settings["threshold"] = 60
        app.save_settings()
        self.assertEqual(json.loads(self.bak.read_text())["threshold"], 50)
        self.assertEqual(json.loads(self.path.read_text())["threshold"], 60)
        self.assertEqual(self.leftovers(), [])

    def test_save_creates_no_leftovers(self):
        for i in range(5):
            app.settings["threshold"] = 40 + i
            self.assertTrue(app.save_settings())
        self.assertEqual(self.leftovers(), [])


class WriteAbort(SettingsFiles):
    def setUp(self):
        super().setUp()
        app.settings["threshold"] = 51
        self.assertTrue(app.save_settings())
        self.before = self.path.read_bytes()
        app.settings["threshold"] = 99                                   # neuer, nicht gespeicherter Wert

    def assert_untouched(self):
        self.assertEqual(self.path.read_bytes(), self.before)           # alte Datei vollständig erhalten
        self.assertEqual(self.leftovers(), [])                           # keine halben temporären Dateien
        self.assertEqual(json.loads(self.path.read_text())["threshold"], 51)

    def test_abort_while_writing(self):
        with mock.patch("os.fsync", side_effect=OSError("Datenträger voll")), self.assertLogs("lasergun.app", "ERROR") as logs:
            self.assertFalse(app.save_settings())
        self.assertIn("Einstellungen konnten nicht gespeichert werden", "\n".join(logs.output))
        self.assert_untouched()

    def test_abort_when_replacing(self):
        with mock.patch("os.replace", side_effect=OSError("gesperrt")), self.assertLogs("lasergun.app", "ERROR"):
            self.assertFalse(app.save_settings())
        self.assert_untouched()

    def test_abort_serialising(self):
        app.settings["nicht_serialisierbar"] = object()
        with self.assertLogs("lasergun.app", "ERROR"):
            self.assertFalse(app.save_settings())
        self.assert_untouched()
        del app.settings["nicht_serialisierbar"]

    def test_next_save_after_failure_succeeds(self):
        with mock.patch("os.fsync", side_effect=OSError("kurz weg")), self.assertLogs("lasergun.app", "ERROR"):
            app.save_settings()
        self.assertTrue(app.save_settings())
        self.assertEqual(json.loads(self.path.read_text())["threshold"], 99)

    def test_short_lock_on_windows_is_retried(self):
        real = os.replace
        calls = []

        def flaky(src, dst):
            calls.append(1)
            if len(calls) <= 2:
                raise PermissionError("von anderem Prozess verwendet")
            return real(src, dst)
        with mock.patch("os.replace", flaky):
            self.assertTrue(app.save_settings())
        self.assertEqual(json.loads(self.path.read_text())["threshold"], 99)
        self.assertEqual(self.leftovers(), [])


class CorruptFile(SettingsFiles):
    def test_corrupt_file_is_logged_preserved_and_defaults_used(self):
        self.path.write_text('{"threshold": 12, "net_pw": "abc$', encoding="utf-8")                 # abgeschnitten
        with self.assertLogs("lasergun.app", "ERROR") as logs:
            s = app.load_settings()
        self.assertEqual(s, app.DEFAULTS)
        text = "\n".join(logs.output)
        self.assertIn("nicht lesbar", text)
        self.assertIn("Standardwerte", text)
        copies = self.corrupt_copies()
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_text(), '{"threshold": 12, "net_pw": "abc$')               # Original gesichert

    def test_later_save_does_not_destroy_the_preserved_copy(self):
        self.path.write_text("kaputt", encoding="utf-8")
        with self.assertLogs("lasergun.app", "ERROR"):
            app.settings.clear()
            app.settings.update(app.load_settings())
        self.assertTrue(app.save_settings())
        self.assertEqual(self.corrupt_copies()[0].read_text(), "kaputt")
        self.assertEqual(app.load_settings(), app.settings)

    def test_not_an_object_is_corrupt(self):
        for content in ("[1, 2, 3]", "42", '"text"', "null", "", "\x00\x01\x02"):
            self.path.write_text(content, encoding="utf-8")
            with self.assertLogs("lasergun.app", "ERROR"):
                self.assertEqual(app.load_settings(), app.DEFAULTS, repr(content))
        for p in self.corrupt_copies():
            p.unlink()

    def test_binary_garbage_is_corrupt(self):
        self.path.write_bytes(b"\xff\xfe\x00\xd8garbage\x80\x81")
        with self.assertLogs("lasergun.app", "ERROR"):
            self.assertEqual(app.load_settings(), app.DEFAULTS)

    def test_restores_from_backup_when_main_file_is_corrupt(self):
        app.settings.update(threshold=61, net_pw=app._pw_hash("abcd"))
        app.save_settings()
        app.settings["threshold"] = 62
        app.save_settings()                                              # .bak enthält 61
        self.path.write_text('{"threshold": 6', encoding="utf-8")        # Schreibabbruch von außen
        with self.assertLogs("lasergun.app", "WARNING") as logs:
            s = app.load_settings()
        self.assertEqual(s["threshold"], 61)
        self.assertTrue(s["net_pw"])
        self.assertIn("aus der Sicherung", "\n".join(logs.output))
        self.assertEqual(len(self.corrupt_copies()), 1)

    def test_both_corrupt(self):
        self.path.write_text("{", encoding="utf-8")
        self.bak.write_text("}", encoding="utf-8")
        with self.assertLogs("lasergun.app", "ERROR") as logs:
            self.assertEqual(app.load_settings(), app.DEFAULTS)
        self.assertIn("Auch die Sicherung", "\n".join(logs.output))

    def test_unreadable_file(self):
        self.path.mkdir()                                                # Verzeichnis statt Datei → OSError beim Lesen
        try:
            with self.assertLogs("lasergun.app", "ERROR"):
                self.assertEqual(app.load_settings(), app.DEFAULTS)
        finally:
            self.path.rmdir()
            for p in self.dir.glob("settings.json.corrupt-*"):
                if p.is_dir():
                    p.rmdir()


class ParallelWrites(SettingsFiles):
    def test_parallel_saves_leave_a_complete_valid_file(self):
        errors = []
        writers, rounds = 8, 25

        def writer(n):
            try:
                for i in range(rounds):
                    app.settings[f"key{n}"] = i
                    if not app.save_settings():
                        errors.append(("save", n, i))
            except Exception as e:  # noqa: BLE001
                errors.append(("exception", repr(e)))
        threads = [threading.Thread(target=writer, args=(n,)) for n in range(writers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(errors, [])
        data = json.loads(self.path.read_text())                         # gültiges JSON
        for n in range(writers):
            self.assertEqual(data[f"key{n}"], rounds - 1)                # letzter Wert jedes Schreibers ist enthalten
        self.assertEqual(json.loads(self.bak.read_text())["threshold"], 45)
        self.assertEqual(self.leftovers(), [])
        for n in range(writers):
            app.settings.pop(f"key{n}", None)

    def test_reader_never_sees_a_partial_file(self):
        stop = threading.Event()
        bad = []

        def reader():
            while not stop.is_set():
                if self.path.exists():
                    data, err = app._read_settings_file(self.path)
                    # Unter Windows verweigert der Austausch dem Leser kurz den Zugriff (OSError) – das ist kein
                    # unvollständiger Inhalt. Gezählt wird nur, was gelesen wurde und kein gültiges Objekt war.
                    if data is None and not err.startswith(("PermissionError", "FileNotFoundError", "OSError")):
                        bad.append(err)
        app.save_settings()
        t = threading.Thread(target=reader)
        t.start()
        try:
            for i in range(60):
                app.settings["threshold"] = 10 + i
                app.save_settings()
        finally:
            stop.set()
            t.join(5)
        self.assertEqual(bad, [])


class RoutesReportSaveErrors(SettingsFiles):
    def failing(self):
        return mock.patch("os.replace", side_effect=OSError("gesperrt"))

    def test_settings_route(self):
        with self.failing(), self.assertLogs("lasergun.app", "ERROR"):
            code, body = self.jpost("/api/settings", {"threshold": 50})
        self.assertEqual(code, 500)
        self.assertIn("Einstellungen konnten nicht gespeichert werden", body["error"])
        self.assertEqual(self.jpost("/api/settings", {"threshold": 45})[0], 200)        # danach wieder normal

    def test_net_route(self):
        with self.failing(), self.assertLogs("lasergun.app", "ERROR"):
            self.assertEqual(self.jpost("/api/net", {"enabled": True})[0], 500)

    def test_style_route(self):
        with self.failing(), self.assertLogs("lasergun.app", "ERROR"):
            self.assertEqual(self.jpost("/api/game/style", {"line": "#000000"})[0], 500)

    def test_camera_route_does_not_switch_if_not_saved(self):
        with self.failing(), self.assertLogs("lasergun.app", "ERROR"), mock.patch.object(app.cam, "switch") as sw:
            self.assertEqual(self.jpost("/api/camera", {"index": 1})[0], 500)
        sw.assert_not_called()

    def test_series_start_is_not_blocked_by_a_save_error(self):
        body = {"corners": scale_corners(), "real": 5, "sim": 25, "stage": 0, "n": 5}
        with self.failing(), self.assertLogs("lasergun.app", "ERROR"):
            code, r = self.jpost("/api/sim/start", body)
        self.assertEqual(code, 200)
        self.assertIsNotNone(self.state()["sim"])
        self.jpost("/api/sim/stop")

    def test_successful_routes_write_the_file(self):
        self.jpost("/api/settings", {"threshold": 70})
        self.assertEqual(json.loads(self.path.read_text())["threshold"], 70)
        self.jpost("/api/net", {"enabled": True, "password": "abcd"})
        self.assertIn("$", json.loads(self.path.read_text())["net_pw"])
        self.jpost("/api/settings", {"threshold": 45})


if __name__ == "__main__":
    unittest.main()
