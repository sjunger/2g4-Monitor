"""Dauerüberwachung: Grundlinie, Detektoren, Klassifizierer, Ausschlussbereiche, Ereignisse.

Der Monitor hängt als ``sweep_handler`` an der Engine. Er bekommt jeden Sweep, pflegt
die Grundlinie und gibt die Sweeps nach der Lernphase an die Detektoren weiter.
Ereignis-Änderungen meldet er über Rückruffunktionen (Oberfläche; ab 0.4 Speicherung).
"""

from __future__ import annotations

import logging
import time
from collections import deque
from pathlib import Path
from typing import Callable

import numpy as np

from .baseline import Baseline
from .config import Config
from .detectors import (Classifier, Detector, DetectorContext, Event, EventUpdate, create_classifier,
                        create_detector)
from .model import FrequencyAxis, Sweep

log = logging.getLogger(__name__)

SAVE_INTERVAL_S = 600      # Grundlinie alle 10 min sichern (schont die SD-Karte)
UPDATE_INTERVAL_S = 1.0    # laufende Ereignisse höchstens 1× je Sekunde melden
MAX_EVENTS_IN_MEMORY = 1000

EventCallback = Callable[[str, Event], None]


def exclusion_mask(axis: FrequencyAxis, exclusions: list[dict]) -> np.ndarray:
    """Bins, deren Mitte in einem Ausschlussbereich liegt."""
    f = axis.centers_hz / 1e6
    mask = np.zeros(axis.num_bins, dtype=bool)
    for ex in exclusions:
        mask |= (f >= float(ex["f_low_mhz"])) & (f <= float(ex["f_high_mhz"]))
    return mask


