import numpy as np
import pytest

from stoersucher.model import FrequencyAxis, SourceState, SweepSettings, hackrf_bin_width
from stoersucher.sources.simulator import SimulatorParams, SimulatorSource, SweepGenerator

AXIS = SweepSettings().expected_axis()


def mean_sweep(params: SimulatorParams, n: int = 200, t0: float = 0.0) -> np.ndarray:
    gen = SweepGenerator(AXIS, params)
    return np.mean([gen.generate(t0 + i * 0.05) for i in range(n)], axis=0)


def band(lv: np.ndarray, f_lo: float, f_hi: float) -> np.ndarray:
    f = AXIS.centers_hz / 1e6
    return lv[(f >= f_lo) & (f <= f_hi)]


def test_achse_wie_hackrf():
    assert hackrf_bin_width(250_000) == pytest.approx(20e6 / 84)
    assert hackrf_bin_width(1_000_000) == pytest.approx(1e6)
    assert AXIS.num_bins == 420


def test_deterministisch_mit_seed():
    a = SweepGenerator(AXIS, SimulatorParams(seed=42)).generate(0)
    b = SweepGenerator(AXIS, SimulatorParams(seed=42)).generate(0)
    assert np.array_equal(a, b)
    assert a.dtype == np.float32 and len(a) == AXIS.num_bins


def test_rauschteppich():
    lv = mean_sweep(SimulatorParams(seed=1, wifi_channels=[], bluetooth=False))
    assert np.median(lv) == pytest.approx(-75, abs=1.5)


def test_wlan_kanal_sichtbar():
    lv = mean_sweep(SimulatorParams(seed=1, wifi_channels=[6], bluetooth=False))
    assert band(lv, 2432, 2442).mean() > band(lv, 2470, 2480).mean() + 6


def test_dauertraeger():
    p = SimulatorParams(seed=1, wifi_channels=[], bluetooth=False, interferer="carrier", carrier_freq_mhz=2437.5)
    lv = SweepGenerator(AXIS, p).generate(0)
    peak = AXIS.centers_hz[np.argmax(lv)] / 1e6
    assert peak == pytest.approx(2437.5, abs=0.3)
    assert lv.max() > -45


def test_mikrowelle_breit_um_2455():
    base = mean_sweep(SimulatorParams(seed=1, wifi_channels=[], bluetooth=False))
    mw = mean_sweep(SimulatorParams(seed=1, wifi_channels=[], bluetooth=False, interferer="microwave"))
    assert band(mw, 2445, 2465).mean() > band(base, 2445, 2465).mean() + 10
    assert band(mw, 2400, 2420).mean() == pytest.approx(band(base, 2400, 2420).mean(), abs=1)


def test_breitband_anhebung():
    base = mean_sweep(SimulatorParams(seed=1, wifi_channels=[], bluetooth=False), n=50)
    wb = mean_sweep(SimulatorParams(seed=1, wifi_channels=[], bluetooth=False, interferer="wideband"), n=50)
    assert np.median(wb) > np.median(base) + 4


def test_stoerer_zeitweise():
    gen = SweepGenerator(AXIS, SimulatorParams(interferer="carrier", interferer_on_s=10, interferer_off_s=20))
    assert gen.interferer_active(5)
    assert not gen.interferer_active(15)
    assert gen.interferer_active(31)


def test_verstaerkung_verschiebt_pegel():
    lo = SweepGenerator(AXIS, SimulatorParams(seed=1, wifi_channels=[], bluetooth=False),
                        SweepSettings(lna_gain_db=8)).generate(0)
    hi = SweepGenerator(AXIS, SimulatorParams(seed=1, wifi_channels=[], bluetooth=False),
                        SweepSettings(lna_gain_db=32)).generate(0)
    assert np.median(hi) - np.median(lo) == pytest.approx(24, abs=2)


async def test_quelle_liefert_sweeps():
    src = SimulatorSource(SweepSettings(), SimulatorParams(seed=3), realtime=False, start_time=1000.0)
    got = []
    async for s in src.stream():
        got.append(s)
        assert src.status.state == SourceState.RUNNING
        if len(got) == 10:
            await src.stop()
    assert len(got) == 10
    assert got[1].timestamp - got[0].timestamp == pytest.approx(0.05)
    assert src.status.state == SourceState.STOPPED


async def test_reconfigure_aendert_raster():
    src = SimulatorSource(SweepSettings(), SimulatorParams(seed=3), realtime=False)
    axes = []
    async for s in src.stream():
        axes.append(s.axis.num_bins)
        if len(axes) == 3:
            await src.reconfigure(SweepSettings(freq_min_mhz=2400, freq_max_mhz=2420, bin_width_hz=1_000_000))
        if len(axes) == 6:
            await src.stop()
    assert axes[0] == 420
    assert axes[-1] == 20
