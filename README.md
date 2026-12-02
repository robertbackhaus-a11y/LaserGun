# LaserGun 2.5 – Dry-Fire-Lasertrainer (macOS · Windows · Linux)

Webcam (z. B. Hama C-400) + rote Laserpatrone → Treffererkennung, Wertung, Verlauf. LaserGun erkennt den Laserpunkt im Kamerabild, ordnet ihn einem Ziel zu und wertet das Training aus. Es gibt fünf Trainingsmodi.

## Trainingsmodi

Das Programm wird im Tab *Training* oben ausgewählt (Reihenfolge in der Auswahl wie unten):

| Modus | Zweck | Qt-Fenster | Browser |
|---|---|---|---|
| **Freies Training (Ring/Zone)** | Eigene Ringscheiben oder Zonen markieren, Ringwerte summieren | ja | ja |
| **Distanzsimulation (Kreisstufen)** | Kleinere Scheibe auf kurzer Distanz als Ersatz für eine größere auf weiter Distanz, Serien mit Trefferquote | ja | ja |
| **Fangschuss (Wild)** | Hirn- und Kammerzonen von Schwarz-, Reh- und Rotwild, Punktewertung | ja | ja |
| **Reaktion (Zufalls-Startsignal)** | Zufälliger Startton, Zeit bis zum Treffer, A/C/D-Zonen mit Strafzeit | ja | **nein** |
| **DSB 2.53 GK-Pistole (4 m)** | Wettkampf 25 m Pistole 9 mm: Probe, Präzision, Duell in einem Durchlauf, Kommandotöne, Ringwertung | ja | **nein** |

Alle Modi nutzen dieselbe Kamera und dieselbe Treffererkennung. Die Ergebnisse stehen im *Verlauf*.

**Zielbereich:** In jedem Programm zählen nur Treffer innerhalb eines Zielbereichs: dem Rechteck um die Ziele (Freies Training), um die vier Eckmarken des Blatts (Distanzsimulation, Fangschuss) bzw. um die Zonen (Reaktion), jeweils mit 25 % Rand. Es ist im Kamerabild gestrichelt eingezeichnet. Treffer weiter außen, zum Beispiel Spiegelungen am Bildrand, werden nur als Testtreffer angezeigt und nicht gewertet. Ein Schuss, der weiter als der Rand neben der Scheibe landet, wird deshalb nicht als Fehlschuss gezählt. Der Zielbereich selbst ist fest; nur die Darstellung des Rahmens ist einstellbar (siehe „Anzeige des Zielbereichsrahmens“).

## Oberfläche

Ab 2.0 startet LaserGun als **eigenes Programmfenster** (Qt/PySide6) – links Kamerabild, rechts die Tabs *Training* und *Einstellungen*, unten *Verlauf öffnen*.
Die Browser-Oberfläche gibt es weiter für andere Geräte im Netz (siehe „Zugriff von anderen Rechnern“) und als Rückfall: `python3 run.py --web`. Sie bietet Freies Training, Distanzsimulation und Fangschuss, **nicht** das Reaktionstraining; dieses lässt sich nur im Programmfenster bedienen und wird im Browser auch nicht angezeigt.

## Installation

Release-ZIP entpacken, dann:

| System | Aufruf |
|---|---|
| **Windows 10/11** | `install.bat` doppelklicken (SmartScreen: „Weitere Informationen“ › „Trotzdem ausführen“) |
| **macOS** | Terminal: `sh install.sh` – oder `install.command` per Rechtsklick › Öffnen |
| **Linux** | Terminal: `sh install.sh` |

Der Installer
1. **prüft die Plattform** – OS, Architektur, Python ≥ 3.9 (fehlt es: Windows per winget, macOS über Xcode-CLT/Homebrew, Linux über apt/dnf/pacman/zypper), venv, Kamera, Speicherplatz,
2. **prüft die Repositories** – PyPI, OS-Paketquellen (Linux: v4l-utils), GitHub für uvc-util (macOS), piwheels/Systempakete bei ARM-32-bit (Raspberry Pi),
3. **installiert** – Programmdateien, eigene Python-Umgebung (`.venv`), Pakete, Belichtungswerkzeug und, soweit möglich, das optionale Audiopaket `sounddevice`; vorhandene Trainingsdaten bleiben erhalten,
4. **legt Verknüpfungen an** – Windows: Desktop + Startmenü · macOS: `~/Applications/LaserGun.app` + Desktop · Linux: Anwendungsmenü + Desktop.

Installationsordner: Windows `%LOCALAPPDATA%\LaserGun` · macOS `~/Library/Application Support/LaserGun` · Linux `~/.local/share/lasergun`

Optionen: `--target DIR`, `--import-data DIR` (Daten einer alten Installation übernehmen, z. B. `/Applications/lasergun`), `--yes`, `--no-desktop`, `--system-packages` (Linux).
Deinstallieren: Windows `Deinstallieren.cmd`, macOS/Linux `uninstall.sh` im Installationsordner (fragt, ob die Trainingsdaten bleiben).

