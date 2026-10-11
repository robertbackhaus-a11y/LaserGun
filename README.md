# LaserGun 2.0 – Dry-Fire-Lasertrainer (macOS · Windows · Linux)

Webcam (Hama C-400) + rote Laserpatrone → Treffererkennung, Ringwertung, Verlauf.

## Oberfläche

Ab 2.0 startet LaserGun als **eigenes Programmfenster** (Qt/PySide6) – links Kamerabild, rechts die Tabs *Training* und *Einstellungen*, unten *Verlauf öffnen*.
Die Bedienung entspricht der bisherigen Browser-Version. Die Browser-Oberfläche gibt es weiter für andere Geräte im Netz (siehe „Zugriff von anderen Rechnern“) und als Rückfall: `python3 run.py --web`.

## Installation (Version 2.0)

Release-ZIP entpacken, dann:

| System | Aufruf |
|---|---|
| **Windows 10/11** | `install.bat` doppelklicken (SmartScreen: „Weitere Informationen“ › „Trotzdem ausführen“) |
| **macOS** | Terminal: `sh install.sh` – oder `install.command` per Rechtsklick › Öffnen |
| **Linux** | Terminal: `sh install.sh` |

Der Installer
1. **prüft die Plattform** – OS, Architektur, Python ≥ 3.9 (fehlt es: Windows per winget, macOS über Xcode-CLT/Homebrew, Linux über apt/dnf/pacman/zypper), venv, Kamera, Speicherplatz,
2. **prüft die Repositories** – PyPI, OS-Paketquellen (Linux: v4l-utils), GitHub für uvc-util (macOS), piwheels/Systempakete bei ARM-32-bit (Raspberry Pi),
3. **installiert** – Programmdateien, eigene Python-Umgebung (`.venv`), Pakete, Belichtungswerkzeug; vorhandene Trainingsdaten bleiben erhalten,
4. **legt Verknüpfungen an** – Windows: Desktop + Startmenü · macOS: `~/Applications/LaserGun.app` + Desktop · Linux: Anwendungsmenü + Desktop.

Installationsordner: Windows `%LOCALAPPDATA%\LaserGun` · macOS `~/Library/Application Support/LaserGun` · Linux `~/.local/share/lasergun`

Optionen: `--target DIR`, `--import-data DIR` (Daten einer alten Installation übernehmen, z. B. `/Applications/lasergun`), `--yes`, `--no-desktop`, `--system-packages` (Linux).
Deinstallieren: Windows `Deinstallieren.cmd`, macOS/Linux `uninstall.sh` im Installationsordner (fragt, ob die Trainingsdaten bleiben).

Kamerarechte: macOS › Datenschutz › Kamera › Terminal · Windows › Datenschutz › Kamera › Desktop-Apps · Linux › Gruppe `video` (bietet der Installer an).

Entwicklerstart ohne Installation: `python3 run.py` (Desktop) bzw. `python3 run.py --web` (Browser).

## Kamera wählen

Rechts unter „Kamera" den Index wählen (wird gespeichert). Laptops mit eingebauter Kamera: externe Webcam meist **Index 1**.

Darunter lässt sich die **Auflösung** wählen (640×480, 1280×720 Standard, 1920×1080). Die Statusleiste zeigt die tatsächliche Auflösung, das Format (MJPG/YUY2) und die gemessene Bildrate; unter 10 Bildern pro Sekunde weist sie darauf hin, dass Treffer übersehen werden können. Meist hilft ein anderer USB-Port (möglichst USB 3, kein Hub) oder eine kleinere Auflösung.

## Belichtung – der kritische Punkt

Der Laserimpuls ist ~1 ms kurz. Zuverlässig erkannt wird er nur bei **fixer Belichtung ~40 ms** und abgedunkeltem Raum.
In der App: Auto-Belichtung aus, Belichtung 400 (= 40 ms), Gain 40 → „Belichtung anwenden".

| System | Steuerung | Hinweis |
|---|---|---|
| macOS | `uvc-util` (baut der Installer aus GitHub, braucht Xcode-CLT) | „uvc-util Gerät“ = Index aus `uvc-util -d` |
| Linux | `v4l2-ctl` (Paket v4l-utils) | Gerät = `/dev/video<Kamera-Index>` |
| Windows | DirectShow über OpenCV | Belichtung wird auf 2er-Potenzen gerundet (40 ms → 2⁻⁵ s ≈ 31 ms) |

Greift nichts: Raum stärker abdunkeln und Schwelle senken. macOS-Alternative: `brew install --cask cameracontroller`.

## Bedienung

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

## Empfindlichkeit einstellen

