# Changelog

## 2.3.0 – 2026-10-11
Stabilisierung der bestehenden Anwendung. Es gibt keine neuen Programme; Treffererkennung (`classic`, `robust`), Wertung, Zonen und Strafzeiten, Zeitmessung des Reaktionstrainings, Kamera- und Auflösungsauswahl und das Datenbankschema sind unverändert. Behoben sind Fehler, die bei Datenbank-, Server- und Audiofehlern sowie beim Abbruch auftraten:
- **Speicherfehler blockieren nichts mehr:** Schlug beim Beenden einer Distanzsimulation, eines Fangschusses, einer Session oder eines Reaktionstrainings das Schreiben in die Datenbank fehl, blieb die Einheit bisher hängen (nicht beendbar, nur durch Neustart zu lösen). Jetzt wird die Einheit trotzdem beendet, die Ergebnisse bleiben sichtbar, und die Statusleiste meldet „Speichern fehlgeschlagen“, bis die nächste Einheit erfolgreich startet. Ein Treffer, der sich nicht speichern lässt, wird weiter angezeigt und gezählt
- **Verspätete Treffer:** Ein Treffer, dessen Kamerabild vor dem Start oder Ende einer Einheit liegt, aber erst danach verarbeitet wird, wird verworfen und nicht der nächsten Einheit zugeordnet (beim Reaktionstraining zählte er als Fehlstart)
- **Fehlermeldungen statt leerer Antworten:** Unerwartete Fehler und Datenbankfehler in der API antworten mit einer lesbaren Meldung (HTTP 500 als JSON, Details im Protokoll) statt mit einer leeren Fehlerseite, die die Oberfläche als Erfolg gewertet hat
- **Unlesbare Datenbank:** Ist `data/lasergun.db` keine gültige SQLite-Datei oder beschädigt, wird sie als `lasergun.db.corrupt-<Zeit>` beiseitegelegt (nicht gelöscht) und LaserGun beginnt mit einer neuen Datenbank, statt nicht mehr zu starten. Bei gesperrter Datenbank oder vollem Datenträger bewegt LaserGun nichts
- **Abbruch des Reaktionstrainings beim Tonstart:** Brach man genau während des Startsignals ab, konnte der Ton danach noch über den Systemplayer erklingen, und das Training meldete fälschlich einen Audiofehler. Beides ist behoben
- **Qt-Oberfläche und fehlerhafte API-Antworten** (offener Punkt aus 2.0.2): HTTP 400, 403, 409 und 500, fehlendes oder unvollständiges JSON und ein nicht antwortender Dienst führen zu verständlichen Meldungen statt zu Ausnahmen. Der Zustandsabruf behält bei einer fehlerhaften Antwort die letzte gültige Anzeige und zeigt den Grund in der Statusleiste, bis der Dienst wieder antwortet. Ein ungültig angepasstes Ziel (zum Beispiel drei Punkte auf einer Linie) wurde bisher als Fehlerobjekt in die Zielliste aufgenommen; Start, Stopp, Löschen und Zielübernahme zeigen Fehler jetzt an; der Verlauf meldet Listen, die sich nicht laden ließen, statt sie leer zu zeigen
- **Zielbereich in allen vier Programmen** (Praxistest 2.3.0): Spiegelungen im Kamerabild, zum Beispiel am Rand, zählten als Treffer. Freies Training, Distanzsimulation und Fangschuss werten jetzt nur noch Treffer im Zielbereich: dem Rechteck um alle Ziele (Freies Training) bzw. um die vier Eckmarken des Blatts (Distanzsimulation, Fangschuss), plus einem Rand von 25 % der Größe (mindestens 5 % des Bildes). Das Rechteck ist im Kamerabild gestrichelt eingezeichnet. Treffer außerhalb werden nur als Testtreffer angezeigt und zählen nicht zur Serie, auch nicht zur Schusszahl. **Auswirkung:** Ein Schuss, der weiter als der Rand neben der Scheibe oder dem Blatt landet, ist kein Fehlschuss mehr in der Wertung, sondern wird ignoriert; Fehlschüsse im Rand zählen wie bisher
- **Reaktionstraining: Spiegelungen lösen keinen Fehlstart mehr aus** (Praxistest 2.3.0): Spiegelungen im Bild, zum Beispiel am Bildrand, zählten vor dem Startsignal als Treffer, die Runde wurde als Fehlstart wiederholt und der Startton kam nicht. Als Fehlstart gilt jetzt nur noch ein Treffer im Zielbereich, dem Rechteck um alle Zonen plus einem Rand von 25 % der Zonengröße (mindestens 5 % des Bildes); er ist im Kamerabild gestrichelt eingezeichnet. Treffer außerhalb werden nur als Testtreffer angezeigt. Nach dem Startsignal ändert sich nichts: Jeder erste Treffer zählt, auch weit daneben (Fehlschuss mit Strafzeit); eine Spiegelung nach dem Signal kann also weiter als Treffer zählen
- **Nachgewiesene Zusicherungen** (Tests, kein Fehler): nie zwei Programme gleichzeitig, jedes Programm nach jedem anderen und nach einem Abbruch oder Fehler ohne Neustart startbar, keine Treffer oder Ergebnisse des vorigen Programms im nächsten, Auflösungswechsel in allen vier Programmen gesperrt, Kamera und Ton nach einem Abbruch weiter nutzbar, keine zweite Kamera-Instanz, Daten und Einstellungen bleiben erhalten, Datenbank aus 2.2.5 wird unverändert weiterverwendet
- **Tests:** 540 Tests (vorher 452)

