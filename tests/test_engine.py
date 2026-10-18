import asyncio
import json
import struct

import numpy as np
import pytest

from stoersucher import config as config_mod
from stoersucher.engine import (KIND_FRAME, KIND_WF_HISTORY, KIND_WF_ROW, Client, Engine, WaterfallBuffer, pack)
from stoersucher.model import FrequencyAxis, Sweep

AXIS = FrequencyAxis(2400e6, 1e6, 100)


def sweep(t: float, value: float = -70.0, seq: int = 0, axis: FrequencyAxis = AXIS) -> Sweep:
    return Sweep(t, axis, np.full(axis.num_bins, value, dtype=np.float32), seq)


def unpack(data: bytes):
    kind, seq, ts, n = struct.unpack_from("<B3xIdI4x", data)
    return kind, seq, ts, n, data[24:]


def test_kopf_ist_24_byte():
    data = pack(KIND_FRAME, 7, 123.5, 3, np.zeros(3, np.float32))
    kind, seq, ts, n, rest = unpack(data)
    assert (kind, seq, ts, n) == (KIND_FRAME, 7, 123.5, 3)
    assert len(rest) == 12


def test_wasserfall_zeile_ist_maximum():
    wf = WaterfallBuffer(AXIS, minutes=1, rows=60)  # 1 Zeile je Sekunde
    assert wf.add(sweep(0.0, -70)) is None
    assert wf.add(sweep(0.5, -40)) is None
    row = wf.add(sweep(1.0, -60))
    assert row is not None
    assert row[1].max() == pytest.approx(-40)
    assert wf.count == 1


def test_wasserfall_ringpuffer_chronologisch():
    wf = WaterfallBuffer(AXIS, minutes=0.05, rows=3)  # 1 s je Zeile
    t = 0.0
    for v in range(5):
        wf.add(sweep(t, -100 + v)); t += 1.0
        wf.add(sweep(t, -100 + v)); t += 0.001
    ts, data = wf.history()
    assert len(ts) == 3
    assert np.all(np.diff(ts) > 0)
    assert list(data[:, 0]) == [-98, -97, -96]


def test_client_verwirft_aelteste():
    c = Client(maxsize=2)
    for i in range(4):
        c.offer(str(i))
    assert c.dropped == 2
    assert [c.queue.get_nowait(), c.queue.get_nowait()] == ["2", "3"]


def make_engine() -> Engine:
    cfg = config_mod.load(None)
    cfg.update({"display": {"averaging_sweeps": 4, "waterfall_minutes": 1}})
    return Engine(cfg)


def test_mittelwert_spitze_und_bild():
    e = make_engine()
    e._on_sweep(sweep(0, -80))
    e._on_sweep(sweep(0.1, -40))
    frame = e.build_frame()
    kind, seq, ts, n, rest = unpack(frame)
    arr = np.frombuffer(rest, dtype=np.float32).reshape(3, n)
    assert kind == KIND_FRAME and n == 100 and ts == pytest.approx(0.1)
    assert arr[0, 0] == pytest.approx(-40)               # aktuell
    assert arr[1, 0] == pytest.approx(-40)               # Spitze
    assert arr[2, 0] == pytest.approx(-80 + 0.25 * 40)   # EMA mit alpha 1/4
    assert e.build_frame() is None                       # nichts Neues
    e._on_sweep(sweep(0.2, -90))
    arr = np.frombuffer(unpack(e.build_frame())[4], dtype=np.float32).reshape(3, 100)
    assert arr[1, 0] == pytest.approx(-90)               # Spitze seit letztem Bild


def test_rasterwechsel_setzt_zurueck():
    e = make_engine()
    c = Client(maxsize=100)
    e.clients.add(c)
    e._on_sweep(sweep(0, -50))
    other = FrequencyAxis(2400e6, 0.5e6, 200)
    e._on_sweep(sweep(1, -70, axis=other))
    assert e.axis == other
    assert e.waterfall.axis == other
    msgs = [json.loads(m) for m in iter(lambda: None if c.queue.empty() else c.queue.get_nowait(), None)
            if isinstance(m, str)]
    assert [m["axis"]["num_bins"] for m in msgs if m["type"] == "axis"] == [100, 200]


def test_neuer_client_erhaelt_hello_und_verlauf():
    e = make_engine()
    for i in range(5):
        e._on_sweep(sweep(i * 1.0, -60))
    c = Client()
    e.add_client(c)
    hello = json.loads(c.queue.get_nowait())
    assert hello["type"] == "hello" and hello["axis"]["num_bins"] == 100
    assert hello["waterfall"]["rows"] == 600
    kind, m, _, n, rest = unpack(c.queue.get_nowait())
    assert kind == KIND_WF_HISTORY and n == 100
    assert len(rest) == m * 8 + m * n * 4


async def test_apply_config_reconfigure_und_hinweise(tmp_path):
    cfg = config_mod.load(tmp_path / "c.toml")
    cfg.update({"simulator": {"sweeps_per_second": 50}})
    e = Engine(cfg)
    await e.start()
    try:
        await asyncio.sleep(0.2)
        notes = await e.apply_config({"sweep": {"lna_gain_db": 24}})
        assert any("Verstärkung" in n for n in notes)
        assert config_mod.load(tmp_path / "c.toml")["sweep"]["lna_gain_db"] == 24
        await asyncio.sleep(0.3)
        assert e.source.settings.lna_gain_db == 24
        notes = await e.apply_config({"display": {"waterfall_minutes": 10}})
        assert any("Wasserfall" in n for n in notes)
        assert e.waterfall.minutes == 10
        e.set_interferer("carrier")
        assert e.source.params.interferer == "carrier"
        with pytest.raises(config_mod.ConfigError):
            await e.apply_config({"sweep": {"lna_gain_db": 5}})
    finally:
        await e.stop()
