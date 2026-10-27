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
class Band:
    id: str
    name: str
    f_min_mhz: int
    f_max_mhz: int
    bin_width_hz: int
    plans: list[str] = field(default_factory=list)  # passende Kanalraster
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


BANDS: dict[str, Band] = {
    "2g4": Band("2g4", "2,4 GHz", 2400, 2500, 250_000, ["wifi", "bluetooth", "zigbee", "qo100"],
                "ISM-Band 2400–2483,5 MHz (EU), Rand bis 2500 MHz"),
    # 5150–5875 MHz: EU (WLAN, SRD/Funkvideo); 5875–5925 MHz: erweitert, in der EU nicht für WLAN
    "5g": Band("5g", "5 GHz", 5150, 5925, 1_000_000, ["wifi5", "reg5", "video58"],
               "EU-WLAN 5150–5350 und 5470–5725 MHz, SRD 5725–5875 MHz, "
               "erweitert (nicht EU) bis 5925 MHz; ca. 10 Sweeps/s, Antenne für 5 GHz erforderlich"),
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


def band_range(band_id: str) -> tuple[float, float] | None:
    b = BANDS.get(band_id)
    return (b.f_min_mhz, b.f_max_mhz) if b else None