## 2.2.5 – 2026-10-11
Neuer vierter Trainingsmodus **Reaktion (Zufalls-Startsignal)** in der Desktop-Oberfläche. Freies Training, Distanzsimulation, Fangschuss, Treffererkennung, Kamera, Kalibrierung und Wertung sind unverändert; die Browser-Oberfläche hat das Reaktionstraining nicht.
- **Ablauf:** Trefferzonen A / C / D (Polygone, Vorrang A vor C vor D) auf der aufgehängten Scheibe im Kamerabild aufziehen, Distanz 3 oder 5 m. Je Runde: Pause, zufällige Wartezeit (Standard 2–5 s, einstellbar), Startsignal, Zeit bis zum Lasertreffer. Wertung je Schuss = Reaktionszeit + Strafzeit der Zone (A +0 / C +0,5 / D +1,5 / Fehl +2,5 s, einstellbar). Treffer vor dem Signal sind ein Fehlstart, die Runde wird wiederholt; ohne Treffer innerhalb des Zeitlimits gilt die Runde als überschritten. Leertaste startet, Esc bricht ab
- **Ergebnis und Verlauf:** Ø, Bestzeit, Median, Streuung, Gesamtzeit inkl. Strafe, Zonenverteilung und Fehlstarts; abgeschlossene und abgebrochene Serien werden gespeichert und im Verlauf (Reiter „Reaktion“) mit allen Schüssen wieder angezeigt, Löschen verlangt eine Bestätigung
- **Zeitmessung (anwendungsseitig, nicht kalibriert):** Startsignal und Bildzeitpunkt des Treffers liegen auf derselben monotonen Uhr (`time.monotonic`). Gemessen wird bis zu dem Zeitpunkt, zu dem die Kamera das Bild mit dem Laserpunkt geliefert hat – nicht bis zur Belichtung; Puffer von Kamera und Treiber sowie die Verzögerung des Lautsprechers sind nicht enthalten (Ausgleich einstellbar). Mit `sounddevice` (PortAudio) wird der Ton-Zeitpunkt aus der Ausgabezeit des Audiogeräts abgeleitet (Unsicherheit geschätzt ± 10 ms), sonst über den Systemplayer mit geschätzter Latenz (± 80 ms). Die Anzeige nennt Bildabstand und Tonart
- **Fehlerbehandlung:** Lässt sich kein Startsignal ausgeben (kein Abspielprogramm, Audiogerät weg), endet das Training mit einer Fehlermeldung, ohne eine Zeit zu messen. Ein Abbruch beendet den Ablaufthread und den Ton
- **Thread-Sicherheit:** Der Ablauf (eigener Thread) und die Kamera teilen ihren Zustand hinter einer Sperre; Rückrufe und Tonausgabe laufen außerhalb davon. Ob ein Treffer vor oder nach dem Signal liegt, entscheidet sein Bildzeitpunkt, nicht die Reihenfolge der Threads; je Runde zählt nur der erste Treffer
- **Technik:** Neue Module `drill.py` und `audio.py`; Kamera meldet den Bildzeitpunkt des Treffers (`Camera.hit_time`). API `/api/drill/*` mit denselben Herkunfts-, JSON-, Rollen- und Eingabeprüfungen wie die übrigen Routen. Neue Tabellen `drill_series` und `drill_shots` werden beim Start additiv angelegt, bestehende Datenbanken und Tabellen bleiben unverändert. Einstellungen `drill_*` in `settings.json`. Zonen am Rand zählen als getroffen
- **Installer:** installiert `sounddevice` getrennt und optional (PortAudio unter Linux); fehlt es, läuft das Reaktionstraining mit dem Systemplayer
- **Tests:** 452 Tests (vorher 368)

