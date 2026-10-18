"""Schwellwert-Detektor (Stufe 2).

Ablauf:

1. Je Auswertetakt (``detect_interval_s``, Standard 0,5 s) wird je Bin der Mittelwert
   der Pegel über die letzten ``smoothing_s`` Sekunden gebildet (gleitend, Standard 2 s).
   Das glättet kurze Bursts (z. B. normaler WLAN-Verkehr); ein Störer mit z. B. 50 %
   Tastverhältnis (Mikrowelle) bleibt deutlich sichtbar.
2. Ein Bin ist auffällig, wenn dieser Mittelwert die Grundlinie um mehr als
   ``threshold_db`` überschreitet. **Hysterese:** Bins, die bereits zu einer laufenden
   Spur gehören, bleiben bis ``threshold_db − hysteresis_db`` auffällig.
3. Auffällige Bins mit Lücken von höchstens ``merge_gap_bins`` werden zu einem
   Frequenzbereich zusammengefasst. Bereiche, die eine laufende Spur überlappen oder
   höchstens 1 MHz entfernt sind, gehören zu dieser Spur.
4. Eine Spur wird zum **Ereignis**, sobald sie seit mindestens ``min_duration_s``
   besteht. **Lückentoleranz:** Eine Spur endet erst, wenn sie länger als
   ``gap_tolerance_s`` nicht mehr gesehen wurde – so zerfällt ein Störer nicht in viele
   Einzelereignisse.
5. Je Sweep werden Spitzenpegel (mit Spektrum-Schnappschuss) und Tastverhältnis
   (Anteil der Sweeps mit Überschreitung im Bereich) mitgeführt.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

from ..model import Sweep
from .base import Detector, DetectorContext, Event, EventUpdate, register_detector


@dataclass
class _Track:
    lo: int                 # aktueller Bereich (Bin-Indizes, inklusive)
    hi: int
    lo_all: int             # Vereinigung über die gesamte Dauer
    hi_all: int
    first_seen: float
    last_seen: float
    ticks_seen: int = 0
    excess_sum: float = 0.0
    sweeps_total: int = 0
    sweeps_hit: int = 0
    total_at_seen: int = 0  # Zählerstände beim letzten Auftreten (für das Tastverhältnis)
    hit_at_seen: int = 0
    peak_db: float = -999.0
    peak_excess: float = -999.0
    peak_ts: float = 0.0
    snapshot: np.ndarray | None = None
    snapshot_base: np.ndarray | None = None
    event: Event | None = None
    extra: dict = field(default_factory=dict)

    def overlaps(self, lo: int, hi: int, tol: int) -> bool:
        """Überlappung mit dem Gesamtbereich der Spur (wandernde Störer bleiben eine Spur)."""
        return lo <= self.hi_all + tol and hi >= self.lo_all - tol

    def absorb(self, other: "_Track") -> None:
        self.lo, self.hi = min(self.lo, other.lo), max(self.hi, other.hi)
        self.lo_all, self.hi_all = min(self.lo_all, other.lo_all), max(self.hi_all, other.hi_all)
        self.first_seen = min(self.first_seen, other.first_seen)
        self.ticks_seen = max(self.ticks_seen, other.ticks_seen)
        self.excess_sum += other.excess_sum
        self.sweeps_total = max(self.sweeps_total, other.sweeps_total)
        self.sweeps_hit = max(self.sweeps_hit, other.sweeps_hit)
        self.total_at_seen = max(self.total_at_seen, other.total_at_seen)
        self.hit_at_seen = max(self.hit_at_seen, other.hit_at_seen)
        if other.peak_db > self.peak_db:
            self.peak_db, self.peak_ts = other.peak_db, other.peak_ts
            self.snapshot, self.snapshot_base = other.snapshot, other.snapshot_base
        self.peak_excess = max(self.peak_excess, other.peak_excess)
        if self.event is None:
            self.event = other.event


def segments(mask: np.ndarray, merge_gap: int) -> list[tuple[int, int]]:
    """Zusammenhängende True-Bereiche (inklusive Grenzen); Lücken ≤ ``merge_gap`` werden überbrückt."""
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return []
    out = []
    start = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev > merge_gap + 1:
            out.append((start, prev))
            start = i
        prev = i
    out.append((start, prev))
    return out


@register_detector("schwelle")
class ThresholdDetector(Detector):
    def __init__(self, params: dict):
        super().__init__(params)
        self.tracks: list[_Track] = []
        self._tick_start: float | None = None
        self._sum: np.ndarray | None = None
        self._n = 0
        self._recent: deque[np.ndarray] = deque()  # Takt-Mittelwerte für die Glättung

    # --- Parameter ---------------------------------------------------------------

    @property
    def threshold(self) -> float:
        return float(self.params["threshold_db"])

    def _p(self, key: str) -> float:
        return float(self.params[key])

    # --- Schnittstelle -------------------------------------------------------------

    def busy_mask(self, num_bins: int) -> np.ndarray:
        mask = np.zeros(num_bins, dtype=bool)
        for t in self.tracks:
            mask[max(0, t.lo - 1):t.hi + 2] = True
        return mask

    def reset(self) -> list[EventUpdate]:
        updates = []
        for t in self.tracks:
            if t.event is not None:
                self._finish(t)
                updates.append(EventUpdate("ended", t.event))
        self.tracks = []
        self._tick_start = None
        self._sum = None
        self._n = 0
        self._recent.clear()
        return updates

    def on_sweep(self, sweep: Sweep, ctx: DetectorContext) -> list[EventUpdate]:
        lv = sweep.levels_db
        if self._sum is None or len(self._sum) != len(lv):
            self._sum = np.zeros(len(lv), dtype=np.float64)
            self._n = 0
            self.tracks = []
        updates: list[EventUpdate] = []
        if self._tick_start is not None and sweep.timestamp < self._tick_start - 1.0:
            # Zeitsprung zurück: laufende Spuren beenden, sonst würden sie nie ablaufen
            updates = self.reset()
            self._sum = np.zeros(len(lv), dtype=np.float64)
        if self._tick_start is None:
            self._tick_start = sweep.timestamp
        self._sum += lv
        self._n += 1

        # je Sweep: Spitze und Tastverhältnis der laufenden Spuren
        excess = lv - ctx.baseline
        for t in self.tracks:
            seg = excess[t.lo:t.hi + 1]
            t.sweeps_total += 1
            if float(seg.max()) > self.threshold:
                t.sweeps_hit += 1
            level_max = float(lv[t.lo:t.hi + 1].max())
            if level_max > t.peak_db:
                t.peak_db = level_max
                t.peak_ts = sweep.timestamp
                t.snapshot = lv.copy()
                t.snapshot_base = ctx.baseline.copy()
            t.peak_excess = max(t.peak_excess, float(seg.max()))

        if sweep.timestamp - self._tick_start < self._p("detect_interval_s"):
            return updates
        self._recent.append(self._sum / max(1, self._n))
        k = max(1, int(round(self._p("smoothing_s") / self._p("detect_interval_s"))))
        while len(self._recent) > k:
            self._recent.popleft()
        mean = np.mean(self._recent, axis=0)
        self._sum[:] = 0
        self._n = 0
        self._tick_start = sweep.timestamp
        return updates + self._evaluate(sweep.timestamp, mean, lv, ctx)

    # --- Auswertung je Takt -----------------------------------------------------------

    def _evaluate(self, now: float, mean: np.ndarray, lv: np.ndarray, ctx: DetectorContext) -> list[EventUpdate]:
        excess = mean - ctx.baseline
        thr = np.full(len(excess), self.threshold)
        hyst = self._p("hysteresis_db")
        for t in self.tracks:
            thr[max(0, t.lo_all - 1):t.hi_all + 2] = self.threshold - hyst
        mask = (excess > thr) & ~ctx.excluded
        merge_gap = int(self.params["merge_gap_bins"])
        match_tol = max(merge_gap, int(round(1e6 / ctx.axis.bin_width_hz)))
        updates: list[EventUpdate] = []

        for lo, hi in segments(mask, merge_gap):
            hits = [t for t in self.tracks if t.overlaps(lo, hi, match_tol)]
            if not hits:
                t = _Track(lo, hi, lo, hi, first_seen=now, last_seen=now)
                self.tracks.append(t)
            else:
                hits.sort(key=lambda h: h.first_seen)
                t = hits[0]
                for other in hits[1:]:
                    if other.event is not None and t.event is not None:
                        # zwei Ereignisse wachsen zusammen: das jüngere geht im älteren auf
                        other.event.merged_into = t.event.id
                        updates.append(EventUpdate("merged", other.event))
                        other.event = None
                    t.absorb(other)
                    self.tracks.remove(other)
                t.lo, t.hi = lo, hi
                t.lo_all, t.hi_all = min(t.lo_all, lo), max(t.hi_all, hi)
            t.last_seen = now
            t.total_at_seen, t.hit_at_seen = t.sweeps_total, t.sweeps_hit
            t.ticks_seen += 1
            t.excess_sum += float(excess[lo:hi + 1].mean())

        # Spuren, die inzwischen überlappen, zusammenführen (die ältere bleibt)
        self.tracks.sort(key=lambda tr: tr.first_seen)
        i = 0
        while i < len(self.tracks):
            a = self.tracks[i]
            j = i + 1
            while j < len(self.tracks):
                b = self.tracks[j]
                if a.overlaps(b.lo_all, b.hi_all, match_tol):
                    if a.event is not None and b.event is not None:
                        b.event.merged_into = a.event.id
                        updates.append(EventUpdate("merged", b.event))
                        b.event = None
                    last = max(a.last_seen, b.last_seen)
                    a.absorb(b)
                    a.last_seen = last
                    self.tracks.pop(j)
                else:
                    j += 1
            i += 1

        min_dur = self._p("min_duration_s")
        min_ticks = max(2, int(0.5 * min_dur / self._p("detect_interval_s")))
        gap = self._p("gap_tolerance_s")
        for t in list(self.tracks):
            if t.last_seen < now - gap:
                self.tracks.remove(t)
                if t.event is not None:
                    self._finish(t)
                    updates.append(EventUpdate("ended", t.event))
                continue
            if t.event is None:
                if t.last_seen == now and now - t.first_seen >= min_dur and t.ticks_seen >= min_ticks:
                    t.event = Event(detector=self.name, start=t.first_seen, f_low_hz=0, f_high_hz=0,
                                    gain=ctx.gain, threshold_db=self.threshold)
                    self._sync(t, ctx)
                    updates.append(EventUpdate("started", t.event))
            elif t.last_seen == now:
                self._sync(t, ctx)
                updates.append(EventUpdate("updated", t.event))
        return updates

    def _sync(self, t: _Track, ctx: DetectorContext) -> None:
        e = t.event
        assert e is not None
        ax = ctx.axis
        e.f_low_hz = ax.start_hz + t.lo_all * ax.bin_width_hz
        e.f_high_hz = ax.start_hz + (t.hi_all + 1) * ax.bin_width_hz
        e.last_seen = t.last_seen
        e.peak_db = t.peak_db
        e.peak_excess_db = t.peak_excess
        e.peak_ts = t.peak_ts
        e.mean_excess_db = t.excess_sum / max(1, t.ticks_seen)
        e.duty_cycle = t.hit_at_seen / max(1, t.total_at_seen)
        e.snapshot_levels = t.snapshot
        e.snapshot_baseline = t.snapshot_base
        e.snapshot_axis = ax

    def _finish(self, t: _Track) -> None:
        assert t.event is not None
        t.event.end = t.last_seen
        t.event.last_seen = t.last_seen
