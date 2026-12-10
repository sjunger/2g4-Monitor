# Änderungsprotokoll

Alle nennenswerten Änderungen an diesem Projekt werden hier dokumentiert.
Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

## [Unveröffentlicht]

### Hinzugefügt
- Handbuch als PDF (`docs/Handbuch.pdf`, 13 Seiten) mit Erzeugungsskript `tools/handbuch.py`
  und optionaler Abhängigkeit `reportlab` (`pip install -e ".[handbuch]"`); im README verlinkt.

### Geändert
- Lizenz: GPL-3.0-or-later (Datei `LICENSE`), bisher „Proprietär“. Veröffentlichung auf
  GitHub.

### Dokumentation
- Vergleich ESP32‑C5 mit HackRF auf 5 GHz: Frequenzachse des ESP32 auch auf 5 GHz richtig
  (WLAN‑Kanal 100 bei beiden an derselben Stelle). Schmale Spitzenpaare beim ESP32 traten nur
  auf, solange `hackrf_sweep` daneben lief – Abstrahlung des HackRF‑Oszillators, kein
  Fehler des ESP32 (vollständige Vermessung aller Abstimmfrequenzen 5130–5945 MHz ohne
  Nebenlinien). Hinweis in der Fehlerbehebung des README.

## [1.7.0] – 2026-11-22

### Hinzugefügt
- **Ereignisse löschen:** Knopf „Löschen …“ im Reiter *Ereignisse*. Er löscht nach einer
  Rückfrage (mit Anzahl) endgültig die angezeigten Ereignisse – ohne Filter alle, mit
  Filter nur die passenden. Noch laufende Ereignisse bleiben; Verlauf, Dauerbelegungen und
  Grundlinien sind nicht betroffen.
- API `DELETE /api/events` mit denselben Filtern wie `GET /api/events`; ohne Filter nur mit
  `alle=1`. Andere geöffnete Oberflächen laden die Liste neu (`events_deleted`).
- Test für Löschen mit Filter, alle, laufendes Ereignis und fremde Herkunft.

## [1.6.3] – 2026-11-22

### Behoben
- **Buckel an den Abstimmfrequenzen des ESP32:** Um jede Abstimmfrequenz liegt ein Rest von
  Gleichanteil und Trägerdurchschlag des Chips (gemessen bei 80 MS/s: Mitte +14 dB,
  ±0,5 MHz +1,9 dB, ±1 MHz +0,8 dB). Ausgeblendet wurden nur ±0,16 MHz; durch den Versatz
  von ±1 MHz entstand ein ca. 4 MHz breiter Buckel von rund +2 dB.
  - Ausblendung jetzt ±1,5 MHz (Lücken aus den Nachbarn ergänzt), Versatz 0/+3/−3 MHz: die
    Lücken der drei Durchläufe überschneiden sich nicht, jede Frequenz ist in mindestens
    zwei von drei Durchläufen gemessen.
  - Am Board: Spitze an den Abstimmfrequenzen von +2,0 dB auf eine flache Wölbung von
    +0,6 dB (Frequenzgang des Filters).
  - 5 GHz braucht 22 statt 20, 13 cm 4 statt 3 Schritte.

## [1.6.2] – 2026-11-22

### Behoben
- Steht in der Konfigurationsdatei nur das Band (z. B. `band = "13cm"`, von Hand eingetragen,
  ohne Bereich und Auflösung), gilt jetzt dessen Vorgabe. Bisher wurde das Band aus den
  Standardwerten abgeleitet und sprang auf 2,4 GHz. Ein unbekanntes Band wird mit Warnung
  aus dem Bereich abgeleitet.
- Das Bauskript für das Schreibtischsymbol nennt nicht mehr fest den HackRF, sondern die
  eingestellte Quelle.

## [1.6.1] – 2026-11-22

### Behoben
- **Scheinsignale beim ESP32‑C5** (z. B. 2362 und 2386 MHz im 13‑cm‑Band): Die analoge
  Bandbreite stand auf der breitesten Einstellung (ca. 48 MHz). Bei 40 MS/s falteten sich
  dadurch starke Signale jenseits ±20 MHz um die Abtastrate in den Ausschnitt – 2362 MHz war
  Bluetooth‑Advertising 2402 MHz, 2386 MHz war 2426 MHz. Gemessen mit allen
  Abstimmfrequenzen 2300–2470 MHz und je Bandbreite.
  - `esp32.bandwidth_mhz = 0` bedeutet jetzt „automatisch passend zur Abtastrate“
    (40 MS/s → 28 MHz, 80 MS/s → 48 MHz); der nutzbare Bereich ist auf den flachen Teil des
    Filters begrenzt.
  - Standard‑Abtastrate jetzt **80 MS/s**: keine Faltung, weniger Abstimmschritte
    (2,4 GHz/13 cm: 3, 5 GHz: 20 statt 31; ca. 1,2 statt 1,8 s je 5‑GHz‑Durchlauf).
  - Die Abtastrate gehört zur Kennung der Grundlinie; eine Änderung startet eine neue
    Lernphase.
