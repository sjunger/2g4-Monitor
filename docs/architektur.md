# Architektur

Stand: Version 0.2.0. Abschnitte, die erst später umgesetzt werden, sind markiert.

## Überblick

```
              ┌────────────────────────┐
              │  Quelle (SweepSource)  │  hackrf | simulator | replay | (später: libhackrf, SoapySDR, I/Q)
              └───────────┬────────────┘
                          │  Sweep (Zeit UTC, Frequenzachse, Pegel dB als float32)
              ┌───────────▼────────────┐
              │  Engine / Verteiler    │
              └─┬─────────┬─────────┬──┘
                │         │         │
     Live (WebSocket)  Grundlinie  Speicher (SQLite, Minutenverdichtung)  [0.3 / 0.4]
                          │
                   Detektoren (Plugin)  [0.3]  →  Ereignisse  →  Klassifizierer (Stufe 3)
```

- **Asynchron:** Alles läuft in einer asyncio‑Ereignisschleife. Die Quelle liefert Sweeps als
  asynchronen Strom (`async for sweep in source.stream()`).
- **Zeit:** intern Unix‑Zeit in UTC. Die Anzeige in Europe/Berlin übernimmt die Oberfläche.
- **Pegel:** relative dB. Ein Kalibrier‑Offset (`display.calibration_offset_db`) wird nur
  bei der Anzeige addiert und als „geschätzt kalibriert“ gekennzeichnet.

## Module

| Modul | Aufgabe |
|---|---|
| `stoersucher/__init__.py` | zentrale Versionsnummer |
| `config.py` | TOML laden, Standardwerte ergänzen, validieren, speichern |
| `logging_setup.py` | strukturierte Logs mit Rotation |
| `model.py` | `FrequencyAxis`, `Sweep`, `SweepSettings`, `SourceStatus` |
| `channels.py` | Kanalraster |
| `sources/base.py` | Quellen‑Schnittstelle, Neuverbindung, Registry |
| `sources/hackrf_sweep.py` | Parser, `SweepAssembler`, Subprozess‑Quelle |
| `sources/simulator.py` | simulierte Sweeps |
| `sources/replay.py` | Aufzeichnungen abspielen |
| `engine.py` | Verteiler: Mittelwert, Spitzen je Bild, Wasserfallpuffer, Clients, Konfigurationsänderungen |
| `web/server.py` | aiohttp: Oberfläche, REST‑API, WebSocket, Sicherheitsheader |
| `web/static/index.html` | die gesamte Oberfläche (HTML, CSS, JS, SVG inline) |

## Live-Datenweg

1. Die Quelle liefert jeden Sweep an `Engine._on_sweep`. Dort werden der aktuelle Sweep,
   die Spitze seit dem letzten Bild (`np.maximum`) und der exponentielle Mittelwert
   (α = 1/`averaging_sweeps`) fortgeschrieben und die Wasserfallzeile befüllt. Danach
   werden alle `sweep_handlers` aufgerufen (ab 0.3: Grundlinie und Detektoren).
2. Ein Takt mit `max_fps` erzeugt daraus ein Bild (aktuell, Spitze, Mittelwert) und
   verteilt es an alle WebSocket‑Clients. Die HackRF liefert ca. 80 Sweeps/s, angezeigt
   werden z. B. 10 Bilder/s. Über die Spitze gehen dabei keine kurzen Bursts verloren.
3. Jeder Client hat eine eigene Warteschlange. Ist sie voll, wird die älteste Nachricht
   verworfen, damit ein langsames Smartphone den Server nicht ausbremst.
4. Beim Verbinden erhält der Client `hello` (Version, Raster, Anzeigeeinstellungen,
   Status) und den bisherigen Wasserfallverlauf.

Binärformat siehe Kopfkommentar in `engine.py` (Kopf 24 Byte, danach float32‑Felder).
Max‑Hold wird im Browser geführt, damit jeder Nutzer ihn unabhängig zurücksetzen kann.

## Datenmodell

- `FrequencyAxis(start_hz, bin_width_hz, num_bins)`: gleichmäßiges Raster. Bin *i* reicht
  von `start + i·width` bis `start + (i+1)·width`, die Mitte liefert `centers_hz`.
- `Sweep(timestamp, axis, levels_db, seq)`: ein vollständiger Durchlauf.
- `SweepSettings`: Frequenzbereich, Bin‑Breite, LNA, VGA, Vorverstärker. **Es gibt
  bewusst kein Feld für die Antennenspeisung.** `gain_key` kennzeichnet die Verstärkung.
  Ändert sie sich, wird die Grundlinie neu gelernt.

