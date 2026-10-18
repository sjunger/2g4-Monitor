"""Robustheit: Zeitsprünge (Raspberry Pi ohne Echtzeituhr) und Fehler in der Verarbeitung."""

import asyncio

import numpy as np
import pytest

from stoersucher import config as config_mod
from stoersucher.baseline import Baseline
from stoersucher.detectors import DetectorContext, ThresholdDetector
from stoersucher.engine import Engine, WaterfallBuffer
from stoersucher.model import FrequencyAxis, Sweep

AXIS = FrequencyAxis(2400e6, 1e6, 50)


def sw(t, v=-75.0, hot=None):
    lv = np.full(AXIS.num_bins, v, np.float32)
    if hot:
        lv[hot[0]:hot[1]] = -40
    return Sweep(t, AXIS, lv)


def test_zeitsprung_vor_beendet_lernphase_nicht():
    b = Baseline(AXIS, window_minutes=60, learning_minutes=10, slot_s=10)
    for i in range(30):                       # 3 s mit 10/s
        b.add(sw(1_000 + i * 0.1))
    for i in range(30):                       # Uhr springt um 50 Jahre vor (NTP-Abgleich)
        b.add(sw(1_700_000_000 + i * 0.1))
    assert not b.learned                      # nur ~1 Schlitz Daten statt 10 Minuten
    assert b.progress(1_700_000_003) < 0.05
    assert b.remaining_s(1_700_000_003) > 580   # höchstens ~2 Schlitze angerechnet


def test_zeitsprung_zurueck_in_grundlinie():
    b = Baseline(AXIS, window_minutes=60, learning_minutes=0.5, slot_s=10)
    t = 5_000.0
    for i in range(150):
        b.add(sw(t + i * 0.1))
    for i in range(400):                      # Uhr springt zurück, Daten laufen weiter
        b.add(sw(1_000 + i * 0.1))
    assert b.learned and b.count >= 3


def test_wasserfall_nach_zeitsprung_zurueck():
    wf = WaterfallBuffer(AXIS, minutes=1, rows=60)    # 1 s je Zeile
    for i in range(5):
        wf.add(sw(10_000 + i))
    before = wf.count
    for i in range(30):
        wf.add(sw(100 + i * 0.5))                       # zurück gesprungen
    assert wf.count >= before + 8


def test_detektor_zeitsprung_zurueck_beendet_spuren():
    params = dict(config_mod.DEFAULTS["monitor"])
    det = ThresholdDetector(params)
    ctx = DetectorContext(AXIS, np.full(AXIS.num_bins, -75, np.float32), np.zeros(AXIS.num_bins, bool), params)
    ups = []
    for i in range(100):
        ups += det.on_sweep(sw(10_000 + i * 0.05, hot=(20, 25)), ctx)
    assert any(u.kind == "started" for u in ups)
    ups = det.on_sweep(sw(500.0), ctx)               # Uhr springt zurück
    assert [u.kind for u in ups] == ["ended"]
    assert det.tracks == []


async def test_engine_nimmt_datenstrom_nach_fehler_wieder_auf(tmp_path):
    cfg = config_mod.load(None)
    cfg.update({"simulator": {"sweeps_per_second": 50}, "storage": {"data_dir": str(tmp_path)}})
    e = Engine(cfg)
    calls = {"n": 0}

    def flaky(sweep):
        calls["n"] += 1
        if calls["n"] == 5:
            raise RuntimeError("Testfehler")
    e.sweep_handlers.insert(0, flaky)
    original = e._on_sweep

    def broken_on_sweep(sweep):                      # Fehler außerhalb der Handler-Absicherung
        if calls["n"] == 10:
            calls["n"] += 1
            raise ValueError("Fehler in der Verarbeitung")
        original(sweep)
    e._on_sweep = broken_on_sweep
    import stoersucher.engine as eng
    real_sleep = asyncio.sleep

    async def fast_sleep(d):
        await real_sleep(min(d, 0.05))
    eng.asyncio.sleep = fast_sleep
    try:
        await e.start()
        await real_sleep(1.0)
        assert calls["n"] > 20                       # läuft nach beiden Fehlern weiter
    finally:
        eng.asyncio.sleep = real_sleep
        await e.stop()