Kamerarechte: macOS › Datenschutz › Kamera › Terminal · Windows › Datenschutz › Kamera › Desktop-Apps · Linux › Gruppe `video` (bietet der Installer an).

Entwicklerstart ohne Installation: `python3 run.py` (Desktop) bzw. `python3 run.py --web` (Browser).

### Audio (nur Reaktionstraining)

Das Reaktionstraining braucht eine Tonausgabe. Der Installer richtet dafür das optionale Python-Paket **`sounddevice`** (PortAudio) ein; unter Linux zusätzlich die Systembibliothek `libportaudio2` (Fedora/Arch: `portaudio`). Es ist keine Pflicht für die übrigen Modi: schlägt die Installation fehl, läuft LaserGun weiter, und das Startsignal kommt über den Systemplayer (Windows `winsound`, macOS `afplay`, Linux `paplay`/`aplay`/`pw-play`), mit geschätzter statt aus dem Audiogerät abgeleiteter Latenz (ungenauer). Der Installer meldet am Ende, welche Variante nutzbar ist. Ein fehlendes Abspielprogramm oder ein Fehler beim Start der Tonausgabe wird gemeldet (das Training startet nicht bzw. endet mit einer Meldung und misst nichts). Ob der Ton tatsächlich zu hören ist, kann LaserGun beim Systemplayer unter Windows nicht prüfen – das Prüfen übernimmt **Ton testen** im Reaktions-Panel.

## Kamera wählen

Rechts unter „Kamera" den Index wählen (wird gespeichert). Laptops mit eingebauter Kamera: externe Webcam meist **Index 1**.

Darunter lässt sich die **Auflösung** wählen (640×480, 1280×720 Standard, 1920×1080); sie wird gespeichert und lässt sich nicht während einer laufenden Session oder Serie ändern. Nicht jede Kamera liefert jede Auflösung: Ersetzt der Treiber den Modus, übernimmt LaserGun den tatsächlich gelieferten und zeigt das an. Nach einem Wechsel des Seitenverhältnisses müssen Ziele und Eckmarken neu markiert werden.

Die Statusleiste zeigt die **tatsächliche** Auflösung, das Format (MJPG/YUY2) und die **gemessene Bildrate** (aus den wirklich gelesenen Bildern, nicht aus der Treiberangabe). Unter 10 Bildern pro Sekunde weist sie darauf hin, dass Treffer übersehen werden können; ebenso bei fehlendem MJPG. Meist hilft ein anderer USB-Port (möglichst USB 3, kein Hub) oder eine kleinere Auflösung. LaserGun ändert dabei nichts von selbst.

## Belichtung – der kritische Punkt

Der Laserimpuls ist ~1 ms kurz. Zuverlässig erkannt wird er nur bei **fixer Belichtung ~40 ms** und abgedunkeltem Raum.
In der App: Auto-Belichtung aus, Belichtung 400 (= 40 ms), Gain 40 → „Belichtung anwenden".

| System | Steuerung | Hinweis |
|---|---|---|
| macOS | `uvc-util` (baut der Installer aus GitHub, braucht Xcode-CLT) | „uvc-util Gerät“ = Index aus `uvc-util -d` |
| Linux | `v4l2-ctl` (Paket v4l-utils) | Gerät = `/dev/video<Kamera-Index>` |
| Windows | DirectShow über OpenCV | Belichtung wird auf 2er-Potenzen gerundet (40 ms → 2⁻⁵ s ≈ 31 ms) |

Greift nichts: Raum stärker abdunkeln und Schwelle senken. macOS-Alternative: `brew install --cask cameracontroller`.

## Freies Training (Ring/Zone)

Programm *Freies Training*:

1. **Ziele markieren:** Typ wählen
   - *Ringscheibe*: Punkte rund um den **äußersten Wertungsring** klicken (≥5, gleichmäßig verteilt) → Ellipse wird eingepasst, 10 Ringe werden angezeigt. „Äußerster Ring" = Wert des äußeren Rings (Standard 1).
   - *Zone*: beliebiges Polygon (Silhouette, Stahlziel …), zählt Treffer ohne Ringwert.
2. **Nächstes Ziel** → weiteres Ziel, oder **OK – Übung starten**.
3. Treffer: **rot = letzter**, **gelb = frühere**. Ringwerte werden laufend summiert.
4. **Session beenden** → Ergebnis wird gespeichert. „Gleiche Ziele, neue Session" für Serien.
5. **Verlauf**: alle Sessions, Ø-Ring-Kurve (+ gleitender Schnitt über 5), Detailansicht mit Trefferbild.

## Distanzsimulation (Kreisstufen)

