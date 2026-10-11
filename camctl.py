# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Kamera-Belichtung plattformunabhängig.

macOS  : uvc-util   (UVC, Einheit 0,1 ms)        – PATH oder <app>/bin/uvc-util
Linux  : v4l2-ctl   (V4L2, Einheit 0,1 ms)       – Paket v4l-utils
Windows: DirectShow-Properties über OpenCV (Belichtung als log2 Sekunden)
Einstellungen bleiben einheitlich: exposure in 0,1 ms, gain 0..255.
"""
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
PLATFORM = "mac" if sys.platform == "darwin" else "win" if sys.platform.startswith("win") else "linux"


def _which(name):
    """App-eigenes bin/, PATH, dann übliche Orte (Finder-Start hat oft verkürzten PATH)."""
    for p in (BASE / "bin" / name,):
        if p.exists():
            return str(p)
    found = shutil.which(name)
    if found:
        return found
    for d in ("/usr/local/bin", "/opt/homebrew/bin", str(Path.home() / "bin"), "/usr/bin"):
        p = Path(d) / name
        if p.exists() and os.access(p, os.X_OK):
            return str(p)
    return None


def tool():
    """(verfügbar, Name des Werkzeugs, Hinweis bei Fehlen)."""
    if PLATFORM == "mac":
        return _which("uvc-util") is not None, "uvc-util", "uvc-util fehlt – Installer erneut ausführen oder README."
    if PLATFORM == "linux":
        return _which("v4l2-ctl") is not None, "v4l2-ctl", "v4l2-ctl fehlt – Paket v4l-utils installieren."
    return True, "DirectShow", ""


def _run(args):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=5)
    except Exception as e:  # noqa: BLE001
        return False, str(e)
    return r.returncode == 0, (r.stdout + r.stderr).strip() or "OK"


def _mac(s):
    exe = _which("uvc-util")
    if not exe:
        return False, tool()[2]
    ctl = {"auto-exposure-mode": 8} if s["auto_exposure"] else {
        "auto-exposure-mode": 1, "exposure-time-abs": int(s["exposure"]), "gain": int(s["gain"])}
    args = [exe, "-I", str(s["uvc_device"])]
    for k, v in ctl.items():
        args += ["-s", f"{k}={v}"]
    return _run(args)


def _linux(s, idx):
    exe = _which("v4l2-ctl")
    if not exe:
        return None, tool()[2]      # None -> OpenCV-Fallback
    dev = f"/dev/video{int(idx)}"
    if s["auto_exposure"]:
        sets = ["auto_exposure=3", "exposure_auto=3"]
    else:
        e, g = int(s["exposure"]), int(s["gain"])
        sets = [f"auto_exposure=1,exposure_time_absolute={e},gain={g}",
                f"exposure_auto=1,exposure_absolute={e},gain={g}"]      # ältere Kernel/Treiber
    msg = ""
    for c in sets:
        ok, msg = _run([exe, "-d", dev, "-c", c])
        if ok:
            return True, f"{dev}: {c}"
    return False, msg


def cv_props(s):
    """OpenCV-Properties (Windows, Linux-Fallback)."""
    import cv2
    if PLATFORM == "win":
        if s["auto_exposure"]:
            return {cv2.CAP_PROP_AUTO_EXPOSURE: 0.75}
        sec = max(1e-4, int(s["exposure"]) / 10000)
        return {cv2.CAP_PROP_AUTO_EXPOSURE: 0.25, cv2.CAP_PROP_EXPOSURE: round(math.log2(sec)),
                cv2.CAP_PROP_GAIN: int(s["gain"])}
    if s["auto_exposure"]:
        return {cv2.CAP_PROP_AUTO_EXPOSURE: 3}
    return {cv2.CAP_PROP_AUTO_EXPOSURE: 1, cv2.CAP_PROP_EXPOSURE: int(s["exposure"]),
            cv2.CAP_PROP_GAIN: int(s["gain"])}


def apply(s, cam):
    """Belichtung setzen. Rückgabe (ok, Meldung)."""
    if PLATFORM == "mac":
        return _mac(s)
    if PLATFORM == "linux":
        ok, msg = _linux(s, getattr(cam, "index", s["camera_index"]))
        if ok is not None:
            return ok, msg
    cam.set_props(cv_props(s))
    if PLATFORM == "win":
        e = "Auto" if s["auto_exposure"] else f"2^{round(math.log2(max(1e-4, int(s['exposure']) / 10000)))} s"
        return True, f"DirectShow: Belichtung {e}, Gain {s['gain']} (Kamera muss manuelle Belichtung unterstützen)"
    return True, "über OpenCV gesetzt (v4l2-ctl fehlt)"


def _ints(text):
    import re
    return [int(x) for x in re.findall(r"-?\d+", text or "")]


def read_back(s, cam=None):
    """Belichtung von der Kamera zurücklesen: {"exposure": int|None, "auto": bool|None} oder None."""
    if s["auto_exposure"]:
        return None
    if PLATFORM == "mac":
        exe = _which("uvc-util")
        if not exe:
            return None
        ok_e, out_e = _run([exe, "-I", str(s["uvc_device"]), "-g", "exposure-time-abs"])
        ok_m, out_m = _run([exe, "-I", str(s["uvc_device"]), "-g", "auto-exposure-mode"])
        e = _ints(out_e)[-1:] if ok_e else []
        m = _ints(out_m)[-1:] if ok_m else []
        return {"exposure": e[0] if e else None, "auto": (m[0] != 1) if m else None}
    if PLATFORM == "linux":
        exe = _which("v4l2-ctl")
        if not exe:
            return None
        dev = f"/dev/video{int(getattr(cam, 'index', s['camera_index']))}"
        for ctl in ("exposure_time_absolute", "exposure_absolute"):
            ok, out = _run([exe, "-d", dev, "-C", ctl])
            if ok and _ints(out):
                return {"exposure": _ints(out)[-1], "auto": None}
    return None


def verify(s, cam=None):
    """(True/False/None, Text) – None = nicht prüfbar."""
    rb = read_back(s, cam)
    if not rb or rb.get("exposure") is None:
        return None, "nicht prüfbar"
    want = int(s["exposure"])
    good = abs(rb["exposure"] - want) <= max(2, want * 0.05) and rb.get("auto") is not True
    return good, f"Kamera meldet Belichtung {rb['exposure']}" + (" (Auto aktiv)" if rb.get("auto") else "")

