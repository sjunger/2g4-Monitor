"""Grundlinie je Frequenz-Bin.

Verfahren (speicherschonend, auch für den Raspberry Pi):

1. Sweeps werden in Zeitschlitzen von ``slot_s`` Sekunden (Standard 10 s) gesammelt.
   Je Schlitz wird eine gleichverteilte Stichprobe von höchstens ``max_samples`` Sweeps
   behalten (Reservoir-Stichprobe) und daraus der Median je Bin gebildet.
2. Die Schlitz-Mediane landen in einem Ringpuffer über das Zeitfenster
   (``window_minutes``, Standard 60 min = 360 Schlitze).
3. Die Grundlinie ist das Perzentil (Standard 50 %) je Bin über den Ringpuffer.

Bins, in denen während eines Schlitzes ein Ereignis aktiv war, werden für diesen Schlitz
nicht berücksichtigt (NaN). So „lernt“ die Grundlinie einen Störer nicht ein, solange
er als Ereignis erkannt wird.

Zu Beginn läuft eine Lernphase (``learning_minutes``); erst danach gilt die Grundlinie
als bereit und die Ereigniserkennung arbeitet. Die Grundlinie wird samt Ringpuffer in
einer Datei gespeichert und nach einem Neustart weiterverwendet, sofern Frequenzraster
und Verstärkung übereinstimmen.
"""

from __future__ import annotations

import logging
import os
import time
import warnings
from pathlib import Path

import numpy as np

from .model import FrequencyAxis, Sweep

log = logging.getLogger(__name__)

FILE_VERSION = 1


