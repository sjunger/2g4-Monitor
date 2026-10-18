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
    cfg.data["web"]["password"] = "geheim"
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
    urls = set(re.findall(r"https?://[^\s'\"<>)]+", html))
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
    data = await (await client.get("/api/config")).json()
    assert "password" not in data["web"]
    assert data["web"]["password_set"] is True
    assert data["sweep"]["lna_gain_db"] == 16


async def test_config_aendern_und_speichern(client):
    r = await client.put("/api/config", json={"sweep": {"vga_gain_db": 30}, "display": {"averaging_sweeps": 5}})
    body = await r.json()
    assert r.status == 200, body
    assert body["config"]["sweep"]["vga_gain_db"] == 30
    saved = config_mod.load(client.cfg_path)
    assert saved["sweep"]["vga_gain_db"] == 30
    assert saved["web"]["password"] == "geheim"  # bleibt erhalten


@pytest.mark.parametrize("payload,status", [
    ({"sweep": {"lna_gain_db": 13}}, 400),
    ({"web": {"password": "x"}}, 400),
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