## 2.2.0 – 2026-10-11
Robustere Lasererkennung. Kameraöffnung und Modusauswahl, Belichtung und Gain, Kalibrierung, Wertung, Trainingsprogramme, Scheiben, Datenbankstruktur und API sind unverändert; Schwelle, Mindestgröße und Sperrzeit gelten wie bisher.
- **CV-08 – gesättigte Laserpunkte:** Erscheint ein Laserpunkt im Kamerabild nahezu weiß (alle Farbkanäle gesättigt, kaum Rot-Dominanz), wurde er bisher übersehen. Findet die Rot-Erkennung nichts, wertet LaserGun jetzt zusätzlich den lokalen Helligkeitsanstieg aus: ein neu auftretender, kleiner, im Kern nahezu gesättigter Lichtpunkt gilt als Treffer. Eine einfach helle Fläche oder eine globale Helligkeitsänderung gilt nicht als Treffer
- **CV-09 – Fehlauslösungen durch Bewegung:** Nur noch punktförmige Bereiche gelten als Treffer: Größe höchstens 0,3 % der Bildfläche (relativ, daher für 640×480 bis 1920×1080 gleich), kompakte Form und eine ruhige Umgebung. Bewegte Hände, Personen oder rote Gegenstände und plötzliche Licht- oder Farbwechsel lösen dadurch keinen Treffer mehr aus; ein Lasertreffer bei gleichzeitiger Bewegung im Hintergrund wird weiter erkannt. Der gemeldete Peak ist jetzt der des Treffer-Blobs. Rote Laserpunkte werden an derselben Position wie bisher gemeldet
- **Lichtwechsel:** Springt die mittlere Bildhelligkeit von einem Bild zum nächsten um mindestens 2 Stufen (Licht an oder aus, Autobelichtung, großer Gegenstand im Bild), wird in diesem Bild kein Treffer gemeldet. Ein Laserpunkt ändert den Mittelwert nur um etwa 0,1 Stufen. Anlass: Praxistest, das Licht einschalten erzeugte einen Treffer durch die Spiegelung in einem Bildglas (trat auch in 2.1.0 auf)
- **Diagnose:** Verwirft die Erkennung einen Kandidaten (zu groß, zu zerfranst, Lichtwechsel, nicht gesättigt …) oder ist ein Rotanstieg ab der Schwelle zu klein für die Mindestgröße, steht der Grund mit Fläche, Größe und Peak im Protokoll (höchstens alle 2 s). Löcher im Punkt (gesättigter Kern, nur ein Ring bleibt übrig) zählen bei der Formprüfung mit
- **Rückfall:** `"detector": "classic"` in `data/settings.json` (LaserGun beenden, Datei bearbeiten, neu starten) schaltet auf die Erkennung von 2.1.0 zurück; `/diag` zeigt die gewählte Art
- **Grenzen:** Eine kleine, gesättigte Spiegelung ist von einem weißen Laserpunkt nicht zu unterscheiden. Auf bereits gesättigter (weißer) Fläche gibt es keinen Helligkeitsanstieg. Der Praxistest mit echter Kamera steht aus
- **Tests:** 368 Tests (vorher 342), darunter künstliche Bildfolgen für beide Verfahren bei allen drei Auflösungen

