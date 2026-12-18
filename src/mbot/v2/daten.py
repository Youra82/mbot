# src/mbot/v2/daten.py
"""
mbot v2 -- Kerzenspeicher: Bitget-1h-Kerzen je Coin (oeffentliche Daten, kein Schluessel).

Live, Backtest und Tagesvergleich lesen dieselben Dateien: artifacts/cache/kerzen_1h/<COIN>.npz
(reine numpy-Arrays ohne Pickle -> unabhaengig von numpy-/pandas-Version; Index = Kerzenbeginn UTC,
Spalten open/high/low/close/volume). Nur abgeschlossene Kerzen werden gespeichert.
Beim ersten Lauf werden HISTORIE_TAGE geladen, danach nur noch die neuen Kerzen.
"""
import logging
import os
import time

import ccxt
import numpy as np
import pandas as pd

from mbot.v2 import regeln as R

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
CACHE_DIR = os.path.join(PROJECT_ROOT, 'artifacts', 'cache', 'kerzen_1h')
HISTORIE_TAGE = 600          # Vorlauf: 1d-Signale brauchen 110 Kerzen + ATR; 600 Tage = Backtest ab Jahresbeginn moeglich
STUNDE_MS = 3600 * 1000
SPALTEN = ['open', 'high', 'low', 'close', 'volume']
log = logging.getLogger(__name__)


def oeffentliche_boerse():
    return ccxt.bitget({'options': {'defaultType': 'swap'}, 'enableRateLimit': True})


def _pfad(coin, cache_dir=CACHE_DIR):
    return os.path.join(cache_dir, f'{coin}.npz')


def lesen(coin: str, cache_dir: str = CACHE_DIR) -> pd.DataFrame:
    p = _pfad(coin, cache_dir)
    if not os.path.exists(p):
        return pd.DataFrame(columns=SPALTEN)
    with np.load(p, allow_pickle=False) as z:
        idx = pd.to_datetime(z['zeit_ms'], unit='ms', utc=True)
        return pd.DataFrame(z['ohlcv'], index=idx, columns=SPALTEN)


def _schreiben(coin, df, cache_dir=CACHE_DIR):
    os.makedirs(cache_dir, exist_ok=True)
    tmp = _pfad(coin, cache_dir) + '.tmp.npz'
    zeit_ms = (df.index.values.astype('datetime64[ms]').astype(np.int64))
    np.savez(tmp, zeit_ms=zeit_ms, ohlcv=df[SPALTEN].to_numpy(dtype=np.float64))
    os.replace(tmp, _pfad(coin, cache_dir))


def _abrufen(ex, coin, seit_ms, jetzt_ms):
    """1h-Kerzen ab seit_ms bis zur letzten ABGESCHLOSSENEN Kerze (ueberlappend paginiert)."""
    rows, since, letzte, fehler = [], seit_ms, None, 0
    while since < jetzt_ms:
        try:
            o = ex.fetch_ohlcv(R.symbol(coin), '1h', since, 200)
        except ccxt.NetworkError as e:
            fehler += 1
            if fehler > 5:
                raise
            log.warning(f'Kerzen {coin}: {type(e).__name__} -- Versuch {fehler}/5')
            time.sleep(2 * fehler)
            continue
        fehler = 0
        o = [c for c in o if letzte is None or c[0] > letzte]
        if not o:
            if letzte is None:                      # vor der Bitget-Listung: leer -> Fenster weiterschieben
                since += 200 * STUNDE_MS
                continue
            break
        rows += o
        letzte = o[-1][0]
        since = letzte
    rows = [r for r in rows if r[0] + STUNDE_MS <= jetzt_ms]          # laufende Kerze weg
    df = pd.DataFrame(rows, columns=['ts', 'open', 'high', 'low', 'close', 'volume'])
    df.index = pd.to_datetime(df.pop('ts'), unit='ms', utc=True)
    return df.astype(float)


def aktualisieren(coin: str, ex=None, jetzt_ms: int | None = None, cache_dir: str = CACHE_DIR) -> pd.DataFrame:
    """Neue abgeschlossene 1h-Kerzen holen und speichern; gibt die ganze Reihe zurueck."""
    ex = ex or oeffentliche_boerse()
    jetzt_ms = jetzt_ms or ex.milliseconds()
    alt = lesen(coin, cache_dir)
    if len(alt):
        seit = int(alt.index[-1].value // 10**6)                         # letzte Kerze ueberlappend neu holen
    else:
        seit = jetzt_ms - HISTORIE_TAGE * 24 * STUNDE_MS
    neu = _abrufen(ex, coin, seit, jetzt_ms)
    df = pd.concat([alt, neu]) if len(alt) else neu
    df = df[~df.index.duplicated(keep='last')].sort_index()
    grenze = pd.Timestamp(jetzt_ms, unit='ms', tz='UTC') - pd.Timedelta(days=HISTORIE_TAGE + 30)
    df = df[df.index >= grenze]
    _schreiben(coin, df, cache_dir)
    return df


def alle_aktualisieren(coins=R.COINS, ex=None, jetzt_ms=None, cache_dir=CACHE_DIR) -> dict:
    """{coin: 1h-DataFrame}; ein Coin mit Abruffehler wird mit seinem alten Stand geliefert und gemeldet."""
    ex = ex or oeffentliche_boerse()
    out, fehler = {}, []
    for c in coins:
        try:
            out[c] = aktualisieren(c, ex, jetzt_ms, cache_dir)
        except Exception as e:
            fehler.append(c)
            log.error(f'Kerzen {c} nicht aktualisiert: {e}')
            out[c] = lesen(c, cache_dir)
    if fehler:
        log.error(f'Kerzen-Abruf fehlgeschlagen fuer: {", ".join(fehler)}')
    return out
