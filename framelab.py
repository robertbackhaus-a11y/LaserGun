#!/usr/bin/env python3
# Copyright (C) 2026 Robert Backhaus
# SPDX-License-Identifier: GPL-3.0-or-later
"""Diagnosewerkzeug: unveränderte Kameraframes aufzeichnen, wiedergeben und mit den Erkennungsarten vergleichen (CV-11).

    python framelab.py record --seconds 20 --out DIR [--note TEXT] [--shots N]   Aufnahme mit der Kamera der Anwendung (LaserGun beenden)
    python framelab.py replay DIR [--modes classic robust experimental] [--truth truth.json]   Aufnahme auswerten
    python framelab.py compare DIR [DIR …] [--modes …]                                          mehrere Aufnahmen als Tabelle

Eine Aufnahme ist ein Ordner mit ``meta.json`` (Kameraeinstellungen, tatsächlicher Modus, Erkennungseinstellungen, Versionen),
``frames.jsonl`` (je Bild: Nummer, monotoner Zeitstempel, Wanduhrzeit, Datei) und ``000000.png`` … (verlustfrei, unverändert).
Optional ``truth.json``: ``{"shots": [{"frame": 120, "x": 0.5, "y": 0.4}], "tolerance_frames": 2}`` – bekannte Laserpulse.

Grenze: Ein aufgezeichnetes Bild enthält nur, was der Kamerasensor erfasst hat; ein ganz verpasster Laserpuls lässt sich durch Wiedergabe
nicht rekonstruieren. Aufnahmen gehören nicht ins Git (sie sind groß); sie liegen lokal, zum Beispiel unter ``C:\\tools\\LaserGun_recordings``."""
import argparse
import json
import platform
import queue
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

import camera
import daylight

MODES = ["classic", "robust", "experimental"]
PNG_LEVEL = 1                      # schnell genug für 30 fps, verlustfrei
MAX_FRAMES = 1800                  # Obergrenze je Aufnahme (60 s bei 30 fps)


