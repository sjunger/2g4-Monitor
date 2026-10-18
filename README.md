# Störsucher 2,4 GHz

Software zur Suche nach einem **zeitweise auftretenden Störer im 2,4‑GHz‑ISM‑Band**
(Beeinträchtigung von WLAN und Bluetooth) mit einem **HackRF One** als Empfänger.

> **Stand: Version 0.1.0** – Grundgerüst mit Datenquellen (HackRF, Simulator,
> Aufzeichnung) und Konsolenausgabe. Weboberfläche, Dauerüberwachung und
> Ereigniserkennung folgen in den nächsten Versionen (siehe [CHANGELOG](CHANGELOG.md)).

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

## Inbetriebnahme (Version 0.1.0)

Ohne Hardware mit dem Simulator:

```bash
.venv/bin/python -m stoersucher --source simulator
```

Mit zugeschaltetem Störer (Mikrowelle, Dauerträger oder Breitband):

```bash
.venv/bin/python -m stoersucher --source simulator --interferer microwave
```

Mit dem HackRF:

```bash
.venv/bin/python -m stoersucher --source hackrf
```

Eine Aufzeichnung abspielen:

```bash
.venv/bin/python -m stoersucher --file tests/data/hackrf_sweep_2400_2500_250k.txt --speed 1
```

Eigene Aufzeichnung erstellen (nur Empfang, Antennenspeisung aus):

```bash
hackrf_sweep -f 2400:2500 -w 250000 -l 16 -g 20 -a 0 -p 0 -r aufnahme.txt
```

Weitere Optionen: `python -m stoersucher --help`. Beenden mit Strg+C.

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
| „Keine Daten von hackrf_sweep“ | Gerät hängt. Abziehen und wieder anstecken. Die Software startet den Prozess neu. |

Protokolle liegen in `logs/stoersucher.log` (rotierend).

## Weitere Dokumentation

- [Architektur und Erweiterungspunkte](docs/architektur.md)
- [Änderungsprotokoll](CHANGELOG.md)

---

Copyright Stefan Junger – [Weitere Informationen & Impressum](https://j-lab.io)
