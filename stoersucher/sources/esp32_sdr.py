"""Quelle ``esp32``: ESP32-C5 mit der ESP-SDR-Firmware (ESPARGOS) über USB-Seriell.

Die Firmware rechnet Spektren auf dem Chip (Befehl ``SPEC``) und schickt sie mit CRC32.
Ein Ausschnitt ist höchstens so breit wie die Abtastrate (z. B. 40 MHz); für ein ganzes
Band wird nacheinander auf mehrere Mittenfrequenzen abgestimmt und die nutzbare Mitte
jedes Ausschnitts in das Raster eingetragen (:class:`TuningPlan`, :class:`SpectrumStitcher`).

Protokoll (eigene Umsetzung nach der Dokumentation von ESP-SDR, ``docs/protocol.md`` und
``docs/spectrum.md``): ASCII-Befehle mit ``\\n``, je Befehl genau eine Antwortzeile,
Fehler beginnen mit ``ERR``. Nach ``SPEC`` folgen Binärrahmen ``SPC1`` und eine Endzeile
``SPECEND``.

SICHERHEIT: Es wird ausschließlich empfangen. Die Quelle kennt nur Abfrage- und
Abstimmbefehle (:data:`ALLOWED_COMMANDS`); alles andere (GPIO, Baudrate, Flashen …) wird
vor dem Senden abgewiesen. Hinweis: Laut Firmware-Dokumentation kann die interne
Funkkalibrierung des Chips beim Start und im Hintergrund kurz senden – der ESP32-C5 ist
also nicht vollständig funkstill. Darauf hat diese Software keinen Einfluss.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import secrets
import threading
import time
import zlib
from dataclasses import dataclass, field
from typing import AsyncIterator, Protocol

import numpy as np

from ..model import FrequencyAxis, Sweep, SweepSettings
from .base import SourceError, SweepSource, register_source

log = logging.getLogger(__name__)

BAUD_RATE = 2_000_000          # Standard der Firmware (UART); bei nativem USB ohne Bedeutung
REPLY_TIMEOUT_S = 3.0
#: nutzbarer Anteil eines Ausschnitts (Ränder: Analogfilter und Spiegelungen)
USABLE_FRACTION = 0.7
#: Anteil der analogen Bandbreite, der als flach genug gilt (am Rand fällt der Filter ab)
FILTER_FLAT_FRACTION = 0.9
#: Bereich um die Abstimmfrequenz, der ausgeblendet und aus den Nachbarbins ergänzt wird:
#: Gleichanteil und Trägerdurchschlag des Chips (gemessen bei 80 MS/s: Mitte +14 dB,
#: ±0,3 MHz +2,8 dB, ±0,5 MHz +1,9 dB, ±1 MHz +0,8 dB, ±1,5 MHz +0,3 dB über dem Umfeld)
DC_NOTCH_MHZ = 1.5
#: Abstimmfrequenzen wechseln je Durchlauf um diesen Versatz (0, +, −). Er ist doppelt so groß
#: wie die Ausblendung, damit sich die ausgeblendeten Stellen der drei Durchläufe nicht
#: überschneiden: Jede Frequenz ist in mindestens zwei von drei Durchläufen gemessen.
LO_SHIFT_MHZ = 3
#: Umrechnung Leistungscode -> dBFS (Hann-Fenster-Normierung, wie in ESP-SDR dokumentiert)
DBFS_OFFSET = 84.3

#: USB-Hersteller, die bei automatischer Portsuche angesprochen werden:
#: Espressif (natives USB), WCH (CH34x), Silicon Labs (CP210x), FTDI
PROBE_VIDS = (0x303A, 0x1A86, 0x10C4, 0x0403)

#: Einzige Befehle, die an das Gerät gehen dürfen (erstes Wort; "" = Stopp-Byte für SPEC)
ALLOWED_COMMANDS = frozenset({
    "SYNC", "INFO", "CAPS", "VERSION?", "TRANSPORT?", "LIMITS?", "SPECINFO?", "RANGE?",
    "FREQ", "GAIN", "GAIN?", "BANDWIDTH", "SPEC", "", "RELEASE",
})


def check_command(command: str) -> None:
    """Nur erlaubte Empfangsbefehle durchlassen (Schutz gegen Programmierfehler)."""
    word = command.split(" ", 1)[0] if command else ""
    if word not in ALLOWED_COMMANDS or "\n" in command:
        raise ValueError(f"Befehl an ESP32 nicht erlaubt: {command!r}")


# --- Übertragung ---------------------------------------------------------------


class Link(Protocol):
    """Byte-Verbindung zum Gerät (seriell oder nachgebildet in Tests)."""

    async def write(self, data: bytes) -> None: ...
    async def read_some(self, timeout: float) -> bytes: ...
    def close(self) -> None: ...


class SerialLink:
    """pyserial mit eigenem Lese-Thread: Die Ereignisschleife blockiert nie, und ein
    Abbruch wartet höchstens auf das Ende eines kurzen Lesevorgangs."""

    def __init__(self, port: str):
        import serial  # spät importieren: nur nötig, wenn die Quelle genutzt wird
        ser = serial.Serial()
        ser.port = port
        ser.baudrate = BAUD_RATE
        ser.timeout = 0.05
        ser.write_timeout = 1.0
        # DTR/RTS aus: Bei USB-Seriell-Wandlern mit Reset-Schaltung würde das Board sonst
        # beim Öffnen neu starten oder im Bootloader landen
        ser.dtr = False
        ser.rts = False
        try:
            ser.open()
        except (serial.SerialException, OSError) as exc:
            text = str(exc)
            if "busy" in text.lower() or "Errno 16" in text:
                raise SourceError(f"Port {port} ist belegt – läuft der ESP-WebSDR-Viewer im Browser? "
                                  "Dort trennen oder den Tab schließen.") from exc
            raise SourceError(f"Port {port} lässt sich nicht öffnen: {exc}") from exc
        self._ser = ser
        self._loop = asyncio.get_running_loop()
        self._buf = bytearray()
        self._data = asyncio.Event()
        self._error: Exception | None = None
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._reader, name=f"esp32-{port}", daemon=True)
        self._thread.start()

    def _reader(self) -> None:
        while not self._closing.is_set():
            try:
                chunk = self._ser.read(max(1, min(self._ser.in_waiting, 65536)))
            except Exception as exc:  # Gerät abgezogen o. Ä.
                if not self._closing.is_set():
                    self._loop.call_soon_threadsafe(self._fail, exc)
                return
            if chunk:
                self._loop.call_soon_threadsafe(self._feed, chunk)

    def _feed(self, chunk: bytes) -> None:
        self._buf += chunk
        self._data.set()

    def _fail(self, exc: Exception) -> None:
        self._error = exc
        self._data.set()

    async def write(self, data: bytes) -> None:
        try:
            await asyncio.to_thread(self._ser.write, data)
        except Exception as exc:
            raise SourceError(f"Schreiben zum ESP32 fehlgeschlagen: {exc}") from exc

    async def read_some(self, timeout: float) -> bytes:
        if not self._buf:
            if self._error is not None:
                raise SourceError(f"Verbindung zum ESP32 verloren: {self._error}")
            self._data.clear()
            try:
                async with asyncio.timeout(timeout):
                    await self._data.wait()
            except TimeoutError:
                return b""
            if not self._buf and self._error is not None:
                raise SourceError(f"Verbindung zum ESP32 verloren: {self._error}")
        out = bytes(self._buf)
        self._buf.clear()
        return out

    def close(self) -> None:
        self._closing.set()
        self._thread.join(timeout=1.0)
        try:
            self._ser.close()
        except Exception:
            pass


def find_ports() -> list[str]:
    """Kandidaten für die automatische Suche (nur bekannte USB-Seriell-Hersteller)."""
    try:
        from serial.tools import list_ports
    except ImportError as exc:
        raise SourceError("Python-Paket „pyserial“ fehlt (pip install pyserial)", retry=False) from exc
    return [p.device for p in list_ports.comports() if p.vid in PROBE_VIDS]


# --- Protokoll -----------------------------------------------------------------


@dataclass
class DeviceInfo:
    identity: str = ""
    family: str = ""
    caps: set[str] = field(default_factory=set)
    version: str = ""
    transport: str = ""
    gain_range: tuple[int, int, int] = (0, 0, 1)
    bandwidth_range: list[int] | None = None
    rates: list[int] = field(default_factory=list)
    #: Spektrumprofile [rate_hz, rate_code, fft_bins, stride, units_per_frame, (continuous)]
    profiles: list[list[int]] = field(default_factory=list)
    tune_range: tuple[int, int] = (100, 6000)

    def profile(self, rate_hz: int, fft_bins: int) -> list[int] | None:
        return next((p for p in self.profiles if p[0] == rate_hz and p[2] == fft_bins), None)


@dataclass
class SpecFrame:
    sequence: int
    ffts: int
    flags: int
    step: int
    codes: np.ndarray  # uint8, natürliche FFT-Reihenfolge


class SpecDecoder:
    """Zerlegt den Datenstrom nach ``SPEC`` in Rahmen und die Endzeile.

    Bei CRC-Fehlern oder unbekannten Bytes wird byteweise neu synchronisiert.
    """

    def __init__(self, n: int):
        self.n = n
        self.buf = bytearray()
        self.crc_errors = 0

    def feed(self, data: bytes) -> list[SpecFrame | str]:
        self.buf += data
        out: list[SpecFrame | str] = []
        at = 0
        b = self.buf
        flen = 32 + self.n
        while len(b) - at >= 4:
            tag = bytes(b[at:at + 4])
            if tag == b"SPC1":
                if len(b) - at < flen:
                    break
                frame = bytes(b[at:at + flen])
                crc = int.from_bytes(frame[-4:], "little")
                if frame[26] != int(math.log2(self.n)) or frame[27] == 0 or zlib.crc32(frame[:-4]) != crc:
                    self.crc_errors += 1
                    at += 1
                    continue
                out.append(SpecFrame(
                    sequence=int.from_bytes(frame[4:8], "little"),
                    ffts=int.from_bytes(frame[20:22], "little"),
                    flags=frame[22], step=frame[27],
                    codes=np.frombuffer(frame, dtype=np.uint8, count=self.n, offset=28).copy(),
                ))
                at += flen
            elif tag == b"SPEC":
                end = b.find(b"\n", at)
                if end < 0:
                    if len(b) - at > 256:
                        at += 1
                        continue
                    break
                line = bytes(b[at:end]).decode("ascii", "replace").strip()
                parts = line.split(" ")
                if parts[0] == "SPECEND" and len(parts) == 13 and all(p.isdigit() for p in parts[1:]):
                    out.append(line)
                    at = end + 1
                else:
                    at += 1
            else:
                at += 1
        del b[:at]
        return out


def codes_to_db(frame: SpecFrame) -> np.ndarray:
    """Leistungscodes in dBFS, aufsteigend nach Frequenz (Index n/2 = Abstimmfrequenz).

    Die Firmware liefert die natürliche FFT-Reihenfolge der Abtastwerte (I, −Q); damit liegt
    die Frequenz −fs/2 + j·fs/n auf Code-Index (n/2 − j) mod n.
    """
    n = len(frame.codes)
    idx = (n // 2 - np.arange(n)) % n
    return frame.codes[idx].astype(np.float32) / float(frame.step) - DBFS_OFFSET


class Esp32Client:
    """Befehle senden, Antwortzeilen lesen – nur erlaubte Befehle."""

    def __init__(self, link: Link):
        self.link = link
        self.buf = bytearray()

    async def send(self, command: str) -> None:
        check_command(command)
        await self.link.write((command + "\n").encode("ascii"))

    async def _fill(self, deadline: float) -> None:
        left = deadline - time.monotonic()
        if left <= 0:
            raise SourceError("ESP32 antwortet nicht")
        self.buf += await self.link.read_some(min(left, 0.5))

    async def line(self, timeout: float = REPLY_TIMEOUT_S) -> str:
        deadline = time.monotonic() + timeout
        while True:
            end = self.buf.find(b"\n")
            if end >= 0:
                # Nullbytes: manche USB-Seriell-Wandler liefern sie beim Öffnen des Ports
                text = bytes(self.buf[:end]).decode("ascii", "replace").strip(" \t\r\x00")
                del self.buf[:end + 1]
                return text
            if len(self.buf) > 8192:
                raise SourceError("ESP32: ungültige Antwort (keine Zeile)")
            await self._fill(deadline)

    async def ask(self, command: str, prefix: str = "") -> str:
        await self.send(command)
        reply = await self.line()
        if reply.startswith("ERR"):
            raise SourceError(f"ESP32 meldet bei „{command}“: {reply}")
        if prefix and not reply.startswith(prefix):
            raise SourceError(f"ESP32: unerwartete Antwort auf „{command}“: {reply[:80]}")
        return reply

    async def synchronize(self, timeout: float = 6.0) -> None:
        """``SYNC <nonce>`` senden und alles bis zum Echo verwerfen (Bootmeldungen, Reste)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            nonce = secrets.randbelow(10**9)     # die Firmware erwartet eine Zahl
            await self.send(f"SYNC {nonce}")
            try:
                while True:
                    text = await self.line(timeout=min(1.0, max(0.05, deadline - time.monotonic())))
                    if text == f"SYNC {nonce}":
                        return
            except SourceError:
                continue  # Board startet evtl. gerade neu: erneut versuchen
        raise SourceError("Keine Antwort vom ESP32 – ist die ESP-SDR-Firmware aufgespielt?")

    async def negotiate(self) -> DeviceInfo:
        info = DeviceInfo()
        info.identity = await self.ask("INFO")
        parts = info.identity.split(" ")
        if len(parts) != 4 or not parts[0].endswith("SDR") or parts[2] != "burst":
            raise SourceError(f"Unbekannte Firmware: {info.identity[:80]}", retry=False)
        info.family = parts[0][:-3]
        info.caps = set((await self.ask("CAPS", "CAPS")).split(" ")[1:])
        if "VERSION" in info.caps:
            try:
                v = json.loads((await self.ask("VERSION?", "VERSION ")).split(" ", 1)[1])
                info.version = f"{str(v.get('revision', ''))[:10]} ({v.get('build_date', '')})"
            except (ValueError, IndexError, AttributeError):
                info.version = ""
        if "UARTBAUD" in info.caps:
            info.transport = (await self.ask("TRANSPORT?", "TRANSPORT ")).split(" ")[1]
        if "TUNEEXT" in info.caps:
            r = (await self.ask("RANGE?", "RANGE ")).split(" ")
            info.tune_range = (int(r[1]), int(r[2]))
        if "RXLIMITS" not in info.caps or "SPECCAPS" not in info.caps or "GAIN" not in info.caps:
            raise SourceError("Firmware zu alt (LIMITS/SPECINFO/GAIN fehlen) – bitte aktualisieren", retry=False)
        limits = json.loads((await self.ask("LIMITS?", "LIMITS ")).split(" ", 1)[1])
        info.gain_range = tuple(int(x) for x in limits["gain"])  # type: ignore[assignment]
        info.bandwidth_range = limits.get("bandwidth")
        info.rates = [int(r) for r in limits["rates"]]
        spec = json.loads((await self.ask("SPECINFO?", "SPECINFO ")).split(" ", 1)[1])
        info.profiles = [list(map(int, p)) for p in spec["profiles"]]
        return info


