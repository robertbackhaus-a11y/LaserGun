# LaserGun – Entwicklungsroadmap ab 2.0.1

Stand: 13.10.2026. Grundlage: `lasergun_phase1.md`, `lasergun_phase2(2).md`, `lasergun_phase3(1).md`, `lasergun_phase4.md` und `lasergun_phase5.md`. Es sind statische Codeanalysen; Hardware- und Lastmessungen fehlen. Die hochgeladene Phase 5 ist der **Architekturreview**; der eigenständige Qualitäts- und Sicherheitsreview steht noch aus. Versionsnummern ab 2.1.0 sind Planungsvorschläge.

**Status:** Version **2.4.0 ist abgeschlossen** (Tag `v2.4.0`, Merge-Commit `6a75634`), davor **2.3.0** (Tag `v2.3.0`, Merge-Commit `2e40c11`), **2.2.5** (Tag `v2.2.5`, Merge-Commit `746c170`), **2.2.0** (Tag `v2.2.0`, Merge-Commit `4f594ea`), **2.1.0** (Tag `v2.1.0`, Merge-Commit `b236a75`) und **2.0.2** (Tag `v2.0.2`, Merge-Commit `a739fae`). 2.4.0 schloss die Lücken beim Programmende und bei Speicherfehlern. Die ursprünglich geplante Mess- und Testplattform (Aufzeichnung, Replay, CI) ist weiterhin **nicht** umgesetzt und bleibt offen; die späteren Versionsnummern sind neu zu vergeben. **2.5.0 (Experimentelle Tageslicht-Erkennung)** hat die Praxisabnahme bestanden (646 Tests; reale Aufnahmen `schuss-weiss-05` und `schuss-hell-01`) und wird mit dem Merge von PR #7 als Tag `v2.5.0` freigegeben (siehe „Geplant: 2.5.0“).

## Leitlinien

- Version 2.0.1 bleibt unveränderte Baseline: privates Repository `robertbackhaus-a11y/LaserGun`, `main`, Tag `v2.0.1`, laut Phase 5 Commit `c5e23ac482aa217805ed8069b2ca42cb52cb8ffa`.
- Keine Komplettneuentwicklung, kein Frameworkwechsel, keine Abschaffung von Qt oder Web; drei vorhandene Trainingsprogramme bleiben funktionsfähig.
- Vor jeder Änderung Regressionstest, eigener Branch/PR, Review, messbare Abnahme; Datenbankmigrationen mit Backup und Migrationsprüfung.
- Hardwareabhängige Annahmen werden nicht als gemessene Tatsachen dargestellt.
- P1-Sicherheitsmängel früh beheben; weitere Optimierung erst nach reproduzierbarer Referenz.

## Geplant: 2.5.0 – Experimentelle Tageslicht-Erkennung

