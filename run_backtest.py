#!/usr/bin/env python3
"""
mbot v2 -- Backtest mit derselben Logik wie live (src/mbot/v2: regeln, signal, sim).

  python3 run_backtest.py                              letzte 90 Tage, Start 100 USDT, Kerzen aus dem Cache
  python3 run_backtest.py --von 2026-01-01 --start 100
  python3 run_backtest.py --von 2026-01-01 --bis 2026-06-30
  python3 run_backtest.py --daten <Ordner>             1h-Kerzen <COIN>_1h.parquet statt Cache (z. B. Forschungsdaten)

Der Cache (artifacts/cache/kerzen_1h) haelt ca. 600 Tage; fuer laengere Zeitraeume --daten verwenden.
Kontraktdaten (Mengenstellen, Mindestmenge, Hoechsthebel) kommen oeffentlich von Bitget.
"""
import argparse
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(PROJECT_ROOT, 'src'))

import pandas as pd

from mbot.v2 import daten, regeln as R, sim


def main():
    ap = argparse.ArgumentParser(description='mbot v2 Backtest (live-genau)')
    ap.add_argument('--von', help='Signale mit Kerzenschluss ab (UTC, JJJJ-MM-TT)')
    ap.add_argument('--bis', help='bis einschliesslich (UTC, JJJJ-MM-TT), sonst heute')
    ap.add_argument('--start', type=float, default=100.0, help='Startkapital USDT')
    ap.add_argument('--daten', help='Ordner mit <COIN>_1h.parquet statt Cache')
    ap.add_argument('--ohne-update', action='store_true', help='Cache nicht aktualisieren')
    a = ap.parse_args()

    jetzt = pd.Timestamp.now(tz='UTC')
    von = pd.Timestamp(a.von, tz='UTC') if a.von else jetzt.normalize() - pd.Timedelta(days=90)
    bis = pd.Timestamp(a.bis, tz='UTC') + pd.Timedelta(days=1) if a.bis else jetzt
    pub = daten.oeffentliche_boerse()
    pub.load_markets()
    ki, mh = {}, {}
    for c in R.COINS:
        info = (pub.markets.get(R.symbol(c)) or {}).get('info') or {}
        if info:
            ki[c] = (int(info['volumePlace']), float(info['minTradeNum']))
            mh[c] = info.get('maxLever')
    if a.daten:
        h1 = {c: pd.read_parquet(os.path.join(a.daten, f'{c}_1h.parquet')) for c in R.COINS
              if os.path.exists(os.path.join(a.daten, f'{c}_1h.parquet'))}
    elif a.ohne_update:
        h1 = {c: daten.lesen(c) for c in R.COINS}
    else:
        print('Aktualisiere 1h-Kerzen (Bitget, oeffentlich) ...', flush=True)
        h1 = daten.alle_aktualisieren(R.COINS, ex=pub)
    kurve, done, gruende = sim.backtest(h1, ki, mh, von - pd.Timedelta(seconds=1), bis, start=a.start)
    zu = [d for d in done if d['pnl'] is not None]
    eq = kurve.values
    dd = float((1 - eq / pd.Series(eq).cummax().values).max() * 100) if len(eq) else 0.0
    gew = sum(1 for d in zu if d['pnl'] > 0)
    print(f"\nmbot v2 Backtest {von:%d.%m.%Y} – {min(bis, jetzt):%d.%m.%Y} | Start {a.start:.2f} USDT")
    print(f"Ende {eq[-1]:.2f} USDT ({(eq[-1] / a.start - 1) * 100:+.1f} %) | max. Rückgang {dd:.1f} %")
    print(f"Trades {len(zu)} geschlossen (+{len(done) - len(zu)} offen) | Gewinner {gew} "
          f"({gew / max(1, len(zu)) * 100:.0f} %) | TP {sum(d['art'] == 2 for d in zu)} | SL {sum(d['art'] == 1 for d in zu)} "
          f"| Liquidation {sum(d['art'] == 3 for d in zu)}")
    print("Nicht eröffnet: " + ', '.join(f"{k} {v}" for k, v in gruende.items() if v))
    jahre = {}
    for d in zu:
        jahre.setdefault(d['t_in'].year, []).append(d['pnl'])
    for j, p in sorted(jahre.items()):
        print(f"  {j}: {len(p)} Trades, Summe {sum(p):+.2f} USDT")


if __name__ == '__main__':
    main()