# --- Abstimmplan und Zusammensetzen ----------------------------------------------


def auto_bandwidth(rate_mhz: float, bw_range: list[int] | None) -> int | None:
    """Analoge Bandbreite (zweiseitig, MHz) passend zur Abtastrate.

    Die breiteste Einstellung (ca. 48 MHz) lässt bei 40 MS/s Signale bis ±24 MHz durch; alles
    jenseits von ±20 MHz faltet sich um die Abtastrate in den Ausschnitt (gemessen: Bluetooth
    2402 MHz erschien mit +26 dB bei 2362 MHz). Daher Bandbreite ≈ nutzbarer Bereich.
    """
    if not bw_range:
        return None
    lo, hi, step = bw_range[0], bw_range[1], bw_range[2]
    want = int(round(rate_mhz * USABLE_FRACTION))
    return max(lo, min(hi, lo + (want - lo) // step * step))


def usable_width_mhz(rate_mhz: float, bandwidth_mhz: int | None) -> float:
    """Nutzbare Breite eines Ausschnitts: höchstens 70 % der Abtastrate und der flache Teil des Filters."""
    width = rate_mhz * USABLE_FRACTION
    if bandwidth_mhz:
        width = min(width, bandwidth_mhz * FILTER_FLAT_FRACTION)
    return width


@dataclass(frozen=True)
class TuningPlan:
    """Mittenfrequenzen (ganze MHz) für einen Bereich, mit wechselndem Versatz je Durchlauf."""

    f_min_mhz: float
    f_max_mhz: float
    rate_hz: int
    usable: float | None = None   # nutzbare Breite in MHz (Standard: 70 % der Abtastrate)

    @property
    def usable_mhz(self) -> float:
        return self.usable if self.usable is not None else self.rate_hz / 1e6 * USABLE_FRACTION

    @property
    def steps(self) -> int:
        # Reserve für Rundung auf ganze MHz (±0,5) und den Versatz (±LO_SHIFT_MHZ)
        width = self.usable_mhz - 2 * LO_SHIFT_MHZ - 1
        if width <= 0:
            raise SourceError("Abtastrate zu klein für die Bandaufteilung", retry=False)
        return max(1, math.ceil((self.f_max_mhz - self.f_min_mhz) / width))

    def centers(self, shift: int = 0) -> list[int]:
        span = self.f_max_mhz - self.f_min_mhz
        n = self.steps
        return [int(round(self.f_min_mhz + span * (i + 0.5) / n)) + shift for i in range(n)]


class SpectrumStitcher:
    """Trägt Ausschnitte (Mittelwert der Leistung bzw. Maximum) in ein festes Raster ein."""

    def __init__(self, axis: FrequencyAxis, rate_hz: int, n: int, use_max: bool = False,
                 usable_mhz: float | None = None):
        self.axis = axis
        self.rate_hz = rate_hz
        self.n = n
        self.use_max = use_max
        offsets = (np.arange(n) - n // 2) * (rate_hz / n)          # Bin-Mitten relativ zur Abstimmfrequenz
        half = (usable_mhz * 1e6 if usable_mhz is not None else rate_hz * USABLE_FRACTION) / 2
        valid = np.abs(offsets) <= half
        valid &= np.abs(offsets) > DC_NOTCH_MHZ * 1e6
        valid[n // 2] = False   # Abstimmfrequenz selbst immer (auch bei groben Bins)
        self._offsets = offsets
        self._valid = valid
        self.reset()

    def reset(self) -> None:
        self._acc = np.full(self.axis.num_bins, -np.inf if self.use_max else 0.0)
        self._weight = np.zeros(self.axis.num_bins, np.float64)

    def add(self, center_mhz: float, levels_db: np.ndarray) -> None:
        f = center_mhz * 1e6 + self._offsets
        idx = np.floor((f - self.axis.start_hz) / self.axis.bin_width_hz).astype(np.int64)
        keep = self._valid & (idx >= 0) & (idx < self.axis.num_bins)
        idx = idx[keep]
        if self.use_max:
            np.maximum.at(self._acc, idx, levels_db[keep].astype(np.float64))
        else:
            np.add.at(self._acc, idx, 10.0 ** (levels_db[keep] / 10.0))
        np.add.at(self._weight, idx, 1.0)

    def result(self) -> np.ndarray:
        """Pegel in dB; nicht erfasste Bins (Lücken) werden aus den Nachbarn ergänzt."""
        have = self._weight > 0
        if not have.any():
            raise SourceError("ESP32: keine verwertbaren Spektren im Durchlauf")
        if self.use_max:
            out = np.where(have, self._acc, np.nan)
        else:
            out = np.full(self.axis.num_bins, np.nan)
            out[have] = 10.0 * np.log10(np.maximum(self._acc[have] / self._weight[have], 1e-30))
        if not have.all():
            x = np.arange(self.axis.num_bins)
            out[~have] = np.interp(x[~have], x[have], out[have])
        return out.astype(np.float32)


# --- Quelle --------------------------------------------------------------------


@register_source("esp32")
class Esp32SdrSource(SweepSource):
    """ESP32-C5 (ESP-SDR-Firmware) als Quelle. Pegel relativ (dBFS des Chips, unkalibriert)."""

    def __init__(self, settings: SweepSettings, port: str = "", rate_mhz: int = 80, fft_bins: int = 512,
                 gain_index: int = -1, bandwidth_mhz: int = 0, dwell_ms: int = 20, detector: str = "mittel",
                 watchdog_s: float = 5.0, link_factory=None):
        super().__init__(settings)
        self.port = port
        self.rate_hz = int(rate_mhz * 1_000_000)
        self.fft_bins = fft_bins
        self.gain_index = gain_index
        self.bandwidth_mhz = bandwidth_mhz
        self.dwell_ms = dwell_ms
        self.use_max = detector == "max"
        self.watchdog_s = watchdog_s
        self._link_factory = link_factory or SerialLink

    @classmethod
    def from_config(cls, cfg) -> "Esp32SdrSource":
        e = cfg["esp32"]
        return cls(SweepSettings.from_config(cfg["sweep"]), port=e["port"], rate_mhz=e["sample_rate_mhz"],
                   fft_bins=e["fft_bins"], gain_index=e["gain_index"], bandwidth_mhz=e["bandwidth_mhz"],
                   dwell_ms=e["dwell_ms"], detector=e["detector"], watchdog_s=cfg["sweep"]["watchdog_s"])

    # --- Verbindung ---

    async def _open(self) -> tuple[Link, Esp32Client, DeviceInfo, str]:
        ports = [self.port] if self.port else await asyncio.to_thread(find_ports)
        if not ports:
            raise SourceError("Kein ESP32 gefunden – per USB anschließen (Datenkabel)")
        errors = []
        for port in ports:
            try:
                link = self._link_factory(port)
            except SourceError as exc:
                if self.port:
                    raise
                errors.append(f"{port}: {exc}")
                continue
            client = Esp32Client(link)
            try:
                await client.synchronize()
                info = await client.negotiate()
                return link, client, info, port
            except SourceError as exc:
                link.close()
                if self.port or not exc.retry:
                    raise
                errors.append(f"{port}: {exc}")
        raise SourceError("Kein ESP32 mit ESP-SDR-Firmware gefunden (" + "; ".join(errors) + ")")

    def _check(self, info: DeviceInfo) -> list[int]:
        if info.family != "C5":
            log.warning("ESP32-%s statt C5 – nur 2,4 GHz möglich", info.family)
        if self.rate_hz not in info.rates:
            rates = ", ".join(f"{r / 1e6:g}" for r in info.rates)
            raise SourceError(f"Abtastrate {self.rate_hz / 1e6:g} MS/s nicht unterstützt (möglich: {rates})",
                              retry=False)
        profile = info.profile(self.rate_hz, self.fft_bins)
        if profile is None:
            sizes = sorted({p[2] for p in info.profiles if p[0] == self.rate_hz})
            raise SourceError(f"FFT-Größe {self.fft_bins} bei {self.rate_hz / 1e6:g} MS/s nicht unterstützt "
                              f"(möglich: {', '.join(map(str, sizes))})", retry=False)
        lo, hi = info.tune_range
        s = self.settings
        if s.freq_min_mhz < lo or s.freq_max_mhz > hi:
            raise SourceError(f"Bereich {s.freq_min_mhz}–{s.freq_max_mhz} MHz außerhalb des Abstimmbereichs "
                              f"{lo}–{hi} MHz", retry=False)
        return profile

    def gain_for(self, info: DeviceInfo) -> int:
        g_min, g_max, g_step = info.gain_range
        if self.gain_index < 0:
            return g_min + ((g_max - g_min) // 2 // g_step) * g_step   # Mitte des Bereichs
        if not g_min <= self.gain_index <= g_max or (self.gain_index - g_min) % g_step:
            raise SourceError(f"Verstärkungsstufe {self.gain_index} ungültig (möglich: {g_min}–{g_max}, "
                              f"Schritt {g_step})", retry=False)
        return self.gain_index

    def bandwidth_for(self, info: DeviceInfo) -> int | None:
        """Analoge Bandbreite: 0 = automatisch passend zur Abtastrate, sonst der eingestellte Wert."""
        r = info.bandwidth_range
        if r is None:
            return None    # Firmware ohne Bandbreitensteuerung
        if self.bandwidth_mhz == 0:
            return auto_bandwidth(self.rate_hz / 1e6, r)
        if not r[0] <= self.bandwidth_mhz <= r[1] or (self.bandwidth_mhz - r[0]) % r[2]:
            raise SourceError(f"Analoge Bandbreite {self.bandwidth_mhz} MHz ungültig (möglich: {r[0]}–{r[1]} MHz "
                              f"oder 0 = automatisch)", retry=False)
        return self.bandwidth_mhz

    async def _close(self, link: Link, client: Esp32Client, in_spec: bool) -> None:
        """Lauf beenden und Gerät freigeben – mit Zeitgrenze (auch beim Abbruch)."""
        try:
            async with asyncio.timeout(1.5):
                if in_spec:
                    await client.send("")
                    deadline = time.monotonic() + 1.0
                    decoder = SpecDecoder(self.fft_bins)
                    decoder.buf = client.buf
                    while time.monotonic() < deadline:
                        if any(isinstance(x, str) for x in decoder.feed(await link.read_some(0.2))):
                            break
                    client.buf = bytearray()
                await client.send("RELEASE")
                await client.line(timeout=1.0)
        except (SourceError, TimeoutError, OSError):
            pass
        finally:
            link.close()

    # --- Datenstrom ---

    async def _generate(self) -> AsyncIterator[Sweep]:
        link, client, info, port = await self._open()
        in_spec = False
        try:
            profile = self._check(info)
            gain = self.gain_for(info)
            await client.ask(f"GAIN MANUAL {gain}", "OK")  # feste Verstärkung: Pegel über Tage vergleichbar
            bandwidth = self.bandwidth_for(info)
            if bandwidth is not None:
                await client.ask(f"BANDWIDTH {bandwidth}", "OK")
            usable = usable_width_mhz(self.rate_hz / 1e6, bandwidth)
            self.status.device = {"name": f"ESP32-{info.family}", "port": port, "firmware": info.version,
                                  "gain_index": gain, "gain_range": list(info.gain_range),
                                  "sample_rate_mhz": self.rate_hz / 1e6, "fft_bins": self.fft_bins,
                                  "bandwidth_mhz": bandwidth, "usable_mhz": round(usable, 1)}
            # Schlüssel mit Präfix: „name“ u. a. sind im LogRecord reserviert
            log.info("ESP32 verbunden", extra={f"esp32_{k}": v for k, v in self.status.device.items()})

            s = self.settings
            plan = TuningPlan(s.freq_min_mhz, s.freq_max_mhz, self.rate_hz, usable)
            native = self.rate_hz / self.fft_bins
            axis = FrequencyAxis.for_range(s.freq_min_mhz * 1e6, s.freq_max_mhz * 1e6,
                                           max(float(s.bin_width_hz), native))
            stitcher = SpectrumStitcher(axis, self.rate_hz, self.fft_bins, self.use_max, usable)
            detector = 1 if self.use_max else 0
            spec_cmd = (f"SPEC {self.dwell_ms} {profile[3]} {profile[4]} {detector} {profile[1]} "
                        f"{self.fft_bins}")
            shift = 0
            while True:
                stitcher.reset()
                for center in plan.centers(shift):
                    await client.ask(f"FREQ {center}", "OK")
                    in_spec = True
                    levels = await self._capture(client, spec_cmd, center)
                    in_spec = False
                    stitcher.add(center, levels)
                shift = LO_SHIFT_MHZ if shift == 0 else -LO_SHIFT_MHZ if shift > 0 else 0
                yield Sweep(time.time(), axis, stitcher.result(), seq=self._next_seq())
        finally:
            await self._close(link, client, in_spec)

    async def _capture(self, client: Esp32Client, spec_cmd: str, center: int) -> np.ndarray:
        """Ein ``SPEC``-Lauf an einer Abstimmfrequenz; Ergebnis gemittelt (bzw. Maximum) in dB."""
        await client.send(spec_cmd)
        head = (await client.line()).split(" ")
        if head[0].startswith("ERR"):
            raise SourceError(f"ESP32 meldet bei SPEC: {' '.join(head)}")
        if head[0] != "SPEC" or len(head) != 5 or int(head[1]) != self.fft_bins or int(head[2]) != self.rate_hz:
            raise SourceError(f"ESP32: unerwarteter Spektrumkopf: {' '.join(head)[:80]}")
        decoder = SpecDecoder(self.fft_bins)
        decoder.buf = client.buf
        client.buf = bytearray()
        acc: np.ndarray | None = None
        weight = 0
        deadline = time.monotonic() + self.dwell_ms / 1000 + self.watchdog_s
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise SourceError(f"Keine Spektren vom ESP32 seit {self.watchdog_s:.0f} s (bei {center} MHz)")
            for item in decoder.feed(await client.link.read_some(min(left, 0.5))):
                if isinstance(item, str):
                    status = int(item.split(" ")[1])
                    client.buf = decoder.buf
                    self.status.bad_lines = decoder.crc_errors
                    if status != 0:
                        raise SourceError(f"ESP32-Spektrum abgebrochen: {item}")
                    if acc is None:
                        raise SourceError(f"ESP32: kein Spektrum bei {center} MHz")
                    if self.use_max:
                        return acc.astype(np.float32)
                    return (10.0 * np.log10(np.maximum(acc / weight, 1e-30))).astype(np.float32)
                db = codes_to_db(item)
                w = max(1, item.ffts)
                if self.use_max:
                    acc = db.astype(np.float64) if acc is None else np.maximum(acc, db)
                else:
                    lin = 10.0 ** (db.astype(np.float64) / 10.0) * w
                    acc = lin if acc is None else acc + lin
                weight += w
