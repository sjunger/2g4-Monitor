"""Engine: verbindet Quelle, Live-Anzeige und (später) Grundlinie, Detektoren und Speicher.

Datenfluss::

    Quelle --Sweep--> Engine._on_sweep --> Mittelwert, Spitzen, Wasserfallpuffer
                                      \\--> sweep_handlers (ab 0.3: Grundlinie/Detektoren)
    Takt (max_fps) --> Bild (aktuell, Spitze seit letztem Bild, Mittelwert) --> alle Clients

Binärformat an die Oberfläche (little endian, Kopf 24 Byte):

    u8 kind | 3 Byte frei | u32 seq | f64 timestamp | u32 n | 4 Byte frei | Daten …

    kind 1 = Bild:            float32[n] aktuell, float32[n] Spitze, float32[n] Mittelwert
    kind 2 = Wasserfallzeile: float32[n]
    kind 3 = Wasserfallverlauf: seq = Anzahl Zeilen m; f64[m] Zeitstempel, float32[m·n]
    kind 4 = Grundlinie:      float32[n]
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import struct
import time
from typing import Callable

import numpy as np

from . import __version__, lifecycle
from .config import Config
from .bands import BANDS
from .detectors import Event
from .model import FrequencyAxis, SourceStatus, Sweep, SweepSettings
from .monitor import Monitor
from .storage import StorageService
from .sources import SweepSource, create_source
from .sources.simulator import INTERFERER_TYPES, SimulatorSource

log = logging.getLogger(__name__)

KIND_FRAME = 1
KIND_WF_ROW = 2
KIND_WF_HISTORY = 3
KIND_BASELINE = 4
_HEADER = struct.Struct("<B3xIdI4x")  # 24 Byte

WATERFALL_ROWS = 600
SOURCE_STOP_TIMEOUT_S = 8.0

SweepHandler = Callable[[Sweep], None]


def pack(kind: int, seq: int, ts: float, n: int, *arrays: np.ndarray) -> bytes:
    return _HEADER.pack(kind, seq, ts, n) + b"".join(np.ascontiguousarray(a).tobytes() for a in arrays)


class WaterfallBuffer:
    """Ringpuffer für den Wasserfall. Eine Zeile = Maximum aller Sweeps im Zeilenintervall,
    damit kurze Bursts sichtbar bleiben. Die Zeilenzahl ist fest, das Intervall ergibt sich
    aus dem gewünschten Zeitraum."""

    def __init__(self, axis: FrequencyAxis, minutes: float, rows: int = WATERFALL_ROWS):
        self.axis = axis
        self.rows = rows
        self.minutes = minutes
        self.row_s = minutes * 60.0 / rows
        self.data = np.zeros((rows, axis.num_bins), dtype=np.float32)
        self.ts = np.zeros(rows, dtype=np.float64)
        self.count = 0
        self.head = 0  # nächste Schreibposition
        self._acc: np.ndarray | None = None
        self._acc_start: float | None = None

    def add(self, sweep: Sweep) -> tuple[float, np.ndarray] | None:
        """Sweep aufnehmen; gibt eine fertige Zeile (Zeitstempel, Pegel) zurück oder ``None``."""
        if self._acc is None or (self._acc_start is not None and sweep.timestamp < self._acc_start):
            # neue Zeile (auch nach einem Zeitsprung zurück, sonst würde sie nie fertig)
            self._acc = sweep.levels_db.copy()
            self._acc_start = sweep.timestamp
        else:
            np.maximum(self._acc, sweep.levels_db, out=self._acc)
        assert self._acc_start is not None
        if sweep.timestamp - self._acc_start >= self.row_s:
            row, ts = self._acc, sweep.timestamp
            self.data[self.head] = row
            self.ts[self.head] = ts
            self.head = (self.head + 1) % self.rows
            self.count = min(self.count + 1, self.rows)
            self._acc = None
            return ts, row
        return None

    def history(self) -> tuple[np.ndarray, np.ndarray]:
        """Zeilen chronologisch (älteste zuerst)."""
        if self.count < self.rows:
            return self.ts[: self.count].copy(), self.data[: self.count].copy()
        idx = np.r_[self.head:self.rows, 0:self.head]
        return self.ts[idx], self.data[idx]


class Client:
    """Eine WebSocket-Verbindung mit eigener Sendewarteschlange.

    Ist die Warteschlange voll (langsamer Client, z. B. Smartphone im WLAN), wird die
    älteste Nachricht verworfen – die Anzeige bleibt aktuell statt zu verzögern."""

    def __init__(self, maxsize: int = 32):
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self.dropped = 0

    def offer(self, msg: bytes | str) -> None:
        try:
            self.queue.put_nowait(msg)
        except asyncio.QueueFull:
            try:
                self.queue.get_nowait()
                self.dropped += 1
            except asyncio.QueueEmpty:
                pass
            self.queue.put_nowait(msg)


def gain_key(cfg: Config) -> tuple:
    """Kennung der Verstärkung für die Grundlinie. Beim ESP32 zählen seine feste
    Verstärkungsstufe und die Abtastrate (beide ändern den Rauschboden; erste Stelle -1:
    kommt beim HackRF nicht vor)."""
    if cfg["source"]["type"] == "esp32":
        return (-1, int(cfg["esp32"]["gain_index"]), int(cfg["esp32"]["sample_rate_mhz"]))
    return SweepSettings.from_config(cfg["sweep"]).gain_key


class Engine:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.source: SweepSource | None = None
        self.axis: FrequencyAxis | None = None
        self.clients: set[Client] = set()
        self.sweep_handlers: list[SweepHandler] = []
        self.started_at = time.time()
        self._latest: Sweep | None = None
        self._peak: np.ndarray | None = None
        self._avg: np.ndarray | None = None
        self._dirty = False
        self._frame_seq = 0
        self.waterfall: WaterfallBuffer | None = None
        self._tasks: list[asyncio.Task] = []
        self._source_task: asyncio.Task | None = None
        self.monitor = Monitor(cfg, gain_key(cfg),
                               on_event=self._on_event, on_baseline=self._on_baseline,
                               on_notice=lambda text, level: self.notice(text, level),
                               on_occupancy=self._on_occupancy)
        self.storage = StorageService(cfg)
        self.sweep_handlers.append(self.storage.on_sweep)
        self.sweep_handlers.append(self.monitor.on_sweep)

    # --- Lebenszyklus ---------------------------------------------------------

    async def start(self) -> None:
        await self.storage.start()
        # bekannte Dauerbelegungen (Aufbewahrungsdauer) – werden beim Wiederauftauchen übernommen
        since = time.time() - float(self.cfg["storage"]["retention_days"]) * 86400
        self.monitor.set_known_occupancies(await self.storage.load_occupancies(since),
                                           await self.storage.max_occupancy_id())
        self._start_source()
        self._tasks = [
            asyncio.create_task(self._frame_ticker(), name="frame-ticker"),
            asyncio.create_task(self._status_ticker(), name="status-ticker"),
        ]

    async def stop(self) -> None:
        await self._stop_source()
        self.monitor.stop()          # beendet laufende Ereignisse -> werden noch gespeichert
        await self.storage.stop()
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
        self._tasks = []

    def _start_source(self) -> None:
        self.source = create_source(self.cfg)
        self.monitor.event_gain = None
        self.source.add_status_listener(self._on_source_status)
        self._source_task = asyncio.create_task(self._run_source(self.source), name="source")

    def _on_source_status(self, st: SourceStatus) -> None:
        # ESP32: in Ereignissen die tatsächlich genutzte Verstärkungsstufe zeigen
        if st.source_type == "esp32" and "gain_index" in st.device:
            self.monitor.event_gain = (-1, int(st.device["gain_index"]), int(st.device.get("sample_rate_mhz", 0)))
        self.broadcast_json(self.status_message())

    async def _stop_source(self) -> None:
        if self.source:
            await self.source.stop()
        task, self._source_task = self._source_task, None
        if task is None:
            return
        # asyncio.wait (nicht wait_for): wartet höchstens so lange, auch wenn der Abbruch
        # selbst hängt (z. B. hackrf_sweep im USB-Treiber festgefahren)
        done, _ = await asyncio.wait({task}, timeout=SOURCE_STOP_TIMEOUT_S)
        if not done:
            log.warning("Quelle hält nicht an – wird abgebrochen")
            task.cancel()
            done, _ = await asyncio.wait({task}, timeout=2)
            if not done:
                log.error("Quelle lässt sich nicht abbrechen – wird zurückgelassen")

    async def _run_source(self, source: SweepSource) -> None:
        # Unerwartete Fehler (z. B. in der Verarbeitung) dürfen die Überwachung nicht dauerhaft
        # anhalten: protokollieren und den Datenstrom nach kurzer Pause neu aufnehmen.
        while not source.stopped:
            try:
                async for sweep in source.stream():
                    self._on_sweep(sweep)
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Fehler in der Verarbeitung – Datenstrom wird in 5 s neu gestartet")
                self.notice("Interner Fehler in der Verarbeitung – wird neu gestartet (siehe Protokoll).", "err")
                await asyncio.sleep(5)

    # --- Verarbeitung -----------------------------------------------------------

    def _reset_axis(self, axis: FrequencyAxis) -> None:
        self.axis = axis
        self._peak = None
        self._avg = None
        self.waterfall = WaterfallBuffer(axis, self.cfg["display"]["waterfall_minutes"])
        log.info("Neues Frequenzraster in der Anzeige", extra={"bins": axis.num_bins})
        self.broadcast_json(self.axis_message())

    def _on_sweep(self, sweep: Sweep) -> None:
        if sweep.axis != self.axis:
            self._reset_axis(sweep.axis)
        lv = sweep.levels_db
        self._latest = sweep
        if self._peak is None:
            self._peak = lv.copy()
        else:
            np.maximum(self._peak, lv, out=self._peak)
        if self._avg is None:
            self._avg = lv.copy()
        else:
            alpha = 1.0 / max(1, self.cfg["display"]["averaging_sweeps"])
            self._avg += alpha * (lv - self._avg)
        self._dirty = True

        assert self.waterfall is not None
        row = self.waterfall.add(sweep)
        if row is not None:
            ts, levels = row
            self.broadcast_bytes(pack(KIND_WF_ROW, sweep.seq, ts, len(levels), levels))

        for handler in self.sweep_handlers:
            try:
                handler(sweep)
            except Exception:
                log.exception("Fehler in Sweep-Verarbeitung")

    def build_frame(self) -> bytes | None:
        if not self._dirty or self._latest is None or self._peak is None or self._avg is None:
            return None
        s = self._latest
        self._frame_seq += 1
        data = pack(KIND_FRAME, self._frame_seq, s.timestamp, s.axis.num_bins, s.levels_db, self._peak, self._avg)
        self._peak = None  # Spitze gilt jeweils seit dem letzten Bild
        self._dirty = False
        return data

    async def _frame_ticker(self) -> None:
        while True:
            await asyncio.sleep(1.0 / self.cfg["display"]["max_fps"])
            if not self.clients:
                self._peak = None
                self._dirty = False
                continue
            frame = self.build_frame()
            if frame is not None:
                self.broadcast_bytes(frame)

    async def _status_ticker(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            if self.clients:
                self.broadcast_json(self.status_message())

    # --- Clients -----------------------------------------------------------------

    def add_client(self, client: Client) -> None:
        self.clients.add(client)
        client.offer(json.dumps(self.hello_message()))
        if self.waterfall is not None:
            ts, data = self.waterfall.history()
            client.offer(pack(KIND_WF_HISTORY, len(ts), time.time(), self.waterfall.axis.num_bins, ts, data))
        b = self.monitor.baseline
        if b is not None and b.levels is not None:
            client.offer(pack(KIND_BASELINE, 0, b.updated_at or 0.0, len(b.levels), b.levels))

    # --- Rückmeldungen der Überwachung ---------------------------------------------------

    def _on_event(self, kind: str, event: Event) -> None:
        self.storage.on_event(kind, event)
        data = event.to_dict()
        self.broadcast_json({"type": "event", "action": kind, "event": data})
        if kind == "started" and data["non_eu"]:
            self.notice(f"Ereignis {event.id} außerhalb der EU-Zuteilung: {data['f_center_mhz']:.1f} MHz "
                        f"({data['non_eu']})".replace(".", ",", 1), "warn")

    def _on_occupancy(self, kind: str, occ) -> None:
        self.storage.on_occupancy(kind, occ)
        self.broadcast_json({"type": "occupancy", "action": kind, "item": occ.to_dict()})

    def _on_baseline(self, levels: np.ndarray) -> None:
        self.broadcast_bytes(pack(KIND_BASELINE, 0, time.time(), len(levels), levels))

    def remove_client(self, client: Client) -> None:
        self.clients.discard(client)

    def broadcast_bytes(self, data: bytes) -> None:
        for c in self.clients:
            c.offer(data)

    def broadcast_json(self, msg: dict) -> None:
        if not self.clients:
            return
        text = json.dumps(msg)
        for c in self.clients:
            c.offer(text)

    def notice(self, text: str, level: str = "info") -> None:
        log.info("Hinweis an Oberfläche: %s", text)
        self.broadcast_json({"type": "notice", "level": level, "text": text})

    # --- Nachrichten ----------------------------------------------------------------

    def axis_message(self) -> dict:
        wf = self.waterfall
        return {
            "type": "axis",
            "axis": self.axis.to_dict() if self.axis else None,
            "waterfall": {"rows": wf.rows, "row_s": wf.row_s, "minutes": wf.minutes} if wf else None,
        }

    def status(self) -> dict:
        st: SourceStatus | None = self.source.status if self.source else None
        return {
            "version": __version__,
            "uptime_s": round(time.time() - self.started_at),
            "source": st.to_dict() if st else None,
            "clients": len(self.clients),
            "monitoring": self.monitor.status(),
            "service_managed": lifecycle.service_managed(),
        }

    def status_message(self) -> dict:
        return {"type": "status", **self.status()}

    def hello_message(self) -> dict:
        return {
            "type": "hello",
            "version": __version__,
            "display": self.cfg["display"],
            "source_type": self.cfg["source"]["type"],
            "interferer": self.cfg["simulator"]["interferer"],
            "monitor": self.cfg["monitor"],
            "band": self.cfg["sweep"]["band"],
            "bands": [b.to_dict() for b in BANDS.values()],
            "active_events": [e.to_dict() for e in self.monitor.active.values()],
            "occupancies": [o.to_dict() for o in self.monitor.occupancies()],
            **{k: v for k, v in self.axis_message().items() if k != "type"},
            "status": self.status(),
        }

    # --- Konfiguration --------------------------------------------------------------

    async def apply_config(self, changes: dict[str, dict]) -> list[str]:
        """Änderungen übernehmen, speichern und wirksam machen. Gibt Hinweise zurück."""
        old_settings = SweepSettings.from_config(self.cfg["sweep"])
        old_source = dict(self.cfg["source"])
        old_esp32 = dict(self.cfg["esp32"])
        old_sim = dict(self.cfg["simulator"])
        old_wf_minutes = self.cfg["display"]["waterfall_minutes"]
        old_web = dict(self.cfg["web"])
        old_monitor = copy.deepcopy(self.cfg["monitor"])
        old_storage = dict(self.cfg["storage"])

        if changes.get("source", {}).get("type", old_source["type"]) != old_source["type"]:
            self.monitor.save()   # Grundlinie des bisherigen Geräts sichern, bevor neu gelernt wird
        self.cfg.update(changes)
        if self.cfg.path:
            self.cfg.save()

        notes: list[str] = []
        if not self.cfg.path:
            notes.append("Nicht dauerhaft gespeichert (Start mit Kommandozeilenoptionen) – gilt bis zum Neustart.")
        new_settings = SweepSettings.from_config(self.cfg["sweep"])
        esp32_changed = self.cfg["source"]["type"] == "esp32" and self.cfg["esp32"] != old_esp32
        if self.cfg["source"] != old_source or self._sim_needs_restart(old_sim) or esp32_changed:
            notes.append("Quelle wird neu gestartet.")
            await self._stop_source()
            self.axis = None
            self._start_source()
        elif new_settings != old_settings:
            notes.append("Empfangsparameter übernommen, Quelle startet neu.")
            assert self.source is not None
            await self.source.reconfigure(new_settings)
            self._avg = None
            self._peak = None
            # Max-Hold/Mittelwert in der Oberfläche verwerfen – alte Werte sind nicht vergleichbar
            self.broadcast_json({"type": "reset", "reason": "settings"})
        elif self.cfg["simulator"]["interferer"] != old_sim["interferer"]:
            self.set_interferer(self.cfg["simulator"]["interferer"], persist=False)

        if self.monitor.set_gain(gain_key(self.cfg)):
            notes.append(f"Verstärkung geändert – Grundlinie wird neu gelernt "
                         f"(Lernphase {self.cfg['monitor']['learning_minutes']:g} min).")
        if self.cfg["monitor"] != old_monitor:
            self.monitor.apply_config(old_monitor)
        if self.cfg["display"]["waterfall_minutes"] != old_wf_minutes and self.axis is not None:
            self._reset_axis(self.axis)
            notes.append("Wasserfall-Zeitraum geändert, Verlauf wurde geleert.")
        if self.cfg["storage"] != old_storage:
            self.storage.apply_config()
            if self.cfg["storage"]["data_dir"] != old_storage["data_dir"]:
                notes.append("Neues Datenverzeichnis wird erst nach einem Neustart verwendet.")
        if self.cfg["web"] != old_web:
            notes.append("Netzwerkeinstellungen werden erst nach einem Neustart wirksam.")

        self.broadcast_json(self.config_message())
        for n in notes:
            self.notice(n)
        return notes

    def config_message(self) -> dict:
        return {"type": "config", "display": self.cfg["display"], "source_type": self.cfg["source"]["type"],
                "interferer": self.cfg["simulator"]["interferer"], "monitor": self.cfg["monitor"],
                "band": self.cfg["sweep"]["band"]}

    def _sim_needs_restart(self, old_sim: dict) -> bool:
        """Simulator-Parameter außer dem Störer erfordern einen Neustart."""
        if self.cfg["source"]["type"] != "simulator":
            return False
        a = {k: v for k, v in old_sim.items() if k != "interferer"}
        b = {k: v for k, v in self.cfg["simulator"].items() if k != "interferer"}
        return a != b

    def set_interferer(self, kind: str, persist: bool = True) -> None:
        """Störer im Simulator zur Laufzeit umschalten (nur bei Simulator-Quelle)."""
        if kind not in INTERFERER_TYPES:
            raise ValueError(f"Unbekannter Störer: {kind}")
        if not isinstance(self.source, SimulatorSource):
            raise ValueError("Störer kann nur bei der Simulator-Quelle umgeschaltet werden")
        self.source.set_interferer(kind)
        if persist:
            self.cfg.update({"simulator": {"interferer": kind}})
            if self.cfg.path:
                self.cfg.save()
        self.broadcast_json(self.config_message())