**Stand: Praxisabnahme bestanden, Freigabe steht an (PR #7 gegen `main`, danach Tag `v2.5.0`).** CV-10, CV-11 und CV-12 sind umgesetzt und mit synthetischen Szenen getestet; die Praxisabnahme ist mit zwei echten Webcam-Aufnahmen abgeschlossen: `schuss-weiss-05` 10 von 10 Treffern, `schuss-hell-01` nach einer Korrektur 4 statt 115 Fehlauslöser in 30 s. Eine allgemeine Überlegenheit gegenüber `robust` ist damit nicht belegt und wird nicht behauptet; für `experimental` gilt weiterhin: keine zugesagte Erkennungsquote ohne Messung.

**Ziel:** Zuverlässigere Erkennung von Laserimpulsen auf hellen, insbesondere weißen Zielscheiben bei normaler Raumbeleuchtung. LaserGun muss weiterhin mit handelsüblichen USB-Webcams und integrierten Laptop-Kameras funktionieren. Es werden **keine Spezialkameras, optischen Filter oder zusätzliche Sensorik** vorausgesetzt. Die Kamera liefert das Bild, das sie liefert (auch mit eigener Belichtungs- und Weißabgleichsregelung); LaserGun setzt nicht voraus, dass sich Belichtung oder Gain tatsächlich einstellen lassen.

### CV-10 – Experimenteller Detektor

Ein dritter Erkennungsmodus `experimental` (Wert des Schlüssels `detector`), zusätzlich zu `classic` und `robust`. Er kombiniert:

1. **Adaptives Hintergrundmodell:** gleitende Helligkeitsreferenz pro Pixel über mehrere Kameraframes
2. **Dynamische Schwellenwerte:** Anpassung an örtliche Helligkeit, Hintergrund und Bildrauschen
3. **Sättigungsrobuste Erkennung:** Untersuchung der Umgebung eines überbelichteten Laserpunkts auf verbleibende Farb- und Kontrastinformationen
4. **Verbesserte Clusteranalyse:** Prüfung von Größe, Rundheit, Pixeldichte und zusammenhängenden Pixelgruppen, mit unterschiedlichen Toleranzen für kleine und größere Laserpunkte
5. **Bewegungs- und Lichtwechselunterdrückung:** Unterscheidung kleiner, lokaler Lichtimpulse von großflächigen Helligkeitsänderungen und Bewegungen
6. **Überbelichtungsdiagnose:** Ermittlung nahezu gesättigter Bildbereiche, insbesondere innerhalb der aktiven Zielregion, mit verständlichem Hinweis auf mögliche Erkennungsprobleme

Die technischen Ansätze von ShootOFF dienen als Referenz; der Detektor wird eigenständig implementiert, es wird kein fremder Quellcode übernommen.

**Erreichter Stand (2.5.0):** Umgesetzt in `daylight.py`, auswählbar im Programmfenster und über `detector`. Abgenommen als **optionaler, experimenteller Detektor**, nicht als Ersatz für `robust`. Praxisergebnisse (zwei reale Webcam-Aufnahmen, keine Erkennungsquote und kein allgemeiner Nachweis): `schuss-weiss-05` 10 von 10 Treffern; `schuss-hell-01` nach einer Korrektur 4 statt 115 Fehlauslöser in 30 s. **Einschränkungen:** Bei vollständig gesättigter Zielfläche ist keine verlässliche Lasererkennung möglich (Grenze der Kamera, dafür gibt es die Überbelichtungsdiagnose); restliche Fehlauslöser sind nicht ausgeschlossen; höhere Rechenzeit als `robust`.

### CV-11 – Reproduzierbare Erkennungstests

Eine einfache Diagnose- und Testmöglichkeit zur Aufzeichnung und Wiedergabe **unveränderter** Kameraframes einschließlich monotoner Zeitstempel und der tatsächlich verwendeten Kameraeinstellungen. Sie soll einen reproduzierbaren Vergleich von `classic`, `robust` und `experimental` ermöglichen. Zu erfassen sind:

- Erkennungsquote bei bekannten Laserpulsen und nicht erkannte Treffer
- Fehlauslösungen ohne Laserimpuls
- Positionsabweichungen bei bekannter Trefferposition
- Verarbeitungszeit je Frame
- Anteil überbelichteter Pixel im Zielbereich

Testbedingungen: normale Raumbeleuchtung, heller und dunkler Hintergrund, unterschiedliche Webcam-Auflösungen sowie typische Störungen durch Bewegungen und Beleuchtungsänderungen. **Grenze:** Ein aufgezeichneter Frame enthält nur, was der Kamerasensor tatsächlich erfasst hat; vollständig verpasste Laserpulse lassen sich durch Replay nicht rekonstruieren.

**Erreichter Stand (2.5.0):** Umgesetzt in `framelab.py` (Aufnahme mit `--delay`, `--settle`, `--beep`; verlustfreie PNG-Frames mit Zeitstempeln und Kameraeinstellungen; Wiedergabe und Vergleich aller drei Erkennungsarten). Die Vergleichstests mit synthetischen Szenen (`tests/scenes.py`) und die gegen 2.4.0 eingefrorenen Ergebnisse von `classic` und `robust` sind Teil der 646 Tests. Reale Aufnahmen liegen lokal und nicht im Git; die Messungen daraus sind auf die zwei genannten Aufnahmen beschränkt. CI (OPS-00), Entkopplung (CV-01) und Instrumentierung (CV-04) bleiben offen.
*Bezug zum Backlog:* CV-11 setzt den Kern von CV-02 (Aufzeichnung/Replay) und CV-03 (Metriken) um. Die übrige Mess- und Testplattform (CV-01 Entkopplung, CV-04 Instrumentierung, OPS-00 CI) bleibt offen.

### CV-12 – Vergleich und Freigabeentscheidung

- `classic` und `robust` bleiben funktional unverändert; `robust` bleibt der voreingestellte Detektor, `experimental` muss ausdrücklich ausgewählt werden
- Der Standard wird nicht allein aufgrund synthetischer Tests umgestellt. Voraussetzung sind nachvollziehbare Vergleiche mit echten Webcam-Aufnahmen und ein Praxistest bei normaler Raumbeleuchtung
- Es wird keine allgemeine Verbesserung und keine bestimmte Erkennungsquote versprochen, solange sie nicht gemessen wurde

**Erreichter Stand (2.5.0):** `robust` bleibt unverändert der Standard, `classic` und `robust` sind funktional unverändert, `experimental` muss ausdrücklich gewählt werden. Der Standard wurde nicht umgestellt. Die Praxisabnahme stützt sich auf zwei reale Aufnahmen und belegt keine Überlegenheit gegenüber `robust`; Angaben zu Kamera, Auflösung und weiteren Referenzwerten dieser Aufnahmen sind hier nicht dokumentiert.

### Nicht Bestandteil von 2.5.0

- Neue Trainingsprogramme oder Änderungen an bestehenden Wertungen
- Änderungen an der Zielbereichsberechnung
- Spezialkameras, optische Filter, Infrarotsensoren und neue Hardwareanforderungen
- Unabhängige Kalibrierung der Audio- und Kameralatenz
- Kompletter Umbau der Kameraarchitektur
- KI-/ML-Modelle für die Treffererkennung
- Automatische Umstellung des Standarddetektors

### Abnahmekriterien

Version 2.5.0 gilt als umgesetzt, wenn:

- `experimental` neben `classic` und `robust` auswählbar ist
- bestehende Trainingsprogramme mit allen Erkennungsmodi unverändert funktionieren
- Überbelichtung im Zielbereich diagnostiziert wird
- reproduzierbare Aufzeichnungen und Vergleichstests vorhanden sind
- die Testsuite erfolgreich ist
- reale Webcam-Aufnahmen bei normaler Raumbeleuchtung ausgewertet wurden
- Verbesserungen und Verschlechterungen gegenüber `robust` dokumentiert sind
- README, CHANGELOG und VERSION vor der Freigabe übereinstimmen

### Technische Referenzen

- ShootOFF: https://github.com/phrack/ShootOFF (insbesondere `JavaShotDetector` und `PixelClusterManager`)
- ShootOFF Legacy: https://github.com/phrack/ShootOFF-legacy
- LaserGun 2.4.0 als technische Ausgangsbasis

## Status nach 2.4.0

### 2.4.0 – Abgeschlossen (Sitzungsabschluss und Ausfallsicherheit)

- ✔ **Kontrolliertes Programmende:** Das Schließen des Qt-Fensters beendet eine laufende Einheit (Serien als **abgebrochen** gekennzeichnet, nie als regulär abgeschlossen), verarbeitet keine neuen Treffer mehr, stoppt den Ton, gibt Audio und Kamera frei und beendet den Trainings-Thread; die Wartezeiten auf Trainings-Thread (2 s) und Kamera-Thread (3 s) sind begrenzt
- ✔ **Erneutes Speichern ohne Doppelte:** Ergebnisse, die nach einem Speicherfehler nur im Programm stehen, werden in einem Journal geführt, in der Statusleiste des Programmfensters angezeigt („Speichern fehlgeschlagen (N offen)“, Knopf „Erneut speichern“) und beim Start der nächsten Einheit sowie beim Programmende erneut gespeichert; bereits angekommene Schüsse werden erkannt
- ✔ **Wiederherstellungsdatei `data/unsaved.json`:** nur bei fortbestehendem Speicherfehler beim Programmende (und bei Fehlern im Betrieb, gedrosselt); wird beim nächsten Start in die Datenbank übernommen (vorhandene Einheit oder neu angelegt; offene gelten als abgebrochen) und gelöscht. Keine zweite Datenbank, keine Warteschlange, kein Hintergrunddienst
- ✔ **Installer:** `recovery.py` wird mitgeliefert; ein Test prüft die Dateiliste
- 591 automatisierte Tests lokal (vorher 556; **keine CI**); Praxistest durch den Anwender abgeschlossen und abgenommen, Shutdown und Wiederherstellung zusätzlich in zwei getrennten Prozessen mit eigenen Testdaten geprüft

### Offene Einschränkungen nach 2.4.0

- **Keine vollständige Absturzsicherheit:** Bei Absturz, Prozessende und Stromausfall läuft das kontrollierte Programmende nicht. Was in der Datenbank steht, bleibt; offene Einheiten schließt LaserGun beim nächsten Start als abgebrochen (nur mit Schusszahl, ohne weitere Kennzahlen); nach einem Speicherfehler noch nicht gesicherte Schüsse der letzten Sekunden können verloren gehen
- **Wiederherstellungsdatei nicht schreibbar:** Ist auch sie nicht schreibbar (zum Beispiel Datenträger voll), gehen die Ergebnisse verloren; das Fenster weist darauf hin
- **Umfang der Absicherung:** nur SQLite-Schreibfehler; ein Audiogerät, das beim Freigeben der Tonausgabe selbst blockiert, ist nicht abgesichert
- **Anzeige:** Speicherwarnung und Knopf „Erneut speichern“ nur im Programmfenster, nicht in der Browser-Oberfläche
- **Zielbereich:** Ein Schuss, der weiter als der Rand neben Ziel oder Blatt landet, zählt nicht als Fehlschuss (wird ignoriert); der Zielbereich ist nicht einstellbar; nach dem Startsignal des Reaktionstrainings zählt weiter der erste Treffer, auch weit daneben
- **Reaktionszeit:** anwendungsseitig, nicht unabhängig kalibriert (siehe unten)
- Die Einschränkungen der Erkennung (Spiegelungen im Zielbereich, gesättigte Fläche, helle Raumbeleuchtung) bestehen weiter

## Status nach 2.3.0

### 2.3.0 – Abgeschlossen (Stabilisierung und Zielbereich)

- ✔ **Stabilisierung der Trainingsprogramme:** Eine Einheit (Session, Distanzsimulation, Fangschuss, Reaktionstraining) lässt sich auch bei einem Datenbank-Schreibfehler beenden; die Ergebnisse bleiben sichtbar, die Statusleiste meldet „Speichern fehlgeschlagen“. Treffer, deren Kamerabild vor dem Start oder Ende einer Einheit liegt, werden nicht der nächsten Einheit zugeordnet. Nachgewiesen per Test: nie zwei Programme gleichzeitig, jedes Programm nach Abbruch oder Fehler ohne Neustart startbar, keine zweite Kamera-Instanz, Auflösungswechsel in allen vier Programmen gesperrt, Daten und Einstellungen bleiben erhalten, Datenbank aus 2.2.5 unverändert
- ✔ **Verbesserte Fehlerbehandlung:** Unerwartete Fehler und Datenbankfehler der API antworten als lesbare Meldung (HTTP 500 als JSON); die Qt-Oberfläche behandelt HTTP 400/403/409/500, fehlendes oder unvollständiges JSON und einen nicht antwortenden Dienst kontrolliert, behält den letzten gültigen Zustand und zeigt die Ursache (damit ist der offene Punkt UI-01 aus 2.0.2 abgeschlossen). Eine unlesbare Datenbankdatei wird beim Start beiseitegelegt statt den Start zu verhindern. Ein Abbruch des Reaktionstrainings beim Tonstart spielt keinen Ton mehr nach und meldet keinen Audiofehler
- ✔ **Zielbereich in allen vier Programmen:** Nur Treffer im Zielbereich (Rechteck um die Ziele, das Blatt bzw. die Zonen, plus Rand) werden gewertet; Treffer außerhalb (Spiegelungen) sind nur Testtreffer, Fehlschüsse im Randbereich zählen wie bisher. Der Zielbereich ist **fest: 25 % Rand, mindestens 5 % der Bildgröße**; im Reaktionstraining sind Fehlstarts auf ihn begrenzt
- ✔ **Konfigurierbare Rahmenanzeige:** Der Zielbereich erscheint als gestrichelter Rahmen in der Kameravorschau; Anzeige, Farbe, Deckkraft, Linienstärke und Strichmuster sind einstellbar (`area_frame_show`, `area_frame_color`, `area_frame_alpha`, `area_frame_width`, `area_frame_style`; Qt-Karte „Anzeige Zielbereichsrahmen“). Die fünf Parameter beeinflussen **ausschließlich die Darstellung**; Zielbereich, Erkennung, Schusszählung und Wertung bleiben bei ausgeblendetem Rahmen gleich
- 556 automatisierte Tests lokal (vorher 452; **keine CI**); Praxistest durch den Anwender abgeschlossen und abgenommen

### Offene Einschränkungen nach 2.3.0

- **Speicherfehler** *(Stand 2.3.0; in 2.4.0 weitgehend behoben, Rest siehe „Offene Einschränkungen nach 2.4.0“)*: Nach einem Datenbank-Schreibfehler sind die Ergebnisse der betroffenen Einheit nur im Speicher und können beim Beenden von LaserGun verloren gehen
- **Zielbereich:** Ein Schuss, der weiter als der Rand neben Ziel oder Blatt landet, zählt nicht als Fehlschuss (wird ignoriert); der Zielbereich ist nicht einstellbar. Nach dem Startsignal des Reaktionstrainings zählt weiter der erste Treffer, auch weit daneben; eine Spiegelung im Zielbereich kann gezählt werden
- **Reaktionszeit:** anwendungsseitig, nicht unabhängig kalibriert (siehe unten)
- Die Einschränkungen der Erkennung (Spiegelungen im Zielbereich, gesättigte Fläche, helle Raumbeleuchtung) bestehen weiter

## Status nach 2.2.5

### 2.2.5 – Abgeschlossen (Reaktionstraining)

- ✔ Reaktionstraining als vierter Trainingsmodus in der Qt-Desktop-Oberfläche (die Browser-Oberfläche hat ihn nicht)
- ✔ Zufälliges akustisches Startsignal (Standard 2–5 s, einstellbar) und Reaktionszeitmessung bis zum erkannten Lasertreffer
- ✔ A/C/D-Zonen als Polygone (Vorrang A vor C vor D) mit konfigurierbaren Strafzeiten (A 0 / C 0,5 / D 1,5 / Fehl 2,5 s)
- ✔ Fehlstart- (Runde wird wiederholt) und Zeitlimitbehandlung; ohne mögliches Startsignal endet das Training mit einer Fehlermeldung statt einer Scheinmessung
- ✔ Statistik (Ø, Bestzeit, Median, Streuung, Gesamtzeit) und Trainingshistorie mit Anzeige gespeicherter Serien, Löschen mit Bestätigung
- ✔ Sichere Integration in die vorhandene API (`/api/drill/*` mit Herkunfts-, JSON-, Rollen- und Eingabeprüfung); die vier Programme schließen sich gegenseitig aus
- ✔ Datenbankerweiterung ohne Verlust bestehender Trainingsdaten: die Tabellen `drill_series` und `drill_shots` werden beim Start additiv angelegt, bestehende Tabellen bleiben unverändert (Test mit Alt-Datenbank)
- ✔ Thread-Synchronisation (Zustand hinter einer Condition, Rückrufe und Ton außerhalb) und gemeinsame monotone Zeitbasis für Kamera- und Audioereignisse; Treffer werden nach ihrem Bildzeitpunkt vor oder nach dem Signal eingeordnet
- Optionale Audioausgabe über `sounddevice` (Installer installiert sie getrennt), sonst Systemplayer
- 452 automatisierte Tests lokal (vorher 368; **keine CI**); Praxistest durch den Anwender abgeschlossen und abgenommen

### Bekannte Messunsicherheit des Reaktionstrainings

- Die Reaktionszeit ist eine **anwendungsseitige Messung, nicht kalibriert**. Gemessen wird bis zu dem Zeitpunkt, zu dem die Kamera das Bild mit dem Laserpunkt geliefert hat, nicht bis zur Belichtung; Puffer von Kamera und Treiber sowie die Verzögerung der Audioausgabe sind nicht enthalten (nur über den Zeitausgleich korrigierbar). Die Bildrate begrenzt die Auflösung (bei 30 fps ca. 33 ms)
- Die Unsicherheit des Startsignals ist geschätzt (± 10 ms mit `sounddevice`, ± 80 ms mit Systemplayer), nicht gemessen. Am Praxisaufbau (MME-Schnittstelle, USB-Audio) meldete das Gerät eine Ausgabelatenz von 96 ms; der Schätzwert von ± 10 ms ist dort vermutlich zu optimistisch. Ein Wechsel auf eine genauere Audioschnittstelle (zum Beispiel WASAPI) ist nicht untersucht
- Es gibt keine unabhängige Kalibrierung der gesamten Messstrecke. Die Zeiten eignen sich für Vergleiche am selben Aufbau, nicht als absolute Millisekundenwerte
- Weitere Treffer in derselben Runde werden ignoriert

## Status nach 2.2.0

### 2.2.0 – Abgeschlossen (Robustere Lasererkennung)

- ✔ **CV-08:** Gesättigte, nahezu weiße Laserpunkte werden über den lokalen Helligkeitsanstieg erkannt, wenn die Rot-Erkennung nichts findet (neu auftretender, kleiner, im Kern nahezu gesättigter Punkt; helle Flächen und globale Helligkeitswechsel zählen nicht)
- ✔ **CV-09:** Nur punktförmige Bereiche gelten als Treffer (Größe höchstens 0,3 % der Bildfläche, relativ zur Auflösung; kompakte Form; ruhige Umgebung); ein Sprung der mittleren Bildhelligkeit um mindestens 2 Stufen (Licht an/aus) unterdrückt Treffer in diesem Bild
- Rote Laserpunkte werden an derselben Position gemeldet wie bisher; Schwelle, Mindestgröße und Sperrzeit unverändert
- Rückfall auf die Erkennung von 2.1.0 über `"detector": "classic"` in `settings.json`; das Protokoll nennt den Grund verworfener Kandidaten
- 368 automatisierte Tests lokal (vorher 342; **keine CI**), darunter künstliche Bildfolgen für beide Verfahren bei 640×480, 1280×720 und 1920×1080
- Praxis (Anwender): 10 von 10 auf Weiß bei abgedunkeltem Raum (`classic` und `robust`), Licht einschalten löst in `robust` keinen Treffer mehr aus, sehr heller Punkt (Gain 40) erkannt; zuletzt 1920×1080, Gain 5

### Offene Einschränkungen nach 2.2.0

- **Helle Raumbeleuchtung:** Dort wurde zuvor eine unzuverlässige Erkennung auf weißem Hintergrund beobachtet; die Ursache ist nicht abschließend nachgewiesen, ein vollständiger Treffertest bei normaler Raumbeleuchtung ist nicht dokumentiert
- **Spiegelungen:** Eine kleine gesättigte Spiegelung (zum Beispiel Bildglas) ist von einem weißen Laserpunkt nicht zu unterscheiden und kann einen Treffer auslösen, wenn sich dabei nicht die ganze Bildhelligkeit ändert. Eine Begrenzung der Erkennung auf die Zielfläche wurde erwogen, aber nicht umgesetzt (Fehlschüsse neben der Scheibe und der Betrieb ohne Session müssten geklärt werden)
- **Gesättigte Fläche:** Auf einer bereits weißen, gesättigten Fläche gibt es keinen Helligkeitsanstieg
- **Bewegung:** Direkt am Rand eines bewegten Objekts kann ein Treffer unterdrückt werden; erscheint ein Gegenstand im Bild, kann in diesem Bild kein Treffer gemeldet werden
- Das für 2.2.5 vorgesehene Reaktionstraining war nicht Teil von 2.2.0 und ist in 2.2.5 umgesetzt (siehe oben)

## Status nach 2.1.0

### 2.1.0 – Abgeschlossen (Kameramodus und Bildrate)

- Auswählbare Kameraauflösungen 640 × 480, 1280 × 720 und 1920 × 1080 in Desktop- und Weboberfläche (**CAM-03** umgesetzt)
- Bestehender Standard 1280 × 720; Installationen ohne Eintrag bleiben dabei
- Tatsächlich gelieferte Auflösung und Format (FOURCC, MJPG/YUY2) werden angezeigt; liefert der Treiber einen anderen Modus, wird dieser übernommen und erklärt
- Bildrate wird aus den Zeitpunkten tatsächlich gelesener Frames gemessen (nicht aus `CAP_PROP_FPS`)
- Hinweis bei weniger als 10 fps (Treffererkennung kann beeinträchtigt sein); es werden keine Einstellungen automatisch geändert
- Auflösung wird in den Einstellungen gespeichert; Kamerawechsel und Neuverbindung berücksichtigen sie
- Treffererkennung, Kalibrierung, Wertung, Trainingsprogramme und die Windows-Initialisierung aus 2.0.2 unverändert
- 342 automatisierte Tests lokal (vorher 307; **keine CI**); Praxistest durch den Anwender abgenommen. Weitere Kamera- und Betriebssystemkombinationen sind nicht vollständig getestet; nach einem Wechsel des Seitenverhältnisses ist eine neue Kalibrierung nötig

### Offen nach 2.1.0 (Stand 2.1.0; CV-08 und CV-09 inzwischen in 2.2.0 umgesetzt)

- **Belichtungsprüfung** (**CAM-02**, Belichtung und Gain): angefordert vs. tatsächlich wirksam, unter Windows weiterhin nicht nachgewiesen
- ✔ **CV-08:** Erkennung heller (gesättigter) Laserpunkte – in 2.2.0 umgesetzt
- ✔ **CV-09:** Fehlauslösungen durch Bewegung im Bild – in 2.2.0 umgesetzt (Einschränkungen siehe oben)
- **CAM-04**, **UI-03**, **UI-01** (defensive Behandlung fehlerhafter API-Antworten im Qt-Poll) und die Mess- und Testplattform (E2)

## Status nach 2.0.2

### 2.0.2 – Abgeschlossen

- API-Sicherheit verbessert (Host-/Origin-/Content-Type-Prüfung, striktes JSON)
- Kamerastabilität und Fehlerbehandlung verbessert (Fehler im Kamera-Thread, Freigabe, Wiederverbindung mit Pause)
- DirectShow-Initialisierung korrigiert (MJPG wird unter Windows nach der Auflösung ausgehandelt und zurückgelesen)
- Lock-Haltezeiten reduziert
- Konfigurationsspeicherung abgesichert (atomar, Sicherung, beschädigte Datei wird nicht still ersetzt)
- Eingabevalidierung erweitert
- Qt-Löschbestätigung ergänzt
- Automatisierte Regressionstests aufgebaut (307 Tests, lokal; **keine CI**)
- Praxistest durchgeführt (Umfang siehe unten)

### Referenzaufbau aus dem Praxistest (Windows 11, USB-Kamera)

| Parameter | Wert |
|---|---|
| Kameraauflösung / Format | 1280 × 720, MJPG (vorher YUY2) |
| Bildrate | ca. 30 fps (vorher ca. 4,2 fps) |
| Gain | 0 |
| Belichtung | 400 (angeforderter Wert) |
| Schwelle | 45 |
| Mindest-Blobfläche | 3 Pixel |
| Sperrzeit | 250 ms |
| Kameraabstand zur Scheibe | 160 cm |
| Treffererkennung | 21 von 21 auf hellem und dunklem Hintergrund |

Die unter Windows tatsächlich wirksame Belichtungszeit ist **nicht nachgewiesen**: LaserGun fordert 400 (40 ms) an, Windows rundet auf 2⁻⁵ s, eine Rückmeldung der Kamera gibt es nicht. Der Anwender hat den Praxistest als abgeschlossen gemeldet. Einzeln dokumentiert sind Kamera/Bildrate und Treffererkennung; Freies Training, Distanzsimulation beziehungsweise Fangschuss, Kalibrierung, Wertung, Kamera-Wiederverbindung und LAN-Zugriff sind **nicht einzeln dokumentiert**.

### Offene Themen aus dem Praxistest

- ✔ **CAM-03:** Kameraauflösung konfigurierbar machen (mehr Pixel auf der Scheibe) – in 2.1.0 umgesetzt (Auflösung wählbar, Format wird angezeigt; das Format selbst bleibt automatisch MJPG).
- **CAM-04:** Initialisierungszeit reduzieren (Start dauert ca. 5–6 s; jeder `cap.set()`-Aufruf baut den DirectShow-Graphen neu auf).
- ✔ **CV-08:** Gesättigte beziehungsweise nahezu weiße Laserpunkte untersuchen (bei Gain 40: Rotanstieg 26–51 gegenüber Helligkeitsanstieg 110–170) – in 2.2.0 umgesetzt.
- ✔ **CV-09:** Fehlauslösungen durch Bewegung im Bild untersuchen – in 2.2.0 umgesetzt.
- **UI-03:** Warnung bei zu kleiner Zielabbildung (Laserpunkt kleiner als die Mindestgröße der Erkennung).

## Vorgeschlagene Releasefolge

*Hinweis:* Die Zeilen 2.2.0 bis 2.4.0 sind die ursprüngliche Planung. Tatsächlich veröffentlicht wurden 2.2.0 bis 2.4.0 mit anderem Inhalt; maßgeblich sind die Abschnitte „Status nach …“ oben. Ihr Stand bleibt hier unverändert erhalten.

| Release | Ziel | Hauptarbeiten | Abnahme / Exit-Kriterien |
|---|---|---|---|
| **2.0.1** ✔ | Gesicherte Ausgangsbasis | Git-Tag, Originalquellen, keine Modifikation | privates Remote und Tag verifiziert (Phase 5) |
| **2.0.2** ✔ abgeschlossen (`v2.0.2`) | Technische Absicherung | API-Origin/Host und Content-Type, Kamera-Exception/Release/Reconnect, Lock-Hygiene, atomares `settings.json`, Eingabevalidierung, Löschbestätigung Qt, erste Geometrie-/Persistenztests, DirectShow-Kamera-Initialisierung (Praxisbefund) | API-Sicherheitsregression und Wertungsreferenztests bestanden; keine fachliche Änderung. Erreicht: 307 Tests lokal bestanden, Praxistest durchgeführt |
| **2.1.0** ✔ abgeschlossen (`v2.1.0`) | Kameramodus und Bildrate | Auswählbare Auflösung (640×480, 1280×720, 1920×1080), Anzeige von Ist-Auflösung, Format und gemessener Bildrate, Hinweis unter 10 fps, Speicherung in den Einstellungen | Erreicht: 342 Tests lokal bestanden, Praxistest abgenommen; Erkennung und Wertung unverändert |
| **nächste** (bisher als 2.1.0 geplant) | Mess- und Testplattform | Erkennung ohne Kamera aufrufbar, verlustfreie Frame-Aufzeichnung mit Metadaten, Replay, synthetische Testfälle, Timing und Kamera-Soll/Ist-Diagnose, Ausbau der Diagnose, Messung von Verarbeitungslatenzen und Frame-Verlusten, einfache GitHub-Actions-CI (Syntax und Tests) | Replay deterministisch; TP/FP/FN, Positionsfehler, Frame- und Callback-Dauer auswertbar |
| **2.2.0** | Erkennungsgenauigkeit | Blob-Score/Größen- und Formfilter vergleichen, Pixelkoordinaten-Offset prüfen, Schutzfenster bei Belichtungswechsel, Pulssignatur und Kamera-Rückprüfung untersuchen; Optimierungen selektiv übernehmen | messbarer Qualitätsgewinn ohne nachteiligen Recall; Referenzdaten für mehrere Bedingungen |
| **2.3.0** | Architektur und Daten | Zustandsklasse, vereinheitlichte serverseitige Aggregation, Qt-Fehlerpfade/Blockaden, `PRAGMA user_version`, additive Migrationen, Kalibrier-/Geometrie-/App-Version und Erkennungsparameter je Einheit persistieren | Bestehende DB migriert ohne Datenverlust, Sim/Game-Auswertung historisch reproduzierbar, Qt/Web gleichwertig |
| **2.4.0** | Erweiterbarkeit und Funktionen | Entscheidung Datenquelle `scheiben/` vs. `game.py`, versionierte Scheibendefinition, Zonenzuordnung und Punkte flexibler, Session-Export/Detailauswertung, neue Scheibentypen nach fachlicher Freigabe | alte Übungs-IDs und Ergebnisse gültig, neue Definition mit Regressionstest, vollständige Darstellung in beiden UIs |
| **2.5.0** ✔ abgenommen (PR #7, Tag `v2.5.0`) | Experimentelle Tageslicht-Erkennung | CV-10 Detektor `experimental`, CV-11 Aufzeichnung/Wiedergabe von Kameraframes und Vergleichstests, CV-12 Vergleich und Freigabeentscheidung; nur normale Webcams, keine Spezialhardware | Erreicht: 646 Tests lokal bestanden, Praxisabnahme mit zwei realen Aufnahmen als optionaler experimenteller Detektor; keine Überlegenheit gegenüber `robust` belegt, `robust` bleibt Standard |
| **3.0.0** | Belastbare Produktfreigabe | reproduzierbare Dependencies, Installer/Update/Uninstall-Tests Windows/macOS/Linux, Backup/Restore, Dokumentation, CI, Hardware-Testmatrix und Freigabekriterien | sauberer Greenfield-Rollout, Upgrade von 2.0.1, Restore und reale Hardwaretests nachgewiesen |

## Epic-Backlog und Reihenfolge

### E0 – Governance / Freigabe

- GitHub-PR-Workflow und Referenz `v2.0.1` sichern. Keine Force-Pushes oder nachträglichen Änderungen am Tag.
- Die Review-Berichte im Repo als Dokumentation versionieren, sofern vom Maintainer gewünscht.
- Separaten Qualitäts-/Security-Review ausführen: der bislang als Phase 5 bezeichnete Bericht ist Architektur, nicht Security.

### E1 – Safety Net und Sicherheit (2.0.2) – abgeschlossen

- ✔ **SEC-01:** `app.py` Schreibendpunkte, besonders `/api/net`, gegen Browser-Cross-Site-Zugriffe und DNS-Rebinding absichern (Phase 1 C-1). Sicherheits- und Negativtests erstellen.
- ✔ **CAM-01:** `_run/_loop` Ausnahmebehandlung, Kamera-Freigabe, Log und Wiederanlauf (Phase 5 A-2).
- ✔ **ARC-01:** Lock-Haltezeiten in `/api/state` und Sessionstart verkürzen; Semantik der JSON-Antwort erhalten (Phase 5 A-1/A-5).
- ✔ **CFG-01:** Einstellungen atomar mit eigenem Lock speichern; beschädigte Datei melden statt stumm defaults zu übernehmen (Phase 5 A-3).
- ✔ **TEST-01:** Referenzpunkte und Grenzfälle für `scoring`, `circles`, `game`, temporäre SQLite-Datenbank (Phasen 2/4/5). Grundlage geschaffen (307 Tests); Detektor-Tests ohne Kamera und Replay folgen in der Mess- und Testplattform.
- ◐ **UI-01:** Qt-Löschbestätigung, defensive Behandlung fehlerhafter API-Antworten (Phase 2 F-1; Phase 5 A-6). Umgesetzt ist die Löschbestätigung; die defensive Behandlung fehlerhafter API-Antworten im Qt-Poll ist weiterhin offen (siehe UI-02).
- ✔ **API-02:** Eingabevalidierung für die API-Routen (ungültige Eingaben ergeben 400 statt 500, entartete Ziele und Kalibrierecken werden abgewiesen).
- ✔ **CAM-00:** DirectShow-Initialisierung korrigiert (Praxisbefund: YUY2 mit ca. 4,2 fps statt MJPG mit ca. 30 fps); Rücklesen von Format, Größe und Bildrate unter Windows, ein Ersatzversuch, Diagnose unter `/diag`.

### E2 – Detektor-Messbarkeit (nächste Version, bisher als 2.1.0 geplant)

- **CV-01:** Detektor aus Kameralebenszyklus entkoppeln, algorithmisch identisches Verhalten.
- **CV-02:** Verlustfreie Frameaufzeichnung mit Zeitstempel, Parametern, Annotation; Replay ohne Hardware.
- **CV-03:** Metriken TP/FP/FN, False Positives/min, Trefferpositionsfehler, Latenz; synthetische Frame-Sets.
- **CV-04:** Instrumentierung tatsächlicher Kameraeigenschaften und getrennte Verarbeitungs-, Callback-, Speicher- und Anzeigedauer.
- **OPS-00:** Einfache GitHub-Actions-CI (Syntaxprüfung und Testsuite); die vollständige CI mit Plattformmatrix bleibt OPS-03 (3.0.0).

### E3 – Erkennungsoptimierung (2.2.0)

- **CV-05:** Blobauswahl nach aussagekräftigem Score vs. nur Größe, obere Flächenbegrenzung/Filter; messbasierte Annahme.
- **CV-06:** 0,5-Pixel-Konventionsabweichung mit synthetischen Punkten validieren.
- **CV-07:** Impuls-Anstieg/Abfall und Sperrzeit vergleichen; keine unnötige Verzögerung einführen.
- **CAM-02:** Angefordert vs. tatsächlich wirksam für Belichtung/Gain/FPS; Schutz bei Parameteränderung. In 2.0.2 teilweise umgesetzt: Format, Größe und Bildrate werden unter Windows zurückgelesen; Belichtung und Gain sind weiterhin offen.
- **PERF-01:** JPEG nur bei Bedarf / Frame-Kopien vermeiden, nur nach Vorher-Nachher-Messung.
- **PERF-02:** Queue für Trefferpersistenz nur nach nachgewiesener Blockade – Risiko des Verlusts nichtpersistierter Treffer beachten (Phase 5).

### E4 – Daten und Wartbarkeit (2.3.0)

- **DB-01:** Schema-Versionierung und additive Migration mit Backup.
- **DB-02:** Eckpunkte, Bildgröße, Geometrieversion, Programmversion und Kamera-/Erkennungsparameter pro Serie; Peak bei Sim/Game.
- **ARC-02:** Gekapselter Zustand in `app.py`, API-Vertrag unverändert.
- **ARC-03:** Server als einheitliche Quelle für Ø Ring, Zonenpunkte und Serienkennzahlen; Qt und Web ziehen identische Werte.
- **UI-02:** Qt-Aufrufe mit langer Dauer isolieren; alte Zuschauer-Ergebnisse in abgestimmter Zustandssemantik behandeln.

### E5 – Funktionale Erweiterbarkeit (2.4.0)

- **TARGET-01:** Konflikt Vorlage ↔ Code beim Schwarzwild-Seitenkopf und Maßstab 1:3,5 fachlich entscheiden (Phase 4 D-6/D-7).
- **TARGET-02:** Versionierte Definitionen mit eindeutigen IDs; pragmatisches Zwei-Ebenen-Modell (Bildraumziel `Target`, Papierscheibe für Sim/Game) statt erzwungenem Universalmodell.
- **TARGET-03:** Zonenwerte und Farben datengetrieben, ohne feste A/B/C-Voraussetzungen; nur mit passender Datenmigration.
- **FEATURE-01:** CSV-Export, historische Sessiondetails, nach Bedarf weitere Scheibentypen/Trainingsmodi.

### E6 – Release-Qualität (3.0.0)

- **OPS-01:** reproduzierbare Installation / getestete Abhängigkeitsversionen und Herkunft externer Hilfsprogramme.
- **OPS-02:** Greenfield, Update, Deinstallation, Sicherung und Wiederherstellung auf Zielplattformen.
- **OPS-03:** CI mit Syntax, Unit-/Integration-, Security- und Replay-Regressionstests; definierte Unterstützungsmatrix Kameras/Betriebssysteme.
- **OPS-04:** Release-Checkliste, Changelog, bekannte Einschränkungen, Bedienungs-/Diagnosehinweise.

## Abhängigkeiten und Meilensteine

```mermaid
flowchart LR
  B[2.0.1 Baseline] --> S[2.0.2 Sicherheit und Referenztests]
  S --> M[2.1.0 Replay und Metriken]
  M --> D[2.2.0 Detektoroptimierung]
  S --> A[2.3.0 Architektur und Migration]
  A --> F[2.4.0 Scheiben und Funktionen]
  D --> R[3.0.0 Freigabe]
  F --> R
```

- **Gate G0:** Git-Baseline reproduzierbar wiederherstellbar. ✔ erfüllt (`v2.0.1`, `v2.0.2`).
- **Gate G1:** Sicherheitsfixes und Wertungsreferenzen unter CI geprüft. Für 2.0.2 lokal erfüllt (307 Tests); die CI-Anbindung fehlt noch (OPS-00, 2.1.0).
- **Gate G2:** Detektor exakt reproduzierbar und messbar.
- **Gate G3:** Änderungen bestehen Blindvergleich gegen Referenzsequenzen; die Qualität verschlechtert sich nicht.
- **Gate G4:** Migration von einer 2.0.1-Datenbank inkl. Restore erfolgreich.
- **Gate G5:** Beide UIs und alle drei Trainingsprogramme bestanden End-to-End-Tests.
- **Gate G6:** Neuinstallation und Upgrade auf unterstützten Plattformen erfolgreich.

## Was ausdrücklich nicht eingeplant ist

Kein automatischer Ersatz des OpenCV-Algorithmus durch ML/KI, keine GPU-Pflicht, keine Microservices, keine Ablösung einer der Oberflächen, keine Queue ohne Messbefund und kein sofortiges universelles Scheiben-Plugin-System. Die fachliche Validität der Wild-Trefferzonen und Ursachen-/Trainingsempfehlungstexte ist nicht durch Codeanalyse bewiesen und braucht eine gesonderte fachliche Freigabe.

## Backlog-Prinzip für GitHub

Je Epic eine GitHub-Issue-Gruppe oder ein Milestone; konkrete Maßnahmen als kleine Issues mit Evidenz, Akzeptanzkriterium, Risikoklasse und Regressionstest. Umsetzung auf `feature/*`- bzw. `fix/*`-Branches per Pull Request gegen `main`. Releases nur aus überprüften Ständen taggen. Alle hier genannten Versionsbezeichnungen außer `v2.0.1` sind zunächst Planungsnamen.
