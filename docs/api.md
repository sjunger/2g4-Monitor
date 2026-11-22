# Schnittstellen (REST und WebSocket)

Alle Antworten sind JSON, sofern nicht anders angegeben. Zeitangaben sind Unix‑Zeit in
Sekunden (UTC), Frequenzen in MHz bzw. Hz (Feldname sagt es), Pegel relative dB.

## Anmeldung

Ist ein Passwort oder Token eingerichtet, erfordern alle Endpunkte außer `/`,
`/favicon.*`, `/api/version`, `/api/auth` und `/api/auth/login` eine Anmeldung:

- **Sitzung:** `POST /api/auth/login` setzt das Cookie `stoersucher_sitzung` (30 Tage).
- **Token:** Header `Authorization: Bearer <token>` oder `X-Api-Token: <token>` oder
  Parameter `?token=<token>`.

Ohne Anmeldung kommt `401 {"error": "Anmeldung erforderlich"}`. Ändernde Anfragen
(PUT/POST/DELETE) mit fremdem `Origin`‑Header werden mit `403` abgewiesen.

```bash
curl -H "Authorization: Bearer $TOKEN" http://raspberrypi.local:8240/api/status
```

## Allgemein

| Methode und Pfad | Beschreibung |
|---|---|
| `GET /api/version` | `{"name", "version"}` |
| `GET /api/status` | Quelle (Zustand, Sweeps/s, Verstärkung, Zähler; `source.device` = Geräteangaben, beim ESP32 `name`, `port`, `firmware`, `gain_index`, `gain_range`, `sample_rate_mhz`, `fft_bins`, `bandwidth_mhz`, `usable_mhz`), Überwachung (Lernphase, laufende Ereignisse), Laufzeit, Clients, `service_managed`; `monitoring.active_occupancies` = Anzahl aktiver Dauerbelegungen |
| `GET /api/config` | Konfiguration; Hashes ersetzt durch `password_set` / `api_token_set` |
| `PUT /api/config` | Änderungen `{"abschnitt": {"schlüssel": wert}}`; Antwort `{"ok", "notes", "config"}` oder `400 {"error"}` |
| `GET /api/channelplans` | Kanalraster mit Kanälen (`label`, `f_low_mhz`, `f_high_mhz`, `f_center_mhz`, `highlight`, `note`, `style` – `"extended"` = nicht EU –, `lane`) |
| `GET /api/bands` | Bandvorgaben (`id`, `name`, `f_min_mhz`, `f_max_mhz`, `bin_width_hz`, `plans`, `note`, `non_eu` – Zonen außerhalb der EU‑Zuteilung) |
| `POST /api/simulator` | `{"interferer": "microwave"}` – Störer im Simulator umschalten |
| `POST /api/restart` | Programm geordnet neu starten |
| `POST /api/shutdown` | Programm beenden (nicht im systemd‑Dienst: dann `409`) |

## Überwachung und Ereignisse

| Methode und Pfad | Beschreibung |
|---|---|
| `POST /api/monitor/relearn` | Grundlinie verwerfen, neue Lernphase |
| `GET /api/events` | Ereignisse aus der Datenbank → `{"total", "offset", "events": […]}` |
| `GET /api/events.csv` | dieselben Filter als CSV (Semikolon, Dezimalkomma, UTF‑8 mit BOM) |
| `DELETE /api/events` | abgeschlossene Ereignisse endgültig löschen, dieselben Filter; ohne Filter nur mit `alle=1`. Laufende bleiben. Antwort `{"ok", "deleted"}`; an alle Clients geht `{"type": "events_deleted", "deleted"}` |
| `GET /api/events/{id}` | ein Ereignis inkl. `snapshot` (`axis`, `levels`, `baseline`) |

Filter für `/api/events` (auch `DELETE`), `/api/events.csv` und `/api/stats/hourly` (alle optional):
`from`, `to` (Unix‑Zeit), `f_min`, `f_max` (MHz, Überlappung), `min_duration` (s),
`min_peak` (dB), `non_eu=1` (nur Ereignisse überwiegend außerhalb der EU‑Zuteilung).
Zusätzlich für `/api/events`: `sort` (`start`, `duration_s`,
`f_center_mhz`, `bandwidth_mhz`, `peak_db`, `mean_excess_db`, `duty_cycle`),
`dir` (`asc`/`desc`), `limit` (1–5000, Standard 200), `offset`.

Felder eines Ereignisses: `id`, `detector`, `active`, `start`, `end`, `last_seen`,
`duration_s`, `f_low_mhz`, `f_high_mhz`, `f_center_mhz`, `bandwidth_mhz`, `peak_db`,
`peak_excess_db`, `peak_ts`, `mean_excess_db`, `duty_cycle` (0–1), `gain`,
`threshold_db`, `guesses` (Vermutungen: `signal_type`, `confidence`, `detail`,
`classifier`; werden schon während des Ereignisses aktualisiert), `merged_into`,
`non_eu` (Bezeichnung der nicht‑EU‑Zone oder `null`).

