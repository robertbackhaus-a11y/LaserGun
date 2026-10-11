# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Regressionstests für LaserGun.

Aufruf (im Projektordner, mit einer Python-Umgebung, in der die Pakete aus requirements.txt installiert sind):

    python -m unittest discover -s tests -t . -v

Die Tests laufen gegen eine **Kopie** der Quelldateien in einem temporären Verzeichnis. Dadurch erzeugen die
Importnebenwirkungen von app.py (data/, Datenbank, settings.json, secret.key, Log) nie Dateien im Projektordner und
berühren nie echte Benutzerdaten. Die Kopie entsteht beim Import dieses Pakets und wird beim Beenden gelöscht.
"""
import atexit
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SANDBOX = Path(tempfile.mkdtemp(prefix="lasergun-test-"))

for _p in ROOT.glob("*.py"):
    shutil.copy2(_p, SANDBOX / _p.name)
for _f in ("VERSION", "LICENSE"):
    if (ROOT / _f).exists():
        shutil.copy2(ROOT / _f, SANDBOX / _f)
for _d in ("templates", "static"):
    shutil.copytree(ROOT / _d, SANDBOX / _d)

sys.path.insert(0, str(SANDBOX))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # Qt-Tests ohne Bildschirm


@atexit.register
def _cleanup():
    logging.shutdown()                                   # Log-Datei freigeben (Windows)
    shutil.rmtree(SANDBOX, ignore_errors=True)
