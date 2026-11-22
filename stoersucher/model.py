"""Gemeinsame Datentypen: Frequenzachse, Sweep, Sweep-Einstellungen, Quellenstatus."""

from __future__ import annotations

import enum
import math
import time
from dataclasses import dataclass, field
from functools import cached_property

import numpy as np

# hackrf_sweep arbeitet mit fester Abtastrate von 20 MHz; je Zeile wird ein
# Viertel davon (5 MHz) ausgegeben.
HACKRF_SAMPLE_RATE_HZ = 20_000_000


def hackrf_bin_width(requested_hz: float) -> float:
    """Tatsächliche Bin-Breite, die hackrf_sweep für eine gewünschte Breite verwendet.

    Nachbildung der Logik aus hackrf_sweep.c: FFT-Größe = floor(20 MHz / Breite),
    danach so weit erhöht, bis (Größe + 4) durch 8 teilbar ist.
    Beispiel: 250 kHz -> FFT 84 -> 238 095,24 Hz.
    """
    fft_size = int(math.floor(HACKRF_SAMPLE_RATE_HZ / requested_hz))
    fft_size = max(fft_size, 4)
    while (fft_size + 4) % 8:
        fft_size += 1
    return HACKRF_SAMPLE_RATE_HZ / fft_size


@dataclass(frozen=True)
class FrequencyAxis:
    """Gleichmäßiges Frequenzraster. Bin i reicht von start + i·width bis start + (i+1)·width."""

    start_hz: float
    bin_width_hz: float
    num_bins: int

    @cached_property
    def centers_hz(self) -> np.ndarray:
        return self.start_hz + (np.arange(self.num_bins) + 0.5) * self.bin_width_hz

    @property
    def stop_hz(self) -> float:
        return self.start_hz + self.num_bins * self.bin_width_hz

    def index_of(self, freq_hz: float) -> int:
        """Index des Bins, der ``freq_hz`` enthält (auf den gültigen Bereich begrenzt)."""
        i = int((freq_hz - self.start_hz) // self.bin_width_hz)
        return min(max(i, 0), self.num_bins - 1)

    @classmethod
    def for_range(cls, f_min_hz: float, f_max_hz: float, bin_width_hz: float) -> "FrequencyAxis":
        # kleine Toleranz gegen Rundungsfehler (z. B. 100 MHz / 238095,24 Hz = 419,99999)
        n = int(math.floor((f_max_hz - f_min_hz) / bin_width_hz + 1e-3))
        return cls(float(f_min_hz), float(bin_width_hz), n)

    def to_dict(self) -> dict:
        return {"start_hz": self.start_hz, "bin_width_hz": self.bin_width_hz, "num_bins": self.num_bins}


@dataclass
class Sweep:
    """Ein vollständiger Durchlauf über den Frequenzbereich.

    ``levels_db`` sind relative Pegel in dB (nicht kalibriert), float32.
    ``timestamp`` ist Unix-Zeit in UTC (Sekunden).
    """

    timestamp: float
    axis: FrequencyAxis
    levels_db: np.ndarray
    seq: int = 0

    def __post_init__(self) -> None:
        if len(self.levels_db) != self.axis.num_bins:
            raise ValueError(f"Sweep hat {len(self.levels_db)} Werte, Achse erwartet {self.axis.num_bins}")


@dataclass(frozen=True)
class SweepSettings:
    """Empfangsparameter. Absichtlich ohne Feld für die Antennenspeisung (Bias-Tee):
    sie ist immer aus und nicht einschaltbar."""

    freq_min_mhz: int = 2400
    freq_max_mhz: int = 2500
    bin_width_hz: int = 250_000
    lna_gain_db: int = 16
    vga_gain_db: int = 20
    amp_enable: bool = False

    @classmethod
    def from_config(cls, sweep_cfg: dict) -> "SweepSettings":
        return cls(
            freq_min_mhz=int(sweep_cfg["freq_min_mhz"]),
            freq_max_mhz=int(sweep_cfg["freq_max_mhz"]),
            bin_width_hz=int(sweep_cfg["bin_width_hz"]),
            lna_gain_db=int(sweep_cfg["lna_gain_db"]),
            vga_gain_db=int(sweep_cfg["vga_gain_db"]),
            amp_enable=bool(sweep_cfg["amp_enable"]),
        )

    @property
    def gain_key(self) -> tuple[int, int, bool]:
        """Kennung der Verstärkung – ändert sie sich, muss die Grundlinie neu gelernt werden."""
        return (self.lna_gain_db, self.vga_gain_db, self.amp_enable)

    def expected_axis(self) -> FrequencyAxis:
        return FrequencyAxis.for_range(
            self.freq_min_mhz * 1e6, self.freq_max_mhz * 1e6, hackrf_bin_width(self.bin_width_hz)
        )


class SourceState(str, enum.Enum):
    STOPPED = "stopped"
    CONNECTING = "connecting"
    RUNNING = "running"
    ERROR = "error"


@dataclass
class SourceStatus:
    source_type: str
    state: SourceState = SourceState.STOPPED
    message: str = ""
    sweeps_per_second: float = 0.0
    sweep_count: int = 0
    dropped_sweeps: int = 0
    bad_lines: int = 0
    reconnects: int = 0
    last_sweep_at: float | None = None
    settings: SweepSettings = field(default_factory=SweepSettings)
    since: float = field(default_factory=time.time)
    #: Angaben zum Gerät, soweit die Quelle sie kennt (z. B. ESP32: Name, Port, Firmware)
    device: dict = field(default_factory=dict)

    @property
    def connected(self) -> bool:
        return self.state == SourceState.RUNNING

    def to_dict(self) -> dict:
        s = self.settings
        return {
            "source_type": self.source_type,
            "state": self.state.value,
            "connected": self.connected,
            "message": self.message,
            "sweeps_per_second": round(self.sweeps_per_second, 2),
            "sweep_count": self.sweep_count,
            "dropped_sweeps": self.dropped_sweeps,
            "bad_lines": self.bad_lines,
            "reconnects": self.reconnects,
            "last_sweep_at": self.last_sweep_at,
            "since": self.since,
            "device": self.device,
            "settings": {
                "freq_min_mhz": s.freq_min_mhz,
                "freq_max_mhz": s.freq_max_mhz,
                "bin_width_hz": s.bin_width_hz,
                "lna_gain_db": s.lna_gain_db,
                "vga_gain_db": s.vga_gain_db,
                "amp_enable": s.amp_enable,
                "antenna_power": False,  # immer aus
            },
        }
