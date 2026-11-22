"""Klassifizierer „Funkvideo“ (analoge Funkkameras 2,4/5,8 GHz)."""

import numpy as np
import pytest

from stoersucher import config as config_mod
from stoersucher.detectors import Event
from stoersucher.detectors.funkvideo import FunkvideoClassifier
from stoersucher.model import Sweep, SweepSettings
from stoersucher.monitor import Monitor
from stoersucher.sources.simulator import SimulatorParams, SweepGenerator


def ev(center, bw, duty):
    e = Event("schwelle", 0, (center - bw / 2) * 1e6, (center + bw / 2) * 1e6)
    e.duty_cycle = duty
    return e


@pytest.mark.parametrize("center,bw,duty,erwartet", [
    (5800, 12, 0.98, "Funkvideo 5,8 GHz"),   # Kanal F4, dauerhaft
    (5800, 12, 0.30, None),                  # gleiche Frequenz, aber Bursts -> eher WLAN
    (5805, 20, 0.35, None),                  # WLAN 161
    (5180, 18, 0.95, None),                  # WLAN 36 dauerhaft: kein Videokanal in der Nähe
    (5800, 40, 0.95, None),                  # zu breit
    (2432, 16, 0.90, "Funkvideo 2,4 GHz"),   # V2
    (2455, 30, 0.80, None),                  # Mikrowelle: zu breit
])
def test_regeln(center, bw, duty, erwartet):
    g = FunkvideoClassifier({}).classify(ev(center, bw, duty), None)
    assert (g.signal_type if g else None) == erwartet
    if g:
        assert 0.5 <= g.confidence <= 0.95 and "Kanal" in g.detail


def test_szenario_funkkamera_5ghz(tmp_path):
    cfg = config_mod.load(None)
    cfg.update({"monitor": {"learning_minutes": 1}, "storage": {"data_dir": str(tmp_path)}})
    assert cfg["monitor"]["classifiers"] == ["funkvideo"]
    s = SweepSettings(freq_min_mhz=5150, freq_max_mhz=5925, bin_width_hz=1_000_000)
    axis = s.expected_axis()
    gen = SweepGenerator(axis, SimulatorParams(seed=3, interferer="video58", interferer_on_s=20,
                                               interferer_off_s=40, bluetooth=False), s)
    events, notices = [], []
    m = Monitor(cfg, s.gain_key, on_event=lambda k, e: events.append((k, e)),
                on_notice=lambda t, l: notices.append(t))
    t0 = 1_000_030.0
    for i in range(int(3 * 60 * 10)):        # 3 Minuten mit 10 Sweeps/s
        t = t0 + i / 10
        m.on_sweep(Sweep(t, axis, gen.generate(t), i))
    m.stop()
    ended = [e for k, e in events if k == "ended" and abs(e.f_center_hz / 1e6 - 5800) < 8]
    assert ended, "Funkkamera nicht als Ereignis erkannt"
    assert all(g.signal_type == "Funkvideo 5,8 GHz" for e in ended for g in e.guesses)
    assert any(e.guesses for e in ended)
    # schon während des Ereignisses markiert und gemeldet
    assert any(k in ("started", "updated") and e.guesses for k, e in events)
    assert any("vermutlich Funkvideo 5,8 GHz" in n for n in notices)
    assert ended[0].to_dict()["guesses"][0]["classifier"] == "funkvideo"


def test_migration_schaltet_klassifizierer_ein(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('config_version = 2\n[monitor]\nclassifiers = []\n')
    cfg = config_mod.load(p)
    assert cfg["monitor"]["classifiers"] == ["funkvideo"]
    assert f"config_version = {config_mod.CONFIG_VERSION}" in p.read_text()
