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
    #: Hinweis für die Anzeige (z. B. „DFS“, „SRD, max. 25 mW“)
    note: str = ""
    #: Darstellung: "" normal, "extended" = erweiterter Bereich (nicht EU), schraffiert/blass
    style: str = ""
    #: feste Spur im Rasterstreifen (sonst automatische Verteilung)
    lane: int | None = None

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
    # Kanal 14: nur Japan (802.11b, 22 MHz) – Aktivität deutet auf nicht EU-konforme Geräte
    chans.append(Channel("WLAN 14", 2473, 2495, note="nur Japan (802.11b), nicht EU", style="extended"))
    return ChannelPlan("wifi", "WLAN 2,4 GHz", "#3b82f6", chans,
                       "Kanäle 1–13, Mitte 2412 + 5·(n−1) MHz, 20 MHz breit; Kanal 14 (nur Japan) gekennzeichnet")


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


def _reg24() -> ChannelPlan:
    """Zuteilung im 2,4-GHz-Bereich."""
    chans = [
        Channel("ISM 2400–2483,5 (EU)", 2400, 2483.5, note="EU: WLAN, Bluetooth, Zigbee, SRD, Mikrowelle"),
        Channel("außerhalb ISM – nicht EU", 2483.5, 2500, highlight=True, style="extended",
                note="kein ISM: hier sollte weder WLAN noch Bluetooth senden (EU: Satellitenfunk-Downlink)"),
    ]
    return ChannelPlan("reg24", "Bereiche 2,4 GHz", "#64748b", chans,
                       "EU-ISM-Band, Bereich oberhalb 2483,5 MHz gekennzeichnet")


def _video24() -> ChannelPlan:
    """Analoge Funkvideo-/AV-Sender 2,4 GHz (Funkkameras, Babyphones, AV-Sender)."""
    chans = [Channel(f"V{i}", f - 9, f + 9, note=f"Funkvideo 2,4 GHz, {f} MHz (EU: max. 10 mW)")
             for i, f in enumerate((2414, 2432, 2450, 2468), 1)]
    return ChannelPlan("video24", "Funkvideo 2,4 GHz", "#ef4444", chans,
                       "analoge Funkkameras, Babyphones, AV-Sender: Kanäle 2414/2432/2450/2468 MHz")


def _wifi5() -> ChannelPlan:
    """WLAN 5 GHz, 20-MHz-Kanäle. Mitte = 5000 + 5·n MHz."""
    chans = []
    for n in (36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140, 144,
              149, 153, 157, 161, 165, 169, 173, 177):
        c = 5000 + 5 * n
        if n <= 48:
            note, style = "EU, nur innen", ""
        elif n <= 64:
            note, style = "EU, DFS, nur innen", ""
        elif n <= 140:
            note, style = "EU, DFS" + (", Wetterradar 5600–5650 MHz" if 120 <= n <= 128 else ""), ""
        elif n == 144:
            note, style = "nicht EU", "extended"
        elif n <= 165:
            note, style = "EU nur SRD (max. 25 mW)", ""
        else:
            note, style = "nicht EU, UNII-4", "extended"
        chans.append(Channel(f"WLAN {n}", c - 10, c + 10, note=note, style=style))
    return ChannelPlan("wifi5", "WLAN 5 GHz", "#3b82f6", chans,
                       "20-MHz-Kanäle 36–177; nicht in der EU zugelassene Kanäle sind blass/schraffiert")


def _reg5() -> ChannelPlan:
    """Regulierung im 5-GHz-Band (EU) und erweiterter Bereich."""
    chans = [
        Channel("EU WLAN 5150–5350", 5150, 5350, note="EU: 5150–5250 innen, 5250–5350 DFS"),
        Channel("EU WLAN 5470–5725", 5470, 5725, note="EU: DFS, bis 1 W"),
        Channel("SRD 5725–5875", 5725, 5875, note="EU: SRD/Funkvideo, max. 25 mW"),
        Channel("erweitert – nicht EU", 5875, 5925, highlight=True, style="extended",
                note="außerhalb der EU-Zuteilung für WLAN, z. B. US UNII-4"),
    ]
    return ChannelPlan("reg5", "Bereiche 5 GHz", "#64748b", chans,
                       "EU-Zuteilung im 5-GHz-Band, erweiterter Bereich (nicht EU) gekennzeichnet")


