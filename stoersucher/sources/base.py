"""Abstrakte Quellen-Schnittstelle.

Eine Quelle liefert vollständige :class:`~stoersucher.model.Sweep`-Objekte als
asynchronen Strom und meldet ihren Zustand über :class:`SourceStatus`.

Neue Quelle hinzufügen (z. B. libhackrf direkt, SoapySDR, I/Q-Datei):

1. Unterklasse von :class:`SweepSource` anlegen und ``_generate()`` implementieren –
   ein asynchroner Generator, der Sweeps liefert und bei Hardwarefehlern
   :class:`SourceError` wirft (die Basisklasse verbindet dann neu).
2. Mit ``@register_source("name")`` registrieren.
3. In der Konfiguration ``[source] type = "name"`` setzen.
"""

from __future__ import annotations

import abc
import asyncio
import logging
import time
from collections import deque
from typing import AsyncIterator, Callable

from ..model import SourceState, SourceStatus, Sweep, SweepSettings

log = logging.getLogger(__name__)

StatusListener = Callable[[SourceStatus], None]


class SourceError(Exception):
    """Fehler der Datenquelle (Hardware fehlt, Prozess abgebrochen, USB-Fehler …).

    ``retry`` gibt an, ob ein automatischer Neuversuch sinnvoll ist.
    """

    def __init__(self, message: str, retry: bool = True):
        super().__init__(message)
        self.retry = retry