## 2.1.0 – 2026-10-11
Kameramodus und Bildrate. Belichtung, Gain, Schwelle, Mindestgröße, Sperrzeit, Erkennung, Trainingsprogramme, Scheiben, Kalibrierung, Wertung und Datenbankformat sind unverändert.
- **Kameraauflösung wählbar:** In der vorhandenen Kamera-Karte (Desktop und Weboberfläche) gibt es die Auswahl 640×480, 1280×720 (Standard) und 1920×1080. Sie wird in `data/settings.json` gespeichert (`camera_width`, `camera_height`) und beim Start wiederhergestellt; Installationen ohne Eintrag bleiben bei 1280×720. Liefert die Kamera die gewünschte Auflösung nicht, übernimmt LaserGun den tatsächlichen Modus und zeigt ihn mit Hinweis an. Ändern lässt sich die Auflösung nicht während einer laufenden Session oder Serie. Bei anderem Seitenverhältnis müssen Ziele und Eckmarken neu markiert werden
- **Statusanzeige:** Zeigt tatsächliche Auflösung, Format (MJPG/YUY2) und die gemessene Bildrate. Die Rate stammt aus den Zeitpunkten tatsächlich gelesener Frames (gleitendes Fenster), nicht aus der Treibereigenschaft `CAP_PROP_FPS`, und wird nach Kamerawechsel und Neuverbindung neu bestimmt. Unter 10 fps erscheint der Hinweis, dass die Treffererkennung beeinträchtigt sein kann; ebenso bei fehlendem MJPG und bei abweichend gelieferter Auflösung. Es wird nichts automatisch verstellt. Das Format steht auch unter Linux und macOS zur Verfügung (nur gelesen, Initialisierung dort unverändert). `/diag` und Protokoll zeigen den Modus wie bisher
- **Tests:** 342 Tests (vorher 307), darunter Mock-Kamera-Tests für Aushandeln, abweichende Auflösung, Rückfall ohne MJPG, Bildrate aus Frame-Zeitpunkten, Kamerawechsel und Wiederverbindung

## 2.0.2 – 2026-10-11
Technische Absicherung. Trainingsprogramme, Scheiben, Wertung, Erkennung, Datenbankformat und API-Antworten gültiger Anfragen sind unverändert.
- **Sicherheit:** Schreibende Browser-Anfragen werden nur noch vom eigenen Ursprung angenommen (Host- und Origin-Prüfung, `application/json`, strikt geparstes JSON ohne NaN/Infinity, Größenlimit). Das schützt vor fremden Webseiten im Browser und vor DNS-Rebinding. Weitere DNS-Namen für den LAN-Betrieb über die Umgebungsvariable `LASERGUN_ALLOWED_HOSTS`. Qt-Oberfläche, Zuschauer/Fernbedienung und Passwortlogik bleiben unverändert
- **Kamera:** Unerwartete Fehler im Kamera-Thread werden mit Stacktrace protokolliert, die Kamera wird freigegeben und nach wachsender Pause (1 s bis 30 s) neu geöffnet; nach einem Stopp-Timeout wird dasselbe Gerät nie ein zweites Mal geöffnet. Fehler in Treffer- und Belichtungs-Callbacks stehen im Protokoll statt nur auf der Konsole
- **Kamera (Windows/DirectShow):** Auflösung und Bildrate werden jetzt vor dem Format (MJPG) gesetzt. Bisher fiel die Kamera dadurch auf unkomprimiertes YUY2 zurück (gemessen: 1280×720 nur 4,2 fps statt 30 fps, obwohl `cap.set()` jedes Mal Erfolg meldete). Der ausgehandelte Modus wird zurückgelesen und im Protokoll sowie unter `/diag` angezeigt; erreicht die Kamera kein MJPG, folgt genau ein Ersatzversuch mit der bisherigen Reihenfolge und danach eine deutliche Warnung (Betrieb wie bisher). Linux und macOS unverändert
- **Zustand und Sperren:** `/api/state` und der Sessionstart halten die gemeinsame Sperre nur noch kurz (Antwortaufbau, Netzadressen und Schnappschuss-Schreiben laufen außerhalb); Treffer aus dem Kamera-Thread warten nicht mehr darauf. `/api/state` ist unverändert
- **Einstellungen:** `data/settings.json` wird atomar geschrieben (temporäre Datei, `fsync`, `os.replace`) und mit einer Sicherung `settings.json.bak` abgesichert. Eine beschädigte Datei wird protokolliert, als `settings.json.corrupt-<Zeit>` gesichert und nicht mehr stillschweigend durch Standardwerte ersetzt; Speicherfehler werden gemeldet
- **Eingabevalidierung:** Ungültige Eingaben ergeben HTTP 400 mit Meldung statt 500 (u. a. `/api/fit`, `/api/session/start`, Kalibrierung, `/sim/pdf`, `/game/pdf`). Kollineare Zielpunkte und entartete Kalibrierecken werden abgewiesen. Bestehende Begrenzungen (Schusszahl, Kaliber, Schwellen) bleiben
- **Qt-Verlauf:** Löschen von Sessions und Serien verlangt eine Bestätigung mit Angabe der Einheit (wie die Weboberfläche)
- **Tests:** Erste automatisierte Regressionstests (295, Python-Standardbibliothek, ohne Kamera), siehe README „Tests“
- **Dokumentation:** `ROADMAP.md`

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
