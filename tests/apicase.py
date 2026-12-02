# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Basisklasse für API-Tests: isolierter Zustand, temporäre Datenbank, Settings und Snapshot-Ordner."""
import shutil
import unittest

import app
import storage
from tests.support import tmp_dir

REMOTE = {"REMOTE_ADDR": "192.168.1.20"}          # simuliert einen Rechner im LAN (ohne echte Netzfreigabe)


def reset_app_state():
    with app.lock:
        app.session = None
        app.sim = None
        app.sim_result = None
        app.gm = None
        app.gm_result = None
        app.dr = None
        app.dr_result = None
        app.ds = None
        app.ds_result = None
        app._storage_error = None
        app._epoch_t = 0.0
        app._closing = False
        app._journal.clear()
        app.hits.clear()
        app.test_hits.clear()
        app._seq = 0
    app.settings.clear()
    app.settings.update(app.DEFAULTS)
    app.EXPO.update(msg="", ok=None, ts=0)
    app.BIND.update(host="127.0.0.1", port=5001)


class ApiCase(unittest.TestCase):
    def setUp(self):
        self.dir = tmp_dir()
        self._db, storage.DB = storage.DB, self.dir / "t.db"
        storage.init()
        self._sf, app.SETTINGS_FILE = app.SETTINGS_FILE, self.dir / "settings.json"
        self._rec, app.RECOVERY_FILE = app.RECOVERY_FILE, self.dir / "unsaved.json"
        self._snap, app.SNAP = app.SNAP, self.dir / "snaps"
        app.SNAP.mkdir()
        self._frame = app.cam._frame
        app.cam._frame = None
        reset_app_state()
        self.c = app.app.test_client()

    def tearDown(self):
        reset_app_state()
        app.cam._frame = self._frame
        storage.DB = self._db
        app.SETTINGS_FILE = self._sf
        app.SNAP = self._snap
        app.RECOVERY_FILE = self._rec
        shutil.rmtree(self.dir, ignore_errors=True)

    # --- Hilfen -----------------------------------------------------------------
    def post(self, path, body=None, **kw):
        return self.c.post(path, json=body if body is not None else {}, **kw)

    def jpost(self, path, body=None, **kw):
        r = self.post(path, body, **kw)
        return r.status_code, r.get_json(silent=True)

    def jget(self, path, **kw):
        r = self.c.get(path, **kw)
        return r.status_code, r.get_json(silent=True)

    def state(self, **kw):
        return self.jget("/api/state", **kw)[1]