def _video58() -> ChannelPlan:
    """Analoge Funkvideo-/FPV-Kanäle 5,8 GHz – häufige Dauerstörer (Funkkameras)."""
    bands = {
        "A": (5865, 5845, 5825, 5805, 5785, 5765, 5745, 5725),
        "B": (5733, 5752, 5771, 5790, 5809, 5828, 5847, 5866),
        "E": (5705, 5685, 5665, 5645, 5885, 5905, 5925, 5945),
        "F": (5740, 5760, 5780, 5800, 5820, 5840, 5860, 5880),
        "R": (5658, 5695, 5732, 5769, 5806, 5843, 5880, 5917),
    }
    chans = []
    for lane, (b, freqs) in enumerate(bands.items()):
        for i, f in enumerate(freqs, 1):
            outside = not 5725 <= f <= 5875
            chans.append(Channel(f"{b}{i}", f - 8, f + 8, lane=lane,
                                 note=f"Funkvideo Band {b}, {f} MHz" + (" – außerhalb SRD-Bereich" if outside else ""),
                                 style="extended" if outside else ""))
    return ChannelPlan("video58", "Funkvideo 5,8 GHz", "#ef4444", chans,
                       "analoge Funkkameras/FPV, Bänder A, B, E, F, R (je eine Zeile)")


def _qo100() -> ChannelPlan:
    chans = [
        Channel("QO-100 Uplink", 2400.000, 2409.500),
        Channel("NB-Transponder", 2400.000, 2400.500, highlight=True),
        Channel("WB-Transponder", 2401.500, 2409.500, highlight=True),
    ]
    return ChannelPlan("qo100", "QO-100 Uplink", "#f59e0b", chans, "Amateurfunk-Satellit, 2400,000–2409,500 MHz")


def _afu13() -> ChannelPlan:
    """Amateurfunk 13 cm nach DARC-Bandplan (Stand 06/2015, IARU-R1 VHF-Handbuch)."""
    z, n, h = 0, 1, 2   # Spuren: Zuweisung, Nutzung, HAMNET
    chans = [
        Channel("Schmalband", 2320.000, 2322.000, lane=z, highlight=True, note="2700 Hz max."),
        Channel("Alle Sendearten", 2322.000, 2400.000, lane=z),
        Channel("Satelliten", 2400.000, 2450.000, lane=z, note="gemäß besonderem Bandplan (QO-100)"),
        Channel("EME/CW", 2320.000, 2320.150, lane=n, note="500 Hz, CW exklusiv; PSK31 2320,138"),
        Channel("SSB", 2320.150, 2320.800, lane=n, highlight=True, note="CW/SSB, Zentrum der Aktivität 2320,200"),
        Channel("Baken", 2320.800, 2320.990, lane=n, note="1000 Hz; länderabhängig auch 2320,750–2320,800"),
        Channel("Relais-Eingabe", 2321.000, 2322.000, lane=n, note="FM und Digital Voice, 20 kHz, R12–R14"),
        Channel("ATV Empfang", 2322.000, 2355.000, lane=n, note="ATV 16 MHz"),
        Channel("Digital Simplex", 2355.000, 2357.000, lane=n),
        Channel("Digital Duplex", 2357.000, 2365.000, lane=n, note="Link und Einstiege, +35 MHz Ablage"),
        Channel("Relais-Ausgabe", 2365.000, 2370.000, lane=n, note="FM und Digital Voice, 20 kHz, R12–R14"),
        Channel("D-ATV / ATV Senden", 2370.000, 2392.000, lane=n, note="D-ATV ±3 MHz um 2370; ATV 16 MHz, nicht überall möglich"),
        Channel("Digital Duplex", 2392.000, 2400.000, lane=n, note="Link und Einstiege, −35 MHz Ablage"),
        Channel("ATV Senden", 2427.000, 2443.000, lane=n, note="nur solange kein Satellitenbetrieb stattfindet"),
        Channel("HAMNET 2362", 2359.500, 2364.500, lane=h),
        Channel("HAMNET 2392", 2389.500, 2394.500, lane=h),
        Channel("HAMNET 2397", 2394.500, 2399.500, lane=h),
    ]
    return ChannelPlan("afu13", "Amateurfunk 13 cm", "#a855f7", chans,
                       "DARC-Bandplan 13 cm (Stand 06/2015), Zuweisung sekundär; Zeilen: Zuweisung, Nutzung, HAMNET")


