# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reaktionstraining: Ablauf, Zeitmessung, Zonen, Strafzeiten, Fehlstarts, Zeitüberschreitung, Rennen an der Signalgrenze,
Abbruch und Audioausfall. Kamera und Lautsprecher werden simuliert; die Tests laufen ohne Hardware."""
import sys
import threading
import time
import types
import unittest
from unittest import mock

import audio
import drill

PEN = {"A": 0.0, "C": 0.5, "D": 1.5, "miss": 2.5}
A_ZONE = {"cls": "A", "points": [[0.4, 0.4], [0.6, 0.4], [0.6, 0.6], [0.4, 0.6]]}
C_ZONE = {"cls": "C", "points": [[0.3, 0.3], [0.7, 0.3], [0.7, 0.7], [0.3, 0.7]]}
D_ZONE = {"cls": "D", "points": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]}
CENTER, RING_C, RING_D, OUT = (0.5, 0.5), (0.35, 0.5), (0.2, 0.5), (0.95, 0.95)


def cfg(**kw):
    c = {"zones": [A_ZONE, C_ZONE, D_ZONE], "distance": 3, "n": 2, "dmin": 0.02, "dmax": 0.04, "timeout": 0.6,
         "pause": 0.02, "lead": 0.0, "comp_ms": 0, "pen": dict(PEN)}
    c.update(kw)
    return c


class FakeBeeper:
    """Ersatz für audio.Beeper: Startzeit = Aufrufzeit (monotonic); lässt sich blockieren, verzögern oder ausfallen."""

    def __init__(self, fail=False, raises=False, gate=None):
        self.fail, self.raises, self.gate = fail, raises, gate
        self.beeps, self.stops, self.t_beeps = 0, 0, []
        self.mode, self.latency, self.uncertainty_s = "Test", 0.0, 0.01

    def beep(self):
        if self.raises:
            raise OSError("Audiogerät weg")
        self.beeps += 1
        if self.gate is not None:
            self.gate.wait(2.0)
        if self.fail:
            return None
        t = time.monotonic()
        self.t_beeps.append(t)
        return t

    def stop(self):
        self.stops += 1


class Harness:
    def __init__(self, beeper=None, exposure_s=0.0, **kw):
        self.beeper = beeper or FakeBeeper()
        self.shots, self.done, self.finished = [], [], threading.Event()

        def on_done(complete):
            self.done.append(complete)
            self.finished.set()
        self.cfg = cfg(**kw)
        self.engine = drill.Drill(self.cfg, self.beeper, self.shots.append, on_done, exposure_s=exposure_s)

    def hit(self, pos, t=None, **extra):
        h = {"x": pos[0], "y": pos[1], "ts": time.time(), "peak": 200, "t": time.monotonic() if t is None else t}
        h.update(extra)
        return self.engine.hit(h)

    def wait_phase(self, phase, timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.engine.phase == phase:
                return True
            time.sleep(0.002)
        return False

    def shoot_when_live(self, pos, after=0.25):
        """Auf das Startsignal warten und `after` Sekunden danach treffen (Bildzeit = Signal + after)."""
        assert self.wait_phase("live"), "kein Startsignal"
        t0 = self.engine._t_beep
        return self.hit(pos, t=t0 + after)

    def run_to_end(self, timeout=8.0):
        self.engine.start()
        assert self.finished.wait(timeout), "Training endet nicht"
        self.engine.thread.join(2.0)
        assert not self.engine.thread.is_alive()


class Geometry(unittest.TestCase):
    def test_zone_assignment_with_precedence(self):
        zones = [D_ZONE, C_ZONE, A_ZONE]                    # Reihenfolge der Liste ist egal
        self.assertEqual(drill.classify(zones, *CENTER), "A")
        self.assertEqual(drill.classify(zones, *RING_C), "C")
        self.assertEqual(drill.classify(zones, *RING_D), "D")
        self.assertIsNone(drill.classify(zones, *OUT))

    def test_zone_borders_count_as_inside(self):
        self.assertTrue(drill.in_poly(0.4, 0.5, A_ZONE["points"]))      # Kante
        self.assertTrue(drill.in_poly(0.4, 0.4, A_ZONE["points"]))      # Ecke
        self.assertFalse(drill.in_poly(0.3999, 0.5, A_ZONE["points"]))
        self.assertEqual(drill.classify([A_ZONE, C_ZONE], 0.6, 0.6), "A")   # auf der A-Kante gewinnt A vor C
        self.assertEqual(drill.classify([A_ZONE, C_ZONE], 0.6001, 0.5), "C")

    def test_zone_with_fewer_than_three_points_is_ignored(self):
        self.assertIsNone(drill.classify([{"cls": "A", "points": [[0.4, 0.4], [0.6, 0.6]]}], 0.5, 0.5))

    def test_concave_polygon(self):
        l_shape = {"cls": "A", "points": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.3], [0.3, 0.3], [0.3, 0.5], [0.1, 0.5]]}
        self.assertEqual(drill.classify([l_shape], 0.2, 0.4), "A")
        self.assertIsNone(drill.classify([l_shape], 0.4, 0.4))          # in der Einbuchtung

    def test_statistics(self):
        shots = [{"rt": 0.4, "zone": "A", "total": 0.4, "early": False}, {"rt": 0.6, "zone": "C", "total": 1.1, "early": False},
                 {"rt": None, "zone": None, "total": 3.0, "early": False}, {"rt": None, "zone": None, "total": None, "early": True}]
        st = drill.stats(shots, PEN)
        self.assertEqual((st["n"], st["early"], st["count"]), (3, 1, {"A": 1, "C": 1, "D": 0, "miss": 1}))
        self.assertEqual((st["mean_rt"], st["best_rt"], st["median_rt"]), (0.5, 0.4, 0.5))
        self.assertEqual((st["mean_total"], st["sum_total"]), (1.5, 4.5))
        self.assertEqual(drill.stats([], PEN)["mean_rt"], None)


class TargetArea(unittest.TestCase):
    """Zielbereich: Treffer außerhalb (Spiegelungen im Bild) sind vor dem Startsignal kein Fehlstart."""
    SMALL = [A_ZONE]                                         # Zone 0,4–0,6 → Zielbereich 0,35–0,65 (Rand mindestens 0,05)

    def test_area_is_the_box_around_all_zones_plus_a_margin(self):
        x0, y0, x1, y1 = drill.hit_area(self.SMALL)
        self.assertEqual([round(v, 3) for v in (x0, y0, x1, y1)], [0.35, 0.35, 0.65, 0.65])
        wide = {"cls": "C", "points": [[0.3, 0.2], [0.7, 0.2], [0.7, 0.6]]}
        x0, y0, x1, y1 = drill.hit_area([A_ZONE, wide])
        self.assertAlmostEqual(x0, 0.3 - 0.25 * 0.4, places=6)               # Rand = 25 % der Breite
        self.assertAlmostEqual(y1, 0.6 + 0.25 * 0.4, places=6)               # …und der Höhe

    def test_area_is_clipped_to_the_image_and_empty_without_zones(self):
        x0, y0, x1, y1 = drill.hit_area([D_ZONE])
        self.assertEqual((x0, y0, x1, y1), (0.0, 0.0, 1.0, 1.0))
        self.assertIsNone(drill.hit_area([]))
        self.assertIsNone(drill.hit_area([{"cls": "A", "points": [[0.4, 0.4], [0.6, 0.6]]}]))

    def test_reflection_outside_the_area_is_no_false_start(self):
        h = Harness(n=1, zones=self.SMALL, dmin=0.4, dmax=0.4)
        h.engine.start()
        self.assertTrue(h.wait_phase("wait"))
        self.assertFalse(h.hit((0.99, 0.5)))                 # Spiegelung am Bildrand: nicht verbraucht → Testtreffer der Anwendung
        self.assertTrue(h.wait_phase("live"))                # das Signal kommt trotzdem
        self.assertEqual(h.shots, [])
        h.shoot_when_live(CENTER, 0.2)
        self.assertTrue(h.finished.wait(3))
        self.assertEqual([(s["early"], s["zone"]) for s in h.shots], [(False, "A")])
        self.assertEqual(h.beeper.beeps, 1)

    def test_hit_inside_the_area_is_still_a_false_start(self):
        for pos in (CENTER, (0.36, 0.5), (0.64, 0.64)):      # in der Zone und im Rand
            h = Harness(n=1, zones=self.SMALL, dmin=0.4, dmax=0.4)
            h.engine.start()
            self.assertTrue(h.wait_phase("wait"))
            self.assertTrue(h.hit(pos), pos)
            self.assertTrue(h.wait_phase("live"), pos)
            h.shoot_when_live(CENTER, 0.2)
            self.assertTrue(h.finished.wait(3))
            self.assertEqual([s["early"] for s in h.shots], [True, False], pos)

    def test_late_frame_outside_the_area_before_the_signal_is_ignored(self):
        h = Harness(n=1, zones=self.SMALL)
        h.engine.start()
        self.assertTrue(h.wait_phase("live"))
        t0 = h.engine._t_beep
        self.assertFalse(h.hit((0.99, 0.5), t=t0 - 0.01))   # Bild vor dem Signal, außerhalb: kein Fehlstart
        self.assertTrue(h.hit(CENTER, t=t0 + 0.3))
        self.assertTrue(h.finished.wait(3))
        self.assertEqual([(s["early"], s["zone"]) for s in h.shots], [(False, "A")])

    def test_after_the_signal_a_shot_outside_the_zones_is_still_a_miss(self):
        h = Harness(n=1, zones=self.SMALL)
        h.engine.start()
        h.shoot_when_live((0.9, 0.9), 0.4)                   # nach dem Signal bleibt alles wie bisher: Fehlschuss mit Strafzeit
        self.assertTrue(h.finished.wait(3))
        s = h.shots[0]
        self.assertEqual((s["early"], s["zone"], s["penalty"]), (False, None, 2.5))
        self.assertAlmostEqual(s["rt"], 0.4, places=3)

    def test_without_zones_nothing_is_filtered(self):
        e = drill.Drill(cfg(zones=[]), FakeBeeper(), lambda s: None, lambda c: None)
        self.assertIsNone(e.area)
        self.assertTrue(e._inside({"x": 0.99, "y": 0.01}))


class Rounds(unittest.TestCase):
    def test_reaction_time_zone_and_penalty(self):
        h = Harness(n=1)
        h.engine.start()
        h.shoot_when_live(CENTER, 0.30)                      # A, +0
        self.assertTrue(h.finished.wait(3))
        s = h.shots[0]
        self.assertEqual((s["zone"], s["penalty"], s["early"]), ("A", 0.0, False))
        self.assertAlmostEqual(s["rt"], 0.30, places=3)
        self.assertAlmostEqual(s["total"], 0.30, places=3)

    def test_each_zone_gets_its_penalty(self):
        for pos, zone in ((CENTER, "A"), (RING_C, "C"), (RING_D, "D"), (OUT, None)):
            h = Harness(n=1, pen={"A": 0.1, "C": 0.7, "D": 1.9, "miss": 3.3})
            h.engine.start()
            h.shoot_when_live(pos, 0.2)
            self.assertTrue(h.finished.wait(3))
            s = h.shots[0]
            want = {"A": 0.1, "C": 0.7, "D": 1.9, None: 3.3}[zone]
            self.assertEqual((s["zone"], s["penalty"]), (zone, want), pos)
            self.assertAlmostEqual(s["total"], 0.2 + want, places=3)
            self.assertEqual(h.done, [True])

    def test_exposure_and_manual_compensation_are_subtracted(self):
        h = Harness(n=1, comp_ms=10, exposure_s=0.04)        # halbe Belichtung 20 ms + 10 ms
        h.engine.start()
        h.shoot_when_live(CENTER, 0.30)
        h.finished.wait(3)
        self.assertAlmostEqual(h.shots[0]["rt"], 0.27, places=3)

    def test_negative_difference_is_clamped_to_zero(self):
        h = Harness(n=1, comp_ms=500)
        h.engine.start()
        h.shoot_when_live(CENTER, 0.10)
        h.finished.wait(3)
        self.assertEqual(h.shots[0]["rt"], 0.0)

    def test_signal_delay_is_drawn_within_the_configured_limits(self):
        draws = []

        def rng(lo, hi):
            draws.append((lo, hi))
            return 0.01
        beeper = FakeBeeper()
        shots, done = [], threading.Event()
        e = drill.Drill(cfg(n=1, dmin=2.0, dmax=5.0), beeper, shots.append, lambda c: done.set(), rng=rng)
        e.start()
        end = time.monotonic() + 3
        while e.phase != "live" and time.monotonic() < end:
            time.sleep(0.002)
        e.stop()
        done.wait(2)
        self.assertEqual(draws, [(2.0, 5.0)])

    def test_default_random_delays_stay_in_range(self):
        h = Harness(n=6, dmin=0.03, dmax=0.08, timeout=0.05)          # alle Runden laufen in die Zeitüberschreitung
        h.run_to_end()
        delays = [s["delay"] for s in h.shots]
        self.assertEqual(len(delays), 6)
        self.assertTrue(all(0.03 <= d <= 0.08 for d in delays), delays)
        self.assertGreater(len(set(delays)), 1)

    def test_timeout(self):
        h = Harness(n=2, timeout=0.15)
        h.run_to_end()
        self.assertEqual([s["label"] for s in h.shots], ["Zeit überschritten"] * 2)
        self.assertEqual((h.shots[0]["rt"], h.shots[0]["zone"], h.shots[0]["penalty"]), (None, None, 2.5))
        self.assertEqual(h.shots[0]["total"], 2.65)
        self.assertEqual(h.done, [True])

    def test_hit_after_the_time_limit_counts_as_timeout(self):
        h = Harness(n=1, timeout=0.5)
        h.engine.start()
        h.shoot_when_live(CENTER, 0.9)                       # Bildzeit liegt hinter dem Zeitlimit
        h.finished.wait(3)
        self.assertEqual(h.shots[0]["label"], "Zeit überschritten")

    def test_false_start_is_recorded_and_the_round_repeated(self):
        h = Harness(n=1, dmin=0.4, dmax=0.4)
        h.engine.start()
        self.assertTrue(h.wait_phase("wait"))
        self.assertTrue(h.hit(CENTER))                       # Schuss vor dem Signal
        self.assertTrue(h.wait_phase("live"))                # die Runde wird wiederholt
        h.shoot_when_live(RING_C, 0.2)
        self.assertTrue(h.finished.wait(4))
        self.assertEqual([(s["early"], s["label"][:9]) for s in h.shots], [(True, "Fehlstart"), (False, "Zone C")])
        self.assertEqual(h.shots[0]["idx"], 1)
        self.assertEqual(h.shots[1]["idx"], 1)               # die Fehlstart-Runde zählt nicht
        self.assertEqual(h.beeper.beeps, 1)                  # beim Fehlstart ertönt kein Signal
        self.assertEqual(drill.stats(h.shots)["early"], 1)

    def test_second_hit_in_the_same_round_is_ignored(self):
        h = Harness(n=1)
        h.engine.start()
        self.assertTrue(h.wait_phase("live"))
        t0 = h.engine._t_beep
        self.assertTrue(h.hit(CENTER, t=t0 + 0.2))
        h.hit(OUT, t=t0 + 0.3)
        h.finished.wait(3)
        self.assertEqual(len(h.shots), 1)
        self.assertEqual(h.shots[0]["zone"], "A")

    def test_hits_in_the_pause_are_not_consumed(self):
        h = Harness(n=2, lead=0.5)
        h.engine.start()
        self.assertTrue(h.wait_phase("pause"))
        self.assertFalse(h.hit(CENTER))                      # gehört nicht zum Training → Testtreffer der Anwendung
        h.engine.stop()
        h.finished.wait(3)
        self.assertEqual(h.shots, [])

    def test_hit_without_timestamp_uses_now(self):
        h = Harness(n=1)
        h.engine.start()
        self.assertTrue(h.wait_phase("live"))
        time.sleep(0.1)
        self.assertTrue(h.engine.hit({"x": 0.5, "y": 0.5, "ts": time.time(), "peak": 1}))
        h.finished.wait(3)
        self.assertGreaterEqual(h.shots[0]["rt"], 0.09)

    def test_public_state(self):
        h = Harness(n=1, timeout=0.3)
        h.engine.start()
        self.assertTrue(h.wait_phase("live"))
        st = h.engine.public()
        self.assertEqual((st["phase"], st["round"], st["n"], st["error"]), ("live", 0, 1, None))
        self.assertIsNotNone(st["since_beep"])
        h.finished.wait(3)
        self.assertEqual(h.engine.public()["phase"], "done")


class SignalBoundary(unittest.TestCase):
    """Treffer unmittelbar vor und nach dem Startsignal – entschieden wird nach dem Bildzeitpunkt."""

    def test_hit_frame_before_the_signal_is_a_false_start_even_if_delivered_after_it(self):
        h = Harness(n=1)
        h.engine.start()
        self.assertTrue(h.wait_phase("live"))
        t0 = h.engine._t_beep
        self.assertTrue(h.hit(CENTER, t=t0 - 0.01))          # Bild lag 10 ms vor dem Signal, Treffer kommt erst jetzt an
        self.assertTrue(h.wait_phase("pause"))
        h.engine.stop()
        h.finished.wait(3)
        self.assertTrue(h.shots[0]["early"])
        self.assertEqual(drill.stats(h.shots)["n"], 0)

    def test_hit_frame_right_after_the_signal_is_valid(self):
        h = Harness(n=1)
        h.engine.start()
        self.assertTrue(h.wait_phase("live"))
        h.hit(CENTER, t=h.engine._t_beep + 0.001)
        h.finished.wait(3)
        self.assertFalse(h.shots[0]["early"])
        self.assertAlmostEqual(h.shots[0]["rt"], 0.001, places=3)

    def test_hits_arriving_while_the_signal_starts_are_sorted_by_time(self):
        gate = threading.Event()
        h = Harness(beeper=FakeBeeper(gate=gate), n=1, timeout=1.0)
        h.engine.start()
        end = time.monotonic() + 3
        while h.beeper.beeps == 0 and time.monotonic() < end:
            time.sleep(0.002)
        self.assertEqual(h.beeper.beeps, 1)                  # das Signal wird gerade ausgegeben (Phase noch „wait“)
        now = time.monotonic()
        self.assertTrue(h.hit(CENTER, t=now - 0.05))         # Bild vor dem Signal
        self.assertTrue(h.hit(RING_C, t=now + 0.4))          # Bild lange nach dem Signal
        gate.set()
        self.assertTrue(h.wait_phase("pause"))
        h.engine.stop()
        h.finished.wait(3)
        self.assertEqual([s["early"] for s in h.shots], [True])      # der frühere Treffer macht die Runde zum Fehlstart

    def test_late_hit_during_signal_start_is_valid_when_no_earlier_one(self):
        gate = threading.Event()
        h = Harness(beeper=FakeBeeper(gate=gate), n=1, timeout=1.0)
        h.engine.start()
        end = time.monotonic() + 3
        while h.beeper.beeps == 0 and time.monotonic() < end:
            time.sleep(0.002)
        self.assertTrue(h.hit(RING_C, t=time.monotonic() + 0.4))
        gate.set()
        self.assertTrue(h.finished.wait(3))
        self.assertEqual((h.shots[0]["early"], h.shots[0]["zone"]), (False, "C"))
        self.assertGreater(h.shots[0]["rt"], 0.3)


class Abort(unittest.TestCase):
    def test_stop_during_each_phase_leaves_no_thread_and_no_sound(self):
        for phase_wait in ("pause", "wait", "live"):
            h = Harness(n=3, lead=0.4 if phase_wait == "pause" else 0.0, dmin=0.5 if phase_wait == "wait" else 0.02,
                        dmax=0.5 if phase_wait == "wait" else 0.04, timeout=5.0)
            h.engine.start()
            self.assertTrue(h.wait_phase(phase_wait), phase_wait)
            h.engine.stop()
            self.assertTrue(h.finished.wait(3), phase_wait)
            h.engine.thread.join(2)
            self.assertFalse(h.engine.thread.is_alive(), phase_wait)
            self.assertEqual(h.done, [False], phase_wait)            # genau ein Abschluss, nicht vollständig
            self.assertGreaterEqual(h.beeper.stops, 1, phase_wait)   # Wiedergabe wurde beendet
            self.assertEqual(h.engine.phase, "done")
            self.assertFalse(h.hit(CENTER), phase_wait)              # nach dem Ende wird nichts mehr angenommen

    def test_stop_while_the_signal_is_being_started(self):
        gate = threading.Event()
        h = Harness(beeper=FakeBeeper(gate=gate), n=2)
        h.engine.start()
        end = time.monotonic() + 3
        while h.beeper.beeps == 0 and time.monotonic() < end:
            time.sleep(0.002)
        h.engine.stop()
        gate.set()
        self.assertTrue(h.finished.wait(3))
        self.assertEqual(h.done, [False])
        self.assertEqual(h.shots, [])

    def test_abort_while_the_signal_starts_is_not_reported_as_an_audio_error(self):
        gate = threading.Event()
        h = Harness(beeper=FakeBeeper(gate=gate, fail=True), n=2)            # beep() liefert nach dem Abbruch None
        h.engine.start()
        end = time.monotonic() + 3
        while h.beeper.beeps == 0 and time.monotonic() < end:
            time.sleep(0.002)
        h.engine.stop()
        gate.set()
        self.assertTrue(h.finished.wait(3))
        self.assertEqual(h.done, [False])
        self.assertIsNone(h.engine.error)                                    # der Anwender hat abgebrochen, kein Audiofehler

    def test_stop_twice_and_after_the_end_is_harmless(self):
        h = Harness(n=1, timeout=0.05)
        h.run_to_end()
        h.engine.stop()
        h.engine.stop()
        self.assertEqual(h.done, [True])

    def test_parallel_hits_and_abort(self):
        for _ in range(5):
            h = Harness(n=50, dmin=0.005, dmax=0.01, pause=0.005, timeout=0.02)
            h.engine.start()
            stop = threading.Event()

            def shooter():
                while not stop.is_set():
                    h.hit(CENTER)
                    time.sleep(0.0005)
            ts = [threading.Thread(target=shooter) for _ in range(4)]
            for t in ts:
                t.start()
            time.sleep(0.15)
            h.engine.stop()
            self.assertTrue(h.finished.wait(3))
            stop.set()
            for t in ts:
                t.join(2)
            h.engine.thread.join(2)
            self.assertFalse(h.engine.thread.is_alive())
            self.assertEqual(h.done, [False])
            # jede Runde höchstens einmal, Nummern lückenlos, Fehlstarts nicht mitgezählt
            idx = [s["idx"] for s in h.shots if not s["early"]]
            self.assertEqual(idx, list(range(1, len(idx) + 1)))
            for s in h.shots:
                self.assertTrue(s["early"] or s["rt"] is None or s["rt"] >= 0)

    def test_callback_error_does_not_kill_the_run(self):
        beeper, done = FakeBeeper(), threading.Event()

        def boom(s):
            raise RuntimeError("DB voll")
        e = drill.Drill(cfg(n=2, timeout=0.05), beeper, boom, lambda c: done.set())
        with self.assertLogs("lasergun.drill", "ERROR"):
            e.start()
            self.assertTrue(done.wait(5))
        self.assertEqual(len(e.shots), 2)


class AudioFailure(unittest.TestCase):
    def test_no_signal_means_no_measurement(self):
        h = Harness(beeper=FakeBeeper(fail=True), n=2)
        with self.assertLogs("lasergun.drill", "ERROR"):
            h.run_to_end()
        self.assertEqual(h.shots, [])
        self.assertEqual(h.done, [False])
        self.assertIn("Startsignal", h.engine.error)
        self.assertGreaterEqual(h.beeper.stops, 1)

    def test_exception_in_the_audio_device_ends_the_run_cleanly(self):
        h = Harness(beeper=FakeBeeper(raises=True), n=2)
        with self.assertLogs("lasergun.drill", "ERROR"):
            h.run_to_end()
        self.assertEqual(h.done, [False])
        self.assertIn("Unerwarteter Fehler", h.engine.error)
        self.assertEqual(h.engine.public()["error"], h.engine.error)


class BeeperTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp(prefix="lg-audio-")
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)

    def test_without_sounddevice_it_uses_the_system_player_and_says_so(self):
        with mock.patch.dict(sys.modules, {"sounddevice": None}), self.assertLogs("lasergun.audio", "WARNING"):
            b = audio.Beeper(self.dir)
        self.assertEqual((b.mode, b.precise), ("Systemplayer", False))
        self.assertGreaterEqual(b.uncertainty_s, 0.05)               # geschätzt unsicherer als die präzise Ausgabe
        self.assertTrue(b.wav.exists())

    def test_system_player_returns_a_monotonic_timestamp(self):
        with mock.patch.dict(sys.modules, {"sounddevice": None}), self.assertLogs("lasergun.audio", "WARNING"):
            b = audio.Beeper(self.dir)
        with mock.patch.object(audio.sys, "platform", "linux"), mock.patch("audio.shutil.which", return_value="/usr/bin/aplay"), \
                mock.patch("audio.subprocess.Popen") as popen:
            before = time.monotonic()
            t = b.beep()
        after = time.monotonic()
        popen.assert_called_once()
        self.assertGreaterEqual(t, before + b.latency - 1e-6)
        self.assertLessEqual(t, after + b.latency + 1e-6)

    def test_no_player_is_an_error_not_a_silent_success(self):
        with mock.patch.dict(sys.modules, {"sounddevice": None}), self.assertLogs("lasergun.audio", "WARNING"):
            b = audio.Beeper(self.dir)
        with mock.patch.object(audio.sys, "platform", "linux"), mock.patch("audio.shutil.which", return_value=None), \
                self.assertLogs("lasergun.audio", "ERROR"):
            self.assertIsNone(b.beep())

    def test_player_start_failure_is_an_error(self):
        with mock.patch.dict(sys.modules, {"sounddevice": None}), self.assertLogs("lasergun.audio", "WARNING"):
            b = audio.Beeper(self.dir)
        with mock.patch.object(audio.sys, "platform", "linux"), mock.patch("audio.shutil.which", return_value="/x/aplay"), \
                mock.patch("audio.subprocess.Popen", side_effect=OSError("kaputt")), self.assertLogs("lasergun.audio", "ERROR"):
            self.assertIsNone(b.beep())

    def fake_sounddevice(self, dac_lead=0.02, respond=True):
        mod = types.ModuleType("sounddevice")

        class Stream:
            def __init__(s, samplerate, channels, dtype, latency, blocksize, callback):
                s.callback, s.latency, s.started = callback, 0.011, False

            def start(s):
                s.started = True

            def stop(s):
                s.started = False

            def close(s):
                pass
        mod.OutputStream = Stream
        self.stream = None
        return mod

    def test_precise_mode_converts_the_dac_time_to_the_monotonic_clock(self):
        mod = self.fake_sounddevice()
        with mock.patch.dict(sys.modules, {"sounddevice": mod}):
            b = audio.Beeper(self.dir)
        self.assertEqual((b.mode, b.precise), ("präzise", True))
        self.assertLessEqual(b.uncertainty_s, 0.02)
        import numpy as np
        out = np.zeros((audio.BLOCK, 1), np.float32)
        info = types.SimpleNamespace(outputBufferDacTime=10.030, currentTime=10.000)

        def audio_thread():
            time.sleep(0.05)
            b.stream.callback(out, audio.BLOCK, info, None)
        threading.Thread(target=audio_thread).start()
        before = time.monotonic()
        t = b.beep()
        self.assertIsNotNone(t)
        self.assertGreaterEqual(t, before + 0.05 + 0.03 - 0.005)       # Callback-Zeit + 30 ms bis zum Lautsprecher
        self.assertLess(t, before + 0.5)
        self.assertTrue(out[:, 0].any())                              # der Ton wurde in den Puffer geschrieben

    def test_unresponsive_stream_falls_back_to_the_system_player(self):
        mod = self.fake_sounddevice()
        with mock.patch.dict(sys.modules, {"sounddevice": mod}):
            b = audio.Beeper(self.dir)
        with mock.patch.object(audio.sys, "platform", "linux"), mock.patch("audio.shutil.which", return_value="/usr/bin/aplay"), \
                mock.patch("audio.subprocess.Popen"), self.assertLogs("lasergun.audio", "WARNING"):
            t = b.beep()                                              # niemand ruft den Callback auf
        self.assertIsNotNone(t)

    def test_abort_during_the_signal_start_plays_nothing_afterwards(self):
        mod = self.fake_sounddevice()
        with mock.patch.dict(sys.modules, {"sounddevice": mod}):
            b = audio.Beeper(self.dir)
        result = []
        with mock.patch.object(audio.sys, "platform", "linux"), mock.patch("audio.shutil.which", return_value="/usr/bin/aplay"),                 mock.patch("audio.subprocess.Popen") as popen:
            t = threading.Thread(target=lambda: result.append(b.beep()))
            t.start()
            time.sleep(0.05)                                              # beep() wartet auf den Audio-Callback
            b.stop()                                                      # Abbruch genau jetzt
            t.join(2)
            self.assertFalse(t.is_alive())
        self.assertEqual(result, [None])                                  # kein Zeitstempel für einen abgebrochenen Ton
        popen.assert_not_called()                                         # und kein Ton über den Systemplayer

    def test_beep_after_an_abort_works_again(self):
        mod = self.fake_sounddevice()
        with mock.patch.dict(sys.modules, {"sounddevice": mod}):
            b = audio.Beeper(self.dir)
        b.stop()
        import numpy as np
        out = np.zeros((audio.BLOCK, 1), np.float32)
        info = types.SimpleNamespace(outputBufferDacTime=1.020, currentTime=1.000)
        threading.Thread(target=lambda: (time.sleep(0.05), b.stream.callback(out, audio.BLOCK, info, None))).start()
        self.assertIsNotNone(b.beep())

    def test_stop_clears_the_buffer(self):
        with mock.patch.dict(sys.modules, {"sounddevice": None}), self.assertLogs("lasergun.audio", "WARNING"):
            b = audio.Beeper(self.dir)
        b._buf, b._pos = b._data, 10
        b.stop()
        self.assertIsNone(b._buf)
        b.close()


if __name__ == "__main__":
    unittest.main()
