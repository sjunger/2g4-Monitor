# Störsucher 2,4/5 GHz

Software zur Suche nach einem **zeitweise auftretenden Störer im 2,4‑GHz‑ISM‑Band und im
5‑GHz‑Band** (Beeinträchtigung von WLAN und Bluetooth) mit einem **HackRF One** als
Empfänger. Die Bänder sind umschaltbar. Als günstige Alternative lässt sich ein
**ESP32‑C5** mit der ESP‑SDR‑Firmware als Empfänger nutzen (siehe
[ESP32‑C5 als Empfänger](#esp32c5-als-empfänger)).

> **Version 1.7.0** – Stufe 1 (Live‑Ansicht) und Stufe 2 (Dauerüberwachung, Ereignisse,
> Verlauf) sind abgeschlossen und auf macOS mit HackRF One getestet. Der Betrieb als
> Dienst auf dem Raspberry Pi ist vorbereitet, die Abnahme auf echter Hardware steht
> noch aus ([Checkliste](docs/abnahme-raspberry-pi.md)).

**Nur Empfang.** Die Software enthält keinerlei Sendefunktion. Die Antennenspeisung
(Bias‑Tee) ist immer ausgeschaltet. Pegel sind **relative Werte in dB**, keine
kalibrierten dBm.

![Störsucher: Live-Ansicht im 13-cm-Band mit HackRF One – Spektrum, Bandplan-Raster und Wasserfall](docs/bildschirm.png)

**Handbuch:** [docs/Handbuch.pdf](docs/Handbuch.pdf) – Installation, Bedienung, ESP32‑C5,
Fehlerbehebung (13 Seiten).

## Funktionsumfang

**Live‑Ansicht (Stufe 1)**
- Spektrum mit aktueller Kurve, gleitendem Mittelwert und Max‑Hold, Wasserfall der
  letzten Minuten
- Bandumschalter **2,4 GHz / 5 GHz / 13 cm / 6 cm** (eigene Bereiche ebenfalls möglich)
- einblendbare Kanalraster – 2,4 GHz: WLAN 1–13, Bluetooth (BLE‑Advertising
  hervorgehoben), Zigbee 11–26, QO‑100‑Uplink; 5 GHz: WLAN 36–177 mit DFS/SRD‑Hinweisen,
  EU‑Bereiche, Funkvideo 5,8 GHz (Bänder A/B/E/F/R); **nicht in der EU zugeteilte
  Bereiche sind gekennzeichnet**
- **Amateurfunk:** Ansichten für das 13‑cm‑Band (2320–2450 MHz) und das 6‑cm‑Band
  (5650–5850 MHz) mit Bandplan‑Raster nach DARC (Stand 06/2015 bzw. 11/2023):
  Schmalband mit Aktivitätszentren (2320,200 / 5760,200 MHz), Baken, Relais, ATV,
  Digital/HAMNET, Satelliten, 10‑MHz‑Breitbandkanäle (6 cm). Beide Bänder sind in
  Deutschland sekundär zugewiesen; eine Kennzeichnung „nicht EU“ gibt es dort nicht
- Marker, Cursor mit Kanalzuordnung, Zoom (Maus, Mausrad, zwei Finger), Standbild

**Nicht zugelassene Geräte aufspüren**
- Bereiche außerhalb der EU‑Zuteilung werden gekennzeichnet: 2483,5–2500 MHz (oberhalb
  des ISM‑Bands, z. B. WLAN‑Kanal 14 „nur Japan“) und 5875–5925 MHz (erweitert, z. B.
  US‑UNII‑4)
- Ereignisse dort werden automatisch als **„nicht EU“** markiert, mit sofortigem Hinweis,
  eigenem Filter und Spalte im CSV‑Export
- analoges **Funkvideo** (Funkkameras, Babyphones, AV‑Sender) auf 2,4 und 5,8 GHz wird
  als Vermutung erkannt – schon während das Ereignis läuft
- **Dauerbelegungen:** Sender, die ständig aktiv sind (z. B. eine immer eingeschaltete
  Funkkamera) und deshalb in der Grundlinie stecken, werden trotzdem gefunden –
  ebenfalls mit „nicht EU“ und „Funkvideo?“

**Dauerüberwachung (Stufe 2)**
- Grundlinie je Frequenz mit Lernphase, wird gespeichert und nach Neustart weiterverwendet
- Ereignisse: X dB über Grundlinie für mindestens T Sekunden, mit Hysterese,
  Lückentoleranz, Frequenzbereich, Spitzenpegel, Tastverhältnis und Spektrum‑Schnappschuss
- Ausschlussbereiche für bekannte Signale (eigenes WLAN)
- SQLite‑Datenbank mit Aufbewahrungsdauer, verdichtete Spektrumhistorie je Minute
- Ereignisliste mit Filter, CSV‑Export und Löschen, Verlauf als Heatmap (Stunde/Tag/Woche),
  Tageszeit‑Histogramm (auch nach Wochentag)

**Betrieb**
- Weboberfläche für Desktop und Smartphone, hell/dunkel, ohne externe Ressourcen
- Zugriff im Heimnetz mit Passwort und API‑Token
- systemd‑Dienst mit automatischem Neustart und Watchdog (Raspberry Pi)
- Simulator und Abspielen von Aufzeichnungen, damit Entwicklung und Tests ohne Hardware
  möglich sind
- erweiterbar: Datenquellen, Detektoren, Klassifizierer und Kanalraster als Plugins
  ([Architektur](docs/architektur.md))

## Voraussetzungen

- Python **3.11 oder neuer**
- HackRF One mit Antenne für 2,4 GHz
- HackRF‑Programme (`hackrf_sweep`, `hackrf_info`)

### macOS

```bash
brew install hackrf python@3.12
```

```bash
hackrf_info
```

### Raspberry Pi (Raspberry Pi OS 64‑bit, Bookworm)

```bash
sudo apt update
```

```bash
sudo apt install -y hackrf python3 python3-venv git
```

```bash
hackrf_info
```

Meldet `hackrf_info` einen Zugriffsfehler, fehlen die udev‑Regeln. Das Paket `hackrf`
bringt sie mit. Danach den HackRF ab‑ und wieder anstecken. Bei Bedarf den Benutzer
der Gruppe `plugdev` hinzufügen:

```bash
sudo usermod -aG plugdev $USER
```

### Windows

1. Python 3.11+ von python.org installieren (Option „Add to PATH“ aktivieren).
2. HackRF‑Programme für Windows herunterladen (Release‑Archiv des Projekts
   *greatscottgadgets/hackrf* auf GitHub) und z. B. nach `C:\hackrf` entpacken.
3. USB‑Treiber installieren: mit **Zadig** für das Gerät „HackRF One“ den Treiber
   **WinUSB** einrichten.
4. Prüfen:

```powershell
C:\hackrf\bin\hackrf_info.exe
```

In der Konfiguration dann `hackrf_sweep_path = "C:/hackrf/bin/hackrf_sweep.exe"` eintragen.

## Installation der Software

```bash
git clone <repository-url> stoersucher
```

```bash
cd stoersucher
```

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e ".[dev]"
```

Unter Windows heißt der Pfad `.venv\Scripts\pip` bzw. `.venv\Scripts\python`.

## Inbetriebnahme

HackRF anstecken und starten:

```bash
.venv/bin/python -m stoersucher
```

Dann im Browser öffnen: <http://localhost:8240/>. Die Software arbeitet standardmäßig mit
dem **HackRF**. Fehlt das Gerät, zeigt die Oberfläche das an und verbindet automatisch,
sobald es angesteckt wird. Beenden mit dem roten Ein/Aus‑Symbol ⏻ oben rechts in der
Oberfläche (oder Strg+C im Terminal).

### Start per Doppelklick (macOS)

Einmalig ein Programmsymbol „Störsucher“ auf dem Schreibtisch anlegen:

```bash
.venv/bin/python tools/macos_app.py
```

Ein Doppelklick startet dann den Störsucher mit dem HackRF im Hintergrund und öffnet die
Oberfläche im Browser. Läuft er schon, öffnet sich nur die Oberfläche. Das Symbol lässt
sich auch ins Dock ziehen oder mit `--ziel /Applications` in den Programme‑Ordner legen.
Es verwendet `stoersucher.toml` im Projektverzeichnis (wird beim ersten Mal für den
HackRF angelegt). Der Server läuft in einer unsichtbaren Hilfs‑App („Störsucher‑Dienst“,
ohne Dock‑Symbol) und endet mit „Programm beenden“ (⏻). Dauerhaft eingerichtet wird dabei
nichts (kein Anmeldeobjekt, kein Hintergrunddienst).

**Nach einem macOS‑Update (ab macOS 27) startet das Symbol nicht mehr?** Ältere Symbole
(vor Version 1.4.1) starten den Server als Hintergrundprozess, den macOS 27 zusammen mit
dem Startskript sofort wieder beendet. Abhilfe: das Symbol einmal neu anlegen –
`.venv/bin/python tools/macos_app.py`. Daten liegen in `data/`, Protokolle in `logs/`. Wird das Projekt
verschoben, das Symbol mit demselben Befehl neu anlegen.

### Weitere Betriebsarten

Eine Aufzeichnung abspielen:

```bash
.venv/bin/python -m stoersucher --file tests/data/hackrf_sweep_2400_2500_250k.txt --speed 1
```

Eigene Aufzeichnung erstellen (nur Empfang, Antennenspeisung aus):

```bash
hackrf_sweep -f 2400:2500 -w 250000 -l 16 -g 20 -a 0 -p 0 -r aufnahme.txt
```

Nur Konsolenausgabe ohne Webserver:

```bash
.venv/bin/python -m stoersucher --dump
```

Ohne Hardware zum Ausprobieren der Oberfläche (simulierte Signale, **keine echte Messung**):

```bash
.venv/bin/python -m stoersucher --source simulator --interferer microwave
```

Die Quelle lässt sich auch in der Oberfläche unter *Einstellungen → Datenquelle*
umschalten. Werden Optionen wie `--source` angegeben, speichert die Oberfläche Änderungen
nur bis zum Neustart. Weitere Optionen: `python -m stoersucher --help`.

## ESP32‑C5 als Empfänger

Statt des HackRF kann ein **ESP32‑C5**‑Board als Empfänger dienen, wahlweise in
*Einstellungen → Datenquelle → ESP32‑C5*. Es läuft entweder der HackRF oder der ESP32,
nicht beide gleichzeitig.

**Firmware:** Einmalig die ESP‑SDR‑Firmware von ESPARGOS aufspielen, mit dem
[Browser‑Installer von ESP‑WebSDR](https://espargos.net/espsdr/app/flash.html) (Chrome oder
Edge). Der Störsucher selbst flasht nichts und enthält keine Firmware.

- Firmware‑Quelltext: [ESPARGOS/esp-sdr](https://github.com/ESPARGOS/esp-sdr) (GPL‑3.0)
- Browser‑Viewer und Installer: [ESPARGOS/esp-web-sdr](https://github.com/ESPARGOS/esp-web-sdr)

**Anschluss:** USB‑Datenkabel. Der Port wird automatisch gesucht (Espressif‑USB sowie
CH34x‑, CP210x‑ und FTDI‑Wandler); bei mehreren Geräten `esp32.port` setzen, z. B.
`/dev/cu.usbmodem…`. Der Browser‑Viewer von ESP‑WebSDR darf nicht gleichzeitig verbunden
sein. Sonst meldet die Software „Port … ist belegt“.

**Nur Empfang – mit Einschränkung:** Der Störsucher schickt dem ESP32 ausschließlich
Abfrage‑ und Abstimmbefehle (`INFO`, `CAPS`, `LIMITS?`, `SPECINFO?`, `FREQ`, `GAIN`,
`BANDWIDTH`, `SPEC`, `RELEASE` …). Alle anderen Befehle (z. B. `GPIO`, Baudrate, Rohdaten)
werden vor dem Senden abgewiesen. **Laut Firmware‑Dokumentation kann die interne
Funkkalibrierung des Chips beim Start und im Hintergrund kurz senden** – der ESP32‑C5 ist
also nicht vollständig funkstill. Darauf hat diese Software keinen Einfluss.

**Was anders ist als beim HackRF:**

- Ein Ausschnitt ist höchstens so breit wie die Abtastrate. Standard sind 80 MS/s mit
  automatisch passender analoger Bandbreite (48 MHz); nutzbar sind davon ca. 43 MHz. Für ein
  Band wird nacheinander abgestimmt: 2,4 GHz in 3, 13 cm in 4 Schritten (ca. 0,1 s je
  Durchlauf), 5 GHz in 22 Schritten (ca. 1,3 s).
- **Faltung:** Ist die analoge Bandbreite breiter als die Abtastrate erlaubt, falten sich
  starke Nachbarsignale um die Abtastrate in den Ausschnitt und erscheinen als
  Scheinsignale (gemessen bei 40 MS/s und breitester Einstellung: Bluetooth 2402 MHz
  erschien mit +26 dB bei 2362 MHz). Deshalb ist `esp32.bandwidth_mhz = 0` jetzt
  „automatisch“. Der Spiegelabstand des Chips liegt bei etwa 27–29 dB; sehr starke Signale
  können daher schwach gespiegelt um die Abstimmfrequenz erscheinen.
- Der C5 nimmt Momentaufnahmen mit Lücken auf. Sehr kurze Pulse werden eher verpasst; der
  Detektor „Spitzenwert“ (`esp32.detector = "max"`) hilft dabei.
- Empfang laut Hersteller getestet 2200–2650 MHz und 5180–5800 MHz. Darüber, also auch im
  nicht‑EU‑Bereich 5850–5925 MHz, ist der Empfang ungewiss.
- Um jede Abstimmfrequenz liegt ein Rest von Gleichanteil und Trägerdurchschlag des Chips
  (Mitte +14 dB, bei ±1 MHz noch +0,8 dB). Er wird auf ±1,5 MHz ausgeblendet und aus den
  Nachbarn ergänzt. Die Abstimmfrequenzen wechseln je Durchlauf um 0, +3 und −3 MHz, damit
  sich die ausgeblendeten Stellen nicht überschneiden: Jede Frequenz ist in mindestens zwei
  von drei Durchläufen gemessen, auch ein Träger genau auf einer Abstimmfrequenz.
- Die Verstärkung ist fest (Stufe der Chip‑Tabelle, kein dB; −1 = Mitte des Bereichs),
  damit die Pegel über Tage vergleichbar bleiben. Die automatische Regelung bleibt aus.
- Pegel sind relativ (dBFS des Chips) und nicht mit dem HackRF vergleichbar. Jedes Gerät
  hat deshalb eine eigene Grundlinie (`baseline_esp32_….npz`).

## Bedienung

Die Oberfläche hat vier Reiter: **Live**, **Ereignisse**, **Verlauf** und
**Einstellungen**. Oben zeigt der Statusbereich jederzeit Quelle, Sweeps/s,
Verstärkung, Überwachung und Lernphase.

**Live:**

- *Band:* „2,4 GHz“ (2400–2500 MHz, ~80 Sweeps/s) oder „5 GHz“ (5150–5925 MHz,
  1 MHz Auflösung, ~10 Sweeps/s). Jedes Band hat seine eigene Grundlinie; beim
  Zurückschalten muss nichts neu gelernt werden. Für 5 GHz ist eine dafür taugliche
  Antenne nötig (Dualband 2,4/5 GHz).
- *Kurven:* Aktuell (grau), Mittel (gleitender Mittelwert), Max-Hold (orange, mit
  „↺ Max“ zurücksetzen).
- *Raster:* Es werden nur die Raster des aktuellen Bands angeboten. 2,4 GHz:
  WLAN 1–13, Bluetooth (BLE‑Advertising 37/38/39 hervorgehoben), Zigbee 11–26, QO‑100.
  5 GHz: WLAN 36–177, „Bereiche“ (EU‑WLAN 5150–5350 und 5470–5725 MHz, SRD 5725–5875 MHz)
  und Funkvideo 5,8 GHz (je Band eine Zeile). **Nicht in der EU zugeteilt** sind
  5875–5925 MHz: Dieser erweiterte Bereich ist im Spektrum orange schraffiert und mit
  „nicht EU“ beschriftet; Kanäle dort (z. B. WLAN 144, 169–177) sind blass mit
  gestricheltem Rahmen. Die Cursoranzeige nennt die Kanäle samt Hinweis (DFS, SRD,
  nicht EU) an der Mausposition.
- *Marker:* Klick bzw. Tippen setzt einen Marker. Seine Werte stehen unter dem Spektrum
  und werden laufend aktualisiert. Erneutes Tippen entfernt ihn.
- *Zoom:* Am Desktop mit Ziehen, Mausrad oder Doppelklick (Gesamtansicht), am Smartphone
  mit zwei Fingern (Wischen verschiebt), alternativ über die Eingabefelder.
- *Pegel:* Anzeigebereich in dB, „Auto“ passt ihn an die aktuellen Werte an.
- *Standbild:* hält die Anzeige an, die Daten laufen im Hintergrund weiter.
- *Wasserfall:* neueste Zeile oben, Zeitraum in den Einstellungen (Standard 5 Minuten).
  Jede Zeile zeigt das Maximum ihres Zeitintervalls, damit kurze Störungen sichtbar
  bleiben.

Auf dem Smartphone sind Zoom und Pegel hinter „Ansicht ▾“ eingeklappt.

*Grundlinie* (grün) und *Schwelle* (grün gestrichelt) lassen sich einblenden. Laufende
Ereignisse sind rot hinterlegt, Ausschlussbereiche grau schraffiert.

**Überwachung:**

1. Nach dem Start lernt die Software die **Grundlinie** (typischer Pegel je Frequenz).
   Die Lernphase dauert standardmäßig 10 Minuten, der Fortschritt steht im Statusbereich.
   Während der Lernphase sollte der gesuchte Störer möglichst *nicht* aktiv sein.
2. Danach entsteht ein **Ereignis**, wenn der Pegel (über 2 s geglättet) die Grundlinie
   um mindestens 10 dB für mindestens 2 s überschreitet. Kurze Aussetzer bis 3 s gehören
   noch zum selben Ereignis.
3. Die Grundlinie passt sich laufend an (Median über die letzten 60 Minuten). Sie wird
   gespeichert und nach einem Neustart weiterverwendet.
4. Während der Überwachung bleibt die Verstärkung fest. Wird sie geändert, beginnt nach
   einer Rückfrage eine neue Lernphase.
5. Bekannte Signale wie das **eigene WLAN** als Ausschlussbereich eintragen
   (*Einstellungen → Überwachung*, „+ WLAN‑Kanal …“, oder in der Ereignisansicht
   „Als Ausschlussbereich übernehmen“).

**Ereignisse:** Alle gespeicherten Ereignisse, filterbar nach Band, Zeitraum, Frequenz,
Mindestdauer und Mindestpegel und sortierbar per Klick auf die Spaltenköpfe (je 200,
„Weitere laden“). **CSV‑Export** übernimmt die aktuellen Filter (Semikolon, Dezimalkomma,
UTF‑8; direkt in Excel/LibreOffice zu öffnen). **Löschen …** entfernt nach einer Rückfrage
endgültig die angezeigten Ereignisse – ohne Filter alle, mit Filter nur die passenden
(z. B. nur 5 GHz oder nur einen Zeitraum). Noch laufende Ereignisse bleiben; Verlauf,
Dauerbelegungen und Grundlinien sind nicht betroffen. Laufende Ereignisse sind mit ● markiert,
die Zahl laufender Ereignisse steht am Reiter. Ein Klick zeigt die Details mit Spektrum‑Schnappschuss zum
Spitzenzeitpunkt. „Im Live‑Spektrum zeigen“ zoomt auf den Bereich und setzt einen
Marker. Das Tastverhältnis (Anteil der Sweeps mit Überschreitung) hilft bei der
Einordnung: Dauerträger ≈ 100 %, Mikrowelle ≈ 50–90 %, WLAN‑Verkehr meist < 40 %.

**Kennzeichnungen in der Ereignisliste:**

- **nicht EU** (orange): Das Ereignis liegt überwiegend außerhalb der EU‑Zuteilung
  (Mitte in der Zone oder mindestens die Hälfte der Bandbreite). Ausläufer, z. B. von
  WLAN‑Kanal 13 oder einer Mikrowelle über 2483,5 MHz hinaus, zählen nicht. Filter
  „nur nicht EU“ zeigt nur diese Ereignisse, auch rückwirkend für bereits gespeicherte.
- **Funkvideo?** (violett): Vermutung des Klassifizierers „funkvideo“. Das Ereignis liegt
  höchstens 4 MHz neben einem Funkvideo‑Kanal (2,4 GHz: 2414/2432/2450/2468 MHz;
  5,8 GHz: Bänder A/B/E/F/R), ist 3–26 MHz breit und sendet dauerhaft (Tastverhältnis
  ≥ 70 %). WLAN auf denselben Frequenzen sendet in Bursts und wird so nicht verwechselt.
  Die Details nennen Kanal, Tastgrad und Sicherheit der Vermutung.

**Dauerbelegungen:** Ein Sender, der ständig aktiv ist und schon während der Lernphase
lief (z. B. eine immer eingeschaltete Funkkamera), wird Teil der Grundlinie und erzeugt
deshalb kein Ereignis. Solche Sender sucht die Software in der Grundlinie selbst: Alle
10 s wird die Grundlinie mit ihrem lokalen Rauschboden verglichen. Bereiche, die mehr als
6 dB (einstellbar) darüber liegen, erscheinen im Reiter *Ereignisse* im Kasten
**„Dauerbelegungen“**: Mitte, Breite, Erhebung über dem Boden, Kanäle, seit wann und ob
noch aktiv, dazu „nicht EU“ und „Funkvideo?“. Ein Klick zeigt den Bereich im
Live‑Spektrum, wo Dauerbelegungen violett hinterlegt sind (Schalter „Dauerbelegung“).
Eine neue Dauerbelegung meldet die Oberfläche sofort. Bekannte bleiben über Neustarts
erhalten und werden nicht erneut gemeldet. Ungestörte Bereiche liegen typisch unter 5 dB,
Dauersender 25–40 dB über dem Boden. Normaler WLAN‑Verkehr hebt die Grundlinie nicht an,
eine eigene, dauerhaft stark genutzte WLAN‑Verbindung kann aber als Dauerbelegung
erscheinen – dafür gibt es die Ausschlussbereiche.

**Grenzen:** Die Pegel sind relativ. Die Software zeigt, *wo* gesendet wird, nicht ob ein
Gerät zu *stark* sendet. Wer einen Störer vermutet, kann ihn bei der Bundesnetzagentur
(Funkstörungsannahme) melden.

**Verlauf:**

- *Band* 2,4 oder 5 GHz wählbar (Standard: das gerade gemessene).
- *Heatmap* aus Frequenz (waagerecht) und Zeit (senkrecht, neueste oben) für eine Stunde
  (Zeile = 1 min), einen Tag (2 min) oder eine Woche (15 min). Mit ◀ ▶ blättern,
  „Jetzt“ springt zurück. Wählbar sind das Maximum je Zeile (zeigt auch kurze Störungen)
  oder der Mittelwert (zeigt Dauerbelegung).
- *Ereignisse* sind als weiße Rahmen mit Nummer eingezeichnet. Ein Klick öffnet die Details.
- *Tageszeit‑Histogramm:* Ereignisse je Stunde (0–23 Uhr Ortszeit) über 7–90 Tage,
  wahlweise als Raster Wochentag × Stunde. Regelmäßige Muster (mittags, abends,
  werktags) helfen, den Verursacher zu finden. Die Filter der Ereignisliste
  (Frequenz, Dauer, Pegel) werden berücksichtigt.

**Cookie:** Nach Einwilligung speichert die Oberfläche Reiter, Kurven, Raster, Zoom,
Pegelbereich und Farbschema für 7 Tage. Ohne Einwilligung wird nichts gespeichert.

## Konfiguration

Alle Schlüssel mit Bedeutung: **[docs/konfiguration.md](docs/konfiguration.md)**.

Beim ersten Start wird `stoersucher.toml` im aktuellen Verzeichnis mit Standardwerten
angelegt (anderer Pfad: `--config`). Die Bedeutung der Werte ist in `stoersucher/config.py` kommentiert. Eine Vorlage mit allen Werten liegt in
[`stoersucher.example.toml`](stoersucher.example.toml). Fehlende Werte werden beim Laden
ergänzt, unbekannte ignoriert. Beides wird protokolliert.

Wichtige Werte:

| Abschnitt | Schlüssel | Standard | Bedeutung |
|---|---|---|---|
| `source` | `type` | `hackrf` | `hackrf`, `replay` (Aufzeichnung) oder `simulator` (nur zum Testen) |
| `source` | `hackrf_sweep_path` | `hackrf_sweep` | Pfad zum Programm |
| `sweep` | `freq_min_mhz` / `freq_max_mhz` | 2400 / 2500 | Frequenzbereich |
| `sweep` | `bin_width_hz` | 250000 | gewünschte Auflösung (wird von hackrf_sweep gerundet) |
| `sweep` | `lna_gain_db` | 16 | LNA 0–40 dB in 8‑dB‑Schritten |
| `sweep` | `vga_gain_db` | 20 | VGA 0–62 dB in 2‑dB‑Schritten |
| `sweep` | `amp_enable` | false | Vorverstärker (siehe Hinweis) |
| `display` | `averaging_sweeps` | 20 | Mittelung über ca. N Sweeps |
| `display` | `max_fps` | 10 | Bildrate der Live-Anzeige |
| `display` | `waterfall_minutes` | 5 | Zeitraum des Wasserfalls |
| `display` | `calibration_offset_db` | 0 | Kalibrier-Offset (Kennzeichnung „geschätzt kalibriert“) |
| `monitor` | `enabled` | true | Dauerüberwachung ein/aus |
| `monitor` | `learning_minutes` | 10 | Lernphase |
| `monitor` | `window_minutes` / `percentile` | 60 / 50 | Zeitfenster und Perzentil der Grundlinie |
| `monitor` | `threshold_db` / `min_duration_s` | 10 / 2 | Ereignis: X dB über Grundlinie für T Sekunden |
| `monitor` | `hysteresis_db` / `gap_tolerance_s` | 3 / 3 | Hysterese und Lückentoleranz |
| `monitor` | `exclusions` | [] | Ausschlussbereiche, z. B. `[{ f_low_mhz = 2427.0, f_high_mhz = 2447.0, label = "Eigenes WLAN" }]` |
| `storage` | `data_dir` | data | Datenbank (`stoersucher.db`) und Grundlinie (`baseline.npz`) |
| `storage` | `retention_days` | 30 | Aufbewahrung von Ereignissen und Historie |
| `storage` | `history_flush_s` | 300 | Historie gebündelt alle N Sekunden schreiben |
| `storage` | `raw_buffer_minutes` / `raw_buffer_sps` | 0 / 10 | optionaler Rohdaten‑Ringpuffer im Arbeitsspeicher |
| `web` | `host` / `port` | 127.0.0.1 / 8240 | Adresse der Oberfläche (`0.0.0.0` = Heimnetz, Zugangsschutz folgt in 0.5) |

**Hinweis zum Vorverstärker:** Die maximale Eingangsleistung des HackRF beträgt ca.
‑5 dBm. Bei starken Signalen in der Nähe ein Dämpfungsglied verwenden.

**Bin‑Breite:** `hackrf_sweep` rechnet mit 20 MHz / FFT‑Größe. 250 kHz ergeben
tatsächlich 238,095 kHz, also 420 Bins für 100 MHz.

## Datenspeicherung

- **Datenbank:** `data/stoersucher.db` (SQLite, WAL‑Modus). Sie enthält die Ereignisse
  samt Spektrum‑Schnappschuss und eine verdichtete Historie: je Minute Maximum und
  Mittelwert je Frequenz‑Bin, in 0,5‑dB‑Schritten. Das sind etwa 1 kB je Minute, 30 Tage
  belegen rund 40 MB.
- **Aufbewahrung:** Ältere Daten werden beim Start und alle 6 Stunden gelöscht.
- **Schonender Schreibbetrieb:** Die Historie wird gebündelt alle 5 Minuten geschrieben.
  Ereignisse werden bei Beginn und Ende geschrieben, laufende höchstens einmal pro Minute.
  Bei einem Stromausfall gehen höchstens die letzten Minuten der Historie verloren, offene
  Ereignisse werden beim nächsten Start geschlossen.
- **Rohdaten:** Sie werden standardmäßig nicht gespeichert. Optional hält ein Ringpuffer
  die letzten N Minuten im Arbeitsspeicher (*Einstellungen → Speicherung*). „Rohdaten
  herunterladen“ liefert sie im Format von `hackrf_sweep`, so lassen sie sich mit
  `--file` wieder abspielen.
- **Versionen:** Die Datenbank hat eine eigene Schemaversion. Neuere Programmversionen
  übernehmen bestehende Daten automatisch.
- **Sicherung:** Bei laufendem Programm mit `sqlite3 data/stoersucher.db ".backup sicherung.db"`,
  sonst einfach die Datei kopieren.

## Zugriff im Heimnetz und Zugangsschutz

Standardmäßig ist die Oberfläche nur auf dem eigenen Rechner erreichbar
(`http://localhost:8240/`). Für den Zugriff vom Smartphone im Heimnetz:

- in der Oberfläche *Einstellungen → Netzwerk & Zugang → Erreichbar für: Heimnetz*,
  speichern, dann „Programm neu starten“, oder
- beim Start `--host 0.0.0.0` angeben (gilt nur für diesen Lauf), oder
- in `stoersucher.toml` im Abschnitt `[web]` den Wert `host = "0.0.0.0"` setzen.

Beim Start nennt das Programm die Adressen, z. B. `http://192.168.0.189:8240/`.
Unter macOS fragt die Firewall eventuell, ob Python eingehende Verbindungen annehmen darf.

**Zugangsschutz (dringend empfohlen im Netzwerkbetrieb):**

- **Passwort:** *Einstellungen → Netzwerk & Zugang → Passwort setzen*. Danach zeigt die
  Oberfläche eine Anmeldemaske. Die Anmeldung bleibt 30 Tage gültig (technisch notwendiges
  Cookie, HttpOnly). Eine Passwortänderung meldet alle anderen Geräte ab. Ohne
  Oberfläche, z. B. auf dem Pi:

  ```bash
  python -m stoersucher --config stoersucher.toml passwort
  ```

  Danach das Programm bzw. den Dienst neu starten. Entfernen: `… passwort --entfernen`.
- **API‑Token** für Skripte: *Neuen Token erzeugen* (wird nur einmal angezeigt) oder
  `python -m stoersucher --config stoersucher.toml token`. Verwendung:

  ```bash
  curl -H "Authorization: Bearer <token>" http://<adresse>:8240/api/status
  ```

  Für Downloads geht auch `…/api/events.csv?token=<token>`.
- Gespeichert werden nur Hashes (PBKDF2 bzw. SHA‑256), nie das Passwort selbst.
- Nach 5 Fehlversuchen innerhalb von 5 Minuten wird die Anmeldung von dieser Adresse
  für 60 s gesperrt. Ändernde Anfragen von fremden Webseiten werden abgewiesen.
- Die Verbindung ist unverschlüsselt (HTTP). Für das Heimnetz ist das gedacht, für das
  Internet nicht. Den Port nicht im Router freigeben.

## Betrieb als Dienst (Raspberry Pi)

Für die 24/7‑Überwachung läuft das Programm als systemd‑Dienst. Er startet automatisch
beim Booten und bei Fehlern neu. Ein Watchdog erkennt außerdem ein hängendes Programm.
Ein abgezogener HackRF wird vom Programm selbst erkannt und neu verbunden.

### Mit Installationsskript

```bash
git clone <repository-url> stoersucher
```

```bash
cd stoersucher
```

```bash
sudo deploy/install.sh --netzwerk
```

Ohne `--netzwerk` ist die Oberfläche nur lokal auf dem Pi erreichbar. Mit `--dry-run`
zeigt das Skript nur an, was es tun würde. Ein erneuter Aufruf (nach `git pull`)
aktualisiert Programm und Dienst, Konfiguration und Daten bleiben erhalten.

Das Skript aktiviert außerdem `systemd-time-wait-sync`. Der Pi hat keine Echtzeituhr,
deshalb startet der Dienst erst nach dem Zeitabgleich mit dem Internet, damit Zeitstempel
stimmen. Ohne Internetzugang wartet systemd höchstens bis zur Zeitüberschreitung und
startet dann trotzdem. Die Software selbst verträgt Zeitsprünge.

Anschließend ein Passwort setzen und den Dienst neu starten:

```bash
sudo -u stoersucher /opt/stoersucher/.venv/bin/python -m stoersucher --config /etc/stoersucher/stoersucher.toml passwort
```

```bash
sudo systemctl restart stoersucher
```

### Manuell (entspricht dem Skript)

```bash
sudo apt install -y hackrf python3 python3-venv python3-pip rsync
```

```bash
sudo useradd --system --home-dir /var/lib/stoersucher --no-create-home --shell /usr/sbin/nologin stoersucher
```

```bash
sudo usermod -aG plugdev stoersucher
```

```bash
sudo rsync -a --exclude .venv/ --exclude .git/ --exclude data/ --exclude logs/ ./ /opt/stoersucher/
```

```bash
sudo python3 -m venv /opt/stoersucher/.venv
```

```bash
sudo /opt/stoersucher/.venv/bin/pip install /opt/stoersucher
```

```bash
sudo install -d -o stoersucher -g stoersucher -m 750 /var/lib/stoersucher /var/log/stoersucher /etc/stoersucher
```

```bash
sudo /opt/stoersucher/.venv/bin/python -m stoersucher.configtool /etc/stoersucher/stoersucher.toml source.type=hackrf source.hackrf_sweep_path=/usr/bin/hackrf_sweep storage.data_dir=/var/lib/stoersucher logging.dir=/var/log/stoersucher web.host=0.0.0.0
```

```bash
sudo chown stoersucher:stoersucher /etc/stoersucher/stoersucher.toml
```

```bash
sudo install -m 644 /opt/stoersucher/deploy/stoersucher.service /etc/systemd/system/
```

```bash
sudo systemctl daemon-reload
```

```bash
sudo systemctl enable systemd-time-wait-sync
```

```bash
sudo systemctl enable --now stoersucher
```

### Bedienung des Dienstes

| Aufgabe | Befehl |
|---|---|
| Status | `systemctl status stoersucher` |
| Protokoll live | `journalctl -u stoersucher -f` |
| Neu starten | `sudo systemctl restart stoersucher` |
| Anhalten / Starten | `sudo systemctl stop stoersucher` / `sudo systemctl start stoersucher` |
| Autostart aus | `sudo systemctl disable stoersucher` |
| Entfernen | `sudo deploy/uninstall.sh` (mit `--alles` auch Daten und Konfiguration) |

Ablage: Programm `/opt/stoersucher`, Konfiguration `/etc/stoersucher/stoersucher.toml`,
Datenbank und Grundlinie `/var/lib/stoersucher`, Protokolle `/var/log/stoersucher`
(zusätzlich im Journal).

## Leistung und Ressourcen

Gemessen auf einem Mac (Apple Silicon) mit HackRF One:

| Größe | Wert |
|---|---|
| Sweep‑Rate 2,4 GHz (2400–2500 MHz, 420 Bins) | ca. 80 Sweeps/s |
| Sweep‑Rate 5 GHz (5150–5925 MHz, 775 Bins) | ca. 10 Sweeps/s (Umstimmen des HackRF begrenzt) |
| CPU (Programm) | ca. 6 % eines Kerns (Raspberry Pi 4 geschätzt 25–35 %) |
| CPU (`hackrf_sweep`) | ca. 2 % |
| Arbeitsspeicher | ca. 50 MB, stabil im Dauerlauf |
| Datenbank | ca. 1,3 MB (2,4 GHz) bzw. 2,3 MB (5 GHz) je Tag Historie zuzüglich ~1–2 kB je Ereignis |

## Tests

```bash
.venv/bin/pytest
```

## Fehlerbehebung

| Meldung | Ursache / Abhilfe |
|---|---|
| „Kein HackRF gefunden“ | Gerät nicht angesteckt, Kabel defekt. `hackrf_info` prüfen. Die Software verbindet automatisch neu. |
| „Kein Zugriff auf den HackRF“ | Anderes Programm (z. B. SDRangel) nutzt das Gerät, oder es fehlen udev‑Rechte (Linux). |
| „USB‑Fehler“ | Wackelkontakt, USB‑Hub ohne eigene Stromversorgung, zu langes Kabel. |
| „Programm 'hackrf_sweep' nicht gefunden“ | HackRF‑Programme installieren bzw. `hackrf_sweep_path` setzen. |
| Oberfläche zeigt „Server getrennt“ | Programm läuft nicht mehr oder Netzwerk unterbrochen. Die Oberfläche verbindet sich automatisch neu. |
| Port 8240 belegt | Läuft schon eine Instanz? Sonst anderen Port mit `--port` wählen. |
| Sehr viele Ereignisse bei WLAN‑Kanälen | Normaler WLAN‑Verkehr bei hoher Last. Eigenes WLAN ausschließen, ggf. Schwelle erhöhen. |
| Störer wird nicht erkannt | Lief er während der Lernphase? Dann „Grundlinie neu lernen“, wenn er aus ist. Häufige Störer: Perzentil senken (z. B. 30 %). |
| Smartphone erreicht die Oberfläche nicht | `web.host` auf `0.0.0.0` gesetzt und neu gestartet? Gleiches WLAN? Gast‑WLAN trennt Geräte oft. Firewall des Rechners prüfen. |
| Passwort vergessen | Auf dem Rechner bzw. Pi `python -m stoersucher --config … passwort` ausführen (setzt ein neues), dann neu starten. |
| „Zu viele Fehlversuche“ | 60 s warten. |
| Symbol startet nicht, Oberfläche nicht erreichbar | Eine frühere Instanz hängt (z. B. weil `hackrf_sweep` im USB‑Treiber festhing). Ab 1.4.2 erkennt das Symbol das und startet neu (dauert dann rund 10 s); notfalls in der Aktivitätsanzeige „Python“ beenden und HackRF kurz abziehen. |
| Dienst startet nicht | `journalctl -u stoersucher -n 50` zeigt die Ursache, z. B. Fehler in der Konfiguration. |
| „Keine Daten von hackrf_sweep“ | Gerät hängt. Abziehen und wieder anstecken. Die Software startet den Prozess neu. |
| „Port … ist belegt“ (ESP32) | Der ESP‑WebSDR‑Viewer im Browser oder ein serieller Monitor hält den Port. Dort trennen bzw. Tab schließen. |
| „Keine Antwort vom ESP32“ | ESP‑SDR‑Firmware nicht aufgespielt, falscher Port oder Board im Bootloader (einmal RESET drücken). |
| „Firmware zu alt“ (ESP32) | Aktuelle ESP‑SDR‑Firmware mit dem Installer aufspielen. |
| Schmale Spitzenpaare beim ESP32, nur während ein HackRF in der Nähe läuft | Ein HackRF strahlt beim Empfang (`hackrf_sweep`) seinen Oszillator schwach über die Antenne ab; der ESP32 daneben empfängt das (gemessen auf 5 GHz: bis +16 dB, ohne HackRF keine). Beide Geräte nicht gleichzeitig nebeneinander betreiben oder Abstand halten. |

Protokolle liegen in `logs/stoersucher.log` (rotierend).

## Weitere Dokumentation

- [Handbuch (PDF)](docs/Handbuch.pdf) – neu erzeugen mit `.venv/bin/python tools/handbuch.py`
  (vorher `.venv/bin/pip install -e ".[handbuch]"`)
- [Konfiguration – alle Schlüssel](docs/konfiguration.md)
- [Schnittstellen: REST‑API und WebSocket](docs/api.md)
- [Architektur und Erweiterungspunkte](docs/architektur.md)
- [Abnahme auf dem Raspberry Pi (Checkliste)](docs/abnahme-raspberry-pi.md)
- [Änderungsprotokoll](CHANGELOG.md)

## Lizenz

GNU General Public License, Version 3 oder später (`GPL-3.0-or-later`), siehe [LICENSE](LICENSE).
Die Quelle `esp32` setzt das dokumentierte serielle Protokoll der
[ESP‑SDR‑Firmware](https://github.com/ESPARGOS/esp-sdr) (ESPARGOS, GPL‑3.0) eigenständig um.