Programm oben rechts auf **Distanzsimulation** stellen.
1. Reale Distanz (3/5/7 m) und simulierte Distanz (10/15/25 m) wählen. Die ★-Stufe ist die Empfehlung.
2. **PDF Stufe** öffnen und mit **100 % / Tatsächliche Größe** drucken. Kontrolllinie nachmessen (100 mm).
3. Scheibe aufhängen, im Kamerabild die roten **Eckmarken 1→2→3→4** anklicken. Später reicht „Letzte Kalibrierung“, wenn Kamera und Blatt unverändert sind.
4. Auflösung prüfen: Der Kreis muss ≥ 10 px groß sein, sonst ist die Stufe gesperrt.
5. **Serie starten**. Die Serie endet automatisch nach der eingestellten Schusszahl.

Skalierung: Ø_real = Ø_sim × real / sim. Ein Treffer zählt, wenn der Laserpunkt im Radius liegt.
Mit Kaliberzuschlag kommt das halbe Kaliber dazu (skaliert), also wie beim Loch, das die Linie berührt.

Empfehlung je simulierter Distanz:
- **Kleiner:** Die letzten 3 Serien auf der Stufe jeweils ≥ 85 % und mindestens 60 Schuss auf dieser Stufe.
- **Größer:** Die letzten 2 Serien jeweils < 60 %.
- Sonst Stufe halten.

Bei systematischer Ablage der mittleren Treffpunktlage (≥ ¼ Kreisradius und statistisch signifikant) erscheint ein Hinweis auf einen Abzugs- oder Griffehler.

## Fangschuss (Wild)

Programm **Fangschuss (Wild)**. Wildart (Schwarzwild / Rehwild / Rotwild) und Übung einzeln wählen:
**Haupt frontal**, **Haupt seitlich**, **Kammer (breit)** → 9 Einzelübungen.

1. Reale Distanz (3/5/7 m) und simulierte Distanz wählen. Maßstab = sim / real. Es werden nur Distanzen angeboten, bei denen die Zonen aufs A4-Blatt passen.
2. **PDF Übung** (eine Seite), **PDF Wildart** (3 Seiten) oder **PDF alle** (9 Seiten) mit 100 % drucken. Passt eine Übung nicht, nimmt die Seite die nächstgrößere Sim-Distanz – steht im Seitenkopf, die App rechnet automatisch gleich.
3. Eckmarken 1→4 anklicken (gleiches Blattformat wie Distanzsimulation, „Letzte Kalibrierung“ funktioniert übergreifend).
4. **Serie starten**.

Wertung: **A** Hirn bzw. Kammer = 5 P., **B** Träger bzw. Wirbelsäule (Hochblatt) = 3 P., Treffer im übrigen Wildkörper = 0 P. („kein Fangschuss / Nachsuche“), außerhalb = Fehlschuss.
Treffpunktlage und Ø-Abstand werden in **cm am Stück** (Originalgröße) relativ zur A-Mitte angezeigt.
Empfehlung: ≥ 90 % A-Quote in 3 Serien → nächstgrößere simulierte Distanz.

**Darstellung Silhouette** (aufklappbar im Fangschuss-Panel): Umrissfarbe und Strichstärke für den Druck, Füllfarbe, Farbe und Linienstärke des Overlays im Kamerabild. Wird gespeichert, danach PDF neu drucken. Empfehlung: helle Füllung, dunkler Umriss – keine roten oder sehr dunklen Flächen, die schlucken den Laserpunkt.

**Wirksame Sim-Distanz:** Die Silhouette wird immer vollständig gedruckt. Passt sie bei der gewählten Distanz nicht aufs Blatt, gilt die nächstgrößere (Anzeige „→ wirksam … m“). PDF und Auswertung nutzen dieselbe Regel.

Schwarzwild Haupt frontal/seitlich entspricht der ermittelten Vorlage (`scheiben/fangschuss_schwarzwild.*`: Hirn Ø 5 cm 2–4 cm über Augenlinie; seitlich Hirn 7×5 cm, Träger 4,5×6,5 cm).
Rehwild/Rotwild: Hirn Ø ~4 / ~7 cm, Kammer Ø ~15 / ~30 cm. Alle Zonen schematisch – Richtwerte, keine Anatomie-Vorlage.

## Reaktion (Zufalls-Startsignal)

