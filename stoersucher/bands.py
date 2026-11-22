"""Frequenzbänder als Vorgaben für den Bandumschalter.

Ein Band legt Frequenzbereich und Auflösung fest und nennt die passenden Kanalraster.
Die Konfiguration speichert das gewählte Band in ``sweep.band``; ``"eigen"`` bedeutet einen
frei eingestellten Bereich.

Neues Band hinzufügen: Eintrag in :data:`BANDS` ergänzen (und ggf. Kanalraster in
``channels.py`` registrieren).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

CUSTOM = "eigen"


@dataclass(frozen=True)
class NonEuZone:
    """Frequenzbereich, der in der EU nicht für die hier üblichen Funkdienste zugeteilt ist."""

    f_low_mhz: float
    f_high_mhz: float
    label: str


@dataclass(frozen=True)
class Band:
    id: str
    name: str
    f_min_mhz: int
    f_max_mhz: int
    bin_width_hz: int
    plans: list[str] = field(default_factory=list)  # passende Kanalraster
    note: str = ""
    non_eu: list[NonEuZone] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


BANDS: dict[str, Band] = {
    "2g4": Band("2g4", "2,4 GHz", 2400, 2500, 250_000, ["wifi", "bluetooth", "zigbee", "qo100", "reg24", "video24"],
                "ISM-Band 2400–2483,5 MHz (EU), Rand bis 2500 MHz",
                [NonEuZone(2483.5, 2500, "außerhalb ISM-Band (z. B. WLAN-Kanal 14, nur Japan)")]),
    # 5150–5875 MHz: EU (WLAN, SRD/Funkvideo); 5875–5925 MHz: erweitert, in der EU nicht für WLAN
    "5g": Band("5g", "5 GHz", 5150, 5925, 1_000_000, ["wifi5", "reg5", "video58"],
               "EU-WLAN 5150–5350 und 5470–5725 MHz, SRD 5725–5875 MHz, "
               "erweitert (nicht EU) bis 5925 MHz; ca. 10 Sweeps/s, Antenne für 5 GHz erforderlich",
               [NonEuZone(5875, 5925, "erweiterter Bereich, nicht EU (z. B. US UNII-4)")]),
    # Amateurfunk (Deutschland, sekundär). Keine nicht-EU-Zonen: die Kennzeichnung gilt nur
    # für ISM/WLAN; überlappende Bereiche (z. B. 2400–2450 MHz) behalten die Zonen von „2g4“.
    "13cm": Band("13cm", "13 cm", 2320, 2450, 250_000, ["afu13", "qo100", "wifi"],
                 "Amateurfunk 2320–2450 MHz (sekundär), Satelliten ab 2400 MHz; Bandplan DARC 06/2015"),
    "6cm": Band("6cm", "6 cm", 5650, 5850, 250_000, ["afu6", "wifi5", "video58"],
                "Amateurfunk 5650–5850 MHz (sekundär); Bandplan DARC 11/2023. "
                "ESP32-C5: Empfang oberhalb 5800 MHz ungewiss"),
}

DEFAULT_BAND = "2g4"


def band_ids() -> list[str]:
    return [*BANDS, CUSTOM]


def detect_band(f_min_mhz: float, f_max_mhz: float, bin_width_hz: float) -> str:
    """Band-Kennung für genau passende Einstellungen, sonst ``"eigen"``."""
    for b in BANDS.values():
        if (b.f_min_mhz, b.f_max_mhz, b.bin_width_hz) == (int(f_min_mhz), int(f_max_mhz), int(bin_width_hz)):
            return b.id
    return CUSTOM


# Ein Ereignis gilt als „nicht EU“, wenn seine Mitte in einer Zone liegt oder mindestens die
# Hälfte seiner Bandbreite darin. Ausläufer (WLAN-Kanal 13, breite Mikrowellen-Buckel bis
# über 2483,5 MHz) zählen so nicht.
NON_EU_MIN_SHARE = 0.5


def non_eu_zones() -> list[NonEuZone]:
    return [z for b in BANDS.values() for z in b.non_eu]


def non_eu_label(f_low_mhz: float, f_high_mhz: float) -> str | None:
    """Bezeichnung der nicht-EU-Zone, die ein Frequenzbereich überwiegend belegt, sonst ``None``."""
    center = (f_low_mhz + f_high_mhz) / 2
    for z in non_eu_zones():
        overlap = min(f_high_mhz, z.f_high_mhz) - max(f_low_mhz, z.f_low_mhz)
        if z.f_low_mhz <= center <= z.f_high_mhz or overlap >= NON_EU_MIN_SHARE * (f_high_mhz - f_low_mhz):
            return z.label
    return None


def non_eu_sql() -> tuple[str, list[float]]:
    """SQL-Bedingung (Spalten f_low_hz/f_high_hz) für dieselbe Regel wie :func:`non_eu_label`."""
    parts, args = [], []
    for z in non_eu_zones():
        lo, hi = z.f_low_mhz * 1e6, z.f_high_mhz * 1e6
        parts.append("(((f_low_hz + f_high_hz) / 2 BETWEEN ? AND ?) OR "
                     "(MIN(f_high_hz, ?) - MAX(f_low_hz, ?) >= ? * (f_high_hz - f_low_hz)))")
        args += [lo, hi, hi, lo, NON_EU_MIN_SHARE]
    return "(" + " OR ".join(parts) + ")", args


def band_range(band_id: str) -> tuple[float, float] | None:
    b = BANDS.get(band_id)
    return (b.f_min_mhz, b.f_max_mhz) if b else None
