"""Tests für Schwellwert-Detektor, Monitor und Plugin-Schnittstelle."""

import numpy as np
import pytest

from stoersucher import config as config_mod
from stoersucher.detectors import (Classifier, DetectorContext, Guess, ThresholdDetector, register_classifier)
from stoersucher.detectors.threshold import segments
from stoersucher.model import FrequencyAxis, Sweep, SweepSettings
from stoersucher.monitor import Monitor, exclusion_mask
from stoersucher.sources.simulator import SimulatorParams, SweepGenerator

AXIS = FrequencyAxis(2400e6, 1e6, 100)
PARAMS = dict(config_mod.DEFAULTS["monitor"])


def ctx(params=PARAMS, excluded=None):
    return DetectorContext(AXIS, np.full(AXIS.num_bins, -75, np.float32),
                           excluded if excluded is not None else np.zeros(AXIS.num_bins, bool), params)


def run_detector(det, pattern, seconds, sps=20, t0=0.0, c=None):
    """``pattern(t) -> levels``; gibt alle Updates zurück."""
    c = c or ctx()
    ups = []
    for i in range(int(seconds * sps)):
        t = t0 + i / sps
        ups += det.on_sweep(Sweep(t, AXIS, pattern(t)), c)
    return ups


def quiet(t):
    return np.full(AXIS.num_bins, -75, np.float32)


def burst(lo, hi, level=-50, on=lambda t: True):
    def f(t):
        lv = quiet(t)
        if on(t):
            lv[lo:hi] = level
        return lv
    return f


def test_segments_mit_luecken():
    m = np.zeros(20, bool)
    m[[2, 3, 4, 7, 8, 15]] = True
    assert segments(m, 0) == [(2, 4), (7, 8), (15, 15)]
    assert segments(m, 2) == [(2, 8), (15, 15)]
    assert segments(np.zeros(5, bool), 1) == []


def test_ruhe_ergibt_keine_ereignisse():
    assert run_detector(ThresholdDetector(PARAMS), quiet, 30) == []


def test_ereignis_mit_dauer_frequenz_und_pegel():
    det = ThresholdDetector(PARAMS)
    ups = run_detector(det, burst(40, 50, on=lambda t: 5 <= t < 15), 25)
    kinds = [u.kind for u in ups if u.kind != "updated"]
    assert kinds == ["started", "ended"]
    ev = ups[-1].event
    assert ev.f_low_hz == pytest.approx(2440e6) and ev.f_high_hz == pytest.approx(2450e6)
    assert ev.f_center_hz == pytest.approx(2445e6) and ev.bandwidth_hz == pytest.approx(10e6)
    assert 9 <= ev.duration_s <= 12.5
    assert ev.peak_db == pytest.approx(-50)
    assert ev.peak_excess_db == pytest.approx(25)
    assert ev.mean_excess_db > 10
    assert ev.duty_cycle > 0.85  # Glättung verlängert das Ende um ca. 1 s
    assert ev.snapshot_levels is not None and ev.snapshot_levels[45] == pytest.approx(-50)
    assert ev.snapshot_baseline is not None


def test_zu_kurz_ergibt_kein_ereignis():
    det = ThresholdDetector(PARAMS)
    ups = run_detector(det, burst(40, 50, on=lambda t: 5 <= t < 6), 15)
    assert not any(u.kind == "started" for u in ups)


def test_unter_schwelle_ergibt_kein_ereignis():
    det = ThresholdDetector(PARAMS)
    ups = run_detector(det, burst(40, 50, level=-67), 20)  # nur 8 dB über Grundlinie
    assert ups == []


def test_lueckentoleranz_haelt_ereignis_zusammen():
    # 4 s an, 1,5 s aus (Glättung 2 s, Lücke < 3 s) -> ein Ereignis
    det = ThresholdDetector(PARAMS)
    ups = run_detector(det, burst(40, 50, on=lambda t: t % 5.5 < 4), 30)
    assert sum(u.kind == "started" for u in ups) == 1


def test_lange_pause_trennt_ereignisse():
    det = ThresholdDetector(PARAMS)
    ups = run_detector(det, burst(40, 50, on=lambda t: (t % 20) < 6), 40)
    assert sum(u.kind == "started" for u in ups) == 2
    assert sum(u.kind == "ended" for u in ups) == 2


def test_tastverhaeltnis():
    det = ThresholdDetector(PARAMS)
    # jeder zweite Sweep: 50 % Tastverhältnis, Pegel so hoch, dass auch der Mittelwert reicht
    ups = run_detector(det, burst(40, 50, level=-30, on=lambda t: int(t * 20) % 2 == 0), 10)
    ev = [u.event for u in ups if u.kind == "started"][0]
    assert ev.duty_cycle == pytest.approx(0.5, abs=0.1)


def test_wandernder_stoerer_bleibt_ein_ereignis():
    det = ThresholdDetector(PARAMS)

    def wandering(t):
        lv = quiet(t)
        c = int(50 + 8 * np.sin(t))
        lv[c - 5:c + 5] = -45
        return lv
    ups = run_detector(det, wandering, 30)
    assert sum(u.kind == "started" for u in ups) - sum(u.kind == "merged" for u in ups) == 1


