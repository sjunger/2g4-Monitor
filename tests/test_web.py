import json
import re
import struct

import pytest
from aiohttp import WSMsgType
from aiohttp.test_utils import TestClient, TestServer

from stoersucher import __version__
from stoersucher import config as config_mod
from stoersucher.engine import KIND_FRAME, KIND_WF_HISTORY, Engine
from stoersucher.web.server import STATIC_DIR, create_app


@pytest.fixture
async def client(tmp_path):
    cfg = config_mod.load(tmp_path / "c.toml")
    cfg.update({"simulator": {"sweeps_per_second": 50}, "display": {"max_fps": 20}})
    cfg.save()
    engine = Engine(cfg)
    async with TestClient(TestServer(create_app(engine))) as c:
        c.engine = engine
        c.cfg_path = tmp_path / "c.toml"
        yield c


async def test_version(client):
    r = await client.get("/api/version")
    assert r.status == 200
    assert (await r.json())["version"] == __version__


async def test_index_mit_version_und_sicherheitsheadern(client):
    r = await client.get("/")
    text = await r.text()
    assert r.status == 200
    assert f"Version <span id=\"version\">{__version__}</span>" in text
    assert "__VERSION__" not in text
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]


def test_html_ohne_externe_ressourcen():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    urls = {u for u in re.findall(r"https?://[^\s'\"<>)]+", html) if "${" not in u}  # JS-Vorlagen ausnehmen
    # erlaubt: Impressums-Link und der SVG-Namensraum (kein Abruf)
    assert urls <= {"https://j-lab.io", "http://www.w3.org/2000/svg"}, urls
    assert "<script src" not in html and "<link rel=\"stylesheet\"" not in html
    assert "Copyright Stefan Junger – Weitere Informationen &amp; Impressum" in html
    assert 'target="_blank"' in html


async def test_favicon(client):
    r = await client.get("/favicon.ico")
    assert r.status == 200 and r.content_type == "image/svg+xml"


async def test_status(client):
    data = await (await client.get("/api/status")).json()
    assert data["version"] == __version__
    assert data["source"]["source_type"] == "simulator"
    assert data["source"]["settings"]["antenna_power"] is False
    assert data["monitoring"]["available"] is True
    assert data["monitoring"]["learning"] in (True, None)


async def test_config_maskiert_geheimnisse(client):
    from stoersucher.auth import hash_password
    client.engine.cfg.data["web"]["password_hash"] = hash_password("geheim1", iterations=1000)
    r = await client.get("/api/config")
    assert r.status == 401                       # Schutz jetzt aktiv
    r = await client.post("/api/auth/login", json={"password": "geheim1"})
    assert r.status == 200
    data = await (await client.get("/api/config")).json()
    assert "password_hash" not in data["web"] and "api_token_hash" not in data["web"]
    assert data["web"]["password_set"] is True and data["web"]["api_token_set"] is False
    assert data["sweep"]["lna_gain_db"] == 16


async def test_config_aendern_und_speichern(client):
    r = await client.put("/api/config", json={"sweep": {"vga_gain_db": 30}, "display": {"averaging_sweeps": 5}})
    body = await r.json()
    assert r.status == 200, body
    assert body["config"]["sweep"]["vga_gain_db"] == 30
    saved = config_mod.load(client.cfg_path)
    assert saved["sweep"]["vga_gain_db"] == 30


@pytest.mark.parametrize("payload,status", [
    ({"sweep": {"lna_gain_db": 13}}, 400),
    ({"web": {"password_hash": "x"}}, 400),
    ({"logging": {"level": "DEBUG"}}, 400),
    ({"sweep": 5}, 400),
])
async def test_config_ungueltig(client, payload, status):
    r = await client.put("/api/config", json=payload)
    assert r.status == status
    assert "error" in await r.json()


async def test_config_kein_json(client):
    r = await client.put("/api/config", data="kaputt", headers={"Content-Type": "application/json"})
    assert r.status == 400


async def test_kanalraster(client):
    plans = await (await client.get("/api/channelplans")).json()
    assert {p["id"] for p in plans} >= {"wifi", "bluetooth", "zigbee", "qo100"}


async def test_simulator_stoerer(client):
    r = await client.post("/api/simulator", json={"interferer": "microwave"})
    assert r.status == 200
    assert client.engine.source.params.interferer == "microwave"
    r = await client.post("/api/simulator", json={"interferer": "tx"})
    assert r.status == 400


async def test_unbekannte_api_liefert_json_fehler(client):
    r = await client.get("/api/gibtsnicht")
    assert r.status == 404
    assert "error" in await r.json()


