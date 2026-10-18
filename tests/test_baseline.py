import numpy as np
import pytest

from stoersucher.baseline import Baseline
from stoersucher.model import FrequencyAxis, Sweep

AXIS = FrequencyAxis(2400e6, 1e6, 50)
GAIN = (16, 20, False)


def feed(b: Baseline, t0: float, seconds: float, sps: float = 10, value=-70.0, busy=None, noise=0.0, seed=0):
    rng = np.random.default_rng(seed)
    n = int(seconds * sps)
    for i in range(n):
        lv = np.full(AXIS.num_bins, value, dtype=np.float32) + rng.normal(0, noise, AXIS.num_bins).astype(np.float32) \
            if noise else np.full(AXIS.num_bins, value, dtype=np.float32) if np.isscalar(value) else value.copy()
        b.add(Sweep(t0 + i / sps, AXIS, lv), busy)
    return t0 + n / sps


def test_lernphase_und_bereit():
    b = Baseline(AXIS, window_minutes=10, learning_minutes=1, slot_s=10)
    assert not b.ready and b.progress(0) == 0
    t = feed(b, 0, 30)
    assert b.levels is not None and not b.ready          # Werte vorhanden, Lernphase läuft
    assert 0.4 < b.progress(t) < 0.6
    feed(b, t, 40)
    assert b.ready
    assert np.allclose(b.levels, -70)


def test_median_ignoriert_kurze_bursts():
    b = Baseline(AXIS, window_minutes=10, learning_minutes=0.2, slot_s=10)
    rng = np.random.default_rng(1)
    for i in range(300):  # 30 s, 20 % der Sweeps mit starkem Signal
        lv = np.full(AXIS.num_bins, -75, dtype=np.float32)
        if rng.random() < 0.2:
            lv[10:20] = -40
        b.add(Sweep(i / 10, AXIS, lv))
    assert b.ready
    assert np.allclose(b.levels[10:20], -75)


def test_perzentil_ueber_schlitze():
    b = Baseline(AXIS, window_minutes=10, learning_minutes=0.1, slot_s=10, percentile=50)
    t = feed(b, 0, 10.1, value=-80.0)     # Schlitz 1
    t = feed(b, t, 10.1, value=-70.0)     # Schlitz 2
    t = feed(b, t, 10.1, value=-60.0)     # Schlitz 3
    assert b.count == 3
    assert np.allclose(b.levels, -70, atol=0.01)


def test_ringpuffer_vergisst_altes():
    b = Baseline(AXIS, window_minutes=0.5, learning_minutes=0.1, slot_s=10)  # 3 Schlitze
    t = feed(b, 0, 31, value=-80.0)
    t = feed(b, t, 41, value=-60.0)
    assert np.allclose(b.levels, -60)


def test_busy_bins_werden_nicht_eingelernt():
    b = Baseline(AXIS, window_minutes=10, learning_minutes=0.1, slot_s=10)
    t = feed(b, 0, 10.1, value=-75.0)
    busy = np.zeros(AXIS.num_bins, dtype=bool)
    busy[5:8] = True
    loud = np.full(AXIS.num_bins, -75, dtype=np.float32)
    loud[5:8] = -30
    for _ in range(3):
        t = feed(b, t, 10.1, value=loud, busy=busy)
    assert np.allclose(b.levels[5:8], -75)   # Störer nicht übernommen
    assert np.allclose(b.levels[20], -75)


def test_speichern_und_laden(tmp_path):
    b = Baseline(AXIS, window_minutes=10, learning_minutes=0.1, slot_s=10)
    feed(b, 0, 21, value=-66.0)
    assert b.ready
    path = tmp_path / "baseline.npz"
    b.save(path, GAIN)

    b2 = Baseline(AXIS, window_minutes=10, learning_minutes=10, slot_s=10)
    assert b2.load(path, GAIN)
    assert b2.ready and b2.loaded
    assert np.allclose(b2.levels, -66)
    assert b2.count == b.count

    assert not Baseline(AXIS, window_minutes=10).load(path, (24, 20, False))      # andere Verstärkung
    assert not Baseline(FrequencyAxis(2400e6, 0.5e6, 100), window_minutes=10).load(path, GAIN)  # anderes Raster
    assert not Baseline(AXIS, window_minutes=20).load(path, GAIN)                 # anderes Fenster


def test_defekte_datei(tmp_path):
    path = tmp_path / "baseline.npz"
    path.write_bytes(b"kaputt")
    assert not Baseline(AXIS).load(path, GAIN)


def test_nicht_gelernte_grundlinie_wird_nicht_gespeichert_geladen(tmp_path):
    b = Baseline(AXIS, window_minutes=10, learning_minutes=5, slot_s=10)
    feed(b, 0, 21)
    path = tmp_path / "b.npz"
    b.save(path, GAIN)
    assert not Baseline(AXIS, window_minutes=10, learning_minutes=5).load(path, GAIN)