Ohne laufende Session werden Schüsse als **Testtreffer** angezeigt.
- Balken: grün = aktuelles Rauschen, rote Markierung = Schwelle. Schwelle deutlich über Rauschen setzen.
- „letzter Peak" zeigt die Stärke des letzten erkannten Laserpunkts.
- Keine Erkennung → Schwelle runter. Fehlauslösungen → Schwelle hoch / Min. Punktgröße hoch.
- Sperrzeit verhindert Doppelzählung eines Impulses.

## Zugriff von anderen Rechnern

Tab **Einstellungen › Netzwerk** im Programmfenster (in der Browser-Oberfläche: Panel Netzwerk, nur am Trainingsrechner):
1. „Im Netzwerk freigeben“ anhaken – im Programmfenster gilt das sofort (Browser-Oberfläche: Knopf **App neu starten**).
2. Die angezeigte Adresse (z. B. `http://192.168.1.20:5001`) auf dem anderen Gerät im Browser öffnen. macOS/Windows fragen beim ersten Mal nach der Firewall-Freigabe für Python → erlauben.
3. Ohne Passwort: **Zuschauer** – Bild, Treffer, laufende Serien, Verlauf; keine Bedienung.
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

`data/lasergun.db` (SQLite), `data/snapshots/` (Kamerabild je Session), `data/settings.json`.
Backup = `data/` kopieren.

## Fehler

| Problem | Lösung |
|---|---|
| Kamera lässt sich nicht öffnen | Kamerarecht für Terminal, anderen Index probieren, andere Apps (FaceTime/Zoom) schließen |
| Kamera startet nicht sauber / Bild hängt | App versucht es automatisch erneut. Sonst „Kamera neu verbinden“ (Kamera-Panel). Andere Apps mit Kamerazugriff schließen, USB direkt statt über Hub. iPhone-Kontinuitätskamera kann die Indizes verschieben |
| Port belegt | `PORT=5055 python3 run.py` |
| Pakete kaputt | Installer erneut ausführen (legt `.venv` bei Bedarf neu an) |
| Zugriff vom iPad/Handy | Panel Netzwerk → freigeben → neu starten (siehe oben) |

## Reaktion (Zufalls-Startsignal)

Programm **Reaktion (Zufalls-Startsignal)** in der Desktop-Oberfläche (nicht in der Browser-Ansicht) – für eine aufgehängte Scheibe, zum Beispiel eine VTAC-Skelettscheibe A1 (594 × 841 mm) auf 3 oder 5 m.
1. Scheibe aufhängen, Distanz wählen.
2. Zonen aufziehen: Klasse **A / C / D** wählen, Eckpunkte im Kamerabild anklicken, „Zone abschließen“ (Enter). Mehrere A-Zonen sind möglich (Kopf, Brust, Becken). Vorrang A vor C vor D; ein Treffer genau auf der Zonenkante zählt als getroffen. „Letzte“ lädt die zuletzt benutzten Zonen.
3. Mit „Ton testen“ die Audioausgabe prüfen, dann **Serie starten** (Leertaste). Je Runde: Pause, zufällige Wartezeit (Standard 2–5 s), Startsignal, Zeit bis zum Lasertreffer.
4. Wertung je Schuss: Reaktionszeit + Strafzeit der Zone (A +0, C +0,5, D +1,5, Fehl und Zeitlimit +2,5 s – einstellbar). Ein Treffer vor dem Signal ist ein **Fehlstart**; die Runde wird wiederholt. Esc bricht ab. Ergebnisse stehen im Verlauf unter „Reaktion“.

**Messgenauigkeit:** Die Zeit ist eine anwendungsseitige Messung, keine kalibrierte. Gemessen wird vom Beginn des Startsignals bis zu dem Zeitpunkt, zu dem die Kamera das Bild mit dem Laserpunkt geliefert hat; beide Zeiten stammen von derselben monotonen Uhr. Nicht enthalten sind die Verzögerung von Kamera und Treiber (Puffer, Belichtung) und die des Lautsprechers (bei Bluetooth deutlich). Abgezogen wird die halbe Belichtungszeit (Sollwert) und ein einstellbarer Zeitausgleich. Die Auflösung ist durch den Bildabstand begrenzt (bei 30 fps ca. 33 ms). Mit `sounddevice` (PortAudio) wird der Ton-Zeitpunkt aus der Ausgabezeit des Audiogeräts abgeleitet, die Unsicherheit ist mit ca. ± 10 ms geschätzt; ohne `sounddevice` startet ein Systemplayer mit geschätzter Latenz (ca. ± 80 ms). Beide Werte sind Schätzungen und nicht gemessen. Für Vergleiche zwischen Serien am selben Aufbau ist die Messung brauchbar, für absolute Zeiten nicht ohne eigene Kalibrierung.

Ist kein Startsignal möglich (kein Abspielprogramm, Audiogerät fehlt), endet das Training mit einer Meldung, ohne eine Zeit zu messen.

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
