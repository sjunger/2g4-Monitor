import asyncio
import sqlite3
import time

import numpy as np
import pytest

from stoersucher import config as config_mod
from stoersucher.detectors import Event, Guess
from stoersucher.model import FrequencyAxis, Sweep
from stoersucher.sources.replay import read_sweeps
from stoersucher.storage import StorageService
from stoersucher.storage.db import SCHEMA_VERSION, Database, HistoryRow, dequantize, quantize
from stoersucher.storage.history import MinuteAggregator, RawBuffer

AXIS = FrequencyAxis(2400e6, 1e6, 100)


def make_event(eid, start, dur=10.0, f_lo=2440e6, f_hi=2450e6, peak=-40.0, active=False):
    lv = np.linspace(-80, -40, AXIS.num_bins).astype(np.float32)
    return Event(detector="schwelle", start=start, f_low_hz=f_lo, f_high_hz=f_hi,
                 end=None if active else start + dur, last_seen=start + dur, peak_db=peak, peak_excess_db=30,
                 peak_ts=start + 1, mean_excess_db=15, duty_cycle=0.5, snapshot_levels=lv,
                 snapshot_baseline=np.full(AXIS.num_bins, -75, np.float32), snapshot_axis=AXIS,
                 gain=(16, 20, False), threshold_db=10, guesses=[Guess("Mikrowelle", 0.6, "Test", "x")], id=eid)


# --- Datenbank ---------------------------------------------------------------------------


def test_schema_und_pragmas(tmp_path):
    db = Database(tmp_path / "a.db")
    assert db.schema_version == SCHEMA_VERSION
    assert db.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert db.conn.execute("PRAGMA auto_vacuum").fetchone()[0] == 2  # INCREMENTAL
    db.close()


def test_migration_von_altem_stand_behaelt_daten(tmp_path):
    path = tmp_path / "alt.db"
    con = sqlite3.connect(path)          # „Version 0“: Datei mit fremder Tabelle
    con.execute("CREATE TABLE notizen (x TEXT)")
    con.execute("INSERT INTO notizen VALUES ('bleibt')")
    con.commit(); con.close()
    db = Database(path)
    assert db.schema_version == SCHEMA_VERSION
    assert db.conn.execute("SELECT x FROM notizen").fetchone()[0] == "bleibt"
    db.save_event(make_event(1, 1000))
    db.close()
    db2 = Database(path)                 # erneutes Öffnen: keine erneute Migration, Daten da
    assert db2.get_event(1) is not None
    db2.close()


def test_neueres_schema_wird_abgelehnt(tmp_path):
    path = tmp_path / "neu.db"
    con = sqlite3.connect(path)
    con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    con.commit(); con.close()
    with pytest.raises(RuntimeError, match="neuerer Version"):
        Database(path)


def test_ereignis_speichern_laden(tmp_path):
    db = Database(tmp_path / "a.db")
    e = make_event(7, 1000.0)
    db.save_event(e)
    got = db.get_event(7)
    assert got.f_center_hz == pytest.approx(2445e6)
    assert got.duration_s == pytest.approx(10)
    assert got.gain == (16, 20, False)
    assert got.guesses[0].signal_type == "Mikrowelle"
    assert got.snapshot_axis == AXIS
    assert np.allclose(got.snapshot_levels, e.snapshot_levels, atol=0.26)  # 0,5-dB-Schritte
    assert np.allclose(got.snapshot_baseline, -75)
    e.end = 1100.0
    db.save_event(e)                      # Aktualisierung statt Duplikat
    assert db.get_event(7).duration_s == pytest.approx(100)
    assert db.max_event_id() == 7
    db.delete_event(7)
    assert db.get_event(7) is None


def test_offene_ereignisse_werden_beim_oeffnen_geschlossen(tmp_path):
    path = tmp_path / "a.db"
    db = Database(path)
    db.save_event(make_event(1, 1000.0, active=True))
    db.touch_event(1, 1042.0)
    db.close()
    db = Database(path)
    e = db.get_event(1)
    assert e.end == pytest.approx(1042.0)


def test_abfrage_filter_sortierung_seiten(tmp_path):
    db = Database(tmp_path / "a.db")
    for i in range(20):
        db.save_event(make_event(i + 1, 1000.0 + i * 100, dur=i + 1, f_lo=2400e6 + i * 4e6,
                                 f_hi=2402e6 + i * 4e6, peak=-60 + i))
    total, evs = db.query_events({}, "start", True, 5, 0)
    assert total == 20 and [e.id for e in evs] == [20, 19, 18, 17, 16]
    total, evs = db.query_events({}, "start", True, 5, 5)
    assert [e.id for e in evs] == [15, 14, 13, 12, 11]
    total, evs = db.query_events({"t_from": 1500, "t_to": 1900}, "start", False, 100, 0)
    assert [e.id for e in evs] == [6, 7, 8, 9, 10]
    total, evs = db.query_events({"f_min_mhz": 2440, "f_max_mhz": 2450}, "start", False, 100, 0)
    assert [e.id for e in evs] == [11, 12, 13]   # 2440–2442, 2444–2446, 2448–2450 überlappen
    total, _ = db.query_events({"min_duration_s": 15}, "start", True, 100, 0)
    assert total == 6
    total, _ = db.query_events({"min_peak_db": -45}, "start", True, 100, 0)
    assert total == 5
    _, evs = db.query_events({}, "duration_s", True, 1, 0)
    assert evs[0].id == 20
    _, evs = db.query_events({}, "gibtsnicht; DROP TABLE events", True, 1, 0)  # unbekannt -> start
    assert evs[0].id == 20
    assert len(db.event_starts({"t_from": 2500})) == 5