class SweepSource(abc.ABC):
    """Basisklasse aller Quellen.

    Verwendung::

        source = create_source(cfg)
        async for sweep in source.stream():
            ...
        # aus anderer Task: await source.stop()
    """

    source_type: str = "abstract"
    #: Wartezeiten zwischen Neuverbindungen (Sekunden), letzter Wert wiederholt sich
    backoff_steps: tuple[float, ...] = (1, 2, 5, 10, 30)

    def __init__(self, settings: SweepSettings):
        self.settings = settings
        self.status = SourceStatus(source_type=self.source_type, settings=settings)
        self._listeners: list[StatusListener] = []
        self._stop = asyncio.Event()
        self._restart = asyncio.Event()
        self._recent: deque[float] = deque(maxlen=50)
        self._seq = 0

    @classmethod
    def from_config(cls, cfg) -> "SweepSource":
        """Instanz aus der Konfiguration erzeugen (von jeder Quelle zu implementieren)."""
        raise NotImplementedError

    # --- Status ------------------------------------------------------------

    def add_status_listener(self, fn: StatusListener) -> None:
        self._listeners.append(fn)

    def _set_state(self, state: SourceState, message: str = "") -> None:
        changed = state != self.status.state or message != self.status.message
        self.status.state = state
        self.status.message = message
        if changed:
            self.status.since = time.time()
            level = logging.WARNING if state == SourceState.ERROR else logging.INFO
            log.log(level, "Quellenstatus: %s", state.value,
                    extra={"source": self.source_type, "detail": message})
            for fn in self._listeners:
                try:
                    fn(self.status)
                except Exception:  # Listener-Fehler dürfen die Quelle nicht stören
                    log.exception("Fehler in Status-Listener")

    def _count_sweep(self, sweep: Sweep) -> None:
        now = time.monotonic()
        self._recent.append(now)
        self.status.sweep_count += 1
        self.status.last_sweep_at = sweep.timestamp
        if len(self._recent) >= 2 and self._recent[-1] > self._recent[0]:
            self.status.sweeps_per_second = (len(self._recent) - 1) / (self._recent[-1] - self._recent[0])

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    # --- Steuerung ---------------------------------------------------------

    async def stop(self) -> None:
        self._stop.set()
        self._restart.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    async def reconfigure(self, settings: SweepSettings) -> None:
        """Neue Empfangsparameter übernehmen. Die Quelle startet mit diesen neu."""
        log.info("Quelle wird mit neuen Einstellungen neu gestartet", extra={"settings": settings})
        self.settings = settings
        self.status.settings = settings
        self._restart.set()

    # --- Datenstrom --------------------------------------------------------

    @abc.abstractmethod
    def _generate(self) -> AsyncIterator[Sweep]:
        """Liefert Sweeps, bis die Quelle endet oder ein :class:`SourceError` auftritt."""

    async def stream(self) -> AsyncIterator[Sweep]:
        """Sweeps liefern, mit automatischer Neuverbindung bei Fehlern.

        Der Generator der Quelle läuft in einer eigenen Task und füllt eine kleine
        Warteschlange. Bei Neustart/Stopp wird diese Task abgebrochen – so endet der
        Generator (inkl. Aufräumen des Subprozesses) sauber in seiner eigenen Task.
        """
        attempt = 0
        while not self._stop.is_set():
            self._restart.clear()
            self._set_state(SourceState.CONNECTING, "Verbinde …")
            queue: asyncio.Queue = asyncio.Queue(maxsize=8)
            pump = asyncio.create_task(self._pump(queue))
            outcome: _End | None = None
            try:
                while not self._restart.is_set():
                    get = asyncio.ensure_future(queue.get())
                    restart = asyncio.ensure_future(self._restart.wait())
                    done, _ = await asyncio.wait({get, restart}, return_when=asyncio.FIRST_COMPLETED)
                    restart.cancel()
                    if get not in done:
                        get.cancel()
                        break
                    item = get.result()
                    if isinstance(item, _End):
                        outcome = item
                        break
                    if self.status.state != SourceState.RUNNING:
                        self._set_state(SourceState.RUNNING, "")
                        attempt = 0
                    self._count_sweep(item)
                    yield item
            finally:
                await self._stop_pump(pump, queue)

            if self._stop.is_set():
                break
            if outcome is None:
                continue  # Neustart mit neuen Einstellungen
            if outcome.error is None:
                # Quelle regulär beendet (z. B. Datei zu Ende, Schleife aus)
                self.status.sweeps_per_second = 0.0
                self._set_state(SourceState.STOPPED, "Quelle beendet")
                return

            exc = outcome.error
            self.status.sweeps_per_second = 0.0
            self._set_state(SourceState.ERROR, str(exc))
            if not exc.retry:
                # Neuversuch zwecklos (z. B. ungültige Parameter): auf neue Einstellungen warten
                await self._restart.wait()
                continue
            delay = self.backoff_steps[min(attempt, len(self.backoff_steps) - 1)]
            attempt += 1
            self.status.reconnects += 1
            try:
                await asyncio.wait_for(self._restart.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
        self.status.sweeps_per_second = 0.0
        self._set_state(SourceState.STOPPED, "Angehalten")

    async def _stop_pump(self, pump: asyncio.Task, queue: asyncio.Queue) -> None:
        """Lese-Aufgabe sicher beenden.

        Ein Abbruch kann verloren gehen (z. B. ``asyncio.wait_for`` unter Python 3.11, wenn
        gleichzeitig Daten ankommen). Die Aufgabe würde dann ewig in ``queue.put()`` warten,
        weil niemand mehr liest. Deshalb: Warteschlange leeren und Abbruch wiederholen, bis
        sie beendet ist – höchstens ``PUMP_STOP_TIMEOUT_S``.
        """
        pump.cancel()
        deadline = time.monotonic() + PUMP_STOP_TIMEOUT_S
        while not pump.done():
            while not queue.empty():
                queue.get_nowait()
            done, _ = await asyncio.wait({pump}, timeout=0.25)
            if done:
                break
            if time.monotonic() > deadline:
                log.error("Lese-Aufgabe der Quelle lässt sich nicht beenden – wird zurückgelassen",
                          extra={"source": self.source_type})
                return
            pump.cancel()   # erneut: falls der erste Abbruch verschluckt wurde
        if not pump.cancelled() and pump.exception() is not None:
            log.debug("Lese-Aufgabe endete mit Fehler: %s", pump.exception())

    async def _pump(self, queue: asyncio.Queue) -> None:
        """Generator der Quelle abarbeiten und Ergebnis/Fehler in die Warteschlange legen."""
        gen = self._generate()
        try:
            async for sweep in gen:
                await queue.put(sweep)
            await queue.put(_End(None))
        except SourceError as exc:
            await queue.put(_End(exc))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # unerwarteter Fehler: protokollieren und wie Quellenfehler behandeln
            log.exception("Unerwarteter Fehler in Quelle %s", self.source_type)
            await queue.put(_End(SourceError(f"Interner Fehler: {exc}")))
        finally:
            await gen.aclose()


PUMP_STOP_TIMEOUT_S = 12.0  # > Beenden von hackrf_sweep (3 s TERM + 3 s KILL)


class _End:
    """Markiert das Ende des Generators (regulär oder mit Fehler)."""

    __slots__ = ("error",)

    def __init__(self, error: SourceError | None):
        self.error = error


# --- Registry -----------------------------------------------------------------

_REGISTRY: dict[str, type[SweepSource]] = {}


def register_source(name: str):
    def deco(cls: type[SweepSource]) -> type[SweepSource]:
        cls.source_type = name
        _REGISTRY[name] = cls
        return cls

    return deco


def source_types() -> list[str]:
    return sorted(_REGISTRY)


def get_source_class(name: str) -> type[SweepSource]:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise ValueError(f"Unbekannter Quellentyp: {name} (verfügbar: {', '.join(source_types())})") from None
