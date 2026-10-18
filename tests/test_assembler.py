import random

import numpy as np
import pytest

from stoersucher.sources.hackrf_sweep import LineParser, SweepAssembler, SweepLine

F_MIN, F_MAX = 2400e6, 2500e6
BW = 5e6 / 21


def make_line(hz_low: int, value: float = -70.0, ts: float = 0.0, n: int = 21) -> SweepLine:
    levels = np.full(n, value, dtype=np.float32) + np.arange(n, dtype=np.float32) * 0.01
    return SweepLine(ts, hz_low, hz_low + int(n * BW), BW, 84, levels)


def hackrf_order(f_min=2400, f_max=2500):
    """Reihenfolge wie bei hackrf_sweep: je 20 MHz erst Viertel 1 und 3, dann 2 und 4… (vereinfacht)."""
    out = []
    for step in range(f_min, f_max, 20):
        out += [step, step + 10, step + 5, step + 15]
    return [int(f * 1e6) for f in out]


def test_aufzeichnung_ergibt_30_vollstaendige_sweeps(recording_lines):
    p = LineParser()
    asm = SweepAssembler(F_MIN, F_MAX)
    sweeps = list(asm.feed(p.parse(ln) for ln in recording_lines))
    assert len(sweeps) == 30
    assert asm.dropped == 0
    for s in sweeps:
        assert s.axis.num_bins == 420
        assert s.axis.bin_width_hz == pytest.approx(BW)
        assert not np.isnan(s.levels_db).any()
    assert [s.seq for s in sweeps] == list(range(1, 31))


def test_einsortieren_nach_frequenz():
    asm = SweepAssembler(F_MIN, F_MAX)
    # Startabschnitt bei f_min zuerst, übrige Abschnitte in beliebiger Reihenfolge
    first, *rest = hackrf_order()
    random.Random(1).shuffle(rest)
    order = [first] + rest
    sweep = None
    for hz in order:
        # Pegel kodiert die Frequenz, damit die Reihenfolge prüfbar ist
        sweep = asm.add(make_line(hz, value=-(hz - 2400e6) / 1e6)) or sweep
    assert sweep is not None
    starts = sweep.levels_db[::21]
    assert np.all(np.diff(starts) < 0)  # streng monoton fallend = korrekt sortiert
    assert sweep.levels_db[0] == pytest.approx(0.0)
    assert sweep.levels_db[21] == pytest.approx(-5.0)


def test_sweep_wird_sofort_bei_vollstaendigkeit_ausgegeben():
    asm = SweepAssembler(F_MIN, F_MAX)
    order = hackrf_order()
    results = [asm.add(make_line(hz)) for hz in order]
    assert all(r is None for r in results[:-1])
    assert results[-1] is not None


def test_einstieg_mitten_im_durchlauf_wird_verworfen():
    asm = SweepAssembler(F_MIN, F_MAX)
    order = hackrf_order()
    lines = order[8:] + order + order  # Start mitten im Durchlauf
    sweeps = [s for hz in lines if (s := asm.add(make_line(hz))) is not None]
    assert len(sweeps) == 2
    assert asm.dropped == 1


def test_verlorene_zeile_verwirft_sweep():
    asm = SweepAssembler(F_MIN, F_MAX)
    order = hackrf_order()
    damaged = [hz for hz in order if hz != int(2445e6)]
    sweeps = [s for hz in damaged + order if (s := asm.add(make_line(hz))) is not None]
    assert len(sweeps) == 1
    assert asm.dropped == 1


def test_kein_zusammengeflickter_sweep():
    # Teil eines alten Durchlaufs + Anfang des neuen darf keinen Sweep ergeben
    asm = SweepAssembler(F_MIN, F_MAX)
    order = hackrf_order()
    for hz in order[8:]:
        asm.add(make_line(hz, value=-50))
    results = [asm.add(make_line(hz, value=-80)) for hz in order]
    sweeps = [r for r in results if r is not None]
    assert len(sweeps) == 1
    assert np.all(sweeps[0].levels_db < -79)


def test_teilabdeckung_mit_min_coverage():
    asm = SweepAssembler(F_MIN, F_MAX, min_coverage=0.9)
    order = hackrf_order()
    damaged = [hz for hz in order if hz != int(2445e6)]
    sweeps = [s for hz in damaged + order[:1] if (s := asm.add(make_line(hz))) is not None]
    assert len(sweeps) == 1
    assert not np.isnan(sweeps[0].levels_db).any()


def test_bereich_wird_abgeschnitten():
    # hackrf_sweep liefert bei 2400:2490 trotzdem bis 2500 MHz
    asm = SweepAssembler(2400e6, 2490e6)
    sweeps = [s for hz in hackrf_order() * 2 if (s := asm.add(make_line(hz))) is not None]
    assert len(sweeps) == 2
    assert sweeps[0].axis.num_bins == 378
    assert sweeps[0].axis.stop_hz <= 2490e6 + 1


def test_zeilen_ausserhalb_werden_ignoriert():
    asm = SweepAssembler(F_MIN, F_MAX)
    assert asm.add(make_line(int(2600e6))) is None
    assert asm.dropped == 0


def test_bin_breiten_wechsel_setzt_raster_neu():
    asm = SweepAssembler(F_MIN, F_MAX)
    for hz in hackrf_order()[:5]:
        asm.add(make_line(hz))
    bw2 = 5e6 / 5
    line = SweepLine(0, int(2400e6), int(2405e6), bw2, 20, np.zeros(5, dtype=np.float32))
    asm.add(line)
    assert asm.axis.num_bins == 100