- Statusfeld `source.device` mit `bandwidth_mhz` und `usable_mhz`.

### Hinweis
- Bestehende Konfigurationsdateien behalten ihre eingestellte Abtastrate (bisher 40 MS/s);
  die automatische Bandbreite behebt die Scheinsignale auch dort. Empfohlen: 80 MS/s.

## [1.6.0] – 2026-11-22

### Hinzugefügt
- **Amateurfunkbänder 13 cm und 6 cm** im Bandumschalter (Live, Verlauf, Ereignisfilter,
  Einstellungen): 2320–2450 MHz und 5650–5850 MHz, je 250 kHz.
- Kanalraster **„Amateurfunk 13 cm“** nach DARC‑Bandplan (Stand 06/2015): Zuweisung
  (Schmalband, alle Sendearten, Satelliten), Nutzung (EME/CW, SSB mit Zentrum 2320,200,
  Baken, Relais‑Ein/Ausgabe, ATV, Digital Simplex/Duplex, D‑ATV) und HAMNET.
- Kanalraster **„Amateurfunk 6 cm“** nach DARC‑Bandplan (Stand 11/2023): Zuweisung
  (Satelliten auf/ab, Schmalband 5668/5760 MHz, Digital, ATV, alle Sendearten), ATV‑ und
  Link‑Kanäle, Digital Simplex sowie die 10‑MHz‑Breitbandkanäle 5655 … 5825 MHz.
- Mit dem ESP32‑C5: 13 cm in 6, 6 cm in 8 Abstimmschritten; Hinweis, dass der Empfang
  des C5 oberhalb 5800 MHz ungewiss ist.
- Tests für Bänder, Raster (lückenlose Zuweisung, keine Überlappung je Zeile) und
  Abstimmschritte.

## [1.5.2] – 2026-11-22

### Behoben
- **Ausschluss per WLAN-Kanal fügte nichts hinzu:** Der Eingabedialog nahm nur die Kanäle
  1–13 an und verwarf andere Eingaben (z. B. 5-GHz-Kanal 100) ohne Rückmeldung; manche
  Browser blockieren solche Dialoge zudem. Jetzt eine Auswahlliste mit allen Kanälen aus den
  Rastern WLAN 2,4 GHz und WLAN 5 GHz; nach dem Hinzufügen erscheint der Hinweis, mit
  „Speichern“ zu übernehmen.

## [1.5.1] – 2026-11-22

### Behoben
- **Ereignisse mit fast keiner Überhöhung** (z. B. Spitze +0,2 dB bei Mittel +8 dB,
  Tastverhältnis 0 %): Der Schwellwert‑Detektor zählte die Sweeps, die eine Spur auslösen,
  nicht zu Spitze, Schnappschuss und Tastverhältnis. Bei langsamen Quellen (ESP32 auf 5 GHz,
  ca. 1,8 s je Sweep) steckt ein kurzer Schub aber genau in diesen Sweeps. Eine neue Spur
  übernimmt sie jetzt ab der ersten Überschreitung.
- **Glättung zu lang bei langsamen Quellen:** `smoothing_s` galt als Zahl von Takten; bei
  einem Sweep je Takt wurden aus 2 s rund 7 s. Jetzt in Sekunden.
- Ereignisse vom ESP32 zeigen die tatsächlich genutzte Verstärkungsstufe statt −1
  („Mitte“).
- Tests für langsame Sweeps (scheitern mit dem bisherigen Detektor).

## [1.5.0] – 2026-11-22

### Hinzugefügt
- **ESP32‑C5 als alternativer Empfänger** (Quelle `esp32`, ESP‑SDR‑Firmware von ESPARGOS):
  wählbar unter *Einstellungen → Datenquelle*, 2,4 und 5 GHz.
  - Eigene Umsetzung des seriellen Protokolls: `SYNC`, Abfrage von Firmware und
    Fähigkeiten, Spektren vom Chip (`SPEC`, Rahmen mit CRC32, Neusynchronisation bei
    Fehlern), automatische Portsuche, Hinweis bei belegtem Port (Browser‑Viewer).
  - Band in Schritten abgestimmt (2,4 GHz: 4, 5 GHz: ca. 31 bei 40 MS/s), nutzbare Mitte
    je Ausschnitt; Abstimmfrequenzen wechseln je Durchlauf um ±1 MHz.
  - Feste Verstärkung, eigene Grundlinie je Gerät (`baseline_esp32_…`).
  - **Nur Empfang:** Positivliste der Befehle (`check_command`); `GPIO`, Baudrate,
    Rohdaten u. a. sind nicht erreichbar. Hinweis in Oberfläche und README: Die
    Funkkalibrierung des Chips kann laut Firmware‑Doku kurz senden.
  - Neuer Abschnitt `[esp32]` (`config_version` 4, ältere Dateien werden ergänzt), neue
    Abhängigkeit `pyserial`.
  - Statusfeld `source.device` mit Geräteangaben.
  - Am echten ESP32‑C5 geprüft (2,4 GHz: ca. 7 Durchläufe/s, 5 GHz: ca. 1,8 s je
    Durchlauf; Richtung der Frequenzachse auf 2,4 GHz bestätigt).
