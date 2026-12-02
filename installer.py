#!/usr/bin/env python3
# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""LaserGun Installer – macOS / Linux / Windows (nur Python-Standardbibliothek).

Ablauf:
  1. Plattform prüfen      (OS, Architektur, Python, venv, Kamera, Speicherplatz)
  2. Repositories prüfen   (PyPI, OS-Paketquellen, GitHub/uvc-util bzw. piwheels)
  3. Installieren          (Dateien kopieren, Daten übernehmen, venv + Pakete, Werkzeuge)
  4. Verknüpfung anlegen   (Desktop + Startmenü/Programme)

Aufruf:  python3 installer.py [--target DIR] [--import-data DIR] [--yes] [--no-desktop]
         python3 installer.py --uninstall [--purge]
Normalerweise über install.sh (macOS/Linux) bzw. install.bat (Windows) gestartet.
"""
import argparse
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

APP = "LaserGun"
SRC = Path(__file__).resolve().parent
VERSION = (SRC / "VERSION").read_text().strip() if (SRC / "VERSION").exists() else "?"
MIN_PY = (3, 9)
FILES = ["app.py", "desktop.py", "drill.py", "dsb.py", "dsb_ui.py", "audio.py", "recovery.py", "daylight.py", "framelab.py", "camera.py", "camctl.py", "camdev.py", "circles.py", "game.py", "scoring.py", "storage.py", "run.py",
         "installer.py", "VERSION", "requirements.txt", "README.md", "CHANGELOG.md",
         "LICENSE", "THIRD-PARTY-NOTICES.md"]
DIRS = ["templates", "static", "scheiben", "assets"]
UVC_REPO = "https://github.com/jtfrey/uvc-util.git"
PYPI = "https://pypi.org/simple/flask/"
PIWHEELS = "https://www.piwheels.org/simple"
OS = "mac" if sys.platform == "darwin" else "win" if sys.platform.startswith("win") else "linux"

if OS == "win":
    os.system("")                              # ANSI-Farben in der Windows-Konsole
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001
        pass

C = {"ok": "\033[32m", "warn": "\033[33m", "err": "\033[31m", "h": "\033[1m", "dim": "\033[2m", "0": "\033[0m"}
if not sys.stdout.isatty():
    C = {k: "" for k in C}

ARGS = None
WARNINGS = []


def head(n, total, text):
    print(f"\n{C['h']}[{n}/{total}] {text}{C['0']}")


def ok(text):
    print(f"  {C['ok']}✔{C['0']} {text}")


def warn(text):
    WARNINGS.append(text)
    print(f"  {C['warn']}!{C['0']} {text}")


def fail(text, hint=""):
    print(f"  {C['err']}✘ {text}{C['0']}")
    if hint:
        print(f"    → {hint}")
    sys.exit(1)


def info(text):
    print(f"  {C['dim']}{text}{C['0']}")


def ask(q, default=True):
    if ARGS.yes:
        return default
    d = "J/n" if default else "j/N"
    try:
        a = input(f"  ? {q} [{d}] ").strip().lower()
    except EOFError:
        return default
    return default if not a else a in ("j", "ja", "y", "yes")


def run(cmd, check=True, quiet=False, **kw):
    if not quiet:
        info("$ " + " ".join(str(c) for c in cmd))
    r = subprocess.run([str(c) for c in cmd], **kw)
    if check and r.returncode != 0:
        raise RuntimeError(f"Befehl fehlgeschlagen ({r.returncode}): {' '.join(str(c) for c in cmd)}")
    return r


def out(cmd, timeout=15):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:  # noqa: BLE001
        return -1, str(e)


def reachable(url, timeout=10):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": f"{APP}-Installer/{VERSION}"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 400, str(r.status)
    except Exception as e:  # noqa: BLE001
        return False, str(getattr(e, "reason", e))


# ---------------------------------------------------------------------------
# Pfade
# ---------------------------------------------------------------------------
def default_target():
    home = Path.home()
    if OS == "win":
        return Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / APP
    if OS == "mac":
        return home / "Library" / "Application Support" / APP
    return Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")) / "lasergun"


def venv_python(target):
    return target / ".venv" / ("Scripts/python.exe" if OS == "win" else "bin/python")


def desktop_dir():
    if OS == "win":
        code, o = out(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"])
        if code == 0 and o.strip():
            return Path(o.strip().splitlines()[-1])
    if OS == "linux" and shutil.which("xdg-user-dir"):
        code, o = out(["xdg-user-dir", "DESKTOP"])
        if code == 0 and o.strip() and Path(o.strip()) != Path.home():
            return Path(o.strip())
    return Path.home() / "Desktop"


def linux_pm():
    for pm, inst in (("apt-get", ["apt-get", "install", "-y"]), ("dnf", ["dnf", "install", "-y"]),
                     ("pacman", ["pacman", "-S", "--noconfirm", "--needed"]), ("zypper", ["zypper", "--non-interactive", "install"])):
        if shutil.which(pm):
            return pm, inst
    return None, None


def linux_pkgs(pm, what):
    names = {
        "v4l": {"apt-get": ["v4l-utils"], "dnf": ["v4l-utils"], "pacman": ["v4l-utils"], "zypper": ["v4l-utils"]},
        # Reaktionstraining: Startsignal mit Zeitstempel über PortAudio (sounddevice); ohne läuft der Systemplayer
        "audio": {"apt-get": ["libportaudio2"], "dnf": ["portaudio"], "pacman": ["portaudio"], "zypper": ["libportaudio2"]},
        # Qt 6.5+ (Desktop-Oberfläche) braucht unter X11 libxcb-cursor, fehlt auf vielen Distributionen
        "qt": {"apt-get": ["libxcb-cursor0", "libegl1"], "dnf": ["xcb-util-cursor", "mesa-libEGL"],
               "pacman": ["xcb-util-cursor"], "zypper": ["libxcb-cursor0"]},
        "cv": {"apt-get": ["python3-opencv", "python3-numpy", "python3-flask"],
               "dnf": ["python3-opencv", "python3-numpy", "python3-flask"],
               "pacman": ["python-opencv", "python-numpy", "python-flask"],
               "zypper": ["python3-opencv", "python3-numpy", "python3-Flask"]},
    }
    return names[what].get(pm, [])


def sudo(cmd):
    if os.geteuid() == 0:
        return run(cmd, check=False).returncode == 0
    if not shutil.which("sudo"):
        warn("sudo nicht vorhanden – bitte als root ausführen: " + " ".join(cmd))
        return False
    return run(["sudo"] + cmd, check=False).returncode == 0


# ---------------------------------------------------------------------------
# 1. Plattform
# ---------------------------------------------------------------------------
def check_platform(target):
    head(1, 4, "Plattform prüfen")
    plat = {"os": OS, "arch": platform.machine().lower(), "system_pkgs": False}
    if OS == "mac":
        ok(f"macOS {platform.mac_ver()[0]} ({plat['arch']})")
    elif OS == "win":
        ok(f"Windows {platform.release()} (Build {platform.version()}, {plat['arch']})")
    else:
        name = "Linux"
        try:
            rel = dict(l.split("=", 1) for l in Path("/etc/os-release").read_text().splitlines() if "=" in l)
            name = rel.get("PRETTY_NAME", name).strip('"')
        except Exception:  # noqa: BLE001
            pass
        ok(f"{name} ({plat['arch']})")

    bits = struct.calcsize("P") * 8
    if plat["arch"] in ("armv6l", "armv7l") or ARGS.system_packages:
        plat["system_pkgs"] = True
        ok(f"{bits}-bit ARM/Systempakete-Modus – OpenCV/NumPy/Flask kommen aus den Paketquellen")
    elif bits != 64:
        fail(f"{bits}-bit Python – OpenCV-Pakete gibt es nur für 64-bit.", "64-bit Python installieren.")
    else:
        ok("64-bit")

    v = sys.version_info
    if v < MIN_PY:
        fail(f"Python {v.major}.{v.minor} zu alt (min. {MIN_PY[0]}.{MIN_PY[1]}).", "Neueres Python installieren, Installer erneut starten.")
    ok(f"Python {v.major}.{v.minor}.{v.micro} ({sys.executable})")
    if v >= (3, 14):
        warn("Sehr neues Python – falls Pakete fehlen: Python 3.12 verwenden.")

    try:
        import ensurepip  # noqa: F401
        import venv  # noqa: F401
        ok("venv/ensurepip vorhanden")
    except ImportError:
        hint = "sudo apt install python3-venv" if OS == "linux" else "Python vollständig installieren."
        fail("Python-Modul venv/ensurepip fehlt.", hint)

    # Kamera
    if OS == "linux":
        cams = sorted(str(p) for p in Path("/dev").glob("video*"))
        ok(f"Kamerageräte: {', '.join(cams)}") if cams else warn("Keine /dev/video* gefunden – Kamera anschließen.")
        import grp
        try:
            members = grp.getgrnam("video").gr_mem
            user = os.environ.get("USER") or os.getlogin()
            if user in members or os.getgid() == grp.getgrnam("video").gr_gid or os.geteuid() == 0:
                ok("Benutzer in Gruppe 'video'")
            else:
                plat["need_video_group"] = user
                warn(f"Benutzer '{user}' nicht in Gruppe 'video' – wird in Schritt 3 angeboten.")
        except (KeyError, OSError):
            pass
    elif OS == "mac":
        code, o = out(["system_profiler", "SPCameraDataType"], 20)
        names = [l.strip().rstrip(":") for l in o.splitlines() if l.startswith("    ") and l.strip().endswith(":")]
        ok(f"Kameras: {', '.join(names)}") if names else warn("Keine Kamera gefunden (oder nicht abfragbar).")
        info("Kamerazugriff: Systemeinstellungen › Datenschutz › Kamera › Terminal erlauben.")
    else:
        code, o = out(["powershell", "-NoProfile", "-Command",
                       "Get-PnpDevice -Class Camera,Image -Status OK -ErrorAction SilentlyContinue | "
                       "Select-Object -ExpandProperty FriendlyName"], 30)
        names = [l.strip() for l in o.splitlines() if l.strip()] if code == 0 else []
        ok(f"Kameras: {', '.join(names)}") if names else warn("Keine Kamera gefunden (oder nicht abfragbar).")
        info("Kamerazugriff: Einstellungen › Datenschutz › Kamera › 'Desktop-Apps Zugriff erlauben'.")

    probe = target
    while not probe.exists():
        probe = probe.parent
    free = shutil.disk_usage(probe).free / 2**20
    if free < 600:
        fail(f"Nur {free:.0f} MB frei in {probe}.", "Mind. 600 MB freimachen oder --target wählen.")
    ok(f"Ziel: {target}  ({free / 1024:.1f} GB frei)")
    return plat


# ---------------------------------------------------------------------------
# 2. Repositories / Abhängigkeiten
# ---------------------------------------------------------------------------
def check_repos(plat):
    head(2, 4, "Repositories & Abhängigkeiten prüfen")
    need = {"pypi": not plat["system_pkgs"], "uvc": False, "apt": []}
    if need["pypi"]:
        r, msg = reachable(PYPI)
        if not r:
            fail(f"PyPI nicht erreichbar ({msg}).", "Internet/Proxy prüfen (HTTPS_PROXY), dann erneut starten.")
        ok("PyPI erreichbar (flask, opencv-python-headless, numpy)")

    if OS == "linux":
        pm, _ = linux_pm()
        ok(f"Paketverwaltung: {pm}") if pm else warn("Keine bekannte Paketverwaltung – Systempakete manuell installieren.")
        if plat["system_pkgs"]:
            r, _ = reachable(PIWHEELS)
            info(f"piwheels {'erreichbar' if r else 'nicht erreichbar'} (nur Info)")
            need["apt"] += linux_pkgs(pm, "cv")
        if shutil.which("v4l2-ctl"):
            ok("v4l2-ctl vorhanden (Belichtungssteuerung)")
        else:
            warn("v4l2-ctl fehlt (Paket v4l-utils) – wird in Schritt 3 installiert.")
            need["apt"] += linux_pkgs(pm, "v4l")
        if not plat["system_pkgs"]:
            code, o = out(["sh", "-c", "ldconfig -p 2>/dev/null | grep -c 'libxcb-cursor.so.0'"])
            if o.strip().isdigit() and int(o.strip()) > 0:
                ok("Qt-Systembibliotheken vorhanden (libxcb-cursor)")
            else:
                warn("libxcb-cursor fehlt (Desktop-Oberfläche) – wird in Schritt 3 installiert.")
                need["apt"] += linux_pkgs(pm, "qt")
        code, o = out(["sh", "-c", "ldconfig -p 2>/dev/null | grep -c 'libportaudio.so.2'"])
        if o.strip().isdigit() and int(o.strip()) > 0:
            ok("PortAudio vorhanden (Startsignal des Reaktionstrainings)")
        else:
            warn("PortAudio fehlt (genauer Startzeitpunkt im Reaktionstraining) – wird in Schritt 3 installiert; ohne läuft der Systemplayer.")
            need["apt"] += linux_pkgs(pm, "audio")
        plat["pm"] = pm
    elif OS == "mac":
        if shutil.which("uvc-util"):
            ok(f"uvc-util vorhanden ({shutil.which('uvc-util')})")
        else:
            code, _ = out(["xcode-select", "-p"])
            has_cc = code == 0 and shutil.which("git") and shutil.which("clang")
            r, msg = reachable("https://github.com/jtfrey/uvc-util")
            if has_cc and r:
                ok("GitHub erreichbar, Xcode-CLT vorhanden – uvc-util wird gebaut (Belichtungssteuerung)")
                need["uvc"] = True
            else:
                warn("uvc-util kann nicht gebaut werden (" + ("keine Xcode Command Line Tools: xcode-select --install"
                     if not has_cc else f"GitHub nicht erreichbar: {msg}") + "). App läuft trotzdem, Belichtung dann manuell.")
    else:
        ok("Belichtung über DirectShow (keine Zusatzsoftware nötig)")
    return need


# ---------------------------------------------------------------------------
# 3. Installation
# ---------------------------------------------------------------------------
def _writable(path):
    """Schreibschutz/Sperr-Flags entfernen (Rechte werden nicht mehr aus der Quelle übernommen)."""
    try:
        if hasattr(os, "chflags"):
            os.chflags(path, 0, follow_symlinks=False)
    except OSError:
        pass
    try:
        os.chmod(path, 0o755 if os.path.isdir(path) else 0o644)
    except OSError:
        pass


def _rm_error(func, path, _exc):
    _writable(os.path.dirname(path))
    _writable(path)
    func(path)


def rmtree(path):
    if Path(path).exists():
        shutil.rmtree(path, onerror=_rm_error)


def copy_file(src, dst):
    """Inhalt kopieren, Zieldatei vorher entsperren/entfernen; Rechte 644 bzw. 755 (Skripte)."""
    dst = Path(dst)
    if dst.exists() or dst.is_symlink():
        _writable(dst)
        dst.unlink()
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o755 if Path(src).suffix in (".sh", ".command") or Path(src).name in ("installer.py", "run.py") else 0o644)
    return str(dst)


def copy_tree(src, dst, ignore=None):
    rmtree(dst)
    shutil.copytree(src, dst, ignore=ignore, copy_function=copy_file)
    for root, dirs, _ in os.walk(dst):
        for d in dirs:
            os.chmod(os.path.join(root, d), 0o755)
    os.chmod(dst, 0o755)


def copy_app(target):
    target.mkdir(parents=True, exist_ok=True)
    old = (target / "VERSION").read_text().strip() if (target / "VERSION").exists() else None
    if SRC == target:
        ok("Installer läuft im Zielordner – Dateien bleiben")
        return
    _writable(target)
    for f in FILES:
        if (SRC / f).exists():
            copy_file(SRC / f, target / f)
    for d in DIRS:
        if (SRC / d).exists():
            copy_tree(SRC / d, target / d, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    ok(f"Programmdateien kopiert ({'Update ' + old + ' → ' if old else ''}{VERSION})")


def import_data(target):
    src = Path(ARGS.import_data).expanduser() if ARGS.import_data else None
    if not src and OS == "mac" and not (target / "data").exists():
        cand = Path("/Applications/lasergun/data")
        if cand.exists() and ask(f"Vorhandene Daten aus {cand} übernehmen (Sessions, Serien, Kalibrierung)?"):
            src = cand
    if not src:
        if (target / "data").exists():
            ok("Vorhandene Daten bleiben erhalten")
        return
    if src.name != "data" and (src / "data").exists():
        src = src / "data"
    if not (src / "lasergun.db").exists() and not (src / "settings.json").exists():
        warn(f"{src} enthält keine LaserGun-Daten – übersprungen.")
        return
    dst = target / "data"
    if dst.exists():
        bak = target / f"data.bak-{time.strftime('%Y%m%d-%H%M%S')}"
        dst.rename(bak)
        info(f"Bisherige Daten gesichert: {bak.name}")
    copy_tree(src, dst)
    ok(f"Daten übernommen aus {src}")


def make_venv(target, plat):
    py = venv_python(target)
    if py.exists():
        code, o = out([str(py), "-c", "import sys;print('%d.%d' % sys.version_info[:2])"])
        if code != 0 or o.strip() != f"{sys.version_info[0]}.{sys.version_info[1]}":
            info("Vorhandene Python-Umgebung passt nicht – wird neu angelegt")
            rmtree(target / ".venv")
    if not py.exists():
        cmd = [sys.executable, "-m", "venv"]
        if plat["system_pkgs"]:
            cmd.append("--system-site-packages")
        run(cmd + [str(target / ".venv")])
    ok("Python-Umgebung (.venv)")
    if plat["system_pkgs"]:
        return py
    run([py, "-m", "pip", "install", "--upgrade", "pip", "-q", "--disable-pip-version-check"])
    run([py, "-m", "pip", "install", "-r", str(target / "requirements.txt"), "--disable-pip-version-check"])
    # Optional: genauer Startzeitpunkt für das Reaktionstraining. Ein Fehler hier darf die Installation nicht verhindern.
    code, o = out([py, "-m", "pip", "install", "sounddevice>=0.4", "-q", "--disable-pip-version-check"], 600)
    if code == 0:
        ok("sounddevice (optional, Startsignal des Reaktionstrainings)")
    else:
        warn("sounddevice lässt sich nicht installieren – das Reaktionstraining nutzt den Systemplayer (Zeiten unsicherer).")
    return py


def verify(py):
    code, o = out([str(py), "-W", "ignore", "-c", "import cv2, flask, numpy; from importlib.metadata import version as v; "
                   "print('VER', cv2.__version__, v('flask'), numpy.__version__)"], 120)
    if code != 0:
        fail("Pakete lassen sich nicht laden:\n" + o[-800:], "Ausgabe prüfen; ggf. mit --system-packages (Linux) erneut.")
    line = next((l for l in o.splitlines() if l.startswith("VER ")), "VER ? ? ?")
    cv, fl, np_ = line.split()[1:4]
    ok(f"OpenCV {cv} · Flask {fl} · NumPy {np_}")
    code, o = out([str(py), "-c", "import PySide6, PySide6.QtWidgets; print('QT', PySide6.__version__)"], 120)
    q = next((l for l in o.splitlines() if l.startswith("QT ")), None)
    if code == 0 and q:
        ok(f"Desktop-Oberfläche: PySide6 {q.split()[1]}")
    else:
        warn("PySide6 nicht verfügbar – LaserGun startet mit Browser-Oberfläche.")
    code, o = out([str(py), "-c", "import sounddevice as sd; print('SD', sd.__version__, len(sd.query_devices()))"], 60)
    sd_line = next((l for l in o.splitlines() if l.startswith("SD ")), None)
    if code == 0 and sd_line and int(sd_line.split()[2]) > 0:
        ok(f"Audio: sounddevice {sd_line.split()[1]} ({sd_line.split()[2]} Geräte) – genauer Startzeitpunkt")
    elif code == 0 and sd_line:
        warn("sounddevice installiert, aber kein Audiogerät gefunden – das Startsignal läuft ggf. über den Systemplayer.")
    else:
        warn("sounddevice/PortAudio nicht nutzbar – Startsignal über Systemplayer (Reaktionszeiten ± einige 10 ms unsicherer).")


def build_uvc(target):
    tmp = Path(tempfile.mkdtemp(prefix="uvc-util-"))
    try:
        run(["git", "clone", "--depth", "1", UVC_REPO, tmp / "uvc-util"])
        s = tmp / "uvc-util" / "src"
        (target / "bin").mkdir(exist_ok=True)
        run(["clang", "-o", target / "bin" / "uvc-util", "-framework", "IOKit", "-framework", "Foundation",
             "uvc-util.m", "UVCController.m", "UVCType.m", "UVCValue.m"], cwd=s)
        ok(f"uvc-util gebaut → {target / 'bin' / 'uvc-util'}")
    except Exception as e:  # noqa: BLE001
        warn(f"uvc-util-Build fehlgeschlagen ({e}) – Belichtung dann über Kamera-Tool einstellen.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install(target, plat, need):
    head(3, 4, "Installieren")
    if OS == "linux" and need["apt"]:
        pkgs = sorted(set(need["apt"]))
        if plat.get("pm") and ask(f"Systempakete installieren ({' '.join(pkgs)}) – benötigt sudo?"):
            if plat["pm"] == "apt-get":
                sudo(["apt-get", "update"])
            _, inst = linux_pm()
            if sudo(inst + pkgs):
                ok("Systempakete installiert")
            else:
                warn("Systempakete nicht vollständig installiert.")
        elif plat["system_pkgs"]:
            fail("Systempakete (OpenCV/NumPy/Flask) werden im ARM-Modus benötigt.", "sudo apt install " + " ".join(pkgs))
    copy_app(target)
    import_data(target)
    py = make_venv(target, plat)
    verify(py)
    if need["uvc"]:
        build_uvc(target)
    if OS == "linux" and plat.get("need_video_group"):
        u = plat["need_video_group"]
        if ask(f"Benutzer '{u}' zur Gruppe 'video' hinzufügen (sudo)?"):
            if sudo(["usermod", "-aG", "video", u]):
                ok("Gruppe 'video' gesetzt – einmal ab- und wieder anmelden.")
    return py


# ---------------------------------------------------------------------------
# 4. Verknüpfungen
# ---------------------------------------------------------------------------
def _ps(script):
    code, o = out(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], 60)
    if code != 0:
        raise RuntimeError(o.strip()[-400:])


def _lnk(path, target_exe, workdir, icon, desc):
    q = lambda s: str(s).replace("'", "''")  # noqa: E731
    _ps(f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(path)}');"
        f"$s.TargetPath='{q(target_exe)}';$s.WorkingDirectory='{q(workdir)}';"
        f"$s.IconLocation='{q(icon)},0';$s.Description='{q(desc)}';$s.Save()")


def shortcuts(target):
    head(4, 4, "Verknüpfung anlegen")
    made = []
    if OS == "win":
        cmd = target / "LaserGun.cmd"
        cmd.write_text('@echo off\r\ntitle LaserGun\r\ncd /d "%~dp0"\r\n".venv\\Scripts\\python.exe" run.py\r\n'
                       'if errorlevel 1 pause\r\n', encoding="ascii")
        (target / "Deinstallieren.cmd").write_text(
            '@echo off\r\ncd /d "%~dp0"\r\n".venv\\Scripts\\python.exe" installer.py --uninstall\r\npause\r\n', encoding="ascii")
        code, o = out(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Programs')"])
        places = [Path(o.strip().splitlines()[-1])] if code == 0 and o.strip() else []
        if not ARGS.no_desktop:
            places.append(desktop_dir())
        for p in places:
            lnk = p / f"{APP}.lnk"
            try:
                _lnk(lnk, cmd, target, target / "assets" / "icon.ico", f"{APP} {VERSION} – Dry-Fire-Lasertrainer")
                made.append(str(lnk))
                ok(f"Verknüpfung: {lnk}")
            except Exception as e:  # noqa: BLE001
                warn(f"Verknüpfung {lnk} nicht angelegt: {e}")
    elif OS == "mac":
        apps = Path.home() / "Applications"
        bundle = apps / f"{APP}.app"
        if bundle.exists():
            rmtree(bundle)
        (bundle / "Contents" / "MacOS").mkdir(parents=True)
        (bundle / "Contents" / "Resources").mkdir()
        copy_file(target / "assets" / "icon.icns", bundle / "Contents" / "Resources" / "icon.icns")
        (bundle / "Contents" / "Info.plist").write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>{APP}</string>
  <key>CFBundleDisplayName</key><string>{APP}</string>
  <key>CFBundleIdentifier</key><string>local.lasergun.app</string>
  <key>CFBundleShortVersionString</key><string>{VERSION}</string>
  <key>CFBundleVersion</key><string>{VERSION}</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>{APP}</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>LSMinimumSystemVersion</key><string>10.15</string>
</dict></plist>
""")
        exe = bundle / "Contents" / "MacOS" / APP
        exe.write_text(f"""#!/bin/bash
# Startet LaserGun im Terminal (Terminal hat das Kamerarecht) und öffnet den Browser.
DIR={_sh_quote(str(target))}
exec osascript -e 'on run argv' -e 'tell application "Terminal"' -e 'activate' \\
  -e 'do script "cd " & quoted form of (item 1 of argv) & " && ./.venv/bin/python run.py"' \\
  -e 'end tell' -e 'end run' "$DIR"
""")
        exe.chmod(0o755)
        out(["touch", str(bundle)])
        made.append(str(bundle))
        ok(f"App: {bundle}  (in Launchpad/Spotlight, ins Dock ziehbar)")
        if not ARGS.no_desktop:
            link = desktop_dir() / f"{APP}.app"
            try:
                if link.is_symlink() or link.exists():
                    link.unlink()
                link.symlink_to(bundle)
                made.append(str(link))
                ok(f"Desktop: {link}")
            except OSError as e:
                warn(f"Desktop-Verknüpfung nicht angelegt: {e}")
        un = target / "uninstall.sh"
        un.write_text('#!/bin/sh\ncd "$(dirname "$0")" && exec ./.venv/bin/python installer.py --uninstall "$@"\n')
        un.chmod(0o755)
    else:
        sh = target / "lasergun.sh"
        sh.write_text('#!/bin/sh\ncd "$(dirname "$0")" && exec ./.venv/bin/python run.py "$@"\n')
        sh.chmod(0o755)
        un = target / "uninstall.sh"
        un.write_text('#!/bin/sh\ncd "$(dirname "$0")" && exec ./.venv/bin/python installer.py --uninstall "$@"\n')
        un.chmod(0o755)
        entry = f"""[Desktop Entry]
Type=Application
Version=1.0
Name={APP}
Comment=Dry-Fire-Lasertrainer {VERSION}
Exec="{sh}"
Path={target}
Icon={target / 'assets' / 'icon.png'}
Terminal=false
Categories=Game;Sports;
StartupNotify=false
"""
        appdir = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "applications"
        places = [appdir] + ([] if ARGS.no_desktop else [desktop_dir()])
        for p in places:
            if p == desktop_dir() and not p.exists():
                warn(f"Kein Desktop-Ordner ({p}) – nur Menüeintrag.")
                continue
            p.mkdir(parents=True, exist_ok=True)
            f = p / "lasergun.desktop"
            f.write_text(entry)
            f.chmod(0o755)
            if p != appdir and shutil.which("gio"):
                out(["gio", "set", str(f), "metadata::trusted", "true"])
            made.append(str(f))
            ok(f"Verknüpfung: {f}")
        if shutil.which("update-desktop-database"):
            out(["update-desktop-database", str(appdir)])
    (target / "install.json").write_text(json.dumps(
        {"version": VERSION, "installed": time.strftime("%Y-%m-%d %H:%M"), "os": OS, "shortcuts": made}, indent=2))
    return made


