"""Konfiguration: TOML laden, mit Standardwerten ergänzen, validieren und speichern.

Die Konfigurationsdatei trägt ein Versionsfeld (``config_version``). Fehlende Werte
werden mit Standardwerten ergänzt, unbekannte Werte verworfen – beides wird protokolliert.
Gespeichert wird mit einem kleinen eigenen TOML-Schreiber, da ``tomllib`` nur lesen kann.
"""

from __future__ import annotations

import copy
import logging
import os
import tomllib
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

CONFIG_VERSION = 4

# Standardwerte. Struktur: Abschnitt -> Schlüssel -> Wert.
DEFAULTS: dict[str, dict[str, Any]] = {
    "source": {
        # "hackrf" (Standard) | "esp32" (ESP32-C5 mit ESP-SDR-Firmware) | "simulator" (nur zum
        # Testen ohne Hardware) | "replay" (Aufzeichnung)
        "type": "hackrf",
        # Pfad zu hackrf_sweep (unter Windows z. B. "C:/hackrf/bin/hackrf_sweep.exe")
        "hackrf_sweep_path": "hackrf_sweep",
        # Optional: Seriennummer, falls mehrere HackRF angeschlossen sind
        "serial": "",
        "replay_file": "",
        # Abspielgeschwindigkeit: 1.0 = Echtzeit, 0 = so schnell wie möglich
        "replay_speed": 1.0,
        "replay_loop": True,
    },
    "sweep": {
        # Band: "2g4" (2,4 GHz), "5g" (5 GHz) oder "eigen" (Bereich/Auflösung frei eingestellt).
        # Ein Band setzt Frequenzbereich und Bin-Breite automatisch (siehe bands.py).
        "band": "2g4",
        "freq_min_mhz": 2400,
        "freq_max_mhz": 2500,
        # Gewünschte Bin-Breite. hackrf_sweep rundet auf 20 MHz / FFT-Größe.
        "bin_width_hz": 250000,
        "lna_gain_db": 16,  # 0–40, 8-dB-Schritte
        "vga_gain_db": 20,  # 0–62, 2-dB-Schritte
        # Vorverstärker: Standard aus. Maximale Eingangsleistung ca. -5 dBm!
        "amp_enable": False,
        # Watchdog: so lange ohne Daten gilt die Quelle als hängend
        "watchdog_s": 5.0,
    },
    "esp32": {
        # ESP32-C5 mit ESP-SDR-Firmware (ESPARGOS). Serieller Port, leer = automatisch suchen
        # (macOS z. B. "/dev/cu.usbmodem…", Linux "/dev/ttyACM0", Windows "COM5")
        "port": "",
        # Abtastrate je Ausschnitt (MS/s): 80, 40, 20, 10, 8 oder 4. 80 = wenigste Abstimmschritte
        # und keine Faltung starker Nachbarsignale in den Ausschnitt (ab 1.6.1 Standard)
        "sample_rate_mhz": 80,
        # FFT-Größe je Ausschnitt: 256, 512, 1024 oder 2048
        "fft_bins": 512,
        # feste Verstärkungsstufe (Index der Chip-Tabelle, kein dB); -1 = Mitte des Bereichs
        "gain_index": -1,
        # analoge Bandbreite in MHz (zweiseitig); 0 = automatisch passend zur Abtastrate
        "bandwidth_mhz": 0,
        # Messdauer je Abstimmfrequenz (ms)
        "dwell_ms": 20,
        # "mittel" (mittlere Leistung) oder "max" (Spitzenwert, fängt kurze Pulse besser)
        "detector": "mittel",
    },
    "simulator": {
        "sweeps_per_second": 20.0,
        "noise_floor_db": -75.0,
        "wifi_channels": [1, 6, 11, 36, 100],
        "bluetooth": True,
        # "" | "microwave" | "carrier" | "wideband" | "video58" (Funkkamera 5,8 GHz)
        "interferer": "",
        "carrier_freq_mhz": 2437.5,
        # Störer zeitweise: an/aus in Sekunden (beide 0 = dauerhaft an)
        "interferer_on_s": 0.0,
        "interferer_off_s": 0.0,
        "seed": 0,
    },
    "display": {
        # Optionaler Kalibrier-Offset in dB. Ungleich 0 -> Pegel gelten als "kalibriert (geschätzt)".
        "calibration_offset_db": 0.0,
        # Gleitender Mittelwert über etwa N Sweeps (exponentiell, alpha = 1/N)
        "averaging_sweeps": 20,
        # maximale Bildrate der Live-Anzeige (Spektren je Sekunde an die Oberfläche)
        "max_fps": 10,
        # Zeitraum des Wasserfalls; der Puffer hat immer ca. 600 Zeilen
        "waterfall_minutes": 5,
        # "turbo" | "viridis" | "inferno" | "grau"
        "waterfall_colormap": "turbo",
    },
    "monitor": {
        # Dauerüberwachung mit Grundlinie und Ereigniserkennung
        "enabled": True,
        # Lernphase zu Beginn (Minuten), danach laufende Anpassung
        "learning_minutes": 10.0,
        # Zeitfenster der Grundlinie (Minuten) und Perzentil (%)
        "window_minutes": 60.0,
        "percentile": 50.0,
        # Ereignis: Pegel > Grundlinie + threshold_db für mindestens min_duration_s
        "threshold_db": 10.0,
        "min_duration_s": 2.0,
        # Hysterese: laufende Ereignisse enden erst unter Schwelle - hysteresis_db
        "hysteresis_db": 3.0,
        # Lückentoleranz: so lange darf ein Ereignis unterbrochen sein, ohne zu enden
        "gap_tolerance_s": 3.0,
        # benachbarte auffällige Bins mit höchstens so vielen Lücken zusammenfassen
        "merge_gap_bins": 2,
        # Auswertetakt der Ereigniserkennung und Glättungsfenster (Sekunden)
        "detect_interval_s": 0.5,
        "smoothing_s": 2.0,
        # aktive Detektoren und Klassifizierer (Plugin-Namen)
        "detectors": ["schwelle"],
        "classifiers": ["funkvideo"],
        # Dauerbelegungen: Grundlinie > lokaler Rauschboden + Schwelle (dB), Mindestbreite (MHz; 0 = 1 Bin)
        "occupancy_enabled": True,
        "occupancy_threshold_db": 6.0,
        "occupancy_min_width_mhz": 0.0,
        # Ausschlussbereiche, z. B. { f_low_mhz = 2427.0, f_high_mhz = 2447.0, label = "Eigenes WLAN" }
        "exclusions": [],
    },
    "web": {
        "host": "127.0.0.1",  # "0.0.0.0" für Zugriff aus dem Heimnetz
        "port": 8240,
        # Zugangsschutz: nur Hashes werden gespeichert (setzen über Oberfläche oder
        # "python -m stoersucher passwort"); leer = kein Schutz
        "password_hash": "",
        "api_token_hash": "",
    },
    "storage": {
        # Ablage von Datenbank (stoersucher.db) und Grundlinie (baseline.npz)
        "data_dir": "data",
        # Aufbewahrungsdauer für Ereignisse und Historie (Tage)
        "retention_days": 30,
        # Obergrenze gespeicherter Ereignisse (älteste werden gelöscht); schützt die SD-Karte
        "max_events": 100000,
        # Historie gebündelt alle N Sekunden schreiben (schont die SD-Karte)
        "history_flush_s": 300,
        # optionaler Ringpuffer der Roh-Sweeps im Arbeitsspeicher (0 = aus), Ausdünnung auf N/s
        "raw_buffer_minutes": 0.0,
        "raw_buffer_sps": 10.0,
    },
    "logging": {
        "level": "INFO",
        "dir": "logs",
        "max_bytes": 5_000_000,
        "backup_count": 5,
        # "text" (key=value) oder "json"
        "format": "text",
    },
}

