# Änderungsprotokoll

Alle nennenswerten Änderungen an diesem Projekt werden hier dokumentiert.
Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

## [Unveröffentlicht]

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
[0.2.0]: ./
[0.1.0]: ./
