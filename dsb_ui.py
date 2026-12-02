# Copyright (C) 2026 Robert Backhaus
# SPDX-License-Identifier: GPL-3.0-or-later
"""Wettkampf DSB 2.53 im Programmfenster: Einstellung und Kalibrierung, Laufanzeige, Ergebnis, Verlauf.

Nutzt die Hilfen des Programmfensters (``ui`` = Modul desktop), damit Aussehen und Bedienung gleich bleiben. Nach dem
Start läuft der Wettkampf ohne weitere Bedienung durch (Ablauf in dsb.Match)."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QVBoxLayout, QWidget

import dsb

PHASE_TEXT = {"laden": "LADEN", "achtung": "ACHTUNG", "count": "3 – 2 – 1", "live": "START", "grace": "STOP", "pause": "…"}
BLOCK_TEXT = {"probe": "Probe", "prec": "Präzision", "duel": "Duell"}


class DsbMode:
    def __init__(self, w, ui):
        self.w, self.ui = w, ui
        U = ui
        self.corners, self.geom = [], None
        # Einstellungen
        self.setup, L = U.card("DSB 2.53 – GK-Pistole 9 mm")
        L.addWidget(U.lab(f"Simulation auf {dsb.SIM_M:g} m für {dsb.REF_M:g} m. Ablauf ohne Bedienung: Probe 5 Schuss / 150 s, "
                          "Präzision 4 × 5 Schuss / 150 s, automatischer Scheibenwechsel, Duell 4 × 5 Schuss / 20 s. "
                          "Kommandos als Töne: LADEN (tief, lang) – ACHTUNG – 3 Zähltöne – START (hoch) – STOP (tief)."))
        self.sight = QComboBox()
        for k, v in dsb.SIGHTS.items():
            self.sight.addItem(v, k)
        L.addLayout(U.hrow(U.lab("Visierbild"), self.sight, stretch=[0, 1]))
        self.probe = QCheckBox("Probeserie (5 Schuss / 150 s)")
        L.addWidget(self.probe)
        self.load = QDoubleSpinBox()
        self.load.setRange(10, dsb.LOAD_S)
        self.load.setDecimals(0)
        self.load.setSuffix(" s")
        L.addLayout(U.hrow(U.lab(f"LADEN-Zeit (Regel {dsb.LOAD_S:g} s)"), self.load, stretch=[1, 0]))
        L.addLayout(U.hrow(U.btn("PDF Präzisionsscheibe", lambda: self.pdf("prec")),
                           U.btn("PDF Duellscheibe", lambda: self.pdf("duel"))))
        L.addWidget(U.lab("Beide Blätter an derselben Stelle aufhängen (eine Kalibrierung gilt für beide). Beim Scheibenwechsel "
                          "die Duellscheibe in der LADEN-Zeit vor Duell 1 auflegen; die Wertung wechselt automatisch."))
        L.addWidget(U.lab("Maße nach DSB-Sportordnung Anhang 0.20 (Präzision Scheibe Nr. 4, Duell Scheibe Nr. 9)."))
        self.calhint = U.lab()
        L.addWidget(self.calhint)
        L.addLayout(U.hrow(U.btn("Ecke zurück", self.undo), U.btn("Letzte Kalibrierung", self.last_cal)))
        self.k_mmpx, self.k_ten = U.kv(L, "Auflösung"), U.kv(L, "Zehn Präzision im Bild")
        self.bstart = U.btn("Wettkampf starten", self.start, primary=True)
        L.addWidget(self.bstart)
        self.err = U.lab("", "err")
        L.addWidget(self.err)
        # Lauf
        self.run, L = U.card("Wettkampf läuft")
        self.phase = U.lab("…", "big")
        L.addWidget(self.phase)
        self.k_serie, self.k_target, self.k_left = U.kv(L, "Phase / Serie"), U.kv(L, "Scheibe"), U.kv(L, "Restzeit")
        self.k_cur, self.k_prec, self.k_duel, self.k_tot = (U.kv(L, "Serie"), U.kv(L, "Präzision"), U.kv(L, "Duell"),
                                                            U.kv(L, "Gesamt"))
        self.s_list = U.lab("", "shots")
        L.addWidget(self.s_list)
        L.addWidget(U.btn("Wettkampf abbrechen", self.stop, primary=True))
        # Ergebnis
        self.res, L = U.card("Ergebnis DSB 2.53")
        self.r_title = U.lab()
        L.addWidget(self.r_title)
        self.r_tot = U.lab("–", "big")
        L.addWidget(self.r_tot)
        self.r_prec, self.r_duel, self.r_probe = U.kv(L, "Präzision"), U.kv(L, "Duell"), U.kv(L, "Probe (ohne Wertung)")
        self.r_list = U.lab("", "shots")
        L.addWidget(self.r_list)
        self.r_err = U.lab("", "err")
        L.addWidget(self.r_err)
        L.addWidget(U.btn("Neuer Wettkampf", self.again, primary=True))
        L.addWidget(U.btn("Einstellungen", self.back))
        self.probe.toggled.connect(lambda *_: self.preview())

    def cards(self):
        return [self.setup, self.run, self.res]

    def init(self, s):
        self.probe.setChecked(bool(s.get("dsb_probe", True)))
        self.load.setValue(float(s.get("dsb_load", dsb.LOAD_S)))

    def enter(self):
        c = self.w.state and self.w.state["settings"].get("dsb_corners")
        if not self.corners and c and len(c) == 4:
            self.corners = [list(p) for p in c]
        self.preview()

    def body(self):
        return {"corners": self.corners, "sight": self.sight.currentData(), "probe": self.probe.isChecked(),
                "load": self.load.value()}

    def click(self, x, y):
        if len(self.corners) < 4:
            self.corners.append([x, y])
            self.preview()

    def undo(self):
        if self.corners:
            self.corners.pop()
        self.preview()

    def last_cal(self):
        s = self.w.state and self.w.state["settings"]
        c = s and (s.get("dsb_corners") or s.get("sim_corners") or s.get("game_corners"))
        if c and len(c) == 4:
            self.corners = [list(p) for p in c]
            self.preview()
        else:
            self.err.setText("Keine gespeicherte Kalibrierung.")

    def preview(self):
        self.w.update_draw()
        self.calhint.setText(f"PDF drucken (100 %), aufhängen, dann Eckmarken 1–4 im Bild anklicken ({len(self.corners)}/4)."
                             if len(self.corners) < 4 else "Kalibriert.")
        self.err.setText("")
        if len(self.corners) < 4:
            self.geom = None
            self.bstart.setEnabled(False)
            self.k_mmpx.setText("–")
            self.k_ten.setText("–")
            return
        r = self.ui.POST("/api/dsb/preview", self.body())
        if not r.get("ok") or "geom" not in r or "check" not in r:
            self.err.setText(r.get("error") or "Unvollständige Antwort des Anwendungsdienstes.")
            self.geom = None
            self.bstart.setEnabled(False)
            return
        self.geom, c = r["geom"], r["check"]
        self.k_mmpx.setText(f"{c['mm_per_px']} mm/px")
        self.k_ten.setText(f"{c['ten_px']} px" if c["allowed"] else f"{c['ten_px']} px (min. {dsb.MIN_TEN_PX})")
        if not c["allowed"]:
            self.err.setText("Zehn zu klein im Kamerabild – Kamera näher an die Scheibe.")
        self.bstart.setEnabled(bool(c["allowed"]))

    def pdf(self, tid):
        name = "praezision" if tid == "prec" else "duell"
        self.w.open_pdf(f"/dsb/pdf?target={tid}", f"lasergun_dsb_2_53_{name}_4m.pdf")

    def start(self):
        r = self.ui.POST("/api/dsb/start", self.body())
        if r.get("error"):
            self.err.setText(r["error"])
            self.w.set_mode("dsbsetup")
            return
        self.err.setText("")
        self.w.set_mode("dsbrun")

    def stop(self):
        self.ui.post_ui("/api/dsb/stop")

    def again(self):
        self.ui.post_ui("/api/dsb/result/clear")
        self.start()

    def back(self):
        self.ui.post_ui("/api/dsb/result/clear")
        self.w.set_mode("dsbsetup")
        self.preview()

    @staticmethod
    def series_text(stats):
        out = []
        for x in stats["series"]:
            pen = f" −{x['penalty']}" if x["penalty"] else ""
            out.append(f"{BLOCK_TEXT[x['phase']]} {x['serie']}: {' '.join(str(v) for v in x['rings']) or '–'}"
                       f" = {x['total']}{pen}")
        return "\n".join(out)

    def update_run(self, d):
        s, st, cur = d["state"], d["stats"], d["current"]
        ph = s["phase"]
        txt = PHASE_TEXT.get(ph, ph)
        if ph in ("laden", "live") and s["left"] is not None:
            txt += f"  {s['left']:.0f} s"
        if ph == "laden" and s["block"] == "duel" and s["serie"] == 1:
            txt = "Scheibenwechsel: Duellscheibe\n" + txt
        self.phase.setText(txt)
        self.phase.setStyleSheet(f"color:{self.ui.C['good']}" if ph == "live" else
                                 f"color:{self.ui.C['yel']}" if ph in ("achtung", "count") else "")
        self.k_serie.setText(f"{s['title']} · {s['serie']} / {s['series']}" + ("" if s["scored"] else " (ohne Wertung)"))
        self.k_target.setText(dsb.TARGETS[s["target"]]["title"])
        self.k_left.setText("–" if s["left"] is None else f"{s['left']:.1f} s".replace(".", ","))
        self.k_cur.setText(f"{cur['total']}  ({len(cur['rings'])} Schuss"
                           + (f", −{cur['penalty']}" if cur["penalty"] else "") + ")")
        self.k_prec.setText(str(st["prec"]))
        self.k_duel.setText(str(st["duel"]))
        self.k_tot.setText(f"{st['total']} / {st['max']}")
        self.s_list.setText(self.series_text(st))

    def show_result(self, r):
        st = r["stats"]
        self.r_title.setText(("Ergebnis" if r["complete"] else "Abgebrochen") + f" · {dsb.SIGHTS.get(r['cfg']['sight'])}")
        self.r_tot.setText(f"{st['total']} / {st['max']}")
        self.r_prec.setText(str(st["prec"]))
        self.r_duel.setText(str(st["duel"]))
        self.r_probe.setText(str(st["probe"]) if r["cfg"]["probe"] else "–")
        self.r_list.setText(self.series_text(st))
        self.r_err.setText(r.get("error") or "")

    def overlay(self, p, r, mode, st):
        U = self.ui
        g, shots, active = None, [], None
        if mode == "dsbsetup":
            g = self.geom
        elif st and st.get("dsb"):
            g, shots, active = st["dsb"]["geom"], st["dsb"]["shots"], st["dsb"]["state"]["target"]
        elif st and st.get("dsb_result"):
            g, shots = st["dsb_result"]["geom"], st["dsb_result"]["shots"]
        corners = self.corners if mode == "dsbsetup" else (g["corners"] if g else [])
        U.draw_corners(p, r, corners)
        U.draw_area(p, r, U.area_of(corners) if len(corners) == 4 else None)
        if g:
            t = g["targets"][active or "prec"]                # beide Blätter liegen an derselben Stelle
            p.setBrush(Qt.NoBrush)
            p.setPen(U.pen(QColor(63, 182, 255, 200), 1))
            for ring in t["rings"]:
                p.drawPolygon(U.qpoly(r, ring))
            p.setPen(U.pen(QColor(U.C["yel"]), 1.5))
            p.drawPolygon(U.qpoly(r, t["mirror"]))
            U.draw_cross(p, U.qpt(r, *t["aim"]), QColor(U.C["yel"]), 5)
        if mode == "dsbsetup" and st:
            for i, h in enumerate(st["test_hits"]):
                U.draw_hit(p, r, h, i == len(st["test_hits"]) - 1)
        cur = [x for x in shots if active is None or x["target"] == active]
        for i, x in enumerate(cur):
            p.setPen(U.pen(QColor(255, 255, 255, 90), 1))
            p.drawLine(U.qpt(r, x["x"], x["y"]), U.qpt(r, x["vnx"], x["vny"]))     # Laserpunkt → virtueller Treffer
            col = U.C["dim"] if x["status"] != "ok" else U.C["good"] if x["ring"] >= 9 else U.C["yel"] if x["ring"] >= 7 else U.C["acc"]
            U.draw_shot(p, r, {"x": x["vnx"], "y": x["vny"]}, i == len(cur) - 1, col)
            p.setBrush(Qt.NoBrush)
            p.setPen(U.pen(QColor(U.C["dim"]), 1))
            p.drawEllipse(U.qpt(r, x["x"], x["y"]), 2, 2)


def history_tab(h, ui):
    """Reiter „DSB 2.53“ im Verlauf. Rückgabe (Widget, Neuladen)."""
    U = ui
    w = QWidget()
    v = QVBoxLayout(w)
    t = U.table(["Datum", "Probe", "Präzision", "Duell", "Gesamt", "Schuss", "Status"])
    v.addWidget(t, 1)
    detail = U.lab("", "shots")
    v.addWidget(detail)
    rows = []

    def reload():
        rows[:] = h.lst("/api/dsb/series")
        U.fill(t, [[U.fdate(s["started"]), "–" if s["probe"] is None else s["probe"], s["prec"], s["duel"],
                    f"{s['total']} / {dsb.MAX_TOTAL}", s["n_shots"], "fertig" if s["complete"] else "abgebrochen"] for s in rows])
        detail.setText("")

    def show():
        i = t.currentRow()
        if 0 <= i < len(rows):
            detail.setText(DsbMode.series_text({"series": rows[i]["results"]}))

    def delete():
        i = t.currentRow()
        if 0 <= i < len(rows):
            s = rows[i]
            if not U.confirm_delete(h, "Wettkampf löschen", f"Wettkampf DSB 2.53 vom {U.fdate(s['started'])} "
                                    f"({s['total']} Ringe) wirklich löschen?\n\nAlle Schüsse werden endgültig gelöscht."):
                return
            r = U.DELETE(f"/api/dsb/series/{s['id']}")
            h.reload()
            h.deleted(r)

    t.itemSelectionChanged.connect(show)
    v.addWidget(U.btn("Ausgewählten Wettkampf löschen", delete))
    return w, reload

