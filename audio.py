# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Startsignal (Beep) des Reaktionstrainings mit Zeitstempel.

Zeitbasis: ``time.monotonic()`` – dieselbe Uhr, mit der die Kamera den Bildzeitpunkt eines Treffers festhält
(camera.Camera.hit_time). Die Systemuhr (``time.time``) wird für die Messung nicht benutzt, weil sie springen kann.

Genauer: sounddevice/PortAudio mit dauerhaft offenem Ausgabestrom. Der Ton wird im Audio-Callback gestartet; der
Zeitpunkt, an dem er den Lautsprecher erreicht (outputBufferDacTime), wird auf ``time.monotonic()`` umgerechnet.
Rückfall: Systemplayer (afplay / winsound / paplay·aplay·pw-play) mit geschätzter Latenz.

Die angegebene Unsicherheit (``uncertainty_s``) ist eine Schätzung, keine Messung: Ob der Ton tatsächlich zu dem
errechneten Zeitpunkt aus dem Lautsprecher kommt, hängt von Treiber, Gerät und Bluetooth-Verzögerung ab und wird von
LaserGun nicht überprüft.

``beep()`` meldet einen Fehler ehrlich: Kann kein Ton ausgegeben werden, ist die Rückgabe ``None`` und es gibt keinen
Zeitstempel – das Training bricht dann ab, statt eine Reaktionszeit zu einem Ton zu messen, der nie erklang.
"""
import logging
import math
import shutil
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger("lasergun.audio")
SR = 48000
BLOCK = 256                     # Audio-Blockgröße (ca. 5 ms)
SYSTEM_LATENCY = {"darwin": 0.09, "win32": 0.06}      # grobe Erfahrungswerte für Prozessstart + Ausgabe, sonst 0,08 s
UNCERTAINTY = {"präzise": 0.010, "Systemplayer": 0.080}   # Schätzung in Sekunden (nicht gemessen)


def tone(freq=2000.0, dur=0.20, vol=0.7):
    """Shot-Timer-Ton: Rechteck-ähnlich (Sinus + Obertöne), kurze Flanken gegen Knacken."""
    t = np.arange(int(SR * dur)) / SR
    x = np.sin(2 * math.pi * freq * t) + 0.3 * np.sin(2 * math.pi * 3 * freq * t) + 0.15 * np.sin(2 * math.pi * 5 * freq * t)
    ramp = int(SR * 0.004)
    env = np.ones_like(t)
    env[:ramp] = np.linspace(0, 1, ramp)
    env[-ramp:] = np.linspace(1, 0, ramp)
    return (vol * x / np.abs(x).max() * env).astype(np.float32)


class Beeper:
    def __init__(self, folder, freq=2000.0, dur=0.20, name="start_beep"):
        self.mode, self.stream, self.latency = "none", None, 0.0
        self._lock = threading.Lock()
        self._buf, self._pos, self._onset, self._started = None, 0, None, threading.Event()
        self._proc = None
        self._gen = 0                       # zählt Abbrüche (stop()): ein beep(), das einen Abbruch erlebt, spielt nichts mehr
        self.wav = Path(folder) / f"{name}.wav"
        self.wav.parent.mkdir(parents=True, exist_ok=True)
        data = tone(freq, dur)
        with wave.open(str(self.wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes((data * 32767).astype("<i2").tobytes())
        self._data = data
        try:
            import sounddevice as sd
            self.stream = sd.OutputStream(samplerate=SR, channels=1, dtype="float32", latency="low",
                                          blocksize=BLOCK, callback=self._cb)
            self.stream.start()
            self.latency = float(self.stream.latency)
            self.mode = "präzise"
            log.info("Audio: sounddevice, Ausgabelatenz %.1f ms", self.latency * 1000)
        except Exception as e:  # noqa: BLE001
            self.stream = None
            self.mode = "Systemplayer"
            self.latency = SYSTEM_LATENCY.get(sys.platform, 0.08)
            log.warning("Audio: sounddevice nicht verfügbar (%s) – Systemplayer, Latenz geschätzt %.0f ms",
                        e, self.latency * 1000)

    @property
    def precise(self):
        return self.stream is not None

    @property
    def uncertainty_s(self):
        """Geschätzte Unsicherheit des Startzeitpunkts in Sekunden (Schätzwert, nicht gemessen)."""
        return UNCERTAINTY.get(self.mode, UNCERTAINTY["Systemplayer"])

    def _cb(self, out, frames, tinfo, status):          # Audio-Thread
        with self._lock:
            if self._buf is None:
                out.fill(0)
                return
            if self._pos == 0:
                dac, cur = float(tinfo.outputBufferDacTime), float(tinfo.currentTime)
                lead = dac - cur if (dac > 0 and cur > 0 and 0 <= dac - cur < 1.0) else self.latency
                self._onset = time.monotonic() + lead
                self._started.set()
            chunk = self._buf[self._pos:self._pos + frames]
            out[:len(chunk), 0] = chunk
            out[len(chunk):] = 0
            self._pos += len(chunk)
            if self._pos >= len(self._buf):
                self._buf, self._pos = None, 0

    def beep(self):
        """Ton ausgeben. Rückgabe: ``time.monotonic()``-Zeitpunkt, zu dem der Ton hörbar beginnt – oder None, wenn kein Ton
        ausgegeben werden konnte (kein Abspielprogramm, Fehler beim Start) oder die Ausgabe durch stop() abgebrochen wurde."""
        gen = self._gen
        if self.stream is not None:
            with self._lock:
                self._started.clear()
                self._buf, self._pos, self._onset = self._data, 0, None
            if self._started.wait(0.5) and self._onset:
                return self._onset
            with self._lock:
                self._buf, self._pos = None, 0
            if self._gen != gen:
                return None                                  # abgebrochen, nicht „Callback reagiert nicht“: nichts mehr abspielen
            log.warning("Audio-Callback reagiert nicht – Rückfall auf Systemplayer")
        t0 = time.monotonic()
        try:
            if sys.platform == "win32":
                import winsound
                winsound.PlaySound(str(self.wav), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            else:
                player = shutil.which("afplay") or shutil.which("paplay") or shutil.which("aplay") or shutil.which("pw-play")
                if not player:
                    log.error("Kein Abspielprogramm gefunden (afplay/paplay/aplay/pw-play) – Startsignal nicht möglich")
                    return None
                self._proc = subprocess.Popen([player, str(self.wav)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:  # noqa: BLE001
            log.error("Startsignal fehlgeschlagen: %s", e)
            return None
        if self._gen != gen:                                 # Abbruch, während der Ton gestartet wurde
            self.stop()
            return None
        return t0 + (self.latency if self.mode == "Systemplayer" else SYSTEM_LATENCY.get(sys.platform, 0.08))

    def stop(self):
        """Laufende Wiedergabe sofort beenden (Abbruch des Trainings)."""
        with self._lock:
            self._gen += 1
            self._buf, self._pos, self._onset = None, 0, None
        self._started.set()                                  # ein wartendes beep() sofort wecken
        try:
            if sys.platform == "win32":
                import winsound
                winsound.PlaySound(None, winsound.SND_PURGE)
            elif self._proc is not None and self._proc.poll() is None:
                self._proc.terminate()
        except Exception:  # noqa: BLE001
            log.debug("Wiedergabe konnte nicht gestoppt werden", exc_info=True)

    def close(self):
        self.stop()
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:  # noqa: BLE001
                pass
            self.stream = None
