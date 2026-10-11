# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Kleine lokale Wiederherstellungsdatei für Trainingsdaten, die nicht in die Datenbank geschrieben werden konnten.

Sie wird nur angelegt, solange etwas ungespeichert ist (Datenbank beim Schreiben ausgefallen), atomar geschrieben (temporäre Datei,
fsync, os.replace) und beim nächsten Start in die Datenbank übernommen und gelöscht. Es ist keine zweite Datenbank und keine Warteschlange:
In normalem Betrieb existiert die Datei nicht. Sie schützt nicht vor einem Absturz *vor* dem ersten Speicherfehler – Schüsse werden
weiter einzeln in die Datenbank geschrieben."""
import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger("lasergun.app")
FORMAT = 1


def _default(o):
    """JSON für NumPy-Werte und Ähnliches; alles andere ist ein Fehler (nichts still verfälschen)."""
    if hasattr(o, "item"):
        return o.item()
    if isinstance(o, (set, tuple)):
        return list(o)
    raise TypeError(f"{type(o).__name__} ist nicht speicherbar")


def _replace(src, dst):
    for attempt in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)


def write(path, units):
    """Einheiten atomar schreiben. True = geschrieben; bei einem Fehler (zum Beispiel Datenträger voll) False, die alte Datei bleibt."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"format": FORMAT, "saved": time.time(), "units": units}, f, ensure_ascii=False, default=_default)
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, path)
        return True
    except Exception:  # noqa: BLE001
        log.exception("Wiederherstellungsdatei konnte nicht geschrieben werden (%s)", path)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def read(path):
    """Gespeicherte Einheiten oder [] (keine Datei). Eine unlesbare Datei wird nicht gelöscht, sondern als *.corrupt-<Zeit> beiseitegelegt."""
    path = Path(path)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        units = data["units"]
        if data.get("format") != FORMAT or not isinstance(units, list):
            raise ValueError("unbekanntes Format")
        return units
    except Exception:  # noqa: BLE001
        aside = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
        log.exception("Wiederherstellungsdatei %s ist unlesbar – beiseitegelegt als %s", path, aside.name)
        try:
            os.replace(path, aside)
        except OSError:
            pass
        return []


def remove(path):
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        log.exception("Wiederherstellungsdatei konnte nicht gelöscht werden (%s)", path)
