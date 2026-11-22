"""Bänder 2,4/5 GHz: Vorgaben, Kanalraster, Grundlinie je Band, Verlauf nach Band."""

import asyncio
import time

import numpy as np
import pytest

from stoersucher import config as config_mod
from stoersucher.bands import BANDS, band_range, detect_band
from stoersucher.channels import get_plan, get_plans
from stoersucher.engine import Engine
from stoersucher.model import FrequencyAxis, Sweep, SweepSettings
from stoersucher.monitor import Monitor
from stoersucher.sources.simulator import SimulatorParams, SweepGenerator, wifi_center_mhz
from stoersucher.storage import StorageService


def test_bandvorgaben_in_konfiguration():
    cfg = config_mod.load(None)
    assert cfg["sweep"]["band"] == "2g4"
    cfg.update({"sweep": {"band": "5g"}})
    assert (cfg["sweep"]["freq_min_mhz"], cfg["sweep"]["freq_max_mhz"], cfg["sweep"]["bin_width_hz"]) == \
        (5150, 5925, 1_000_000)
    cfg.update({"sweep": {"freq_max_mhz": 5875}})             # von Hand geändert
    assert cfg["sweep"]["band"] == "eigen"
    cfg.update({"sweep": {"band": "2g4"}})
    assert cfg["sweep"]["freq_max_mhz"] == 2500 and cfg["sweep"]["bin_width_hz"] == 250_000
    with pytest.raises(config_mod.ConfigError):
        cfg.update({"sweep": {"band": "60g"}})