async def test_websocket_live_daten(client):
    ws = await client.ws_connect("/ws")
    hello = json.loads((await ws.receive(timeout=5)).data)
    assert hello["type"] == "hello" and hello["version"] == __version__
    kinds = set()
    for _ in range(40):
        msg = await ws.receive(timeout=5)
        if msg.type == WSMsgType.BINARY:
            kind, seq, ts, n = struct.unpack_from("<B3xIdI4x", msg.data)
            kinds.add(kind)
            if kind == KIND_FRAME:
                assert n == 420 and len(msg.data) == 24 + 3 * 4 * n
                break
        else:
            assert json.loads(msg.data)["type"] in ("axis", "status", "notice", "config", "reset")
    assert KIND_FRAME in kinds
    await ws.close()
    assert len(client.engine.clients) == 0


# --- Speicherung, Verlauf, Export (0.4.0) ------------------------------------------------


def _store_events(client, n=3):
    import time as _t
    from stoersucher.detectors import Event
    evs = []
    for i in range(n):
        e = Event("schwelle", _t.time() - 3600 + i * 600, 2440e6 + i * 10e6, 2445e6 + i * 10e6,
                  end=_t.time() - 3600 + i * 600 + 30 * (i + 1), peak_db=-50 + i, duty_cycle=0.5)
        e.last_seen = e.end
        client.engine.storage.on_event("started", e)
        client.engine.storage.on_event("ended", e)
        evs.append(e)
    return evs


async def test_events_aus_datenbank_mit_filter(client):
    evs = _store_events(client)
    data = await (await client.get("/api/events")).json()
    assert data["total"] == 3 and [e["id"] for e in data["events"]] == [e.id for e in reversed(evs)]
    data = await (await client.get("/api/events?f_min=2455&min_duration=50&sort=duration_s&dir=asc")).json()
    assert [e["id"] for e in data["events"]] == [evs[1].id, evs[2].id]
    detail = await (await client.get(f"/api/events/{evs[0].id}")).json()
    assert detail["id"] == evs[0].id
    r = await client.get("/api/events?f_min=abc")
    assert r.status == 400


async def test_events_loeschen(client):
    import time as _t
    from stoersucher.detectors import Event
    evs = _store_events(client)
    running = Event("schwelle", _t.time() - 10, 2480e6, 2482e6)       # läuft noch (kein Ende)
    client.engine.storage.on_event("started", running)
    # ohne Filter nur mit alle=1
    r = await client.delete("/api/events")
    assert r.status == 400
    # mit Filter: nur passende, abgeschlossene
    r = await client.delete("/api/events?f_min=2455&min_duration=50")
    assert r.status == 200 and (await r.json())["deleted"] == 2
    ids = [e["id"] for e in (await (await client.get("/api/events")).json())["events"]]
    assert ids == [running.id, evs[0].id]
    # alle: das laufende bleibt
    r = await client.delete("/api/events?alle=1")
    assert (await r.json())["deleted"] == 1
    ids = [e["id"] for e in (await (await client.get("/api/events")).json())["events"]]
    assert ids == [running.id]
    # fremde Herkunft wird abgewiesen (wie alle ändernden Anfragen)
    r = await client.delete("/api/events?alle=1", headers={"Origin": "http://evil.example"})
    assert r.status == 403


async def test_events_csv(client):
    _store_events(client)
    r = await client.get("/api/events.csv?min_duration=50")
    text = await r.text()
    assert r.status == 200 and r.content_type == "text/csv"
    assert "attachment" in r.headers["Content-Disposition"]
    lines = text.lstrip("﻿").strip().split("\r\n")
    assert len(lines) == 3 and lines[0].startswith("Nr;")


async def test_history_und_tageszeit(client):
    import asyncio
    await asyncio.sleep(0.3)  # einige Sweeps des Simulators
    h = await (await client.get("/api/history?range=hour")).json()
    assert h["rows"] == 60 and h["bucket_s"] == 60
    assert h["axis"]["num_bins"] == 420 and h["minutes"] >= 1   # laufende Minute
    assert (await client.get("/api/history?range=jahr")).status == 400
    assert (await client.get("/api/history?kind=median")).status == 400
    _store_events(client)
    st = await (await client.get("/api/stats/hourly?days=7")).json()
    assert st["total"] == 3 and len(st["hours"]) == 24 and len(st["weekday_hours"]) == 7


async def test_storage_und_rohdaten(client):
    st = await (await client.get("/api/storage")).json()
    assert st["schema_version"] >= 1 and st["path"].endswith("stoersucher.db")
    assert (await client.get("/api/raw.txt")).status == 404
    r = await client.put("/api/config", json={"storage": {"raw_buffer_minutes": 1}})
    assert r.status == 200
    import asyncio
    await asyncio.sleep(0.5)
    r = await client.get("/api/raw.txt")
    text = await r.text()
    assert r.status == 200 and text.count("\n") >= 20
    assert text.split(", ")[2] == "2400000000"
