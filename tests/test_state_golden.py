# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""/api/state – vollständige JSON-Antwort in sechs Zuständen gegen eine Referenzdatei.

tests/golden_state.json wurde vor der Lock-Hygiene-Änderung (ARCH-01) mit dem damaligen Code erzeugt. Die Lock-Hygiene
darf die Antwort nicht verändern. Neu erzeugen nur bei bewusster Änderung der Antwortstruktur:

    set LASERGUN_UPDATE_GOLDEN=1  &&  python -m unittest tests.test_state_golden
"""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

import camctl
from tests.apicase import ApiCase
from tests.support import circle_points, px_of_mm, scale_corners
import app
import game

GOLDEN = Path(__file__).parent / "golden_state.json"
CENTER = px_of_mm(105.0, 148.5)


def normalise(state):
    """Zeitabhängige Werte entfernen."""
    s = json.loads(json.dumps(state))
    if s.get("session"):
        s["session"]["started"] = 0
    return s


class StateGolden(ApiCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(camctl, "tool", return_value=(True, "DirectShow", ""))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(camctl, "PLATFORM", "win")
        p.start()
        self.addCleanup(p.stop)

    def snapshot(self):
        return normalise(self.state())

    def build(self):
        out = {"idle": self.snapshot()}
        # Freies Training
        t = self.jpost("/api/fit", {"kind": "ring", "points": circle_points(640, 360, 100, 100, 0, 8, 1280, 720), "outer": 1})[1]
        self.jpost("/api/session/start", {"targets": [t], "note": "Golden"})
        for dx in (0, 55, 150):
            app.on_hit((640 + dx) / 1280, 360 / 720, 100 + dx)
        out["free_running"] = self.snapshot()
        self.jpost("/api/session/stop")
        # Distanzsimulation
        body = {"corners": scale_corners(), "real": 5, "sim": 25, "stage": 1, "n": 5, "caliber": 9.0, "cal_on": True, "hand": "R"}
        self.jpost("/api/sim/start", body)
        for dx, dy in ((0, 0), (10, 0), (30, 0)):
            app.on_hit(*px_of_mm(105 + dx, 148.5 + dy), 90)
        out["sim_running"] = self.snapshot()
        for dx in (-5, 4):
            app.on_hit(*px_of_mm(105 + dx, 148.5), 90)
        out["sim_result"] = self.snapshot()
        self.jpost("/api/sim/result/clear")
        # Fangschuss
        gbody = {"corners": scale_corners(), "ex": "sau_side", "real": 3, "sim": 10, "n": 3}
        self.jpost("/api/game/start", gbody)
        ex = game.get("sau_side")
        k = game.scale(3, 10)
        for wx, wy in ((-8.0, -1.0), (-16.0, -0.5)):
            px, py = game.w2p(ex, k, [(wx, wy)])[0]
            app.on_hit(*px_of_mm(px, py), 80)
        out["game_running"] = self.snapshot()
        px, py = game.w2p(ex, k, [(0.0, 3.0)])[0]
        app.on_hit(*px_of_mm(px, py), 80)
        out["game_result"] = self.snapshot()
        return out

    def test_matches_reference(self):
        got = self.build()
        if os.environ.get("LASERGUN_UPDATE_GOLDEN") == "1":
            GOLDEN.write_text(json.dumps(got, indent=1, sort_keys=True), encoding="utf-8")
            self.skipTest("Referenz neu geschrieben")
        want = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual(sorted(got), sorted(want))
        for key in want:
            self.assertEqual(got[key], want[key], key)


if __name__ == "__main__":
    unittest.main()