Programm **Reaktion (Zufalls-Startsignal)** – **nur im Programmfenster (Qt)**, nicht in der Browser-Oberfläche. Für eine aufgehängte Scheibe, zum Beispiel eine VTAC-Skelettscheibe A1 (594 × 841 mm) auf 3 oder 5 m. Voraussetzung ist eine Tonausgabe (siehe „Audio“ unter Installation).
1. Scheibe aufhängen, Distanz wählen.
2. Zonen aufziehen: Klasse **A / C / D** wählen, Eckpunkte im Kamerabild anklicken, „Zone abschließen“ (Enter). Mehrere A-Zonen sind möglich (Kopf, Brust, Becken). Vorrang A vor C vor D; ein Treffer genau auf der Zonenkante zählt als getroffen. „Letzte“ lädt die zuletzt benutzten Zonen.
3. Mit „Ton testen“ die Audioausgabe prüfen, dann **Serie starten** (Leertaste). Je Runde: Pause, zufällige Wartezeit (Standard 2–5 s), Startsignal, Zeit bis zum Lasertreffer.
4. Wertung je Schuss: Reaktionszeit + Strafzeit der Zone (A +0, C +0,5, D +1,5, Fehl und Zeitlimit +2,5 s – einstellbar). Ein Treffer vor dem Signal ist ein **Fehlstart**; die Runde wird wiederholt. Das gilt nur im **Zielbereich** (gestrichelter Rahmen um die Zonen, 25 % Rand): Treffer weiter außen, etwa Spiegelungen am Bildrand, zählen vor dem Signal nicht und werden nur als Testtreffer angezeigt. Esc bricht ab. Je Runde zählt nur der erste Treffer; ohne Treffer innerhalb des Zeitlimits gilt die Runde als überschritten (Strafzeit Fehl). Nach der Serie zeigt das Ergebnis Ø-Reaktionszeit, Bestzeit, Median, Streuung, Gesamtzeit mit Strafe, die Verteilung auf A / C / D / Fehl und die Zahl der Fehlstarts. Abgeschlossene und abgebrochene Serien stehen im *Verlauf* unter „Reaktion“ (Auswahl einer Serie zeigt alle Schüsse; Löschen verlangt eine Bestätigung).

**Messgenauigkeit:** Die Zeit ist eine anwendungsseitige Messung, keine kalibrierte. Gemessen wird vom Beginn des Startsignals bis zu dem Zeitpunkt, zu dem die Kamera das Bild mit dem Laserpunkt geliefert hat; beide Zeiten stammen von derselben monotonen Uhr. Nicht enthalten sind die Verzögerung von Kamera und Treiber (Puffer, Belichtung) und die des Lautsprechers (bei Bluetooth deutlich). Abgezogen wird die halbe Belichtungszeit (Sollwert) und ein einstellbarer Zeitausgleich. Die Auflösung ist durch den Bildabstand begrenzt (bei 30 fps ca. 33 ms). Mit `sounddevice` (PortAudio) wird der Ton-Zeitpunkt aus der Ausgabezeit des Audiogeräts abgeleitet, die Unsicherheit ist mit ca. ± 10 ms geschätzt; ohne `sounddevice` startet ein Systemplayer mit geschätzter Latenz (ca. ± 80 ms). Beide Werte sind Schätzungen und nicht gemessen. Für Vergleiche zwischen Serien am selben Aufbau ist die Messung brauchbar, für absolute Zeiten nicht ohne eigene Kalibrierung.

Ist kein Startsignal möglich (kein Abspielprogramm, Audiogerät fehlt), endet das Training mit einer Meldung, ohne eine Zeit zu messen.

## DSB 2.53 GK-Pistole (4 m)

Programm **DSB 2.53 GK-Pistole (4 m)** – nur im Programmfenster, wie das Reaktionstraining mit Tonausgabe. Grundlage ist die DSB-Sportordnung Teil 2, Regel 2.21 (Stand 01.01.2021).
1. **PDF Präzisionsscheibe** und **PDF Duellscheibe** drucken (je ein A4-Blatt, schwarz-weiß, Scheibe mittig, Maßstab 4 m ≙ 25 m, Eckmarken 1–4, Kontrollmaß 100 mm; 100 % / tatsächliche Größe). Präzisionsscheibe auf 4 m aufhängen, Eckmarken im Kamerabild anklicken. Die Duellscheibe wird später an derselben Stelle aufgelegt; die Kalibrierung gilt für beide.
2. **Wettkampf starten.** Danach läuft alles ohne Bedienung am Rechner: Probeserie 5 Schuss / 150 s (abschaltbar), Präzision 4 × 5 Schuss / 150 s, automatischer Wechsel der Wertung auf die Duellscheibe (Anzeige „Scheibenwechsel“, Blatt in der LADEN-Zeit vor Duell 1 tauschen), Duell 4 × 5 Schuss / 20 s, Ergebnis. Je Serie: LADEN (60 s, kürzbar), ACHTUNG, drei Zähltöne, START, STOP. Höchstergebnis 400 Ringe.
3. **Visierbild „Spiegel aufsitzend“:** Der Laserpunkt gilt als Haltepunkt am unteren Spiegelrand. Gewertet wird ein virtueller Treffer um den Spiegelradius darüber; der Laserpunkt selbst wird unverändert gespeichert. Keine ballistische Korrektur.
4. Wertung: ganze Ringe, Schusslochrand 9 mm berührt den Ring = höherer Wert. Treffer nach LADEN vor START zählen nicht und kosten 2 Ringe, je Schuss zu viel werden die höchsten Werte gestrichen und 2 Ringe abgezogen (Regel 2.5.2, nicht in der Probe). Treffer nach STOP zählen nicht.

