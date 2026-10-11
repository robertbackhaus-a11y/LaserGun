# Changelog

## 2.0.1 – 2026-10-01
- **Installer Linux:** installiert die von Qt 6.5+ benötigte Systembibliothek `libxcb-cursor` (sonst startet die Desktop-Oberfläche unter X11 nicht)

## 2.0.0 – 2026-10-01
- **Desktop-Oberfläche (Qt/PySide6) statt Browser:** eigenes Programmfenster mit Kamerabild, allen drei Programmen (Freies Training, Distanzsimulation, Fangschuss), Einstellungen, Netzwerk und Verlauf. Kein Browser-Rendering, keine Autoplay-Sperre für den Ton, kein MJPEG-Stream mehr nötig
- Ton über Systemplayer (afplay / winsound / paplay·aplay)
- Zweiter Start holt das vorhandene Fenster nach vorn (keine doppelte Kamera-Belegung)
- Browser-Oberfläche bleibt für Zuschauer/Fernbedienung im Netz und als Rückfall (`run.py --web`); Kamerabild dort jetzt als Einzelbilder statt MJPEG (Safari-sicher)
- Installer installiert zusätzlich PySide6-Essentials (nicht auf ARM-32-bit; dort Browser-Oberfläche)

## 1.1.1 – 2026-10-01
- **Kamera:** Auswahl per Gerätename statt nur Index – der aktuelle Index wird vor jedem Öffnen neu gesucht (macOS: AVFoundation via pyobjc, Linux: /sys/class/video4linux). Verschobene Indizes (iPhone-Kontinuitätskamera, virtuelle Kameras, anderer USB-Port) führen nicht mehr zur falschen oder fehlenden Kamera
- **Kamera:** macOS setzt keine FPS mehr (AVFoundation-Gerätesperre kollidierte mit langer Belichtung)
- **Belichtung:** wird nach dem Verbinden gesetzt, nach 1,5 s und 4 s erneut und von der Kamera zurückgelesen (Anzeige „Kamera meldet Belichtung …“); Abweichung wird rot angezeigt
- **Diagnose:** Protokoll `data/lasergun.log` und Seite „Diagnose / Protokoll“ im Kamera-Panel

## 1.1.0 – 2026-09-30
- **Netzwerk:** Schalter „Im Netzwerk freigeben“ (Panel Netzwerk, nur am Trainingsrechner). Andere Rechner/Tablets sehen Bild, Treffer und laufende Serien live (Zuschauer, folgen automatisch der laufenden Übung); mit Passwort-Anmeldung volle Bedienung. Adressen werden angezeigt, Neustart per Knopf
- **Lizenz:** GPL-3.0-or-later, © 2026 Christian Holz – `LICENSE`, `THIRD-PARTY-NOTICES.md`, Hinweis in App-Fußzeile und Konsole, SPDX-Kopfzeilen in allen Quelldateien

## 1.0.1 – 2026-09-30
- **Fangschuss:** Silhouette frei gestaltbar – Druck: Umrissfarbe, Strichstärke (0,2–2,5 mm), Füllfarbe an/aus; Bildschirm: Overlay-Farbe und Linienstärke (mit dunklem Rand, auf jedem Kamerabild sichtbar)
- **Fangschuss:** Silhouette immer vollständig auf dem Blatt (Kammer-Übungen nicht mehr abgeschnitten); Sim-Distanzen bis 100 m
- **Fangschuss:** Wirksame Sim-Distanz – PDF und Auswertung nutzen dieselbe Regel, Blatt und Wertung passen immer zusammen (vorher konnte die Auswahl nach Übungswechsel vom Ausdruck abweichen)
- **Kamera:** Start mit automatischer Wiederholung, Watchdog verbindet bei hängendem Bild neu, Belichtung wird nach jedem Verbinden erneut gesetzt; Knopf „Kamera neu verbinden“
- **Ton:** Freigabe beim ersten Klick (Safari-Autoplay-Sperre), Knopf „Ton testen“
- **Installer:** Update scheitert nicht mehr an schreibgeschützten Dateien; uvc-util wird auch in /usr/local/bin, /opt/homebrew/bin gefunden
- **Fangschuss:** Testtreffer im Setup sichtbar, Peak je Schuss und Rauschen/Schwelle in der laufenden Serie

## 1.0.0 – 2026-09-30
Erste Release-Version.

- **Freies Training:** Ringscheiben (Ellipsen-Fit, 10 Ringe) und Zonen, mehrere Ziele, Session-Verlauf mit Trefferbild
- **Distanzsimulation:** Kreisstufen, reale 3/5/7 m → simuliert 10/15/25 m, Treffpunktlage, Tendenz-Hinweise, Stufenempfehlung, Druck-PDF
- **Fangschuss (Wild):** Schwarzwild / Rehwild / Rotwild × Haupt frontal / Haupt seitlich / Kammer – 9 Einzelübungen, Zonenwertung A/B/C, Treffpunktlage in cm am Stück, Druck-PDF (Übung / Wildart / alle)
- **Plattformen:** macOS, Windows, Linux (Kamera-Backend und Belichtungssteuerung je System: uvc-util / DirectShow / v4l2-ctl)
- **Installer** mit Plattformprüfung, Abhängigkeiten, Verknüpfung und Deinstallation
