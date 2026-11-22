# Architektur

Stand: Version 1.4.0.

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
     Live (WebSocket)  Überwachung  Speicher (SQLite: Ereignisse, Minutenverdichtung)
                          │  Grundlinie (Lernphase, Perzentil), Ausschlussbereiche
                   Detektoren (Plugin)  →  Ereignisse  →  Klassifizierer (Plugin, Stufe 3)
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
| `bands.py` | Bandvorgaben 2,4/5 GHz (Bereich, Auflösung, passende Raster) |
| `channels.py` | Kanalraster |
| `sources/base.py` | Quellen‑Schnittstelle, Neuverbindung, Registry |
| `sources/hackrf_sweep.py` | Parser, `SweepAssembler`, Subprozess‑Quelle |
| `sources/esp32_sdr.py` | ESP32‑C5 (ESP‑SDR‑Firmware): serielles Protokoll, Befehls‑Positivliste, Abstimmplan, Zusammensetzen |
| `sources/simulator.py` | simulierte Sweeps |
| `sources/replay.py` | Aufzeichnungen abspielen |
| `baseline.py` | Grundlinie je Bin mit Lernphase, Speichern/Laden |
| `occupancy.py` | Dauerbelegungen: lokaler Rauschboden, erhöhte Bereiche der Grundlinie, Verfolgung |
| `monitor.py` | Überwachung: Grundlinie, Detektoren, Klassifizierer, Ausschlüsse, Ereignisliste |
| `detectors/base.py` | Plugin‑Schnittstellen `Detector`, `Classifier`, Datentyp `Event`, Registry |
| `detectors/threshold.py` | Schwellwert‑Detektor (Stufe 2) |
| `detectors/funkvideo.py` | erster Klassifizierer: analoges Funkvideo 2,4/5,8 GHz |
| `storage/db.py` | SQLite: Schema, Migrationen, Ereignisse, Historie, Aufbewahrung |
| `storage/history.py` | Minutenverdichtung, Rohdaten‑Ringpuffer |
| `storage/__init__.py` | Speicherdienst: gebündeltes Schreiben, Abfragen, Heatmap, Histogramm, CSV |
| `auth.py` | Passwort‑ und Token‑Hashes, signierte Sitzungen, Sperre bei Fehlversuchen |
| `web/auth_routes.py` | Zugangsschutz‑Middleware, Herkunftsprüfung, Anmelde‑ und Verwaltungs‑API, Neustart |
| `lifecycle.py` | geordneter Neustart, systemd‑Benachrichtigung/Watchdog, Netzwerkadressen |
| `configtool.py` | Konfiguration von der Kommandozeile anlegen/ändern (Installationsskript) |
| `timeutil.py` | Umrechnung UTC ↔ Europe/Berlin |
| `engine.py` | Verteiler: Mittelwert, Spitzen je Bild, Wasserfallpuffer, Clients, Konfigurationsänderungen |
| `web/server.py` | aiohttp: Oberfläche, REST‑API, WebSocket, Sicherheitsheader |
| `web/static/index.html` | die gesamte Oberfläche (HTML, CSS, JS, SVG inline) |

## Live-Datenweg

1. Die Quelle liefert jeden Sweep an `Engine._on_sweep`. Dort werden der aktuelle Sweep,
   die Spitze seit dem letzten Bild (`np.maximum`) und der exponentielle Mittelwert
   (α = 1/`averaging_sweeps`) fortgeschrieben und die Wasserfallzeile befüllt. Danach
   werden alle `sweep_handlers` aufgerufen (die Überwachung).
2. Ein Takt mit `max_fps` erzeugt daraus ein Bild (aktuell, Spitze, Mittelwert) und
   verteilt es an alle WebSocket‑Clients. Die HackRF liefert ca. 80 Sweeps/s, angezeigt
   werden z. B. 10 Bilder/s. Über die Spitze gehen dabei keine kurzen Bursts verloren.
