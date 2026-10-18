# Störsucher 2,4 GHz

Software zur Suche nach einem **zeitweise auftretenden Störer im 2,4‑GHz‑ISM‑Band**
(Beeinträchtigung von WLAN und Bluetooth) mit einem **HackRF One** als Empfänger.

> **Stand: Version 0.4.0** – Datenquellen (HackRF, Simulator, Aufzeichnung),
> Weboberfläche mit Live-Spektrum und Wasserfall, Grundlinie mit Lernphase,
> Ereigniserkennung, dauerhafte Speicherung (SQLite), Verlauf, Tageszeit-Histogramm
> und CSV-Export. Betrieb auf dem Raspberry Pi folgt in 0.5.0
> (siehe [CHANGELOG](CHANGELOG.md)).

**Nur Empfang.** Die Software enthält keinerlei Sendefunktion. Die Antennenspeisung
(Bias‑Tee) ist immer ausgeschaltet. Pegel sind **relative Werte in dB**, keine
kalibrierten dBm.

## Funktionsumfang (geplant bis 1.0.0)

- Unbeaufsichtigte Überwachung des Bands über Tage, Ereignisse mit Zeitstempel
- Live‑Spektrum, Max‑Hold, Mittelwert, Wasserfall, Kanalraster (WLAN, Bluetooth, Zigbee, QO‑100)
- Grundlinie mit Lernphase, Ereigniserkennung, Verlauf und Tageszeit‑Histogramm
- Weboberfläche für Desktop und Smartphone, Betrieb als Dienst auf dem Raspberry Pi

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

Ohne Hardware mit dem Simulator:

```bash
.venv/bin/python -m stoersucher --source simulator
```

Dann im Browser öffnen: <http://localhost:8240/>

Mit dem HackRF:

```bash
.venv/bin/python -m stoersucher --source hackrf
```

Ohne Kommandozeilenoptionen gilt die Quelle aus `stoersucher.toml`. Sie lässt sich auch in
der Oberfläche unter *Einstellungen → Datenquelle* umschalten. Werden Optionen wie
`--source` angegeben, speichert die Oberfläche Änderungen nur bis zum Neustart.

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
.venv/bin/python -m stoersucher --source hackrf --dump
```

Weitere Optionen: `python -m stoersucher --help`. Beenden mit Strg+C.

## Bedienung

Die Oberfläche hat vier Reiter: **Live**, **Ereignisse**, **Verlauf** und
**Einstellungen**. Oben zeigt der Statusbereich jederzeit Quelle, Sweeps/s,
Verstärkung, Überwachung und Lernphase.

**Live:**

- *Kurven:* Aktuell (grau), Mittel (gleitender Mittelwert), Max-Hold (orange, mit
  „↺ Max“ zurücksetzen).
- *Raster:* WLAN‑Kanäle 1–13, Bluetooth (BLE‑Advertising 37/38/39 hervorgehoben),
  Zigbee 11–26, QO‑100‑Uplink. Die Cursoranzeige nennt die Kanäle an der Mausposition.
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

**Ereignisse:** Alle gespeicherten Ereignisse, filterbar nach Zeitraum, Frequenz,
Mindestdauer und Mindestpegel und sortierbar per Klick auf die Spaltenköpfe (je 200,
„Weitere laden“). **CSV‑Export** übernimmt die aktuellen Filter (Semikolon, Dezimalkomma,
UTF‑8; direkt in Excel/LibreOffice zu öffnen). Laufende Ereignisse sind mit ● markiert,
die Zahl laufender Ereignisse steht am Reiter. Ein Klick zeigt die Details mit Spektrum‑Schnappschuss zum
Spitzenzeitpunkt. „Im Live‑Spektrum zeigen“ zoomt auf den Bereich und setzt einen
Marker. Das Tastverhältnis (Anteil der Sweeps mit Überschreitung) hilft bei der
Einordnung: Dauerträger ≈ 100 %, Mikrowelle ≈ 50–90 %, WLAN‑Verkehr meist < 40 %.

**Verlauf:**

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

Beim ersten Start wird `stoersucher.toml` im aktuellen Verzeichnis mit Standardwerten
angelegt (anderer Pfad: `--config`). Die Bedeutung der Werte ist in `stoersucher/config.py` kommentiert. Eine Vorlage mit allen Werten liegt in
[`stoersucher.example.toml`](stoersucher.example.toml). Fehlende Werte werden beim Laden
ergänzt, unbekannte ignoriert. Beides wird protokolliert.

Wichtige Werte:

| Abschnitt | Schlüssel | Standard | Bedeutung |
|---|---|---|---|
| `source` | `type` | `simulator` | `hackrf`, `simulator` oder `replay` |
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
| „Keine Daten von hackrf_sweep“ | Gerät hängt. Abziehen und wieder anstecken. Die Software startet den Prozess neu. |

Protokolle liegen in `logs/stoersucher.log` (rotierend).

## Weitere Dokumentation

- [Architektur und Erweiterungspunkte](docs/architektur.md)
- [Änderungsprotokoll](CHANGELOG.md)

---

Copyright Stefan Junger – [Weitere Informationen & Impressum](https://j-lab.io)
