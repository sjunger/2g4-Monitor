"""Simulator-Quelle: erzeugt realistische Sweeps ohne Hardware.

Bestandteile:
- Rauschteppich mit leichter Welligkeit je 20-MHz-Abschnitt (wie beim HackRF)
- WLAN-Blöcke (20 MHz, flach mit Flanken), zeitweise aktiv; Kanäle 1–14 (2,4 GHz) und ab 36 (5 GHz)
- Bluetooth Classic (Frequenzsprünge auf 79 Kanälen) und BLE-Advertising
- zuschaltbarer Störer:
    * ``microwave`` – breiter Buckel ca. 2440–2470 MHz, wandernde Mitte, 50-Hz-Takt
    * ``carrier``   – schmaler Dauerträger (z. B. analoge Funkkamera)
    * ``wideband``  – breitbandige Rauschanhebung (z. B. USB 3, Netzteil)
    * ``video58``   – analoge Funkkamera 5,8 GHz (Dauersender bei 5800 MHz)

Der Störer kann zur Laufzeit über :meth:`SimulatorSource.set_interferer` umgeschaltet
und zeitweise (an/aus-Zyklus) betrieben werden.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import AsyncIterator

import numpy as np

from ..model import FrequencyAxis, Sweep, SweepSettings
from .base import SweepSource, register_source

INTERFERER_TYPES = ("", "microwave", "carrier", "wideband", "video58")


def wifi_center_mhz(channel: int) -> float:
    """Mittenfrequenz eines WLAN-Kanals: 1–14 im 2,4-GHz-Band, ab 32 im 5-GHz-Band."""
    if channel == 14:
        return 2484.0
    if channel <= 13:
        return 2412.0 + 5 * (channel - 1)
    return 5000.0 + 5 * channel


@dataclass
class SimulatorParams:
    sweeps_per_second: float = 20.0
    noise_floor_db: float = -75.0
    noise_std_db: float = 3.0
    wifi_channels: list[int] = field(default_factory=lambda: [1, 6, 11, 36, 100])
    wifi_duty: float = 0.2  # Anteil der Sweeps mit WLAN-Aktivität je Kanal
    wifi_level_db: float = -50.0
    bluetooth: bool = True
    interferer: str = ""
    carrier_freq_mhz: float = 2437.5
    interferer_on_s: float = 0.0
    interferer_off_s: float = 0.0
    seed: int = 0


class SweepGenerator:
    """Erzeugt einzelne Sweeps für eine Frequenzachse – deterministisch bei festem Seed.

    Getrennt von der Quelle, damit Tests ohne asyncio und ohne Echtzeit auskommen.
    """

    def __init__(self, axis: FrequencyAxis, params: SimulatorParams, settings: SweepSettings | None = None):
        self.axis = axis
        self.p = params
        self.rng = np.random.default_rng(params.seed or None)
        self.f_mhz = axis.centers_hz / 1e6
        # Verstärkung verschiebt alle Pegel (grob wie beim echten Gerät)
        s = settings or SweepSettings()
        self.gain_offset = (s.lna_gain_db - 16) + (s.vga_gain_db - 20) + (11 if s.amp_enable else 0)
        # feste Welligkeit je 20-MHz-Abschnitt (Filterverlauf des HackRF)
        phase = ((axis.centers_hz - axis.start_hz) % 20e6) / 20e6
        self.ripple = (1.5 * np.cos(2 * np.pi * phase)).astype(np.float32)
        self._bt_active: dict[int, int] = {}

    # --- Signalformen --------------------------------------------------------

    def _block(self, f_center: float, width: float, edge: float) -> np.ndarray:
        """Flacher Block mit weichen Flanken (Breite und Flanken in MHz), Werte 0..1."""
        d = np.abs(self.f_mhz - f_center) - width / 2
        return np.clip(1 - d / edge, 0, 1) if edge > 0 else (d <= 0).astype(float)

    @staticmethod
    def _add_power(levels: np.ndarray, signal_db: np.ndarray, mask: np.ndarray) -> None:
        """Leistung addieren (nicht dB-Werte), nur wo ``mask`` > 0."""
        sel = mask > 0
        if not sel.any():
            return
        lin = 10 ** (levels[sel] / 10) + 10 ** (signal_db[sel] / 10)
        levels[sel] = 10 * np.log10(lin)

    def interferer_active(self, t: float) -> bool:
        if not self.p.interferer:
            return False
        on, off = self.p.interferer_on_s, self.p.interferer_off_s
        if on <= 0 or off <= 0:
            return True
        return (t % (on + off)) < on

    def generate(self, t: float) -> np.ndarray:
        p = self.p
        n = self.axis.num_bins
        levels = (p.noise_floor_db + self.gain_offset + self.ripple
                  + self.rng.normal(0, p.noise_std_db, n)).astype(np.float64)

        # WLAN: jeder Kanal mit eigener Aktivität, Pegel schwankt je Burst
        lo, hi = self.f_mhz[0] - 15, self.f_mhz[-1] + 15
        for ch in p.wifi_channels:
            if not lo <= wifi_center_mhz(ch) <= hi:
                continue  # Kanal liegt außerhalb des gemessenen Bereichs
            if self.rng.random() < p.wifi_duty:
                shape = self._block(wifi_center_mhz(ch), 16.6, 1.5)
                lvl = p.wifi_level_db + self.gain_offset + self.rng.normal(0, 4)
                sig = lvl + 10 * np.log10(np.maximum(shape, 1e-6)) + self.rng.normal(0, 1.5, n)
                self._add_power(levels, sig, shape)

        if p.bluetooth:
            # Bluetooth Classic: einige Sprünge je Sweep, 1 MHz breit
            for _ in range(self.rng.poisson(3)):
                k = int(self.rng.integers(0, 79))
                shape = self._block(2402 + k, 0.8, 0.3)
                lvl = -60 + self.gain_offset + self.rng.normal(0, 4)
                self._add_power(levels, np.full(n, lvl), shape)
            # BLE-Advertising: gelegentlich auf 37/38/39
            if self.rng.random() < 0.2:
                for f in (2402, 2426, 2480):
                    shape = self._block(f, 1.5, 0.5)
                    lvl = -62 + self.gain_offset + self.rng.normal(0, 3)
                    self._add_power(levels, np.full(n, lvl), shape)

        if self.interferer_active(t):
            kind = p.interferer
            if kind == "microwave":
                # Magnetron: 50-Hz-Takt -> etwa jeder zweite Sweep, Mitte wandert
                if self.rng.random() < 0.55:
                    center = 2455 + 8 * np.sin(2 * np.pi * t / 7.0) + self.rng.normal(0, 2)
                    shape = self._block(center, 18, 6)
                    lvl = -38 + self.gain_offset + self.rng.normal(0, 3)
                    sig = lvl + 10 * np.log10(np.maximum(shape, 1e-6)) + self.rng.normal(0, 2, n)
                    self._add_power(levels, sig, shape)
            elif kind == "carrier":
                shape = self._block(p.carrier_freq_mhz, 0.05, 0.15)
                self._add_power(levels, np.full(n, -35 + self.gain_offset + self.rng.normal(0, 0.5)), shape)
            elif kind == "wideband":
                levels += 7 + 2 * np.sin(2 * np.pi * (self.f_mhz - 2400) / 60)
            elif kind == "video58":
                # analoge Funkkamera 5,8 GHz (Band F4, 5800 MHz): Dauersender, ca. 12 MHz breit
                shape = self._block(5800, 10, 3)
                lvl = -42 + self.gain_offset + self.rng.normal(0, 1)
                sig = lvl + 10 * np.log10(np.maximum(shape, 1e-6)) + self.rng.normal(0, 1, n)
                self._add_power(levels, sig, shape)

        return levels.astype(np.float32)


@register_source("simulator")
class SimulatorSource(SweepSource):
    """Liefert simulierte Sweeps in Echtzeit (oder so schnell wie möglich)."""

    def __init__(self, settings: SweepSettings, params: SimulatorParams | None = None, realtime: bool = True,
                 start_time: float | None = None):
        super().__init__(settings)
        self.params = params or SimulatorParams()
        self.realtime = realtime
        self.start_time = start_time
        self._generator: SweepGenerator | None = None

    @classmethod
    def from_config(cls, cfg) -> "SimulatorSource":
        s = cfg["simulator"]
        params = SimulatorParams(
            sweeps_per_second=s["sweeps_per_second"], noise_floor_db=s["noise_floor_db"],
            wifi_channels=list(s["wifi_channels"]), bluetooth=s["bluetooth"], interferer=s["interferer"],
            carrier_freq_mhz=s["carrier_freq_mhz"], interferer_on_s=s["interferer_on_s"],
            interferer_off_s=s["interferer_off_s"], seed=s["seed"],
        )
        return cls(SweepSettings.from_config(cfg["sweep"]), params)

    def set_interferer(self, kind: str) -> None:
        """Störer zur Laufzeit umschalten ("" = aus)."""
        if kind not in INTERFERER_TYPES:
            raise ValueError(f"Unbekannter Störer: {kind}")
        self.params.interferer = kind

    async def _generate(self) -> AsyncIterator[Sweep]:
        axis = self.settings.expected_axis()
        self._generator = gen = SweepGenerator(axis, self.params, self.settings)
        interval = 1.0 / max(self.params.sweeps_per_second, 0.1)
        t = self.start_time if self.start_time is not None else time.time()
        next_at = time.monotonic()
        while True:
            if self.realtime:
                t = time.time()
            sweep = Sweep(t, axis, gen.generate(t), self._next_seq())
            yield sweep
            if self.realtime:
                next_at += interval
                await asyncio.sleep(max(0.0, next_at - time.monotonic()))
            else:
                t += interval
                await asyncio.sleep(0)