def _sh_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


# ---------------------------------------------------------------------------
# Deinstallation
# ---------------------------------------------------------------------------
def uninstall(target):
    print(f"{C['h']}{APP} deinstallieren – {target}{C['0']}")
    meta = target / "install.json"
    shortcuts_ = json.loads(meta.read_text()).get("shortcuts", []) if meta.exists() else []
    if not (ARGS.yes or ask("Wirklich deinstallieren?", False)):
        return
    for s in shortcuts_:
        p = Path(s)
        try:
            if p.is_symlink() or p.is_file():
                p.unlink()
            elif p.is_dir():
                rmtree(p)
            ok(f"entfernt: {p}")
        except OSError as e:
            warn(f"{p}: {e}")
    keep = not ARGS.purge and (target / "data").exists() and ask("Trainingsdaten (data/) behalten?", True)
    for item in list(target.iterdir()) if target.exists() else []:
        if keep and item.name.startswith("data"):
            continue
        if OS == "win" and item.name in (".venv", "Deinstallieren.cmd"):
            continue          # laufen gerade – unten verzögert per cmd entfernen
        try:
            rmtree(item) if item.is_dir() else (_writable(item), item.unlink())
        except OSError as e:
            warn(f"{item}: {e}")
    if OS == "win":
        tail = (f'rmdir /s /q "{target / ".venv"}" & del /q "{target / "Deinstallieren.cmd"}"' if keep
                else f'rmdir /s /q "{target}"')
        subprocess.Popen(f'cmd /c ping -n 4 127.0.0.1 >nul & {tail}', shell=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    elif not keep:
        rmtree(target)
    ok("Deinstalliert" + (f" – Daten liegen weiter in {target / 'data'}" if keep else ""))


# ---------------------------------------------------------------------------
def main():
    global ARGS
    p = argparse.ArgumentParser(description=f"{APP} {VERSION} Installer")
    p.add_argument("--target", help="Installationsordner")
    p.add_argument("--import-data", help="Daten einer bestehenden Installation übernehmen (Ordner mit data/)")
    p.add_argument("--yes", "-y", action="store_true", help="alle Fragen mit Standard beantworten")
    p.add_argument("--no-desktop", action="store_true", help="keine Desktop-Verknüpfung")
    p.add_argument("--system-packages", action="store_true", help="Linux: OpenCV/NumPy/Flask aus Paketquellen")
    p.add_argument("--uninstall", action="store_true")
    p.add_argument("--purge", action="store_true", help="bei --uninstall auch Daten löschen")
    ARGS = p.parse_args()
    target = Path(ARGS.target).expanduser().resolve() if ARGS.target else (
        SRC if ARGS.uninstall and (SRC / "install.json").exists() else default_target())

    if ARGS.uninstall:
        uninstall(target)
        return
    print(f"{C['h']}{APP} {VERSION} – Installer ({OS}){C['0']}")
    plat = check_platform(target)
    need = check_repos(plat)
    try:
        install(target, plat, need)
        shortcuts(target)
    except RuntimeError as e:
        fail(str(e), "Ausgabe oben prüfen und Installer erneut starten.")
    print(f"\n{C['ok']}{C['h']}Fertig – {APP} {VERSION} installiert.{C['0']}")
    print(f"  Start: Verknüpfung '{APP}' (Desktop/Programme) – öffnet Browser auf http://127.0.0.1:5001")
    print(f"  Ordner: {target}")
    if WARNINGS:
        print(f"  {C['warn']}Hinweise:{C['0']}")
        for w in WARNINGS:
            print(f"   - {w}")


if __name__ == "__main__":
    main()
