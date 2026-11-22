"""Legt „Störsucher.app“ auf dem Schreibtisch an (macOS).

Doppelklick auf das Symbol:
- startet den Störsucher (mit der eingestellten Quelle, z. B. HackRF oder ESP32-C5) im
  Hintergrund, falls er noch nicht läuft,
- öffnet die Oberfläche im Standardbrowser.

Aufbau: Das sichtbare Symbol enthält eine unsichtbare Hilfs-App
(``Contents/Resources/Störsucher-Dienst.app``, ohne Dock-Symbol), in der der Server läuft.
Sie wird mit ``open`` gestartet und ist damit für macOS eine eigenständige App. Seit
macOS 27 werden Prozesse, die ein App-Startskript direkt startet (auch mit ``nohup`` oder
in eigener Sitzung), beim Ende des Skripts mitbeendet – deshalb dieser Umweg. Es wird
nichts dauerhaft im System eingerichtet (kein Anmeldeobjekt, kein LaunchAgent).
Beenden: in der Oberfläche unter *Einstellungen → System → Programm beenden*.

Aufruf (aus dem Projektverzeichnis):

    .venv/bin/python tools/macos_app.py              # Symbol auf dem Schreibtisch
    .venv/bin/python tools/macos_app.py --ziel /Applications

Verwendet die Konfiguration ``stoersucher.toml`` im Projektverzeichnis; fehlt sie, wird sie
für den HackRF angelegt (Daten in ``data/``, Protokolle in ``logs/``).
"""

from __future__ import annotations

import argparse
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

import numpy as np

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from stoersucher import APP_NAME, __version__  # noqa: E402
from stoersucher import config as config_mod  # noqa: E402
from stoersucher.sources.hackrf_sweep import find_executable  # noqa: E402

BUNDLE_ID = "io.j-lab.stoersucher"

LAUNCHER = r"""#!/bin/bash
# Startet den Störsucher (falls noch nicht aktiv) und öffnet die Oberfläche.
PROJECT="__PROJECT__"
PY="$PROJECT/.venv/bin/python"
CONF="$PROJECT/stoersucher.toml"
LOG="$PROJECT/logs/start.log"

alert() {
  /usr/bin/osascript -e "display alert \"Störsucher\" message \"$1\" as critical" >/dev/null 2>&1
}

if [ ! -x "$PY" ]; then
  alert "Python-Umgebung nicht gefunden: $PY – Projekt verschoben? Symbol mit tools/macos_app.py neu anlegen."
  exit 1
fi
PORT=$("$PY" -c "import tomllib; print(tomllib.load(open('$CONF','rb')).get('web', {}).get('port', 8240))" 2>/dev/null || echo 8240)
URL="http://localhost:$PORT/"

running() { /usr/bin/curl -s --max-time 1 "${URL}api/version" | /usr/bin/grep -q '"version"'; }
# schnelle Prüfung für eine schon laufende Instanz (eine hängende nimmt Verbindungen an, antwortet aber nicht)
responds() { /usr/bin/curl -s --max-time 0.5 "${URL}api/version" | /usr/bin/grep -q '"version"'; }

# Läuft eine Instanz, die nicht antwortet (z. B. beim Beenden hängen geblieben)? Kurz warten –
# sie könnte gerade starten –, sonst beenden. Sonst würde macOS nur die hängende Hilfs-App
# aktivieren und kein neuer Server starten.
PIDS=$(/usr/bin/pgrep -f -- "-m stoersucher --config $CONF")
if [ -n "$PIDS" ] && ! responds; then
  for _ in $(seq 1 6); do
    responds && break
    sleep 0.25
  done
  if ! responds; then
    /bin/kill -TERM $PIDS 2>/dev/null
    for _ in $(seq 1 12); do
      /usr/bin/pgrep -f -- "-m stoersucher --config $CONF" >/dev/null || break
      sleep 0.25
    done
    /bin/kill -KILL $(/usr/bin/pgrep -f -- "-m stoersucher --config $CONF") 2>/dev/null
    sleep 1
  fi
fi

if ! running; then
  mkdir -p "$PROJECT/logs"
  # Server in der Hilfs-App starten: eigenständige App, läuft weiter, wenn dieses Skript endet
  # (direkt gestartete Kindprozesse beendet macOS 27 zusammen mit dem Startskript)
  DIENST="$(cd "$(dirname "$0")/.." && pwd)/Resources/Störsucher-Dienst.app"
  if ! /usr/bin/open -g "$DIENST"; then
    alert "Hilfs-App konnte nicht gestartet werden: $DIENST"
    exit 1
  fi
  for _ in $(seq 1 60); do
    running && break
    sleep 0.25
  done
  if ! running; then
    alert "Start fehlgeschlagen. Details: $LOG"
    exit 1
  fi
fi
[ -z "$STOERSUCHER_NO_BROWSER" ] && /usr/bin/open "$URL"
exit 0
"""