- Tests mit nachgebildetem Gerät (`tests/test_esp32.py`).

### Geändert
- Grundlinie wird vor einem Gerätewechsel gesichert.

## [1.4.3] – 2026-10-30

### Behoben
- **Umschalten auf 5 GHz hing:** Beim Bandwechsel blieb die Quelle stehen, die Anzeige
  fror ein. Ursache: `asyncio.wait_for` verschluckt unter Python 3.11 einen Abbruch, wenn
  im selben Moment Daten von `hackrf_sweep` ankommen; die Lese-Aufgabe lief dann weiter
  und blockierte an der vollen Warteschlange, während auf ihr Ende gewartet wurde.
  - Das Lesen nutzt jetzt `asyncio.timeout` (ohne diese Lücke).
  - Beim Anhalten wird die Warteschlange geleert und der Abbruch wiederholt; mit fester
    Zeitgrenze (12 s), danach wird die Aufgabe protokolliert und zurückgelassen.
  - Mit echtem HackRF geprüft: Umschalten im Abstand von 2 s bis 0 s ohne Hänger.

### Hinzugefügt
- Diagnose: `kill -USR1 <pid>` schreibt den Stand aller laufenden Aufgaben ins Protokoll.
- Regressionstest `test_neustart_trotz_verschlucktem_abbruch` (`tests/test_beenden.py`).

## [1.4.2] – 2026-10-30

### Behoben
- **Programm hing beim Beenden**, wenn `hackrf_sweep` nicht mehr reagierte (im
  USB-Treiber festgefahren): Es wartete unbegrenzt auf dessen Ende. Danach startete das
  Schreibtischsymbol nicht mehr, weil macOS nur die hängende Hilfs-App aktivierte.
  - Beenden von `hackrf_sweep` und Anhalten der Quelle haben jetzt feste Zeitgrenzen;
    ein nicht beendbarer Prozess wird protokolliert und zurückgelassen.
  - Notbremse: Dauert das Herunterfahren länger als 15 s, beendet sich das Programm
    selbst (Datenbank im WAL-Modus bleibt konsistent).
  - Das Startskript erkennt eine Instanz, die läuft, aber nicht antwortet, beendet sie
    und startet neu.
- Tests für die Zeitgrenzen und die Notbremse (`tests/test_beenden.py`).

## [1.4.1] – 2026-10-27

### Behoben
- **Start per Doppelklick unter macOS 27:** Das Schreibtischsymbol startete den Server als
  Hintergrundprozess (`nohup`); macOS 27 beendet solche Kindprozesse zusammen mit dem
  Startskript, der Server lief nur etwa eine Sekunde. Der Server läuft jetzt in einer
  unsichtbaren Hilfs-App (`Contents/Resources/Störsucher-Dienst.app`, ohne Dock-Symbol),
  die per `open` gestartet wird und mit „Programm beenden“ endet. Es wird nichts dauerhaft
  im System eingerichtet. Bestehende Symbole bitte mit `tools/macos_app.py` neu anlegen.
- Test für den Aufbau der App (`tests/test_macos_app.py`).

## [1.4.0] – 2026-10-27

### Hinzugefügt
- **Dauerbelegungen:** Sender, die ständig aktiv sind und deshalb in die Grundlinie
  eingelernt wurden (z. B. dauerhaft eingeschaltete Funkkamera), werden in der
  Grundlinie selbst gefunden: Vergleich mit dem lokalen Rauschboden (15-%-Perzentil im
  gleitenden 50-MHz-Fenster), Bereiche mehr als 6 dB darüber, Hysterese und Ende erst nach
  drei Durchläufen ohne Befund. Einordnung wie bei Ereignissen („nicht EU“,
  „Funkvideo?“, Kanäle).
- Kasten „Dauerbelegungen“ im Reiter Ereignisse (aktive und in den letzten 7 Tagen
  beendete; Klick zeigt den Bereich im Live-Spektrum), violette Hinterlegung im
  Live-Spektrum (Schalter „Dauerbelegung“), Anzahl im Statusbereich, Hinweis bei einer
  neuen Dauerbelegung.
