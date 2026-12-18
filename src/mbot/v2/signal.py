# src/mbot/v2/signal.py
"""
mbot v2 -- Kerzen buendeln und Signale finden (gemeinsam fuer Live und Backtest).

Kerzen: Bitget-1h-Kerzen werden UTC-ausgerichtet zu 8h (00/08/16), 12h (00/12) und 1d (00) gebuendelt;
eine noch nicht abgeschlossene Buendelkerze am Ende faellt weg.

Signal auf einer geschlossenen Kerze i:
  True Range_i >= 2,5 x ATR_(i-1)        (ATR = EMA14 der True Range)
  |Schluss - Eroeffnung| >= 50 % von (Hoch - Tief)
  Mittel(TR, 14) / Mittel(TR, 50) >= 0,985
  Richtung = Farbe der Kerze (gruen Long, rot Short)
  mindestens 5 Kerzen nach dem letzten Signal der Reihe, nicht in den ersten 110 Kerzen
Ausstieg: SL 1,5 x ATR_i, TP 3 x ATR_i ab dem Fuellpreis.
"""
import numpy as np
import pandas as pd

from mbot.v2 import regeln as R

AGG = {'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'}


def buendeln(h1: pd.DataFrame, tf: str) -> pd.DataFrame:
    """1h-Kerzen (Index = Kerzenbeginn UTC) -> tf-Kerzen; nur vollstaendig abgeschlossene."""
    if h1.empty:
        return h1.copy()
    regel = R.TF_REGEL[tf]
    r = h1.resample(regel, label='left', closed='left').agg(AGG).dropna()
    if len(r) and r.index[-1] + pd.Timedelta(regel) > h1.index[-1] + pd.Timedelta(hours=1):
        r = r.iloc[:-1]
    return r


def kennzahlen(df: pd.DataFrame):
    """ATR (EMA14 der True Range), Spanne/ATR der Vorkerze, Koerperanteil, ATR14/ATR50, Richtung."""
    O, H, L, C = (df[x].values.astype(float) for x in ('open', 'high', 'low', 'close'))
    pc = np.r_[C[0], C[:-1]]
    tr = np.maximum(H - L, np.maximum(np.abs(H - pc), np.abs(L - pc)))
    atr = pd.Series(tr).ewm(span=R.ATR_SPAN, adjust=False).mean().values
    trs = pd.Series(tr)
    aw = (trs.rolling(14).mean() / trs.rolling(50).mean()).values
    with np.errstate(divide='ignore', invalid='ignore'):
        anteil = np.abs(C - O) / np.where(H > L, H - L, np.nan)
        gross = tr / np.r_[np.nan, atr[:-1]]
    seite = np.sign(C - O).astype(np.int32)
    return atr, gross, anteil, aw, seite


def v2_signale(df: pd.DataFrame, tf: str) -> list:
    """Alle Signale einer Kerzenreihe (alle Kerzen gelten als geschlossen).
    Rueckgabe: Liste von dicts (zeit = Kerzenbeginn, zeit_schluss, seite +1/-1, ref = Schluss, atr, gross)."""
    if len(df) <= R.AUFWAERM:
        return []
    atr, gross, anteil, aw, seite = kennzahlen(df)
    with np.errstate(invalid='ignore'):
        m = (gross >= R.K_SPANNE) & (anteil >= R.KOERPER_MIN) & (aw >= R.ATR_VERH_MIN) & (seite != 0)
    m[:R.AUFWAERM] = False
    C = df['close'].values.astype(float)
    dauer = pd.Timedelta(hours=R.TF_STUNDEN[tf])
    out, letzte = [], -10
    for i in np.nonzero(m)[0]:
        if i - letzte >= R.ABSTAND_MIN:
            letzte = i
            z = df.index[i]
            out.append(dict(tf=tf, zeit=z, zeit_schluss=z + dauer, seite=int(seite[i]), ref=float(C[i]),
                            atr=float(atr[i]), gross=float(gross[i])))
    return out