## Sweep‑Zusammensetzung (`hackrf_sweep`)

`hackrf_sweep` gibt je Zeile 5 MHz aus, die Reihenfolge innerhalb eines Durchlaufs ist
verschachtelt (2400, 2410, 2405, 2415, 2420, 2430 …). Jeder Durchlauf beginnt mit dem
Abschnitt bei `f_min`. Der `SweepAssembler`

1. leitet die exakte Bin‑Breite aus `(hz_high − hz_low) / Anzahl Werte` ab (die
   Textausgabe ist gerundet),
2. sortiert jede Zeile per Index in ein festes Raster ein,
3. gibt den Sweep aus, sobald alle Bins gefüllt sind,
4. verwirft unvollständige Durchläufe (verlorene Zeile, Start mitten im Durchlauf), statt
   Teile verschiedener Durchläufe zu mischen,
5. schneidet Werte außerhalb des gewünschten Bereichs ab.

## Erweiterungspunkt 1: Quelle

Eine Quelle ist eine Unterklasse von `SweepSource` mit einem asynchronen Generator
`_generate()`. Die Basisklasse kümmert sich um Status, Sweeps/s, Neuverbindung mit Backoff
und Neustart bei `reconfigure()`. Hardwarefehler meldet die Quelle mit `SourceError`
(`retry=False`, wenn ein Neuversuch zwecklos ist, z. B. bei ungültigen Parametern).

Beispiel: eine Quelle, die einen konstanten Pegel liefert:

```python
# stoersucher/sources/konstant.py
import asyncio, time
import numpy as np
from ..model import Sweep, SweepSettings
from .base import SourceError, SweepSource, register_source

@register_source("konstant")
class KonstantSource(SweepSource):
    @classmethod
    def from_config(cls, cfg):
        return cls(SweepSettings.from_config(cfg["sweep"]))

    async def _generate(self):
        axis = self.settings.expected_axis()
        while True:
            yield Sweep(time.time(), axis, np.full(axis.num_bins, -70, np.float32), self._next_seq())
            await asyncio.sleep(0.1)
```

Danach in `sources/__init__.py` importieren und in der Konfiguration `type = "konstant"`
setzen. In `config.validate()` muss der neue Typ zugelassen werden.

Geplante Quellen: direkte libhackrf‑Anbindung (schneller, ohne Subprozess), SoapySDR
(andere Empfänger) und I/Q‑Aufnahme.

## Erweiterungspunkt 2: Detektor *(ab 0.3.0)*

Vorgesehene Schnittstelle:

```python
class Detector(Protocol):
    name: str
    def on_sweep(self, sweep: Sweep, baseline: Baseline) -> list[EventUpdate]: ...

class Classifier(Protocol):          # Stufe 3: Signaleinordnung
    name: str
    def classify(self, event: Event, snapshots: list[Sweep]) -> Guess | None: ...
    # Guess(signal_type="microwave", confidence=0.7) – wird als Vermutung angezeigt
```

Der Schwellwert‑Detektor aus Stufe 2 ist der erste `Detector`. Klassifizierer aus Stufe 3
(WLAN, Bluetooth, Mikrowelle, Dauerträger, Breitband) ergänzen fertige Ereignisse.

## Erweiterungspunkt 3: Kanalraster

Raster sind Daten (`ChannelPlan` mit einer Liste von `Channel`). Ein neues Raster:

```python
from stoersucher.channels import Channel, ChannelPlan, register_plan

register_plan(ChannelPlan(
    id="funkkamera", name="Analoge Funkkameras", color="#ef4444",
    channels=[Channel(f"CH{i+1}", f - 9, f + 9) for i, f in enumerate((2414, 2432, 2450, 2468))],
))
```

Die Oberfläche lädt alle registrierten Raster über `GET /api/channelplans`. Überlappende
Kanäle werden automatisch auf mehrere Spuren verteilt. `highlight=True` zeichnet einen
Kanal kräftiger und hinterlegt ihn im Spektrum.

## Sicherheit

- Kein Sendecode. Ein Test (`test_kein_sendecode_im_paket`) stellt sicher, dass
  `hackrf_transfer` nirgends im Paket vorkommt.
- `build_command()` setzt `-p 0` fest. `SweepSettings` hat kein Feld für die Antennenspeisung.
