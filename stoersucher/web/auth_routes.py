"""Zugangsschutz im Webserver: Middleware, Anmeldung, Verwaltung von Passwort und Token.

Öffentlich (ohne Anmeldung): die Oberfläche selbst (``/``, enthält keine Daten), Favicon,
``/api/version``, ``/api/auth`` (Status) und ``/api/auth/login``. Alles andere – alle
Daten-APIs und der WebSocket – erfordert bei aktivem Schutz eine gültige Sitzung oder
den API-Token.

API:
    GET    /api/auth            Status: {required, password_set, token_set, logged_in, …}
    POST   /api/auth/login      {"password": "…"} → setzt das Sitzungs-Cookie
    POST   /api/auth/logout     Sitzungs-Cookie löschen
    PUT    /api/auth/password   {"current": "…", "new": "…"} Passwort setzen/ändern
    DELETE /api/auth/password   {"current": "…"} Passwort entfernen
    POST   /api/auth/token      neuen API-Token erzeugen (wird nur einmal angezeigt)
    DELETE /api/auth/token      API-Token widerrufen
    POST   /api/restart         Programm geordnet neu starten
    POST   /api/shutdown        Programm beenden (nicht im systemd-Dienst)
"""

from __future__ import annotations

import logging
from urllib.parse import urlsplit

from aiohttp import web

from .. import lifecycle
from ..auth import COOKIE_NAME, Auth, check_password_rules, hash_password, hash_token, new_token, verify_password

log = logging.getLogger(__name__)

AUTH_KEY = web.AppKey("auth", Auth)
PUBLIC_PATHS = {"/", "/favicon.ico", "/favicon.svg", "/api/version", "/api/auth", "/api/auth/login"}


def _client_ip(request: web.Request) -> str:
    return request.remote or "?"


