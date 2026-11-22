"""Datenquellen. Import registriert alle eingebauten Quellen."""

from __future__ import annotations

from .base import SourceError, SweepSource, get_source_class, register_source, source_types
from .esp32_sdr import Esp32SdrSource
from .hackrf_sweep import HackRFSweepSource
from .replay import ReplaySource
from .simulator import SimulatorSource


def create_source(cfg) -> SweepSource:
    """Quelle gemäß ``[source] type`` aus der Konfiguration erzeugen."""
    cls = get_source_class(cfg["source"]["type"])
    return cls.from_config(cfg)  # type: ignore[attr-defined]


__all__ = [
    "SweepSource", "SourceError", "register_source", "source_types", "get_source_class", "create_source",
    "HackRFSweepSource", "Esp32SdrSource", "SimulatorSource", "ReplaySource",
]
