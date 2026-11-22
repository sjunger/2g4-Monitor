"""Webserver (aiohttp): liefert die Oberfläche, die REST-API und den WebSocket.

REST-API:
    GET  /api/version        Versionsnummer
    GET  /api/status         Status von Quelle, Überwachung, Clients
    GET  /api/config         Konfiguration (Passwörter maskiert)
    PUT  /api/config         Änderungen übernehmen, z. B. {"sweep": {"lna_gain_db": 24}}
    GET  /api/channelplans   Kanalraster
    POST /api/simulator      Störer im Simulator umschalten {"interferer": "microwave"}
    GET  /api/events         Ereignisse aus der Datenbank: {total, events}; Filter (alle optional):
                             from, to (Unix-Zeit), f_min, f_max (MHz), min_duration (s), min_peak (dB),
                             non_eu=1 (nur außerhalb der EU-Zuteilung),
                             sort (start|duration_s|f_center_mhz|bandwidth_mhz|peak_db|…), dir (asc|desc),
                             limit, offset
    GET  /api/events.csv     dieselben Filter als CSV (Semikolon, Dezimalkomma)
    GET  /api/events/{id}    ein Ereignis mit Spektrum-Schnappschuss
    POST /api/monitor/relearn  Grundlinie neu lernen
    GET  /api/history        Heatmap: range (hour|day|week), end (Unix-Zeit), kind (max|mean), band (2g4|5g|13cm|6cm)
    GET  /api/stats/hourly   Ereignisse je Tagesstunde: days, Filter wie /api/events
    GET  /api/storage        Datenbank-Statistik
    GET  /api/occupancy      Dauerbelegungen: band (2g4|5g|13cm|6cm, Standard: aktuelles Band), days (Standard 7)
    GET  /api/raw.txt        Rohdaten-Ringpuffer im Format von hackrf_sweep
WebSocket:
    GET  /ws                 Live-Daten (JSON-Text und Binärrahmen, siehe engine.py)
"""

from __future__ import annotations

import asyncio
import copy
import logging
import time
from pathlib import Path

from aiohttp import WSMsgType, web

from .. import APP_NAME, __version__, lifecycle
from ..auth import Auth
from ..bands import BANDS, band_range
from ..channels import get_plans
from ..config import ConfigError
from ..engine import Client, Engine
from . import auth_routes

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
ENGINE_KEY = web.AppKey("engine", Engine)
SOCKETS_KEY = web.AppKey("sockets", set)

# Favicon: stilisierte Antenne mit Funkwellen und Spektrum (auch inline in index.html)
FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<rect width="64" height="64" rx="12" fill="#0f172a"/>'
    '<path d="M6 52 L14 46 L20 49 L26 30 L30 44 L34 14 L38 42 L42 34 L48 47 L58 50" '
    'fill="none" stroke="#22d3ee" stroke-width="4" stroke-linejoin="round" stroke-linecap="round"/>'
    '<circle cx="34" cy="14" r="5" fill="#f97316"/>'
    '</svg>'
)

# Keine externen Ressourcen zulassen (die Oberfläche ist vollständig eigenständig)
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'none'")

# Abschnitte, die über die API geändert werden dürfen
EDITABLE_SECTIONS = {"source", "sweep", "esp32", "simulator", "display", "monitor", "web", "storage"}
SECRET_KEYS = {("web", "password_hash"), ("web", "api_token_hash")}


@web.middleware
async def security_headers(request: web.Request, handler):
    try:
        resp = await handler(request)
    except web.HTTPException as exc:
        if request.path.startswith("/api/"):
            resp = web.json_response({"error": exc.reason}, status=exc.status)
        else:
            raise
    if not isinstance(resp, web.WebSocketResponse):
        resp.headers.setdefault("Content-Security-Policy", CSP)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
    return resp


_index_cache: dict[str, object] = {"mtime": None, "html": ""}


def _index_html() -> str:
    """index.html laden (bei geänderter Datei neu – praktisch bei der Entwicklung)."""
    path = STATIC_DIR / "index.html"
    mtime = path.stat().st_mtime
    if _index_cache["mtime"] != mtime:
        html = path.read_text(encoding="utf-8")
        _index_cache["html"] = html.replace("__VERSION__", __version__)
        _index_cache["mtime"] = mtime
    return str(_index_cache["html"])


async def index(request: web.Request) -> web.Response:
    html = _index_html()
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-cache"})


async def favicon(request: web.Request) -> web.Response:
    return web.Response(text=FAVICON_SVG, content_type="image/svg+xml",
                        headers={"Cache-Control": "max-age=86400"})