Ringmaße und Spiegel nach DSB-Sportordnung Anhang 0.20: Präzision Scheibe Nr. 4, Duell Scheibe Nr. 9; der Innenzehner wird nicht ausgewertet. **Nicht in der Regel festgelegt:** Der Abstand ACHTUNG → Zählen (2 s) ist in der Regel nicht festgelegt. Ergebnisse stehen im *Verlauf* unter „DSB 2.53“.

## Anzeige des Zielbereichsrahmens

**Sichtbarer Rahmen und aktiver Zielbereich sind zwei verschiedene Dinge.** Der *aktive Zielbereich* ist das berechnete Rechteck (um Ziele, Blatt bzw. Zonen, plus 25 % Rand, mindestens 5 % des Bildes): Nur Treffer darin werden gewertet, Treffer außerhalb (Spiegelungen) sind nur Testtreffer, Fehlschüsse darin zählen wie gewohnt. Dieser Bereich ist fest und nicht einstellbar. Der *sichtbare Rahmen* ist lediglich seine Einzeichnung im Kamerabild. Die Einstellungen unten ändern nur diese Darstellung, in allen vier Programmen gleich. Ist der Rahmen ausgeblendet, gilt der Zielbereich unverändert weiter: Treffer außerhalb werden weiter ignoriert, und Erkennung, Schusszählung und Wertung bleiben gleich.

Einstellbar im Programmfenster unter *Einstellungen › Anzeige Zielbereichsrahmen* (die Änderung ist sofort in der Kameravorschau sichtbar und wird gespeichert; „Standard wiederherstellen“ setzt alles zurück) oder in `data/settings.json` (LaserGun vorher beenden):

| Einstellung | Schlüssel | Standard | Werte |
|---|---|---|---|
| Rahmen anzeigen | `area_frame_show` | `true` | `true`/`false` |
| Linienfarbe | `area_frame_color` | `"#ffffff"` (weiß) | `"#rrggbb"` |
| Deckkraft | `area_frame_alpha` | `47` (= Alpha 120 von 255) | 0–100 % |
| Linienstärke | `area_frame_width` | `1.2` | 0,5–6,0 Bildpunkte |
| Strichmuster | `area_frame_style` | `"dash"` (gestrichelt) | `solid` durchgezogen · `dash` gestrichelt · `long` lang gestrichelt · `dot` gepunktet |

Die Standardwerte sind die bisherige Darstellung. Über die Oberfläche eingegebene Zahlen werden auf den Bereich begrenzt, ungültige Typen oder Farben lehnt LaserGun ab; ungültige Werte in der Datei ersetzt es beim Start durch die Standardwerte und schreibt eine Warnung ins Protokoll. Der Rahmen erscheint nur im Programmfenster, nicht in der Browser-Ansicht.

## Programmende, Abbruch und Speicherfehler

**Was mit den Trainingsdaten geschieht**

| Fall | Ergebnis |
|---|---|
| **Einheit regulär beendet** (Session beenden, Serie abgeschlossen, Reaktionsserie fertig) | Alles ist in der Datenbank, die Serie ist als abgeschlossen gekennzeichnet. |
| **Abbruch** (Serie abbrechen, Training stoppen) | Bis dahin geschossene Schüsse bleiben; die Serie ist als **abgebrochen** gekennzeichnet (im Verlauf „abgebr.“). Ein Abbruch ohne Schuss hinterlässt nichts. |
| **Fenster schließen** während einer Einheit | Wie ein Abbruch: Die Einheit wird beendet und als abgebrochen gekennzeichnet (eine Session einfach beendet), es werden keine neuen Treffer mehr verarbeitet, ein laufender Ton wird gestoppt, Audioausgabe und Kamera werden freigegeben, der Trainings-Thread endet. Die Wartezeiten sind begrenzt: auf den Trainings-Thread höchstens 2 s, auf den Kamera-Thread höchstens 3 s; ein Hänger dort verzögert das Schließen also nur kurz. Nicht abgesichert ist ein Audiogerät, das beim Freigeben der Tonausgabe selbst blockiert. Das Ergebnis bleibt erhalten und ist im Verlauf sichtbar. |
| **Speicherfehler** (Datenträger voll, Datenbank gesperrt) während einer Einheit | Die Einheit läuft weiter, Schüsse bleiben sichtbar und gezählt. Die Statusleiste des Programmfensters zeigt „Speichern fehlgeschlagen (N offen)“ und den Knopf **Erneut speichern** (die Browser-Oberfläche zeigt diese Warnung nicht). Gespeichert wird außerdem automatisch beim Start der nächsten Einheit und beim Programmende. Wiederholungen schreiben nur, was fehlt, es entstehen keine doppelten Sessions oder Treffer. |
| **Speicherfehler besteht beim Programmende fort** | Die offenen Teile werden in `data/unsaved.json` gesichert; das Fenster nennt die Datei. Beim nächsten Start übernimmt LaserGun sie in die Datenbank und löscht die Datei. Einheiten, die beim Ende noch offen waren, gelten als abgebrochen. Ist die Datenbank dann noch nicht nutzbar, bleibt die Datei bestehen und die Statusleiste meldet es. |