3. Jeder Client hat eine eigene Warteschlange. Ist sie voll, wird die älteste Nachricht
   verworfen, damit ein langsames Smartphone den Server nicht ausbremst.
4. Beim Verbinden erhält der Client `hello` (Version, Raster, Anzeigeeinstellungen,
   Überwachungsparameter, laufende Ereignisse, Status), den bisherigen Wasserfallverlauf
   und die Grundlinie. Ereignisse kommen als JSON `{"type": "event", "action": …}`,
   die Grundlinie bei jeder Neuberechnung (alle 10 s) als Binärrahmen.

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

## Sweep‑Zusammensetzung (ESP32‑C5)

Die ESP‑SDR‑Firmware rechnet Spektren auf dem Chip (`SPEC`, Rahmen `SPC1` mit CRC32,
Endzeile `SPECEND`). Ein Ausschnitt ist so breit wie die Abtastrate. `Esp32SdrSource`

1. synchronisiert mit `SYNC <Zufallswert>` und verwirft alles bis zum Echo
   (Bootmeldungen), fragt `INFO`, `CAPS`, `LIMITS?`, `SPECINFO?` ab und prüft Abtastrate,
   FFT‑Größe und Abstimmbereich,
2. setzt eine feste Verstärkung (`GAIN MANUAL`),
3. setzt die analoge Bandbreite passend zur Abtastrate (`auto_bandwidth`, sonst falten
   sich starke Signale jenseits ±fs/2 in den Ausschnitt) und teilt den Bereich in gleich
   breite Schritte (`TuningPlan`): nutzbar sind 70 % je Ausschnitt, höchstens 90 % der
   analogen Bandbreite (`usable_width_mhz`), mit Reserve für die Rundung auf ganze MHz und den
   Versatz (`LO_SHIFT_MHZ` = 3, je Durchlauf 0, +3, −3 MHz),
4. misst je Schritt `dwell_ms` lang und mittelt die Rahmen (Leistung) bzw. nimmt das
   Maximum,
5. trägt die nutzbare Mitte jedes Ausschnitts ohne ±1,5 MHz um die Abstimmfrequenz
   (`DC_NOTCH_MHZ`: Gleichanteil/Trägerdurchschlag, gemessen bis ±1 MHz mit +0,8 dB) in das
   Raster ein. Der Versatz ist doppelt so groß wie die Ausblendung, daher ist jede Frequenz in
   mindestens zwei von drei Durchläufen gemessen (`SpectrumStitcher`, Mittel der Leistung je Ziel‑Bin) und ergänzt
   verbliebene Lücken aus den Nachbarn.

Leistungscodes werden nach `code / Schritt − 84,3` in dBFS umgerechnet; die Firmware
liefert die natürliche FFT‑Reihenfolge der Werte (I, −Q), daher liegt die Frequenz
`−fs/2 + j·fs/n` auf Code‑Index `(n/2 − j) mod n`.

Die serielle Verbindung liest in einem eigenen Thread; die Ereignisschleife blockiert nie.
Beim Beenden wird ein laufendes `SPEC` mit dem Stopp‑Byte beendet und `RELEASE` gesendet,
alles mit Zeitgrenze.

Die Grundlinie liegt je Gerät in einer eigenen Datei (`baseline_esp32_…`); als Kennung der
Verstärkung dient `(-1, gain_index, sample_rate_mhz)`.

## Speicherung

`StorageService` hängt wie die Überwachung als `sweep_handler` an der Engine und
bekommt zusätzlich alle Ereignis‑Änderungen.

- **Schreiben:** Alle Schreibvorgänge laufen nacheinander über eine Warteschlange in einem
  Hintergrund‑Thread (`asyncio.to_thread`), damit die Ereignisschleife nicht blockiert.
  Historie‑Minuten werden gesammelt und alle `history_flush_s` in einer Transaktion
  geschrieben. Ereignisse werden bei `started`/`ended` gespeichert, bei `updated` höchstens
  einmal pro Minute nur `last_seen` aktualisiert, bei `merged` wieder gelöscht.