# ---------------------------------------------------------------------------------------------------------------------
# Aufzeichnung
# ---------------------------------------------------------------------------------------------------------------------
class Recorder:
    """Schreibt Frames in einem eigenen Thread, damit die Kameraschleife nicht gebremst wird. Ist die Warteschlange voll, wird das Bild
    gezählt (``dropped``) und ausgelassen – das steht in meta.json; eine Aufnahme mit Lücken ist daran zu erkennen."""

    def __init__(self, folder, meta=None, max_frames=MAX_FRAMES, queue_size=64):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        if any(self.folder.glob("*.png")):
            raise FileExistsError(f"{self.folder} enthält schon eine Aufnahme")
        self.meta = dict(meta or {})
        self.max_frames = max_frames
        self.n = self.dropped = 0
        self.t_first = self.t_last = None
        self._q = queue.Queue(queue_size)
        self._log = open(self.folder / "frames.jsonl", "w", encoding="utf-8")
        self._thread = threading.Thread(target=self._run, daemon=True, name="lasergun-recorder")
        self._thread.start()
        self.write_meta()

    def add(self, frame, t_mono):
        """Als frame_tap der Kamera verwendbar. Gibt False zurück, wenn das Bild nicht aufgenommen wurde."""
        if self.n + self._q.qsize() >= self.max_frames:
            return False
        try:
            self._q.put_nowait((frame, t_mono, time.time()))
        except queue.Full:
            self.dropped += 1
            return False
        return True

    def _run(self):
        while True:
            item = self._q.get()
            if item is None:
                return
            frame, t, wall = item
            name = f"{self.n:06d}.png"
            if not cv2.imwrite(str(self.folder / name), frame, [cv2.IMWRITE_PNG_COMPRESSION, PNG_LEVEL]):
                self.dropped += 1
                continue
            self._log.write(json.dumps({"i": self.n, "t": t, "wall": wall, "file": name}) + "\n")
            self.t_first = t if self.t_first is None else self.t_first
            self.t_last = t
            self.n += 1

    def write_meta(self):
        self.meta.update(frames=self.n, dropped=self.dropped, duration_s=round((self.t_last - self.t_first), 3) if self.n > 1 else 0.0)
        (self.folder / "meta.json").write_text(json.dumps(self.meta, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    def close(self):
        self._q.put(None)
        self._thread.join(30)
        self._log.close()
        self.write_meta()
        return self.n


# ---------------------------------------------------------------------------------------------------------------------
# Wiedergabe
# ---------------------------------------------------------------------------------------------------------------------
def load(folder):
    folder = Path(folder)
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    entries = [json.loads(line) for line in (folder / "frames.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return meta, entries


def frames(folder, entries):
    for e in entries:
        img = cv2.imread(str(Path(folder) / e["file"]), cv2.IMREAD_COLOR)
        if img is None:
            raise IOError(f"Bild {e['file']} nicht lesbar")
        yield img


def run_detector(frames_iter, times, mode, threshold=45, min_area=3, cooldown=0.25, region=None):
    """Alle Bilder durch eine Erkennungsart schicken, wie die Kameraschleife (Sperrzeit nach Zeitstempeln).
    Rückgabe: {"hits": [...], "ms": [Verarbeitungszeit je Bild], "white": [Anteil weißer Pixel im Bereich]}."""
    det = camera.Detector(mode)
    det.set_region(region)
    hits, ms, white, last = [], [], [], -1e9
    for i, (frame, t) in enumerate(zip(frames_iter, times)):
        h, w = frame.shape[:2]
        t0 = time.perf_counter()
        peak, hit = det.step(frame, threshold, min_area, t - last >= cooldown)
        ms.append((time.perf_counter() - t0) * 1000)
        if hit:
            last = t
            hits.append({"frame": i, "t": t, "x": hit[0] / w, "y": hit[1] / h, "px": (hit[0], hit[1]), "peak": hit[2]})
        wf = daylight.white_fraction(frame, region)
        white.append(wf if wf is not None else 0.0)
    return {"hits": hits, "ms": ms, "white": white}


def score(hits, truth=None, n_frames=0, duration_s=0.0, tolerance_frames=2, size=None, pos_tol=0.03):
    """Treffer gegen bekannte Laserpulse (truth: Liste {"frame", "x"?, "y"?}) auswerten. Ohne truth nur Zählung."""
    out = {"detected": len(hits)}
    if truth is None:
        return out
    left = list(truth)
    tp, errs = 0, []
    for h in hits:
        m = next((s for s in left if abs(s["frame"] - h["frame"]) <= tolerance_frames), None)
        if m is None:
            continue
        left.remove(m)
        tp += 1
        if "x" in m and "y" in m:
            errs.append(float(np.hypot(h["x"] - m["x"], h["y"] - m["y"])))
    fp = len(hits) - tp
    out.update(truth=len(truth), tp=tp, fn=len(truth) - tp, fp=fp, recall=(tp / len(truth)) if truth else None,
               fp_per_min=(fp / (duration_s / 60.0)) if duration_s > 0 else None,
               pos_err=float(np.mean(errs)) if errs else None,
               pos_err_px=float(np.mean(errs) * size[0]) if errs and size else None,
               pos_ok=sum(1 for e in errs if e <= pos_tol))
    return out


def evaluate(folder, modes=("classic", "robust", "experimental"), truth_file=None, region=None):
    """Aufnahme mit den genannten Erkennungsarten auswerten. Einstellungen (Schwelle, Mindestgröße, Sperrzeit) wie bei der Aufnahme."""
    meta, entries = load(folder)
    s = meta.get("settings", {})
    threshold, min_area, cooldown = s.get("threshold", 45), s.get("min_area", 3), s.get("cooldown_ms", 250) / 1000.0
    truth = None
    tol = 2
    p = Path(truth_file) if truth_file else Path(folder) / "truth.json"
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        truth, tol = data.get("shots", []), data.get("tolerance_frames", 2)
    elif meta.get("shots") is not None:
        truth = None
    times = [e["t"] for e in entries]
    first = next(frames(folder, entries[:1]), None)
    size = (first.shape[1], first.shape[0]) if first is not None else None
    res = {}
    for mode in modes:
        r = run_detector(frames(folder, entries), times, mode, threshold, min_area, cooldown, region)
        sc = score(r["hits"], truth, len(entries), meta.get("duration_s", 0.0), tol, size)
        sc.update(frames=len(entries), ms_mean=float(np.mean(r["ms"])) if r["ms"] else None,
                  ms_p95=float(np.percentile(r["ms"], 95)) if r["ms"] else None, ms_max=float(max(r["ms"])) if r["ms"] else None,
                  white=float(np.mean(r["white"])) if r["white"] else None, size=size, expected_shots=meta.get("shots"))
        res[mode] = {"score": sc, "hits": r["hits"]}
    return res


def table(results):
    """Markdown-Tabelle über Aufnahmen: {Name: evaluate(...)}."""
    rows = ["| Aufnahme | Art | Treffer | erwartet/bekannt | Erkennung | verpasst | Fehlauslöser (je min) | Positionsfehler | ms/Bild (Ø · max) | weiß |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for name, res in results.items():
        for mode, r in res.items():
            sc = r["score"]
            known = sc.get("truth", sc.get("expected_shots"))
            rec = f"{sc['tp']}/{sc['truth']}" if "tp" in sc else "–"
            pos = f"{sc['pos_err_px']:.1f} px" if sc.get("pos_err_px") is not None else "–"
            fp = f"{sc['fp']} ({sc['fp_per_min']:.1f})" if sc.get("fp_per_min") is not None else (str(sc.get("fp", "–")))
            rows.append(f"| {name} | {mode} | {sc['detected']} | {known if known is not None else '–'} | {rec} | {sc.get('fn', '–')} | {fp} | {pos} | "
                        f"{sc['ms_mean']:.1f} · {sc['ms_max']:.1f} | {sc['white'] * 100:.0f} % |")
    return "\n".join(rows)


# ---------------------------------------------------------------------------------------------------------------------
# Kommandozeile
# ---------------------------------------------------------------------------------------------------------------------
def _beep(freq, ms):
    """Hörbares Signal für den Ablauf der Aufnahme (nur Windows; sonst still)."""
    try:
        import winsound
        winsound.Beep(freq, ms)
    except Exception:  # noqa: BLE001
        print("", end="", flush=True)


def record_cli(args):
    if args.beep:
        _beep(800, 400)                                     # Zeichen: Vorlauf beginnt
    if args.delay > 0:
        print(f"Start in {args.delay:.0f} s …", flush=True)
        time.sleep(args.delay)
    import app                                              # die Kamera der Anwendung: gleiche Einstellungen und Belichtungsvorgaben
    cam = app.cam
    cam.start()
    t_end = time.time() + 15
    while time.time() < t_end and not cam.ok:
        time.sleep(0.2)
    if not cam.ok:
        print("Kamera startet nicht:", cam.error or "keine Bilder (LaserGun beenden?)")
        cam.stop()
        return 2
    time.sleep(args.settle)                                 # Kamera einschwingen lassen (Auto-Belichtung)
    meta = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "note": args.note, "shots": args.shots, "version": app.VERSION,
            "python": platform.python_version(), "opencv": cv2.__version__, "platform": platform.platform(),
            "camera": cam.status(), "camera_mode": cam.mode, "requested": list(cam.req),
            "settings": {k: app.settings.get(k) for k in ("camera_index", "camera_width", "camera_height", "threshold", "min_area",
                                                           "cooldown_ms", "auto_exposure", "exposure", "gain", "detector")},
            "clock": "t = time.monotonic() beim Lesen des Bildes (cap.read), wall = time.time()"}
    rec = Recorder(args.out, meta)
    cam.frame_tap = rec.add
    if args.beep:
        _beep(1200, 300)                                    # Zeichen: Aufnahme läuft, los
    print(f"Aufnahme läuft {args.seconds} s …", flush=True)
    time.sleep(args.seconds)
    cam.frame_tap = None
    if args.beep:
        _beep(500, 800)                                     # Zeichen: Aufnahme beendet
    meta["camera_after"] = cam.status()
    rec.meta.update(meta)
    n = rec.close()
    cam.stop()
    print(f"{n} Bilder, {rec.dropped} ausgelassen -> {args.out}")
    return 0


def replay_cli(args):
    res = evaluate(args.dir, args.modes, args.truth)
    print(table({Path(args.dir).name: res}))
    for mode, r in res.items():
        print(f"\n{mode}: " + ", ".join(f"Bild {h['frame']} ({h['x']:.3f}|{h['y']:.3f}) Peak {h['peak']}" for h in r["hits"][:40]))
    return 0


def compare_cli(args):
    print(table({Path(d).name: evaluate(d, args.modes) for d in args.dirs}))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("--seconds", type=float, default=20.0)
    r.add_argument("--out", required=True)
    r.add_argument("--note", default="")
    r.add_argument("--beep", action="store_true", help="Signaltöne: Vorlauf beginnt (tief), Aufnahme läuft (hoch), Ende (lang)")
    r.add_argument("--delay", type=float, default=0.0, help="Sekunden warten, bevor die Kamera startet (Raum verlassen)")
    r.add_argument("--settle", type=float, default=1.0, help="Sekunden Einschwingzeit der Kamera vor der Aufnahme (nicht aufgezeichnet)")
    r.add_argument("--shots", type=int, default=None, help="Anzahl bekannter Laserpulse in dieser Aufnahme")
    p = sub.add_parser("replay")
    p.add_argument("dir")
    p.add_argument("--modes", nargs="+", default=MODES)
    p.add_argument("--truth")
    c = sub.add_parser("compare")
    c.add_argument("dirs", nargs="+")
    c.add_argument("--modes", nargs="+", default=MODES)
    args = ap.parse_args(argv)
    return {"record": record_cli, "replay": replay_cli, "compare": compare_cli}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