def test_band_aus_aelterer_datei_erkannt(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text("config_version = 2\n[sweep]\nfreq_min_mhz = 5150\nfreq_max_mhz = 5925\nbin_width_hz = 1000000\n")
    assert config_mod.load(p)["sweep"]["band"] == "5g"
    assert detect_band(2400, 2500, 250000) == "2g4" and detect_band(2400, 2483, 250000) == "eigen"
    assert band_range("5g") == (5150, 5925) and band_range("x") is None



def test_band_ohne_bereich_in_datei(tmp_path):
    """Von Hand nur das Band eingetragen: dessen Bereich gilt (bis 1.6.1 sprang es auf 2,4 GHz)."""
    p = tmp_path / "c.toml"
    p.write_text('config_version = 4\n[sweep]\nband = "13cm"\n', encoding="utf-8")
    sw = config_mod.load(p)["sweep"]
    assert (sw["band"], sw["freq_min_mhz"], sw["freq_max_mhz"], sw["bin_width_hz"]) == ("13cm", 2320, 2450, 250_000)
    # Band und passender/abweichender Bereich: der Bereich entscheidet wie bisher
    p.write_text('config_version = 4\n[sweep]\nband = "5g"\nfreq_min_mhz = 2400\nfreq_max_mhz = 2483\n',
                 encoding="utf-8")
    assert config_mod.load(p)["sweep"]["band"] == "eigen"
    # unbekanntes Band: Warnung, Band aus dem Bereich
    p.write_text('config_version = 4\n[sweep]\nband = "xyz"\n', encoding="utf-8")
    assert config_mod.load(p)["sweep"]["band"] == "2g4"


def test_kanalraster_5ghz():
    w = get_plan("wifi5")
    by = {c.label: c for c in w.channels}
    assert by["WLAN 36"].f_center_mhz == 5180 and by["WLAN 165"].f_center_mhz == 5825
    assert "DFS" in by["WLAN 100"].note and by["WLAN 100"].style == ""
    assert {c.label for c in w.channels if c.style == "extended"} == {"WLAN 144", "WLAN 169", "WLAN 173", "WLAN 177"}
    reg = get_plan("reg5").channels
    ext = [c for c in reg if c.style == "extended"]
    assert len(ext) == 1 and (ext[0].f_low_mhz, ext[0].f_high_mhz) == (5875, 5925)
    video = get_plan("video58").channels
    assert len(video) == 40 and {c.lane for c in video} == {0, 1, 2, 3, 4}
    known = {p.id for p in get_plans()}
    assert all(set(BANDS[b].plans) <= known for b in BANDS)


def test_simulator_5ghz():
    assert wifi_center_mhz(1) == 2412 and wifi_center_mhz(13) == 2472 and wifi_center_mhz(36) == 5180
    s = SweepSettings(freq_min_mhz=5150, freq_max_mhz=5925, bin_width_hz=1_000_000)
    ax = s.expected_axis()
    assert ax.num_bins == 775
    g = SweepGenerator(ax, SimulatorParams(seed=1, interferer="video58", bluetooth=False), s)
    lv = np.mean([g.generate(i) for i in range(50)], axis=0)
    f = ax.centers_hz / 1e6
    assert lv[(f > 5797) & (f < 5803)].mean() > lv[(f > 5600) & (f < 5650)].mean() + 25


def test_grundlinie_je_band_bleibt_erhalten(tmp_path):
    cfg = config_mod.load(None)
    cfg.update({"monitor": {"learning_minutes": 0.5}, "storage": {"data_dir": str(tmp_path)}})
    notices = []
    m = Monitor(cfg, (16, 20, False), on_notice=lambda t, l: notices.append(t))
    ax24 = FrequencyAxis(2400e6, 1e6, 100)
    ax5 = FrequencyAxis(5150e6, 1e6, 775)
    t = 0.0
    for i in range(400):                       # 2,4 GHz lernen
        t = i * 0.1
        m.on_sweep(Sweep(t, ax24, np.full(100, -70, np.float32)))
    assert m.status()["learning"] is False
    for i in range(50):                        # Wechsel auf 5 GHz: neue Lernphase
        m.on_sweep(Sweep(t + 1 + i * 0.1, ax5, np.full(775, -60, np.float32)))
    assert m.status()["learning"] is True
    assert sorted(p.name for p in tmp_path.glob("baseline_*.npz")) == ["baseline_2400-2500_1000000.npz"]
    m.on_sweep(Sweep(t + 10, ax24, np.full(100, -70, np.float32)))   # zurück auf 2,4 GHz
    assert m.status()["learning"] is False and m.status()["baseline_loaded"] is True
    assert any("Gespeicherte Grundlinie" in n for n in notices)


async def test_verlauf_nach_band(tmp_path):
    cfg = config_mod.load(None)
    cfg.update({"storage": {"data_dir": str(tmp_path)}})
    svc = StorageService(cfg)
    await svc.start()
    now = time.time()
    t0 = (now // 60 - 4) * 60
    ax24 = FrequencyAxis(2400e6, 1e6, 100)
    ax5 = FrequencyAxis(5150e6, 1e6, 775)
    for i in range(120):                       # 2 Minuten 2,4 GHz, dann 2 Minuten 5 GHz
        svc.on_sweep(Sweep(t0 + i, ax24, np.full(100, -70, np.float32)))
    for i in range(120, 240):
        svc.on_sweep(Sweep(t0 + i, ax5, np.full(775, -60, np.float32)))
    h24 = await svc.history("hour", None, "max", band_range("2g4"))
    h5 = await svc.history("hour", None, "max", band_range("5g"))
    assert h24["axis"]["num_bins"] == 100 and h24["minutes"] == 2
    assert h5["axis"]["num_bins"] == 775 and h5["minutes"] >= 2
    await svc.stop()


async def test_bandwechsel_ueber_engine(tmp_path):
    cfg = config_mod.load(None)
    cfg.update({"simulator": {"sweeps_per_second": 50}, "storage": {"data_dir": str(tmp_path)}})
    e = Engine(cfg)
    await e.start()
    try:
        await asyncio.sleep(0.3)
        assert e.axis.num_bins == 420
        await e.apply_config({"sweep": {"band": "5g"}})
        assert e.hello_message()["band"] == "5g"
        await asyncio.sleep(0.5)
        assert e.axis.num_bins == 775 and e.axis.start_hz == 5150e6
    finally:
        await e.stop()


def test_amateurfunkbaender():
    b13, b6 = BANDS["13cm"], BANDS["6cm"]
    assert (b13.f_min_mhz, b13.f_max_mhz) == (2320, 2450) and (b6.f_min_mhz, b6.f_max_mhz) == (5650, 5850)
    assert detect_band(2320, 2450, 250_000) == "13cm" and detect_band(5650, 5850, 250_000) == "6cm"
    assert band_range("6cm") == (5650, 5850)
    assert not b13.non_eu and not b6.non_eu          # Kennzeichnung „nicht EU“ nur für ISM/WLAN
    cfg = config_mod.load(None)
    cfg.update({"sweep": {"band": "6cm"}})
    assert (cfg["sweep"]["freq_min_mhz"], cfg["sweep"]["freq_max_mhz"], cfg["sweep"]["bin_width_hz"]) == (5650, 5850, 250_000)


def test_bandplaene_amateurfunk():
    for plan_id, lo, hi in (("afu13", 2320, 2450), ("afu6", 5650, 5850)):
        chans = get_plan(plan_id).channels
        assert all(lo <= c.f_low_mhz < c.f_high_mhz <= hi for c in chans), plan_id
        # Zuweisung (Spur 0) deckt das Band lückenlos und überlappungsfrei ab
        zw = sorted((c.f_low_mhz, c.f_high_mhz) for c in chans if c.lane == 0)
        assert zw[0][0] == lo and zw[-1][1] == hi
        assert all(a[1] == b[0] for a, b in zip(zw, zw[1:])), plan_id
        # innerhalb einer Spur keine Überlappungen
        for lane in {c.lane for c in chans}:
            seg = sorted((c.f_low_mhz, c.f_high_mhz) for c in chans if c.lane == lane)
            assert all(a[1] <= b[0] for a, b in zip(seg, seg[1:])), (plan_id, lane)
    by13 = {c.label: c for c in get_plan("afu13").channels}
    assert by13["SSB"].f_low_mhz <= 2320.2 <= by13["SSB"].f_high_mhz
    afu6 = get_plan("afu6").channels
    assert any(c.f_low_mhz <= 5760.2 <= c.f_high_mhz and c.highlight for c in afu6)
    assert len([c for c in afu6 if c.label.startswith("BB ")]) == 17


def test_esp32_abstimmschritte_amateurfunk():
    from stoersucher.sources.esp32_sdr import TuningPlan, usable_width_mhz
    u = usable_width_mhz(80, 48)        # Standard: 80 MS/s, Bandbreite automatisch 48 MHz
    assert TuningPlan(2320, 2450, 80_000_000, u).steps == 4
    assert TuningPlan(5650, 5850, 80_000_000, u).steps == 6