- Speicherung in der neuen Tabelle `occupancies` (Datenbank-Schema 2, automatische
  Migration); bekannte Dauerbelegungen bleiben über Neustarts erhalten (Nummer, „seit“)
  und werden nicht erneut gemeldet.
- `GET /api/occupancy`, WebSocket-Nachricht `occupancy`, `occupancies` in `hello`,
  `monitoring.active_occupancies` im Status.
- Einstellungen `monitor.occupancy_enabled`, `occupancy_threshold_db`,
  `occupancy_min_width_mhz`.
- Tests: lokaler Rauschboden, Bereiche, Simulator mit Dauerträger (2488 MHz, nicht EU) und
  Funkkamera (5800 MHz) schon in der Lernphase, keine Fehlbefunde ohne Störer,
  Hysterese/Wiederaufnahme, Hinweis nur einmal, Migration, API (insgesamt 214 Tests).

### Geändert
- Funkvideo-Regel (Lage und Breite) als gemeinsame Funktion `match_video_channel` für
  Ereignisse und Dauerbelegungen.

## [1.3.0] – 2026-10-27

Schwerpunkt: nicht zugelassene Geräte aufspüren.

### Hinzugefügt
- 2,4 GHz: Raster „Bereiche 2,4 GHz“ (ISM 2400–2483,5 MHz, EU) mit Kennzeichnung
  **„außerhalb ISM – nicht EU“** (2483,5–2500 MHz, im Spektrum orange schraffiert);
  WLAN-Kanal 14 („nur Japan, nicht EU“); Raster „Funkvideo 2,4 GHz“
  (2414/2432/2450/2468 MHz).
- Ereignisse überwiegend außerhalb der EU-Zuteilung werden als **„nicht EU“** markiert:
  in Liste, Details, Spektrum, Verlauf (oranger Rahmen) und CSV; sofortiger Hinweis beim
  Beginn; Filter „nur nicht EU“ (`non_eu=1`), wirkt auch auf ältere Ereignisse.
- Klassifizierer **„funkvideo“** (erster Klassifizierer über die Plugin-Schnittstelle):
  erkennt analoges Funkvideo auf 2,4 und 5,8 GHz an Kanal, Bandbreite und dauerhaftem
  Senden (Tastverhältnis ≥ 70 %), als Vermutung mit Kanal und Sicherheit; Hinweis beim
  Erkennen, Kennzeichnung „Funkvideo?“ in der Liste.
- Tests für Zuteilungsregel (Python und SQL deckungsgleich), Filter, CSV, Hinweise,
  Funkvideo-Regeln und ein 5-GHz-Szenario mit Funkkamera (insgesamt 201 Tests).

### Geändert
- Klassifizierer laufen nicht mehr nur am Ende, sondern schon beim Beginn und während
  eines Ereignisses.
- Konfigurationsversion 3: `funkvideo` ist standardmäßig eingeschaltet (bestehende
  Dateien werden migriert).

## [1.2.0] – 2026-10-27

### Hinzugefügt
- **5‑GHz‑Band**, umschaltbar mit „2,4 GHz | 5 GHz“ im Live-Reiter (und in den
  Einstellungen): 5150–5925 MHz mit 1 MHz Auflösung (775 Bins, ~10 Sweeps/s).
  Neue Einstellung `sweep.band` (`2g4`, `5g`, `eigen`); `GET /api/bands`.
- Kanalraster 5 GHz: WLAN 36–177 (20 MHz) mit Hinweisen (DFS, Wetterradar, SRD max. 25 mW),
  „Bereiche 5 GHz“ (EU-WLAN, SRD) und Funkvideo 5,8 GHz (Bänder A/B/E/F/R, je eine Zeile).
- Kennzeichnung des erweiterten Bereichs außerhalb der EU-Zuteilung (5875–5925 MHz):
  im Spektrum orange schraffiert mit „nicht EU“, betroffene Kanäle blass/gestrichelt,
  Hinweise in der Cursoranzeige.
- Grundlinie je Band (eigene Datei je Frequenzraster); beim Bandwechsel wird die
  Grundlinie des alten Bands gesichert, beim Zurückschalten weiterverwendet.
- Verlauf mit Bandauswahl (`/api/history?band=…`), Ereignisfilter „Band“ (gilt auch für
  das Tageszeit-Histogramm).
- Simulator: WLAN-Kanäle im 5-GHz-Band, Störer „Funkkamera 5,8 GHz“ (`video58`).
- Tests für Bandvorgaben, Kanalraster, Grundlinie je Band, Verlauf nach Band und
  Bandwechsel über die Engine (insgesamt 178 Tests).

### Geändert
- Name „Störsucher 2,4/5 GHz“.
- Es werden nur die Kanalraster angeboten, die im gemessenen Bereich liegen.
- Nach einem Bandwechsel passt sich der Pegelbereich der Anzeige automatisch an.