# Hilfs-App: führt den Server im Vordergrund aus und endet mit ihm (z. B. über ⏻)
SERVICE = r"""#!/bin/bash
PROJECT="__PROJECT__"
cd "$PROJECT" || exit 1
mkdir -p "$PROJECT/logs"
exec "$PROJECT/.venv/bin/python" -m stoersucher --config "$PROJECT/stoersucher.toml" --leise \
  > "$PROJECT/logs/start.log" 2>&1
"""

SERVICE_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Störsucher-Dienst</string>
  <key>CFBundleIdentifier</key><string>__BUNDLE_ID__.dienst</string>
  <key>CFBundleVersion</key><string>__VERSION__</string>
  <key>CFBundleShortVersionString</key><string>__VERSION__</string>
  <key>CFBundleExecutable</key><string>stoersucher-dienst</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSUIElement</key><true/>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
</dict>
</plist>
"""

INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Störsucher</string>
  <key>CFBundleDisplayName</key><string>Störsucher</string>
  <key>CFBundleIdentifier</key><string>__BUNDLE_ID__</string>
  <key>CFBundleVersion</key><string>__VERSION__</string>
  <key>CFBundleShortVersionString</key><string>__VERSION__</string>
  <key>CFBundleExecutable</key><string>stoersucher</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
"""


# --- Symbol (wie das Favicon: Spektrumlinie mit Spitze auf dunklem Grund) -----------------


def _segment_distance(px: np.ndarray, py: np.ndarray, a: tuple, b: tuple) -> np.ndarray:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    t = np.clip(((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy), 0, 1)
    return np.hypot(px - (ax + t * dx), py - (ay + t * dy))


def render_icon(size: int = 1024) -> np.ndarray:
    """RGBA-Bild (uint8) des Programmsymbols; Koordinaten wie im Favicon (64er Raster)."""
    s = size / 64.0
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) + 0.5
    img = np.zeros((size, size, 4), dtype=np.float32)

    def blend(mask: np.ndarray, rgb: tuple) -> None:
        a = np.clip(mask, 0, 1)[..., None]
        img[..., :3] = img[..., :3] * (1 - a) + np.array(rgb, np.float32) * a
        img[..., 3:] = np.maximum(img[..., 3:], a)

    # abgerundetes Quadrat (macOS-Raster: etwas Rand)
    m, r = 4 * s, 12 * s
    qx = np.clip(xx, m + r, size - m - r)
    qy = np.clip(yy, m + r, size - m - r)
    d = np.hypot(xx - qx, yy - qy) - r
    blend(0.5 - d, (15, 23, 42))
    # Spektrumlinie
    pts = [(6, 52), (14, 46), (20, 49), (26, 30), (30, 44), (34, 14), (38, 42), (42, 34), (48, 47), (58, 50)]
    pts = [(4 * s + x * s * 56 / 64, 4 * s + y * s * 56 / 64) for x, y in pts]
    dist = np.full((size, size), np.inf, dtype=np.float32)
    for a, b in zip(pts, pts[1:]):
        dist = np.minimum(dist, _segment_distance(xx, yy, a, b))
    blend(2.0 * s - dist + 0.5, (34, 211, 238))
    # Spitze
    cx, cy = pts[5]
    blend(4.4 * s - np.hypot(xx - cx, yy - cy) + 0.5, (249, 115, 22))
    out = np.empty((size, size, 4), dtype=np.uint8)
    out[..., :3] = np.clip(img[..., :3], 0, 255)
    out[..., 3] = np.clip(img[..., 3] * 255, 0, 255)   # Deckkraft 0..1 -> 0..255
    return out


