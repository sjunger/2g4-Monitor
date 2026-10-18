"""Minutenverdichtung und Rohdaten-Ringpuffer."""

from __future__ import annotations

from collections import deque

import numpy as np

from ..model import FrequencyAxis, Sweep
from .db import HistoryRow


class MinuteAggregator:
    """Verdichtet Sweeps je Kalenderminute (UTC) zu Maximum und Mittelwert je Bin."""

    def __init__(self) -> None:
        self.minute: int | None = None
        self.axis: FrequencyAxis | None = None
        self._max: np.ndarray | None = None
        self._sum: np.ndarray | None = None
        self._n = 0

    def add(self, sweep: Sweep) -> HistoryRow | None:
        """Sweep aufnehmen; gibt die abgeschlossene Minute zurück, sobald eine neue beginnt
        (oder sich das Frequenzraster ändert)."""
        minute = int(sweep.timestamp // 60)
        done = None
        if self.minute is not None and (minute != self.minute or sweep.axis != self.axis):
            done = self.flush()
        if self.minute is None:
            self.minute = minute
            self.axis = sweep.axis
            self._max = sweep.levels_db.astype(np.float32).copy()
            self._sum = sweep.levels_db.astype(np.float64).copy()
            self._n = 1
        else:
            assert self._max is not None and self._sum is not None
            np.maximum(self._max, sweep.levels_db, out=self._max)
            self._sum += sweep.levels_db
            self._n += 1
        return done

    def current(self) -> HistoryRow | None:
        """Die laufende (unvollständige) Minute, z. B. für die Anzeige."""
        if self.minute is None or self._max is None or self._sum is None or self.axis is None:
            return None
        return HistoryRow(self.minute, self.axis, self._n, self._max.copy(),
                          (self._sum / self._n).astype(np.float32))

    def flush(self) -> HistoryRow | None:
        row = self.current()
        self.minute = None
        self.axis = None
        self._max = self._sum = None
        self._n = 0
        return row


class RawBuffer:
    """Ringpuffer der Roh-Sweeps der letzten N Minuten (optional, nur im Arbeitsspeicher).

    Um Speicher zu sparen, wird auf ``max_sps`` Sweeps je Sekunde ausgedünnt und als
    float16 abgelegt (420 Bins, 10/s → ca. 0,5 MB je Minute). Der Inhalt lässt sich im
    Format von ``hackrf_sweep`` exportieren und mit der Replay-Quelle wieder abspielen.
    """

    def __init__(self, minutes: float, max_sps: float = 10.0):
        self.minutes = minutes
        self.max_sps = max_sps
        self.buf: deque[tuple[float, FrequencyAxis, np.ndarray]] = deque(maxlen=max(1, int(minutes * 60 * max_sps)))
        self._last = -1e18

    def add(self, sweep: Sweep) -> None:
        if sweep.timestamp - self._last < 0.999 / self.max_sps:  # Toleranz gegen Rundungsfehler
            return
        self._last = sweep.timestamp
        self.buf.append((sweep.timestamp, sweep.axis, sweep.levels_db.astype(np.float16)))

    def __len__(self) -> int:
        return len(self.buf)

    def export_lines(self, chunk_bins: int = 21):
        """Zeilen im Format von hackrf_sweep (lokale Zeit, wie das Original)."""
        from datetime import datetime
        for ts, axis, lv in list(self.buf):
            dt = datetime.fromtimestamp(ts)
            d, t = dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M:%S.%f")
            for i in range(0, axis.num_bins, chunk_bins):
                part = lv[i:i + chunk_bins]
                lo = axis.start_hz + i * axis.bin_width_hz
                hi = lo + len(part) * axis.bin_width_hz
                vals = ", ".join(f"{float(v):.2f}" for v in part)
                yield f"{d}, {t}, {int(round(lo))}, {int(round(hi))}, {axis.bin_width_hz:.2f}, 0, {vals}\n"