### Behoben
- Test der Tageszeit-Statistik rechnete über die Zeitumstellung hinweg mit 24-h-Tagen.

## [1.1.1] – 2026-10-18

### Geändert
- „Programm beenden“ ist jetzt auf jedem Reiter erreichbar: rotes Ein/Aus-Symbol ⏻ im
  Kopfbereich; die Schaltfläche unter *Einstellungen → System* ist deutlicher gestaltet.

### Behoben
- Eine nach einem Programm-Update noch offene Seite zeigte den alten Stand (z. B. ohne
  neue Schaltflächen). Die Oberfläche lädt sich jetzt automatisch neu, wenn der Server
  eine andere Version meldet.

## [1.1.0] – 2026-10-18

### Hinzugefügt
- Start per Doppelklick unter macOS: `tools/macos_app.py` legt „Störsucher.app“ mit
  eigenem Symbol auf dem Schreibtisch an. Sie startet den Störsucher mit dem HackRF im
  Hintergrund (falls nötig) und öffnet die Oberfläche; ein zweiter Doppelklick öffnet nur
  die Oberfläche.
- „Programm beenden“ in der Oberfläche (*Einstellungen → System*) und
  `POST /api/shutdown`; im systemd-Dienst ausgeblendet bzw. abgewiesen.
- Kommandozeilenoption `--leise` (Konsole nur Warnungen, vollständiges Protokoll in der Datei).

### Geändert
- **Standardquelle ist jetzt der HackRF** statt des Simulators. Der Simulator ist in der
  Oberfläche als „nur zum Testen“ gekennzeichnet.
- `hackrf_sweep` wird auch ohne passenden PATH gefunden (`/opt/homebrew/bin`,
  `/usr/local/bin`, `/usr/bin` …) – wichtig beim Start aus dem Finder oder als Dienst.
- README: Inbetriebnahme beginnt mit dem HackRF, neuer Abschnitt zum Start per Doppelklick.

## [1.0.0] – 2026-10-18

Abschluss von Stufe 1 (Live-Ansicht) und Stufe 2 (Dauerüberwachung, Ereignisse, Verlauf).

### Hinzugefügt
- Dokumentation vollständig: `docs/konfiguration.md` (alle Schlüssel), `docs/api.md`
  (REST und WebSocket), Abschnitte zu Funktionsumfang, Leistung und Ressourcen im README,
  Robustheit in `docs/architektur.md`.
- `docs/abnahme-raspberry-pi.md`: Checkliste für die vorgemerkte Abnahme auf dem Pi.
- Obergrenze gespeicherter Ereignisse (`storage.max_events`, Standard 100.000).
- Prüfung von `web.host` (gültige IP-Adresse oder Rechnername).
- Dienst startet nach dem Zeitabgleich (`time-sync.target`); das Installationsskript
  aktiviert `systemd-time-wait-sync`.
- Tests für Zeitsprünge, Wiederaufnahme nach Verarbeitungsfehlern, Ereignis-Obergrenze,
  begrenzte Verlaufsmarkierungen und ältere Schnappschüsse (insgesamt 170 Tests).

### Geändert
- Parser und Sweep-Zusammensetzung ca. 38 % schneller; Gesamt-CPU im Betrieb ca. 25 %
  geringer (blockweises Dekodieren der Ausgabe von hackrf_sweep).
- Spektrum-Schnappschüsse werden in 0,5-dB-Schritten gespeichert (halber Platz);
  ältere Einträge bleiben lesbar.
- Verlauf überträgt höchstens 2000 Ereignisrahmen (die längsten) und nennt die Gesamtzahl.
- Lernphase der Grundlinie misst gesammelte Daten statt verstrichener Uhrzeit.
- Reservoir-Stichprobe der Grundlinie mit festem Seed (reproduzierbar).

### Behoben
- Zeitsprung vorwärts (NTP nach dem Booten) hätte die Lernphase sofort beendet.
- Zeitsprung rückwärts ließ Wasserfallzeilen und laufende Ereignisspuren hängen.
- Unerwarteter Fehler in der Verarbeitung hätte die Überwachung dauerhaft angehalten.
- Zeitabhängiger Test für die Neuverbindung war unter Last unzuverlässig.

### Bekannte Einschränkungen
- Abnahme auf einem echten Raspberry Pi steht noch aus (vorgemerkt, siehe Checkliste).
- Windows wird unterstützt, ist aber nicht getestet.

## [0.5.0] – 2026-10-18

