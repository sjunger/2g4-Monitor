"""Beenden darf nie hängen bleiben – auch wenn hackrf_sweep im USB-Treiber festhängt."""

import asyncio
import subprocess
import sys
import time

import stoersucher.engine as engine_mod
import stoersucher.sources.hackrf_sweep as hs
from stoersucher import config as config_mod
from stoersucher.engine import Engine


class StuckProcess:
    """Verhält sich wie ein Prozess, der weder auf TERM noch auf KILL endet."""

    returncode = None
    pid = 4711

    def __init__(self):
        self.signals = []

    def terminate(self):
        self.signals.append("TERM")

    def kill(self):
        self.signals.append("KILL")

    async def wait(self):
        await asyncio.Event().wait()   # endet nie


async def test_hackrf_sweep_beenden_hat_zeitgrenze(monkeypatch):
    monkeypatch.setattr(hs, "TERM_WAIT_S", 0.1)
    monkeypatch.setattr(hs, "KILL_WAIT_S", 0.1)
    proc = StuckProcess()
    t0 = time.monotonic()
    await asyncio.wait_for(hs.HackRFSweepSource._terminate(proc), timeout=2)
    assert time.monotonic() - t0 < 1 and proc.signals == ["TERM", "KILL"]


async def test_quelle_anhalten_hat_zeitgrenze(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_mod, "SOURCE_STOP_TIMEOUT_S", 0.2)
    cfg = config_mod.load(None)
    cfg.update({"storage": {"data_dir": str(tmp_path)}})
    e = Engine(cfg)

    release = asyncio.Event()

    async def stubborn():                # ignoriert jeden Abbruch, bis der Test sie freigibt
        while not release.is_set():
            try:
                await release.wait()
            except asyncio.CancelledError:
                continue
    task = asyncio.create_task(stubborn())
    e._source_task = task
    t0 = time.monotonic()
    await asyncio.wait_for(e._stop_source(), timeout=5)
    assert time.monotonic() - t0 < 3
    assert e._source_task is None
    release.set()                        # aufräumen
    await asyncio.wait_for(task, timeout=2)


NOTBREMSE = r"""
import asyncio, os, signal, sys
import stoersucher.__main__ as m
import stoersucher.web.server as srv
from stoersucher import config as c

async def haengt(engine, host, port):        # Herunterfahren hängt vollständig
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            continue

srv.run_server = haengt
m.SHUTDOWN_GRACE_S = 1.0
cfg = c.load(None)
cfg.update({"storage": {"data_dir": sys.argv[1]}, "source": {"type": "simulator"}})

async def main():
    asyncio.get_running_loop().call_later(0.3, os.kill, os.getpid(), signal.SIGTERM)
    await m.run_web(cfg)

asyncio.run(main())
print("nicht erreicht")
"""


def test_notbremse_beendet_haengendes_herunterfahren(tmp_path):
    t0 = time.monotonic()
    r = subprocess.run([sys.executable, "-c", NOTBREMSE, str(tmp_path)], capture_output=True, text=True,
                       timeout=20, cwd=tmp_path)
    assert r.returncode == 1, r.stderr
    assert time.monotonic() - t0 < 10
    assert "nicht erreicht" not in r.stdout


# --- Bandwechsel: verschluckter Abbruch darf den Neustart der Quelle nicht blockieren ----------


async def test_neustart_trotz_verschlucktem_abbruch():
    import numpy as np
    from stoersucher.model import FrequencyAxis, Sweep, SweepSettings
    from stoersucher.sources.base import SweepSource

    class Schluckende(SweepSource):
        """Liefert schnell Daten und verschluckt den ersten Abbruch (wie wait_for unter 3.11)."""
        source_type = "test"
        generations: list = []

        async def _generate(self):
            band = self.settings.freq_min_mhz
            self.generations.append(band)
            axis = FrequencyAxis(band * 1e6, 1e6, 10)
            swallowed = False
            while True:
                try:
                    await asyncio.sleep(0.002)     # wartet wie beim Lesen von hackrf_sweep
                except asyncio.CancelledError:
                    if swallowed:
                        raise
                    swallowed = True       # Abbruch geht „verloren“
                yield Sweep(time.time(), axis, np.zeros(10, np.float32))

    src = Schluckende(SweepSettings())
    seen = []

    async def consume():
        async for s in src.stream():
            seen.append(s.axis.start_hz)
            if len(seen) == 50:
                await src.reconfigure(SweepSettings(freq_min_mhz=5150, freq_max_mhz=5925, bin_width_hz=1_000_000))
            if s.axis.start_hz == 5150e6:
                await src.stop()

    # asyncio.wait statt wait_for: ein hängender Abbruch soll den Test scheitern lassen, nicht blockieren
    task = asyncio.create_task(consume())
    done, _ = await asyncio.wait({task}, timeout=5)
    assert done, "Bandwechsel hängt (Lese-Aufgabe lässt sich nicht beenden)"
    task.result()
    assert Schluckende.generations == [2400, 5150]
    assert seen[-1] == 5150e6
