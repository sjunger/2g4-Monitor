# Konfiguration

Alle Einstellungen stehen in einer TOML‑Datei. Standard ist `stoersucher.toml` im
Arbeitsverzeichnis, ein anderer Pfad wird mit `--config` angegeben. Der Dienst auf dem
Raspberry Pi verwendet `/etc/stoersucher/stoersucher.toml`.

- Fehlt die Datei, wird sie beim ersten Start mit Standardwerten angelegt.
- Fehlende Werte werden mit Standardwerten ergänzt, unbekannte ignoriert. Beides steht
  im Protokoll.
- `config_version` kennzeichnet das Format (aktuell **3**). Ältere Dateien werden beim
  Laden migriert und neu gespeichert. Von 1 auf 2 werden Klartext‑Passwort und ‑Token
  durch Hashes ersetzt, von 2 auf 3 wird der Klassifizierer `funkvideo` eingeschaltet.
- Die meisten Werte lassen sich in der Oberfläche unter *Einstellungen* ändern. Sie werden
  sofort in die Datei geschrieben.
- Kommandozeilenoptionen wie `--source` oder `--host` gelten nur für den jeweiligen Lauf.
  Solange sie aktiv sind, speichert die Oberfläche nichts dauerhaft.
- Ohne Oberfläche ändern: `python -m stoersucher.configtool <datei> abschnitt.schlüssel=wert …`

Eine Vorlage mit allen Werten: [`stoersucher.example.toml`](../stoersucher.example.toml).

## `[source]` – Datenquelle

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `type` | `"hackrf"` | `"hackrf"` (hackrf_sweep), `"esp32"` (ESP32‑C5 mit ESP‑SDR‑Firmware), `"replay"` (Aufzeichnung) oder `"simulator"` (nur zum Testen ohne Hardware) |
| `hackrf_sweep_path` | `"hackrf_sweep"` | Programm `hackrf_sweep`; ohne Pfad wird im PATH und in `/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin` gesucht |
| `serial` | `""` | Seriennummer des HackRF, wenn mehrere angeschlossen sind |
| `replay_file` | `""` | Aufzeichnung für `replay` (Format von hackrf_sweep, auch `.gz`) |
| `replay_speed` | `1.0` | Abspieltempo: 1 = Echtzeit, 2 = doppelt, 0 = ohne Pause |
| `replay_loop` | `true` | Aufzeichnung in Schleife abspielen |

## `[sweep]` – Empfangsparameter

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `band` | `"2g4"` | `"2g4"` (2400–2500 MHz, 250 kHz), `"5g"` (5150–5925 MHz, 1 MHz), `"13cm"` (Amateurfunk 2320–2450 MHz, 250 kHz) oder `"6cm"` (Amateurfunk 5650–5850 MHz, 250 kHz) setzt Bereich und Auflösung; `"eigen"` = frei eingestellt. Wer Bereich/Auflösung von Hand ändert, erhält automatisch `"eigen"` |
| `freq_min_mhz` / `freq_max_mhz` | `2400` / `2500` | Frequenzbereich (ganze MHz) |
| `bin_width_hz` | `250000` | gewünschte Auflösung; hackrf_sweep rundet (250 kHz → 238,095 kHz) |
| `lna_gain_db` | `16` | LNA‑Verstärkung 0–40 dB in 8‑dB‑Schritten |
| `vga_gain_db` | `20` | VGA‑Verstärkung 0–62 dB in 2‑dB‑Schritten |
| `amp_enable` | `false` | Vorverstärker (+11 dB). Max. Eingangsleistung ca. −5 dBm! |
| `watchdog_s` | `5.0` | ohne Daten so lange gilt hackrf_sweep als hängend und wird neu gestartet |

Die Antennenspeisung (Bias‑Tee) hat bewusst **keinen** Schlüssel, sie ist immer aus.
Eine Änderung der Verstärkung startet bei aktiver Überwachung eine neue Lernphase.

