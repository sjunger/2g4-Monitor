import os
import stat
import tomllib

import pytest
from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from stoersucher import auth as auth_mod
from stoersucher import config as config_mod
from stoersucher.auth import Auth, hash_password, hash_token, verify_password
from stoersucher.engine import Engine
from stoersucher.lifecycle import local_addresses, sd_notify, watchdog_interval
from stoersucher.web.server import create_app


# --- Bausteine ---------------------------------------------------------------------------


def test_passwort_hash():
    h = hash_password("geheim123", iterations=1000)
    assert h.startswith("pbkdf2_sha256$1000$") and "geheim123" not in h
    assert verify_password("geheim123", h)
    assert not verify_password("falsch", h)
    assert not verify_password("geheim123", "kaputt")
    assert hash_password("x", iterations=1000) != hash_password("x", iterations=1000)  # Salz


def make_auth(tmp_path, **web):
    w = {"password_hash": "", "api_token_hash": "", **web}
    return Auth(lambda: w, lambda: tmp_path), w


def test_sitzung_signiert_und_ablaufend(tmp_path):
    a, w = make_auth(tmp_path, password_hash=hash_password("pw1234", iterations=1000))
    value, max_age = a.make_session(now=1000)
    assert max_age == 30 * 86400
    assert a.check_session(value, now=2000)
    assert not a.check_session(value, now=1000 + max_age + 1)        # abgelaufen
    exp, sig = value.split(".")
    assert not a.check_session(f"{int(exp) + 999}.{sig}", now=2000)  # manipuliert
    assert not a.check_session("unsinn", now=2000) and not a.check_session(None)
    w["password_hash"] = hash_password("anders1", iterations=1000)  # Passwortwechsel
    assert not a.check_session(value, now=2000)
    key = tmp_path / "secret.key"
    assert key.exists() and stat.S_IMODE(os.stat(key).st_mode) == 0o600


def test_token(tmp_path):
    a, w = make_auth(tmp_path)
    assert not a.required
    w["api_token_hash"] = hash_token("abc")
    assert a.required and a.check_token("abc") and not a.check_token("abd") and not a.check_token(None)


def test_sperre_nach_fehlversuchen(tmp_path):
    a, _ = make_auth(tmp_path, password_hash=hash_password("richtig1", iterations=1000))
    for _ in range(auth_mod.MAX_FAILURES):
        ok, msg = a.login("1.2.3.4", "falsch")
        assert not ok
    ok, msg = a.login("1.2.3.4", "richtig1")
    assert not ok and "warten" in msg                  # gesperrt, auch mit richtigem Passwort
    assert a.login("5.6.7.8", "richtig1")[0]           # andere Adresse unbetroffen
    a._locked_until["1.2.3.4"] = 0
    assert a.login("1.2.3.4", "richtig1")[0]


def test_lifecycle_hilfen(monkeypatch):
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    assert sd_notify("READY=1") is False                # ohne systemd wirkungslos
    monkeypatch.setenv("WATCHDOG_USEC", "60000000")
    monkeypatch.setenv("WATCHDOG_PID", str(os.getpid()))
    assert watchdog_interval() == 30
    assert all(not a.startswith("127.") for a in local_addresses())


def test_sd_notify_mit_socket(tmp_path, monkeypatch):
    import socket
    import tempfile
    path = os.path.join(tempfile.mkdtemp(prefix="sd"), "n.sock")  # Unix-Socket-Pfade sind kurz begrenzt
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    srv.bind(path)
    monkeypatch.setenv("NOTIFY_SOCKET", path)
    assert sd_notify("WATCHDOG=1")
    assert srv.recv(100) == b"WATCHDOG=1"
    srv.close()


# --- Konfigurationsmigration ---------------------------------------------------------------


def test_migration_v1_klartext_passwort(tmp_path):
    p = tmp_path / "alt.toml"
    p.write_text('config_version = 1\n[web]\nhost = "0.0.0.0"\npassword = "klartext1"\napi_token = "tok"\n')
    cfg = config_mod.load(p)
    assert cfg["web"]["host"] == "0.0.0.0"
    assert verify_password("klartext1", cfg["web"]["password_hash"])
    assert cfg["web"]["api_token_hash"] == hash_token("tok")
    text = p.read_text()
    assert "klartext1" not in text                      # Klartext aus der Datei entfernt
    assert tomllib.loads(text)["config_version"] == config_mod.CONFIG_VERSION


# --- Webserver ----------------------------------------------------------------------------


@pytest.fixture
async def client(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_mod, "PBKDF2_ITERATIONS", 1000)
    cfg = config_mod.load(tmp_path / "c.toml")
    cfg.update({"simulator": {"sweeps_per_second": 20}, "storage": {"data_dir": str(tmp_path / "data")}})
    engine = Engine(cfg)
    async with TestClient(TestServer(create_app(engine))) as c:
        c.engine = engine
        yield c