class Baseline:
    def __init__(self, axis: FrequencyAxis, window_minutes: float = 60, learning_minutes: float = 10,
                 percentile: float = 50, slot_s: float = 10.0, max_samples: int = 64, seed: int | None = 0):
        self.axis = axis
        self.window_minutes = window_minutes
        self.learning_minutes = learning_minutes
        self.percentile = percentile
        self.slot_s = slot_s
        self.max_samples = max_samples
        self.capacity = max(1, int(round(window_minutes * 60 / slot_s)))
        n = axis.num_bins
        self.ring = np.full((self.capacity, n), np.nan, dtype=np.float32)
        self.count = 0
        self.head = 0
        self.levels: np.ndarray | None = None
        self.learning_started: float | None = None
        self.learned = False
        self.loaded = False  # aus Datei übernommen
        self.updated_at: float | None = None
        self.last_ts: float | None = None  # Zeitstempel des letzten Sweeps
        self._rng = np.random.default_rng(seed)  # fester Seed: reproduzierbar (z. B. beim Abspielen von Aufzeichnungen)
        self._samples: list[np.ndarray] = []
        self._seen = 0
        self._slot_start: float | None = None
        self._busy = np.zeros(n, dtype=bool)

    # --- Zustand ----------------------------------------------------------------

    @property
    def ready(self) -> bool:
        return self.learned and self.levels is not None

    # Der Lernfortschritt zählt gesammelte Daten (abgeschlossene Schlitze + laufender
    # Schlitz), nicht die Uhrzeit: Zeitsprünge (z. B. NTP-Abgleich nach dem Booten eines
    # Raspberry Pi ohne Echtzeituhr) beenden die Lernphase so nicht vorzeitig.

    def _learned_s(self, now: float) -> float:
        partial = 0.0
        if self._slot_start is not None:
            partial = min(self.slot_s, max(0.0, now - self._slot_start))
        return self.count * self.slot_s + partial

    def progress(self, now: float) -> float:
        if self.learned:
            return 1.0
        return min(1.0, self._learned_s(now) / max(1.0, self.learning_minutes * 60))

    def remaining_s(self, now: float) -> float:
        if self.learned:
            return 0.0
        return max(0.0, self.learning_minutes * 60 - self._learned_s(now))

    # --- Verarbeitung -----------------------------------------------------------

    def add(self, sweep: Sweep, busy: np.ndarray | None = None) -> bool:
        """Sweep aufnehmen. ``busy`` markiert Bins mit aktivem Ereignis.
        Gibt ``True`` zurück, wenn die Grundlinie neu berechnet wurde."""
        ts = sweep.timestamp
        self.last_ts = ts
        if self.learning_started is None:
            self.learning_started = ts
        if self._slot_start is None or ts < self._slot_start:  # auch bei Zeitsprung zurück
            self._slot_start = ts
        # Reservoir-Stichprobe: jeder Sweep des Schlitzes hat dieselbe Chance
        self._seen += 1
        if len(self._samples) < self.max_samples:
            self._samples.append(sweep.levels_db.copy())
        else:
            j = int(self._rng.integers(0, self._seen))
            if j < self.max_samples:
                self._samples[j] = sweep.levels_db.copy()
        if busy is not None:
            self._busy |= busy

        updated = False
        if ts - self._slot_start >= self.slot_s:
            self._close_slot()
            updated = True
        if not self.learned and self.count > 0 and \
                self.count * self.slot_s >= self.learning_minutes * 60 - 1e-6:
            self.learned = True
            log.info("Lernphase abgeschlossen", extra={"slots": self.count})
        return updated

    def _close_slot(self) -> None:
        med = np.median(np.stack(self._samples), axis=0).astype(np.float32)
        med[self._busy] = np.nan
        self.ring[self.head] = med
        self.head = (self.head + 1) % self.capacity
        self.count = min(self.count + 1, self.capacity)
        self._samples = []
        self._seen = 0
        self._slot_start = None
        self._busy[:] = False
        self._recompute()

    def _recompute(self) -> None:
        data = self.ring[: self.count] if self.count < self.capacity else self.ring
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # Spalten nur aus NaN
            new = np.nanpercentile(data, self.percentile, axis=0).astype(np.float32)
        missing = np.isnan(new)
        if missing.any():
            if self.levels is not None:
                new[missing] = self.levels[missing]
            else:
                # noch keine Werte für diese Bins: Median der übrigen als Notlösung
                fill = np.nanmedian(new) if (~missing).any() else -100.0
                new[missing] = fill
        self.levels = new
        self.updated_at = time.time()

    # --- Speichern / Laden --------------------------------------------------------

    def save(self, path: Path, gain_key: tuple) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp.npz")
        np.savez_compressed(
            tmp,
            file_version=FILE_VERSION,
            axis=np.array([self.axis.start_hz, self.axis.bin_width_hz, self.axis.num_bins], dtype=np.float64),
            gain=np.array([gain_key[0], gain_key[1], int(gain_key[2])], dtype=np.int32),
            ring=self.ring, count=self.count, head=self.head,
            levels=self.levels if self.levels is not None else np.array([], dtype=np.float32),
            learned=self.learned, saved_at=time.time(),
            window_minutes=self.window_minutes, slot_s=self.slot_s,
        )
        os.replace(tmp, path)
        log.debug("Grundlinie gespeichert", extra={"path": str(path)})

    def load(self, path: Path, gain_key: tuple) -> bool:
        """Gespeicherte Grundlinie übernehmen, wenn Raster, Verstärkung und Fenster passen."""
        if not path.exists():
            return False
        try:
            with np.load(path) as d:
                if int(d["file_version"]) != FILE_VERSION:
                    log.info("Grundlinie: anderes Dateiformat – lerne neu")
                    return False
                start, bw, n = d["axis"]
                if (abs(start - self.axis.start_hz) > 1 or abs(bw - self.axis.bin_width_hz) > 1e-3
                        or int(n) != self.axis.num_bins):
                    log.info("Grundlinie: anderes Frequenzraster – lerne neu")
                    return False
                g = tuple(int(x) for x in d["gain"])
                if g != (gain_key[0], gain_key[1], int(gain_key[2])):
                    log.info("Grundlinie: andere Verstärkung – lerne neu")
                    return False
                if float(d["window_minutes"]) != self.window_minutes or float(d["slot_s"]) != self.slot_s:
                    log.info("Grundlinie: anderes Zeitfenster – lerne neu")
                    return False
                if not bool(d["learned"]) or d["levels"].size != self.axis.num_bins:
                    return False
                self.ring[:] = d["ring"]
                self.count = int(d["count"])
                self.head = int(d["head"])
                self.levels = d["levels"].astype(np.float32)
                self.learned = True
                self.loaded = True
                self.learning_started = float(d["saved_at"])
                self.updated_at = float(d["saved_at"])
                age_h = (time.time() - float(d["saved_at"])) / 3600
            log.info("Gespeicherte Grundlinie übernommen", extra={"alter_h": round(age_h, 1), "slots": self.count})
            return True
        except Exception as exc:  # defekte Datei darf den Start nicht verhindern
            log.warning("Grundlinie konnte nicht geladen werden: %s", exc)
            return False
