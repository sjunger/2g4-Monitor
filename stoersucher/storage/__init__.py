"""Speicherdienst: verbindet Engine/Überwachung mit der SQLite-Datenbank.

Schonender Schreibbetrieb (SD-Karte im Raspberry Pi):
- Historie wird gesammelt und nur alle ``history_flush_s`` Sekunden (Standard 5 min)
  in einer Transaktion geschrieben.
- Ereignisse werden beim Beginn und beim Ende geschrieben; laufende Ereignisse nur
  einmal pro Minute mit dem Zeitpunkt „zuletzt gesehen“ (für den Fall eines Absturzes).
- Alle Schreibvorgänge laufen nacheinander in einem Hintergrund-Thread.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import csv
import io
import logging
import math
import time
from pathlib import Path
from typing import Callable

import numpy as np

from ..config import Config
from ..bands import non_eu_label
from ..detectors import Event, set_next_event_id
from ..model import Sweep
from ..timeutil import fmt_local, fmt_utc_iso, to_local
from .db import Database, HistoryRow, quantize
from .history import MinuteAggregator, RawBuffer

log = logging.getLogger(__name__)

DB_NAME = "stoersucher.db"
TOUCH_INTERVAL_S = 60
CLEANUP_INTERVAL_S = 6 * 3600

# Verlaufsansichten: Zeitraum (s) und Zeilenbreite (s)
HISTORY_RANGES = {"hour": (3600, 60), "day": (86400, 120), "week": (7 * 86400, 900)}


class StorageService:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.db: Database | None = None
        self.aggregator = MinuteAggregator()
        self.pending: list[HistoryRow] = []
        self.raw: RawBuffer | None = None
        self._queue: asyncio.Queue[Callable[[], object]] | None = None
        self._tasks: list[asyncio.Task] = []
        self._touched: dict[int, float] = {}
        self.last_flush: float | None = None
        self._configure_raw()

    @property
    def path(self) -> Path:
        return Path(self.cfg["storage"]["data_dir"]) / DB_NAME

    def _configure_raw(self) -> None:
        minutes = float(self.cfg["storage"]["raw_buffer_minutes"])
        if minutes <= 0:
            self.raw = None
        elif self.raw is None or self.raw.minutes != minutes:
            self.raw = RawBuffer(minutes, float(self.cfg["storage"]["raw_buffer_sps"]))

    def apply_config(self) -> None:
        self._configure_raw()

    # --- Lebenszyklus ----------------------------------------------------------------

    async def start(self) -> None:
        self.db = await asyncio.to_thread(Database, self.path)
        set_next_event_id(await asyncio.to_thread(self.db.max_event_id) + 1)
        self._queue = asyncio.Queue()
        self._tasks = [asyncio.create_task(self._writer(), name="db-writer"),
                       asyncio.create_task(self._periodic(), name="db-periodic")]
        log.info("Datenbank geöffnet", extra={"path": str(self.path)})

    async def stop(self) -> None:
        if self.db is None:
            return
        row = self.aggregator.flush()
        if row is not None:
            self.pending.append(row)
        self.flush_history()
        for t in self._tasks[1:]:
            t.cancel()
        if self._queue is not None:
            await self._queue.join()  # alle Schreibvorgänge abarbeiten
        self._tasks[0].cancel()
        for t in self._tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
        await asyncio.to_thread(self.db.close)
        self.db = None

    def _submit(self, fn: Callable[[], object]) -> None:
        if self._queue is not None:
            self._queue.put_nowait(fn)

    async def _writer(self) -> None:
        assert self._queue is not None
        while True:
            fn = await self._queue.get()
            try:
                await asyncio.to_thread(fn)
            except Exception:
                log.exception("Fehler beim Schreiben in die Datenbank")
            finally:
                self._queue.task_done()

    async def _periodic(self) -> None:
        await self.cleanup()
        last_cleanup = time.monotonic()
        while True:
            await asyncio.sleep(float(self.cfg["storage"]["history_flush_s"]))
            self.flush_history()
            if time.monotonic() - last_cleanup > CLEANUP_INTERVAL_S:
                await self.cleanup()
                last_cleanup = time.monotonic()

    async def cleanup(self) -> dict:
        assert self.db is not None
        st = self.cfg["storage"]
        return await asyncio.to_thread(self.db.cleanup, float(st["retention_days"]), None, int(st["max_events"]))

    # --- Eingänge ------------------------------------------------------------------------

    def on_sweep(self, sweep: Sweep) -> None:
        row = self.aggregator.add(sweep)
        if row is not None:
            self.pending.append(row)
        if self.raw is not None:
            self.raw.add(sweep)

    def flush_history(self) -> None:
        if not self.pending or self.db is None:
            return
        rows, self.pending = self.pending, []
        db = self.db
        self._submit(lambda: db.save_history(rows))
        self.last_flush = time.time()

    def on_occupancy(self, kind: str, occ) -> None:
        """Dauerbelegung speichern (neu/übernommen/beendet sofort, laufende höchstens je Minute)."""
        db = self.db
        if db is None:
            return
        key = -occ.id  # eigener Schlüsselraum neben den Ereignisnummern
        if kind == "updated" and time.monotonic() - self._touched.get(key, 0) < TOUCH_INTERVAL_S:
            return
        self._touched[key] = time.monotonic()
        snapshot = copy.copy(occ)   # Stand zum Zeitpunkt des Aufrufs speichern
        self._submit(lambda: db.save_occupancy(snapshot))
        if kind == "ended":
            self._touched.pop(key, None)

    async def load_occupancies(self, since: float = 0.0, f_range_mhz: tuple[float, float] | None = None) -> list:
        assert self.db is not None
        await self.sync()
        lo, hi = (f_range_mhz[0] * 1e6, f_range_mhz[1] * 1e6) if f_range_mhz else (0.0, 1e12)
        return await asyncio.to_thread(self.db.load_occupancies, since, lo, hi)

    async def max_occupancy_id(self) -> int:
        assert self.db is not None
        return await asyncio.to_thread(self.db.max_occupancy_id)

    def on_event(self, kind: str, ev: Event) -> None:
        db = self.db
        if db is None:
            return
        if kind in ("started", "ended"):
            self._submit(lambda: db.save_event(ev))
            self._touched[ev.id] = time.monotonic()
            if kind == "ended":
                self._touched.pop(ev.id, None)
        elif kind == "updated":
            if time.monotonic() - self._touched.get(ev.id, 0) >= TOUCH_INTERVAL_S:
                self._touched[ev.id] = time.monotonic()
                last = ev.last_seen
                self._submit(lambda: db.touch_event(ev.id, last))
        elif kind == "merged":
            self._touched.pop(ev.id, None)
            self._submit(lambda: db.delete_event(ev.id))

    async def sync(self) -> None:
        """Warten, bis alle bisher angestoßenen Schreibvorgänge erledigt sind."""
        if self._queue is not None:
            await self._queue.join()

    # --- Abfragen ----------------------------------------------------------------------------

    async def query_events(self, filters: dict, sort: str, desc: bool, limit: int, offset: int):
        assert self.db is not None
        await self.sync()
        return await asyncio.to_thread(self.db.query_events, filters, sort, desc, limit, offset)

    async def delete_events(self, filters: dict) -> int:
        assert self.db is not None
        await self.sync()   # ausstehende Schreibvorgänge zuerst (z. B. gerade beendete Ereignisse)
        return await asyncio.to_thread(self.db.delete_events, filters)

    async def get_event(self, event_id: int) -> Event | None:
        assert self.db is not None
        await self.sync()
        return await asyncio.to_thread(self.db.get_event, event_id)

    async def stats(self) -> dict:
        assert self.db is not None
        st = await asyncio.to_thread(self.db.stats)
        st.update({
            "pending_minutes": len(self.pending), "last_flush": self.last_flush,
            "retention_days": self.cfg["storage"]["retention_days"],
            "raw_buffer_minutes": self.cfg["storage"]["raw_buffer_minutes"],
            "raw_buffer_sweeps": len(self.raw) if self.raw else 0,
        })
        return st

    async def events_csv(self, filters: dict, sort: str = "start", desc: bool = False) -> str:
        """CSV für Tabellenkalkulation (deutsches Format: Semikolon, Dezimalkomma)."""
        assert self.db is not None
        await self.sync()
        _, events = await asyncio.to_thread(self.db.query_events, filters, sort, desc, 1_000_000, 0)
        out = io.StringIO()
        out.write("﻿")  # BOM, damit Excel UTF-8 erkennt
        w = csv.writer(out, delimiter=";", lineterminator="\r\n")
        w.writerow(["Nr", "Beginn (lokal)", "Ende (lokal)", "Beginn (UTC)", "Dauer (s)", "Frequenz unten (MHz)",
                    "Frequenz oben (MHz)", "Mitte (MHz)", "Bandbreite (MHz)", "Spitzenpegel (dB rel.)",
                    "Überschreitung (dB)", "Mittel über Grundlinie (dB)", "Tastverhältnis (%)", "LNA (dB)",
                    "VGA (dB)", "Vorverstärker", "Detektor", "Vermutung", "Außerhalb EU-Zuteilung"])

        def num(v: float, d: int) -> str:
            return f"{v:.{d}f}".replace(".", ",")
        for e in events:
            w.writerow([e.id, fmt_local(e.start), fmt_local(e.end), fmt_utc_iso(e.start), num(e.duration_s, 1),
                        num(e.f_low_hz / 1e6, 3), num(e.f_high_hz / 1e6, 3), num(e.f_center_hz / 1e6, 3),
                        num(e.bandwidth_hz / 1e6, 3), num(e.peak_db, 1), num(e.peak_excess_db, 1),
                        num(e.mean_excess_db, 1), num(e.duty_cycle * 100, 0), e.gain[0], e.gain[1],
                        "an" if e.gain[2] else "aus", e.detector,
                        ", ".join(f"{g.signal_type} ({g.confidence:.0%}, Vermutung)" for g in e.guesses),
                        non_eu_label(e.f_low_hz / 1e6, e.f_high_hz / 1e6) or ""])
        return out.getvalue()

    async def hourly(self, days: float, filters: dict) -> dict:
        """Ereignisse je Tagesstunde (0–23, lokale Zeit) und je Wochentag × Stunde."""
        assert self.db is not None
        await self.sync()
        f = dict(filters, t_from=time.time() - days * 86400)
        starts = await asyncio.to_thread(self.db.event_starts, f)
        hours = [0] * 24
        matrix = [[0] * 24 for _ in range(7)]  # Montag = 0
        for ts in starts:
            dt = to_local(ts)
            hours[dt.hour] += 1
            matrix[dt.weekday()][dt.hour] += 1
        return {"days": days, "total": len(starts), "hours": hours, "weekday_hours": matrix}

    async def history(self, range_name: str, end: float | None, kind: str = "max",
                      f_range_mhz: tuple[float, float] | None = None) -> dict:
        """Heatmap Frequenz × Zeit. Zeilen chronologisch (älteste zuerst), Werte uint8 base64.

        ``f_range_mhz`` wählt ein Band: nur Minuten, deren Raster diesen Bereich überlappt."""
        assert self.db is not None
        span, bucket = HISTORY_RANGES[range_name]
        now = time.time()
        end = min(end or now, now)
        end = math.ceil(end / bucket) * bucket
        start = end - span
        await self.sync()
        rows = await asyncio.to_thread(self.db.load_history, int(start // 60), int(end // 60) + 1)
        # noch nicht geschriebene Minuten und die laufende Minute ergänzen
        extra = list(self.pending)
        cur = self.aggregator.current()
        if cur is not None:
            extra.append(cur)
        seen = {r.minute for r in rows}
        rows += [r for r in extra if r.minute not in seen and start // 60 <= r.minute < end // 60 + 1]
        rows.sort(key=lambda r: r.minute)
        f_lo, f_hi = (f_range_mhz[0] * 1e6, f_range_mhz[1] * 1e6) if f_range_mhz else (0.0, 1e12)
        if f_range_mhz:
            rows = [r for r in rows if r.axis.start_hz < f_hi and r.axis.stop_hz > f_lo]
        events_total, events = await asyncio.to_thread(self.db.events_overlapping, start, end, 2000, f_lo, f_hi)
        result = {"range": range_name, "start": start, "end": end, "bucket_s": bucket,
                  "rows": int(span // bucket), "kind": kind, "axis": None, "data": "", "skipped_minutes": 0,
                  "minutes": 0, "events": [e.to_dict() for e in events], "events_total": events_total}
        if not rows:
            return result
        axis = rows[-1].axis  # neuestes Raster; abweichende Minuten werden übersprungen
        n_rows = int(span // bucket)
        grid_max = np.full((n_rows, axis.num_bins), np.nan, dtype=np.float32)
        grid_sum = np.zeros((n_rows, axis.num_bins), dtype=np.float64)
        grid_cnt = np.zeros(n_rows, dtype=np.int64)
        skipped = used = 0
        for r in rows:
            if r.axis != axis:
                skipped += 1
                continue
            b = int((r.minute * 60 - start) // bucket)
            if not 0 <= b < n_rows:
                continue
            used += 1
            grid_max[b] = np.fmax(grid_max[b], r.max_db)
            grid_sum[b] += np.nan_to_num(r.mean_db, nan=-127.5)
            grid_cnt[b] += 1
        if kind == "mean":
            with np.errstate(invalid="ignore", divide="ignore"):
                grid = (grid_sum / grid_cnt[:, None]).astype(np.float32)
            grid[grid_cnt == 0] = np.nan
        else:
            grid = grid_max
        q = np.frombuffer(quantize(np.nan_to_num(grid, nan=-999)), dtype=np.uint8).copy()
        q[np.isnan(grid).ravel()] = 0
        result.update(axis=axis.to_dict(), data=base64.b64encode(q.tobytes()).decode("ascii"),
                      skipped_minutes=skipped, minutes=used)
        return result

    def raw_export(self) -> str:
        if self.raw is None:
            return ""
        return "".join(self.raw.export_lines())
