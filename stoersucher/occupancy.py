"""Dauerbelegungen: Sender, die so beständig aktiv sind, dass sie in der Grundlinie stecken.

Ein Ereignis entsteht nur, wenn der Pegel die *Grundlinie* übersteigt. Ein Gerät, das
ständig sendet (z. B. eine immer eingeschaltete Funkkamera) und schon während der
Lernphase lief, wird Teil der Grundlinie und löst nie ein Ereignis aus. Dieses Modul
sucht solche Sender deshalb in der Grundlinie selbst:

1. **Lokaler Rauschboden:** niedriges Perzentil (Standard 15 %) der Grundlinie in einem
   gleitenden Fenster (Standard 50 MHz). So stören weder die Welligkeit des HackRF über
   die 20-MHz-Abschnitte noch breite Belegungen (Mikrowelle ~30 MHz) die Schätzung.
2. **Erhebung** = Grundlinie − Boden. Bins mit mehr als ``threshold_db`` (Standard 6 dB)
   werden zu Bereichen zusammengefasst (Lücken bis 1 Bin), Ausschlussbereiche übersprungen.
   Ungestörte Grundlinien liegen typisch unter 5 dB, eingelernte Dauersender 25–40 dB.
3. **Verfolgung:** Bereiche werden über die Neuberechnungen der Grundlinie (alle 10 s)
   verfolgt. Für bekannte Bereiche gilt eine um ``hysteresis_db`` niedrigere Schwelle; ein
   Bereich gilt erst nach ``miss_limit`` Durchläufen ohne Befund als beendet.
4. **Einordnung** wie bei Ereignissen: „nicht EU“, Funkvideo-Vermutung, überlappende Kanäle.

Bereits bekannte Dauerbelegungen (aus der Datenbank) werden beim Wiederauftauchen
übernommen – mit ihrer Nummer und „erstmals gesehen“, und ohne erneuten Hinweis.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .bands import non_eu_label
from .channels import get_plan
from .detectors.base import Guess
from .detectors.funkvideo import MAX_OFFSET_MHZ, match_video_channel
from .model import FrequencyAxis

FLOOR_WINDOW_MHZ = 50.0
FLOOR_PERCENTILE = 15.0
MERGE_GAP_BINS = 1
CHANNEL_PLANS = ("wifi", "wifi5", "video24", "video58", "zigbee")


def local_floor(levels: np.ndarray, bin_width_mhz: float, window_mhz: float = FLOOR_WINDOW_MHZ,
                percentile: float = FLOOR_PERCENTILE) -> np.ndarray:
    """Rauschboden je Bin: Perzentil in einem gleitenden Fenster (an den Rändern gespiegelt)."""
    n = max(3, int(round(window_mhz / bin_width_mhz))) | 1   # ungerade Fensterbreite
    if n > len(levels):                                        # sehr schmaler Bereich
        n = max(1, len(levels) - (1 - len(levels) % 2))
    half = n // 2
    padded = np.pad(levels, half, mode="reflect" if half < len(levels) else "edge")
    return np.percentile(sliding_window_view(padded, n), percentile, axis=1).astype(np.float32)


def find_regions(elevation: np.ndarray, thresholds: np.ndarray, merge_gap: int = MERGE_GAP_BINS
                 ) -> list[tuple[int, int]]:
    """Zusammenhängende Bin-Bereiche (inklusive Grenzen) mit Erhebung über der Schwelle."""
    idx = np.flatnonzero(elevation > thresholds)
    if idx.size == 0:
        return []
    out, start, prev = [], int(idx[0]), int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev > merge_gap + 1:
            out.append((start, prev))
            start = i
        prev = i
    out.append((start, prev))
    return out


def _channels_at(f_mhz: float) -> list[str]:
    out = []
    for pid in CHANNEL_PLANS:
        for ch in get_plan(pid).channels:
            if ch.f_low_mhz <= f_mhz < ch.f_high_mhz:
                out.append(ch.label)
    return out


@dataclass
class Occupancy:
    f_low_hz: float
    f_high_hz: float
    first_seen: float
    last_seen: float
    peak_elev_db: float = 0.0
    mean_elev_db: float = 0.0
    active: bool = True
    id: int = 0
    misses: int = field(default=0, repr=False)
    _elev_sum: float = field(default=0.0, repr=False)
    _elev_n: int = field(default=0, repr=False)

    @property
    def f_center_hz(self) -> float:
        return (self.f_low_hz + self.f_high_hz) / 2

    @property
    def bandwidth_hz(self) -> float:
        return self.f_high_hz - self.f_low_hz

    def overlaps(self, f_low_hz: float, f_high_hz: float, tol_hz: float = 0.0) -> bool:
        return f_low_hz <= self.f_high_hz + tol_hz and f_high_hz >= self.f_low_hz - tol_hz

    def guesses(self) -> list[Guess]:
        fc, bw = self.f_center_hz / 1e6, self.bandwidth_hz / 1e6
        match = match_video_channel(fc, bw)
        if match is None:
            return []
        label, center, name, offset = match
        # dauerhaft gesendet (sonst wäre es nicht in der Grundlinie) – Sicherheit nach Kanalnähe
        conf = 0.6 + 0.25 * (1 - offset / MAX_OFFSET_MHZ)
        return [Guess(name, conf, f"Kanal {label}, {center:.0f} MHz, dauerhaft, {bw:.0f} MHz breit",
                      "dauerbelegung")]

    def to_dict(self) -> dict:
        return {
            "id": self.id, "active": self.active,
            "f_low_mhz": round(self.f_low_hz / 1e6, 4), "f_high_mhz": round(self.f_high_hz / 1e6, 4),
            "f_center_mhz": round(self.f_center_hz / 1e6, 4), "bandwidth_mhz": round(self.bandwidth_hz / 1e6, 4),
            "peak_elev_db": round(self.peak_elev_db, 1), "mean_elev_db": round(self.mean_elev_db, 1),
            "first_seen": self.first_seen, "last_seen": self.last_seen,
            "non_eu": non_eu_label(self.f_low_hz / 1e6, self.f_high_hz / 1e6),
            "guesses": [g.to_dict() for g in self.guesses()],
            "channels": _channels_at(self.f_center_hz / 1e6),
        }


class OccupancyTracker:
    """Verfolgt Dauerbelegungen eines Frequenzrasters über die Neuberechnungen der Grundlinie."""

    def __init__(self, axis: FrequencyAxis, threshold_db: float = 6.0, min_width_mhz: float = 0.0,
                 hysteresis_db: float = 2.0, miss_limit: int = 3, known: list[Occupancy] | None = None,
                 ids: "itertools.count[int] | None" = None):
        self.axis = axis
        self.threshold_db = threshold_db
        self.min_width_mhz = min_width_mhz
        self.hysteresis_db = hysteresis_db
        self.miss_limit = miss_limit
        self.active: list[Occupancy] = []
        # bekannte (frühere) Belegungen dieses Bereichs: werden beim Wiederauftauchen übernommen
        self.known = [k for k in (known or []) if k.overlaps(axis.start_hz, axis.stop_hz)]
        # gemeinsame Nummernquelle (über Bänder hinweg eindeutig); sonst nach bekannten Nummern
        self._ids = ids or itertools.count(max([1, *[k.id + 1 for k in self.known]]))
        self.last_floor: np.ndarray | None = None

    def update(self, baseline: np.ndarray, now: float, excluded: np.ndarray | None = None
               ) -> list[tuple[str, Occupancy]]:
        """Grundlinie auswerten. Gibt Änderungen zurück: ("new"|"resumed"|"updated"|"ended", Belegung)."""
        ax = self.axis
        bw_mhz = ax.bin_width_hz / 1e6
        floor = local_floor(baseline, bw_mhz)
        self.last_floor = floor
        elevation = baseline - floor
        thr = np.full(len(elevation), self.threshold_db, dtype=np.float32)
        for o in self.active:   # Hysterese für bekannte Bereiche
            lo, hi = ax.index_of(o.f_low_hz), ax.index_of(o.f_high_hz - 1)
            thr[lo:hi + 1] = self.threshold_db - self.hysteresis_db
        if excluded is not None:
            elevation = np.where(excluded, -np.inf, elevation)

        changes: list[tuple[str, Occupancy]] = []
        seen: set[int] = set()
        for lo, hi in find_regions(elevation, thr):
            f_lo = ax.start_hz + lo * ax.bin_width_hz
            f_hi = ax.start_hz + (hi + 1) * ax.bin_width_hz
            if (f_hi - f_lo) / 1e6 < self.min_width_mhz:
                continue
            seg = elevation[lo:hi + 1]
            peak, mean = float(seg.max()), float(seg.mean())
            hits = [o for o in self.active if o.overlaps(f_lo, f_hi, ax.bin_width_hz)]
            if hits:
                o = hits[0]
                for other in hits[1:]:   # zusammengewachsen: in den ersten übernehmen
                    o.first_seen = min(o.first_seen, other.first_seen)
                    other.active = False
                    self.active.remove(other)
                    changes.append(("ended", other))
                kind = "updated"
            else:
                old = next((k for k in self.known if k.overlaps(f_lo, f_hi, ax.bin_width_hz)), None)
                if old is not None:   # früher schon gesehen (z. B. vor einem Neustart)
                    self.known.remove(old)
                    o = Occupancy(f_lo, f_hi, old.first_seen, now, id=old.id,
                                  peak_elev_db=old.peak_elev_db)
                    kind = "resumed"
                else:
                    o = Occupancy(f_lo, f_hi, now, now, id=next(self._ids))
                    kind = "new"
                self.active.append(o)
            o.f_low_hz, o.f_high_hz = f_lo, f_hi
            o.last_seen = now
            o.misses = 0
            o.peak_elev_db = max(o.peak_elev_db, peak)
            o._elev_sum += mean
            o._elev_n += 1
            o.mean_elev_db = o._elev_sum / o._elev_n
            o.active = True
            seen.add(id(o))
            changes.append((kind, o))

        for o in list(self.active):
            if id(o) in seen:
                continue
            o.misses += 1
            if o.misses >= self.miss_limit:
                o.active = False
                self.active.remove(o)
                self.known.append(o)
                changes.append(("ended", o))
        return changes

    def end_all(self) -> list[tuple[str, Occupancy]]:
        """Alle aktiven Belegungen beenden (z. B. Bandwechsel, neue Lernphase)."""
        out = []
        for o in self.active:
            o.active = False
            out.append(("ended", o))
        self.known.extend(self.active)
        self.active = []
        return out