### Hinzugefügt
- Zugangsschutz für den Netzwerkbetrieb: Passwort (Anmeldemaske in der Oberfläche,
  signiertes Sitzungs-Cookie, 30 Tage, HttpOnly, SameSite=Strict) und API-Token
  (Header `Authorization: Bearer`, `X-Api-Token` oder `?token=`); gespeichert nur als
  PBKDF2- bzw. SHA-256-Hash; Sperre nach 5 Fehlversuchen; Abweisung ändernder Anfragen
  fremder Herkunft; Abmelden im Kopfbereich.
- Einstellungen „Netzwerk & Zugang“: Erreichbarkeit (nur dieser Rechner / Heimnetz),
  Port, Passwort setzen/ändern/entfernen, Token erzeugen/widerrufen, Anzeige der
  Heimnetz-Adressen, Warnung bei ungeschütztem Netzwerkbetrieb, „Programm neu starten“.
- Kommandozeile: `python -m stoersucher passwort` und `… token` (jeweils `--entfernen`);
  `python -m stoersucher.configtool` zum Anlegen/Ändern der Konfiguration.
- Ausgabe aller Zugriffsadressen beim Start, Warnung im Protokoll bei Netzwerkbetrieb
  ohne Schutz.
- Geordneter Neustart auf Anforderung (`POST /api/restart`).
- systemd-Dienst `deploy/stoersucher.service` (Type=notify, Watchdog, automatischer
  Neustart, eigener Benutzer, Härtung) sowie `deploy/install.sh` (Installation und
  Aktualisierung, `--netzwerk`, `--port`, `--dry-run`) und `deploy/uninstall.sh`.
- README: Zugriff im Heimnetz, Zugangsschutz, Betrieb als Dienst (Skript und manuelle
  Schritte), Fehlerbehebung.
- Tests für Zugangsschutz, Sitzungen, Token, Sperre, Herkunftsprüfung, WebSocket-Schutz,
  Konfigurationsmigration und systemd-Benachrichtigung.

### Geändert
- Konfigurationsversion 2: `web.password`/`web.api_token` (Klartext) werden durch
  `web.password_hash`/`web.api_token_hash` ersetzt; bestehende Dateien werden beim Laden
  automatisch migriert und gespeichert.

### Behoben
- Grundlinie verwendet einen festen Zufalls-Seed für die Stichprobe (reproduzierbar,
  keine sporadisch schwankenden Testergebnisse mehr).
- Beenden mit offener Oberfläche dauerte rund 30 s (aiohttp wartete auf WebSockets);
  WebSockets werden jetzt beim Herunterfahren aktiv geschlossen.

### Hinweis
- Dienst und Installationsskript sind auf dem Mac per Probelauf geprüft; der Test auf
  einem Raspberry Pi steht noch aus.

## [0.4.0] – 2026-10-18

### Hinzugefügt
- SQLite-Datenbank (`data/stoersucher.db`) im WAL-Modus mit eigener Schemaversion
  (`PRAGMA user_version`) und schrittweisen Migrationen; Datenbanken aus neueren Versionen
  werden abgelehnt.
- Dauerhafte Speicherung der Ereignisse inkl. Spektrum-Schnappschuss; Ereignisnummern
  laufen über Neustarts weiter; nach einem Absturz offene Ereignisse werden geschlossen.
- Verdichtete Spektrumhistorie: je Minute Maximum und Mittelwert je Bin als Binärblock
  (0,5-dB-Schritte, ca. 1 kB/min).
- Schonender Schreibbetrieb: Historie gebündelt (Standard alle 5 min), Schreiben in einem
  Hintergrund-Thread über eine Warteschlange.
- Aufbewahrungsdauer (Standard 30 Tage) mit automatischer Bereinigung beim Start und
  alle 6 Stunden.
- Optionaler Rohdaten-Ringpuffer der letzten N Minuten im Arbeitsspeicher, Download im
  `hackrf_sweep`-Format (mit der Replay-Quelle abspielbar).
- REST-API: Ereignisse mit Filtern (Zeitraum, Frequenz, Dauer, Pegel), Sortierung und
  Seiten; `GET /api/events.csv`, `/api/history`, `/api/stats/hourly`, `/api/storage`,
  `/api/raw.txt`.
- Oberfläche „Ereignisse“: Filterleiste, serverseitige Sortierung, „Weitere laden“,
  CSV-Export mit den aktuellen Filtern, Details aus der Datenbank.
- Oberfläche „Verlauf“: Heatmap Frequenz × Zeit für Stunde, Tag und Woche (Maximum oder
  Mittelwert) mit Blättern, markierten und anklickbaren Ereignissen, Hover-Werten;
  Tageszeit-Histogramm (0–23 Uhr, Ortszeit) über 7–90 Tage, optional Wochentag × Stunde.
- Einstellungen „Speicherung“ mit Datenbank-Statistik.
- Tests für Datenbank, Migration, Verdichtung, Rohdaten-Export, Speicherdienst und API.

