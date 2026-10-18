"""Tests für hackrf_sweep-Quelle (mit Fake-Programm) und Replay-Quelle."""

import asyncio
from pathlib import Path

import pytest

import stoersucher
from stoersucher.model import SourceState, SweepSettings
from stoersucher.sources import HackRFSweepSource, ReplaySource, create_source
from stoersucher.sources.hackrf_sweep import build_command, classify_error
from stoersucher import config as config_mod

from .conftest import RECORDING


# --- Sicherheit ---------------------------------------------------------------


def test_kommando_hat_immer_antennenspeisung_aus():
    for amp in (False, True):
        cmd = build_command(SweepSettings(amp_enable=amp))
        i = cmd.index("-p")
        assert cmd[i + 1] == "0"
        assert cmd.count("-p") == 1


def test_kommando_parameter():
    cmd = build_command(SweepSettings(2400, 2500, 250000, 24, 30, True), "hs", "abc")
    assert cmd == ["hs", "-f", "2400:2500", "-w", "250000", "-l", "24", "-g", "30", "-a", "1", "-p", "0", "-d", "abc"]


def test_kein_sendecode_im_paket():
    pkg = Path(stoersucher.__file__).parent
    for py in pkg.rglob("*.py"):
        text = py.read_text(encoding="utf-8")
        assert "hackrf_transfer" not in text, py
        assert "antenna_enable(1" not in text, py


def test_settings_ohne_bias_tee_feld():
    assert not any("antenna" in f or "bias" in f for f in SweepSettings.__dataclass_fields__)


# --- Fehlerklassifizierung ----------------------------------------------------


@pytest.mark.parametrize("stderr,expected", [
    ("hackrf_open() failed: HACKRF_ERROR_NOT_FOUND (-5)\nNo HackRF boards found.", "Kein HackRF gefunden"),
    ("hackrf_open() failed: Resource busy", "Kein Zugriff"),
    ("USB error: LIBUSB_ERROR_NO_DEVICE", "USB-Fehler"),
    ("", "beendet (Code 1)"),
])
def test_classify_error(stderr, expected):
    msg, retry = classify_error(stderr, 1)
    assert expected in msg
    assert retry


# --- hackrf_sweep-Quelle mit Fake-Programm -------------------------------------


async def collect(src, n_max=100, timeout=10.0):
    got, states = [], []
    src.add_status_listener(lambda st: states.append((st.state, st.message)))

    async def run():
        async for s in src.stream():
            got.append(s)
            if len(got) >= n_max:
                await src.stop()

    try:
        await asyncio.wait_for(run(), timeout)
    except asyncio.TimeoutError:
        await src.stop()
    return got, states


async def test_hackrf_quelle_liest_sweeps(fake_hackrf, tmp_path):
    exe = fake_hackrf("replay")
    src = HackRFSweepSource(SweepSettings(), str(exe))
    got, states = await collect(src, n_max=25)
    assert len(got) == 25
    assert got[0].axis.num_bins == 420
    assert (SourceState.RUNNING, "") in states
    args = (tmp_path / "args.txt").read_text()
    assert "-p 0" in args


async def test_hackrf_quelle_kein_geraet_und_neuversuch(fake_hackrf, tmp_path):
    exe = fake_hackrf("notfound")
    src = HackRFSweepSource(SweepSettings(), str(exe))
    src.backoff_steps = (0.05,)
    got, states = await collect(src, timeout=2.0)  # großzügig: Prozessstart kann unter Last dauern
    assert got == []
    errors = [m for s, m in states if s == SourceState.ERROR]
    assert errors and "Kein HackRF gefunden" in errors[0]
    # mehrfach neu gestartet
    assert len((tmp_path / "args.txt").read_text().splitlines()) >= 2
    assert src.status.reconnects >= 1


async def test_hackrf_quelle_usb_fehler_nach_daten(fake_hackrf):
    exe = fake_hackrf("usb")
    src = HackRFSweepSource(SweepSettings(), str(exe))
    src.backoff_steps = (0.05,)
    got, states = await collect(src, n_max=45, timeout=5)
    assert len(got) == 45  # 30 Sweeps, Fehler, Neuverbindung, weitere Sweeps
    assert any(s == SourceState.ERROR and "USB-Fehler" in m for s, m in states)


async def test_hackrf_quelle_watchdog(fake_hackrf):
    exe = fake_hackrf("hang")
    src = HackRFSweepSource(SweepSettings(), str(exe), watchdog_s=0.3)
    src.backoff_steps = (5,)
    got, states = await collect(src, timeout=1.5)
    assert any(s == SourceState.ERROR and "Keine Daten" in m for s, m in states)


async def test_hackrf_programm_fehlt():
    src = HackRFSweepSource(SweepSettings(), "/nicht/vorhanden/hackrf_sweep")
    src.backoff_steps = (5,)
    got, states = await collect(src, timeout=0.3)
    assert any(s == SourceState.ERROR and "nicht gefunden" in m for s, m in states)


# --- Replay --------------------------------------------------------------------


async def test_replay_einmal():
    src = ReplaySource(SweepSettings(), RECORDING, speed=0, loop=False)
    got, states = await collect(src)
    assert len(got) == 30
    assert states[-1][0] == SourceState.STOPPED
    assert all(b.timestamp >= a.timestamp for a, b in zip(got, got[1:]))


async def test_replay_schleife():
    src = ReplaySource(SweepSettings(), RECORDING, speed=0, loop=True)
    got, _ = await collect(src, n_max=75)
    assert len(got) == 75
    assert [s.seq for s in got] == list(range(1, 76))


async def test_replay_echtzeit_tempo():
    src = ReplaySource(SweepSettings(), RECORDING, speed=1.0, loop=False)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    got, _ = await collect(src)
    elapsed = loop.time() - t0
    assert len(got) == 30
    assert 0.25 < elapsed < 1.5  # Aufzeichnung dauert ca. 0,4 s


async def test_replay_datei_fehlt():
    src = ReplaySource(SweepSettings(), "/nicht/da.txt", speed=0, loop=False)
    got, states = await collect(src, timeout=0.3)
    assert got == []
    assert any(s == SourceState.ERROR and "nicht gefunden" in m for s, m in states)


def test_create_source_aus_konfiguration():
    cfg = config_mod.load(None)
    cfg.update({"source": {"type": "replay", "replay_file": str(RECORDING)}})
    assert isinstance(create_source(cfg), ReplaySource)
    cfg.update({"source": {"type": "hackrf"}})
    assert isinstance(create_source(cfg), HackRFSweepSource)
