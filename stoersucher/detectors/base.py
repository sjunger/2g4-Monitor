"""Detektor- und Klassifizierer-Schnittstelle (Plugin-System).

- Ein **Detektor** bekommt jeden Sweep samt Kontext (Grundlinie, Ausschlussmaske,
  Parameter) und meldet Ereignisse: begonnen, aktualisiert, beendet.
  Der Schwellwert-Detektor (Stufe 2) ist der erste Detektor.
- Ein **Klassifizierer** (Stufe 3) ergänzt ein beendetes Ereignis um eine Vermutung zum
  Signaltyp mit Konfidenz (:class:`Guess`). Ergebnisse sind immer als Vermutung zu
  kennzeichnen.

Neuen Detektor hinzufügen::

    @register_detector("mein_detektor")
    class MeinDetektor(Detector):
        def on_sweep(self, sweep, ctx):
            ...
            return [EventUpdate("started", event)]

    # Konfiguration: [monitor] detectors = ["schwelle", "mein_detektor"]

Neuen Klassifizierer hinzufügen::

    @register_classifier("mikrowelle")
    class Mikrowelle(Classifier):
        def classify(self, event, ctx):
            if 2440e6 <= event.f_center_hz <= 2470e6 and event.bandwidth_hz > 10e6:
                return Guess("Mikrowelle", 0.6, "breit um 2450 MHz")
            return None

    # Konfiguration: [monitor] classifiers = ["mikrowelle"]
"""

from __future__ import annotations

import abc
import itertools
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from ..bands import non_eu_label
from ..model import FrequencyAxis, Sweep

_event_ids = itertools.count(1)


def set_next_event_id(n: int) -> None:
    """Nächste Ereignis-Nummer festlegen (beim Start: höchste Nummer in der Datenbank + 1)."""
    global _event_ids
    _event_ids = itertools.count(max(1, int(n)))


@dataclass
class Guess:
    """Vermutung zum Signaltyp (Stufe 3)."""

    signal_type: str
    confidence: float  # 0..1
    detail: str = ""
    classifier: str = ""

    def to_dict(self) -> dict:
        return {"signal_type": self.signal_type, "confidence": round(self.confidence, 2),
                "detail": self.detail, "classifier": self.classifier}


@dataclass
class Event:
    """Ein erkanntes Ereignis. Pegel sind relative dB (unkalibriert)."""

    detector: str
    start: float                 # Unix-Zeit UTC
    f_low_hz: float
    f_high_hz: float
    end: float | None = None     # None, solange aktiv
    last_seen: float = 0.0
    peak_db: float = -999.0      # höchster Pegel im Bereich
    peak_excess_db: float = 0.0  # höchste Überschreitung der Grundlinie
    peak_ts: float = 0.0
    mean_excess_db: float = 0.0  # mittlerer Pegel über der Grundlinie
    duty_cycle: float = 0.0      # Anteil der Sweeps mit Überschreitung (0..1)
    snapshot_levels: np.ndarray | None = None    # Spektrum zum Spitzenzeitpunkt
    snapshot_baseline: np.ndarray | None = None  # Grundlinie zum Spitzenzeitpunkt
    snapshot_axis: FrequencyAxis | None = None
    gain: tuple = (0, 0, False)
    threshold_db: float = 0.0
    guesses: list[Guess] = field(default_factory=list)
    merged_into: int | None = None  # in ein älteres Ereignis aufgegangen
    id: int = field(default_factory=lambda: next(_event_ids))

    @property
    def active(self) -> bool:
        return self.end is None

    @property
    def duration_s(self) -> float:
        return (self.end if self.end is not None else self.last_seen) - self.start

    @property
    def f_center_hz(self) -> float:
        return (self.f_low_hz + self.f_high_hz) / 2

    @property
    def bandwidth_hz(self) -> float:
        return self.f_high_hz - self.f_low_hz

    def to_dict(self, snapshot: bool = False) -> dict:
        d = {
            "id": self.id, "detector": self.detector, "active": self.active,
            "start": self.start, "end": self.end, "last_seen": self.last_seen,
            "duration_s": round(self.duration_s, 2),
            "f_low_mhz": round(self.f_low_hz / 1e6, 4), "f_high_mhz": round(self.f_high_hz / 1e6, 4),
            "f_center_mhz": round(self.f_center_hz / 1e6, 4), "bandwidth_mhz": round(self.bandwidth_hz / 1e6, 4),
            "peak_db": round(self.peak_db, 1), "peak_excess_db": round(self.peak_excess_db, 1),
            "peak_ts": self.peak_ts, "mean_excess_db": round(self.mean_excess_db, 1),
            "duty_cycle": round(self.duty_cycle, 3),
            "gain": {"lna_gain_db": self.gain[0], "vga_gain_db": self.gain[1], "amp_enable": bool(self.gain[2])},
            "threshold_db": self.threshold_db,
            "guesses": [g.to_dict() for g in self.guesses],
            "merged_into": self.merged_into,
            "non_eu": non_eu_label(self.f_low_hz / 1e6, self.f_high_hz / 1e6),
        }
        if snapshot and self.snapshot_levels is not None and self.snapshot_axis is not None:
            d["snapshot"] = {
                "axis": self.snapshot_axis.to_dict(),
                "levels": [round(float(v), 1) for v in self.snapshot_levels],
                "baseline": ([round(float(v), 1) for v in self.snapshot_baseline]
                             if self.snapshot_baseline is not None else None),
            }
        return d