# Wertebereiche für Validierung: (min, max)
_RANGES: dict[tuple[str, str], tuple[float, float]] = {
    ("sweep", "freq_min_mhz"): (1, 7250),
    ("sweep", "freq_max_mhz"): (1, 7250),
    ("sweep", "bin_width_hz"): (2445, 5_000_000),
    ("sweep", "lna_gain_db"): (0, 40),
    ("sweep", "vga_gain_db"): (0, 62),
    ("web", "port"): (1, 65535),
    ("esp32", "gain_index"): (-1, 127),
    ("esp32", "bandwidth_mhz"): (0, 100),
    ("esp32", "dwell_ms"): (5, 1000),
    ("storage", "retention_days"): (1, 3650),
    ("storage", "history_flush_s"): (5, 3600),
    ("storage", "max_events"): (100, 10_000_000),
    ("storage", "raw_buffer_minutes"): (0, 60),
    ("storage", "raw_buffer_sps"): (0.1, 100),
    ("display", "averaging_sweeps"): (1, 1000),
    ("monitor", "learning_minutes"): (0.1, 1440),
    ("monitor", "window_minutes"): (1, 1440),
    ("monitor", "percentile"): (1, 99),
    ("monitor", "threshold_db"): (1, 60),
    ("monitor", "min_duration_s"): (0, 3600),
    ("monitor", "hysteresis_db"): (0, 30),
    ("monitor", "gap_tolerance_s"): (0, 3600),
    ("monitor", "merge_gap_bins"): (0, 100),
    ("monitor", "detect_interval_s"): (0.1, 10),
    ("monitor", "smoothing_s"): (0.1, 60),
    ("monitor", "occupancy_threshold_db"): (3, 60),
    ("monitor", "occupancy_min_width_mhz"): (0, 100),
    ("display", "max_fps"): (1, 30),
    ("display", "calibration_offset_db"): (-100, 100),
    ("display", "waterfall_minutes"): (1, 60),
}