def test_benachbarte_bins_werden_zusammengefasst():
    det = ThresholdDetector(PARAMS)

    def gappy(t):
        lv = quiet(t)
        lv[40:45] = -50
        lv[46:50] = -50  # 1 Bin Lücke < merge_gap_bins = 2
        return lv
    ups = run_detector(det, gappy, 10)
    started = [u.event for u in ups if u.kind == "started"]
    assert len(started) == 1
    assert started[0].bandwidth_hz == pytest.approx(10e6)


def test_ausschlussbereich():
    det = ThresholdDetector(PARAMS)
    excl = np.zeros(AXIS.num_bins, bool)
    excl[38:52] = True
    ups = run_detector(det, burst(40, 50), 20, c=ctx(excluded=excl))
    assert ups == []


def test_exclusion_mask():
    m = exclusion_mask(AXIS, [{"f_low_mhz": 2410, "f_high_mhz": 2412, "label": "x"}])
    assert list(np.flatnonzero(m)) == [10, 11]  # Bin-Mitten 2410,5 und 2411,5


def test_reset_beendet_laufende_ereignisse():
    det = ThresholdDetector(PARAMS)
    ups = run_detector(det, burst(40, 50), 10)
    assert any(u.kind == "started" for u in ups)
    ended = det.reset()
    assert [u.kind for u in ended] == ["ended"]
    assert ended[0].event.end is not None


# --- Monitor --------------------------------------------------------------------------


def make_monitor(tmp_path, **mon):
    cfg = config_mod.load(None)
    cfg.update({"monitor": {"learning_minutes": 0.5, **mon}, "storage": {"data_dir": str(tmp_path)}})
    log = {"events": [], "notices": [], "baselines": 0}
    m = Monitor(cfg, (16, 20, False),
                on_event=lambda k, e: log["events"].append((k, e)),
                on_baseline=lambda lv: log.__setitem__("baselines", log["baselines"] + 1),
                on_notice=lambda text, level: log["notices"].append(text))
    return m, log


def feed(m, pattern, seconds, t0=0.0, sps=20):
    for i in range(int(seconds * sps)):
        t = t0 + i / sps
        m.on_sweep(Sweep(t, AXIS, pattern(t)))
    return t0 + seconds


def test_monitor_lernphase_dann_ereignis(tmp_path):
    m, log = make_monitor(tmp_path)
    t = feed(m, quiet, 20)
    assert m.status()["learning"] is True
    assert m.status()["learning_progress"] == pytest.approx(20 / 30, abs=0.05)
    t = feed(m, quiet, 15, t)
    st = m.status()
    assert st["learning"] is False and st["active"] is True
    assert any("Lernphase abgeschlossen" in n for n in log["notices"])
    assert list(tmp_path.glob("baseline_*.npz"))  # nach Lernphase gesichert (je Raster eine Datei)
    t = feed(m, burst(60, 70), 5, t)
    assert st["events_total"] == 0 and m.status()["active_events"] == 1
    t = feed(m, quiet, 6, t)
    assert [k for k, _ in log["events"] if k != "updated"] == ["started", "ended"]
    assert m.list_events()[0].f_center_hz == pytest.approx(2465e6)
    assert m.get_event(m.list_events()[0].id) is not None


def test_monitor_waehrend_lernphase_keine_ereignisse(tmp_path):
    m, log = make_monitor(tmp_path)
    feed(m, burst(60, 70), 20)
    assert log["events"] == []


def test_monitor_grundlinie_nach_neustart(tmp_path):
    m, log = make_monitor(tmp_path)
    t = feed(m, quiet, 35)
    m.stop()
    m2, log2 = make_monitor(tmp_path)
    feed(m2, quiet, 1, t)
    assert m2.status()["learning"] is False and m2.status()["baseline_loaded"] is True
    assert any("Gespeicherte Grundlinie" in n for n in log2["notices"])
    # andere Verstärkung -> neu lernen
    m3, log3 = make_monitor(tmp_path)
    m3.gain_key = (24, 20, False)
    feed(m3, quiet, 1, t)
    assert m3.status()["learning"] is True


def test_monitor_verstaerkung_aendern_lernt_neu(tmp_path):
    m, log = make_monitor(tmp_path)
    t = feed(m, quiet, 35)
    t = feed(m, burst(60, 70), 5, t)
    assert m.status()["active_events"] == 1
    assert m.set_gain((24, 20, False)) is True
    assert m.status()["learning"] is True
    assert m.status()["active_events"] == 0
    assert any(k == "ended" for k, _ in log["events"])
    assert m.set_gain((24, 20, False)) is False


def test_monitor_ausschalten(tmp_path):
    m, log = make_monitor(tmp_path)
    feed(m, quiet, 35)
    old = dict(m.params)
    m.cfg.update({"monitor": {"enabled": False}})
    m.apply_config(old)
    assert m.status()["enabled"] is False and m.status()["learning"] is None
    n = len(log["events"])
    feed(m, burst(60, 70), 10, 40)
    assert len(log["events"]) == n


