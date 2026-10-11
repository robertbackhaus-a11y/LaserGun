# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""CAM-01 – Lebenszyklus der Kamera mit einer Mock-Kamera (keine Hardware nötig).

Die Mock-Kamera ersetzt cv2.VideoCapture und kann gültige Frames, Lesefehler, Ausnahmen und blockierende Aufrufe
simulieren. Zusätzlich wird geprüft, dass die Erkennung selbst unverändert ist (Position, Peak, Sperrzeit).
"""
import threading
import time
import unittest
from unittest import mock

import numpy as np

import camera

W, H = 128, 72
MJPG = camera.cv2.VideoWriter_fourcc(*"MJPG")
YUY2 = camera.cv2.VideoWriter_fourcc(*"YUY2")
P = camera.cv2


def blank():
    return np.zeros((H, W, 3), np.uint8)


def dot_frame(x=64, y=36, half=1):
    f = blank()
    f[y - half:y + half + 1, x - half:x + half + 1] = (0, 0, 255)           # BGR: reines Rot, 3×3 Pixel
    return f


def wait_for(pred, timeout=3.0, step=0.005):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return pred()


class World:
    """Gemeinsamer Zustand aller Mock-Kameras eines Tests (Zählung, Konkurrenz, Skript)."""

    def __init__(self, opens=True, reads=None, release_raises=False, dshow="order", get_raises=None, coerce=None):
        self.opens = opens                     # bool oder Funktion (Instanznummer) -> bool
        self.reads = reads                     # Funktion (Instanz, Lesenummer) -> (ok, frame) oder wirft
        self.release_raises = release_raises   # release() wirft nach dem Freigeben einen Fehler
        # Verhalten des Treibers beim Aushandeln des Formats (cap.set() meldet immer True):
        #   "order"  – MJPG nur, wenn das Format NACH Breite/Höhe gesetzt wurde (die gemessene USB-Kamera)
        #   "legacy" – MJPG nur, wenn das Format VOR Breite/Höhe gesetzt wurde
        #   "always" – MJPG, sobald es gesetzt wurde      "never" – nie MJPG (nur YUY2)
        self.dshow = dshow
        self.get_raises = get_raises           # Funktion (Instanznummer) -> bool: get() wirft
        self.coerce = coerce or {}             # angeforderte Größe -> tatsächlich gelieferte Größe (Treiber ersetzt den Modus)
        self.instances = []
        self.open_now = 0
        self.max_open = 0
        self.open_times = []
        self.lock = threading.Lock()

    def factory(self):
        world = self

        class FakeCap:
            def __init__(self, index=0, backend=None):
                with world.lock:
                    self.n = len(world.instances)
                    world.instances.append(self)
                    world.open_times.append(time.monotonic())
                    ok = world.opens(self.n) if callable(world.opens) else world.opens
                    self.index, self.backend, self._open, self.released, self.reads_done = index, backend, ok, False, 0
                    self.calls, self.gets = [], 0
                    if ok:
                        world.open_now += 1
                        world.max_open = max(world.max_open, world.open_now)

            def isOpened(self):
                return self._open and not self.released

            def set(self, prop, value):
                self.calls.append((prop, value))
                return True                                      # wie DirectShow: auch bei Misserfolg True

            def get(self, prop):
                self.gets += 1
                if world.get_raises and world.get_raises(self.n):
                    raise RuntimeError("get kaputt")
                last = {p: v for p, v in self.calls}
                if prop == camera.cv2.CAP_PROP_FOURCC:
                    return MJPG if self._mjpg() else YUY2
                if prop == camera.cv2.CAP_PROP_FRAME_WIDTH:
                    return self.size_now()[0]
                if prop == camera.cv2.CAP_PROP_FRAME_HEIGHT:
                    return self.size_now()[1]
                if prop == camera.cv2.CAP_PROP_FPS:
                    return last.get(prop, 0)
                return 0

            def size_now(self):
                last = {p: v for p, v in self.calls}
                size = (last.get(camera.cv2.CAP_PROP_FRAME_WIDTH, 640), last.get(camera.cv2.CAP_PROP_FRAME_HEIGHT, 480))
                return world.coerce.get(size, size)

            def _mjpg(self):
                props = [p for p, _ in self.calls]
                fc = max((i for i, p in enumerate(props) if p == camera.cv2.CAP_PROP_FOURCC), default=None)
                size = max((i for i, p in enumerate(props) if p in (camera.cv2.CAP_PROP_FRAME_WIDTH, camera.cv2.CAP_PROP_FRAME_HEIGHT)), default=None)
                if fc is None or world.dshow == "never":
                    return False
                if world.dshow == "always":
                    return True
                if world.dshow == "order":
                    return size is None or fc > size
                return size is None or fc < size                  # "legacy"

            def release(self):
                with world.lock:
                    if self._open and not self.released:
                        world.open_now -= 1
                    self.released = True
                if world.release_raises:
                    raise OSError("Gerät weg")

            def read(self):
                time.sleep(0.002)
                self.reads_done += 1
                if world.reads is None:
                    return True, blank()
                return world.reads(self, self.reads_done)

        return FakeCap


class CameraCase(unittest.TestCase):
    def make(self, world, size=(W, H), **kw):
        cam = camera.Camera(0, width=size[0], height=size[1], **kw)
        cam.warmup_timeout = 1.0
        cam.open_retry = (0.02, 0.05)
        cam.crash_backoff = (0.05, 0.2)
        cam.join_timeout = 1.0
        patcher = mock.patch.object(camera.cv2, "VideoCapture", world.factory())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(cam.stop)
        return cam


class Lifecycle(CameraCase):
    def test_normal_operation_delivers_frames_and_releases_on_stop(self):
        world = World()
        cam = self.make(world)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok and cam.get_frame() is not None))
        self.assertIsNotNone(cam.get_jpeg())
        self.assertEqual(cam.size, (W, H))
        self.assertTrue(cam.stop())
        self.assertTrue(world.instances[0].released)
        self.assertEqual(world.open_now, 0)
        self.assertEqual(set(cam.status()), {"ok", "error", "fps", "noise", "last_peak", "w", "h", "index", "reconnects", "device", "format", "note"})

    def test_second_start_while_running_is_ignored(self):
        world = World()
        cam = self.make(world)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok))
        thread = cam._thread
        with self.assertLogs("lasergun.cam", "WARNING"):
            cam.start()
        self.assertIs(cam._thread, thread)
        time.sleep(0.05)
        self.assertEqual(len(world.instances), 1)

    def test_switch_reopens_with_new_index_and_clears_frame(self):
        world = World()
        cam = self.make(world)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok))
        cam.switch(3)
        self.assertEqual(cam.index, 3)
        self.assertTrue(wait_for(lambda: cam.ok and len(world.instances) >= 2))
        self.assertTrue(world.instances[0].released)
        self.assertEqual(world.instances[1].index, 3)
        self.assertEqual(world.max_open, 1)

    def test_resolver_error_is_logged_and_does_not_stop_the_camera(self):
        world = World()
        cam = self.make(world, resolver=mock.Mock(side_effect=RuntimeError("kaputt")))
        with self.assertLogs("lasergun.cam", "WARNING") as logs:
            cam.start()
            self.assertTrue(wait_for(lambda: cam.ok))
        self.assertTrue(any("Geräteauflösung fehlgeschlagen" in m for m in logs.output))


class FailureHandling(CameraCase):
    def test_exception_in_read_releases_logs_and_reconnects(self):
        def reads(inst, n):
            if inst.n == 0 and n > 6:
                raise RuntimeError("Treiberfehler")
            return True, blank()
        world = World(reads=reads)
        cam = self.make(world)
        with self.assertLogs("lasergun.cam", "ERROR") as logs:
            cam.start()
            self.assertTrue(wait_for(lambda: len(world.instances) >= 2 and cam.ok))
        self.assertTrue(world.instances[0].released)
        self.assertEqual(cam.crashes, 1)
        text = "\n".join(logs.output)
        self.assertIn("unerwarteter Fehler", text)
        self.assertIn("RuntimeError", text)
        self.assertIn("Traceback", text)                         # Stacktrace wurde protokolliert
        self.assertEqual(world.max_open, 1)

    def test_status_shows_error_while_waiting_to_reconnect(self):
        def reads(inst, n):
            if n > 4:
                raise ValueError("kaputtes Bild")
            return True, blank()
        world = World(reads=reads)
        cam = self.make(world)
        cam.crash_backoff = (0.5, 0.5)
        with self.assertLogs("lasergun.cam", "ERROR"):
            cam.start()
            self.assertTrue(wait_for(lambda: cam.crashes >= 1 and not cam.ok))
        self.assertIn("Kamerafehler (ValueError: kaputtes Bild)", cam.error)
        self.assertTrue(world.instances[0].released)

    def test_repeated_crashes_back_off_instead_of_spinning(self):
        def reads(inst, n):
            if n > 3:
                raise RuntimeError("sofort kaputt")
            return True, blank()
        world = World(reads=reads)
        cam = self.make(world)
        cam.crash_backoff = (0.05, 0.2)
        with self.assertLogs("lasergun.cam", "ERROR"):
            cam.start()
            time.sleep(1.2)
            cam.stop()
        n = len(world.instances)
        self.assertGreaterEqual(n, 4)
        self.assertLessEqual(n, 12)                              # 1,2 s mit 0,05/0,1/0,2/0,2 … ≈ 7 Versuche, nicht Hunderte
        gaps = [b - a for a, b in zip(world.open_times, world.open_times[1:])]
        self.assertGreater(gaps[2], gaps[0])                      # Pause wächst
        self.assertEqual(world.open_now, 0)
        self.assertEqual(sum(1 for i in world.instances if not i.released), 0)

    def test_open_failure_retries_with_pause(self):
        world = World(opens=lambda n: n >= 6)                     # die ersten Versuche (je 2 Instanzen) scheitern
        cam = self.make(world)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok, timeout=3))
        self.assertTrue(all(i.released for i in world.instances[:-1]))

    def test_never_opened_camera_reports_hint_and_keeps_trying(self):
        world = World(opens=False)
        cam = self.make(world)
        cam.start()
        self.assertTrue(wait_for(lambda: len(world.instances) >= 6))
        self.assertFalse(cam.ok)
        self.assertIn("startet nicht", cam.error)
        self.assertIn("Neuer Versuch läuft automatisch", cam.error)

    def test_stall_triggers_reconnect(self):
        def reads(inst, n):
            if inst.n == 0 and n > 8:
                return False, None
            return True, blank()
        world = World(reads=reads)
        cam = self.make(world)
        cam.stall_s = 0.1
        with self.assertLogs("lasergun.cam", "WARNING"):
            cam.start()
            self.assertTrue(wait_for(lambda: cam.reconnects >= 1 and len(world.instances) >= 2 and cam.ok, timeout=4))
        self.assertTrue(world.instances[0].released)

    def test_on_open_error_is_logged_not_swallowed(self):
        world = World()
        cam = self.make(world, on_open=mock.Mock(side_effect=RuntimeError("Belichtung kaputt")))
        with self.assertLogs("lasergun.cam", "ERROR") as logs:
            cam.start()
            self.assertTrue(wait_for(lambda: cam.ok))
            time.sleep(0.05)
        self.assertIn("on_open-Fehler", "\n".join(logs.output))
        self.assertTrue(cam.ok)

    def test_release_error_is_logged_and_does_not_break_the_thread(self):
        def reads(inst, n):
            if inst.n == 0 and n > 5:
                raise RuntimeError("Treiberfehler")
            return True, blank()
        world = World(reads=reads, release_raises=True)
        cam = self.make(world)
        with self.assertLogs("lasergun.cam", "ERROR") as logs:
            cam.start()
            self.assertTrue(wait_for(lambda: len(world.instances) >= 2 and cam.ok, timeout=3))
        self.assertIn("Freigabe der Kamera fehlgeschlagen", "\n".join(logs.output))


class InitOrder(CameraCase):
    """Windows/DirectShow: Auflösung vor Format, Rückprüfung, genau ein Ersatzversuch (gemessen: sonst 4,2 statt 30 fps)."""

    def run_camera(self, world, platform="win32", **kw):
        cam = self.make(world, **kw)
        p = mock.patch.object(camera.sys, "platform", platform)
        p.start()
        self.addCleanup(p.stop)
        return cam

    def settle(self, cam, world, n=1):
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok and len(world.instances) >= n and cam.mode is not None, timeout=3))

    def test_windows_sets_size_and_rate_before_the_format(self):
        world = World()
        cam = self.run_camera(world)
        with self.assertLogs("lasergun.cam", "INFO") as logs:
            self.settle(cam, world)
        self.assertEqual(world.instances[0].calls,
                         [(P.CAP_PROP_FRAME_WIDTH, W), (P.CAP_PROP_FRAME_HEIGHT, H), (P.CAP_PROP_FPS, 30), (P.CAP_PROP_FOURCC, MJPG)])
        self.assertEqual(len(world.instances), 1)
        text = "\n".join(logs.output)
        self.assertIn("Versuch 1 (Breite→Höhe→Bildrate→MJPG)", text)
        self.assertIn("ausgehandelt MJPG 128x72@30 → MJPG erreicht", text)

    def test_negotiated_values_are_read_back_and_published(self):
        world = World()
        cam = self.run_camera(world)
        self.settle(cam, world)
        self.assertEqual({k: cam.mode[k] for k in ("ok", "fourcc", "w", "h", "fps", "reihenfolge")},
                         {"ok": True, "fourcc": "MJPG", "w": W, "h": H, "fps": 30.0, "reihenfolge": "Breite→Höhe→Bildrate→MJPG"})
        self.assertEqual(len(cam.mode["attempts"]), 1)
        self.assertGreaterEqual(world.instances[0].gets, 4)                   # Format, Breite, Höhe, Bildrate

    def test_set_return_values_do_not_count_as_success(self):
        world = World(dshow="never")                                          # set() meldet True, Format bleibt YUY2
        cam = self.run_camera(world)
        with self.assertLogs("lasergun.cam", "WARNING"):
            self.settle(cam, world, n=2)
        self.assertFalse(cam.mode["ok"])
        self.assertEqual(cam.mode["fourcc"], "YUY2")

    def test_exactly_one_alternative_attempt_with_the_previous_order(self):
        world = World(dshow="legacy")                                         # Kamera, die das Format zuerst braucht
        cam = self.run_camera(world)
        with self.assertLogs("lasergun.cam", "INFO") as logs:
            self.settle(cam, world, n=2)
        time.sleep(0.1)
        self.assertEqual(len(world.instances), 2)                             # kein dritter Versuch
        first, second = world.instances
        self.assertEqual([p for p, _ in first.calls], [P.CAP_PROP_FRAME_WIDTH, P.CAP_PROP_FRAME_HEIGHT, P.CAP_PROP_FPS, P.CAP_PROP_FOURCC])
        self.assertEqual([p for p, _ in second.calls], [P.CAP_PROP_FOURCC, P.CAP_PROP_FPS, P.CAP_PROP_FRAME_WIDTH, P.CAP_PROP_FRAME_HEIGHT])
        self.assertTrue(first.released)                                       # Gerät vor dem zweiten Versuch frei
        self.assertEqual(world.max_open, 1)                                   # nie zwei Handles gleichzeitig
        self.assertTrue(cam.mode["ok"])
        self.assertEqual([a["mjpg"] for a in cam.mode["attempts"]], [False, True])
        text = "\n".join(logs.output)
        self.assertIn("Versuch 1 (Breite→Höhe→Bildrate→MJPG)", text)
        self.assertIn("MJPG nicht erreicht", text)
        self.assertIn("Versuch 2 (MJPG→Bildrate→Breite→Höhe)", text)
        self.assertIn("MJPG erreicht", text)

    def test_camera_without_mjpg_keeps_running_with_a_clear_diagnosis(self):
        world = World(dshow="never")
        cam = self.run_camera(world)
        with self.assertLogs("lasergun.cam", "WARNING") as logs, mock.patch("builtins.print") as pr:
            self.settle(cam, world, n=2)
            time.sleep(0.1)
        self.assertEqual(len(world.instances), 2)                             # genau zwei Versuche, keine Schleife
        self.assertTrue(cam.ok)                                               # Fallback-Betrieb wie bisher
        self.assertIsNotNone(cam.get_frame())
        self.assertEqual(cam.mode["ok"], False)
        self.assertEqual(len(cam.mode["attempts"]), 2)
        text = "\n".join(logs.output)
        self.assertIn("liefert kein MJPG, sondern YUY2", text)
        self.assertIn("anderen USB-Port", text)
        self.assertTrue(any("liefert kein MJPG" in str(c) for c in pr.call_args_list))
        self.assertEqual(world.instances[0].released, True)
        self.assertEqual(world.max_open, 1)

    def test_reopen_failure_in_second_attempt_releases_and_retries(self):
        # Instanzen 1 und 2 (Wiederöffnen für Versuch 2, inklusive Standard-Backend) scheitern; danach klappt es wieder
        world = World(dshow="legacy", opens=lambda n: n not in (1, 2))
        cam = self.run_camera(world)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok and len(world.instances) >= 5, timeout=4))
        self.assertTrue(world.instances[0].released)
        self.assertEqual(world.max_open, 1)
        cam.stop()
        self.assertEqual(world.open_now, 0)                                   # nichts bleibt offen

    def test_console_that_cannot_print_the_warning_does_not_break_the_camera(self):
        world = World(dshow="never")
        cam = self.run_camera(world)
        err = UnicodeEncodeError("cp850", "x", 0, 1, "kein Zeichen")
        with self.assertLogs("lasergun.cam", "WARNING") as logs, mock.patch("builtins.print", side_effect=err):
            self.settle(cam, world, n=2)
        self.assertTrue(cam.ok)
        self.assertEqual(cam.crashes, 0)
        self.assertIn("liefert kein MJPG", "\n".join(logs.output))

    def test_error_while_reading_back_releases_the_device_and_recovers(self):
        world = World(get_raises=lambda n: n == 0)
        cam = self.run_camera(world)
        with self.assertLogs("lasergun.cam", "ERROR") as logs:
            cam.start()
            self.assertTrue(wait_for(lambda: cam.ok and len(world.instances) >= 2, timeout=3))
        self.assertTrue(world.instances[0].released)
        self.assertIn("unerwarteter Fehler", "\n".join(logs.output))
        self.assertEqual(world.max_open, 1)

    def test_linux_is_unchanged(self):
        world = World()
        cam = self.run_camera(world, platform="linux")
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok))
        inst = world.instances[0]
        self.assertEqual([p for p, _ in inst.calls], [P.CAP_PROP_FOURCC, P.CAP_PROP_FPS, P.CAP_PROP_FRAME_WIDTH, P.CAP_PROP_FRAME_HEIGHT])
        self.assertEqual(len(world.instances), 1)                             # kein Zusatzversuch
        self.assertIsNone(cam.mode["ok"])                                     # Modus wird nur gelesen, nicht bewertet
        self.assertEqual(len(world.instances), 1)

    def test_macos_is_unchanged(self):
        world = World()
        cam = self.run_camera(world, platform="darwin")
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok))
        inst = world.instances[0]
        self.assertEqual([p for p, _ in inst.calls], [P.CAP_PROP_FRAME_WIDTH, P.CAP_PROP_FRAME_HEIGHT])
        self.assertEqual(len(world.instances), 1)
        self.assertIsNone(cam.mode["ok"])

    def test_status_structure_is_unchanged(self):
        world = World()
        cam = self.run_camera(world)
        self.settle(cam, world)
        self.assertEqual(set(cam.status()), {"ok", "error", "fps", "noise", "last_peak", "w", "h", "index", "reconnects", "device", "format", "note"})


class DiagnosisPage(unittest.TestCase):
    def test_diag_shows_the_camera_mode(self):
        import app
        from tests.apicase import ApiCase  # noqa: F401  (stellt dieselbe Umgebung sicher)
        c = app.app.test_client()
        old = app.cam.mode
        try:
            app.cam.mode = None
            self.assertIn("Kameramodus: nicht ermittelt", c.get("/diag").get_data(as_text=True))
            app.cam.mode = {"ok": False, "fourcc": "YUY2", "w": 1280, "h": 720, "fps": 30.0}
            text = c.get("/diag").get_data(as_text=True)
            self.assertIn("Kameramodus:", text)
            self.assertIn('"fourcc": "YUY2"', text)
        finally:
            app.cam.mode = old


class FpsMeterTests(unittest.TestCase):
    """Bildrate aus echten Frame-Zeitpunkten (keine Kamera nötig)."""

    def feed(self, times, **kw):
        m = camera.FpsMeter(**kw)
        for t in times:
            m.add(t)
        return m

    def test_exact_rate_from_timestamps(self):
        self.assertAlmostEqual(self.feed([i / 30.0 for i in range(31)]).fps(), 30.0, places=6)
        self.assertAlmostEqual(self.feed([i / 7.0 for i in range(15)]).fps(), 7.0, places=6)

    def test_needs_a_minimum_of_frames(self):
        self.assertEqual(self.feed([0.0, 0.1, 0.2, 0.3]).fps(), 0.0)
        self.assertAlmostEqual(self.feed([0.0, 0.1, 0.2, 0.3, 0.4]).fps(), 10.0, places=6)

    def test_irregular_intervals_use_the_real_times(self):
        self.assertAlmostEqual(self.feed([0.0, 0.1, 0.2, 0.3, 1.3]).fps(), 4 / 1.3, places=6)

    def test_window_follows_a_rate_change(self):
        times = [i / 30.0 for i in range(91)] + [3.0 + (i + 1) / 10.0 for i in range(30)]       # 3 s mit 30 fps, dann 10 fps
        self.assertAlmostEqual(self.feed(times).fps(), 10.0, places=6)

    def test_very_slow_camera_is_still_measured(self):
        self.assertAlmostEqual(self.feed([0, 2, 4, 6, 8]).fps(), 0.5, places=6)

    def test_reset_and_degenerate_input(self):
        m = self.feed([0.0, 0.1, 0.2, 0.3, 0.4])
        m.reset()
        self.assertEqual(m.fps(), 0.0)
        self.assertEqual(self.feed([1.0] * 6).fps(), 0.0)                                       # keine Zeitspanne


class MeasuredRate(CameraCase):
    """Anzeige: Bildrate aus gelesenen Frames, Format aus dem Kameramodus, Hinweis bei weniger als 10 fps."""

    def slow(self, seconds):
        def reads(inst, n):
            time.sleep(seconds)
            return True, blank()
        return World(reads=reads)

    def test_rate_comes_from_real_frame_times(self):
        world = self.slow(0.03)
        cam = self.make(world)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.fps > 0, timeout=4))
        time.sleep(0.5)
        self.assertGreater(cam.fps, 20)
        self.assertLess(cam.fps, 40)

    def test_rate_is_not_taken_from_the_driver_property(self):
        world = self.slow(0.14)                                              # ca. 7 fps tatsächlich
        cam = self.make(world)
        cam.start()
        self.assertTrue(wait_for(lambda: 0 < cam.fps < 10, timeout=6))
        self.assertEqual(cam.mode["fps"], 30.0)                              # Treiber meldet angefordert 30, geliefert wird weniger
        self.assertLess(cam.status()["fps"], 10)

    def test_note_below_ten_fps(self):
        world = self.slow(0.14)
        cam = self.make(world)
        cam.start()
        self.assertTrue(wait_for(lambda: "Nur" in cam.status()["note"], timeout=6))
        note = cam.status()["note"]
        self.assertIn("fps", note)
        self.assertIn("Treffererkennung", note)
        self.assertEqual((cam.threshold, cam.min_area, cam.cooldown, cam.req), (45, 3, 0.25, (W, H, 30)))   # nichts verstellt

    def test_no_note_at_normal_rate(self):
        world = self.slow(0.03)
        cam = self.make(world)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.fps > 0, timeout=4))
        time.sleep(0.5)
        self.assertEqual(cam.status()["note"], "")

    def test_rate_resets_when_frames_stop(self):
        def reads(inst, n):
            if inst.n == 0 and n > 15:
                return False, None
            return True, blank()
        world = World(reads=reads)
        cam = self.make(world)
        cam.stall_s = 0.1
        cam.start()
        self.assertTrue(wait_for(lambda: cam.fps > 0, timeout=3))
        self.assertTrue(wait_for(lambda: not cam.ok, timeout=3))
        self.assertEqual(cam.fps, 0.0)                                       # keine veraltete Rate

    def test_status_reports_format_on_windows(self):
        world = World()
        cam = self.make(world)
        p = mock.patch.object(camera.sys, "platform", "win32")
        p.start()
        self.addCleanup(p.stop)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok and cam.status()["format"]))
        st = cam.status()
        self.assertEqual((st["format"], st["w"], st["h"]), ("MJPG", W, H))

    def test_status_reports_format_elsewhere_by_reading_only(self):
        for platform in ("linux", "darwin"):
            world = World()
            cam = self.make(world)
            p = mock.patch.object(camera.sys, "platform", platform)
            p.start()
            self.addCleanup(p.stop)
            cam.start()
            self.assertTrue(wait_for(lambda: cam.ok and cam.status()["format"]), platform)
            self.assertIn(cam.status()["format"], ("MJPG", "YUY2"))
            self.assertIsNone(cam.mode["ok"])
            self.assertEqual(len(world.instances), 1)
            cam.stop()

    def test_unknown_format_is_empty(self):
        world = World()
        cam = self.make(world)
        cam.mode = {"ok": None, "fourcc": "?", "w": 1, "h": 1, "fps": 0}
        self.assertEqual(cam.status()["format"], "")

    def test_status_refreshes_after_switch_and_reconnect(self):
        world = World()
        cam = self.make(world)
        p = mock.patch.object(camera.sys, "platform", "win32")
        p.start()
        self.addCleanup(p.stop)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok and cam.status()["format"] == "MJPG"))
        world.dshow = "never"                                                # neue Kamera liefert nur noch YUY2
        with self.assertLogs("lasergun.cam", "WARNING"):
            cam.switch(1)
            self.assertTrue(wait_for(lambda: cam.ok and cam.status()["format"] == "YUY2", timeout=4))
        st = cam.status()
        self.assertEqual((st["index"], st["format"]), (1, "YUY2"))
        self.assertIn("Kein MJPG", st["note"])


class Resolution(CameraCase):
    """Wählbare Auflösung: gewünschte, abweichend gelieferte und nicht unterstützte Größen (Mock-Kamera)."""

    @staticmethod
    def frames(inst, n):
        w, h = inst.size_now()
        return True, np.zeros((h, w, 3), np.uint8)

    def windows(self):
        p = mock.patch.object(camera.sys, "platform", "win32")
        p.start()
        self.addCleanup(p.stop)

    def settle(self, cam):
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok and cam.mode is not None and cam.status()["format"], timeout=4))

    def test_requested_resolution_is_negotiated_and_reported(self):
        self.windows()
        for size in ((640, 480), (1280, 720), (1920, 1080)):
            world = World(reads=self.frames)
            cam = self.make(world, size=size)
            self.settle(cam)
            st = cam.status()
            self.assertEqual((st["w"], st["h"], st["format"]), (size[0], size[1], "MJPG"), size)
            self.assertEqual({k: cam.mode[k] for k in ("ok", "fourcc", "w", "h")},
                             {"ok": True, "fourcc": "MJPG", "w": size[0], "h": size[1]}, size)
            self.assertEqual(st["note"], "", size)
            calls = dict(world.instances[0].calls)
            self.assertEqual((calls[P.CAP_PROP_FRAME_WIDTH], calls[P.CAP_PROP_FRAME_HEIGHT]), size)
            cam.stop()

    def test_delivered_resolution_differs_from_the_requested_one(self):
        self.windows()
        world = World(reads=self.frames, coerce={(1920, 1080): (1280, 720)})        # Treiber ersetzt 1080p durch 720p
        cam = self.make(world, size=(1920, 1080))
        with self.assertLogs("lasergun.cam", "WARNING") as logs:
            self.settle(cam)
        st = cam.status()
        self.assertEqual((st["w"], st["h"]), (1280, 720))                           # tatsächlich gelieferte Größe
        self.assertEqual((cam.mode["w"], cam.mode["h"]), (1280, 720))
        self.assertTrue(cam.ok)
        self.assertEqual(st["note"], "Angefordert 1920×1080, die Kamera liefert 1280×720.")
        self.assertIn("liefert 1280x720 statt der angeforderten 1920x1080", "\n".join(logs.output))
        self.assertEqual(len(world.instances), 1)                                   # MJPG erreicht, kein Ersatzversuch

    def test_unsupported_resolution_and_no_mjpg_still_runs(self):
        self.windows()
        world = World(reads=self.frames, dshow="never", coerce={(1920, 1080): (640, 480)})
        cam = self.make(world, size=(1920, 1080))
        with self.assertLogs("lasergun.cam", "WARNING"), mock.patch("builtins.print"):
            cam.start()
            self.assertTrue(wait_for(lambda: cam.ok and len(world.instances) >= 2 and cam.status()["w"] == 640, timeout=4))
        st = cam.status()
        self.assertEqual((st["w"], st["h"], st["format"]), (640, 480, "YUY2"))     # Kamera wird nicht ausgeschlossen
        self.assertIn("Angefordert 1920×1080, die Kamera liefert 640×480.", st["note"])
        self.assertIn("Kein MJPG (YUY2)", st["note"])
        self.assertEqual(len(world.instances), 2)                                   # genau ein Ersatzversuch
        self.assertEqual(world.max_open, 1)

    def test_set_resolution_applies_after_switch(self):
        self.windows()
        world = World(reads=self.frames)
        cam = self.make(world, size=(1280, 720))
        self.settle(cam)
        cam.set_resolution(640, 480)
        self.assertEqual(cam.req, (640, 480, 30))
        cam.switch(0)
        self.assertTrue(wait_for(lambda: cam.ok and cam.status()["w"] == 640 and len(world.instances) >= 2, timeout=4))
        calls = dict(world.instances[-1].calls)
        self.assertEqual((calls[P.CAP_PROP_FRAME_WIDTH], calls[P.CAP_PROP_FRAME_HEIGHT]), (640, 480))
        self.assertEqual(cam.status()["note"], "")                                  # gewünscht = geliefert
        self.assertTrue(world.instances[0].released)

    def test_reconnect_keeps_the_requested_resolution(self):
        self.windows()

        def reads(inst, n):
            if inst.n == 0 and n > 12:
                return False, None
            return self.frames(inst, n)
        world = World(reads=reads)
        cam = self.make(world, size=(640, 480))
        cam.stall_s = 0.1
        cam.start()
        with self.assertLogs("lasergun.cam", "WARNING"):
            self.assertTrue(wait_for(lambda: cam.reconnects >= 1 and cam.ok and len(world.instances) >= 2, timeout=5))
        for inst in world.instances[:2]:
            calls = dict(inst.calls)
            self.assertEqual((calls[P.CAP_PROP_FRAME_WIDTH], calls[P.CAP_PROP_FRAME_HEIGHT]), (640, 480))
        self.assertEqual((cam.status()["w"], cam.status()["h"], cam.status()["format"]), (640, 480, "MJPG"))

    def test_other_platforms_request_the_chosen_size_too(self):
        for platform in ("linux", "darwin"):
            world = World(reads=self.frames)
            cam = self.make(world, size=(640, 480))
            p = mock.patch.object(camera.sys, "platform", platform)
            p.start()
            self.addCleanup(p.stop)
            cam.start()
            self.assertTrue(wait_for(lambda: cam.ok and cam.status()["w"] == 640), platform)
            calls = dict(world.instances[0].calls)
            self.assertEqual((calls[P.CAP_PROP_FRAME_WIDTH], calls[P.CAP_PROP_FRAME_HEIGHT]), (640, 480), platform)
            cam.stop()


class StopTimeout(CameraCase):
    def test_hanging_read_never_leads_to_two_open_handles(self):
        gate = threading.Event()

        def reads(inst, n):
            if inst.n == 0 and n > 5:
                gate.wait(5)                                     # read() hängt
            return True, blank()
        world = World(reads=reads)
        cam = self.make(world)
        cam.join_timeout = 0.1
        self.addCleanup(gate.set)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok and world.instances[0].reads_done > 5))
        with self.assertLogs("lasergun.cam", "WARNING"):
            self.assertFalse(cam.stop())                          # Thread reagiert nicht
            cam.switch(1)                                        # darf kein zweites Mal öffnen, solange der alte hängt
            time.sleep(0.4)
        self.assertEqual(len(world.instances), 1)
        self.assertIn("freigegeben", cam.error)
        self.assertFalse(cam.ok)
        gate.set()                                               # alter Thread kommt frei → neuer öffnet erst jetzt
        self.assertTrue(wait_for(lambda: cam.ok and len(world.instances) == 2, timeout=3))
        self.assertTrue(world.instances[0].released)
        self.assertEqual(world.instances[1].index, 1)
        self.assertEqual(world.max_open, 1)

    def test_stop_of_waiting_thread_ends_it(self):
        gate = threading.Event()

        def reads(inst, n):
            if n > 5:
                gate.wait(5)
            return True, blank()
        world = World(reads=reads)
        cam = self.make(world)
        cam.join_timeout = 0.05
        self.addCleanup(gate.set)
        cam.start()
        self.assertTrue(wait_for(lambda: cam.ok and world.instances[0].reads_done > 5))
        cam.stop()
        cam.start()                                              # wartet auf den hängenden Vorgänger
        waiting = cam._thread
        time.sleep(0.1)
        cam.stop()                                               # …und lässt sich währenddessen wieder stoppen
        waiting.join(1.0)
        self.assertFalse(waiting.is_alive())
        self.assertEqual(len(world.instances), 1)


class DetectionUnchanged(CameraCase):
    """Die Rot-Differenz-Erkennung, der Schwerpunkt und die Sperrzeit müssen unverändert bleiben."""

    def run_frames(self, frames, cooldown=0.25, **kw):
        seq = iter(frames)
        hits = []

        def reads(inst, n):
            try:
                return True, next(seq)
            except StopIteration:
                return True, blank()
        world = World(reads=reads)
        cam = self.make(world, on_hit=lambda x, y, p: hits.append((x, y, p)), **kw)
        cam.cooldown = cooldown
        cam.start()
        wait_for(lambda: world.instances and world.instances[0].reads_done > len(frames) + 10, timeout=5)
        cam.stop()
        return cam, hits

    def test_single_dot_is_reported_at_pixel_index_over_width(self):
        # Warm-up verbraucht 3 Frames; danach Hintergrund, Punkt, Hintergrund
        frames = [blank()] * 8 + [dot_frame(64, 36)] + [blank()] * 5
        cam, hits = self.run_frames(frames)
        self.assertEqual(len(hits), 1)
        x, y, peak = hits[0]
        self.assertEqual((x, y), (64 / W, 36 / H))              # 2.0.1: Pixelindex / Breite (kein +0,5-Pixel-Versatz)
        self.assertEqual(peak, 255)
        self.assertEqual(cam.last_peak, 255)

    def test_position_follows_the_dot(self):
        frames = [blank()] * 8 + [dot_frame(20, 10)] + [blank()] * 5
        _, hits = self.run_frames(frames)
        self.assertEqual(hits[0][:2], (20 / W, 10 / H))

    def test_second_dot_inside_cooldown_is_suppressed(self):
        frames = [blank()] * 8 + [dot_frame(30, 30)] + [blank()] * 3 + [dot_frame(90, 40)] + [blank()] * 5
        _, hits = self.run_frames(frames, cooldown=0.25)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][:2], (30 / W, 30 / H))

    def test_second_dot_after_cooldown_is_reported(self):
        frames = [blank()] * 8 + [dot_frame(30, 30)] + [blank()] * 3 + [dot_frame(90, 40)] + [blank()] * 5
        _, hits = self.run_frames(frames, cooldown=0.0)
        self.assertEqual([h[:2] for h in hits], [(30 / W, 30 / H), (90 / W, 40 / H)])

    def test_dot_below_threshold_is_ignored(self):
        f = blank()
        f[35:38, 63:66] = (0, 0, 30)                              # zu schwach (Peak 30 < 45)
        _, hits = self.run_frames([blank()] * 8 + [f] + [blank()] * 5)
        self.assertEqual(hits, [])

    def test_single_hot_pixel_is_ignored_by_min_area(self):
        f = blank()
        f[36, 64] = (0, 0, 255)
        _, hits = self.run_frames([blank()] * 8 + [f] + [blank()] * 5)
        self.assertEqual(hits, [])

    def test_persistent_dot_is_reported_once(self):
        frames = [blank()] * 8 + [dot_frame()] * 6 + [blank()] * 3
        _, hits = self.run_frames(frames, cooldown=0.0)
        self.assertEqual(len(hits), 1)

    def test_larger_blob_wins_over_smaller_brighter_one(self):
        # 2.0.1-Verhalten (Phase 3), weiterhin gültig im Modus "classic" (Rückfall): der flächengrößte Blob wird gemeldet
        f = blank()
        f[10:20, 10:20] = (0, 0, 120)                             # groß, mäßig hell
        f[50:53, 100:103] = (0, 0, 255)                           # klein, hell
        _, hits = self.run_frames([blank()] * 8 + [f] + [blank()] * 5, detector="classic")
        x, y, _ = hits[0]
        self.assertAlmostEqual(x, 14.5 / W, places=2)
        self.assertAlmostEqual(y, 14.5 / H, places=2)

    def test_oversized_blob_is_skipped_in_robust_mode(self):
        # 2.2.0 (CV-09): der ausgedehnte Bereich ist kein Laserpunkt, der kleine helle Punkt wird gemeldet
        f = blank()
        f[10:20, 10:20] = (0, 0, 120)
        f[50:53, 100:103] = (0, 0, 255)
        _, hits = self.run_frames([blank()] * 8 + [f] + [blank()] * 5)
        self.assertEqual(len(hits), 1)
        self.assertAlmostEqual(hits[0][0], 101 / W, places=2)
        self.assertAlmostEqual(hits[0][1], 51 / H, places=2)

    def test_saturated_white_dot_is_reported_through_the_camera_thread(self):
        f = blank()
        f[35:38, 63:66] = (255, 255, 255)
        cam, hits = self.run_frames([blank()] * 8 + [f] + [blank()] * 5)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][:2], (64 / W, 36 / H))
        self.assertEqual(cam.last_peak, hits[0][2])
        _, classic_hits = self.run_frames([blank()] * 8 + [f] + [blank()] * 5, detector="classic")
        self.assertEqual(classic_hits, [])                        # das bisherige Verfahren sieht ihn nicht

    def test_cooldown_applies_to_the_brightness_path_too(self):
        f1, f2 = blank(), blank()
        f1[35:38, 63:66] = (255, 255, 255)
        f2[10:13, 20:23] = (255, 255, 255)
        frames = [blank()] * 8 + [f1] + [blank()] * 3 + [f2] + [blank()] * 5
        self.assertEqual(len(self.run_frames(frames, cooldown=0.25)[1]), 1)
        self.assertEqual(len(self.run_frames(frames, cooldown=0.0)[1]), 2)

    def test_callback_error_is_logged_and_capture_continues(self):
        frames = [blank()] * 8 + [dot_frame()] + [blank()] * 5
        calls = []

        def boom(x, y, p):
            calls.append(1)
            raise RuntimeError("Speichern fehlgeschlagen")
        seq = iter(frames)
        world = World(reads=lambda inst, n: (True, next(seq, blank())))
        cam = self.make(world, on_hit=boom)
        with self.assertLogs("lasergun.cam", "ERROR") as logs:
            cam.start()
            wait_for(lambda: calls and world.instances[0].reads_done > len(frames) + 5)
            time.sleep(0.05)
        self.assertEqual(len(calls), 1)
        self.assertIn("on_hit-Fehler", "\n".join(logs.output))
        self.assertTrue(cam.ok)                                  # kein Absturz des Threads
        self.assertEqual(cam.crashes, 0)
        self.assertEqual(len(world.instances), 1)


if __name__ == "__main__":
    unittest.main()