def write_png(path: Path, rgba: np.ndarray) -> None:
    h, w, _ = rgba.shape
    raw = b"".join(b"\x00" + rgba[y].tobytes() for y in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def make_icns(target: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "icon_1024.png"
        write_png(base, render_icon(1024))
        iconset = Path(tmp) / "AppIcon.iconset"
        iconset.mkdir()
        for px in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                name = f"icon_{px}x{px}{'@2x' if scale == 2 else ''}.png"
                subprocess.run(["sips", "-z", str(px * scale), str(px * scale), str(base), "--out",
                                str(iconset / name)], check=True, capture_output=True)
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(target)], check=True)


# --- Konfiguration und App ------------------------------------------------------------------


def ensure_config() -> Path:
    conf = PROJECT / "stoersucher.toml"
    if conf.exists():
        print(f"Konfiguration vorhanden: {conf}")
        return conf
    cfg = config_mod.load(conf)  # legt Standardwerte an
    cfg.update({
        "source": {"type": "hackrf", "hackrf_sweep_path": find_executable("hackrf_sweep") or "hackrf_sweep"},
        "storage": {"data_dir": str(PROJECT / "data")},
        "logging": {"dir": str(PROJECT / "logs")},
    })
    cfg.save()
    print(f"Konfiguration angelegt: {conf} (Quelle: HackRF)")
    return conf


def build_app(dest_dir: Path) -> Path:
    app = dest_dir / f"{APP_NAME.split(' ')[0]}.app"   # „Störsucher.app“
    if app.exists():
        shutil.rmtree(app)
    macos = app / "Contents" / "MacOS"
    res = app / "Contents" / "Resources"
    macos.mkdir(parents=True)
    res.mkdir(parents=True)
    launcher = macos / "stoersucher"
    launcher.write_text(LAUNCHER.replace("__PROJECT__", str(PROJECT)), encoding="utf-8")
    launcher.chmod(0o755)
    (app / "Contents" / "Info.plist").write_text(
        INFO_PLIST.replace("__BUNDLE_ID__", BUNDLE_ID).replace("__VERSION__", __version__), encoding="utf-8")
    make_icns(res / "AppIcon.icns")
    # Hilfs-App für den Server (ohne Dock-Symbol)
    service = res / "Störsucher-Dienst.app" / "Contents"
    (service / "MacOS").mkdir(parents=True)
    script = service / "MacOS" / "stoersucher-dienst"
    script.write_text(SERVICE.replace("__PROJECT__", str(PROJECT)), encoding="utf-8")
    script.chmod(0o755)
    (service / "Info.plist").write_text(
        SERVICE_PLIST.replace("__BUNDLE_ID__", BUNDLE_ID).replace("__VERSION__", __version__), encoding="utf-8")
    subprocess.run(["touch", str(app)], check=False)  # Finder aktualisiert das Symbol
    return app


def main() -> int:
    if sys.platform != "darwin":
        print("Dieses Werkzeug ist für macOS.", file=sys.stderr)
        return 1
    ap = argparse.ArgumentParser(description="Störsucher.app mit Symbol anlegen")
    ap.add_argument("--ziel", default=str(Path.home() / "Desktop"), help="Zielordner (Standard: Schreibtisch)")
    args = ap.parse_args()
    ensure_config()
    app = build_app(Path(args.ziel).expanduser())
    print(f"Angelegt: {app}")
    print("Doppelklick startet den Störsucher mit der eingestellten Quelle und öffnet die Oberfläche.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