async def api_version(request: web.Request) -> web.Response:
    return web.json_response({"name": APP_NAME, "version": __version__})


async def api_status(request: web.Request) -> web.Response:
    return web.json_response(request.app[ENGINE_KEY].status())


def _public_config(engine: Engine) -> dict:
    data = copy.deepcopy(engine.cfg.to_dict())
    for section, key in SECRET_KEYS:
        data[section][key.replace("_hash", "") + "_set"] = bool(data[section].pop(key, ""))
    return data


async def api_config_get(request: web.Request) -> web.Response:
    return web.json_response(_public_config(request.app[ENGINE_KEY]))


async def api_config_put(request: web.Request) -> web.Response:
    engine = request.app[ENGINE_KEY]
    try:
        changes = await request.json()
    except ValueError:
        return web.json_response({"error": "Ungültiges JSON"}, status=400)
    if not isinstance(changes, dict) or not all(isinstance(v, dict) for v in changes.values()):
        return web.json_response({"error": "Erwartet: {abschnitt: {schlüssel: wert}}"}, status=400)
    for section, values in changes.items():
        if section not in EDITABLE_SECTIONS:
            return web.json_response({"error": f"Abschnitt nicht änderbar: {section}"}, status=400)
        for key in values:
            if (section, key) in SECRET_KEYS:
                # Zugangsschutz wird über /api/auth/… verwaltet
                return web.json_response({"error": f"{section}.{key} ist hier nicht änderbar"}, status=400)
    try:
        notes = await engine.apply_config(changes)
    except ConfigError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    return web.json_response({"ok": True, "notes": notes, "config": _public_config(engine)})


async def api_channelplans(request: web.Request) -> web.Response:
    return web.json_response([p.to_dict() for p in get_plans()])


async def api_simulator(request: web.Request) -> web.Response:
    engine = request.app[ENGINE_KEY]
    try:
        body = await request.json()
        engine.set_interferer(str(body.get("interferer", "")))
    except (ValueError, AttributeError) as exc:
        return web.json_response({"error": str(exc)}, status=400)
    return web.json_response({"ok": True, "interferer": engine.cfg["simulator"]["interferer"]})


_FILTER_PARAMS = {"from": "t_from", "to": "t_to", "f_min": "f_min_mhz", "f_max": "f_max_mhz",
                  "min_duration": "min_duration_s", "min_peak": "min_peak_db"}


def _filters(request: web.Request) -> dict:
    out: dict = {}
    if request.query.get("non_eu", "") in ("1", "true", "ja"):
        out["non_eu"] = True
    for param, key in _FILTER_PARAMS.items():
        v = request.query.get(param, "").strip().replace(",", ".")
        if v:
            try:
                out[key] = float(v)
            except ValueError:
                raise web.HTTPBadRequest(reason=f"Ungültiger Wert für {param}: {v}") from None
    return out


def _int_param(request: web.Request, name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(request.query.get(name, default))))
    except ValueError:
        raise web.HTTPBadRequest(reason=f"{name} muss eine Zahl sein") from None


async def api_events(request: web.Request) -> web.Response:
    engine = request.app[ENGINE_KEY]
    filters = _filters(request)
    limit = _int_param(request, "limit", 200, 1, 5000)
    offset = _int_param(request, "offset", 0, 0, 10_000_000)
    sort = request.query.get("sort", "start")
    desc = request.query.get("dir", "desc") != "asc"
    total, events = await engine.storage.query_events(filters, sort, desc, limit, offset)
    active = engine.monitor.active
    # laufende Ereignisse mit aktuellen Werten aus dem Speicher statt dem Stand beim Beginn
    data = [active[e.id].to_dict() if e.id in active else e.to_dict() for e in events]
    return web.json_response({"total": total, "offset": offset, "events": data})


async def api_events_delete(request: web.Request) -> web.Response:
    """Abgeschlossene Ereignisse löschen – dieselben Filter wie ``GET /api/events``.

    Ohne Filter muss ``alle=1`` gesetzt sein (Schutz vor versehentlichem Löschen aller).
    Laufende Ereignisse, Verlauf, Dauerbelegungen und Grundlinien bleiben unberührt.
    """
    engine = request.app[ENGINE_KEY]
    filters = _filters(request)
    if not filters and request.query.get("alle", "") not in ("1", "true", "ja"):
        return web.json_response({"error": "Ohne Filter nur mit alle=1"}, status=400)
    deleted = await engine.storage.delete_events(filters)
    log.info("Ereignisse gelöscht", extra={"anzahl": deleted, "filter": filters})
    engine.broadcast_json({"type": "events_deleted", "deleted": deleted})
    return web.json_response({"ok": True, "deleted": deleted})


