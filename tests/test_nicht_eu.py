"""Kennzeichnung von Aktivität außerhalb der EU-Zuteilung (z. B. nicht zugelassene Geräte)."""

import json
import sqlite3
import time

import pytest
from aiohttp.test_utils import TestClient, TestServer

from stoersucher import config as config_mod
from stoersucher.bands import non_eu_label, non_eu_sql
from stoersucher.channels import get_plan
from stoersucher.detectors import Event
from stoersucher.engine import Client, Engine
from stoersucher.web.server import create_app


@pytest.mark.parametrize("lo,hi,erwartet", [
    (2402, 2422, False),    # WLAN 1
    (2462, 2482, False),    # WLAN 13, Ausläufer bis knapp unter die Grenze
    (2440, 2500, False),    # breiter Mikrowellen-Buckel, nur Rand oberhalb 2483,5
    (2473, 2495, True),     # WLAN-Kanal 14 (Japan)
    (2481, 2489, True),     # Mitte oberhalb 2483,5 MHz
    (2486, 2488, True),     # schmaler Träger im Bereich außerhalb ISM
    (5170, 5190, False),    # WLAN 36
    (5795, 5805, False),    # Funkvideo im SRD-Bereich
    (5880, 5900, True),     # erweiterter Bereich 5 GHz
    (5860, 5890, True),     # Mitte 5875 = Grenze
])
def test_regel(lo, hi, erwartet):
    assert bool(non_eu_label(lo, hi)) is erwartet


def test_sql_regel_stimmt_mit_python_ueberein():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE events (f_low_hz REAL, f_high_hz REAL)")
    import itertools
    cases = [(lo, lo + w) for lo, w in itertools.product(range(2440, 2500, 3), (1, 4, 10, 25, 60))] + \
            [(lo, lo + w) for lo, w in itertools.product(range(5840, 5925, 5), (1, 8, 20, 40))]
    con.executemany("INSERT INTO events VALUES (?, ?)", [(a * 1e6, b * 1e6) for a, b in cases])
    cond, args = non_eu_sql()
    got = {(round(a / 1e6), round(b / 1e6)) for a, b in con.execute(f"SELECT * FROM events WHERE {cond}", args)}
    assert got == {c for c in cases if non_eu_label(*c)}


def test_raster_2g4():
    reg = get_plan("reg24").channels
    ext = [c for c in reg if c.style == "extended"]
    assert len(ext) == 1 and (ext[0].f_low_mhz, ext[0].f_high_mhz) == (2483.5, 2500) and ext[0].highlight
    assert [c.f_center_mhz for c in get_plan("video24").channels] == [2414, 2432, 2450, 2468]


def test_ereignis_traegt_kennzeichnung():
    assert Event("schwelle", 0, 2473e6, 2495e6).to_dict()["non_eu"].startswith("außerhalb ISM")
    assert Event("schwelle", 0, 2427e6, 2447e6).to_dict()["non_eu"] is None


@pytest.fixture
async def client(tmp_path):
    cfg = config_mod.load(None)
    cfg.update({"storage": {"data_dir": str(tmp_path)}, "simulator": {"sweeps_per_second": 20}})
    engine = Engine(cfg)
    async with TestClient(TestServer(create_app(engine))) as c:
        c.engine = engine
        yield c


async def test_filter_csv_und_hinweis(client):
    e = client.engine
    probe = Client(maxsize=100)
    e.clients.add(probe)
    now = time.time()
    evs = [Event("schwelle", now - 100, 2427e6, 2447e6, end=now - 90),       # WLAN 6
           Event("schwelle", now - 80, 2473e6, 2495e6, end=now - 70),        # Kanal 14
           Event("schwelle", now - 60, 5880e6, 5900e6, end=now - 50)]        # 5 GHz erweitert
    for ev in evs:
        ev.last_seen = ev.end
        e._on_event("started", ev)
        e._on_event("ended", ev)
    data = await (await client.get("/api/events?non_eu=1")).json()
    assert {x["id"] for x in data["events"]} == {evs[1].id, evs[2].id}
    alle = await (await client.get("/api/events")).json()
    assert {x["id"]: bool(x["non_eu"]) for x in alle["events"]} == {evs[0].id: False, evs[1].id: True, evs[2].id: True}
    csv = (await (await client.get("/api/events.csv?non_eu=1")).text()).lstrip("\ufeff").strip().split("\r\n")
    assert csv[0].endswith("Außerhalb EU-Zuteilung") and len(csv) == 3 and "außerhalb ISM" in csv[1]
    msgs = [json.loads(m) for m in list(probe.queue._queue) if isinstance(m, str)]
    hinweise = [m["text"] for m in msgs if m.get("type") == "notice" and m.get("level") == "warn"]
    assert len(hinweise) == 2 and all("außerhalb der EU-Zuteilung" in h for h in hinweise)
