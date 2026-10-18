# Störsucher 2,4 GHz

Software zur Suche nach einem **zeitweise auftretenden Störer im 2,4‑GHz‑ISM‑Band**
(Beeinträchtigung von WLAN und Bluetooth) mit einem **HackRF One** als Empfänger.

> **Stand: Version 0.2.0** – Datenquellen (HackRF, Simulator, Aufzeichnung) und
> Weboberfläche mit Live-Spektrum und Wasserfall. Dauerüberwachung, Ereigniserkennung
> und Verlauf folgen in den nächsten Versionen (siehe [CHANGELOG](CHANGELOG.md)).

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

Die Oberfläche hat vier Reiter: **Live**, **Ereignisse**, **Verlauf** (beide ab 0.3/0.4)
und **Einstellungen**. Oben zeigt der Statusbereich jederzeit Quelle, Sweeps/s,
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
| `web` | `host` / `port` | 127.0.0.1 / 8240 | Adresse der Oberfläche (`0.0.0.0` = Heimnetz, Zugangsschutz folgt in 0.5) |

**Hinweis zum Vorverstärker:** Die maximale Eingangsleistung des HackRF beträgt ca.
‑5 dBm. Bei starken Signalen in der Nähe ein Dämpfungsglied verwenden.

**Bin‑Breite:** `hackrf_sweep` rechnet mit 20 MHz / FFT‑Größe. 250 kHz ergeben
tatsächlich 238,095 kHz, also 420 Bins für 100 MHz.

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
| „Keine Daten von hackrf_sweep“ | Gerät hängt. Abziehen und wieder anstecken. Die Software startet den Prozess neu. |

Protokolle liegen in `logs/stoersucher.log` (rotierend).

## Weitere Dokumentation

- [Architektur und Erweiterungspunkte](docs/architektur.md)
- [Änderungsprotokoll](CHANGELOG.md)

---

Copyright Stefan Junger – [Weitere Informationen & Impressum](https://j-lab.io)
