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


def _video_channels() -> list[tuple[str, float, str]]:
    out = []
    for plan_id, name in (("video24", "Funkvideo 2,4 GHz"), ("video58", "Funkvideo 5,8 GHz")):
        for ch in get_plan(plan_id).channels:
            out.append((ch.label, ch.f_center_mhz, name))
    return out


@register_classifier("funkvideo")
class FunkvideoClassifier(Classifier):
    def __init__(self, params: dict):
        super().__init__(params)
        self.channels = _video_channels()

    def classify(self, event: Event, ctx: DetectorContext) -> Guess | None:
        bw = event.bandwidth_hz / 1e6
        if event.duty_cycle < MIN_DUTY or not MIN_BW_MHZ <= bw <= MAX_BW_MHZ:
            return None
        fc = event.f_center_hz / 1e6
        label, center, name = min(self.channels, key=lambda c: abs(c[1] - fc))
        offset = abs(center - fc)
        if offset > MAX_OFFSET_MHZ:
            return None
        confidence = 0.5 + 0.3 * min(1.0, (event.duty_cycle - MIN_DUTY) / (1 - MIN_DUTY)) \
            + 0.15 * (1 - offset / MAX_OFFSET_MHZ)
        detail = f"Kanal {label}, {center:.0f} MHz, Tastgrad {event.duty_cycle:.0%}, {bw:.0f} MHz breit"
        return Guess(name, min(confidence, 0.95), detail)
