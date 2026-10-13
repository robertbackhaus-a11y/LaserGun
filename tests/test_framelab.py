# Copyright (C) 2026 Robert Backhaus
# SPDX-License-Identifier: GPL-3.0-or-later
"""framelab.py: Aufzeichnung unveränderter Frames, Wiedergabe mit allen Erkennungsarten, Kennzahlen, Kommandozeile.

Die Bildfolgen sind SYNTHETISCH (tests/scenes.py) bzw. einfarbige Testbilder; echte Webcam-Aufnahmen sind nicht Teil der Tests."""
import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

import camera
import framelab
from tests import scenes
from tests.test_camera import CameraCase, World, wait_for, H, W, dot_frame


def record(folder, sc, meta=None):
    rec = framelab.Recorder(folder, meta or {"settings": {"threshold": 45, "min_area": 3, "cooldown_ms": 250}})
    for f, t in zip(sc.frames, sc.times()):
        while rec._q.full():                                     # wie eine langsame Kamera: nie Bilder verlieren
            time.sleep(0.005)
        assert rec.add(f, t)
    rec.close()
    return rec


class Scene640(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sc = scenes.white_dots((640, 480), scenes.BACKGROUNDS["weiße Scheibe"])
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name) / "aufnahme"
        cls.rec = record(cls.dir, cls.sc)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class RecorderTests(Scene640):
    def test_frames_are_stored_losslessly_with_monotonic_times(self):
        meta, entries = framelab.load(self.dir)
        self.assertEqual(len(entries), len(self.sc.frames))
        self.assertEqual(meta["frames"], len(entries))
        self.assertEqual(meta["dropped"], 0)
        times = [e["t"] for e in entries]
        self.assertEqual(times, sorted(times))
        self.assertEqual(len(set(times)), len(times))
        self.assertEqual([e["i"] for e in entries], list(range(len(entries))))
        for e, orig in zip(entries, self.sc.frames):
            self.assertTrue(np.array_equal(cv2.imread(str(self.dir / e["file"])), orig), e["file"])        # Pixel für Pixel gleich
        self.assertAlmostEqual(meta["duration_s"], times[-1] - times[0], places=3)

    def test_meta_keeps_the_given_camera_settings(self):
        meta, _ = framelab.load(self.dir)
        self.assertEqual(meta["settings"]["threshold"], 45)

    def test_refuses_to_overwrite_an_existing_recording(self):
        with self.assertRaises(FileExistsError):
            framelab.Recorder(self.dir)

    def test_limit_and_full_queue_are_counted(self):
        with tempfile.TemporaryDirectory() as d:
            rec = framelab.Recorder(Path(d) / "x", max_frames=3)
            img = np.zeros((10, 10, 3), np.uint8)
            results = [rec.add(img, float(i)) for i in range(6)]
            n = rec.close()
            self.assertEqual(n, 3)
            self.assertEqual(results.count(True), 3)
            self.assertEqual(framelab.load(Path(d) / "x")[0]["frames"], 3)

    def test_full_queue_counts_dropped_frames(self):
        with tempfile.TemporaryDirectory() as d:
            rec = framelab.Recorder(Path(d) / "x", queue_size=1)
            img = np.zeros((200, 200, 3), np.uint8)
            for i in range(50):
                rec.add(img, float(i))
            rec.close()
            meta = framelab.load(Path(d) / "x")[0]
            self.assertEqual(meta["frames"] + meta["dropped"], 50)
            self.assertGreater(meta["dropped"], 0)


class ReplayTests(Scene640):
    def test_replay_is_reproducible_for_every_mode(self):
        meta, entries = framelab.load(self.dir)
        times = [e["t"] for e in entries]
        for mode in framelab.MODES:
            a = framelab.run_detector(framelab.frames(self.dir, entries), times, mode)["hits"]
            b = framelab.run_detector(framelab.frames(self.dir, entries), times, mode)["hits"]
            self.assertEqual(a, b, mode)

    def test_replay_equals_running_on_the_original_frames(self):
        meta, entries = framelab.load(self.dir)
        times = [e["t"] for e in entries]
        for mode in framelab.MODES:
            direct = framelab.run_detector(self.sc.frames, self.sc.times(), mode)["hits"]
            replay = framelab.run_detector(framelab.frames(self.dir, entries), times, mode)["hits"]
            self.assertEqual(direct, replay, mode)

    def test_evaluate_with_truth(self):
        (self.dir / "truth.json").write_text(json.dumps({"shots": self.sc.truth, "tolerance_frames": 2}), encoding="utf-8")
        try:
            res = framelab.evaluate(self.dir)
        finally:
            (self.dir / "truth.json").unlink()
        self.assertEqual(list(res), framelab.MODES)
        e = res["experimental"]["score"]
        self.assertEqual((e["tp"], e["fn"], e["fp"], e["truth"]), (3, 0, 0, 3))
        self.assertEqual(e["recall"], 1.0)
        self.assertLess(e["pos_err_px"], 1.0)
        self.assertEqual(e["size"], (640, 480))
        for mode in framelab.MODES:
            sc = res[mode]["score"]
            self.assertEqual(sc["frames"], len(self.sc.frames))
            self.assertGreater(sc["ms_mean"], 0)
            self.assertGreaterEqual(sc["ms_max"], sc["ms_mean"])
            self.assertGreater(sc["white"], 0.0)

    def test_evaluate_without_truth_only_counts(self):
        sc = framelab.evaluate(self.dir, ["robust"])["robust"]["score"]
        self.assertNotIn("tp", sc)
        self.assertIn("detected", sc)

    def test_table_and_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(framelab.main(["replay", str(self.dir), "--modes", "robust", "experimental"]), 0)
            self.assertEqual(framelab.main(["compare", str(self.dir), "--modes", "classic"]), 0)
        text = out.getvalue()
        self.assertIn("| Aufnahme | Art |", text)
        self.assertIn("experimental", text)
        self.assertIn("aufnahme", text)
        self.assertIn("ms/Bild", text)