**Was ausdrücklich nicht abgefangen wird:** LaserGun ist nicht absturzsicher. Bricht der Prozess ab (Absturz, Beenden im Task-Manager, Stromausfall), läuft das kontrollierte Programmende nicht. Schüsse werden einzeln in die Datenbank geschrieben, was dort steht, bleibt erhalten, und offene Einheiten schließt LaserGun beim nächsten Start als abgebrochen (nur mit der Schusszahl, ohne weitere Kennzahlen wie die Reaktionszeit-Statistik oder die mittlere Treffpunktlage). Nach einem Speicherfehler noch nicht in `data/unsaved.json` gesicherte Schüsse der letzten Sekunden gehen bei einem Absturz verloren. Kann auch die Wiederherstellungsdatei nicht geschrieben werden (zum Beispiel Datenträger voll), bleiben die Ergebnisse nur im Programm und gehen beim Beenden verloren; die Meldung weist darauf hin. Gesichert werden nur SQLite-Schreibfehler, keine anderen Dateisystemfehler. In normalem Betrieb gibt es `unsaved.json` nicht.

## Empfindlichkeit einstellen

Ohne laufende Session werden Schüsse als **Testtreffer** angezeigt.
- Balken: grün = aktuelles Rauschen, rote Markierung = Schwelle. Schwelle deutlich über Rauschen setzen.
- „letzter Peak" zeigt die Stärke des letzten erkannten Laserpunkts.
- Keine Erkennung → Schwelle runter. Fehlauslösungen → Schwelle hoch / Min. Punktgröße hoch.
- Sperrzeit verhindert Doppelzählung eines Impulses.

### Erkennungsart: `robust`, `classic` und `experimental`

Die Treffererkennung sucht neu auftauchendes Rot im Kamerabild. Es gibt drei Arten. Im Programmfenster wählst du sie in der Karte *Empfindlichkeit* (wirkt sofort); in der Browser-Oberfläche und für Skripte gilt der Schlüssel `"detector"` in `data/settings.json` bzw. `POST /api/settings`:
- **`robust`** (Standard): Nur punktförmige Bereiche zählen als Treffer (Größe höchstens 0,3 % der Bildfläche, kompakte Form, ruhige Umgebung). Bewegte Gegenstände und plötzliche Licht- oder Farbwechsel (zum Beispiel Licht an) lösen keinen Treffer aus, ein Sprung der mittleren Bildhelligkeit unterdrückt Treffer in diesem Bild. Ein im Kamerabild nahezu weiß erscheinender (gesättigter) Laserpunkt wird zusätzlich über den lokalen Helligkeitsanstieg erkannt.
- **`classic`**: die Erkennung aus 2.1.0 (größter roter Bereich, keine Größen- und Formprüfung). Als Rückfall, wenn `robust` bei dir etwas übersieht.

Grenzen von `robust`: eine kleine, gesättigte Spiegelung (zum Beispiel Bildglas) ist von einem weißen Laserpunkt nicht zu unterscheiden; auf einer bereits weißen, gesättigten Fläche gibt es keinen Helligkeitsanstieg; erscheint ein Gegenstand im Bild, kann in diesem Bild kein Treffer gemeldet werden. Verwirft die Erkennung einen Kandidaten, steht der Grund im Protokoll (`data/lasergun.log`, Seite *Diagnose*).

#### `experimental` – Tageslicht-Erkennung (neu in 2.5.0, Versuchsstand)

Für helle bis weiße Scheiben bei normaler Raumbeleuchtung, nur mit der gewöhnlichen Webcam (keine Filter, keine Spezialkamera). Sie ist **nicht** voreingestellt und muss ausdrücklich gewählt werden; `robust` bleibt Standard, `classic` und `robust` sind gegenüber 2.4.0 unverändert (per Test belegt: identische Treffer auf denselben Bildfolgen). Das Verfahren:
- **Hintergrundmodell pro Pixel:** gleitender Mittelwert mit eigenem Rauschwert je Pixel; an Stellen mit Kandidaten lernt er langsamer. Ein Treffer wird sofort in den Hintergrund aufgenommen, damit er nicht erneut auslöst.
- **Dynamische Schwelle** je Bild aus Einstellung und Rauschen; Belichtungsausgleich über das Verhältnis der Bildhelligkeit zum Hintergrund, damit sich langsam regelnde Autobelichtung nicht als Treffer zeigt.
- **Drei Kandidatenwege:** Helligkeitsanstieg, Rötung (nicht an dunkleren Stellen) und „neu gesättigt“ (Pixel, die vorher nicht weiß waren). Gesättigte weiße Punkte mit Hof oder mit Loch im Kern werden als Gruppe erfasst.
- **Clusterprüfung:** Größe, Rundheit/Streckung, Dichte, Zusammenhang und ruhige Umgebung.
- **Unterdrückung** großflächiger Änderungen (Bewegung, Licht an) und von Kandidaten am Rand großer Änderungen.
- **Überbelichtungsdiagnose:** Ist ein größerer Teil (ab 20 %) des Zielbereichs (ohne Zielbereich: des ganzen Bildes) nahezu weiß (alle Farbkanäle ≥ 245), meldet die Kamera-Statusanzeige, dass dort ein weißer Laserpunkt nicht mehr sichtbar ist, und empfiehlt, die Belichtung zu senken oder die Scheibe weniger hell auszuleuchten. Nur für diese Erkennungsart.

