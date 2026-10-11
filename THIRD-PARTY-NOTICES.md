# Drittsoftware

LaserGun selbst steht unter der GNU General Public License v3.0 oder später (siehe `LICENSE`).
Der Installer lädt folgende Pakete aus PyPI in die App-eigene Python-Umgebung (`.venv`); sie sind nicht Teil dieses Pakets und behalten ihre eigenen Lizenzen:

| Paket | Lizenz |
|---|---|
| Flask, Werkzeug, Jinja2, MarkupSafe, itsdangerous, click | BSD-3-Clause |
| blinker | MIT |
| NumPy | BSD-3-Clause |
| opencv-python-headless (OpenCV) | Apache-2.0 (OpenCV), MIT (Python-Paketierung) |
| PySide6-Essentials (Qt for Python, Qt 6) | LGPL-3.0 (alternativ kommerziell) |
| pyobjc-framework-AVFoundation (nur macOS) | MIT |
| sounddevice (PortAudio), optional für das Reaktionstraining | MIT |

macOS: `uvc-util` (https://github.com/jtfrey/uvc-util) wird vom Installer lokal aus dem Quellcode gebaut; es gilt die Lizenz des Projekts.
Linux: `v4l-utils` kommt aus den Paketquellen der Distribution.

Maßgeblich sind jeweils die Lizenztexte der Projekte.
