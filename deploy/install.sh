#!/usr/bin/env bash
# Installation bzw. Aktualisierung des Störsuchers als systemd-Dienst
# (Raspberry Pi OS 64-bit „Bookworm“ oder neuer, Debian/Ubuntu).
#
# Aufruf aus dem Projektverzeichnis:
#   sudo deploy/install.sh                  # nur lokal erreichbar (Standard)
#   sudo deploy/install.sh --netzwerk       # im Heimnetz erreichbar
#   deploy/install.sh --dry-run --netzwerk  # nur anzeigen, was passieren würde
#
# Erneuter Aufruf aktualisiert Programm und Dienst; Konfiguration und Daten bleiben erhalten.
set -euo pipefail

PREFIX=/opt/stoersucher
CONF_DIR=/etc/stoersucher
CONF="$CONF_DIR/stoersucher.toml"
DATA_DIR=/var/lib/stoersucher
LOG_DIR=/var/log/stoersucher
SVC_USER=stoersucher
UNIT=/etc/systemd/system/stoersucher.service

NETWORK=0
PORT=8240
DRY_RUN=0
SKIP_APT=0

usage() {
  sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
  cat <<EOF
Optionen:
  --netzwerk     Weboberfläche im Heimnetz erreichbar machen (web.host = 0.0.0.0)
  --port N       Port der Weboberfläche (Standard 8240)
  --ohne-apt     Paketinstallation überspringen (Pakete schon vorhanden)
  --dry-run      Befehle nur anzeigen, nichts ändern
  -h, --help     diese Hilfe
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --netzwerk) NETWORK=1 ;;
    --port) PORT="${2:?Port fehlt}"; shift ;;
    --ohne-apt) SKIP_APT=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unbekannte Option: $1" >&2; usage; exit 2 ;;
  esac
  shift
done

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

info() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33mHinweis: %s\033[0m\n' "$*"; }
run() {
  printf '+ %s\n' "$*"
  if [[ $DRY_RUN -eq 0 ]]; then "$@"; fi
}

if [[ $DRY_RUN -eq 0 && $EUID -ne 0 ]]; then
  echo "Bitte mit sudo ausführen (oder --dry-run zum Ansehen)." >&2
  exit 1
fi
if [[ ! -f "$SRC_DIR/pyproject.toml" || ! -f "$SRC_DIR/deploy/stoersucher.service" ]]; then
  echo "Projektverzeichnis nicht gefunden ($SRC_DIR)." >&2
  exit 1
fi
if ! [[ "$PORT" =~ ^[0-9]+$ ]] || (( PORT < 1 || PORT > 65535 )); then
  echo "Ungültiger Port: $PORT" >&2
  exit 2
fi

HOST=127.0.0.1
[[ $NETWORK -eq 1 ]] && HOST=0.0.0.0

# 1. Pakete --------------------------------------------------------------------------
if [[ $SKIP_APT -eq 0 ]]; then
  info "Pakete installieren (hackrf, Python, rsync)"
  run apt-get update
  run apt-get install -y hackrf python3 python3-venv python3-pip rsync
fi

# 2. Python-Version prüfen -------------------------------------------------------------
info "Python prüfen"
PY="${PYTHON:-python3}"  # anderer Interpreter: PYTHON=/usr/bin/python3.12 deploy/install.sh
if [[ $DRY_RUN -eq 0 ]] || command -v "$PY" >/dev/null 2>&1; then
  if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
    echo "Python 3.11 oder neuer erforderlich (gefunden: $("$PY" --version 2>&1))." >&2
    exit 1
  fi
  "$PY" --version
fi

# 3. Dienstbenutzer ---------------------------------------------------------------------
info "Dienstbenutzer '$SVC_USER'"
if id -u "$SVC_USER" >/dev/null 2>&1; then
  echo "vorhanden"
else
  run useradd --system --home-dir "$DATA_DIR" --no-create-home --shell /usr/sbin/nologin "$SVC_USER"
fi
if getent group plugdev >/dev/null 2>&1 || [[ $DRY_RUN -eq 1 ]]; then
  run usermod -aG plugdev "$SVC_USER"
else
  warn "Gruppe plugdev fehlt – Zugriff auf den HackRF ggf. per udev-Regel einrichten."
fi

# 4. Programm kopieren und Python-Umgebung --------------------------------------------
info "Programm nach $PREFIX kopieren"
run mkdir -p "$PREFIX"
run rsync -a --delete --exclude '.venv/' --exclude '.git/' --exclude 'data/' --exclude 'logs/' \
  --exclude '__pycache__/' --exclude '.pytest_cache/' --exclude '.claude/' --exclude 'stoersucher.toml' \
  "$SRC_DIR/" "$PREFIX/"
if [[ ! -x "$PREFIX/.venv/bin/python" ]]; then
  run "$PY" -m venv "$PREFIX/.venv"
fi
run "$PREFIX/.venv/bin/pip" install --quiet --upgrade pip
run "$PREFIX/.venv/bin/pip" install --quiet "$PREFIX"

# 5. Verzeichnisse und Konfiguration --------------------------------------------------
info "Verzeichnisse und Konfiguration"
run install -d -o "$SVC_USER" -g "$SVC_USER" -m 750 "$DATA_DIR" "$LOG_DIR" "$CONF_DIR"
HACKRF_SWEEP="$(command -v hackrf_sweep || echo /usr/bin/hackrf_sweep)"
if [[ -f "$CONF" ]]; then
  echo "$CONF vorhanden – bleibt unverändert (wird beim Start bei Bedarf automatisch migriert)."
  if [[ $NETWORK -eq 1 ]]; then
    run "$PREFIX/.venv/bin/python" -m stoersucher.configtool "$CONF" web.host=0.0.0.0 "web.port=$PORT"
  fi
else
  run "$PREFIX/.venv/bin/python" -m stoersucher.configtool "$CONF" \
    source.type=hackrf "source.hackrf_sweep_path=$HACKRF_SWEEP" \
    "storage.data_dir=$DATA_DIR" "logging.dir=$LOG_DIR" \
    "web.host=$HOST" "web.port=$PORT"
fi
run chown "$SVC_USER:$SVC_USER" "$CONF"
run chmod 640 "$CONF"

# 6. Dienst --------------------------------------------------------------------------
info "systemd-Dienst einrichten und starten"
run install -m 644 "$PREFIX/deploy/stoersucher.service" "$UNIT"
run systemctl daemon-reload
# Pi ohne Echtzeituhr: Dienst erst nach dem Zeitabgleich starten (time-sync.target)
if [[ $DRY_RUN -eq 1 ]] || systemctl list-unit-files systemd-time-wait-sync.service >/dev/null 2>&1; then
  run systemctl enable systemd-time-wait-sync.service || warn "systemd-time-wait-sync konnte nicht aktiviert werden"
fi
run systemctl enable stoersucher.service
run systemctl restart stoersucher.service

# 7. Abschluss ------------------------------------------------------------------------
info "Fertig"
if [[ $DRY_RUN -eq 0 ]]; then
  sleep 3
  systemctl --no-pager --lines=0 status stoersucher.service || true
  if command -v hackrf_info >/dev/null 2>&1; then
    hackrf_info 2>/dev/null | grep -E "Found HackRF|Serial number" || warn "Kein HackRF gefunden – Gerät anstecken; der Dienst verbindet automatisch."
  fi
fi
ADDR="$( (hostname -I 2>/dev/null || true) | awk '{print $1}')"
echo
if [[ $NETWORK -eq 1 || -f "$CONF" && "$(grep -E '^host *= *"0\.0\.0\.0"' "$CONF" 2>/dev/null)" ]]; then
  echo "Weboberfläche:   http://${ADDR:-<adresse-des-pi>}:$PORT/"
  warn "Im Heimnetz erreichbar – bitte ein Passwort setzen (Oberfläche → Einstellungen → Netzwerk & Zugang) oder:"
  echo "  sudo -u $SVC_USER $PREFIX/.venv/bin/python -m stoersucher --config $CONF passwort"
  echo "  sudo systemctl restart stoersucher"
else
  echo "Weboberfläche:   http://localhost:$PORT/   (nur lokal; im Heimnetz: --netzwerk)"
fi
echo "Status:          systemctl status stoersucher"
echo "Protokoll:       journalctl -u stoersucher -f"