### Geändert
- `GET /api/events` liefert jetzt `{total, offset, events}` aus der Datenbank.
- Tests laufen jeweils in einem eigenen temporären Arbeitsverzeichnis.

### Behoben
- Einheit „MHz“ überlappte die erste Frequenzbeschriftung.

## [0.3.0] – 2026-10-18

### Hinzugefügt
- Grundlinie je Frequenz-Bin: 10-s-Schlitze mit Median aus einer Reservoir-Stichprobe,
  Perzentil (Standard 50 %) über ein gleitendes Zeitfenster (Standard 60 min); Lernphase
  (Standard 10 min) mit Fortschrittsanzeige; Bins mit laufendem Ereignis werden nicht
  eingelernt; Speicherung in `data/baseline.npz` und Übernahme nach Neustart, sofern
  Raster, Verstärkung und Zeitfenster passen.
- Neue Lernphase bei geänderter Verstärkung (mit Rückfrage in der Oberfläche), geänderten
  Grundlinien-Parametern oder auf Anforderung („Grundlinie neu lernen“).
- Detektor-Schnittstelle als Plugin-System (`Detector`, `Classifier`, `Event`, `Guess`,
  Registry) mit Konfiguration `[monitor] detectors` / `classifiers`.
- Schwellwert-Detektor: X dB über Grundlinie für mindestens T s (Standard 10 dB / 2 s),
  Glättung über 2 s, Hysterese, Lückentoleranz, Zusammenfassen benachbarter Bins,
  wandernde Störer bleiben ein Ereignis, zusammenwachsende Ereignisse werden vereint.
- Je Ereignis: Beginn, Ende, Dauer, unterer/oberer Frequenzrand, Mitte, Bandbreite,
  Spitzenpegel, Überschreitung, mittlerer Pegel über der Grundlinie, Tastverhältnis,
  Spektrum-Schnappschuss mit Grundlinie zum Spitzenzeitpunkt, Verstärkung.
- Ausschlussbereiche (z. B. eigenes WLAN), in der Oberfläche bearbeitbar und direkt aus
  einem Ereignis übernehmbar.
- REST-API `GET /api/events`, `GET /api/events/{id}`, `POST /api/monitor/relearn`;
  WebSocket-Nachrichten für Ereignisse und Grundlinie.
- Oberfläche: Statusbereich mit Überwachung und Lernfortschritt, Grundlinie und Schwelle
  im Spektrum, laufende Ereignisse und Ausschlussbereiche im Spektrum markiert, Reiter
  „Ereignisse“ mit sortierbarer Liste, Detailansicht mit Schnappschuss, Sprung ins
  Live-Spektrum, Überwachung ein/aus; Einstellungen für alle Überwachungsparameter.
- Tests für Grundlinie, Detektor, Monitor, Klassifizierer-Schnittstelle und ein
  Simulator-Szenario mit zeitweisem Mikrowellen-Störer.

### Geändert
- Simulator: WLAN-Tastverhältnis realistischer (20 % statt 35 %).

### Behoben
- Einstellungen ließen sich bei manchen Werten nicht speichern (Browser-Schrittprüfung
  der Zahlenfelder); die Erfolgsmeldung wurde sofort wieder ausgeblendet.

## [0.2.0] – 2026-10-18

### Hinzugefügt
- Webserver (aiohttp) mit REST-API (`/api/version`, `/api/status`, `/api/config`,
  `/api/channelplans`, `/api/simulator`) und WebSocket `/ws` für Live-Daten
  (Spektren als kompakte Binärrahmen, Status als JSON).
- Engine als Verteiler: gleitender Mittelwert über N Sweeps, Spitzenwert je Bild (keine
  verpassten Bursts trotz begrenzter Bildrate), Wasserfall-Ringpuffer mit 600 Zeilen
  (Zeile = Maximum im Zeilenintervall), Erweiterungspunkt `sweep_handlers` für Stufe 2.
- Weboberfläche als eine eigenständige HTML-Datei ohne externe Ressourcen
  (durch Content-Security-Policy erzwungen):
  - Live-Spektrum mit aktueller Kurve, Mittelwert und rücksetzbarem Max-Hold
  - Wasserfall mit Zeitachse (Europe/Berlin), Verlauf beim Verbinden, Auto-Pegel,
    Farbskalen Turbo, Viridis, Inferno, Graustufen
  - einblendbare Kanalraster (WLAN, Bluetooth/BLE, Zigbee, QO-100) mit Kanalzuordnung
    an der Cursorposition
  - Cursor-Anzeige, Marker per Klick/Tippen, Zoom per Ziehen, Mausrad, zwei Finger,
    Wischen zum Verschieben, Doppelklick für Gesamtansicht, Standbild
  - Einstellungen: Frequenzbereich, Bin-Breite (mit tatsächlicher Breite), LNA, VGA,
    Vorverstärker (mit Warnhinweis), Mittelung, Bildrate, Wasserfall-Zeitraum, Farbskala,
    Kalibrier-Offset (Pegel dann als „geschätzt kalibriert“ gekennzeichnet), Datenquelle
  - Statusbereich: Quelle verbunden, Sweeps/s, Verstärkung, Überwachung, Lernphase;
    Fehlermeldung der Quelle mit automatischem Neuversuch
  - Hell-/Dunkelmodus (automatisch nach System oder fest), responsiv für Smartphone
    (Hoch- und Querformat), Favicon, Footer mit Copyright, Impressums-Link und Version
  - Ansichtseinstellungen im Cookie (7 Tage) nur nach Einwilligung über Cookie-Banner;
    Einwilligung in den Einstellungen widerrufbar
