from datetime import datetime

import numpy as np
import pytest

from stoersucher.sources.hackrf_sweep import LineParser, parse_line

LINE = ("2026-10-18, 15:22:06.982002, 2400000000, 2405000000, 238095.24, 84, "
        + ", ".join(f"-{70 + i % 5}.{i:02d}" for i in range(21)))


def test_gueltige_zeile():
    sl = parse_line(LINE)
    assert sl is not None
    assert sl.hz_low == 2_400_000_000
    assert sl.hz_high == 2_405_000_000
    assert sl.num_samples == 84
    assert len(sl.levels_db) == 21
    assert sl.levels_db.dtype == np.float32
    assert sl.levels_db[0] == pytest.approx(-70.0)


def test_exakte_bin_breite():
    # Ausgabe ist gerundet (238095.24), intern exakt 5 MHz / 21
    sl = parse_line(LINE)
    assert sl.bin_width_hz == pytest.approx(5e6 / 21, abs=1e-9)


def test_zeitstempel_lokal_nach_utc():
    sl = parse_line(LINE)
    expected = datetime(2026, 10, 18, 15, 22, 6, 982002).astimezone().timestamp()
    assert sl.timestamp == pytest.approx(expected)


@pytest.mark.parametrize("bad", [
    "",
    "Sweeping from 2400 MHz to 2500 MHz",
    "2026-10-18, 15:22:06.98, abc, 2405000000, 238095.24, 84, -70",
    "2026-10-18, 15:22:06.98, 2400000000, 2405000000, 238095.24, 84, -70, -71",  # zu wenige Werte
    "2026-10-18, 15:22:06.98, 2405000000, 2400000000, 238095.24, 84, " + ", ".join(["-70"] * 21),  # high < low
    "2026-10-18, 15:22:06.98, 2400000000, 2405000000, 238095.24, 84, " + ", ".join(["nan"] * 21),
    "kaputt, 15:22:06.98, 2400000000, 2405000000, 238095.24, 84, " + ", ".join(["-70"] * 21),
])
def test_defekte_zeilen(bad):
    p = LineParser()
    assert p.parse(bad) is None
    assert p.bad_lines == (1 if bad.strip() else 0)


def test_aufzeichnung_komplett_parsebar(recording_lines):
    p = LineParser()
    parsed = [p.parse(ln) for ln in recording_lines]
    assert all(x is not None for x in parsed)
    assert p.bad_lines == 0