## Verlauf und Statistik

| Methode und Pfad | Beschreibung |
|---|---|
| `GET /api/history?range=hour\|day\|week&end=<ts>&kind=max\|mean&band=2g4\|5g` | Heatmap; `rows` Zeilen à `bucket_s` (60/120/900 s), älteste zuerst; `data` = Base64 von uint8 (`rows × axis.num_bins`), Pegel = q/2 − 127,5, 0 = keine Daten; `events` (höchstens 2000, die längsten) und `events_total` |
| `GET /api/stats/hourly?days=30` | `{"hours": [24], "weekday_hours": [7][24], "total"}` – Ortszeit Europe/Berlin, Montag = 0 |
| `GET /api/storage` | Datenbankgröße, Anzahl Ereignisse und Minuten, Aufbewahrung, Rohdaten‑Puffer |
| `GET /api/occupancy?band=2g4\|5g&days=7` | Dauerbelegungen des Bands (Standard: aktuelles) → `{"band", "f_min_mhz", "f_max_mhz", "threshold_db", "items": […]}`; aktive zuerst, dazu in den letzten `days` Tagen beendete. Felder: `id`, `active`, `f_low_mhz`, `f_high_mhz`, `f_center_mhz`, `bandwidth_mhz`, `peak_elev_db`, `mean_elev_db` (dB über dem lokalen Rauschboden), `first_seen`, `last_seen`, `non_eu`, `guesses`, `channels` |
| `GET /api/raw.txt` | Rohdaten‑Ringpuffer im Format von hackrf_sweep (404, wenn ausgeschaltet) |

## Zugangsschutz

| Methode und Pfad | Beschreibung |
|---|---|
| `GET /api/auth` | `{"required", "password_set", "token_set", "logged_in", "method", "network", "host", "port", "addresses"}` |
| `POST /api/auth/login` | `{"password": "…"}` (auch der Token wird akzeptiert); `401` falsch, `429` gesperrt |
| `POST /api/auth/logout` | Cookie löschen |
| `PUT /api/auth/password` | `{"current": "…", "new": "…"}` (`current` nur, wenn schon eines gesetzt ist) |
| `DELETE /api/auth/password` | `{"current": "…"}` |
| `POST /api/auth/token` | `{"token": "…"}` – neuer Token, wird nur hier einmal geliefert |
| `DELETE /api/auth/token` | Token widerrufen |

## WebSocket `/ws`

Nach dem Verbinden schickt der Server:

1. JSON `hello`: `version`, `display`, `source_type`, `interferer`, `monitor`, `band`, `bands`,
   `active_events`, `occupancies` (aktive Dauerbelegungen), `axis`, `waterfall` (`rows`, `row_s`, `minutes`), `status`
2. Binär: Wasserfallverlauf (Art 3)
3. Binär: aktuelle Grundlinie (Art 4), falls vorhanden

Danach laufend:

| Nachricht | Inhalt |
|---|---|
| JSON `status` | wie `GET /api/status`, jede Sekunde |
| JSON `axis` | neues Frequenzraster (Anzeige zurücksetzen) |
| JSON `config` | geänderte Anzeige‑/Überwachungseinstellungen |
| JSON `event` | `{"action": "started"\|"updated"\|"ended"\|"merged", "event": {…}}` |
| JSON `reset` | Max‑Hold/Mittelwert verwerfen (Empfangsparameter geändert) |
| JSON `occupancy` | `{"action": "new"\|"resumed"\|"updated"\|"ended", "item": {…}}` – Dauerbelegung (Felder wie `/api/occupancy`) |
| JSON `notice` | `{"level": "info"\|"warn"\|"err", "text"}` – Hinweis für die Anzeige |
| Binär Art 1 | Bild: aktueller Sweep, Spitze seit letztem Bild, Mittelwert |
| Binär Art 2 | neue Wasserfallzeile |
| Binär Art 4 | neue Grundlinie (alle 10 s) |

Binärformat (little endian): Kopf 24 Byte = `u8 Art`, 3 Byte frei, `u32 seq`,
`f64 Zeitstempel`, `u32 n` (Bins), 4 Byte frei. Danach float32‑Felder der Länge `n`:
Art 1 = 3 Felder, Art 2 und 4 = 1 Feld. Art 3: `seq` = Anzahl Zeilen m, danach
`f64[m]` Zeitstempel und `float32[m·n]`.

Der Client darf `ping` senden und bekommt `{"type": "pong"}` zurück.
