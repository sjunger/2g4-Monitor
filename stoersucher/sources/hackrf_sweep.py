"""Quelle ``hackrf_sweep``: Subprozess starten, Ausgabe parsen, Sweeps zusammensetzen.

Ausgabeformat je Zeile::

    date, time, hz_low, hz_high, hz_bin_width, num_samples, dB, dB, …

Eine Zeile deckt 5 MHz ab; die Reihenfolge innerhalb eines Durchlaufs ist nicht
strikt aufsteigend (z. B. 2400, 2410, 2405, 2415 …). Der :class:`SweepAssembler`
sortiert die Werte per Index in ein festes Raster ein.

SICHERHEIT: Es wird ausschließlich empfangen. Die Antennenspeisung wird immer mit
``-p 0`` ausgeschaltet; ein Sendemodus existiert in dieser Software nicht.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import AsyncIterator, Iterable, Iterator

import numpy as np

from ..model import FrequencyAxis, Sweep, SweepSettings
from .base import SourceError, SweepSource, register_source

log = logging.getLogger(__name__)


# --- Parser -------------------------------------------------------------------


@dataclass
class SweepLine:
    timestamp: float  # Unix-Zeit (UTC)
    hz_low: int
    hz_high: int
    bin_width_hz: float
    num_samples: int
    levels_db: np.ndarray


class LineParser:
    """Wandelt Ausgabezeilen in :class:`SweepLine` um. Defekte Zeilen ergeben ``None``.

    hackrf_sweep schreibt die lokale Uhrzeit des Rechners; sie wird nach UTC
    umgerechnet. Der Zeitstempel ändert sich nur je USB-Paket, daher wird er
    zwischengespeichert.
    """

    def __init__(self) -> None:
        self._ts_key: str | None = None
        self._ts_val: float = 0.0
        self.bad_lines = 0

    def _timestamp(self, date_s: str, time_s: str) -> float:
        key = date_s + time_s
        if key != self._ts_key:
            fmt = "%Y-%m-%d %H:%M:%S.%f" if "." in time_s else "%Y-%m-%d %H:%M:%S"
            # naive Zeit = lokale Zeit -> astimezone() interpretiert sie lokal
            self._ts_val = datetime.strptime(f"{date_s} {time_s}", fmt).astimezone().timestamp()
            self._ts_key = key
        return self._ts_val

    def parse(self, line: str) -> SweepLine | None:
        # „nan“/„inf“ enthalten ein n – normale Zeilen bestehen nur aus Ziffern und Trennzeichen.
        # (billiger als eine NumPy-Prüfung je Zeile; bei 80 Sweeps/s sind das 1600 Zeilen/s)
        if "n" in line or "N" in line:
            if line.strip():
                self.bad_lines += 1
            return None
        parts = line.strip().split(",")
        if len(parts) < 7:
            if line.strip():
                self.bad_lines += 1
            return None
        try:
            ts = self._timestamp(parts[0].strip(), parts[1].strip())
            hz_low = int(parts[2])
            hz_high = int(parts[3])
            bin_w = float(parts[4])
            n_samples = int(parts[5])
            levels = np.array(parts[6:], dtype=np.float32)
        except ValueError:
            self.bad_lines += 1
            return None
        expected = round((hz_high - hz_low) / bin_w) if bin_w > 0 else -1
        if hz_high <= hz_low or bin_w <= 0 or len(levels) != expected:
            self.bad_lines += 1
            return None
        # Die ausgegebene Bin-Breite ist auf 2 Nachkommastellen gerundet (238095.24);
        # exakt ergibt sie sich aus Zeilenbreite / Anzahl Werte.
        exact_bin_w = (hz_high - hz_low) / len(levels)
        return SweepLine(ts, hz_low, hz_high, exact_bin_w, n_samples, levels)


def parse_line(line: str) -> SweepLine | None:
    """Einzelne Zeile parsen (Komfortfunktion, z. B. für Tests)."""
    return LineParser().parse(line)


# --- Sweep-Zusammensetzung ----------------------------------------------------


class SweepAssembler:
    """Setzt Zeilen zu vollständigen Sweeps zusammen.

    - Das Raster (Bin-Breite) wird aus der ersten Zeile übernommen, da hackrf_sweep
      die gewünschte Bin-Breite rundet (z. B. 250 kHz -> 238,095 kHz).
    - Werte außerhalb von ``f_min``–``f_max`` werden abgeschnitten (hackrf_sweep
      arbeitet in 20-MHz-Schritten und liefert ggf. mehr).
    - Ein Sweep wird ausgegeben, sobald alle Bins gefüllt sind.
    - Jeder Durchlauf von hackrf_sweep beginnt mit dem Abschnitt bei ``f_min``; danach
      folgen die übrigen in nicht aufsteigender Reihenfolge. Kommt der Startabschnitt
      (oder ein bereits gefüllter Abschnitt), bevor der Sweep vollständig ist
      (verlorene Zeile, Einstieg mitten im Durchlauf), wird der unvollständige Sweep
      verworfen. So entstehen keine Sweeps aus zwei verschiedenen Durchläufen.
    """

    def __init__(self, f_min_hz: float, f_max_hz: float, min_coverage: float = 1.0):
        self.f_min_hz = float(f_min_hz)
        self.f_max_hz = float(f_max_hz)
        self.min_coverage = min_coverage
        self.axis: FrequencyAxis | None = None
        self._levels: np.ndarray | None = None
        self._filled: np.ndarray | None = None
        self._blocks: set[int] = set()   # Startindizes der schon eingetragenen Zeilen
        self._count = 0                  # Anzahl gefüllter Bins
        self._ts: float | None = None
        self._seq = 0
        self.dropped = 0

    def _init_axis(self, bin_width: float) -> None:
        self.axis = FrequencyAxis.for_range(self.f_min_hz, self.f_max_hz, bin_width)
        if self.axis.num_bins <= 0:
            raise ValueError("Frequenzbereich kleiner als eine Bin-Breite")
        self._reset()
        log.info("Frequenzraster festgelegt", extra={
            "start_hz": self.axis.start_hz, "bin_width_hz": round(bin_width, 2), "bins": self.axis.num_bins})

    def _reset(self) -> None:
        assert self.axis is not None
        self._levels = np.full(self.axis.num_bins, np.nan, dtype=np.float32)
        self._filled = np.zeros(self.axis.num_bins, dtype=bool)
        self._blocks = set()
        self._count = 0
        self._ts = None

    def _emit(self) -> Sweep | None:
        assert self.axis is not None and self._filled is not None and self._levels is not None
        coverage = self._count / self.axis.num_bins
        sweep = None
        if coverage >= self.min_coverage and coverage > 0:
            levels = self._levels.copy()
            if coverage < 1.0:
                # Lücken mit dem Median füllen, damit nachfolgende Stufen keine NaN sehen
                levels[~self._filled] = np.nanmedian(levels)
            self._seq += 1
            sweep = Sweep(self._ts or 0.0, self.axis, levels, self._seq)
        elif coverage > 0:
            self.dropped += 1
        self._reset()
        return sweep

    def add(self, line: SweepLine) -> Sweep | None:
        """Zeile hinzufügen. Gibt einen fertigen Sweep zurück oder ``None``."""
        if self.axis is None or abs(line.bin_width_hz - self.axis.bin_width_hz) > 1e-3:
            self._init_axis(line.bin_width_hz)
        assert self.axis is not None and self._filled is not None and self._levels is not None

        start = int(round((line.hz_low - self.axis.start_hz) / self.axis.bin_width_hz))
        n = len(line.levels_db)
        lo, hi = max(start, 0), min(start + n, self.axis.num_bins)
        if lo >= hi:
            return None  # komplett außerhalb des Bereichs

        result = None
        if self._count and (lo == 0 or lo in self._blocks or self._filled[lo:hi].any()):
            # Neuer Durchlauf hat begonnen (Startabschnitt bei f_min oder bereits gefüllter
            # Abschnitt) – der bisherige war unvollständig.
            result = self._emit()

        if self._ts is None:
            self._ts = line.timestamp
        self._levels[lo:hi] = line.levels_db[lo - start:hi - start]
        self._filled[lo:hi] = True
        self._blocks.add(lo)
        self._count += hi - lo

        if self._count >= self.axis.num_bins:
            return self._emit()
        return result

    def feed(self, lines: Iterable[SweepLine]) -> Iterator[Sweep]:
        for line in lines:
            sweep = self.add(line)
            if sweep is not None:
                yield sweep


# --- Subprozess-Quelle --------------------------------------------------------


def build_command(settings: SweepSettings, executable: str = "hackrf_sweep", serial: str = "") -> list[str]:
    """Kommandozeile für hackrf_sweep. ``-p 0`` (Antennenspeisung aus) ist fest verdrahtet."""
    cmd = [
        executable,
        "-f", f"{settings.freq_min_mhz}:{settings.freq_max_mhz}",
        "-w", str(int(settings.bin_width_hz)),
        "-l", str(int(settings.lna_gain_db)),
        "-g", str(int(settings.vga_gain_db)),
        "-a", "1" if settings.amp_enable else "0",
        "-p", "0",  # Antennenspeisung (Bias-Tee) IMMER aus – nicht konfigurierbar
    ]
    if serial:
        cmd += ["-d", serial]
    return cmd


def classify_error(stderr_text: str, returncode: int | None) -> tuple[str, bool]:
    """Fehlermeldung von hackrf_sweep in verständlichen Text übersetzen.

    Gibt (Meldung, Neuversuch sinnvoll) zurück.
    """
    t = stderr_text.lower()
    if "no hackrf boards found" in t or "hackrf_error_not_found" in t or "not found" in t and "hackrf" in t:
        return "Kein HackRF gefunden – Gerät angeschlossen?", True
    if "resource busy" in t or "access denied" in t or "insufficient permissions" in t or "access" in t and "denied" in t:
        return "Kein Zugriff auf den HackRF – von anderem Programm belegt oder fehlende Rechte (udev)", True
    if "libusb" in t or "usb" in t or "transfer" in t and "error" in t:
        return "USB-Fehler beim HackRF – Kabel/Anschluss prüfen", True
    if "invalid" in t or "usage" in t or "argument" in t:
        return "hackrf_sweep lehnt die Parameter ab: " + _last_line(stderr_text), False
    detail = _last_line(stderr_text)
    return f"hackrf_sweep beendet (Code {returncode})" + (f": {detail}" if detail else ""), True


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    return lines[-1] if lines else ""


# Übliche Installationsorte – per Doppelklick gestartete Programme (macOS Finder,
# systemd) kennen den PATH der Shell nicht, z. B. fehlt /opt/homebrew/bin.
_SEARCH_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
                "C:/Program Files/HackRF/bin", "C:/hackrf/bin")


def find_executable(name: str) -> str | None:
    """Programm über PATH und übliche Installationsorte finden."""
    found = shutil.which(name)
    if found:
        return found
    if os.path.sep in name or "/" in name:
        return None  # ausdrücklicher Pfad, der nicht existiert
    for d in _SEARCH_DIRS:
        for candidate in (os.path.join(d, name), os.path.join(d, name + ".exe")):
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    return None


# Zeitgrenzen beim Beenden von hackrf_sweep (Sekunden)
TERM_WAIT_S = 3.0
KILL_WAIT_S = 3.0


@register_source("hackrf")
class HackRFSweepSource(SweepSource):
    """Liest Sweeps aus ``hackrf_sweep`` (Subprozess)."""

    def __init__(self, settings: SweepSettings, executable: str = "hackrf_sweep", serial: str = "",
                 watchdog_s: float = 5.0):
        super().__init__(settings)
        self.executable = executable
        self.serial = serial
        self.watchdog_s = watchdog_s
        self._parser = LineParser()

    @classmethod
    def from_config(cls, cfg) -> "HackRFSweepSource":
        return cls(SweepSettings.from_config(cfg["sweep"]), cfg["source"]["hackrf_sweep_path"],
                   cfg["source"]["serial"], cfg["sweep"]["watchdog_s"])

    def _resolve_executable(self) -> str:
        path = find_executable(self.executable)
        if path is None:
            hint = " (Homebrew: brew install hackrf)" if sys.platform == "darwin" else ""
            raise SourceError(f"Programm '{self.executable}' nicht gefunden{hint}", retry=True)
        return path

    async def _generate(self) -> AsyncIterator[Sweep]:
        exe = self._resolve_executable()
        cmd = build_command(self.settings, exe, self.serial)
        log.info("Starte hackrf_sweep", extra={"cmd": " ".join(cmd)})
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
        except OSError as exc:
            raise SourceError(f"hackrf_sweep konnte nicht gestartet werden: {exc}") from exc

        stderr_tail: deque[str] = deque(maxlen=30)
        stderr_task = asyncio.create_task(self._drain_stderr(proc, stderr_tail))
        assembler = SweepAssembler(self.settings.freq_min_mhz * 1e6, self.settings.freq_max_mhz * 1e6)
        assert proc.stdout is not None
        buf = ""
        try:
            while True:
                try:
                    # asyncio.timeout statt wait_for: wait_for verschluckt unter Python 3.11 einen
                    # Abbruch, wenn gleichzeitig Daten ankommen (Bandwechsel blieb dann hängen)
                    async with asyncio.timeout(self.watchdog_s):
                        chunk = await proc.stdout.read(65536)
                except TimeoutError:
                    raise SourceError(f"Keine Daten von hackrf_sweep seit {self.watchdog_s:.0f} s") from None
                if not chunk:
                    break  # Prozess hat stdout geschlossen
                # Ausgabe ist reines ASCII: blockweise dekodieren statt je Zeile
                buf += chunk.decode("ascii", "replace")
                *lines, buf = buf.split("\n")
                for raw in lines:
                    parsed = self._parser.parse(raw)
                    if parsed is None:
                        continue
                    sweep = assembler.add(parsed)
                    if sweep is not None:
                        sweep.seq = self._next_seq()
                        yield sweep
                self.status.bad_lines = self._parser.bad_lines
                self.status.dropped_sweeps = assembler.dropped
            # stdout zu -> Prozess endet
            try:
                rc = await asyncio.wait_for(proc.wait(), timeout=3)
            except asyncio.TimeoutError:
                rc = None
            await asyncio.wait_for(stderr_task, timeout=1)
            msg, retry = classify_error("\n".join(stderr_tail), rc)
            raise SourceError(msg, retry=retry)
        finally:
            await self._terminate(proc)
            stderr_task.cancel()

    @staticmethod
    async def _drain_stderr(proc: asyncio.subprocess.Process, tail: deque[str]) -> None:
        assert proc.stderr is not None
        while True:
            line = await proc.stderr.readline()
            if not line:
                return
            text = line.decode("utf-8", "replace").rstrip()
            if text:
                tail.append(text)
                log.debug("hackrf_sweep: %s", text)

    @staticmethod
    async def _terminate(proc: asyncio.subprocess.Process) -> None:
        """hackrf_sweep beenden – mit Zeitgrenzen: Ein im USB-Treiber festhängender Prozess
        endet auch nach SIGKILL erst, wenn der Treiber ihn freigibt. Darauf wird nicht
        unbegrenzt gewartet, sonst hinge das ganze Programm beim Beenden."""
        if proc.returncode is not None:
            return
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=TERM_WAIT_S)
            return
        except ProcessLookupError:
            return
        except asyncio.TimeoutError:
            log.warning("hackrf_sweep reagiert nicht – erzwinge Beenden")
        try:
            proc.kill()
            await asyncio.wait_for(proc.wait(), timeout=KILL_WAIT_S)
        except ProcessLookupError:
            pass
        except asyncio.TimeoutError:
            log.error("hackrf_sweep lässt sich nicht beenden (USB hängt?) – Prozess wird zurückgelassen. "
                      "HackRF ggf. kurz abziehen.", extra={"pid": proc.pid})