def test_monitor_ausschlussbereich_aendern(tmp_path):
    m, log = make_monitor(tmp_path)
    t = feed(m, quiet, 35)
    old = dict(m.params)
    m.cfg.update({"monitor": {"exclusions": [{"f_low_mhz": 2455, "f_high_mhz": 2475, "label": "WLAN"}]}})
    m.apply_config(old)
    feed(m, burst(60, 70), 10, t)
    assert log["events"] == []


def test_klassifizierer_ergaenzt_vermutung(tmp_path):
    @register_classifier("test_breit")
    class Breit(Classifier):
        def classify(self, event, c):
            return Guess("Breitband", 0.7, "Test") if event.bandwidth_hz >= 5e6 else None

    m, log = make_monitor(tmp_path, classifiers=["test_breit"])
    t = feed(m, quiet, 35)
    t = feed(m, burst(60, 70), 5, t)
    feed(m, quiet, 6, t)
    ev = [e for k, e in log["events"] if k == "ended"][0]
    assert ev.guesses[0].signal_type == "Breitband"
    assert ev.guesses[0].classifier == "test_breit"
    assert ev.to_dict()["guesses"][0]["confidence"] == 0.7


def test_unbekannter_detektor_in_konfiguration():
    cfg = config_mod.load(None)
    with pytest.raises(config_mod.ConfigError):
        cfg.update({"monitor": {"detectors": ["gibtsnicht"]}})
    with pytest.raises(config_mod.ConfigError):
        cfg.update({"monitor": {"exclusions": [{"f_low_mhz": 2450, "f_high_mhz": 2440}]}})
    with pytest.raises(config_mod.ConfigError):
        cfg.update({"monitor": {"hysteresis_db": 12}})


# --- Szenario mit Simulator ----------------------------------------------------------


def run_scenario(tmp_path, interferer, minutes=4, **mon):
    cfg = config_mod.load(None)
    cfg.update({"monitor": {"learning_minutes": 1, **mon}, "storage": {"data_dir": str(tmp_path)}})
    s = SweepSettings()
    axis = s.expected_axis()
    gen = SweepGenerator(axis, SimulatorParams(seed=1, interferer=interferer, interferer_on_s=20,
                                               interferer_off_s=40), s)
    ended = []
    m = Monitor(cfg, s.gain_key, on_event=lambda k, e: ended.append(e) if k == "ended" else None)
    t0 = 1_000_030.0  # Störer an bei (t % 60) < 20
    sps = 20
    for i in range(int(minutes * 60 * sps)):
        t = t0 + i / sps
        m.on_sweep(Sweep(t, axis, gen.generate(t), i))
    m.stop()
    return ended


def test_szenario_mikrowelle_je_phase_ein_ereignis(tmp_path):
    evs = run_scenario(tmp_path, "microwave")
    mw = [e for e in evs if e.f_low_hz < 2440e6 and e.f_high_hz > 2465e6]
    # Phasen nach der Lernphase: 50–70 s (ab 60 s sichtbar), 110–130, 170–190, 230–240 s
    assert len(mw) == 4
    for e in mw[1:3]:
        assert 18 <= e.duration_s <= 40  # WLAN im Bereich kann per Hysterese verlängern
        assert e.duty_cycle > 0.5


def test_szenario_ohne_stoerer_mit_ausschluss_ruhig(tmp_path):
    evs = run_scenario(tmp_path, "", exclusions=[{"f_low_mhz": 2402, "f_high_mhz": 2422, "label": "WLAN 1"}])
    assert len(evs) <= 3  # vereinzelte WLAN-Spitzen (Kanäle 6/11) sind realistisch


def test_langsame_sweeps_spitze_und_tastverhaeltnis():
    """ESP32 auf 5 GHz: ca. 1,8 s je Sweep. Ein Schub über zwei Sweeps steckt nur in den
    Sweeps, die die Spur auslösen – sie müssen in Spitze und Tastverhältnis eingehen
    (bis 1.5.0: Spitze +0,6 dB, Tastverhältnis 0 %)."""
    det = ThresholdDetector(PARAMS)
    ups = run_detector(det, burst(40, 50, level=-40, on=lambda t: 17.9 <= t < 21.0), 60, sps=1 / 1.8)
    events = {u.event.id: u.event for u in ups}
    assert len(events) == 1
    ev = next(iter(events.values()))
    assert ev.peak_excess_db == pytest.approx(35)
    assert ev.peak_excess_db >= ev.mean_excess_db
    assert ev.duty_cycle > 0


def test_glaettung_in_sekunden():
    """Die Glättung umfasst smoothing_s Sekunden, auch wenn jeder Takt nur einen Sweep hat."""
    det = ThresholdDetector(PARAMS)
    # ein einzelner Sweep mit +35 dB: über 2 s gemittelt (1–2 Sweeps) bleibt er über der
    # Schwelle; über 4 Takte (≈ 7 s, Verhalten bis 1.5.0) fiele er darunter
    run_detector(det, burst(40, 50, level=-40, on=lambda t: 18 <= t < 19.8), 30, sps=1 / 1.8)
    assert len(det._recent) <= 2
