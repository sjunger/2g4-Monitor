# Änderungsprotokoll

Alle nennenswerten Änderungen an diesem Projekt werden hier dokumentiert.
Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

## [Unveröffentlicht]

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
[0.1.0]: ./
