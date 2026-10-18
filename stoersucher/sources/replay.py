"""Replay-Quelle: spielt eine aufgezeichnete ``hackrf_sweep``-Ausgabe ab.

Aufzeichnen z. B. mit::

    hackrf_sweep -f 2400:2500 -w 250000 -l 16 -g 20 -a 0 -p 0 -r aufnahme.txt

Die Zeitstempel der Datei bestimmen das Abspieltempo (``speed`` = 1 Echtzeit,
2 doppelt so schnell, 0 ohne Pause). Ausgegebene Sweeps erhalten aktuelle
Zeitstempel, damit nachgelagerte Stufen wie im Live-Betrieb arbeiten.
Hinweis: hackrf_sweep vergibt Zeitstempel je USB-Paket, nicht je Sweep – das
Tempo ist daher nur im Mittel exakt.
"""

from __future__ import annotations

import asyncio
import gzip
import time
from pathlib import Path
from typing import AsyncIterator, Iterator

from ..model import Sweep, SweepSettings
from .base import SourceError, SweepSource, register_source
from .hackrf_sweep import LineParser, SweepAssembler


def read_sweeps(path: str | Path, f_min_hz: float, f_max_hz: float, parser: LineParser | None = None) -> Iterator[Sweep]:
    """Sweeps aus einer Datei lesen (synchron, mit Original-Zeitstempeln). ``.gz`` wird entpackt."""
    p = Path(path)
    parser = parser or LineParser()
    opener = gzip.open if p.suffix == ".gz" else open
    assembler = SweepAssembler(f_min_hz, f_max_hz)
    with opener(p, "rt", encoding="ascii", errors="replace") as fh:
        for line in fh:
            parsed = parser.parse(line)
            if parsed is None:
                continue
            sweep = assembler.add(parsed)
            if sweep is not None:
                yield sweep


@register_source("replay")
class ReplaySource(SweepSource):
    def __init__(self, settings: SweepSettings, path: str | Path, speed: float = 1.0, loop: bool = True):
        super().__init__(settings)
        self.path = Path(path)
        self.speed = speed
        self.loop = loop

    @classmethod
    def from_config(cls, cfg) -> "ReplaySource":
        src = cfg["source"]
        return cls(SweepSettings.from_config(cfg["sweep"]), src["replay_file"], src["replay_speed"], src["replay_loop"])

    async def _generate(self) -> AsyncIterator[Sweep]:
        if not self.path.is_file():
            raise SourceError(f"Aufzeichnung nicht gefunden: {self.path}", retry=False)
        f_min = self.settings.freq_min_mhz * 1e6
        f_max = self.settings.freq_max_mhz * 1e6
        while True:
            parser = LineParser()
            count = 0
            wall_start = time.time()
            mono_start = time.monotonic()
            file_start: float | None = None
            for sweep in read_sweeps(self.path, f_min, f_max, parser):
                if file_start is None:
                    file_start = sweep.timestamp
                offset = sweep.timestamp - file_start
                if self.speed > 0:
                    target = mono_start + offset / self.speed
                    delay = target - time.monotonic()
                    if delay > 0:
                        await asyncio.sleep(delay)
                    sweep.timestamp = wall_start + offset / self.speed
                else:
                    sweep.timestamp = wall_start + offset
                    await asyncio.sleep(0)
                sweep.seq = self._next_seq()
                self.status.bad_lines = parser.bad_lines
                count += 1
                yield sweep
            if count == 0:
                raise SourceError(f"Keine gültigen Sweeps in {self.path} für "
                                  f"{self.settings.freq_min_mhz}–{self.settings.freq_max_mhz} MHz", retry=False)
            if not self.loop:
                return
