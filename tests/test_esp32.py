"""Quelle „esp32“ (ESP32-C5 mit ESP-SDR-Firmware) – gegen ein nachgebildetes Gerät."""

from __future__ import annotations

import asyncio
import json
import time
import zlib

import numpy as np
import pytest

from stoersucher import config as config_mod
from stoersucher.model import SourceState, SweepSettings
from stoersucher.sources import create_source, source_types
from stoersucher.sources.base import SourceError
from stoersucher.sources.esp32_sdr import (
    ALLOWED_COMMANDS, LO_SHIFT_MHZ, USABLE_FRACTION, Esp32Client, Esp32SdrSource, SpecDecoder, TuningPlan,
    check_command, codes_to_db,
)

NOISE_CODE = 60
TONE_CODE = 160


def make_frame(n: int, codes: np.ndarray, seq: int = 0) -> bytes:
    head = bytearray(b"SPC1")
    head += seq.to_bytes(4, "little") + (0).to_bytes(8, "little") + n.to_bytes(4, "little")
    head += (4).to_bytes(2, "little") + bytes([0, 40]) + (0).to_bytes(2, "little")
    head += bytes([int(np.log2(n)), 2])
    body = bytes(head) + codes.astype(np.uint8).tobytes()
    return body + zlib.crc32(body).to_bytes(4, "little")