class ScoreTests(unittest.TestCase):
    def test_counts(self):
        hits = [{"frame": 10, "x": 0.5, "y": 0.5}, {"frame": 50, "x": 0.1, "y": 0.1}]
        truth = [{"frame": 11, "x": 0.5, "y": 0.52}, {"frame": 90, "x": 0.3, "y": 0.3}]
        s = framelab.score(hits, truth, 100, 30.0, size=(640, 480))
        self.assertEqual((s["tp"], s["fn"], s["fp"]), (1, 1, 1))
        self.assertAlmostEqual(s["recall"], 0.5)
        self.assertAlmostEqual(s["fp_per_min"], 2.0)
        self.assertAlmostEqual(s["pos_err"], 0.02)
        self.assertAlmostEqual(s["pos_err_px"], 12.8)
        self.assertEqual(s["pos_ok"], 1)

    def test_each_known_pulse_is_matched_once(self):
        hits = [{"frame": 10, "x": 0, "y": 0}, {"frame": 11, "x": 0, "y": 0}]
        s = framelab.score(hits, [{"frame": 10}], 20, 1.0)
        self.assertEqual((s["tp"], s["fp"]), (1, 1))

    def test_outside_tolerance_is_a_miss(self):
        s = framelab.score([{"frame": 20, "x": 0, "y": 0}], [{"frame": 10}], 30, 1.0, tolerance_frames=2)
        self.assertEqual((s["tp"], s["fn"], s["fp"]), (0, 1, 1))

    def test_no_truth(self):
        self.assertEqual(framelab.score([{"frame": 1}]), {"detected": 1})

    def test_no_pulses_expected(self):
        s = framelab.score([], [], 100, 60.0)
        self.assertEqual((s["tp"], s["fp"], s["recall"], s["fp_per_min"]), (0, 0, None, 0.0))


class CooldownInReplay(unittest.TestCase):
    def test_hits_inside_the_cooldown_are_not_reported(self):
        base = np.full((120, 160, 3), 60, np.uint8)
        frames = [base] * 5
        for k in range(6):
            f = base.copy()
            f[40:46, 40 + 20 * k:46 + 20 * k] = (30, 30, 255)
            frames.append(f)
            frames.append(base)
        times = [i / 30.0 for i in range(len(frames))]
        slow = framelab.run_detector(frames, times, "classic", cooldown=0.25)["hits"]
        fast = framelab.run_detector(frames, times, "classic", cooldown=0.0)["hits"]
        self.assertGreater(len(fast), len(slow))
        for a, b in zip(slow, slow[1:]):
            self.assertGreaterEqual(b["t"] - a["t"], 0.25)


class CameraTap(CameraCase):
    def test_the_camera_hands_unchanged_frames_with_monotonic_times_to_the_tap(self):
        got = []
        frame = dot_frame()
        world = World(reads=lambda inst, n: (True, frame.copy()))
        cam = self.make(world)
        cam.frame_tap = lambda f, t: got.append((f.copy(), t))
        cam.start()
        self.assertTrue(wait_for(lambda: len(got) >= 5))
        cam.stop()
        self.assertTrue(all(np.array_equal(f, frame) for f, _ in got))
        times = [t for _, t in got]
        self.assertEqual(times, sorted(times))
        self.assertLessEqual(times[-1], time.monotonic())

    def test_a_failing_tap_is_removed_and_the_camera_keeps_running(self):
        calls = []

        def bad(f, t):
            calls.append(t)
            raise RuntimeError("Platte voll")
        world = World()
        cam = self.make(world)
        cam.frame_tap = bad
        cam.start()
        with self.assertLogs("lasergun.cam", "ERROR"):
            self.assertTrue(wait_for(lambda: cam.frame_tap is None))
        self.assertEqual(len(calls), 1)
        self.assertTrue(wait_for(lambda: cam.fps > 0 and cam.ok))

    def test_no_tap_by_default(self):
        self.assertIsNone(camera.Camera().frame_tap)

    def test_recorder_as_tap(self):
        with tempfile.TemporaryDirectory() as d:
            rec = framelab.Recorder(Path(d) / "x")
            frame = dot_frame()
            world = World(reads=lambda inst, n: (True, frame.copy()))
            cam = self.make(world)
            cam.frame_tap = rec.add
            cam.start()
            self.assertTrue(wait_for(lambda: rec.n >= 5))
            cam.stop()
            rec.close()
            meta, entries = framelab.load(Path(d) / "x")
            self.assertEqual(len(entries), rec.n)
            self.assertTrue(np.array_equal(cv2.imread(str(Path(d) / "x" / entries[0]["file"])), frame))
            self.assertEqual((meta["dropped"],), (0,))


if __name__ == "__main__":
    unittest.main()