- Simulator-Störer in der Oberfläche umschaltbar.
- Kommandozeile startet standardmäßig den Webserver (`--host`, `--port`);
  `--dump` für die reine Konsolenausgabe.
- Tests für Engine, Wasserfallpuffer, REST-API, WebSocket und HTML (keine externen URLs).

### Geändert
- Konfiguration `display`: `averaging` ersetzt durch `averaging_sweeps`, neu `max_fps`;
  Validierung von Farbskala, Störertyp und Kalibrier-Offset.

## [0.1.0] – 2026-10-18

### Hinzugefügt
- Projektgerüst (`stoersucher`), Git-Repository, zentrale Versionsquelle in `stoersucher/__init__.py`.
- Konfiguration als TOML-Datei mit Versionsfeld (`config_version = 1`): fehlende Werte werden
  mit Standardwerten ergänzt, unbekannte ignoriert und beides protokolliert; Validierung der
  Wertebereiche (LNA 0–40 dB in 8-dB-Schritten, VGA 0–62 dB in 2-dB-Schritten …); Speichern
  über einen eigenen kleinen TOML-Schreiber.
- Strukturierte Protokollierung (Text `key=value` oder JSON) mit Dateirotation, Zeitstempel in UTC.
- Quellen-Schnittstelle `SweepSource` mit Registry, Statusmeldungen, Sweeps/s-Messung,
  automatischer Neuverbindung mit Backoff und Neustart bei geänderten Empfangsparametern.
- `hackrf_sweep`-Quelle: Subprozess, robuster Zeilenparser, Sweep-Zusammensetzung mit
  Einsortieren nach Frequenz, Abschneiden auf den gewünschten Bereich, Verwerfen
  unvollständiger Durchläufe, Watchdog, verständliche Fehlermeldungen (kein Gerät,
  belegt/keine Rechte, USB-Fehler, Programm fehlt).
- Simulator-Quelle mit Rauschteppich, WLAN-Blöcken, Bluetooth/BLE und zuschaltbarem Störer
  (Mikrowelle, Dauerträger, Breitband), auch zeitweise (an/aus-Zyklus).
- Replay-Quelle zum Abspielen aufgezeichneter `hackrf_sweep`-Ausgaben (auch `.gz`), mit
  einstellbarem Tempo und Schleife.
- Kanalraster als erweiterbare Datenstruktur: WLAN 1–13, Bluetooth (79 Kanäle, BLE 37/38/39
  hervorgehoben), Zigbee 11–26, QO-100-Uplink.
- Kommandozeile `python -m stoersucher` mit Konsolenausgabe der Sweeps.
- Tests (pytest) für Parser, Sweep-Zusammensetzung, Simulator, Quellen inkl. Fehlerfällen,
  Konfiguration und Kanalraster; echte Aufzeichnung als Testdaten.

### Sicherheit
- Nur Empfang: kein Sendecode im Paket (per Test geprüft).
- Antennenspeisung (Bias-Tee) ist mit `-p 0` fest ausgeschaltet und nicht konfigurierbar.
- Vorverstärker standardmäßig aus.

### Hinweise
- `hackrf_sweep` rundet die Bin-Breite: 250 kHz ergeben tatsächlich 238,095 kHz
  (20 MHz / FFT-Größe 84). Das Raster wird deshalb aus der tatsächlichen Ausgabe abgeleitet.

[Unveröffentlicht]: ./
[1.7.0]: ./
[1.6.3]: ./
[1.6.2]: ./
[1.6.1]: ./
[1.6.0]: ./
[1.5.2]: ./
[1.5.1]: ./
[1.5.0]: ./
[1.4.3]: ./
[1.4.2]: ./
[1.4.1]: ./
[1.4.0]: ./
[1.3.0]: ./
[1.2.0]: ./
[1.1.1]: ./
[1.1.0]: ./
[1.0.0]: ./
[0.5.0]: ./
[0.4.0]: ./
[0.3.0]: ./
[0.2.0]: ./
[0.1.0]: ./