@dataclass
class EventUpdate:
    #: "merged": Ereignis ist in einem älteren aufgegangen und wird verworfen
    kind: Literal["started", "updated", "ended", "merged"]
    event: Event


@dataclass
class DetectorContext:
    """Was ein Detektor zur Auswertung bekommt."""

    axis: FrequencyAxis
    baseline: np.ndarray            # Grundlinie je Bin (dB)
    excluded: np.ndarray            # bool je Bin: Ausschlussbereich
    params: dict                    # Abschnitt [monitor] der Konfiguration
    gain: tuple = (0, 0, False)


class Detector(abc.ABC):
    name: str = "abstract"

    def __init__(self, params: dict):
        self.params = params

    @abc.abstractmethod
    def on_sweep(self, sweep: Sweep, ctx: DetectorContext) -> list[EventUpdate]:
        """Sweep auswerten und Ereignis-Änderungen melden."""

    def busy_mask(self, num_bins: int) -> np.ndarray:
        """Bins, in denen gerade etwas Auffälliges läuft (für die Grundlinie)."""
        return np.zeros(num_bins, dtype=bool)

    def reset(self) -> list[EventUpdate]:
        """Zustand verwerfen (z. B. neue Lernphase). Gibt ggf. beendete Ereignisse zurück."""
        return []


class Classifier(abc.ABC):
    name: str = "abstract"

    def __init__(self, params: dict):
        self.params = params

    @abc.abstractmethod
    def classify(self, event: Event, ctx: DetectorContext) -> Guess | None:
        """Vermutung zum Signaltyp oder ``None``."""


_DETECTORS: dict[str, type[Detector]] = {}
_CLASSIFIERS: dict[str, type[Classifier]] = {}


def register_detector(name: str):
    def deco(cls: type[Detector]) -> type[Detector]:
        cls.name = name
        _DETECTORS[name] = cls
        return cls
    return deco


def register_classifier(name: str):
    def deco(cls: type[Classifier]) -> type[Classifier]:
        cls.name = name
        _CLASSIFIERS[name] = cls
        return cls
    return deco


def detector_names() -> list[str]:
    return sorted(_DETECTORS)


def classifier_names() -> list[str]:
    return sorted(_CLASSIFIERS)


def create_detector(name: str, params: dict) -> Detector:
    if name not in _DETECTORS:
        raise ValueError(f"Unbekannter Detektor: {name} (verfügbar: {', '.join(detector_names())})")
    return _DETECTORS[name](params)


def create_classifier(name: str, params: dict) -> Classifier:
    if name not in _CLASSIFIERS:
        raise ValueError(f"Unbekannter Klassifizierer: {name} (verfügbar: {', '.join(classifier_names()) or '–'})")
    return _CLASSIFIERS[name](params)
