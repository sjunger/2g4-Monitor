"""Kanalraster als Datenstruktur.

Neues Raster hinzufügen::

    register_plan(ChannelPlan(
        id="mein_raster", name="Mein Raster", color="#ff8800",
        channels=[Channel("A", 2410.0, 2412.0), Channel("B", 2420.0, 2422.0, highlight=True)],
    ))

Die Oberfläche lädt alle registrierten Raster über ``GET /api/channelplans``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Channel:
    label: str
    f_low_mhz: float
    f_high_mhz: float
    #: hervorgehobene Kanäle (z. B. BLE-Advertising) werden kräftiger gezeichnet
    highlight: bool = False

    @property
    def f_center_mhz(self) -> float:
        return (self.f_low_mhz + self.f_high_mhz) / 2


@dataclass(frozen=True)
class ChannelPlan:
    id: str
    name: str
    color: str
    channels: list[Channel] = field(default_factory=list)
    description: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        for ch, src in zip(d["channels"], self.channels):
            ch["f_center_mhz"] = src.f_center_mhz
        return d


def _wifi() -> ChannelPlan:
    chans = []
    for n in range(1, 14):
        center = 2412 + 5 * (n - 1)
        chans.append(Channel(f"WLAN {n}", center - 10, center + 10, highlight=n in (1, 6, 11)))
    return ChannelPlan("wifi", "WLAN 2,4 GHz", "#3b82f6", chans,
                       "Kanäle 1–13, Mitte 2412 + 5·(n−1) MHz, 20 MHz breit")


def _bluetooth() -> ChannelPlan:
    chans = [Channel(f"BT {k}", 2401.5 + k, 2402.5 + k) for k in range(79)]
    # BLE-Advertising-Kanäle (2 MHz breit)
    for label, f in (("BLE 37", 2402), ("BLE 38", 2426), ("BLE 39", 2480)):
        chans.append(Channel(label, f - 1, f + 1, highlight=True))
    return ChannelPlan("bluetooth", "Bluetooth", "#a855f7", chans,
                       "79 Kanäle à 1 MHz ab 2402 MHz, BLE-Advertising 37/38/39 hervorgehoben")


def _zigbee() -> ChannelPlan:
    chans = []
    for k in range(11, 27):
        center = 2405 + 5 * (k - 11)
        chans.append(Channel(f"Zigbee {k}", center - 1, center + 1))
    return ChannelPlan("zigbee", "Zigbee / IEEE 802.15.4", "#10b981", chans,
                       "Kanäle 11–26, Mitte 2405 + 5·(k−11) MHz, 2 MHz breit")


def _qo100() -> ChannelPlan:
    chans = [
        Channel("QO-100 Uplink", 2400.000, 2409.500),
        Channel("NB-Transponder", 2400.000, 2400.500, highlight=True),
        Channel("WB-Transponder", 2401.500, 2409.500, highlight=True),
    ]
    return ChannelPlan("qo100", "QO-100 Uplink", "#f59e0b", chans, "Amateurfunk-Satellit, 2400,000–2409,500 MHz")


_PLANS: dict[str, ChannelPlan] = {}


def register_plan(plan: ChannelPlan) -> None:
    _PLANS[plan.id] = plan


def get_plans() -> list[ChannelPlan]:
    return list(_PLANS.values())


def get_plan(plan_id: str) -> ChannelPlan:
    return _PLANS[plan_id]


for _p in (_wifi(), _bluetooth(), _zigbee(), _qo100()):
    register_plan(_p)