- **Ereignisnummern** vergibt der Detektor. Beim Start wird der Zähler auf die höchste
  Nummer in der Datenbank + 1 gesetzt (`set_next_event_id`), so stimmen Live‑Anzeige und
  Datenbank überein.
- **Abfragen** warten zuerst, bis die Schreibwarteschlange leer ist. Der Verlauf ergänzt
  noch nicht geschriebene und die laufende Minute aus dem Arbeitsspeicher.
- **Schema und Migration:** `PRAGMA user_version` ist die Schemaversion. Für eine
  Änderung wird in `storage/db.py` ein neuer Eintrag in `MIGRATIONS` angehängt
  (bestehende nie ändern) und `SCHEMA_VERSION` erhöht, zum Beispiel:

  ```python
  MIGRATIONS[2] = ["ALTER TABLE events ADD COLUMN notiz TEXT"]
  SCHEMA_VERSION = 2
  ```

  Beim Öffnen werden fehlende Migrationen in einer Transaktion angewendet. Eine Datenbank
  aus einer *neueren* Version wird abgelehnt, statt sie zu beschädigen.

Tabellen: `events` (eine Zeile je Ereignis, Schnappschuss als uint8‑Blöcke wie die
Historie; Einträge aus 0.4/0.5 im float16‑Format werden an der Länge erkannt),
`history` (eine Zeile je Minute: Raster, Anzahl Sweeps, Maximum und Mittelwert als
uint8‑Blöcke mit q = (dB + 127,5)·2, 0 = keine Daten) und – ab Schema 2 (1.4.0) –
`occupancies` (eine Zeile je Dauerbelegung: Frequenzbereich, erstmals/zuletzt gesehen,
maximale/mittlere Erhebung, aktiv). Beim Öffnen werden alle Dauerbelegungen auf „nicht
aktiv“ gesetzt; sie werden aktiv, sobald die Überwachung sie wieder findet.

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

## Erweiterungspunkt 2: Detektor und Klassifizierer

Die Überwachung (`monitor.py`) hängt als `sweep_handler` an der Engine. Je Sweep

1. aktualisiert sie die **Grundlinie** (`baseline.py`): 10‑s‑Schlitze mit
   Reservoir‑Stichprobe (höchstens 64 Sweeps), daraus der Median je Bin. Über einen
   Ringpuffer (Standard 60 min = 360 Schlitze) wird das Perzentil gebildet (Standard 50 %).
   Bins mit laufendem Ereignis werden im Schlitz nicht berücksichtigt, damit ein erkannter
   Störer nicht „eingelernt“ wird. Die Grundlinie wird mit Ringpuffer in
   `data/baseline.npz` gesichert (nach der Lernphase, alle 10 min, beim Beenden) und beim
   Start übernommen, wenn Raster, Verstärkung und Zeitfenster passen.
2. gibt den Sweep nach der Lernphase an alle **Detektoren** weiter (Kontext: Raster,
   Grundlinie, Ausschlussmaske, Parameter, Verstärkung).
3. lässt Ereignisse von allen **Klassifizierern** um Vermutungen ergänzen – beim Beginn,
   laufend (höchstens einmal je Sekunde) und beim Ende. Jeder Klassifizierer liefert
   höchstens eine Vermutung, die bei jeder Prüfung neu bestimmt wird. Eine neue
   Vermutung wird einmal je Ereignis als Hinweis an die Oberfläche gemeldet.

Schnittstellen (`detectors/base.py`):

```python
class Detector(abc.ABC):
    name: str
    def on_sweep(self, sweep: Sweep, ctx: DetectorContext) -> list[EventUpdate]: ...
    def busy_mask(self, num_bins: int) -> np.ndarray: ...   # Bins mit laufendem Ereignis
    def reset(self) -> list[EventUpdate]: ...               # z. B. bei neuer Lernphase

class Classifier(abc.ABC):          # Stufe 3: Signaleinordnung
    name: str
    def classify(self, event: Event, ctx: DetectorContext) -> Guess | None: ...

# EventUpdate.kind: "started" | "updated" | "ended" | "merged"
# Guess(signal_type="Mikrowelle", confidence=0.7, detail="…") – wird als Vermutung angezeigt
```

