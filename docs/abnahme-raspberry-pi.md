# Abnahme auf dem Raspberry Pi (vorgemerkt)

**Status:** noch offen. Dienst (`deploy/stoersucher.service`) und Installationsskript
(`deploy/install.sh`) sind fertig und auf dem Mac per Probelauf (`--dry-run`) geprüft.
Auf einem echten Raspberry Pi wurden sie bisher nicht ausgeführt. Diese Checkliste ist
für den späteren Test gedacht. Gefundene Fehler kommen als Patch‑Version (1.0.x).

Voraussetzungen: Raspberry Pi 4 oder 5, Raspberry Pi OS 64‑bit (Bookworm oder neuer),
HackRF One mit Antenne, Netzwerk. Für einen Pi 3 reicht die Rechenleistung voraussichtlich
nicht für die volle Sweep‑Rate.

## 1. Installation

- [ ] Projekt auf den Pi bringen (`git clone …` oder vom Mac
      `rsync -a --exclude .venv --exclude data ~/Projekte/2g4-Monitor/ pi@raspberrypi.local:stoersucher/`)
- [ ] Probelauf ansehen: `deploy/install.sh --dry-run --netzwerk`
- [ ] Installieren: `sudo deploy/install.sh --netzwerk` läuft ohne Fehler durch
- [ ] `python3 --version` ≥ 3.11 (Bookworm: 3.11)
- [ ] `hackrf_info` (als normaler Benutzer) findet das Gerät
- [ ] `systemctl status stoersucher` zeigt `active (running)`, Status „Weboberfläche bereit“
- [ ] `systemctl is-enabled systemd-time-wait-sync` → `enabled`

## 2. Betrieb

- [ ] Oberfläche vom Smartphone erreichbar: `http://<pi-adresse>:8240/`
- [ ] Statusbereich: „HackRF verbunden“, Sweeps/s plausibel (Erwartung 60–80)
- [ ] Lernphase läuft, nach 10 Minuten „abgeschlossen“
- [ ] Passwort setzen (Oberfläche oder `sudo -u stoersucher /opt/stoersucher/.venv/bin/python -m stoersucher --config /etc/stoersucher/stoersucher.toml passwort` + Neustart), Anmeldung vom Smartphone klappt
- [ ] CPU‑Last ansehen: `top -p $(pgrep -f "stoersucher --config")` (Erwartung Pi 4: 25–40 % eines Kerns), Temperatur `vcgencmd measure_temp`
- [ ] Speicher: `systemctl status stoersucher` → Memory unter 150 MB

## 3. Robustheit

- [ ] HackRF abziehen → Oberfläche zeigt „HackRF getrennt“ mit Meldung, Dienst läuft weiter
- [ ] HackRF wieder anstecken → verbindet automatisch (innerhalb ~30 s)
- [ ] `sudo systemctl restart stoersucher` → nach wenigen Sekunden wieder da, Grundlinie
      „gespeichert“ übernommen, Ereignisse und Verlauf erhalten
- [ ] Neustart des Pi (`sudo reboot`) → Dienst startet von selbst, Uhrzeit der neuen Daten stimmt
- [ ] Stromausfall simulieren (Stecker ziehen) → nach dem Start Datenbank lesbar, offene
      Ereignisse geschlossen, höchstens die letzten Minuten Historie fehlen
- [ ] „Programm neu starten“ in der Oberfläche funktioniert unter systemd
- [ ] `journalctl -u stoersucher -n 100` ohne unerwartete Fehler

## 4. Dauerlauf

- [ ] Mindestens 48 Stunden laufen lassen
- [ ] Danach: Verlauf (Tag/Woche) und Tageszeit‑Histogramm plausibel
- [ ] Datenbankgröße (*Einstellungen → Speicherung*) im erwarteten Rahmen (~1,3 MB je Tag
      Historie zuzüglich Ereignisse)
- [ ] Speicherverbrauch des Dienstes stabil (kein stetiges Wachstum)

## 5. Aktualisierung und Entfernen

- [ ] `git pull` (bzw. neu kopieren) und `sudo deploy/install.sh` → Konfiguration und Daten
      bleiben erhalten
- [ ] `sudo deploy/uninstall.sh --dry-run` zeigt die erwarteten Schritte