class FakeEsp32:
    """Nachbildung der Firmware: antwortet auf Befehle, liefert Spektren mit einem Träger."""

    def __init__(self, tone_mhz: float = 2437.3, corrupt_every: int = 0, fail_after_specs: int = 0,
                 rates=(80_000_000, 40_000_000, 20_000_000)):
        self.tone_mhz = tone_mhz
        self.corrupt_every = corrupt_every
        self.fail_after_specs = fail_after_specs
        self.rates = list(rates)
        # Nullbytes (USB-Seriell-Wandler beim Öffnen) und Bootmeldungen vor SYNC
        self.out = bytearray(b"\x00" * 300 + b"ESP-ROM:esp32c5 boot\r\nrst:0x1\r\n")
        self.data = asyncio.Event()
        self.data.set()
        self.commands: list[str] = []
        self.freq = 0
        self.specs = 0
        self.frames = 0
        self.closed = False

    # Link-Schnittstelle
    async def write(self, data: bytes) -> None:
        for line in data.decode().split("\n")[:-1]:
            self.commands.append(line)
            self._answer(line)
        self.data.set()

    async def read_some(self, timeout: float) -> bytes:
        if self.fail_after_specs and self.specs > self.fail_after_specs:
            raise SourceError("Verbindung zum ESP32 verloren: Gerät abgezogen")
        if not self.out:
            self.data.clear()
            try:
                async with asyncio.timeout(timeout):
                    await self.data.wait()
            except TimeoutError:
                return b""
        chunk = bytes(self.out[:700])   # in Stücken, damit Rahmen geteilt ankommen
        del self.out[:700]
        return chunk

    def close(self) -> None:
        self.closed = True

    def _reply(self, text: str) -> None:
        self.out += (text + "\n").encode()

    def _answer(self, line: str) -> None:
        word, _, arg = line.partition(" ")
        if word == "SYNC":
            self._reply(line if arg.isdigit() else "ERR command")   # wie die Firmware: nur Zahlen
        elif word == "INFO":
            self._reply("C5SDR 6 burst 16380")
        elif word == "CAPS":
            self._reply("CAPS SPEC SPECN SPECCAPS RXLIMITS GAIN HWAGC TUNEEXT VERSION ALPF")
        elif word == "VERSION?":
            self._reply('VERSION {"profile":"esp32c5","revision":"b1e65189a9","build_timestamp":'
                        '"2026-10-17T12:00:00Z","build_date":"2026-10-17"}')
        elif word == "RANGE?":
            self._reply("RANGE 100 6000 1")
        elif word == "LIMITS?":
            self._reply("LIMITS " + json.dumps({"gain": [0, 80, 1], "bandwidth": [11, 48, 1, 0],
                                                "rates": self.rates, "bits": [8, 10]}))
        elif word == "SPECINFO?":
            profiles = [[r, [80_000_000, 40_000_000, 20_000_000].index(r), n, 1, 1, 0]
                        for r in self.rates for n in (256, 512, 1024, 2048)]
            self._reply("SPECINFO " + json.dumps({"continuous": False, "transports": ["USB", "UART"],
                                                  "profiles": profiles}))
        elif word == "FREQ":
            self.freq = int(arg)
            self._reply("OK")
        elif word in ("GAIN", "BANDWIDTH", "RELEASE"):
            self._reply("OK")
        elif word == "SPEC":
            self._spec(arg.split(" "))
        elif word == "":
            pass  # Stopp-Byte: Lauf ist schon zu Ende
        else:
            self._reply("ERR command")

    def _spec(self, args: list[str]) -> None:
        self.specs += 1
        rate = [80_000_000, 40_000_000, 20_000_000][int(args[4])]
        n = int(args[5])
        self._reply(f"SPEC {n} {rate} 4096 {self.freq}")
        codes_freq = np.full(n, NOISE_CODE)          # aufsteigend nach Frequenz
        j = n // 2 + round((self.tone_mhz - self.freq) * 1e6 / (rate / n))
        if 0 <= j < n:
            codes_freq[j] = TONE_CODE
        natural = np.empty(n, int)
        natural[(n // 2 - np.arange(n)) % n] = codes_freq   # wie die Firmware: natürliche Reihenfolge
        for k in range(3):
            frame = bytearray(make_frame(n, natural, self.frames))
            self.frames += 1
            if self.corrupt_every and self.frames % self.corrupt_every == 0:
                frame[40] ^= 0xFF                    # CRC passt nicht mehr
            self.out += b"\x00\x13" + frame if k == 1 else frame   # Störbytes zwischen Rahmen
        self._reply("SPECEND 0 0 3 4096 1000 0 0 3 0 0 12 0")


def make_source(fake: FakeEsp32, **kw) -> Esp32SdrSource:
    settings = kw.pop("settings", SweepSettings(2400, 2500, 250_000))
    return Esp32SdrSource(settings, port="/dev/fake", link_factory=lambda port: fake, **kw)


async def first_sweeps(src, count=1, timeout=5.0):
    out = []

    async def run():
        async for s in src.stream():
            out.append(s)
            if len(out) >= count:
                await src.stop()

    await asyncio.wait_for(run(), timeout)
    return out


# --- Nur Empfang ------------------------------------------------------------------


def test_nur_empfangsbefehle_erlaubt():
    for bad in ("GPIO 4 1", "BAUD 1000000", "CAP16 4096 0", "DUAL 1", "DC 0", "IQS 1", "FREQ 2400\nGPIO 1 1"):
        with pytest.raises(ValueError):
            check_command(bad)
    for ok in ("FREQ 2437", "GAIN MANUAL 40", "SPEC 20 1 1 0 1 512", "", "RELEASE", "SYNC ab12"):
        check_command(ok)
    assert not ALLOWED_COMMANDS & {"GPIO", "BAUD", "CAP16", "CAP20", "DUAL", "DC", "IQS"}


async def test_quelle_sendet_nur_erlaubte_befehle():
    fake = FakeEsp32()
    await first_sweeps(make_source(fake), 2)
    words = {c.split(" ", 1)[0] for c in fake.commands}
    assert words <= ALLOWED_COMMANDS
    assert "GAIN MANUAL 40" in fake.commands      # feste Verstärkung, Mitte von 0–80
    assert fake.commands[-1] == "RELEASE" and fake.closed


# --- Datenstrom ---------------------------------------------------------------------


async def test_traeger_an_richtiger_frequenz(caplog):
    caplog.set_level("INFO")     # Protokolleinträge der Quelle müssen sich bilden lassen
    fake = FakeEsp32(tone_mhz=2437.3)
    src = make_source(fake)
    sweep = (await first_sweeps(src))[0]
    a = sweep.axis
    assert a.start_hz == 2400e6 and a.stop_hz == 2500e6 and a.bin_width_hz == 250_000
    peak = a.centers_hz[int(np.argmax(sweep.levels_db))] / 1e6
    assert abs(peak - 2437.3) < 0.25
    assert sweep.levels_db.max() - np.median(sweep.levels_db) > 40
    assert src.status.device["name"] == "ESP32-C5"
    assert src.status.device["gain_index"] == 40
    assert "ESP32 verbunden" in caplog.text


async def test_5ghz_band_und_versatz():
    fake = FakeEsp32(tone_mhz=5745.0)
    src = make_source(fake, settings=SweepSettings(5150, 5925, 1_000_000))
    sweeps = await first_sweeps(src, 3)
    for sw in sweeps:   # Träger in jedem Durchlauf trotz wechselnder Abstimmfrequenzen
        assert abs(sw.axis.centers_hz[int(np.argmax(sw.levels_db))] / 1e6 - 5745.0) <= 1.0
    tunes = [int(c.split()[1]) for c in fake.commands if c.startswith("FREQ")]
    plan = TuningPlan(5150, 5925, 80_000_000, src.status.device["usable_mhz"])
    assert tunes[:plan.steps] == plan.centers(0)
    assert tunes[plan.steps:2 * plan.steps] == plan.centers(LO_SHIFT_MHZ)


async def test_crc_fehler_werden_uebersprungen():
    fake = FakeEsp32(corrupt_every=2)
    src = make_source(fake)
    sweep = (await first_sweeps(src))[0]
    assert src.status.bad_lines > 0
    assert sweep.levels_db.max() - np.median(sweep.levels_db) > 40


async def test_spitzenwert_detektor():
    fake = FakeEsp32()
    sweep = (await first_sweeps(make_source(fake, detector="max")))[0]
    assert any(c.startswith("SPEC ") and c.split()[4] == "1" for c in fake.commands)
    assert np.isfinite(sweep.levels_db).all()


def test_abstimmplan_deckt_bereich_ab():
    for f_min, f_max in ((2400, 2500), (5150, 5925), (2400, 2483)):
        for rate in (20_000_000, 40_000_000, 80_000_000):
            plan = TuningPlan(f_min, f_max, rate)
            half = rate / 1e6 * USABLE_FRACTION / 2
            f = np.arange(f_min, f_max, 0.05)
            for shift in (0, LO_SHIFT_MHZ, -LO_SHIFT_MHZ):
                c = np.array(plan.centers(shift))
                covered = (np.abs(f[:, None] - c[None, :]) <= half).any(axis=1)
                assert covered.all(), (f_min, f_max, rate, shift)


def test_umrechnung_reihenfolge():
    n = 8
    codes = np.arange(n, dtype=np.uint8) * 2
    from stoersucher.sources.esp32_sdr import SpecFrame
    db = codes_to_db(SpecFrame(0, 1, 0, 2, codes))
    # Index n/2 = Abstimmfrequenz = natürlicher Index 0; darüber absteigende natürliche Indizes
    assert db[n // 2] == pytest.approx(0 - 84.3)
    assert db[n // 2 + 1] == pytest.approx(7 - 84.3)
    assert db[0] == pytest.approx(4 - 84.3)


def test_decoder_synchronisiert_neu():
    n = 256
    frame = make_frame(n, np.full(n, 50))
    dec = SpecDecoder(n)
    items = dec.feed(b"xx" + frame[:100]) + dec.feed(frame[100:] + b"SPECEND 0 0 1 1 1 0 0 1 0 0 1 0\n")
    assert len(items) == 2 and items[1].startswith("SPECEND")
    bad = bytearray(frame)
    bad[50] ^= 1
    d2 = SpecDecoder(n)
    assert d2.feed(bytes(bad) + frame) and d2.crc_errors >= 1


# --- Fehler und Beenden ------------------------------------------------------------------


async def test_nicht_unterstuetzte_abtastrate():
    fake = FakeEsp32(rates=(80_000_000, 40_000_000))
    src = make_source(fake, rate_mhz=20)
    states = []
    src.add_status_listener(lambda st: states.append((st.state, st.message)))
    task = asyncio.create_task(first_sweeps(src))
    await asyncio.sleep(0.5)
    assert (SourceState.ERROR, "Abtastrate 20 MS/s nicht unterstützt (möglich: 80, 40)") in states
    await src.stop()
    await asyncio.wait_for(task, 2)


async def test_geraet_abgezogen_meldet_fehler():
    fake = FakeEsp32(fail_after_specs=3)
    src = make_source(fake)
    states = []
    src.add_status_listener(lambda st: states.append(st.state))
    task = asyncio.create_task(first_sweeps(src, 99))
    for _ in range(40):
        if SourceState.ERROR in states:
            break
        await asyncio.sleep(0.05)
    assert SourceState.ERROR in states
    assert "abgezogen" in src.status.message
    await src.stop()
    await asyncio.wait_for(task, 3)


async def test_beenden_schnell():
    fake = FakeEsp32(tone_mhz=5745)
    src = make_source(fake, settings=SweepSettings(5150, 5925, 1_000_000))
    seen = asyncio.Event()

    async def run():
        async for _ in src.stream():
            seen.set()

    task = asyncio.create_task(run())
    await asyncio.wait_for(seen.wait(), 5)
    t = time.monotonic()
    await src.stop()
    await asyncio.wait_for(task, 3)
    assert time.monotonic() - t < 2
    assert fake.commands[-1] == "RELEASE"


async def test_sync_verwirft_vorlauf():
    fake = FakeEsp32()
    fake.out += b"SYNC 12345\nmuell\n\x00\x00"
    client = Esp32Client(fake)
    await client.synchronize()
    info = await client.negotiate()
    assert info.family == "C5" and info.gain_range == (0, 80, 1)
    assert info.version.startswith("b1e65189a9")


# --- Konfiguration, Grundlinie ------------------------------------------------------------


def test_konfiguration_esp32(tmp_path):
    assert "esp32" in source_types()
    cfg = config_mod.load(None)
    assert cfg["esp32"]["sample_rate_mhz"] == 80 and cfg["esp32"]["gain_index"] == -1
    cfg.update({"source": {"type": "esp32"}, "esp32": {"port": "/dev/x", "fft_bins": 1024}})
    src = create_source(cfg)
    assert isinstance(src, Esp32SdrSource) and src.fft_bins == 1024 and src.port == "/dev/x"
    for bad in ({"sample_rate_mhz": 30}, {"fft_bins": 300}, {"detector": "rms"}, {"gain_index": -2}):
        with pytest.raises(config_mod.ConfigError):
            cfg.update({"esp32": bad})


def test_migration_auf_version_4(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('config_version = 3\n[source]\ntype = "hackrf"\n', encoding="utf-8")
    cfg = config_mod.load(p)
    assert cfg["esp32"]["port"] == ""
    assert "config_version = 4" in p.read_text(encoding="utf-8")
    assert "[esp32]" in p.read_text(encoding="utf-8")


def test_grundlinie_getrennt_je_geraet(tmp_path):
    from stoersucher.engine import gain_key
    from stoersucher.model import FrequencyAxis
    from stoersucher.monitor import Monitor
    cfg = config_mod.load(None)
    cfg.update({"storage": {"data_dir": str(tmp_path)}})
    assert gain_key(cfg) == (16, 20, False)
    mon = Monitor(cfg, gain_key(cfg))
    mon._new_axis(FrequencyAxis.for_range(2400e6, 2500e6, 250_000))
    assert mon.baseline_path.name == "baseline_2400-2500_250000.npz"
    cfg.update({"source": {"type": "esp32"}, "esp32": {"gain_index": 33}})
    assert gain_key(cfg) == (-1, 33, 80)      # Stufe und Abtastrate
    mon._new_axis(FrequencyAxis.for_range(2400e6, 2500e6, 250_001))
    assert mon.baseline_path.name.startswith("baseline_esp32_2400-2500")


def test_ereignis_zeigt_tatsaechliche_stufe(tmp_path):
    from stoersucher.engine import Engine
    from stoersucher.model import SourceStatus
    cfg = config_mod.load(None)
    cfg.update({"source": {"type": "esp32"}, "storage": {"data_dir": str(tmp_path)}})
    engine = Engine(cfg)
    assert engine.monitor.gain_key == (-1, -1, 80)           # Kennung der Grundlinie: „Mitte“, 80 MS/s
    engine._on_source_status(SourceStatus("esp32", device={"gain_index": 39, "sample_rate_mhz": 80.0}))
    assert engine.monitor.event_gain == (-1, 39, 80)         # in Ereignissen: tatsächliche Stufe


async def test_bandbreite_passend_zur_abtastrate():
    """Breiteste Bandbreite ließ bei 40 MS/s Signale jenseits ±20 MHz in den Ausschnitt falten
    (Bluetooth 2402 MHz erschien bei 2362 MHz). Automatisch: Bandbreite ≈ nutzbarer Bereich."""
    from stoersucher.sources.esp32_sdr import auto_bandwidth, usable_width_mhz
    assert auto_bandwidth(40, [11, 48, 1, 0]) == 28
    assert auto_bandwidth(80, [11, 48, 1, 0]) == 48          # begrenzt auf das Maximum
    assert auto_bandwidth(10, [11, 48, 1, 0]) == 11          # begrenzt auf das Minimum
    assert auto_bandwidth(40, None) is None
    assert usable_width_mhz(80, 48) == pytest.approx(43.2)   # flacher Teil des Filters
    assert usable_width_mhz(40, 28) == pytest.approx(25.2)
    for rate, bw in ((80, 48), (40, 28)):
        fake = FakeEsp32()
        src = make_source(fake, rate_mhz=rate)
        await first_sweeps(src)
        assert f"BANDWIDTH {bw}" in fake.commands
        assert src.status.device["bandwidth_mhz"] == bw


async def test_ungueltige_bandbreite():
    fake = FakeEsp32()
    src = make_source(fake, bandwidth_mhz=60)
    states = []
    src.add_status_listener(lambda st: states.append((st.state, st.message)))
    task = asyncio.create_task(first_sweeps(src))
    await asyncio.sleep(0.5)
    assert any(st == SourceState.ERROR and "Bandbreite 60 MHz ungültig" in msg for st, msg in states)
    await src.stop()
    await asyncio.wait_for(task, 2)


def test_abstimmfrequenz_ausgeblendet_und_jede_frequenz_zweimal_gemessen():
    """Um die Abstimmfrequenz liegt ein Rest von Gleichanteil/Trägerdurchschlag (gemessen bis
    ±1 MHz). Er wird ausgeblendet; durch den Versatz (0, +2, −2 MHz) überschneiden sich die
    Lücken nicht – jede Frequenz ist in mindestens zwei von drei Durchläufen gemessen."""
    from stoersucher.model import FrequencyAxis
    from stoersucher.sources.esp32_sdr import DC_NOTCH_MHZ, SpectrumStitcher, usable_width_mhz
    assert LO_SHIFT_MHZ >= 2 * DC_NOTCH_MHZ
    for (lo, hi), bw_hz in (((2400, 2500), 250_000), ((5150, 5925), 1_000_000), ((2320, 2450), 250_000)):
        u = usable_width_mhz(80, 48)
        plan = TuningPlan(lo, hi, 80_000_000, u)
        axis = FrequencyAxis.for_range(lo * 1e6, hi * 1e6, bw_hz)
        seen = np.zeros(axis.num_bins, int)
        for shift in (0, LO_SHIFT_MHZ, -LO_SHIFT_MHZ):
            st = SpectrumStitcher(axis, 80_000_000, 512, usable_mhz=u)
            for c in plan.centers(shift):
                st.add(c, np.zeros(512, np.float32))
            seen += st._weight > 0
            # Bins direkt an der Abstimmfrequenz sind in diesem Durchlauf nicht gemessen
            for c in plan.centers(shift):
                assert st._weight[axis.index_of(c * 1e6)] == 0
        assert seen.min() >= 2, (lo, hi)
