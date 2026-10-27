import logging
import tomllib

import pytest

from stoersucher import config as c


def test_datei_wird_mit_standardwerten_angelegt(tmp_path):
    p = tmp_path / "s.toml"
    cfg = c.load(p)
    assert p.exists()
    data = tomllib.loads(p.read_text())
    assert data["config_version"] == c.CONFIG_VERSION
    assert data["sweep"]["lna_gain_db"] == 16
    assert cfg["web"]["host"] == "127.0.0.1"
    assert cfg["sweep"]["amp_enable"] is False


def test_fehlende_und_unbekannte_werte(tmp_path, caplog):
    p = tmp_path / "s.toml"
    p.write_text('config_version = 1\n[sweep]\nlna_gain_db = 24\nfoo = 1\n[unsinn]\nx = 1\n')
    with caplog.at_level(logging.INFO):
        cfg = c.load(p)
    assert cfg["sweep"]["lna_gain_db"] == 24
    assert cfg["sweep"]["vga_gain_db"] == 20  # ergänzt
    assert "foo" not in cfg["sweep"]
    text = caplog.text
    assert "sweep.foo" in text and "unsinn" in text and "ergänzt" in text


def test_ohne_versionsfeld_wird_gewarnt(tmp_path, caplog):
    p = tmp_path / "s.toml"
    p.write_text("[sweep]\nlna_gain_db = 8\n")
    with caplog.at_level(logging.WARNING):
        c.load(p)
    assert "config_version" in caplog.text


def test_speichern_und_wieder_laden(tmp_path):
    p = tmp_path / "s.toml"
    cfg = c.load(p)
    cfg.update({"sweep": {"lna_gain_db": "32", "amp_enable": "ja"}, "source": {"hackrf_sweep_path": 'C:\\hackrf\\"x".exe'}})
    cfg.save()
    again = c.load(p)
    assert again["sweep"]["lna_gain_db"] == 32
    assert again["sweep"]["amp_enable"] is True
    assert again["source"]["hackrf_sweep_path"] == 'C:\\hackrf\\"x".exe'
    assert again["simulator"]["wifi_channels"] == [1, 6, 11, 36, 100]


@pytest.mark.parametrize("changes", [
    {"sweep": {"lna_gain_db": 12}},  # kein 8-dB-Schritt
    {"sweep": {"vga_gain_db": 63}},
    {"sweep": {"freq_min_mhz": 2500, "freq_max_mhz": 2400}},
    {"source": {"type": "tx"}},
    {"sweep": {"antenna_enable": True}},  # Bias-Tee gibt es nicht
    {"web": {"host": "192.168.0.300"}},
    {"web": {"host": "mein rechner"}},
    {"gibtsnicht": {"a": 1}},
])
def test_ungueltige_werte(changes):
    cfg = c.load(None)
    with pytest.raises(c.ConfigError):
        cfg.update(changes)
    assert cfg["sweep"]["lna_gain_db"] == 16  # unverändert


def test_ungueltige_datei_meldet_fehler(tmp_path):
    p = tmp_path / "s.toml"
    p.write_text("config_version = 1\n[sweep]\nfreq_min_mhz = 2500\nfreq_max_mhz = 2400\n")
    with pytest.raises(c.ConfigError):
        c.load(p)


def test_toml_schreiber_ist_lesbar():
    text = c.dumps_toml({"a": 1, "s": {"x": "ä\"\\", "l": [1.5, 2], "b": False}})
    assert tomllib.loads(text) == {"a": 1, "s": {"x": "ä\"\\", "l": [1.5, 2], "b": False}}


@pytest.mark.parametrize("host", ["127.0.0.1", "0.0.0.0", "::", "::1", "localhost", "raspberrypi.local", "192.168.0.5"])
def test_gueltige_hosts(host):
    cfg = c.load(None)
    cfg.update({"web": {"host": host}})
    assert cfg["web"]["host"] == host
