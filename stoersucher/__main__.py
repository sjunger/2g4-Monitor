"""Kommandozeile: ``python -m stoersucher``.

Standard: Webserver mit Live-Oberfläche starten.
``--dump``: Sweeps einer Quelle nur auf der Konsole ausgeben (ohne Webserver).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
import time
from datetime import datetime

import numpy as np

from . import APP_NAME, __version__
from . import config as config_mod
from .logging_setup import setup_logging
from .model import Sweep
from .sources import SourceError, create_source, source_types

log = logging.getLogger("stoersucher")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="stoersucher", description=f"{APP_NAME} – nur Empfang")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("-c", "--config", default="stoersucher.toml", help="Konfigurationsdatei (TOML)")
    ap.add_argument("--source", choices=source_types(), help="Quelle (überschreibt Konfiguration)")
    ap.add_argument("--file", help="Aufzeichnung für --source replay")
    ap.add_argument("--speed", type=float, help="Abspieltempo für replay (0 = ohne Pause)")
    ap.add_argument("--interferer", choices=["microwave", "carrier", "wideband", "none"],
                    help="Störer im Simulator zuschalten")
    ap.add_argument("--host", help="Adresse des Webservers (z. B. 0.0.0.0 für das Heimnetz)")
    ap.add_argument("--port", type=int, help="Port des Webservers")
    ap.add_argument("--dump", action="store_true", help="nur Sweeps auf der Konsole ausgeben, kein Webserver")
    ap.add_argument("--count", type=int, default=0, help="nach N Sweeps beenden (0 = unbegrenzt)")
    ap.add_argument("--interval", type=float, default=1.0, help="Ausgabeintervall in Sekunden für --dump")
    ap.add_argument("--no-log-file", action="store_true", help="nur auf die Konsole protokollieren")
    return ap


def apply_overrides(cfg: config_mod.Config, args: argparse.Namespace) -> None:
    changes: dict[str, dict] = {}
    if args.source:
        changes.setdefault("source", {})["type"] = args.source
    if args.file:
        changes.setdefault("source", {})["replay_file"] = args.file
        changes["source"].setdefault("type", "replay")
    if args.speed is not None:
        changes.setdefault("source", {})["replay_speed"] = args.speed
    if args.host:
        changes.setdefault("web", {})["host"] = args.host
    if args.port:
        changes.setdefault("web", {})["port"] = args.port
    if args.interferer:
        changes.setdefault("simulator", {})["interferer"] = "" if args.interferer == "none" else args.interferer
    if changes:
        # nur für diesen Lauf: Pfad entfernen, damit Kommandozeilenwerte nicht gespeichert werden
        cfg.update(changes)
        cfg.path = None


def format_sweep(sweep: Sweep, sps: float, n_peaks: int = 3) -> str:
    """Kurzzusammenfassung eines Sweeps für die Konsole (Pegel relativ in dB)."""
    lv = sweep.levels_db
    f = sweep.axis.centers_hz / 1e6
    floor = float(np.median(lv))
    # Spitzen: lokale Maxima, mindestens 1 MHz Abstand
    order = np.argsort(lv)[::-1]
    min_sep = max(1, int(1e6 / sweep.axis.bin_width_hz))
    peaks: list[int] = []
    for i in order:
        if all(abs(i - j) >= min_sep for j in peaks):
            peaks.append(int(i))
        if len(peaks) >= n_peaks:
            break
    ts = datetime.fromtimestamp(sweep.timestamp).strftime("%H:%M:%S.%f")[:-3]
    peak_s = "  ".join(f"{f[i]:8.3f} MHz {lv[i]:6.1f} dB" for i in peaks)
    return (f"{ts}  #{sweep.seq:<6} {sps:5.1f}/s  Boden {floor:6.1f} dB  "
            f"Max {float(lv.max()):6.1f} dB  Spitzen: {peak_s}")


async def run_dump(cfg: config_mod.Config, count: int, interval: float) -> int:
    source = create_source(cfg)
    axis_logged = False
    n = 0
    last_print = 0.0
    loop = asyncio.get_running_loop()
    stop_requested = asyncio.Event()

    def _request_stop() -> None:
        stop_requested.set()
        asyncio.ensure_future(source.stop())

    if sys.platform != "win32":
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _request_stop)

    print(f"{APP_NAME} {__version__} – Quelle: {source.source_type}  (Pegel relativ in dB, Strg+C beendet)")
    try:
        async for sweep in source.stream():
            n += 1
            if not axis_logged:
                a = sweep.axis
                print(f"Raster: {a.start_hz / 1e6:.3f}–{a.stop_hz / 1e6:.3f} MHz, "
                      f"{a.num_bins} Bins à {a.bin_width_hz / 1e3:.3f} kHz")
                axis_logged = True
            now = time.monotonic()
            if now - last_print >= interval:
                print(format_sweep(sweep, source.status.sweeps_per_second), flush=True)
                last_print = now
            if count and n >= count:
                await source.stop()
                break
    except SourceError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1
    st = source.status
    print(f"Ende: {st.sweep_count} Sweeps, {st.dropped_sweeps} unvollständig verworfen, "
          f"{st.bad_lines} defekte Zeilen, Status: {st.state.value} {st.message}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg = config_mod.load(args.config)
    except (config_mod.ConfigError, OSError) as exc:
        print(f"Konfigurationsfehler: {exc}", file=sys.stderr)
        return 2
    lc = cfg["logging"]
    setup_logging(lc["level"], None if args.no_log_file else lc["dir"], lc["format"], lc["max_bytes"], lc["backup_count"])
    try:
        apply_overrides(cfg, args)
    except config_mod.ConfigError as exc:
        print(f"Ungültige Option: {exc}", file=sys.stderr)
        return 2
    log.info("Start", extra={"version": __version__, "source": cfg["source"]["type"]})

    try:
        if args.dump:
            return asyncio.run(run_dump(cfg, args.count, args.interval))
        return asyncio.run(run_web(cfg))
    except KeyboardInterrupt:
        return 0


async def run_web(cfg: config_mod.Config) -> int:
    from .engine import Engine
    from .web.server import run_server

    engine = Engine(cfg)
    task = asyncio.create_task(run_server(engine, cfg["web"]["host"], cfg["web"]["port"]))
    loop = asyncio.get_running_loop()
    if sys.platform != "win32":
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        pass
    except OSError as exc:
        print(f"Webserver konnte nicht starten: {exc}", file=sys.stderr)
        return 1
    log.info("Beendet")
    return 0


if __name__ == "__main__":
    sys.exit(main())
