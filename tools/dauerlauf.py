"""Dauerlauf: N simulierte Stunden (Standard 12) im Schnelllauf durch Engine, Überwachung und
Speicherung. Gibt stündlich Speicherverbrauch und Zähler aus.

    .venv/bin/python tools/dauerlauf.py 12
"""
import asyncio, resource, tempfile, time, logging, gc, sys
from stoersucher import config as c
from stoersucher.engine import Engine
from stoersucher.model import SweepSettings, Sweep
from stoersucher.sources.simulator import SweepGenerator, SimulatorParams

HOURS = float(sys.argv[1]) if len(sys.argv) > 1 else 12
SPS = 10

def rss_mb():
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r / 1048576 if sys.platform == "darwin" else r / 1024  # Spitzenwert

async def main():
    d = tempfile.mkdtemp()
    cfg = c.load(None)
    cfg.update({"storage": {"data_dir": d}, "monitor": {"learning_minutes": 10}})
    e = Engine(cfg)
    await e.storage.start()
    s = SweepSettings(); axis = s.expected_axis()
    gen = SweepGenerator(axis, SimulatorParams(seed=5, interferer="microwave", interferer_on_s=120, interferer_off_s=1680), s)
    t0 = time.time() - HOURS * 3600   # in der Vergangenheit beginnen, endet „jetzt“
    n = int(HOURS * 3600 * SPS)
    wall = time.perf_counter()
    for i in range(n):
        t = t0 + i / SPS
        e._on_sweep(Sweep(t, axis, gen.generate(t), i))
        if i % (300 * SPS) == 0:            # alle 5 simulierten Minuten schreiben
            e.storage.flush_history()
            await asyncio.sleep(0)
        if i and i % (3600 * SPS) == 0:
            await e.storage.sync(); gc.collect()
            st = e.monitor.status()
            print(f"Stunde {i // (3600*SPS):2d}: max RSS {rss_mb():6.1f} MB, Ereignisse {st['events_total']:3d}, "
                  f"aktiv {st['active_events']}, Speicher-Ereignisse {len(e.monitor.events)}, "
                  f"WF-Zeilen {e.waterfall.count}, Laufzeit {time.perf_counter()-wall:5.1f} s", flush=True)
    e.monitor.stop()
    await e.storage.stop()
    from stoersucher.storage.db import Database
    db = Database(e.storage.path); stats = db.stats(); db.close()
    print(f"Fertig: {n} Sweeps in {time.perf_counter()-wall:.0f} s ({(time.perf_counter()-wall)/n*1e6:.0f} µs/Sweep inkl. Simulator)")
    print(f"DB: {stats['size_bytes']/1e6:.1f} MB, {stats['events']} Ereignisse, {stats['history_minutes']} Minuten")

logging.basicConfig(level=logging.WARNING)
asyncio.run(main())
