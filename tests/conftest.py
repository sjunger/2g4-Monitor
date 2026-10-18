from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data"
RECORDING = DATA / "hackrf_sweep_2400_2500_250k.txt"


@pytest.fixture
def recording_lines() -> list[str]:
    return RECORDING.read_text(encoding="ascii").splitlines()


@pytest.fixture
def fake_hackrf(tmp_path):
    """Erzeugt ein ausführbares Fake-``hackrf_sweep``.

    ``mode``: "replay" (Aufzeichnung ausgeben, dann mit Fehler enden),
    "notfound" (kein Gerät), "hang" (keine Ausgabe), "usb" (USB-Fehler nach Daten).
    Die Aufrufargumente werden in ``args.txt`` protokolliert.
    """
    if sys.platform == "win32":
        pytest.skip("Fake-Programm nutzt ein Shell-Skript")

    def make(mode: str) -> Path:
        script = tmp_path / "fake_hackrf_sweep.py"
        script.write_text(f"""
import sys, time
open({str(tmp_path / 'args.txt')!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')
mode = {mode!r}
if mode == 'notfound':
    sys.stderr.write('hackrf_open() failed: HACKRF_ERROR_NOT_FOUND (-5)\\nNo HackRF boards found.\\n')
    sys.exit(1)
if mode == 'hang':
    time.sleep(60)
    sys.exit(0)
for line in open({str(RECORDING)!r}):
    sys.stdout.write(line)
sys.stdout.flush()
if mode == 'usb':
    sys.stderr.write('USB error: LIBUSB_ERROR_NO_DEVICE\\n')
    sys.exit(1)
sys.exit(0)
""")
        wrapper = tmp_path / "hackrf_sweep"
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return wrapper

    return make


@pytest.fixture(autouse=True)
def _eigenes_arbeitsverzeichnis(tmp_path, monkeypatch):
    """Jeder Test läuft in einem eigenen temporären Verzeichnis, damit relative Pfade
    (z. B. ``data/``, ``logs/``) nicht im Projekt landen."""
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def _simulator_als_standard(monkeypatch):
    """Standardquelle ist im Betrieb der echte HackRF – Tests sollen ihn nie ansprechen."""
    from stoersucher import config as config_mod
    monkeypatch.setitem(config_mod.DEFAULTS["source"], "type", "simulator")