Beispiel für einen Klassifizierer aus Stufe 3:

```python
# stoersucher/detectors/mikrowelle.py
from .base import Classifier, Guess, register_classifier

@register_classifier("mikrowelle")
class Mikrowelle(Classifier):
    def classify(self, event, ctx):
        breit = event.bandwidth_hz > 10e6
        lage = 2440e6 <= event.f_center_hz <= 2470e6
        if breit and lage and 0.3 < event.duty_cycle < 0.8:
            return Guess("Mikrowelle", 0.6, "breit um 2450 MHz, getaktet")
        return None
```

Danach in `detectors/__init__.py` importieren und in der Konfiguration
`[monitor] classifiers = ["mikrowelle"]` eintragen. Ein weiterer Detektor wird ebenso mit
`@register_detector("name")` registriert und unter `detectors` eingetragen.

### Schwellwert-Detektor (Stufe 2)

- Je Takt (0,5 s) Mittelwert je Bin über die letzten 2 s (`smoothing_s`, in Sekunden –
  auch bei langsamen Quellen, bei denen jeder Takt nur einen Sweep hat). Das glättet
  normalen WLAN‑Verkehr, während getaktete Störer (Mikrowelle) sichtbar bleiben.
- Spitze, Schnappschuss und Tastverhältnis werden je Sweep geführt. Eine neue Spur
  übernimmt die Sweeps des Glättungsfensters ab der ersten Überschreitung – sonst fehlten
  bei langsamen Quellen (ESP32 auf 5 GHz) genau die Sweeps mit dem Signal.
- Auffällig: Mittelwert > Grundlinie + `threshold_db`. In laufenden Bereichen gilt
  `threshold_db − hysteresis_db` (**Hysterese**).
- Auffällige Bins mit Lücken ≤ `merge_gap_bins` ergeben einen Bereich. Bereiche, die den
  bisherigen Gesamtbereich einer Spur überlappen (Toleranz 1 MHz), gehören zu dieser Spur.
  Wandernde Störer bleiben so ein Ereignis. Wachsen zwei laufende Ereignisse zusammen,
  geht das jüngere im älteren auf (`merged`).
- Ereignis ab `min_duration_s`. Es endet erst, wenn es länger als `gap_tolerance_s` nicht
  mehr gesehen wurde (**Lückentoleranz**).
- Je Sweep: Spitzenpegel mit Spektrum‑Schnappschuss und Tastverhältnis (Anteil der Sweeps
  mit Überschreitung bis zum letzten Auftreten).

Ausschlussbereiche (`[monitor] exclusions`) werden als Maske an die Detektoren übergeben.
Dort wird nichts gemeldet, die Grundlinie lernt aber weiter.

## Dauerbelegungen

Ein Ereignis entsteht nur, wenn der Pegel die Grundlinie übersteigt. Ein Sender, der
ständig aktiv ist und schon in der Lernphase lief, steckt in der Grundlinie und bleibt
für den Detektor unsichtbar. `occupancy.py` sucht solche Sender in der Grundlinie selbst:

1. **Lokaler Rauschboden:** 15‑%‑Perzentil der Grundlinie in einem gleitenden Fenster von
   50 MHz (an den Rändern gespiegelt). Die Welligkeit des HackRF über die 20‑MHz‑Abschnitte
   folgt dem Boden; breite Belegungen (Mikrowelle ~30 MHz) heben ihn nicht an.
2. **Erhebung** = Grundlinie − Boden; Bins über `occupancy_threshold_db` (6 dB) werden zu
   Bereichen zusammengefasst (Lücken bis 1 Bin), Ausschlussbereiche übersprungen.
   Gemessen: ungestörte Grundlinien unter 5 dB, Dauersender 25–40 dB.