**Grenzen von `experimental`:** Auf einer vollständig weißen (255) Fläche ist ein Laserpunkt im Bild nicht vorhanden und damit nicht erkennbar; das ist eine Grenze der Kamera, nicht des Verfahrens. Eine kleine helle Spiegelung, die ohne Lichtwechsel plötzlich auftaucht, ist von einem Laserpunkt nicht zu unterscheiden (ein Treffer beim Auftauchen, danach nicht mehr). Erscheint ein großer Gegenstand, werden Kandidaten an seinem Rand verworfen. Die Auswertung kostet mehr Rechenzeit als `robust` (siehe unten). Es ist ein Versuchsstand: belegt sind synthetische Szenen (siehe „Erkennung vergleichen“) und zwei reale Webcam-Aufnahmen aus dem Praxistest – `schuss-weiss-05` 10 von 10 Treffern und `schuss-hell-01` nach einer Korrektur 4 statt 115 Fehlauslöser in 30 s. Eine allgemeine Überlegenheit gegenüber `robust` ist damit nicht belegt; `robust` bleibt der Standard.

#### Erkennung vergleichen: Aufnahme und Wiedergabe (`framelab.py`)

Ein kleines Diagnosewerkzeug zeichnet unveränderte Kamerabilder auf (verlustfreie PNG-Dateien, monotone Zeitstempel, tatsächliche Kameraeinstellungen in `meta.json`) und spielt sie mit allen drei Erkennungsarten wieder ab. LaserGun vorher beenden (die Kamera kann nur ein Programm nutzen):

```
python framelab.py record --seconds 20 --out C:	ools\LaserGun_recordings\wand-hell --note "weiße Scheibe, Deckenlicht" --shots 5
python framelab.py replay C:	ools\LaserGun_recordings\wand-hell
python framelab.py compare C:	ools\LaserGun_recordings\wand-hell C:	ools\LaserGun_recordings\wand-dunkel --modes robust experimental
```

Optional liegt in der Aufnahme eine `truth.json` mit den bekannten Laserpulsen (`{"shots": [{"frame": 120, "x": 0.5, "y": 0.4}], "tolerance_frames": 2}`); dann zeigt die Tabelle Erkennungsquote, verpasste Treffer, Fehlauslösungen je Minute, Positionsabweichung, Verarbeitungszeit je Bild und den Anteil weißer Pixel. Ohne `truth.json` nur die Anzahl Treffer. Grenze: Ein aufgezeichnetes Bild enthält nur, was der Sensor erfasst hat; ein ganz verpasster Puls lässt sich nicht rekonstruieren. Aufnahmen sind groß und gehören nicht ins Git. Die Tests enthalten **synthetische** Szenen (`tests/scenes.py`); sie prüfen, dass die Erkennungsarten in einem vereinfachten Modell das Richtige tun, und ersetzen keine echten Aufnahmen.

Rechenzeit (synthetische Bilder, Entwicklungsrechner, Richtwerte): `experimental` etwa 7–10 ms je Bild bei 640×480 bis 1920×1080 (Verkleinerung ab 640 Breite), `robust` 0,4 bis 6,5 ms. Bei 30 fps stehen 33 ms zur Verfügung.

## Zugriff von anderen Rechnern

Tab **Einstellungen › Netzwerk** im Programmfenster (in der Browser-Oberfläche: Panel Netzwerk, nur am Trainingsrechner):
1. „Im Netzwerk freigeben“ anhaken – im Programmfenster gilt das sofort (Browser-Oberfläche: Knopf **App neu starten**).
2. Die angezeigte Adresse (z. B. `http://192.168.1.20:5001`) auf dem anderen Gerät im Browser öffnen. macOS/Windows fragen beim ersten Mal nach der Firewall-Freigabe für Python → erlauben.
3. Ohne Passwort: **Zuschauer** – Bild, Treffer, laufende Serien (Freies Training, Distanzsimulation, Fangschuss), Verlauf; keine Bedienung. Das Reaktionstraining gibt es im Browser nicht.
   Mit Passwort („Setzen“): nach **Anmelden** volle Bedienung (Netzwerk-Einstellungen bleiben dem Trainingsrechner vorbehalten).

