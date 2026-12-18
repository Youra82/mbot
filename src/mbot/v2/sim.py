# src/mbot/v2/sim.py
"""
mbot v2 -- live-genaue Simulation (Backtest und Tagesvergleich).

Mechanik am echten mbot-Bitget-Konto gemessen (18.12.2026, 83 Positionen, forschung/mbot_livegenau_2026_12):
- Einstieg: Market-Order ~60 s nach Kerzenschluss, Fuellpreis = Schluss x (1 + Seite x 0,03 %).
- SL/TP ab Fuellpreis; Trigger-Market; Ausfuehrung SL 0,03 %, TP 0,01 % schlechter.
- Gebuehr 0,06 % je Seite. Isolated: Liquidation, wenn der Kurs (1/Hebel - 0,5 %) gegen die Position laeuft
  (liegt sie vor dem SL, endet der Trade dort; Verlust = ganze Margin + Eroeffnungsgebuehr).
- Groesse, Reihenfolge, je Coin eine Position, max. 20: aus regeln.py (dieselben Funktionen wie live).
Geprueft: Kontoverlauf 21.09.-18.12.2026 echt 52,1 -> 67,9 USDT, Simulation -> 64,3; je Trade 96 % gleiche
Ausstiegsart. Feinkerzen fuer den Ausstieg: 1h (Verlust zuerst, wenn SL und TP in derselben Kerze liegen).
"""
import numpy as np
import pandas as pd

from mbot.v2 import regeln as R
from mbot.v2.signal import buendeln, v2_signale

EIN_SLIP, SL_SLIP, TP_SLIP, GEBUEHR, MMR = 0.0003, 0.0003, 0.0001, 0.0006, 0.005
VERZOEGERUNG = pd.Timedelta(seconds=60)


def ausstieg(fH, fL, fO, start, seite, fill, sl_abstand, tp_abstand, hebel):
    """Erster Treffer von SL / TP / Liquidation auf Feinkerzen ab Index start.
    Rueckgabe (j, Ausstiegspreis, art) mit art 1 SL, 2 TP, 3 Liquidation, 0 noch offen."""
    sl, tp = fill - seite * sl_abstand, fill + seite * tp_abstand
    liq_ab = fill * (1.0 / hebel - MMR)
    stop_liq = liq_ab < sl_abstand
    stopp = fill - seite * liq_ab if stop_liq else sl
    bank = fill * (1 - seite / hebel)
    for j in range(start, len(fH)):
        o, h, l = fO[j], fH[j], fL[j]
        adv = l if seite > 0 else h
        fav = h if seite > 0 else l
        if (adv <= stopp) if seite > 0 else (adv >= stopp):
            if stop_liq:
                return j, bank, 3
            px = o if ((o < sl) if seite > 0 else (o > sl)) else sl
            return j, px * (1 - seite * SL_SLIP), 1
        if (fav >= tp) if seite > 0 else (fav <= tp):
            px = o if ((o > tp) if seite > 0 else (o < tp)) else tp
            return j, px * (1 - seite * TP_SLIP), 2
    return -1, float('nan'), 0


def trades_fuer_coin(coin: str, h1: pd.DataFrame, hebel: int, von=None, bis=None) -> list:
    """Alle Signal-Trades eines Coins (alle Timeframes) mit Ausstieg auf den 1h-Kerzen.
    Ohne Sperre je Reihe: welche Trades wirklich eroeffnet werden, entscheidet konto()."""
    if h1.empty:
        return []
    ix = h1.index.values.astype('datetime64[ns]').astype(np.int64)
    fH, fL, fO = (h1[x].values.astype(float) for x in ('high', 'low', 'open'))
    stunde = 3600 * 10**9
    out = []
    for tf in R.TIMEFRAMES:
        for s in v2_signale(buendeln(h1, tf), tf):
            if von is not None and s['zeit_schluss'] <= von:
                continue
            if bis is not None and s['zeit_schluss'] > bis:
                continue
            t_in = s['zeit_schluss'] + VERZOEGERUNG
            fill = s['ref'] * (1 + s['seite'] * EIN_SLIP)
            sld, tpd = R.SL_ATR * s['atr'], R.TP_ATR * s['atr']
            if sld <= 0:
                continue
            st = max(int(np.searchsorted(ix, t_in.value, side='right')) - 1, 0)
            j, px, art = ausstieg(fH, fL, fO, st, s['seite'], fill, sld, tpd, hebel)
            t_out = pd.Timestamp(int(ix[j]) + stunde, tz='UTC') if art else None
            if art == 3:
                px = fill * (1 - s['seite'] / hebel)
            out.append(dict(s, coin=coin, t_in=t_in, t_out=t_out, fill=fill, sl_abstand=sld, tp_abstand=tpd,
                            exit=px if art else None, art=art, hebel=hebel))
    return out