COLORMAPS = ("turbo", "viridis", "inferno", "grau")
ESP32_RATES_MHZ = (80, 40, 20, 10, 8, 4)
ESP32_FFT_BINS = (256, 512, 1024, 2048)


class ConfigError(ValueError):
    """Ungültiger Konfigurationswert."""


class Config:
    """Konfiguration mit Zugriff ``cfg["sweep"]["lna_gain_db"]`` und Speichern."""

    def __init__(self, data: dict[str, dict[str, Any]], path: Path | None = None):
        self.data = data
        self.path = path

    def __getitem__(self, section: str) -> dict[str, Any]:
        return self.data[section]

    def to_dict(self) -> dict[str, Any]:
        return {"config_version": CONFIG_VERSION, **copy.deepcopy(self.data)}

    def update(self, changes: dict[str, dict[str, Any]]) -> None:
        """Änderungen übernehmen (z. B. aus der Oberfläche) und validieren."""
        merged = copy.deepcopy(self.data)
        for section, values in changes.items():
            if section not in DEFAULTS:
                raise ConfigError(f"Unbekannter Abschnitt: {section}")
            for key, value in values.items():
                if key not in DEFAULTS[section]:
                    raise ConfigError(f"Unbekannter Schlüssel: {section}.{key}")
                merged[section][key] = _coerce(section, key, value)
        _apply_band(merged["sweep"], changes.get("sweep", {}))
        validate(merged)
        self.data = merged

    def save(self, path: Path | None = None) -> None:
        target = path or self.path
        if target is None:
            raise ConfigError("Kein Pfad zum Speichern der Konfiguration")
        text = dumps_toml(self.to_dict())
        tmp = Path(str(target) + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)  # atomar ersetzen
        self.path = Path(target)
        log.info("Konfiguration gespeichert", extra={"path": str(target)})