def _afu6() -> ChannelPlan:
    """Amateurfunk 6 cm nach DARC-Bandplan (Stand 11/2023)."""
    z, a, b, w = 0, 1, 2, 3   # Spuren: Zuweisung, ATV, Nutzung, Breitbandkanäle
    chans = [
        Channel("Satelliten aufwärts", 5650.000, 5668.000, lane=z),
        Channel("Schmalband", 5668.000, 5670.000, lane=z, highlight=True, note="2,7 kHz; Satelliten 5668,200"),
        Channel("Digital", 5670.000, 5700.000, lane=z, note="digitale Sendearten"),
        Channel("ATV", 5700.000, 5720.000, lane=z),
        Channel("Alle Sendearten", 5720.000, 5760.000, lane=z),
        Channel("Schmalband", 5760.000, 5762.000, lane=z, highlight=True,
                note="2,7 kHz; Zentrum der Aktivität 5760,200; Baken 5760,750–5761,000"),
        Channel("Alle Sendearten", 5762.000, 5790.000, lane=z),
        Channel("ATV", 5790.000, 5810.000, lane=z),
        Channel("Digital", 5810.000, 5830.000, lane=z, note="digitale Sendearten"),
        Channel("Satelliten abwärts", 5830.000, 5850.000, lane=z),
        Channel("TX ATV 5712", 5703.000, 5721.000, lane=a, note="ATV 18 MHz"),
        Channel("TX ATV 5735", 5726.000, 5744.000, lane=a, note="ATV 18 MHz"),
        Channel("RX ATV 5772", 5763.000, 5781.000, lane=a, note="ATV 18 MHz"),
        Channel("RX ATV 5795", 5786.000, 5804.000, lane=a, note="ATV 18 MHz"),
        Channel("Digital Simplex", 5690.000, 5700.000, lane=b),
        Channel("Link ATV 5740", 5731.000, 5749.000, lane=b, note="ATV 18 MHz"),
        Channel("Link ATV 5800", 5791.000, 5809.000, lane=b, note="ATV 18 MHz"),
    ]
    for f in (5655, 5665, 5675, 5685, 5695, 5705, 5715, 5725, 5735, 5745, 5755, 5775, 5785, 5795, 5805, 5815, 5825):
        note = "Breitband, max. 10 MHz" + (" – Schutzkanal zum Schmalband, nur im Notfall" if f == 5755 else "")
        chans.append(Channel(f"BB {f}", f - 5, f + 5, lane=w, note=note))
    return ChannelPlan("afu6", "Amateurfunk 6 cm", "#a855f7", chans,
                       "DARC-Bandplan 6 cm (Stand 11/2023), Zuweisung sekundär; "
                       "Zeilen: Zuweisung, ATV, Nutzung, Breitbandkanäle 10 MHz")


_PLANS: dict[str, ChannelPlan] = {}


def register_plan(plan: ChannelPlan) -> None:
    _PLANS[plan.id] = plan


def get_plans() -> list[ChannelPlan]:
    return list(_PLANS.values())


def get_plan(plan_id: str) -> ChannelPlan:
    return _PLANS[plan_id]


for _p in (_wifi(), _bluetooth(), _zigbee(), _qo100(), _reg24(), _video24(), _wifi5(), _reg5(), _video58(),
           _afu13(), _afu6()):
    register_plan(_p)