Unverschlüsseltes HTTP – nur im eigenen Netz nutzen. Freigabe aus = andere Geräte werden abgewiesen (sofort).

Zum Schutz vor fremden Webseiten und DNS-Rebinding akzeptiert die Weboberfläche nur Anfragen an `localhost`, IP-Adressen und den Rechnernamen (auch `<name>.local`). Weitere DNS-Namen (z. B. `trainingspc.fritz.box`) in der Umgebungsvariablen `LASERGUN_ALLOWED_HOSTS` eintragen (kommagetrennt). Schreibende Browser-Anfragen müssen vom selben Ursprung stammen und `application/json` verwenden.

## Tests

Regressionstests (Python-Standardbibliothek `unittest`, keine Kamera und keine Netzfreigabe nötig):

```
python -m unittest discover -s tests -t . -v
```

Voraussetzung ist eine Python-Umgebung mit den Paketen aus `requirements.txt`. Die Tests laufen gegen eine temporäre Kopie der Quellen und berühren nie `data/`. Die Qt-Tests nutzen `QT_QPA_PLATFORM=offscreen` und werden ohne PySide6 übersprungen.

## Lizenz

Copyright © 2026 Christian Holz.
LaserGun ist freie Software: Weitergabe und Änderung nach den Bedingungen der **GNU General Public License Version 3 oder (nach Wahl) jeder späteren Version** (`LICENSE`).
Die Software wird **ohne jede Gewährleistung** bereitgestellt. Lizenzen der verwendeten Bibliotheken: `THIRD-PARTY-NOTICES.md`.

## Daten

`data/lasergun.db` (SQLite: Sessions, Treffer und die Serien von Distanzsimulation, Fangschuss und Reaktion), `data/snapshots/` (Kamerabild je Session), `data/settings.json`, `data/lasergun.log` (Protokoll); `data/unsaved.json` gibt es nur nach einem Speicherfehler, der beim Beenden noch bestand (siehe „Programmende, Abbruch und Speicherfehler“).
Backup = `data/` kopieren. Neue Tabellen legt LaserGun beim Start selbst an; vorhandene Trainingsdaten bleiben erhalten.
Wie die Daten beim Beenden, bei einem Abbruch und bei Speicherfehlern behandelt werden, steht im Abschnitt „Programmende, Abbruch und Speicherfehler“. Ist die Datenbankdatei unlesbar, legt LaserGun sie als `lasergun.db.corrupt-<Zeit>` beiseite (nicht gelöscht) und beginnt mit einer neuen.

## Fehler

| Problem | Lösung |
|---|---|
| Kamera lässt sich nicht öffnen | Kamerarecht für Terminal, anderen Index probieren, andere Apps (FaceTime/Zoom) schließen |
| Kamera startet nicht sauber / Bild hängt | App versucht es automatisch erneut. Sonst „Kamera neu verbinden“ (Kamera-Panel). Andere Apps mit Kamerazugriff schließen, USB direkt statt über Hub. iPhone-Kontinuitätskamera kann die Indizes verschieben |
| Port belegt | `PORT=5055 python3 run.py` |
| Meldung „Speichern fehlgeschlagen (N offen)“ in der Statusleiste | Freien Platz und Schreibrechte für den Ordner `data/` prüfen, `data/lasergun.log` ansehen, dann **Erneut speichern** drücken. Was fehlt, wird beim Programmende notfalls in `data/unsaved.json` gesichert (siehe „Programmende, Abbruch und Speicherfehler“) |
| Meldung „Der Anwendungsdienst antwortet nicht“ / „Unvollständige Antwort“ | Die Oberfläche zeigt den letzten gültigen Stand und erholt sich selbst, sobald der Dienst wieder antwortet; hält es an, LaserGun neu starten und `data/lasergun.log` prüfen |
| Pakete kaputt | Installer erneut ausführen (legt `.venv` bei Bedarf neu an) |
| Zugriff vom iPad/Handy | Panel Netzwerk → freigeben → neu starten (siehe oben) |
| Reaktionstraining startet nicht / kein Startton | „Ton testen“ im Reaktions-Panel; Audioausgabe und Lautstärke prüfen; `sounddevice` bzw. unter Linux `libportaudio2` installieren (Installer erneut ausführen) oder ein Abspielprogramm bereitstellen. Ohne Startton wird nichts gemessen |
| Treffer ohne Laser (Licht an, Spiegelung, Bewegung) | `robust` ist Standard und unterdrückt Licht- und Bewegungswechsel; Spiegelungen (Glas) aus dem Bild nehmen oder abkleben, Schwelle erhöhen. Erkennungsart siehe „Empfindlichkeit einstellen“ |