def _coerce(section: str, key: str, value: Any) -> Any:
    """Typ an den Standardwert anpassen (z. B. "16" -> 16)."""
    default = DEFAULTS[section][key]
    try:
        if isinstance(default, bool):
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "ja", "yes", "on")
            return bool(value)
        if isinstance(default, int):
            return int(value)
        if isinstance(default, float):
            return float(value)
        if isinstance(default, list):
            if (section, key) == ("monitor", "exclusions"):
                return [_norm_exclusion(x) for x in value]
            return list(value)
        if isinstance(default, str):
            return str(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Ungültiger Wert für {section}.{key}: {value!r}") from exc
    return value


def _norm_exclusion(x: Any) -> Any:
    if not isinstance(x, dict):
        return x
    out = dict(x)
    for k in ("f_low_mhz", "f_high_mhz"):
        if k in out:
            try:
                out[k] = float(out[k])
            except (TypeError, ValueError):
                pass
    if "label" in out:
        out["label"] = str(out["label"])
    return out


def _valid_host(host: str) -> bool:
    import ipaddress
    import re
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        if re.fullmatch(r"[\d.]+", host):
            return False  # sieht aus wie eine IPv4-Adresse, ist aber ungültig (z. B. 192.168.0.300)
        # Rechnername nach RFC 1123 (z. B. "localhost", "raspberrypi.local")
        return bool(re.fullmatch(r"(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*", host))


def validate(data: dict[str, dict[str, Any]]) -> None:
    for (section, key), (lo, hi) in _RANGES.items():
        v = data[section][key]
        if not lo <= v <= hi:
            raise ConfigError(f"{section}.{key}={v} außerhalb von {lo}–{hi}")
    s = data["sweep"]
    if s["freq_min_mhz"] >= s["freq_max_mhz"]:
        raise ConfigError("sweep.freq_min_mhz muss kleiner als freq_max_mhz sein")
    if s["lna_gain_db"] % 8:
        raise ConfigError("sweep.lna_gain_db muss ein Vielfaches von 8 sein")
    if s["vga_gain_db"] % 2:
        raise ConfigError("sweep.vga_gain_db muss gerade sein")
    if data["display"]["waterfall_colormap"] not in COLORMAPS:
        raise ConfigError(f"Unbekannte Farbskala: {data['display']['waterfall_colormap']}")
    if data["simulator"]["interferer"] not in ("", "microwave", "carrier", "wideband", "video58"):
        raise ConfigError(f"Unbekannter Störer: {data['simulator']['interferer']}")
    host = str(data["web"]["host"]).strip()
    if not _valid_host(host):
        raise ConfigError(f"web.host '{host}' ist keine gültige Adresse (z. B. 127.0.0.1 oder 0.0.0.0)")
    m = data["monitor"]
    if m["hysteresis_db"] >= m["threshold_db"]:
        raise ConfigError("monitor.hysteresis_db muss kleiner als threshold_db sein")
    if m["window_minutes"] * 6 < 1:
        raise ConfigError("monitor.window_minutes zu klein")
    for ex in m["exclusions"]:
        if not isinstance(ex, dict):
            raise ConfigError("monitor.exclusions: Einträge müssen Tabellen sein")
        try:
            lo, hi = float(ex["f_low_mhz"]), float(ex["f_high_mhz"])
        except (KeyError, TypeError, ValueError):
            raise ConfigError("monitor.exclusions: f_low_mhz und f_high_mhz erforderlich") from None
        if lo >= hi:
            raise ConfigError(f"monitor.exclusions: {lo}–{hi} MHz ist kein gültiger Bereich")
        if set(ex) - {"f_low_mhz", "f_high_mhz", "label"}:
            raise ConfigError("monitor.exclusions: unbekannte Felder " + ", ".join(set(ex) - {"f_low_mhz", "f_high_mhz", "label"}))
    from .detectors import classifier_names, detector_names  # spät importieren (Zyklen vermeiden)
    for name in m["detectors"]:
        if name not in detector_names():
            raise ConfigError(f"Unbekannter Detektor: {name}")
    for name in m["classifiers"]:
        if name not in classifier_names():
            raise ConfigError(f"Unbekannter Klassifizierer: {name}")
    from .bands import band_ids
    if data["sweep"]["band"] not in band_ids():
        raise ConfigError(f"Unbekanntes Band: {data['sweep']['band']} (möglich: {', '.join(band_ids())})")
    if data["source"]["type"] not in ("hackrf", "esp32", "simulator", "replay"):
        raise ConfigError(f"Unbekannter Quellentyp: {data['source']['type']}")
    e = data["esp32"]
    if e["sample_rate_mhz"] not in ESP32_RATES_MHZ:
        raise ConfigError(f"esp32.sample_rate_mhz muss einer von {', '.join(map(str, ESP32_RATES_MHZ))} sein")
    if e["fft_bins"] not in ESP32_FFT_BINS:
        raise ConfigError(f"esp32.fft_bins muss einer von {', '.join(map(str, ESP32_FFT_BINS))} sein")
    if e["detector"] not in ("mittel", "max"):
        raise ConfigError("esp32.detector muss „mittel“ oder „max“ sein")


def _migrate_1_to_2(raw: dict[str, Any]) -> dict[str, Any]:
    """Version 1 → 2: Klartext-Passwort und -Token durch Hashes ersetzen."""
    from .auth import hash_password, hash_token  # spät importieren (Zyklen vermeiden)
    raw = copy.deepcopy(raw)
    web = raw.get("web", {})
    if web.get("password"):
        web["password_hash"] = hash_password(str(web["password"]))
        log.info("Konfiguration migriert: Passwort wird jetzt nur noch als Hash gespeichert")
    if web.get("api_token"):
        web["api_token_hash"] = hash_token(str(web["api_token"]))
        log.info("Konfiguration migriert: API-Token wird jetzt nur noch als Hash gespeichert")
    web.pop("password", None)
    web.pop("api_token", None)
    raw["config_version"] = 2
    return raw


def _apply_band(sweep: dict[str, Any], changed: dict[str, Any]) -> None:
    """Bandvorgabe anwenden bzw. Band an frei geänderte Werte anpassen."""
    from .bands import BANDS, CUSTOM, detect_band
    band = sweep.get("band")
    if "band" in changed and band not in BANDS and band != CUSTOM:
        raise ConfigError(f"Unbekanntes Band: {band} (möglich: {', '.join([*BANDS, CUSTOM])})")
    if "band" in changed and band in BANDS:
        b = BANDS[band]
        sweep.update(freq_min_mhz=b.f_min_mhz, freq_max_mhz=b.f_max_mhz, bin_width_hz=b.bin_width_hz)
    elif any(k in changed for k in ("freq_min_mhz", "freq_max_mhz", "bin_width_hz")) or band != CUSTOM:
        # Bereich/Auflösung von Hand geändert (oder Band passt nicht zu den Werten): Band ermitteln
        sweep["band"] = detect_band(sweep["freq_min_mhz"], sweep["freq_max_mhz"], sweep["bin_width_hz"])


def _migrate_2_to_3(raw: dict[str, Any]) -> dict[str, Any]:
    """Version 2 → 3: Klassifizierer „funkvideo“ einschalten (bis 1.2 gab es keine)."""
    raw = copy.deepcopy(raw)
    mon = raw.setdefault("monitor", {})
    cls = list(mon.get("classifiers", []))
    if "funkvideo" not in cls:
        cls.append("funkvideo")
        log.info("Konfiguration migriert: Klassifizierer „funkvideo“ eingeschaltet")
    mon["classifiers"] = cls
    raw["config_version"] = 3
    return raw


def merge_with_defaults(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Rohdaten mit Standardwerten ergänzen. Fehlende/unbekannte Werte protokollieren."""
    version = raw.get("config_version")
    if version is None:
        log.warning("Konfiguration ohne config_version – nehme Version %d an", CONFIG_VERSION)
    elif version > CONFIG_VERSION:
        log.warning("Konfiguration stammt aus neuerer Version (%s > %d)", version, CONFIG_VERSION)
    if version is not None and version < 2:
        raw = _migrate_1_to_2(raw)
    if version is not None and version < 3:
        raw = _migrate_2_to_3(raw)
    # 3 -> 4: nur neuer Abschnitt [esp32], wird mit Standardwerten ergänzt

    result = copy.deepcopy(DEFAULTS)
    for section, values in raw.items():
        if section == "config_version":
            continue
        if section not in DEFAULTS or not isinstance(values, dict):
            log.warning("Unbekannter Konfigurationsabschnitt ignoriert: %s", section)
            continue
        for key, value in values.items():
            if key not in DEFAULTS[section]:
                log.warning("Unbekannter Konfigurationswert ignoriert: %s.%s", section, key)
                continue
            try:
                result[section][key] = _coerce(section, key, value)
            except ConfigError as exc:
                log.warning("%s – verwende Standardwert", exc)
    for section, defaults in DEFAULTS.items():
        missing = [k for k in defaults if k not in raw.get(section, {})]
        if missing and section in raw:
            log.info("Fehlende Werte in [%s] mit Standard ergänzt: %s", section, ", ".join(missing))
        elif section not in raw and raw:
            log.info("Abschnitt [%s] fehlt – Standardwerte verwendet", section)
    # Steht nur das Band in der Datei (von Hand eingetragen, ohne Bereich/Auflösung), gilt dessen
    # Vorgabe; sonst wird das Band aus dem Bereich abgeleitet (ältere Dateien ohne "band")
    raw_sweep = raw.get("sweep", {}) if isinstance(raw.get("sweep"), dict) else {}
    band_only = "band" in raw_sweep and not {"freq_min_mhz", "freq_max_mhz", "bin_width_hz"} & set(raw_sweep)
    try:
        _apply_band(result["sweep"], {"band": result["sweep"]["band"]} if band_only else {})
    except ConfigError as exc:
        log.warning("%s – Band aus dem Bereich abgeleitet", exc)
        _apply_band(result["sweep"], {})
    return result


def load(path: str | os.PathLike | None, create: bool = True) -> Config:
    """Konfiguration laden. Existiert die Datei nicht, werden Standardwerte genutzt
    (und bei ``create=True`` als Datei angelegt)."""
    if path is None:
        return Config(copy.deepcopy(DEFAULTS))
    p = Path(path)
    if p.exists():
        with p.open("rb") as fh:
            raw = tomllib.load(fh)
        data = merge_with_defaults(raw)
        try:
            validate(data)
        except ConfigError as exc:
            raise ConfigError(f"{p}: {exc}") from exc
        cfg = Config(data, p)
        old_version = raw.get("config_version")
        if old_version is not None and old_version < CONFIG_VERSION:
            cfg.save()  # migrierte Fassung dauerhaft speichern (Klartext-Passwörter entfernen)
            log.info("Konfiguration auf Version %d aktualisiert", CONFIG_VERSION, extra={"path": str(p)})
        return cfg
    cfg = Config(copy.deepcopy(DEFAULTS), p)
    if create:
        log.info("Konfigurationsdatei %s nicht vorhanden – lege sie mit Standardwerten an", p)
        cfg.save()
    return cfg


# --- Minimaler TOML-Schreiber -------------------------------------------------


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        escaped = v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {_toml_value(x)}" for k, x in v.items()) + " }"
    raise TypeError(f"Nicht als TOML darstellbar: {type(v)}")


def dumps_toml(data: dict[str, Any]) -> str:
    """Zwei Ebenen: Werte auf oberster Ebene, dann ``[abschnitt]``-Tabellen."""
    lines = ["# Konfiguration Störsucher 2,4/5 GHz", "# Wird auch von der Oberfläche geschrieben.", ""]
    for k, v in data.items():
        if not isinstance(v, dict):
            lines.append(f"{k} = {_toml_value(v)}")
    for k, v in data.items():
        if isinstance(v, dict):
            lines.append("")
            lines.append(f"[{k}]")
            for kk, vv in v.items():
                lines.append(f"{kk} = {_toml_value(vv)}")
    return "\n".join(lines) + "\n"
