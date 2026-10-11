# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Kamerageräte auflisten und per Name wiederfinden.

Hintergrund: OpenCV adressiert Kameras per Index. Der Index kann sich verschieben
(macOS: Sortierung nach uniqueID – iPhone-Kontinuitätskamera, virtuelle Kameras,
anderer USB-Port; Linux: Reihenfolge der /dev/video*). Deshalb merkt sich die App
den Namen und sucht vor jedem Öffnen den aktuellen Index.

macOS  : AVFoundation über pyobjc, gleiche Sortierung wie OpenCV (uniqueID)
Linux  : /sys/class/video4linux/videoN/name (nur Capture-Knoten mit index 0)
Windows: keine Namen über OpenCV/DirectShow -> nur Indizes
"""
import sys
from pathlib import Path


def list_devices():
    """[{index, name, uid}] in der Reihenfolge, die OpenCV verwendet. Leere Liste = unbekannt."""
    try:
        if sys.platform == "darwin":
            return _mac()
        if sys.platform.startswith("linux"):
            return _linux()
    except Exception:  # noqa: BLE001
        pass
    return []


def _mac():
    import AVFoundation as AVF  # pyobjc-framework-AVFoundation
    devs = list(AVF.AVCaptureDevice.devicesWithMediaType_(AVF.AVMediaTypeVideo) or [])
    devs += list(AVF.AVCaptureDevice.devicesWithMediaType_(AVF.AVMediaTypeMuxed) or [])
    devs.sort(key=lambda d: str(d.uniqueID()))          # wie OpenCV cap_avfoundation_mac.mm
    return [{"index": i, "name": str(d.localizedName()), "uid": str(d.uniqueID())} for i, d in enumerate(devs)]


def _linux():
    out = []
    for p in sorted(Path("/sys/class/video4linux").glob("video*"), key=lambda p: int(p.name[5:] or 0)):
        try:
            if (p / "index").exists() and (p / "index").read_text().strip() != "0":
                continue                                   # Metadaten-Knoten überspringen
            name = (p / "name").read_text().strip()
        except OSError:
            continue
        out.append({"index": int(p.name[5:]), "name": name, "uid": p.name})
    return out


def resolve(name, uid, fallback_index):
    """Aktuellen Index zum gespeicherten Gerät suchen. Rückgabe (index, gefunden?, Geräteliste)."""
    devs = list_devices()
    if devs and (name or uid):
        for d in devs:
            if uid and d["uid"] == uid:
                return d["index"], True, devs
        for d in devs:
            if name and d["name"] == name:
                return d["index"], True, devs
        return int(fallback_index), False, devs
    return int(fallback_index), None, devs
