#!/usr/bin/env python3
# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""LaserGun Starter (alle Plattformen).

Standard: Desktop-Oberfläche (Qt/PySide6). Mit --web (oder ohne PySide6): Browser-Oberfläche.
Läuft schon eine Instanz, wird deren Fenster nach vorn geholt bzw. der Browser geöffnet.
"""
import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent
os.chdir(BASE)
sys.path.insert(0, str(BASE))
PORT = int(os.environ.get("PORT", 5001))
URL = f"http://127.0.0.1:{PORT}"


def running():
    try:
        with urllib.request.urlopen(URL + "/api/state", timeout=1.5) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def open_when_ready():
    for _ in range(60):
        if running():
            webbrowser.open(URL)
            return
        time.sleep(0.5)


def show_existing():
    """Vorhandene Desktop-Instanz nach vorn holen. False = keine Desktop-Instanz (Web-Modus)."""
    try:
        req = urllib.request.Request(URL + "/api/ui/show", data=b"{}", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=1.5) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def want_web():
    if "--web" in sys.argv:
        return True
    try:
        import PySide6.QtWidgets  # noqa: F401
        return False
    except Exception as e:  # noqa: BLE001
        print(f"Desktop-Oberfläche nicht verfügbar ({e}) – starte Browser-Oberfläche.")
        return True


if __name__ == "__main__":
    if "--restart" in sys.argv:                 # Neustart aus der App: warten, bis die alte Instanz weg ist
        for _ in range(40):
            if not running():
                break
            time.sleep(0.25)
    web = want_web()
    if running():
        if not web and show_existing():
            print("LaserGun läuft bereits – Fenster nach vorn geholt.")
        else:
            print(f"LaserGun läuft bereits – öffne {URL}")
            webbrowser.open(URL)
        sys.exit(0)
    if web:
        if "--no-browser" not in sys.argv:
            threading.Thread(target=open_when_ready, daemon=True).start()
        import app
        app.main()
    else:
        import desktop
        desktop.main()