async def api_events_csv(request: web.Request) -> web.Response:
    engine = request.app[ENGINE_KEY]
    text = await engine.storage.events_csv(_filters(request), request.query.get("sort", "start"),
                                           request.query.get("dir", "asc") == "desc")
    name = time.strftime("stoersucher_ereignisse_%Y%m%d_%H%M.csv")
    return web.Response(text=text, content_type="text/csv", charset="utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})


async def api_event(request: web.Request) -> web.Response:
    engine = request.app[ENGINE_KEY]
    try:
        event_id = int(request.match_info["id"])
    except ValueError:
        return web.json_response({"error": "Ungültige Ereignis-Nummer"}, status=400)
    ev = engine.monitor.active.get(event_id) or await engine.storage.get_event(event_id)
    if ev is None:
        return web.json_response({"error": "Ereignis nicht gefunden"}, status=404)
    return web.json_response(ev.to_dict(snapshot=True))


async def api_history(request: web.Request) -> web.Response:
    engine = request.app[ENGINE_KEY]
    range_name = request.query.get("range", "day")
    if range_name not in ("hour", "day", "week"):
        return web.json_response({"error": "range muss hour, day oder week sein"}, status=400)
    kind = request.query.get("kind", "max")
    if kind not in ("max", "mean"):
        return web.json_response({"error": "kind muss max oder mean sein"}, status=400)
    end = request.query.get("end")
    try:
        end_ts = float(end) if end else None
    except ValueError:
        return web.json_response({"error": "end muss eine Unix-Zeit sein"}, status=400)
    band = request.query.get("band", "")
    f_range = band_range(band) if band else None
    if band and f_range is None:
        return web.json_response({"error": f"Unbekanntes Band: {band}"}, status=400)
    return web.json_response(await engine.storage.history(range_name, end_ts, kind, f_range))


async def api_occupancy(request: web.Request) -> web.Response:
    """Dauerbelegungen: aktive (aktuelle Werte) und in den letzten ``days`` Tagen beendete."""
    engine = request.app[ENGINE_KEY]
    band = request.query.get("band", "") or engine.cfg["sweep"]["band"]
    f_range = band_range(band)
    if f_range is None:
        if request.query.get("band"):
            return web.json_response({"error": f"Unbekanntes Band: {band}"}, status=400)
        s = engine.cfg["sweep"]
        f_range = (s["freq_min_mhz"], s["freq_max_mhz"])
    days = _int_param(request, "days", 7, 1, 3650)
    stored = await engine.storage.load_occupancies(time.time() - days * 86400, f_range)
    lo, hi = f_range[0] * 1e6, f_range[1] * 1e6
    live = {o.id: o for o in engine.monitor.occupancies() if o.overlaps(lo, hi)}
    items = [live.pop(o.id).to_dict() if o.id in live else o.to_dict() for o in stored]
    items = [o.to_dict() for o in live.values()] + items   # noch nicht gespeicherte aktive zuerst
    items.sort(key=lambda d: (not d["active"], -d["last_seen"]))
    return web.json_response({"band": band, "f_min_mhz": f_range[0], "f_max_mhz": f_range[1],
                              "threshold_db": engine.cfg["monitor"]["occupancy_threshold_db"], "items": items})


async def api_bands(request: web.Request) -> web.Response:
    return web.json_response([b.to_dict() for b in BANDS.values()])


async def api_hourly(request: web.Request) -> web.Response:
    engine = request.app[ENGINE_KEY]
    days = _int_param(request, "days", 30, 1, 3650)
    return web.json_response(await engine.storage.hourly(days, _filters(request)))


async def api_storage(request: web.Request) -> web.Response:
    return web.json_response(await request.app[ENGINE_KEY].storage.stats())


async def api_raw(request: web.Request) -> web.Response:
    storage = request.app[ENGINE_KEY].storage
    if storage.raw is None:
        return web.json_response({"error": "Rohdaten-Ringpuffer ist ausgeschaltet "
                                           "(Einstellungen → Speicherung)"}, status=404)
    text = await asyncio.to_thread(storage.raw_export)
    name = time.strftime("stoersucher_roh_%Y%m%d_%H%M.txt")
    return web.Response(text=text, content_type="text/plain",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})