def konto(trades: list, start: float, kontrakt_info: dict, belegt=(), einzahlungen=()):
    """Kontosimulation wie live: freies Guthaben, Groesse aus regeln.groesse, je Coin eine Position,
    hoechstens MAX_POSITIONEN, gleichzeitige Signale in regeln.reihenfolge.

    trades        aus trades_fuer_coin (beliebig viele Coins)
    kontrakt_info {coin: (mengen_stellen, min_menge)}
    belegt        [(coin, von, bis|None)] Positionen, die schon vor Beginn offen waren (Coin gesperrt)
    einzahlungen  [(zeit, betrag)]
    Rueckgabe (kurve: pd.Series, ausgefuehrt: list, gruende: dict). Noch offene Trades zaehlen als belegt
    bis zum Ende, ohne Ergebnis."""
    tr = R.reihenfolge([t for t in trades])
    ev = [(t['t_in'], 1, i) for i, t in enumerate(tr)] + [(t['t_out'], 0, i) for i, t in enumerate(tr) if t['art']]
    ev += [(a, -1, b) for a, b in einzahlungen]
    ev.sort(key=lambda e: (e[0], e[1], e[2] if e[1] != -1 else 0))
    w, offen, coins, mg = float(start), {}, {}, 0.0
    t0 = tr[0]['t_in'] if tr else pd.Timestamp.now(tz='UTC')
    kurve, done = [(t0, w)], []
    gruende = {'Coin belegt': 0, 'max. Positionen': 0}
    for ts, art, i in ev:
        if art == -1:
            w += i
            kurve.append((ts, w))
            continue
        t = tr[i]
        if art == 1:
            if t['coin'] in coins or any(c == t['coin'] and a <= ts and (b is None or ts < b) for c, a, b in belegt):
                gruende['Coin belegt'] += 1
                continue
            n_offen = len(offen) + sum(1 for c, a, b in belegt if a <= ts and (b is None or ts < b))
            if n_offen >= R.MAX_POSITIONEN:
                gruende['max. Positionen'] += 1
                continue
            vp, mn = kontrakt_info.get(t['coin'], (4, 0.0))
            k, grund = R.groesse(w - mg, t['ref'], t['seite'], t['sl_abstand'], mn, vp, t['hebel'])
            if grund:
                gruende[grund] = gruende.get(grund, 0) + 1
                continue
            m = k * t['fill'] / t['hebel']
            offen[i] = (k, m)
            coins[t['coin']] = i
            mg += m
            if not t['art']:
                done.append({**t, 'k': k, 'pnl': None})
        elif i in offen:
            k, m = offen.pop(i)
            coins.pop(t['coin'], None)
            mg -= m
            if t['art'] == 3:
                p = -m - k * t['fill'] * GEBUEHR
            else:
                p = k * (t['exit'] - t['fill']) * t['seite'] - k * (t['fill'] + t['exit']) * GEBUEHR
            w = max(w + p, 0.0)
            done.append({**t, 'k': k, 'pnl': p})
            kurve.append((ts, w))
    s = pd.Series([v for _, v in kurve], index=[a for a, _ in kurve])
    return s[~s.index.duplicated(keep='last')], sorted(done, key=lambda d: d['t_in']), gruende


def backtest(h1_je_coin: dict, kontrakt_info: dict, max_hebel: dict, von, bis, start=100.0, belegt=(),
             einzahlungen=()):
    """Kompletter v2-Backtest: Signale aller Coins/Timeframes mit Kerzenschluss in (von, bis], Ausstieg live-genau,
    Konto wie live. h1_je_coin {coin: 1h-DataFrame} muss genug Vorlauf vor 'von' haben (ATR, 110 Kerzen)."""
    alle = []
    for coin, h1 in h1_je_coin.items():
        alle += trades_fuer_coin(coin, h1, R.hebel_fuer(max_hebel.get(coin)), von, bis)
    return konto(alle, start, kontrakt_info, belegt, einzahlungen)