Beim ESP32 gelten `lna_gain_db`, `vga_gain_db` und `amp_enable` nicht; Bereich, Band und
Bin‑Breite schon. Die Bin‑Breite ist mindestens die Auflösung des Chips
(Abtastrate / FFT‑Größe, z. B. 80 MS/s / 512 = 156 kHz).

## `[esp32]` – ESP32‑C5 (ab Version 1.5.0, `config_version` 4)

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `port` | `""` | serieller Port, leer = automatisch suchen (macOS `/dev/cu.usbmodem…`, Linux `/dev/ttyACM0`, Windows `COM5`) |
| `sample_rate_mhz` | `80` | Abtastrate je Ausschnitt: 80, 40, 20, 10, 8 oder 4 MS/s. Nutzbar sind 70 % davon, höchstens 90 % der analogen Bandbreite. 80 = wenigste Abstimmschritte und keine Faltung (empfohlen); 4 MS/s ist zu schmal. Eine Änderung startet eine neue Lernphase |
| `fft_bins` | `512` | FFT‑Größe: 256, 512, 1024 oder 2048 |
| `gain_index` | `-1` | feste Verstärkungsstufe (Index der Chip‑Tabelle, kein dB); −1 = Mitte des Bereichs. Eine Änderung startet eine neue Lernphase |
| `bandwidth_mhz` | `0` | analoge Bandbreite (zweiseitig) in MHz; 0 = automatisch ≈ 70 % der Abtastrate (40 MS/s → 28 MHz, 80 MS/s → 48 MHz). Feste Werte 11–48 MHz; zu breit lässt Nachbarsignale in den Ausschnitt falten |
| `dwell_ms` | `20` | Messdauer je Abstimmfrequenz in ms (5–1000) |
| `detector` | `"mittel"` | `"mittel"` (mittlere Leistung) oder `"max"` (Spitzenwert, fängt kurze Pulse besser) |

Der ESP32 erhält nur Empfangsbefehle. Hinweis zur Funkkalibrierung des Chips: siehe README.

## `[simulator]` – Simulator (ohne Hardware)

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `sweeps_per_second` | `20.0` | Sweep‑Rate |
| `noise_floor_db` | `-75.0` | Rauschteppich |
| `wifi_channels` | `[1, 6, 11, 36, 100]` | aktive WLAN‑Kanäle (1–14: 2,4 GHz, ab 36: 5 GHz) |
| `bluetooth` | `true` | Bluetooth‑Sprünge und BLE‑Advertising |
| `interferer` | `""` | Störer: `""`, `"microwave"`, `"carrier"`, `"wideband"`, `"video58"` (Funkkamera 5,8 GHz) |
| `carrier_freq_mhz` | `2437.5` | Frequenz des Dauerträgers |
| `interferer_on_s` / `interferer_off_s` | `0` / `0` | Störer zeitweise an/aus (beide 0 = dauerhaft) |
| `seed` | `0` | Zufallsstartwert (0 = jedes Mal anders) |

## `[display]` – Anzeige

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `calibration_offset_db` | `0.0` | wird zu allen angezeigten Pegeln addiert; ≠ 0 → „geschätzt kalibriert“ |
| `averaging_sweeps` | `20` | gleitender Mittelwert über ca. N Sweeps |
| `max_fps` | `10` | Spektren je Sekunde an die Oberfläche |
| `waterfall_minutes` | `5` | Zeitraum des Wasserfalls (immer 600 Zeilen) |
| `waterfall_colormap` | `"turbo"` | `"turbo"`, `"viridis"`, `"inferno"`, `"grau"` |

Persönliche Ansichtseinstellungen (Reiter, Kurven, Raster, Zoom, Pegelbereich, Farbschema,
Filter) speichert der Browser im Cookie, sofern du eingewilligt hast. Sie stehen nicht
in dieser Datei.