class Monitor:
    def __init__(self, cfg: Config, gain_key: tuple,
                 on_event: EventCallback | None = None,
                 on_baseline: Callable[[np.ndarray], None] | None = None,
                 on_notice: Callable[[str, str], None] | None = None):
        self.cfg = cfg
        self.gain_key = gain_key
        self.on_event = on_event or (lambda kind, ev: None)
        self.on_baseline = on_baseline or (lambda levels: None)
        self.on_notice = on_notice or (lambda text, level: None)
        self.axis: FrequencyAxis | None = None
        self.baseline: Baseline | None = None
        self.excluded: np.ndarray | None = None
        self.detectors: list[Detector] = []
        self.classifiers: list[Classifier] = []
        self.events: deque[Event] = deque(maxlen=MAX_EVENTS_IN_MEMORY)
        self.active: dict[int, Event] = {}
        self.events_total = 0
        self._last_update_sent: dict[int, float] = {}
        self._notified: dict[int, set] = {}   # bereits gemeldete Vermutungen je Ereignis
        self._last_save = time.monotonic()
        self._build_plugins()

    # --- Konfiguration ---------------------------------------------------------------

    @property
    def params(self) -> dict:
        return self.cfg["monitor"]

    @property
    def enabled(self) -> bool:
        return bool(self.params["enabled"])

    @property
    def baseline_path(self) -> Path:
        """Je Frequenzraster eine eigene Datei – beim Bandwechsel bleibt die gelernte Grundlinie erhalten."""
        data = Path(self.cfg["storage"]["data_dir"])
        if self.axis is None:
            return data / "baseline.npz"
        a = self.axis
        return data / f"baseline_{a.start_hz / 1e6:.0f}-{a.stop_hz / 1e6:.0f}_{a.bin_width_hz:.0f}.npz"

    @property
    def legacy_baseline_path(self) -> Path:
        """Dateiname bis Version 1.1 (nur ein Band)."""
        return Path(self.cfg["storage"]["data_dir"]) / "baseline.npz"

    def _build_plugins(self) -> None:
        self.detectors = [create_detector(n, self.params) for n in self.params["detectors"]]
        self.classifiers = [create_classifier(n, self.params) for n in self.params["classifiers"]]

    def apply_config(self, old: dict) -> None:
        """Nach Änderung von ``[monitor]`` aufrufen (``old`` = vorherige Werte)."""
        new = self.params
        if new["detectors"] != old["detectors"] or new["classifiers"] != old["classifiers"]:
            self._end_all()
            self._build_plugins()
        if new["exclusions"] != old["exclusions"] and self.axis is not None:
            self.excluded = exclusion_mask(self.axis, new["exclusions"])
        if new["enabled"] != old["enabled"]:
            if new["enabled"]:
                self.on_notice("Überwachung eingeschaltet.", "info")
                self.axis = None  # beim nächsten Sweep Grundlinie laden oder neu lernen
            else:
                self._end_all()
                self.save()
                self.on_notice("Überwachung ausgeschaltet.", "info")
            return
        relearn_keys = ("learning_minutes", "window_minutes", "percentile")
        if any(new[k] != old[k] for k in relearn_keys) and self.axis is not None:
            self.relearn("Parameter der Grundlinie geändert")

    def set_gain(self, gain_key: tuple) -> bool:
        """Neue Verstärkung melden. Gibt ``True`` zurück, wenn deshalb neu gelernt wird."""
        if gain_key == self.gain_key:
            return False
        self.gain_key = gain_key
        if self.enabled and self.axis is not None:
            self.relearn("Verstärkung geändert", notify=False)
            return True
        return False

    # --- Lernen ----------------------------------------------------------------------

    def _new_baseline(self, axis: FrequencyAxis) -> Baseline:
        p = self.params
        return Baseline(axis, window_minutes=p["window_minutes"], learning_minutes=p["learning_minutes"],
                        percentile=p["percentile"])

    def _new_axis(self, axis: FrequencyAxis) -> None:
        self._end_all()
        self.save()  # Grundlinie des bisherigen Bands sichern (z. B. beim Bandwechsel)
        self.axis = axis
        self.excluded = exclusion_mask(axis, self.params["exclusions"])
        self.baseline = self._new_baseline(axis)
        if self.baseline.load(self.baseline_path, self.gain_key) or \
                self.baseline.load(self.legacy_baseline_path, self.gain_key):
            self.on_notice("Gespeicherte Grundlinie übernommen – Überwachung aktiv.", "info")
            assert self.baseline.levels is not None
            self.on_baseline(self.baseline.levels)
        else:
            self.on_notice(f"Lernphase gestartet ({self.params['learning_minutes']:g} min).", "info")

    def relearn(self, reason: str = "", notify: bool = True) -> None:
        """Grundlinie verwerfen und Lernphase neu beginnen."""
        self._end_all()
        if self.axis is not None:
            self.baseline = self._new_baseline(self.axis)
        text = "Grundlinie wird neu gelernt" + (f": {reason}" if reason else "") + \
               f" (Lernphase {self.params['learning_minutes']:g} min)."
        log.info(text)
        if notify:
            self.on_notice(text, "warn")

    # --- Verarbeitung --------------------------------------------------------------------

    def on_sweep(self, sweep: Sweep) -> None:
        if not self.enabled:
            return
        if sweep.axis != self.axis:
            self._new_axis(sweep.axis)
        assert self.baseline is not None and self.excluded is not None
        was_learned = self.baseline.learned
        busy = np.zeros(sweep.axis.num_bins, dtype=bool)
        for d in self.detectors:
            busy |= d.busy_mask(sweep.axis.num_bins)
        if self.baseline.add(sweep, busy):
            assert self.baseline.levels is not None
            self.on_baseline(self.baseline.levels)
        if self.baseline.learned and not was_learned:
            self.on_notice("Lernphase abgeschlossen – Überwachung aktiv.", "info")
            self.save()
        if not self.baseline.ready:
            return
        assert self.baseline.levels is not None
        ctx = DetectorContext(sweep.axis, self.baseline.levels, self.excluded, self.params, self.gain_key)
        for d in self.detectors:
            for upd in d.on_sweep(sweep, ctx):
                self._handle(upd, ctx)
        if time.monotonic() - self._last_save > SAVE_INTERVAL_S:
            self.save()

    def _handle(self, upd: EventUpdate, ctx: DetectorContext | None) -> None:
        ev = upd.event
        if upd.kind == "started":
            self.events.append(ev)
            self.active[ev.id] = ev
            self.events_total += 1
            self._last_update_sent[ev.id] = time.monotonic()
            log.info("Ereignis begonnen", extra={"id": ev.id, "f_mhz": round(ev.f_center_hz / 1e6, 3),
                                                  "bw_mhz": round(ev.bandwidth_hz / 1e6, 3)})
            self._classify(ev, ctx)
            self.on_event("started", ev)
        elif upd.kind == "updated":
            now = time.monotonic()
            if now - self._last_update_sent.get(ev.id, 0) >= UPDATE_INTERVAL_S:
                self._last_update_sent[ev.id] = now
                self._classify(ev, ctx)   # laufend: Vermutungen erscheinen schon während des Ereignisses
                self.on_event("updated", ev)
        elif upd.kind == "merged":
            self.active.pop(ev.id, None)
            self._last_update_sent.pop(ev.id, None)
            try:
                self.events.remove(ev)
                self.events_total -= 1
            except ValueError:
                pass
            self.on_event("merged", ev)
        elif upd.kind == "ended":
            self.active.pop(ev.id, None)
            self._last_update_sent.pop(ev.id, None)
            self._classify(ev, ctx)
            self._notified.pop(ev.id, None)
            log.info("Ereignis beendet", extra={
                "id": ev.id, "f_mhz": round(ev.f_center_hz / 1e6, 3), "dauer_s": round(ev.duration_s, 1),
                "spitze_db": round(ev.peak_db, 1), "tastgrad": round(ev.duty_cycle, 2)})
            self.on_event("ended", ev)

    def _classify(self, ev: Event, ctx: DetectorContext | None) -> None:
        """Vermutungen aller Klassifizierer neu bestimmen (je Klassifizierer höchstens eine)."""
        if ctx is None or not self.classifiers:
            return
        guesses = []
        for c in self.classifiers:
            try:
                guess = c.classify(ev, ctx)
            except Exception:
                log.exception("Fehler im Klassifizierer %s", c.name)
                continue
            if guess is not None:
                guess.classifier = guess.classifier or c.name
                guesses.append(guess)
                key = (guess.classifier, guess.signal_type)
                if key not in self._notified.setdefault(ev.id, set()):
                    self._notified[ev.id].add(key)
                    self.on_notice(f"Ereignis {ev.id}: vermutlich {guess.signal_type} ({guess.detail})", "warn")
        ev.guesses = guesses

    def _end_all(self) -> None:
        ctx = None
        if self.axis is not None and self.baseline is not None and self.baseline.levels is not None \
                and self.excluded is not None:
            ctx = DetectorContext(self.axis, self.baseline.levels, self.excluded, self.params, self.gain_key)
        for d in self.detectors:
            for upd in d.reset():
                self._handle(upd, ctx)

    # --- Speichern / Abfragen ---------------------------------------------------------

    def save(self) -> None:
        self._last_save = time.monotonic()
        if self.baseline is None or not self.baseline.learned:
            return
        try:
            self.baseline.save(self.baseline_path, self.gain_key)
        except OSError as exc:
            log.warning("Grundlinie konnte nicht gespeichert werden: %s", exc)

    def stop(self) -> None:
        self._end_all()
        self.save()

    def list_events(self, limit: int = 200) -> list[Event]:
        return list(self.events)[::-1][:limit]

    def get_event(self, event_id: int) -> Event | None:
        for ev in self.events:
            if ev.id == event_id:
                return ev
        return None

    def status(self) -> dict:
        b = self.baseline
        now = b.last_ts if b is not None and b.last_ts is not None else time.time()
        learning = None if (not self.enabled or b is None) else not b.learned
        return {
            "available": True,
            "enabled": self.enabled,
            "active": self.enabled and b is not None and b.ready,
            "learning": learning,
            "learning_progress": round(b.progress(now), 3) if b else 0.0,
            "learning_remaining_s": round(b.remaining_s(now)) if b else None,
            "baseline_loaded": bool(b and b.loaded),
            "baseline_updated_at": b.updated_at if b else None,
            "active_events": len(self.active),
            "events_total": self.events_total,
            "threshold_db": self.params["threshold_db"],
        }
