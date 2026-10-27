"""Dauerbelegungen: in der Grundlinie steckende Dauersender."""

import sqlite3
import time

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer

from stoersucher import config as config_mod
from stoersucher.baseline import Baseline
from stoersucher.engine import Engine
from stoersucher.model import FrequencyAxis, Sweep, SweepSettings
from stoersucher.monitor import Monitor
from stoersucher.occupancy import Occupancy, OccupancyTracker, find_regions, local_floor
from stoersucher.sources.simulator import SimulatorParams, SweepGenerator
from stoersucher.storage.db import MIGRATIONS, SCHEMA_VERSION, Database
from stoersucher.web.server import create_app

S24 = SweepSettings()
S5 = SweepSettings(freq_min_mhz=5150, freq_max_mhz=5925, bin_width_hz=1_000_000)


# --- Bausteine ------------------------------------------------------------------------------


def test_lokaler_boden_folgt_welligkeit_und_ignoriert_buckel():
    f = np.arange(400)
    lv = (-75 + 1.5 * np.cos(2 * np.pi * f / 84)).astype(np.float32)   # HackRF-Welligkeit
    lv[200:320] = -45                                                 # 30 MHz breiter Buckel
    floor = local_floor(lv, 0.25)
    assert np.all(np.abs(floor[:150] - lv[:150]) < 3.5)
    assert floor[260] < -70                                           # Boden bleibt unten


def test_bereiche_mit_luecken():
    e = np.zeros(20)
    e[[3, 4, 6, 12]] = 10
    assert find_regions(e, np.full(20, 6.0)) == [(3, 6), (12, 12)]


def baseline_with(settings, interferer="", minutes=1.5, sps=10, **kw):
    ax = settings.expected_axis()
    g = SweepGenerator(ax, SimulatorParams(seed=4, interferer=interferer, **kw), settings)
    b = Baseline(ax, window_minutes=60, learning_minutes=1)
    for i in range(int(minutes * 60 * sps)):
        b.add(Sweep(i / sps, ax, g.generate(i / sps)))
    assert b.ready
    return ax, b.levels


@pytest.mark.parametrize("settings,interferer,kw,center,non_eu,video", [
    (S24, "carrier", {"carrier_freq_mhz": 2488}, 2488, True, False),
    (S5, "video58", {}, 5800, False, True),
])
def test_dauersender_aus_der_lernphase_wird_gefunden(settings, interferer, kw, center, non_eu, video):
    ax, levels = baseline_with(settings, interferer, **kw)
    tr = OccupancyTracker(ax)
    changes = tr.update(levels, 100.0)
    assert [k for k, _ in changes] == ["new"]
    d = changes[0][1].to_dict()
    assert abs(d["f_center_mhz"] - center) < 1 and d["peak_elev_db"] > 20
    assert bool(d["non_eu"]) is non_eu
    assert bool(d["guesses"]) is video
    if video:
        assert d["guesses"][0]["signal_type"] == "Funkvideo 5,8 GHz" and "Kanal F4" in d["guesses"][0]["detail"]


@pytest.mark.parametrize("settings", [S24, S5])
def test_ohne_stoerer_und_mit_normalem_wlan_keine_dauerbelegung(settings):
    ax, levels = baseline_with(settings)
    assert OccupancyTracker(ax).update(levels, 100.0) == []


def test_hysterese_beenden_und_wiederaufnahme():
    ax = FrequencyAxis(2400e6, 1e6, 100)
    quiet = np.full(100, -75, np.float32)
    loud = quiet.copy()
    loud[40:50] = -50
    tr = OccupancyTracker(ax, miss_limit=3)
    assert [k for k, _ in tr.update(loud, 0)] == ["new"]
    occ = tr.active[0]
    weak = quiet.copy()
    weak[40:50] = -70.5                       # 4,5 dB: unter 6, aber über 6 − 2 (Hysterese)
    assert [k for k, _ in tr.update(weak, 10)] == ["updated"]
    assert [k for k, _ in tr.update(quiet, 20)] == []
    assert [k for k, _ in tr.update(quiet, 30)] == []
    assert [k for k, _ in tr.update(quiet, 40)] == ["ended"]
    assert not occ.active and tr.active == []
    changes = tr.update(loud, 50)              # taucht wieder auf: gleiche Nummer, kein „new“
    assert [k for k, _ in changes] == ["resumed"]
    assert changes[0][1].id == occ.id and changes[0][1].first_seen == 0


def test_ausschlussbereich_wird_uebersprungen():
    ax = FrequencyAxis(2400e6, 1e6, 100)
    lv = np.full(100, -75, np.float32)
    lv[40:50] = -50
    excl = np.zeros(100, bool)
    excl[35:55] = True
    assert OccupancyTracker(ax).update(lv, 0, excl) == []