## `[monitor]` – Überwachung und Ereigniserkennung

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `enabled` | `true` | Dauerüberwachung ein/aus |
| `learning_minutes` | `10.0` | Lernphase der Grundlinie |
| `window_minutes` | `60.0` | Zeitfenster der Grundlinie |
| `percentile` | `50.0` | Perzentil der Grundlinie (50 = Median; kleiner = robuster gegen häufige Störer) |
| `threshold_db` | `10.0` | Schwelle X: Pegel über Grundlinie |
| `min_duration_s` | `2.0` | Mindestdauer T eines Ereignisses |
| `hysteresis_db` | `3.0` | laufende Ereignisse enden erst unter X − Hysterese |
| `gap_tolerance_s` | `3.0` | so lange darf ein Ereignis aussetzen, ohne zu enden |
| `merge_gap_bins` | `2` | auffällige Bins mit höchstens so großen Lücken zusammenfassen |
| `detect_interval_s` | `0.5` | Auswertetakt |
| `smoothing_s` | `2.0` | Glättungsfenster in Sekunden (gleitender Mittelwert vor dem Schwellwertvergleich) |
| `detectors` | `["schwelle"]` | aktive Detektoren (Plugins) |
| `classifiers` | `["funkvideo"]` | aktive Klassifizierer (Plugins); `funkvideo` erkennt analoges Funkvideo 2,4/5,8 GHz |
| `occupancy_enabled` | `true` | Dauerbelegungen (in der Grundlinie steckende Dauersender) suchen |
| `occupancy_threshold_db` | `6.0` | Erhebung der Grundlinie über dem lokalen Rauschboden, ab der ein Bereich als dauerhaft belegt gilt (3–60) |
| `occupancy_min_width_mhz` | `0.0` | Mindestbreite einer Dauerbelegung (0 = ein einzelner Bin genügt) |
| `exclusions` | `[]` | Ausschlussbereiche, siehe unten (gelten auch für Dauerbelegungen) |

Ausschlussbereiche, z. B. für das eigene WLAN auf Kanal 6:

```toml
exclusions = [{ f_low_mhz = 2427.0, f_high_mhz = 2447.0, label = "Eigenes WLAN" }]
```

## `[web]` – Weboberfläche und Zugang

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `host` | `"127.0.0.1"` | `"127.0.0.1"` = nur dieser Rechner, `"0.0.0.0"` = Heimnetz |
| `port` | `8240` | Port der Oberfläche |
| `password_hash` | `""` | PBKDF2‑Hash des Passworts. **Nicht von Hand eintragen**, sondern `python -m stoersucher passwort` oder die Oberfläche verwenden |
| `api_token_hash` | `""` | SHA‑256‑Hash des API‑Tokens (`python -m stoersucher token`) |

`host` und `port` wirken erst nach einem Neustart.

## `[storage]` – Speicherung

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `data_dir` | `"data"` | Datenbank `stoersucher.db`, Grundlinien `baseline_<von>-<bis>_<binbreite>.npz` (je Band), Schlüssel `secret.key` |
| `retention_days` | `30` | Aufbewahrung von Ereignissen und Historie |
| `max_events` | `100000` | Obergrenze gespeicherter Ereignisse (älteste werden gelöscht) |
| `history_flush_s` | `300` | Historie gebündelt alle N Sekunden schreiben |
| `raw_buffer_minutes` | `0.0` | Rohdaten‑Ringpuffer im Arbeitsspeicher (0 = aus, max. 60) |
| `raw_buffer_sps` | `10.0` | Ausdünnung des Rohdaten‑Puffers (Sweeps je Sekunde) |

`data_dir` wirkt erst nach einem Neustart.

## `[logging]` – Protokoll

| Schlüssel | Standard | Bedeutung |
|---|---|---|
| `level` | `"INFO"` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `dir` | `"logs"` | Verzeichnis für `stoersucher.log`; leer = nur Konsole bzw. Journal |
| `max_bytes` / `backup_count` | `5000000` / `5` | Rotation: Dateigröße und Anzahl alter Dateien |
| `format` | `"text"` | `"text"` (`key=value`) oder `"json"` (eine JSON‑Zeile je Eintrag) |

Zeitstempel im Protokoll sind immer UTC.
