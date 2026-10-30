"""Kommandozeile: ``python -m stoersucher``.

Standard: Webserver mit Live-Oberfläche starten.
``--dump``: Sweeps einer Quelle nur auf der Konsole ausgeben (ohne Webserver).
``passwort``: Passwort für den Zugangsschutz setzen (``--entfernen`` zum Abschalten).
``token``: neuen API-Token erzeugen (``--entfernen`` zum Widerrufen).
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import os
import signal
import sys
import threading
import time
from datetime import datetime

import numpy as np

from . import APP_NAME, __version__
from . import config as config_mod
from . import lifecycle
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
    ap.add_argument("--leise", action="store_true",
                    help="Konsole nur Warnungen/Fehler (z. B. beim Start per Desktop-Symbol)")
    ap.add_argument("befehl", nargs="?", choices=["passwort", "token"],
                    help="passwort: Zugangspasswort setzen · token: API-Token erzeugen")
    ap.add_argument("--entfernen", action="store_true", help="mit passwort/token: Schutz entfernen")
    return ap


def run_admin(cfg: config_mod.Config, command: str, remove: bool) -> int:
    """Passwort/Token in der Konfigurationsdatei verwalten (läuft ohne Webserver)."""
    from .auth import check_password_rules, hash_password, hash_token, new_token
    if cfg.path is None:
        print("Keine Konfigurationsdatei angegeben.", file=sys.stderr)
        return 2
    web = cfg.data["web"]
    if command == "passwort":
        if remove:
            web["password_hash"] = ""
            print("Passwortschutz entfernt.")
        else:
            pw = getpass.getpass("Neues Passwort: ")
            err = check_password_rules(pw)
            if err:
                print(err, file=sys.stderr)
                return 2
            if getpass.getpass("Wiederholen: ") != pw:
                print("Die Eingaben stimmen nicht überein.", file=sys.stderr)
                return 2
            web["password_hash"] = hash_password(pw)
            print("Passwort gesetzt.")
    else:
        if remove:
            web["api_token_hash"] = ""
            print("API-Token widerrufen.")
        else:
            token = new_token()
            web["api_token_hash"] = hash_token(token)
            print("Neuer API-Token (wird nur jetzt angezeigt):")
            print(token)
    cfg.save()
    print(f"Gespeichert in {cfg.path}. Ein bereits laufendes Programm übernimmt die Änderung erst nach einem Neustart.")
    return 0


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
    if args.befehl:
        # Verwaltungsbefehle: nur Konsolenausgabe (kein Schreibzugriff auf das Log-Verzeichnis nötig)
        setup_logging("WARNING", None)
        return run_admin(cfg, args.befehl, args.entfernen)
    lc = cfg["logging"]
    setup_logging(lc["level"], None if args.no_log_file else lc["dir"], lc["format"], lc["max_bytes"], lc["backup_count"],
                  console_level="WARNING" if args.leise else None)
    try:
        apply_overrides(cfg, args)
    except config_mod.ConfigError as exc:
        print(f"Ungültige Option: {exc}", file=sys.stderr)
        return 2
    log.info("Start", extra={"version": __version__, "source": cfg["source"]["type"]})

    try:
        if args.dump:
            return asyncio.run(run_dump(cfg, args.count, args.interval))
        rc = asyncio.run(run_web(cfg))
    except KeyboardInterrupt:
        return 0
    if lifecycle.restart_requested():
        # geordnet beendet – jetzt mit denselben Argumenten neu starten
        log.info("Starte neu")
        os.execv(sys.executable, [sys.executable, "-m", "stoersucher", *sys.argv[1:]])
    return rc


async def run_web(cfg: config_mod.Config) -> int:
    from .engine import Engine
    from .web.server import run_server

    engine = Engine(cfg)
    task = asyncio.create_task(run_server(engine, cfg["web"]["host"], cfg["web"]["port"]))
    timer: threading.Timer | None = None

    def begin_shutdown() -> None:
        """Geordnet beenden – mit Notbremse: hängt das Herunterfahren, wird hart beendet
        (eigener Thread, wirkt auch, wenn die Ereignisschleife festhängt)."""
        nonlocal timer
        if timer is None:
            timer = threading.Timer(SHUTDOWN_GRACE_S, _force_exit)
            timer.daemon = True
            timer.start()
        task.cancel()

    lifecycle.set_shutdown_callback(begin_shutdown)
    loop = asyncio.get_running_loop()
    if sys.platform != "win32":
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, begin_shutdown)
        # Diagnose: „kill -USR1 <pid>“ schreibt den Stand aller asyncio-Aufgaben ins Protokoll
        loop.add_signal_handler(signal.SIGUSR1, _dump_tasks)
    watchdog = None
    interval = lifecycle.watchdog_interval()
    if interval:
        async def _watchdog() -> None:
            # beweist systemd, dass die Ereignisschleife läuft (Hardwarefehler behandelt die Quelle selbst)
            while True:
                lifecycle.sd_notify("WATCHDOG=1")
                await asyncio.sleep(interval)
        watchdog = asyncio.create_task(_watchdog())
    try:
        await task
    except asyncio.CancelledError:
        pass
    except OSError as exc:
        print(f"Webserver konnte nicht starten: {exc}", file=sys.stderr)
        return 1
    finally:
        if watchdog:
            watchdog.cancel()
        if timer is not None:
            timer.cancel()
    log.info("Beendet")
    return 0


def _dump_tasks() -> None:
    import io
    out = io.StringIO()
    tasks = asyncio.all_tasks()
    out.write(f"{len(tasks)} laufende Aufgaben:\n")
    for t in tasks:
        out.write(f"--- {t.get_name()} ({'fertig' if t.done() else 'wartet'})\n")
        t.print_stack(file=out)
    log.warning("Diagnose (SIGUSR1):\n%s", out.getvalue())


# Höchstdauer für geordnetes Herunterfahren (systemd: TimeoutStopSec=20)
SHUTDOWN_GRACE_S = 15.0


def _force_exit() -> None:
    log.critical("Herunterfahren hängt seit %.0f s – Programm wird hart beendet "
                 "(Datenbank im WAL-Modus bleibt konsistent)", SHUTDOWN_GRACE_S)
    logging.shutdown()
    os._exit(1)


if __name__ == "__main__":
    sys.exit(main())
