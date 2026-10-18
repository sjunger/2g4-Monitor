"""Zeitzonen-Hilfen. Intern wird immer mit Unix-Zeit (UTC) gerechnet; für Anzeige,
CSV-Export und Tageszeit-Statistik wird nach Europe/Berlin umgerechnet."""

from __future__ import annotations

import logging
from datetime import datetime, timezone, tzinfo

log = logging.getLogger(__name__)

TZ_NAME = "Europe/Berlin"


def _load_tz() -> tzinfo:
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(TZ_NAME)
    except Exception:  # z. B. Windows ohne tzdata
        log.warning("Zeitzone %s nicht verfügbar – verwende lokale Zeit des Rechners", TZ_NAME)
        return datetime.now().astimezone().tzinfo or timezone.utc


LOCAL_TZ = _load_tz()


def to_local(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, LOCAL_TZ)


def fmt_local(ts: float | None) -> str:
    return "" if ts is None else to_local(ts).strftime("%d.%m.%Y %H:%M:%S")


def fmt_utc_iso(ts: float | None) -> str:
    return "" if ts is None else datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