async def api_relearn(request: web.Request) -> web.Response:
    engine = request.app[ENGINE_KEY]
    engine.monitor.relearn("auf Anforderung")
    return web.json_response({"ok": True, "monitoring": engine.monitor.status()})


async def websocket(request: web.Request) -> web.WebSocketResponse:
    engine = request.app[ENGINE_KEY]
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20)
    await ws.prepare(request)
    client = Client()
    peer = request.remote
    log.info("WebSocket verbunden", extra={"peer": peer})

    async def sender() -> None:
        while True:
            msg = await client.queue.get()
            if isinstance(msg, bytes):
                await ws.send_bytes(msg)
            else:
                await ws.send_str(msg)

    send_task = asyncio.create_task(sender())
    request.app[SOCKETS_KEY].add(ws)
    engine.add_client(client)
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT and msg.data == "ping":
                await ws.send_str('{"type":"pong"}')
            elif msg.type == WSMsgType.ERROR:
                break
    finally:
        request.app[SOCKETS_KEY].discard(ws)
        engine.remove_client(client)
        send_task.cancel()
        try:
            await send_task
        except (asyncio.CancelledError, ConnectionResetError, RuntimeError):
            pass
        log.info("WebSocket getrennt", extra={"peer": peer, "verworfen": client.dropped})
    return ws


def create_app(engine: Engine) -> web.Application:
    app = web.Application(middlewares=[security_headers, auth_routes.auth_middleware])
    app[ENGINE_KEY] = engine
    app[SOCKETS_KEY] = set()
    auth_routes.setup(app, Auth(lambda: engine.cfg["web"], lambda: engine.cfg["storage"]["data_dir"]))
    _index_html()  # beim Start prüfen, dass die Datei vorhanden ist
    app.router.add_get("/", index)
    app.router.add_get("/favicon.ico", favicon)
    app.router.add_get("/favicon.svg", favicon)
    app.router.add_get("/api/version", api_version)
    app.router.add_get("/api/status", api_status)
    app.router.add_get("/api/config", api_config_get)
    app.router.add_put("/api/config", api_config_put)
    app.router.add_get("/api/channelplans", api_channelplans)
    app.router.add_get("/api/bands", api_bands)
    app.router.add_get("/api/occupancy", api_occupancy)
    app.router.add_post("/api/simulator", api_simulator)
    app.router.add_get("/api/events", api_events)
    app.router.add_delete("/api/events", api_events_delete)
    app.router.add_get("/api/events.csv", api_events_csv)
    app.router.add_get("/api/events/{id}", api_event)
    app.router.add_post("/api/monitor/relearn", api_relearn)
    app.router.add_get("/api/history", api_history)
    app.router.add_get("/api/stats/hourly", api_hourly)
    app.router.add_get("/api/storage", api_storage)
    app.router.add_get("/api/raw.txt", api_raw)
    app.router.add_get("/ws", websocket)

    async def on_startup(app: web.Application) -> None:
        await engine.start()

    async def on_shutdown(app: web.Application) -> None:
        # offene WebSockets aktiv schließen – sonst wartet das Beenden auf deren Zeitüberschreitung
        for ws in list(app[SOCKETS_KEY]):
            await ws.close(code=1001, message=b"Server wird beendet")

    async def on_cleanup(app: web.Application) -> None:
        await engine.stop()

    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)
    app.on_cleanup.append(on_cleanup)
    return app


async def run_server(engine: Engine, host: str, port: int) -> None:
    """Server starten und laufen lassen, bis die Task abgebrochen wird."""
    app = create_app(engine)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host, port)
    await site.start()
    urls = [f"http://localhost:{port}/"]
    network = host not in ("127.0.0.1", "localhost", "::1")
    if network:
        addrs = lifecycle.local_addresses() if host in ("0.0.0.0", "::", "") else [host]
        urls += [f"http://{a}:{port}/" for a in addrs]
    log.info("Weboberfläche bereit", extra={"urls": " ".join(urls)})
    print(f"{APP_NAME} {__version__} – Weboberfläche: {'  '.join(urls)}  (Strg+C beendet)", flush=True)
    if network and not app[auth_routes.AUTH_KEY].required:
        log.warning("Weboberfläche ist im Netzwerk erreichbar, aber ohne Zugangsschutz – "
                    "Passwort setzen: Einstellungen → Netzwerk & Zugang oder 'python -m stoersucher passwort'")
    lifecycle.sd_notify("READY=1\nSTATUS=Weboberfläche bereit")
    try:
        await asyncio.Event().wait()
    finally:
        lifecycle.sd_notify("STOPPING=1")
        await runner.cleanup()
