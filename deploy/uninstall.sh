#!/usr/bin/env bash
# Entfernt den Störsucher-Dienst und das Programm. Konfiguration (/etc/stoersucher) und
# Daten (/var/lib/stoersucher, /var/log/stoersucher) bleiben erhalten, außer mit --alles.
#   sudo deploy/uninstall.sh [--alles] [--dry-run]
set -euo pipefail

ALL=0
DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --alles) ALL=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '2,4p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unbekannte Option: $arg" >&2; exit 2 ;;
  esac
done

run() {
  printf '+ %s\n' "$*"
  if [[ $DRY_RUN -eq 0 ]]; then "$@"; fi
}

if [[ $DRY_RUN -eq 0 && $EUID -ne 0 ]]; then
  echo "Bitte mit sudo ausführen (oder --dry-run zum Ansehen)." >&2
  exit 1
fi

run systemctl disable --now stoersucher.service || true
run rm -f /etc/systemd/system/stoersucher.service
run systemctl daemon-reload
run rm -rf /opt/stoersucher
if [[ $ALL -eq 1 ]]; then
  run rm -rf /etc/stoersucher /var/lib/stoersucher /var/log/stoersucher
  run userdel stoersucher || true
  echo "Programm, Konfiguration, Daten und Dienstbenutzer entfernt."
else
  echo "Programm entfernt. Konfiguration und Daten bleiben erhalten (alles entfernen: --alles)."
fi