3. **Verfolgung** (`OccupancyTracker`) nach jeder Neuberechnung der Grundlinie (alle 10 s,
   nur nach der Lernphase): bekannte Bereiche mit 2 dB Hysterese, Ende erst nach 3
   Durchläufen ohne Befund. Änderungen: `new`, `resumed` (bekannte Belegung taucht wieder
   auf – gleiche Nummer, „seit“ bleibt, kein Hinweis), `updated`, `ended`.
4. **Einordnung** wie bei Ereignissen: `non_eu_label`, Funkvideo über
   `detectors.funkvideo.match_video_channel` (gleiche Regel für Lage und Breite; das
   Tastverhältnis entfällt, weil eine erhöhte Grundlinie ohnehin dauerhaftes Senden
   bedeutet), überlappende Kanäle.

Die Engine lädt beim Start die bekannten Dauerbelegungen der Aufbewahrungsdauer aus der
Datenbank und übergibt sie mit der höchsten Nummer an die Überwachung. Beim Bandwechsel,
beim Neulernen und beim Beenden werden aktive Belegungen beendet und bleiben bekannt.

## Zuteilung (nicht EU)

Jedes Band nennt Zonen außerhalb der EU‑Zuteilung (`Band.non_eu`). `non_eu_label()`
prüft, ob ein Ereignis überwiegend darin liegt: Mitte in der Zone oder mindestens die
Hälfte der Bandbreite. `non_eu_sql()` formuliert dieselbe Regel als SQL‑Bedingung für
den Filter. Ein Test stellt sicher, dass beide Fassungen übereinstimmen. Die Kennzeichnung
wird aus der Frequenz berechnet, nicht gespeichert, und gilt deshalb auch für ältere
Ereignisse.

## Bänder

`bands.py` beschreibt je Band Bereich, Auflösung und passende Kanalraster. `sweep.band`
in der Konfiguration wählt ein Band; `Config.update` setzt dann Bereich und Bin‑Breite.
Ein Bandwechsel ist für die Engine eine gewöhnliche Änderung der Empfangsparameter:
Die Quelle startet neu, das neue Frequenzraster setzt Anzeige und Wasserfall zurück.
Die Überwachung sichert vor dem Wechsel die Grundlinie des alten Bands und lädt die des
neuen. Jede Grundlinie liegt in einer eigenen Datei
`baseline_<von>-<bis>_<binbreite>.npz`. Die Historie speichert das Raster je Minute; der
Verlauf filtert nach Band (`/api/history?band=…`).

Vorhanden: `2g4`, `5g` sowie die Amateurfunkbänder `13cm` (Raster `afu13`) und `6cm`
(Raster `afu6`) nach den DARC‑Bandplänen. Die Amateurfunkbänder haben keine
„nicht EU“‑Zonen; Bereiche, die sich mit `2g4` überschneiden, behalten dessen Zonen.

Neues Band: Eintrag in `BANDS` ergänzen, z. B. 868 MHz:

```python
BANDS["868"] = Band("868", "868 MHz", 863, 870, 25_000, ["srd868"], "SRD 863–870 MHz")
```

## Erweiterungspunkt 3: Kanalraster

Raster sind Daten (`ChannelPlan` mit einer Liste von `Channel`). Ein Kanal kann einen
Hinweis (`note`, erscheint in der Cursoranzeige), eine Darstellung (`style="extended"`:
nicht EU, blass/gestrichelt; zusammen mit `highlight=True` im Spektrum schraffiert) und
eine feste Spur (`lane`) haben. Die Oberfläche bietet nur Raster an, die den gemessenen
Bereich überlappen. Ein neues Raster:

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

## Zugangsschutz und Betrieb

- Die Oberfläche (`/`) ist öffentlich und enthält keine Daten. Alle Daten‑APIs und der
  WebSocket prüfen in `auth_middleware` Sitzungs‑Cookie oder API‑Token, sobald ein
  Passwort oder Token eingerichtet ist. Die Oberfläche zeigt dann ihre Anmeldemaske.
