"""Programmablauf: Neustart auf Anforderung, systemd-Benachrichtigungen, Netzwerkadressen."""

from __future__ import annotations

import logging
import os
import socket
from typing import Callable

log = logging.getLogger(__name__)

_restart_requested = False
_shutdown: Callable[[], None] | None = None


def set_shutdown_callback(fn: Callable[[], None]) -> None:
    global _shutdown
    _shutdown = fn


def request_restart() -> bool:
    """Geordnet beenden und anschließend neu starten (siehe ``__main__.main``)."""
    global _restart_requested
    if _shutdown is None:
        return False
    _restart_requested = True
    log.info("Neustart angefordert")
    _shutdown()
    return True


def request_shutdown() -> bool:
    """Geordnet beenden (ohne Neustart)."""
    if _shutdown is None:
        return False
    log.info("Beenden angefordert")
    _shutdown()
    return True


def service_managed() -> bool:
    """Läuft das Programm als systemd-Dienst? (Dann startet systemd es nach dem Beenden neu.)"""
    return bool(os.environ.get("INVOCATION_ID"))


def restart_requested() -> bool:
    return _restart_requested


# --- systemd ----------------------------------------------------------------------------


def sd_notify(state: str) -> bool:
    """Nachricht an systemd senden (Type=notify, Watchdog). Ohne systemd wirkungslos."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return False
    if addr.startswith("@"):
        addr = "\0" + addr[1:]  # abstrakter Namensraum
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect(addr)
            s.sendall(state.encode())
        return True
    except OSError as exc:
        log.debug("sd_notify fehlgeschlagen: %s", exc)
        return False


def watchdog_interval() -> float | None:
    """Halbes Watchdog-Intervall in Sekunden, falls systemd eines vorgibt."""
    usec = os.environ.get("WATCHDOG_USEC")
    pid = os.environ.get("WATCHDOG_PID")
    if not usec or (pid and int(pid) != os.getpid()):
        return None
    return int(usec) / 1e6 / 2


# --- Netzwerk -----------------------------------------------------------------------------


def local_addresses() -> list[str]:
    """IPv4-Adressen dieses Rechners im lokalen Netz (für die Anzeige der Zugriffs-URL)."""
    addrs: set[str] = set()
    try:
        # verbindungsloser UDP-Socket: es wird nichts gesendet, nur die Route ermittelt
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            addrs.add(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addrs.add(str(info[4][0]))
    except OSError:
        pass
    return sorted(a for a in addrs if not a.startswith("127."))
