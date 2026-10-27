"""Klassifizierer „Funkvideo“: analoge Funkkameras, Babyphones, AV-Sender (2,4 und 5,8 GHz).

Merkmale (Vermutung, keine sichere Erkennung):
- Mitte des Ereignisses liegt nahe an einem Funkvideo-Kanal (Raster ``video24``/``video58``),
- Bandbreite 3–26 MHz (FM-Video belegt etwa 8–20 MHz),
- sendet dauerhaft: Tastverhältnis ≥ 70 %. Das unterscheidet Funkvideo von WLAN, das auf
  denselben Frequenzen in Bursts sendet (Tastverhältnis meist < 40 %).
"""

from __future__ import annotations

from ..channels import get_plan
from .base import Classifier, DetectorContext, Event, Guess, register_classifier

MAX_OFFSET_MHZ = 4.0
MIN_BW_MHZ = 3.0
MAX_BW_MHZ = 26.0
MIN_DUTY = 0.7


_CHANNELS: list[tuple[str, float, str]] | None = None


def _video_channels() -> list[tuple[str, float, str]]:
    global _CHANNELS
    if _CHANNELS is None:
        _CHANNELS = [(ch.label, ch.f_center_mhz, name)
                     for plan_id, name in (("video24", "Funkvideo 2,4 GHz"), ("video58", "Funkvideo 5,8 GHz"))
                     for ch in get_plan(plan_id).channels]
    return _CHANNELS


def match_video_channel(f_center_mhz: float, bandwidth_mhz: float) -> tuple[str, float, str, float] | None:
    """Passenden Funkvideo-Kanal finden: (Kanal, Mitte MHz, Name, Abstand MHz) oder ``None``.

    Prüft nur Lage und Breite; ob dauerhaft gesendet wird, prüft der Aufrufer
    (Ereignis: Tastverhältnis; Dauerbelegung: ist es per Definition)."""
    if not MIN_BW_MHZ <= bandwidth_mhz <= MAX_BW_MHZ:
        return None
    label, center, name = min(_video_channels(), key=lambda c: abs(c[1] - f_center_mhz))
    offset = abs(center - f_center_mhz)
    return (label, center, name, offset) if offset <= MAX_OFFSET_MHZ else None


@register_classifier("funkvideo")
class FunkvideoClassifier(Classifier):
    def classify(self, event: Event, ctx: DetectorContext) -> Guess | None:
        if event.duty_cycle < MIN_DUTY:
            return None
        bw = event.bandwidth_hz / 1e6
        match = match_video_channel(event.f_center_hz / 1e6, bw)
        if match is None:
            return None
        label, center, name, offset = match
        confidence = 0.5 + 0.3 * min(1.0, (event.duty_cycle - MIN_DUTY) / (1 - MIN_DUTY)) \
            + 0.15 * (1 - offset / MAX_OFFSET_MHZ)
        detail = f"Kanal {label}, {center:.0f} MHz, Tastgrad {event.duty_cycle:.0%}, {bw:.0f} MHz breit"
        return Guess(name, min(confidence, 0.95), detail)