async def test_ohne_schutz_alles_offen(client):
    st = await (await client.get("/api/auth")).json()
    assert st["required"] is False and st["logged_in"] is True
    assert (await client.get("/api/status")).status == 200


async def test_passwort_setzen_anmelden_abmelden(client):
    r = await client.put("/api/auth/password", json={"new": "kurz"})
    assert r.status == 400                               # zu kurz
    r = await client.put("/api/auth/password", json={"new": "geheim1"})
    assert r.status == 200                               # setzt gleich eine Sitzung
    assert (await client.get("/api/status")).status == 200
    assert verify_password("geheim1", client.engine.cfg["web"]["password_hash"])
    assert "geheim1" not in (client.engine.cfg.path.read_text())

    await client.post("/api/auth/logout")
    client.session.cookie_jar.clear()
    st = await (await client.get("/api/auth")).json()
    assert st["required"] is True and st["logged_in"] is False and st["addresses"] == []
    assert (await client.get("/api/status")).status == 401
    assert (await client.get("/api/events")).status == 401
    assert (await client.get("/")).status == 200         # Oberfläche selbst ist öffentlich (ohne Daten)
    assert (await client.get("/api/version")).status == 200
    with pytest.raises(WSServerHandshakeError):
        await client.ws_connect("/ws")

    r = await client.post("/api/auth/login", json={"password": "falsch"})
    assert r.status == 401
    r = await client.post("/api/auth/login", json={"password": "geheim1"})
    assert r.status == 200 and "httponly" in r.headers["Set-Cookie"].lower()
    assert (await client.get("/api/status")).status == 200
    ws = await client.ws_connect("/ws")
    assert (await ws.receive_json(timeout=5))["type"] == "hello"
    await ws.close()


async def test_passwort_aendern_erfordert_aktuelles(client):
    await client.put("/api/auth/password", json={"new": "erstes1"})
    r = await client.put("/api/auth/password", json={"current": "falsch", "new": "zweites2"})
    assert r.status == 403
    r = await client.put("/api/auth/password", json={"current": "erstes1", "new": "zweites2"})
    assert r.status == 200
    r = await client.request("DELETE", "/api/auth/password", json={"current": "falsch"})
    assert r.status == 403
    r = await client.request("DELETE", "/api/auth/password", json={"current": "zweites2"})
    assert r.status == 200 and (await r.json())["required"] is False


async def test_api_token(client):
    r = await client.post("/api/auth/token")
    token = (await r.json())["token"]
    assert len(token) > 30
    client.session.cookie_jar.clear()
    assert (await client.get("/api/status")).status == 401
    assert (await client.get("/api/status", headers={"Authorization": f"Bearer {token}"})).status == 200
    assert (await client.get("/api/status", headers={"X-Api-Token": token})).status == 200
    assert (await client.get(f"/api/events.csv?token={token}")).status == 200
    assert (await client.get("/api/status", headers={"Authorization": "Bearer falsch"})).status == 401
    r = await client.post("/api/auth/login", json={"password": token})   # Token auch als Anmeldung
    assert r.status == 200
    r = await client.request("DELETE", "/api/auth/token")
    assert r.status == 200 and client.engine.cfg["web"]["api_token_hash"] == ""


async def test_fremde_herkunft_abgewiesen(client):
    r = await client.put("/api/config", json={"display": {"max_fps": 5}}, headers={"Origin": "http://boese.example"})
    assert r.status == 403
    r = await client.put("/api/config", json={"display": {"max_fps": 5}},
                         headers={"Origin": f"http://{client.server.host}:{client.server.port}"})
    assert r.status == 200


async def test_neustart_ohne_hauptprogramm(client):
    import stoersucher.lifecycle as lc
    lc._shutdown = None
    r = await client.post("/api/restart")
    assert r.status == 409


async def test_beenden_nicht_als_dienst_und_ohne_hauptprogramm(client, monkeypatch):
    import stoersucher.lifecycle as lc
    lc._shutdown = None
    assert (await client.post("/api/shutdown")).status == 409
    called = []
    lc._shutdown = lambda: called.append(1)
    monkeypatch.setenv("INVOCATION_ID", "abc")              # systemd-Dienst
    r = await client.post("/api/shutdown")
    assert r.status == 409 and "systemctl" in (await r.json())["error"] and not called
    assert (await (await client.get("/api/status")).json())["service_managed"] is True
    monkeypatch.delenv("INVOCATION_ID")
    assert (await client.post("/api/shutdown")).status == 200 and called == [1]
    lc._shutdown = None