def test_quantisierung():
    lv = np.array([-127.5, -100.26, -50.0, -0.5, 10.0], dtype=np.float32)
    back = dequantize(np.frombuffer(quantize(lv), dtype=np.uint8))
    assert back[1] == pytest.approx(-100.26, abs=0.25)
    assert back[2] == pytest.approx(-50.0)
    assert back[4] == pytest.approx(0.0)        # oben begrenzt
    assert np.isnan(dequantize(np.array([0], dtype=np.uint8)))[0]


def test_historie_und_bereinigung(tmp_path):
    db = Database(tmp_path / "a.db")
    now = 100 * 86400.0
    rows = [HistoryRow(int((now - d * 86400) // 60), AXIS, 10, np.full(100, -50, np.float32),
                       np.full(100, -70, np.float32)) for d in (0, 10, 40)]
    assert db.save_history(rows) == 3
    got = db.load_history(0, int(now // 60) + 1)
    assert len(got) == 3 and got[0].axis == AXIS
    assert np.allclose(got[0].max_db, -50) and np.allclose(got[0].mean_db, -70)
    db.save_event(make_event(1, now - 40 * 86400))
    db.save_event(make_event(2, now - 1 * 86400))
    res = db.cleanup(30, now=now)
    assert res == {"events": 1, "history_minutes": 1}
    st = db.stats()
    assert st["events"] == 1 and st["history_minutes"] == 2 and st["size_bytes"] > 0


# --- Verdichtung und Rohdaten -------------------------------------------------------------


def sweep(t, v=-70.0, axis=AXIS):
    return Sweep(t, axis, np.full(axis.num_bins, v, np.float32))


def test_minutenverdichtung():
    agg = MinuteAggregator()
    assert agg.add(sweep(60.0, -80)) is None
    assert agg.add(sweep(90.0, -40)) is None
    row = agg.add(sweep(120.0, -70))              # neue Minute
    assert row.minute == 1 and row.sweeps == 2
    assert np.allclose(row.max_db, -40) and np.allclose(row.mean_db, -60)
    cur = agg.current()
    assert cur.minute == 2 and cur.sweeps == 1
    other = FrequencyAxis(2400e6, 0.5e6, 200)
    row = agg.add(sweep(125.0, -70, axis=other))  # Rasterwechsel schließt die Minute
    assert row.minute == 2 and row.axis == AXIS
    assert agg.flush().axis == other


def test_rohdaten_puffer_und_export_abspielbar(tmp_path):
    raw = RawBuffer(minutes=1, max_sps=5)
    axis = FrequencyAxis(2400e6, 5e6 / 21, 420)
    for i in range(200):                           # 20 s mit 10/s -> auf 5/s ausgedünnt
        raw.add(Sweep(1000 + i * 0.1, axis, np.full(420, -70 + (i % 3), np.float32)))
    assert 95 <= len(raw) <= 101
    path = tmp_path / "roh.txt"
    path.write_text("".join(raw.export_lines()))
    sweeps = list(read_sweeps(path, 2400e6, 2500e6))
    assert len(sweeps) == len(raw)
    assert sweeps[0].axis.num_bins == 420
    assert sweeps[0].levels_db[0] == pytest.approx(-70, abs=0.01)


# --- Speicherdienst -------------------------------------------------------------------------


def make_cfg(tmp_path, **storage):
    cfg = config_mod.load(None)
    cfg.update({"storage": {"data_dir": str(tmp_path), **storage}})
    return cfg


async def test_dienst_ereignisse_und_ids_ueber_neustart(tmp_path):
    svc = StorageService(make_cfg(tmp_path))
    await svc.start()
    e1 = Event("schwelle", time.time(), 2440e6, 2450e6)
    svc.on_event("started", e1)
    e2 = Event("schwelle", time.time(), 2460e6, 2470e6)
    svc.on_event("started", e2)
    svc.on_event("merged", e2)
    e1.end = e1.start + 5
    e1.last_seen = e1.end
    svc.on_event("ended", e1)
    total, evs = await svc.query_events({}, "start", True, 10, 0)
    assert total == 1 and evs[0].id == e1.id and evs[0].duration_s == pytest.approx(5)
    await svc.stop()

    svc2 = StorageService(make_cfg(tmp_path))
    await svc2.start()
    e3 = Event("schwelle", time.time(), 2440e6, 2450e6)
    assert e3.id > e1.id                       # Nummern laufen nach Neustart weiter
    await svc2.stop()


async def test_dienst_historie_heatmap(tmp_path):
    svc = StorageService(make_cfg(tmp_path))
    await svc.start()
    now = time.time()
    t0 = (now // 60 - 5) * 60
    for i in range(5 * 60):                    # 5 Minuten, 1 Sweep/s
        lv = np.full(100, -70, np.float32)
        if i > 120:
            lv[40:50] = -40
        svc.on_sweep(Sweep(t0 + i, AXIS, lv))
    assert len(svc.pending) >= 4               # noch nicht geschrieben (gebündelt)
    h = await svc.history("hour", None)        # enthält auch Ungeschriebenes
    assert h["rows"] == 60 and h["axis"]["num_bins"] == 100 and h["minutes"] >= 5
    import base64
    q = np.frombuffer(base64.b64decode(h["data"]), dtype=np.uint8).reshape(60, 100)
    filled = q[(q > 0).any(axis=1)]
    assert len(filled) >= 5
    assert dequantize(filled[-1])[45] == pytest.approx(-40, abs=0.5)
    assert dequantize(filled[0])[45] == pytest.approx(-70, abs=0.5)
    svc.flush_history()
    await svc.sync()
    assert svc.pending == []
    st = await svc.stats()
    assert st["history_minutes"] >= 4
    mean = await svc.history("hour", None, kind="mean")
    assert mean["kind"] == "mean"
    await svc.stop()


async def test_dienst_csv_und_tageszeit(tmp_path):
    svc = StorageService(make_cfg(tmp_path))
    await svc.start()
    # 12:30 Ortszeit von heute (Europe/Berlin)
    from stoersucher.timeutil import to_local
    def noon_days_ago(k):  # je Kalendertag 12:30 Ortszeit (Sommer-/Winterzeit beachten)
        d = to_local(time.time() - (k + 1) * 86400)
        return d.replace(hour=12, minute=30, second=0, microsecond=0).timestamp()
    for k in range(3):
        e = make_event(100 + k, noon_days_ago(k), dur=61.5)
        svc.on_event("started", e)
        svc.on_event("ended", e)
    text = await svc.events_csv({})
    lines = text.lstrip("﻿").strip().split("\r\n")
    assert lines[0].startswith("Nr;Beginn (lokal);")
    assert len(lines) == 4
    assert ";61,5;" in lines[1] and "12:30:00" in lines[1]
    assert "Mikrowelle (60%, Vermutung)" in lines[1]
    hourly = await svc.hourly(7, {})
    assert hourly["hours"][12] == 3 and hourly["total"] == 3
    assert sum(sum(r) for r in hourly["weekday_hours"]) == 3
    await svc.stop()


async def test_dienst_aufbewahrung_beim_start(tmp_path):
    db = Database(tmp_path / "stoersucher.db")
    db.save_event(make_event(1, time.time() - 40 * 86400))
    db.save_event(make_event(2, time.time() - 86400))
    db.close()
    svc = StorageService(make_cfg(tmp_path, retention_days=30))
    await svc.start()
    await asyncio.sleep(0.2)                    # Bereinigung läuft beim Start
    total, _ = await svc.query_events({}, "start", True, 10, 0)
    assert total == 1
    await svc.stop()


def test_alter_float16_schnappschuss_bleibt_lesbar(tmp_path):
    db = Database(tmp_path / "a.db")
    db.save_event(make_event(1, 1000.0))
    old = np.linspace(-80, -40, AXIS.num_bins).astype(np.float16).tobytes()   # Format bis 0.5.0
    db.conn.execute("UPDATE events SET snap_levels = ? WHERE id = 1", (old,))
    got = db.get_event(1)
    assert np.allclose(got.snapshot_levels, np.linspace(-80, -40, AXIS.num_bins), atol=0.05)


def test_obergrenze_ereignisse(tmp_path):
    db = Database(tmp_path / "a.db")
    for i in range(10):
        db.save_event(make_event(i + 1, 1000.0 + i))
    db.save_event(make_event(11, 999.0, active=True))      # laufende werden nie gelöscht
    res = db.cleanup(3650, now=2000.0, max_events=4)
    total, evs = db.query_events({}, "start", True, 100, 0)
    assert res["events"] == 6 and total == 5                 # 4 neueste + das laufende
    assert {e.id for e in evs} == {7, 8, 9, 10, 11}


def test_verlauf_ereignisse_begrenzt(tmp_path):
    db = Database(tmp_path / "a.db")
    for i in range(30):
        db.save_event(make_event(i + 1, 1000.0 + i * 10, dur=i + 1))
    total, evs = db.events_overlapping(0, 5000, limit=5)
    assert total == 30 and len(evs) == 5
    assert {e.id for e in evs} == {26, 27, 28, 29, 30}       # die längsten
    assert [e.start for e in evs] == sorted(e.start for e in evs)
