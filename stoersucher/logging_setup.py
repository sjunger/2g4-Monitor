"""Strukturierte Protokollierung mit Rotation.

Format "text": ``2026-10-18T13:22:06Z INFO quelle msg key=value …``
Format "json": eine JSON-Zeile je Eintrag. Zeitstempel immer in UTC.
Zusatzfelder werden über ``log.info("…", extra={"key": value})`` übergeben.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import time
from pathlib import Path

# Attribute, die jeder LogRecord hat – alles andere gilt als Zusatzfeld.
_STD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime", "taskName"}


def _extras(record: logging.LogRecord) -> dict:
    return {k: v for k, v in vars(record).items() if k not in _STD_ATTRS}


def _utc(record: logging.LogRecord) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z"


class KeyValueFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        parts = [_utc(record), f"{record.levelname:<7}", record.name, record.getMessage()]
        for k, v in _extras(record).items():
            s = str(v)
            parts.append(f'{k}="{s}"' if " " in s else f"{k}={s}")
        line = " ".join(parts)
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": _utc(record),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            **{k: (v if isinstance(v, (int, float, bool, str, type(None))) else str(v)) for k, v in _extras(record).items()},
        }
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def setup_logging(level: str = "INFO", log_dir: str | None = "logs", fmt: str = "text",
                  max_bytes: int = 5_000_000, backup_count: int = 5, console_level: str | None = None) -> None:
    formatter: logging.Formatter = JsonFormatter() if fmt == "json" else KeyValueFormatter()
    root = logging.getLogger()
    root.setLevel(level.upper())
    for h in list(root.handlers):
        root.removeHandler(h)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    if console_level:
        console.setLevel(console_level.upper())
    root.addHandler(console)

    if log_dir:
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            Path(log_dir) / "stoersucher.log", maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
        )
        fh.setFormatter(formatter)
        root.addHandler(fh)

    # aiohttp-Zugriffslog ist sehr gesprächig
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