# --- Überwachung --------------------------------------------------------------------------


def run_monitor(tmp_path, known=None, minutes=1.5):
    cfg = config_mod.load(None)
    cfg.update({"monitor": {"learning_minutes": 1}, "storage": {"data_dir": str(tmp_path)}})
    ax = S5.expected_axis()
    g = SweepGenerator(ax, SimulatorParams(seed=2, interferer="video58", bluetooth=False), S5)
    notices, occ_events = [], []
    m = Monitor(cfg, S5.gain_key, on_notice=lambda t, l: notices.append(t),
                on_occupancy=lambda k, o: occ_events.append((k, o.id)))
    if known is not None:
        m.set_known_occupancies(known, max(k.id for k in known) if known else 0)
    for i in range(int(minutes * 60 * 10)):
        m.on_sweep(Sweep(i / 10, ax, g.generate(i / 10)))
    return m, notices, occ_events


def test_monitor_meldet_neue_dauerbelegung_einmal(tmp_path):
    m, notices, occ = run_monitor(tmp_path)
    neu = [n for n in notices if n.startswith("Neue Dauerbelegung")]
    assert len(neu) == 1 and "5800" in neu[0] and "Funkvideo" in neu[0]
    assert m.status()["active_occupancies"] == 1
    assert [k for k, _ in occ].count("new") == 1
    m.stop()
    assert occ[-1][0] == "ended"


def test_bekannte_dauerbelegung_ohne_erneuten_hinweis(tmp_path):
    old = Occupancy(5792e6, 5808e6, first_seen=1000.0, last_seen=2000.0, active=False, id=7)
    m, notices, occ = run_monitor(tmp_path, known=[old])
    assert not any(n.startswith("Neue Dauerbelegung") for n in notices)
    assert ("resumed", 7) in occ
    assert m.occupancies()[0].first_seen == 1000.0


# --- Datenbank und API ----------------------------------------------------------------------


def test_migration_von_schema_1(tmp_path):
    path = tmp_path / "alt.db"
    con = sqlite3.connect(path)
    for sql in MIGRATIONS[1]:
        con.execute(sql)
    con.execute("PRAGMA user_version = 1")
    con.commit(); con.close()
    db = Database(path)
    assert db.schema_version == SCHEMA_VERSION == 2
    o = Occupancy(2487e6, 2489e6, 10.0, 20.0, 40.0, 35.0, True, 3)
    db.save_occupancy(o)
    o.last_seen, o.active = 30.0, False
    db.save_occupancy(o)                        # Aktualisierung, kein Duplikat
    got = db.load_occupancies()
    assert len(got) == 1 and got[0].last_seen == 30.0 and not got[0].active and db.max_occupancy_id() == 3
    assert db.load_occupancies(f_min_hz=5e9, f_max_hz=6e9) == []
    db.cleanup(1, now=10 * 86400)
    assert db.load_occupancies() == []


def test_nach_neustart_nicht_mehr_aktiv(tmp_path):
    db = Database(tmp_path / "a.db")
    db.save_occupancy(Occupancy(2487e6, 2489e6, 10.0, 20.0, active=True, id=1))
    db.close()
    assert Database(tmp_path / "a.db").load_occupancies()[0].active is False


async def test_api_occupancy(tmp_path):
    cfg = config_mod.load(None)
    cfg.update({"storage": {"data_dir": str(tmp_path)}, "monitor": {"learning_minutes": 1},
                "sweep": {"band": "5g"}})
    engine = Engine(cfg)
    async with TestClient(TestServer(create_app(engine))) as client:
        await engine._stop_source()             # Simulator-Quelle anhalten, Sweeps selbst einspeisen
        ax = S5.expected_axis()
        g = SweepGenerator(ax, SimulatorParams(seed=2, interferer="video58", bluetooth=False), S5)
        t0 = time.time() - 120
        for i in range(900):
            t = t0 + i / 10
            engine._on_sweep(Sweep(t, ax, g.generate(t), i))
        d = await (await client.get("/api/occupancy")).json()
        assert d["band"] == "5g" and len(d["items"]) == 1
        item = d["items"][0]
        assert item["active"] and abs(item["f_center_mhz"] - 5800) < 1 and item["guesses"]
        assert (await (await client.get("/api/status")).json())["monitoring"]["active_occupancies"] == 1
        assert engine.hello_message()["occupancies"][0]["id"] == item["id"]
        assert (await (await client.get("/api/occupancy?band=2g4")).json())["items"] == []
        assert (await client.get("/api/occupancy?band=x")).status == 400
