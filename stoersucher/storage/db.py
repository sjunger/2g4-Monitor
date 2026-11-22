"""SQLite-Speicher: Ereignisse und verdichtete Spektrumhistorie.

- **Schemaversion** über ``PRAGMA user_version``; Migrationen in :data:`MIGRATIONS`
  werden beim Öffnen der Reihe nach angewendet, bestehende Daten bleiben erhalten.
- **WAL-Modus** und ``synchronous=NORMAL`` (schonend für SD-Karten, robust bei Absturz).
- **Ereignisse:** eine Zeile je Ereignis; beim Beginn eingefügt, beim Ende aktualisiert.
  Spektrum-Schnappschuss und Grundlinie als uint8-Binärblock in 0,5-dB-Schritten (wie die
  Historie; ältere Einträge im float16-Format werden anhand der Länge erkannt).
- **Historie:** eine Zeile je Minute mit Maximum und Mittelwert je Bin als uint8-Block
  (0,5-dB-Schritte, 0 = keine Daten). 420 Bins → rund 0,9 kB je Minute, 30 Tage ≈ 40 MB.

Alle Methoden sind synchron und threadsicher (eine Verbindung, eine Sperre); die Engine
ruft sie über ``asyncio.to_thread`` auf, damit die Ereignisschleife nicht blockiert.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

import numpy as np

from ..bands import non_eu_sql
from ..detectors import Event, Guess
from ..model import FrequencyAxis

if TYPE_CHECKING:
    from ..occupancy import Occupancy

log = logging.getLogger(__name__)

SCHEMA_VERSION = 2

# Migrationen: Zielversion -> SQL-Anweisungen. Neue Versionen nur anhängen, nie ändern.
MIGRATIONS: dict[int, list[str]] = {
    1: [
        """CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)""",
        """CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY,
            detector TEXT NOT NULL,
            start REAL NOT NULL,
            end_ts REAL,
            last_seen REAL,
            f_low_hz REAL NOT NULL,
            f_high_hz REAL NOT NULL,
            peak_db REAL, peak_excess_db REAL, peak_ts REAL,
            mean_excess_db REAL, duty_cycle REAL, threshold_db REAL,
            lna_gain_db INTEGER, vga_gain_db INTEGER, amp_enable INTEGER,
            guesses TEXT,
            snap_axis TEXT, snap_levels BLOB, snap_baseline BLOB
        )""",
        """CREATE INDEX IF NOT EXISTS idx_events_start ON events(start)""",
        """CREATE TABLE IF NOT EXISTS history (
            minute INTEGER PRIMARY KEY,
            axis_start REAL NOT NULL, axis_bw REAL NOT NULL, bins INTEGER NOT NULL,
            sweeps INTEGER NOT NULL,
            max_q BLOB NOT NULL, mean_q BLOB NOT NULL
        )""",
    ],
    # 1.4.0: Dauerbelegungen (in der Grundlinie steckende Dauersender)
    2: [
        """CREATE TABLE IF NOT EXISTS occupancies (
            id INTEGER PRIMARY KEY,
            f_low_hz REAL NOT NULL,
            f_high_hz REAL NOT NULL,
            first_seen REAL NOT NULL,
            last_seen REAL NOT NULL,
            peak_elev_db REAL, mean_elev_db REAL,
            active INTEGER NOT NULL DEFAULT 0
        )""",
        """CREATE INDEX IF NOT EXISTS idx_occupancies_last_seen ON occupancies(last_seen)""",
    ],
}

# Quantisierung der Historie: q = round((dB + 127,5) · 2), 1..255; 0 = keine Daten
Q_OFFSET = 127.5


def quantize(levels: np.ndarray) -> bytes:
    q = np.clip(np.round((levels + Q_OFFSET) * 2), 1, 255).astype(np.uint8)
    return q.tobytes()


def dequantize(q: np.ndarray) -> np.ndarray:
    out = q.astype(np.float32) / 2 - Q_OFFSET
    out[q == 0] = np.nan
    return out


def _decode_snapshot(blob: bytes, n: int) -> np.ndarray:
    """Schnappschuss lesen: uint8 (ab 1.0.0) oder float16 (0.4/0.5), erkannt an der Länge."""
    if len(blob) == 2 * n:
        return np.frombuffer(blob, dtype=np.float16).astype(np.float32)
    out = dequantize(np.frombuffer(blob, dtype=np.uint8))
    return np.nan_to_num(out, nan=-Q_OFFSET)


@dataclass
class HistoryRow:
    minute: int
    axis: FrequencyAxis
    sweeps: int
    max_db: np.ndarray
    mean_db: np.ndarray


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        new = not self.path.exists()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            if new:
                # muss vor dem Anlegen der Tabellen gesetzt werden
                self.conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
            self.conn.execute("PRAGMA journal_mode = WAL")
            self.conn.execute("PRAGMA synchronous = NORMAL")
            self.conn.execute("PRAGMA foreign_keys = ON")
            self._migrate()
            self._close_dangling()

    # --- Schema --------------------------------------------------------------------

    @property
    def schema_version(self) -> int:
        return int(self.conn.execute("PRAGMA user_version").fetchone()[0])

    def _migrate(self) -> None:
        current = self.schema_version
        if current > SCHEMA_VERSION:
            raise RuntimeError(f"Datenbank {self.path} stammt aus neuerer Version (Schema {current} > "
                               f"{SCHEMA_VERSION}) – bitte Software aktualisieren")
        for version in range(current + 1, SCHEMA_VERSION + 1):
            log.info("Datenbank-Migration auf Schema %d", version, extra={"path": str(self.path)})
            self.conn.execute("BEGIN")
            try:
                for sql in MIGRATIONS[version]:
                    self.conn.execute(sql)
                self.conn.execute(f"PRAGMA user_version = {version}")
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def _close_dangling(self) -> None:
        """Ereignisse ohne Ende (Programmabbruch) mit dem zuletzt gesehenen Zeitpunkt schließen."""
        cur = self.conn.execute("UPDATE events SET end_ts = COALESCE(last_seen, start) WHERE end_ts IS NULL")
        if cur.rowcount:
            log.info("Offene Ereignisse nach Neustart geschlossen", extra={"anzahl": cur.rowcount})
        # Dauerbelegungen sind nach einem Neustart erst wieder aktiv, wenn sie erneut gefunden werden
        self.conn.execute("UPDATE occupancies SET active = 0 WHERE active = 1")

    def close(self) -> None:
        with self._lock:
            try:
                self.conn.execute("PRAGMA optimize")
            finally:
                self.conn.close()

    # --- Ereignisse --------------------------------------------------------------------

    def max_event_id(self) -> int:
        with self._lock:
            return int(self.conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0])

    @staticmethod
    def _event_values(e: Event) -> dict[str, Any]:
        snap_axis = json.dumps(e.snapshot_axis.to_dict()) if e.snapshot_axis is not None else None
        return {
            "id": e.id, "detector": e.detector, "start": e.start, "end_ts": e.end, "last_seen": e.last_seen,
            "f_low_hz": e.f_low_hz, "f_high_hz": e.f_high_hz, "peak_db": e.peak_db,
            "peak_excess_db": e.peak_excess_db, "peak_ts": e.peak_ts, "mean_excess_db": e.mean_excess_db,
            "duty_cycle": e.duty_cycle, "threshold_db": e.threshold_db,
            "lna_gain_db": int(e.gain[0]), "vga_gain_db": int(e.gain[1]), "amp_enable": int(bool(e.gain[2])),
            "guesses": json.dumps([g.to_dict() for g in e.guesses]),
            "snap_axis": snap_axis,
            "snap_levels": quantize(e.snapshot_levels) if e.snapshot_levels is not None else None,
            "snap_baseline": quantize(e.snapshot_baseline) if e.snapshot_baseline is not None else None,
        }

    def save_event(self, e: Event) -> None:
        """Ereignis einfügen oder vollständig aktualisieren."""
        v = self._event_values(e)
        cols = ", ".join(v)
        marks = ", ".join(f":{k}" for k in v)
        updates = ", ".join(f"{k} = excluded.{k}" for k in v if k != "id")
        with self._lock:
            self.conn.execute(f"INSERT INTO events ({cols}) VALUES ({marks}) "
                              f"ON CONFLICT(id) DO UPDATE SET {updates}", v)

    def touch_event(self, event_id: int, last_seen: float) -> None:
        with self._lock:
            self.conn.execute("UPDATE events SET last_seen = ? WHERE id = ?", (last_seen, event_id))

    def delete_event(self, event_id: int) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM events WHERE id = ?", (event_id,))

    @staticmethod
    def _row_to_event(r: sqlite3.Row, snapshot: bool) -> Event:
        e = Event(detector=r["detector"], start=r["start"], f_low_hz=r["f_low_hz"], f_high_hz=r["f_high_hz"],
                  end=r["end_ts"], last_seen=r["last_seen"] or r["start"], peak_db=r["peak_db"],
                  peak_excess_db=r["peak_excess_db"], peak_ts=r["peak_ts"] or 0.0,
                  mean_excess_db=r["mean_excess_db"], duty_cycle=r["duty_cycle"],
                  gain=(r["lna_gain_db"], r["vga_gain_db"], bool(r["amp_enable"])),
                  threshold_db=r["threshold_db"] or 0.0,
                  guesses=[Guess(**g) for g in json.loads(r["guesses"] or "[]")], id=r["id"])
        if snapshot and r["snap_axis"]:
            a = json.loads(r["snap_axis"])
            e.snapshot_axis = FrequencyAxis(a["start_hz"], a["bin_width_hz"], a["num_bins"])
            e.snapshot_levels = _decode_snapshot(r["snap_levels"], e.snapshot_axis.num_bins)
            if r["snap_baseline"]:
                e.snapshot_baseline = _decode_snapshot(r["snap_baseline"], e.snapshot_axis.num_bins)
        return e

    def get_event(self, event_id: int) -> Event | None:
        with self._lock:
            r = self.conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        return self._row_to_event(r, snapshot=True) if r else None

    SORT_COLUMNS = {
        "start": "start", "duration_s": "(COALESCE(end_ts, last_seen, start) - start)",
        "f_center_mhz": "(f_low_hz + f_high_hz)", "bandwidth_mhz": "(f_high_hz - f_low_hz)",
        "peak_db": "peak_db", "mean_excess_db": "mean_excess_db", "duty_cycle": "duty_cycle", "id": "id",
    }

    @staticmethod
    def _filter_sql(f: dict) -> tuple[str, list]:
        where, args = [], []
        if f.get("t_from") is not None:
            where.append("start >= ?"); args.append(float(f["t_from"]))
        if f.get("t_to") is not None:
            where.append("start <= ?"); args.append(float(f["t_to"]))
        if f.get("f_min_mhz") is not None:   # Ereignis überlappt den Frequenzbereich
            where.append("f_high_hz >= ?"); args.append(float(f["f_min_mhz"]) * 1e6)
        if f.get("f_max_mhz") is not None:
            where.append("f_low_hz <= ?"); args.append(float(f["f_max_mhz"]) * 1e6)
        if f.get("min_duration_s") is not None:
            where.append("(COALESCE(end_ts, last_seen, start) - start) >= ?"); args.append(float(f["min_duration_s"]))
        if f.get("min_peak_db") is not None:
            where.append("peak_db >= ?"); args.append(float(f["min_peak_db"]))
        if f.get("non_eu"):   # nur Ereignisse überwiegend außerhalb der EU-Zuteilung
            cond, cargs = non_eu_sql()
            where.append(cond); args += cargs
        return (" WHERE " + " AND ".join(where)) if where else "", args

    def query_events(self, filters: dict | None = None, sort: str = "start", desc: bool = True,
                     limit: int = 200, offset: int = 0) -> tuple[int, list[Event]]:
        filters = filters or {}
        where, args = self._filter_sql(filters)
        order = self.SORT_COLUMNS.get(sort, "start")
        sql = (f"SELECT id, detector, start, end_ts, last_seen, f_low_hz, f_high_hz, peak_db, peak_excess_db, "
               f"peak_ts, mean_excess_db, duty_cycle, threshold_db, lna_gain_db, vga_gain_db, amp_enable, "
               f"guesses, NULL AS snap_axis, NULL AS snap_levels, NULL AS snap_baseline FROM events{where} "
               f"ORDER BY {order} {'DESC' if desc else 'ASC'}, id DESC LIMIT ? OFFSET ?")
        with self._lock:
            total = int(self.conn.execute(f"SELECT COUNT(*) FROM events{where}", args).fetchone()[0])
            rows = self.conn.execute(sql, [*args, int(limit), int(offset)]).fetchall()
        return total, [self._row_to_event(r, snapshot=False) for r in rows]

    def delete_events(self, filters: dict | None = None) -> int:
        """Abgeschlossene Ereignisse löschen, die zu den Filtern passen (ohne Filter: alle).
        Laufende Ereignisse (``end_ts`` leer) bleiben. Gibt die Anzahl zurück."""
        where, args = self._filter_sql(filters or {})
        cond = (where + " AND " if where else " WHERE ") + "end_ts IS NOT NULL"
        with self._lock:
            return int(self.conn.execute(f"DELETE FROM events{cond}", args).rowcount)

    def event_starts(self, filters: dict | None = None) -> list[float]:
        where, args = self._filter_sql(filters or {})
        with self._lock:
            return [r[0] for r in self.conn.execute(f"SELECT start FROM events{where}", args)]

    def events_overlapping(self, t_from: float, t_to: float, limit: int = 2000,
                           f_min_hz: float = 0.0, f_max_hz: float = 1e12) -> tuple[int, list[Event]]:
        """Ereignisse im Zeitraum (und Frequenzbereich); bei sehr vielen nur die längsten ``limit``."""
        cond = "start <= ? AND COALESCE(end_ts, last_seen, start) >= ? AND f_high_hz >= ? AND f_low_hz <= ?"
        args = (t_to, t_from, f_min_hz, f_max_hz)
        with self._lock:
            total = int(self.conn.execute(f"SELECT COUNT(*) FROM events WHERE {cond}", args).fetchone()[0])
            rows = self.conn.execute(
                "SELECT id, detector, start, end_ts, last_seen, f_low_hz, f_high_hz, peak_db, peak_excess_db, peak_ts, "
                "mean_excess_db, duty_cycle, threshold_db, lna_gain_db, vga_gain_db, amp_enable, guesses, "
                "NULL AS snap_axis, NULL AS snap_levels, NULL AS snap_baseline FROM events "
                f"WHERE {cond} ORDER BY (COALESCE(end_ts, last_seen, start) - start) DESC LIMIT ?",
                (*args, limit)).fetchall()
        return total, sorted((self._row_to_event(r, snapshot=False) for r in rows), key=lambda e: e.start)

    # --- Historie -------------------------------------------------------------------------

    def save_history(self, rows: Iterable[HistoryRow]) -> int:
        data = [(r.minute, r.axis.start_hz, r.axis.bin_width_hz, r.axis.num_bins, r.sweeps,
                 quantize(r.max_db), quantize(r.mean_db)) for r in rows]
        if not data:
            return 0
        with self._lock:
            self.conn.execute("BEGIN")
            self.conn.executemany("INSERT OR REPLACE INTO history VALUES (?, ?, ?, ?, ?, ?, ?)", data)
            self.conn.execute("COMMIT")
        return len(data)

    def load_history(self, minute_from: int, minute_to: int) -> list[HistoryRow]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM history WHERE minute >= ? AND minute < ? ORDER BY minute",
                                     (minute_from, minute_to)).fetchall()
        out = []
        for r in rows:
            axis = FrequencyAxis(r["axis_start"], r["axis_bw"], r["bins"])
            out.append(HistoryRow(r["minute"], axis, r["sweeps"],
                                  dequantize(np.frombuffer(r["max_q"], dtype=np.uint8)),
                                  dequantize(np.frombuffer(r["mean_q"], dtype=np.uint8))))
        return out

    # --- Dauerbelegungen ----------------------------------------------------------------------

    def save_occupancy(self, o: "Occupancy") -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO occupancies (id, f_low_hz, f_high_hz, first_seen, last_seen, peak_elev_db, "
                "mean_elev_db, active) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "f_low_hz = excluded.f_low_hz, f_high_hz = excluded.f_high_hz, first_seen = excluded.first_seen, "
                "last_seen = excluded.last_seen, peak_elev_db = excluded.peak_elev_db, "
                "mean_elev_db = excluded.mean_elev_db, active = excluded.active",
                (o.id, o.f_low_hz, o.f_high_hz, o.first_seen, o.last_seen, o.peak_elev_db, o.mean_elev_db,
                 int(o.active)))

    def load_occupancies(self, since: float = 0.0, f_min_hz: float = 0.0, f_max_hz: float = 1e12) -> list["Occupancy"]:
        from ..occupancy import Occupancy
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM occupancies WHERE last_seen >= ? AND f_high_hz >= ? AND f_low_hz <= ? "
                "ORDER BY active DESC, last_seen DESC", (since, f_min_hz, f_max_hz)).fetchall()
        return [Occupancy(r["f_low_hz"], r["f_high_hz"], r["first_seen"], r["last_seen"], r["peak_elev_db"] or 0.0,
                          r["mean_elev_db"] or 0.0, bool(r["active"]), r["id"]) for r in rows]

    def max_occupancy_id(self) -> int:
        with self._lock:
            return int(self.conn.execute("SELECT COALESCE(MAX(id), 0) FROM occupancies").fetchone()[0])

    # --- Aufbewahrung und Statistik ---------------------------------------------------------

    def cleanup(self, retention_days: float, now: float | None = None, max_events: int = 0) -> dict:
        cutoff = (now or time.time()) - retention_days * 86400
        with self._lock:
            ev = self.conn.execute("DELETE FROM events WHERE start < ? AND end_ts IS NOT NULL", (cutoff,)).rowcount
            if max_events > 0:
                # Obergrenze: älteste abgeschlossene Ereignisse über der Grenze löschen
                ev += self.conn.execute(
                    "DELETE FROM events WHERE end_ts IS NOT NULL AND id IN (SELECT id FROM events ORDER BY start DESC "
                    "LIMIT -1 OFFSET ?)", (int(max_events),)).rowcount
            hi = self.conn.execute("DELETE FROM history WHERE minute < ?", (int(cutoff // 60),)).rowcount
            self.conn.execute("DELETE FROM occupancies WHERE active = 0 AND last_seen < ?", (cutoff,))
            if ev or hi:
                self.conn.execute("PRAGMA incremental_vacuum")
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if ev or hi:
            log.info("Alte Daten bereinigt", extra={"ereignisse": ev, "minuten": hi, "tage": retention_days})
        return {"events": ev, "history_minutes": hi}

    def stats(self) -> dict:
        with self._lock:
            ev = self.conn.execute("SELECT COUNT(*), MIN(start) FROM events").fetchone()
            hi = self.conn.execute("SELECT COUNT(*), MIN(minute), MAX(minute) FROM history").fetchone()
        size = sum(p.stat().st_size for p in (self.path, Path(str(self.path) + "-wal")) if p.exists())
        return {
            "path": str(self.path), "size_bytes": size, "schema_version": SCHEMA_VERSION,
            "events": ev[0], "oldest_event": ev[1],
            "history_minutes": hi[0], "history_from": hi[1] * 60 if hi[1] is not None else None,
            "history_to": (hi[2] + 1) * 60 if hi[2] is not None else None,
        }