- Sitzungs‑Cookie: `<ablauf>.<HMAC-SHA256(schlüssel, ablauf + passwort_hash)>`, Schlüssel
  in `data/secret.key` (0600). Eine Passwortänderung macht alle Sitzungen ungültig, ohne
  dass serverseitig Sitzungen gespeichert werden müssen.
- CSRF‑Schutz: Cookie mit `SameSite=Strict`, dazu werden ändernde Anfragen mit fremdem
  `Origin` abgewiesen.
- Neustart (`POST /api/restart`): Die Hauptaufgabe wird abgebrochen, Engine und
  Datenbank werden geordnet beendet, dann ersetzt `os.execv` den Prozess. Unter systemd
  bleibt die PID erhalten, das Programm meldet `READY=1` erneut.
- systemd: `Type=notify`. Der Watchdog (`WatchdogSec=60`) bekommt alle 30 s `WATCHDOG=1`
  aus der Ereignisschleife. Hardwarefehler lösen bewusst keinen Dienst‑Neustart aus, die
  Quelle verbindet selbst neu.
- Beim Beenden werden offene WebSockets aktiv geschlossen. Sonst wartet aiohttp rund
  30 s, und systemd würde das Programm nach `TimeoutStopSec=20` hart beenden.
- Konfigurationsversion 2 ersetzt Klartext‑Passwort und ‑Token aus Version 1 beim Laden
  durch Hashes und speichert die Datei sofort neu.

## Robustheit im Dauerbetrieb

- **Zeitsprünge** (Raspberry Pi ohne Echtzeituhr, NTP‑Abgleich nach dem Booten): Die
  Lernphase zählt gesammelte Daten, nicht die Uhrzeit. Bei einem Rücksprung beginnen
  Wasserfallzeile, Grundlinien‑Schlitz und Auswertetakt neu, laufende Spuren werden
  beendet. Zusätzlich startet der Dienst erst nach `time-sync.target`.
- **Fehler in der Verarbeitung:** Fehler in einem `sweep_handler` werden protokolliert
  und übersprungen. Fehler außerhalb davon starten den Datenstrom nach 5 s neu, statt
  die Überwachung anzuhalten.
- **Hardware:** Fehlendes Gerät, Prozessabbruch, USB‑Fehler und ausbleibende Daten
  (Watchdog der Quelle) führen zur Neuverbindung mit Backoff (1 s bis 30 s).
- **Begrenzte Ressourcen:** Ereignisse im Arbeitsspeicher (1000), Wasserfall (600 Zeilen),
  Client‑Warteschlangen (älteste Nachricht wird verworfen), Anmelde‑Fehlversuche je Adresse,
  gespeicherte Ereignisse (`storage.max_events`), Verlauf überträgt höchstens 2000
  Ereignisrahmen.
- **Leistung:** Parser und Sweep‑Zusammensetzung brauchen ~56 µs je Sweep (1600 Zeilen/s
  bei 80 Sweeps/s). Prüfungen je Zeile laufen mit einfacher Python‑Buchführung statt
  NumPy‑Einzelaufrufen.
- **Dauerlauf:** 12 simulierte Stunden (432.000 Sweeps) durch Engine, Überwachung und
  Speicherung ohne Speicherwachstum (`tools/dauerlauf.py`).

## Sicherheit

- Kein Sendecode. Ein Test (`test_kein_sendecode_im_paket`) stellt sicher, dass
  `hackrf_transfer` nirgends im Paket vorkommt.
- `build_command()` setzt `-p 0` fest. `SweepSettings` hat kein Feld für die Antennenspeisung.
- ESP32: `check_command()` lässt nur die Befehle aus `ALLOWED_COMMANDS` durch (Abfragen,
  Abstimmen, Verstärkung, Spektrum, Freigabe). `GPIO`, `BAUD`, Rohdaten (`CAP16/20`) u. a.
  sind nicht erreichbar; Tests prüfen das. Die Funkkalibrierung des Chips selbst kann laut
  Firmware‑Doku kurz senden – das liegt außerhalb dieser Software.