def _request_token(request: web.Request) -> str | None:
    h = request.headers.get("Authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return request.headers.get("X-Api-Token") or request.query.get("token")


def authenticated(request: web.Request) -> str | None:
    """Art der Anmeldung ("sitzung", "token") oder ``None``."""
    auth = request.app[AUTH_KEY]
    if auth.check_session(request.cookies.get(COOKIE_NAME)):
        return "sitzung"
    if auth.check_token(_request_token(request)):
        return "token"
    return None


@web.middleware
async def auth_middleware(request: web.Request, handler):
    # Schutz gegen Anfragen fremder Webseiten (CSRF): ändernde Anfragen nur von hier
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            log.warning("Anfrage fremder Herkunft abgewiesen", extra={"origin": origin, "path": request.path})
            raise web.HTTPForbidden(reason="Anfrage von fremder Herkunft")
    auth = request.app[AUTH_KEY]
    if not auth.required or request.path in PUBLIC_PATHS:
        return await handler(request)
    if authenticated(request):
        return await handler(request)
    raise web.HTTPUnauthorized(reason="Anmeldung erforderlich")


def _set_session_cookie(request: web.Request, resp: web.StreamResponse) -> None:
    value, max_age = request.app[AUTH_KEY].make_session()
    # technisch notwendiges Cookie (Anmeldung) – unabhängig vom Cookie-Banner der Ansicht
    resp.set_cookie(COOKIE_NAME, value, max_age=max_age, httponly=True, samesite="Strict", path="/",
                    secure=request.secure)


def _engine(request: web.Request):
    from .server import ENGINE_KEY  # spät importieren (Zyklus vermeiden)
    return request.app[ENGINE_KEY]


def _save_web(request: web.Request, **changes) -> None:
    cfg = _engine(request).cfg
    cfg.data["web"].update(changes)  # direkte Zuweisung: Hashes gehören nicht zur normalen Konfigurations-API
    if cfg.path:
        cfg.save()


async def _json(request: web.Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(reason="Ungültiges JSON") from None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(reason="Erwartet ein JSON-Objekt")
    return body


async def api_auth_status(request: web.Request) -> web.Response:
    auth = request.app[AUTH_KEY]
    host = _engine(request).cfg["web"]["host"]
    return web.json_response({
        "required": auth.required, "password_set": auth.password_set, "token_set": auth.token_set,
        "logged_in": (not auth.required) or bool(authenticated(request)),
        "method": authenticated(request), "network": host not in ("127.0.0.1", "localhost", "::1"),
        "host": host, "port": _engine(request).cfg["web"]["port"],
        "addresses": lifecycle.local_addresses() if (not auth.required or authenticated(request)) else [],
    })


async def api_login(request: web.Request) -> web.Response:
    auth = request.app[AUTH_KEY]
    body = await _json(request)
    ok, msg = auth.login(_client_ip(request), str(body.get("password", "")))
    if not ok:
        status = 429 if "warten" in msg else 401
        return web.json_response({"error": msg}, status=status)
    resp = web.json_response({"ok": True})
    _set_session_cookie(request, resp)
    return resp


async def api_logout(request: web.Request) -> web.Response:
    resp = web.json_response({"ok": True})
    resp.del_cookie(COOKIE_NAME, path="/")
    return resp


async def api_password_set(request: web.Request) -> web.Response:
    auth = request.app[AUTH_KEY]
    body = await _json(request)
    new = str(body.get("new", ""))
    if auth.password_set:
        stored = _engine(request).cfg["web"]["password_hash"]
        if not verify_password(str(body.get("current", "")), stored):
            auth.record_failure(_client_ip(request))
            return web.json_response({"error": "Aktuelles Passwort falsch."}, status=403)
    err = check_password_rules(new)
    if err:
        return web.json_response({"error": err}, status=400)
    _save_web(request, password_hash=hash_password(new))
    log.info("Passwort geändert", extra={"ip": _client_ip(request)})
    resp = web.json_response({"ok": True})
    _set_session_cookie(request, resp)  # alte Sitzungen sind ungültig, diese bleibt angemeldet
    return resp


async def api_password_delete(request: web.Request) -> web.Response:
    auth = request.app[AUTH_KEY]
    body = await _json(request)
    if not auth.password_set:
        return web.json_response({"ok": True})
    if not verify_password(str(body.get("current", "")), _engine(request).cfg["web"]["password_hash"]):
        auth.record_failure(_client_ip(request))
        return web.json_response({"error": "Aktuelles Passwort falsch."}, status=403)
    _save_web(request, password_hash="")
    log.warning("Passwortschutz entfernt", extra={"ip": _client_ip(request)})
    return web.json_response({"ok": True, "required": auth.required})


async def api_token_create(request: web.Request) -> web.Response:
    token = new_token()
    _save_web(request, api_token_hash=hash_token(token))
    log.info("Neuer API-Token erzeugt", extra={"ip": _client_ip(request)})
    resp = web.json_response({"ok": True, "token": token})
    if request.app[AUTH_KEY].required and not request.cookies.get(COOKIE_NAME):
        _set_session_cookie(request, resp)  # wer den Schutz einschaltet, bleibt angemeldet
    return resp


async def api_token_delete(request: web.Request) -> web.Response:
    _save_web(request, api_token_hash="")
    log.info("API-Token widerrufen", extra={"ip": _client_ip(request)})
    return web.json_response({"ok": True})


async def api_restart(request: web.Request) -> web.Response:
    if not lifecycle.request_restart():
        return web.json_response({"error": "Neustart ist in dieser Betriebsart nicht möglich"}, status=409)
    return web.json_response({"ok": True})


async def api_shutdown(request: web.Request) -> web.Response:
    if lifecycle.service_managed():
        return web.json_response({"error": "Läuft als Dienst – bitte mit 'sudo systemctl stop stoersucher' beenden"},
                                 status=409)
    if not lifecycle.request_shutdown():
        return web.json_response({"error": "Beenden ist in dieser Betriebsart nicht möglich"}, status=409)
    return web.json_response({"ok": True})


def setup(app: web.Application, auth: Auth) -> None:
    app[AUTH_KEY] = auth
    app.router.add_get("/api/auth", api_auth_status)
    app.router.add_post("/api/auth/login", api_login)
    app.router.add_post("/api/auth/logout", api_logout)
    app.router.add_put("/api/auth/password", api_password_set)
    app.router.add_delete("/api/auth/password", api_password_delete)
    app.router.add_post("/api/auth/token", api_token_create)
    app.router.add_delete("/api/auth/token", api_token_delete)
    app.router.add_post("/api/restart", api_restart)
    app.router.add_post("/api/shutdown", api_shutdown)
