# src/mbot/v2/handel.py
"""
mbot v2 -- Live-Handel (Echtgeld und Papier-Zwilling, dieselbe Logik).

Ein Lauf (master_runner, alle 15 Minuten):
  1. positionen_pruefen: geschlossene Positionen austragen (Telegram), offene auf SL/TP pruefen und fehlende
     Schutz-Orders aus dem Tracker neu setzen.
  2. signale_handeln: nur direkt nach einem Kerzenschluss (00/08/12/16 UTC, hoechstens MAX_VERSPAETUNG spaeter):
     1h-Kerzen aller 69 Coins aktualisieren, Signale der faelligen Timeframes auf der eben geschlossenen Kerze
     suchen, in regeln.reihenfolge handeln (je Coin eine Position, max. 20, Groesse aus regeln.groesse mit
     dem freien Guthaben), SL/TP ab dem echten Fuellpreis.
"""
import json
import logging
import os
import time
from datetime import datetime, timezone

import pandas as pd

from mbot.utils.telegram import send_message
from mbot.v2 import chart, daten, regeln as R
from mbot.v2.signal import buendeln, v2_signale

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
MAX_VERSPAETUNG = pd.Timedelta(minutes=20)   # spaeter nach Kerzenschluss wird nicht mehr eingestiegen
WARTE_NACH_SCHLUSS = 20                       # Sekunden nach Kerzenschluss, bevor Kerzen geholt werden
GRENZ_STUNDEN = (0, 8, 12, 16)


# ------------------------------------------------------------------ Tracker
def tracker_dir(zwilling: bool) -> str:
    return os.path.join(PROJECT_ROOT, 'artifacts', 'tracker_zwilling' if zwilling else 'tracker')


def _lies(pfad, leer):
    try:
        with open(pfad, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return leer


def _schreib(pfad, daten_):
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    tmp = pfad + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(daten_, f, indent=2, ensure_ascii=False)
    os.replace(tmp, pfad)


def positionen_lesen(zwilling=False) -> list:
    return _lies(os.path.join(tracker_dir(zwilling), 'positionen.json'), [])


def positionen_schreiben(pos: list, zwilling=False):
    _schreib(os.path.join(tracker_dir(zwilling), 'positionen.json'), pos)


def zustand_lesen(zwilling=False) -> dict:
    return _lies(os.path.join(tracker_dir(zwilling), 'zustand.json'), {})


def zustand_schreiben(z: dict, zwilling=False):
    _schreib(os.path.join(tracker_dir(zwilling), 'zustand.json'), z)


# ------------------------------------------------------------------ Zeit
def letzte_grenze(jetzt: pd.Timestamp) -> pd.Timestamp:
    """Letzter Kerzenschluss eines v2-Timeframes (00/08/12/16 UTC) <= jetzt."""
    t = jetzt.floor('h')
    while t.hour not in GRENZ_STUNDEN:
        t -= pd.Timedelta(hours=1)
    return t


def kerzenschluss_offen(zwilling=False, jetzt=None) -> bool:
    """Steht ein noch nicht behandelter Kerzenschluss an, bei dem ein Einstieg noch erlaubt ist
    (hoechstens MAX_VERSPAETUNG her)? Dann darf der Zwilling auch waehrend einer Optimierung laufen,
    sonst verpasst er den Schluss (00:00 UTC liegt mitten in den naechtlichen Optimierungen)."""
    jetzt = jetzt if jetzt is not None else pd.Timestamp.now(tz='UTC')
    grenze = letzte_grenze(jetzt)
    z = zustand_lesen(zwilling)
    if z.get('letzte_grenze') and pd.Timestamp(z['letzte_grenze']) >= grenze:
        return False
    return jetzt - grenze <= MAX_VERSPAETUNG


def faellige_tfs(grenze: pd.Timestamp) -> list:
    """Timeframes, deren Kerze zu dieser Grenze schliesst (in Vorrang-Reihenfolge)."""
    return [tf for tf in R.TIMEFRAMES if grenze.hour % R.TF_STUNDEN[tf] == 0]


def _tg(tg, msg):
    if tg and tg.get('bot_token') and tg.get('chat_id'):
        send_message(tg.get('bot_token'), tg.get('chat_id'), msg)


def _seite_txt(seite):
    return 'long' if seite > 0 else 'short'


# ------------------------------------------------------------------ 1. Positionen pruefen
def positionen_pruefen(ex, tg: dict, log: logging.Logger, zwilling=False):
    z0 = zustand_lesen(zwilling)
    if 'v2_start' not in z0:                       # erster Lauf von v2: ab hier bewertet der Tagesabgleich
        z0['v2_start'] = pd.Timestamp.now(tz='UTC').isoformat()
        zustand_schreiben(z0, zwilling)
        log.info(f"mbot v2 gestartet ({z0['v2_start']}).")
    offen = {R.coin_von(p['symbol']): p for p in ex.fetch_all_positions()}     # wirft bei API-Fehler
    tracker = positionen_lesen(zwilling)
    bleiben = []
    for t in tracker:
        p = offen.get(t['coin'])
        if p is None or p.get('side') != t['seite_txt']:
            _geschlossen(ex, t, tg, log)
            continue
        bleiben.append(t)
        _schutz_pruefen(ex, t, p, tg, log)
    if len(bleiben) != len(tracker):
        positionen_schreiben(bleiben, zwilling)
    fremd = [c for c in offen if c not in {t['coin'] for t in bleiben}]
    if fremd:
        z = zustand_lesen(zwilling)
        gemeldet = set(z.get('fremd_gemeldet', []))
        neu = [c for c in fremd if c not in gemeldet]
        log.warning(f"Offene Positionen ohne v2-Tracker (werden nicht angefasst, Coin gesperrt): {', '.join(fremd)}")
        if neu:
            _tg(tg, f"⚠️ mbot: Position(en) ohne v2-Tracker: {', '.join(neu)}\n"
                    f"Werden nicht angefasst, zaehlen aber als belegt (je Coin eine Position, max. {R.MAX_POSITIONEN}).")
        z['fremd_gemeldet'] = sorted(set(fremd))
        zustand_schreiben(z, zwilling)
    return offen


def _geschlossen(ex, t, tg, log):
    log.info(f"{t['coin']} {t['tf']} {t['seite_txt']}: Position geschlossen -> Schutz-Orders aufraeumen.")
    try:
        ex.cancel_all_orders_for_symbol(t['symbol'])
    except Exception as e:
        log.error(f"{t['coin']}: Orders nicht storniert: {e}")
    seit = int(pd.Timestamp(t['eroeffnet']).value // 10**6)
    erg = ex.letzte_geschlossene(t['symbol'], seit)
    zeile = ''
    if erg:
        art = 'TP' if (erg['exit'] - t['tp']) * t['seite'] >= -abs(t['tp']) * 0.002 else \
            ('SL' if (erg['exit'] - t['sl']) * t['seite'] <= abs(t['sl']) * 0.002 else 'Ausstieg')
        zeile = f"\n{art} @ {erg['exit']:.6g} | Ergebnis {erg['pnl']:+.2f} USDT"
    log.info(f"{t['coin']} geschlossen{zeile.replace(chr(10), ' ')}")
    _tg(tg, f"✅ mbot v2 GESCHLOSSEN: {t['coin']} {t['tf']} {t['seite_txt'].upper()}\n"
            f"Entry {t['entry']:.6g} | SL {t['sl']:.6g} | TP {t['tp']:.6g}{zeile}")


def _schutz_pruefen(ex, t, p, tg, log):
    """Fehlen SL oder TP an der Boerse, werden sie aus dem Tracker neu gesetzt; liegt der Kurs schon
    jenseits, wird geschlossen (wie die Simulation es getan haette)."""
    try:
        trig = ex.fetch_open_trigger_orders(t['symbol'])
    except Exception as e:
        log.error(f"{t['coin']}: Trigger-Orders nicht abrufbar ({e}) - keine Aktion.")
        return
    preise = [float(o.get('triggerPrice') or o.get('stopPrice') or 0) for o in trig
              if not ((o.get('info') or {}).get('posSide') and (o.get('info') or {}).get('posSide') != t['seite_txt'])]
    tol = lambda a, b: abs(a - b) <= abs(b) * 1e-3
    hat_sl = any(tol(x, t['sl']) for x in preise)
    hat_tp = any(tol(x, t['tp']) for x in preise)
    if hat_sl and hat_tp:
        return
    fehlt = ' + '.join(n for n, ok in (('SL', hat_sl), ('TP', hat_tp)) if not ok)
    mark = float(p.get('markPrice') or (p.get('info') or {}).get('markPrice') or t['entry'])
    s = t['seite']
    sl_weg = (mark - t['sl']) * s <= 0
    tp_weg = (mark - t['tp']) * s >= 0
    log.warning(f"{t['coin']}: Position ohne {fehlt} (Mark {mark:.6g}).")
    if (not hat_sl and sl_weg) or (not hat_tp and tp_weg):
        ex.cancel_all_orders_for_symbol(t['symbol'])
        ex.close_position(t['symbol'])
        _tg(tg, f"🛠️ mbot v2 {t['coin']}: {fehlt} fehlte, Kurs {mark:.6g} schon jenseits -> Position geschlossen.")
        return
    schliess = 'sell' if s > 0 else 'buy'
    gesetzt = []
    if not hat_sl:
        ex.place_trigger_market_order(t['symbol'], schliess, t['kontrakte'], t['sl'], reduce=True)
        gesetzt.append(f"SL @ {t['sl']:.6g}")
    if not hat_tp:
        ex.place_trigger_market_order(t['symbol'], schliess, t['kontrakte'], t['tp'], reduce=True)
        gesetzt.append(f"TP @ {t['tp']:.6g}")
    _tg(tg, f"🛠️ mbot v2 {t['coin']}: {fehlt} fehlte -> neu gesetzt: {', '.join(gesetzt)}")


# ------------------------------------------------------------------ 2. Signale handeln
def signale_finden(h1_je_coin: dict, grenze: pd.Timestamp) -> list:
    """Alle v2-Signale, deren Kerze genau zu 'grenze' schliesst, in Handelsreihenfolge."""
    out = []
    for coin, h1 in h1_je_coin.items():
        if h1 is None or h1.empty:
            continue
        for tf in faellige_tfs(grenze):
            for s in v2_signale(buendeln(h1, tf), tf)[-1:]:
                if s['zeit_schluss'] == grenze:
                    out.append(dict(s, coin=coin))
    return R.reihenfolge(out)


def signale_handeln(ex, tg: dict, log: logging.Logger, zwilling=False, jetzt=None, schlafen=time.sleep,
                    uhr=None):
    """uhr: liefert die aktuelle Zeit nach dem Kerzen-Nachladen (Standard: echte Uhr; Tests mit festem jetzt: keine)."""
    jetzt_jetzt = uhr if uhr is not None else (None if jetzt is not None else (lambda: pd.Timestamp.now(tz='UTC')))
    jetzt = jetzt or pd.Timestamp.now(tz='UTC')
    grenze = letzte_grenze(jetzt)
    z = zustand_lesen(zwilling)
    if z.get('letzte_grenze') and pd.Timestamp(z['letzte_grenze']) >= grenze:
        return None
    if jetzt - grenze > MAX_VERSPAETUNG:
        log.warning(f"Kerzenschluss {grenze:%d.%m. %H:%M} UTC verpasst ({(jetzt - grenze).total_seconds() / 60:.0f} min "
                    f"spaeter) -- kein spaeter Einstieg.")
        _tg(tg, f"⚠️ mbot v2: Kerzenschluss {grenze:%d.%m. %H:%M} UTC verpasst, keine Einstiege fuer diese Kerze.")
        z['letzte_grenze'] = grenze.isoformat()
        zustand_schreiben(z, zwilling)
        return None
    warte = (grenze + pd.Timedelta(seconds=WARTE_NACH_SCHLUSS) - jetzt).total_seconds()
    if warte > 0:
        schlafen(warte)
    jetzt_ms = int(max(jetzt, grenze + pd.Timedelta(seconds=WARTE_NACH_SCHLUSS)).value // 10**6)
    h1 = daten.alle_aktualisieren(R.COINS, jetzt_ms=jetzt_ms)
    veraltet = [c for c, d in h1.items() if d.empty or d.index[-1] + pd.Timedelta(hours=1) < grenze]
    if veraltet:
        log.error(f"Kerzen bis {grenze:%H:%M} fehlen fuer: {', '.join(veraltet)} (kein Signal moeglich)")
    sig = signale_finden(h1, grenze)
    nach_laden = jetzt_jetzt() if jetzt_jetzt else None
    if nach_laden is not None and nach_laden - grenze > MAX_VERSPAETUNG:   # Nachladen dauerte zu lange
        log.warning(f"Kerzen fuer {grenze:%d.%m. %H:%M} UTC erst {(nach_laden - grenze).total_seconds() / 60:.0f} min "
                    f"nach Schluss geladen -- {len(sig)} Signal(e) nicht gehandelt (kein spaeter Einstieg).")
        _tg(tg, f"⚠️ mbot v2: Kerzen fuer {grenze:%d.%m. %H:%M} UTC zu spaet geladen, {len(sig)} Signal(e) nicht gehandelt.")
        z = zustand_lesen(zwilling)
        z['letzte_grenze'] = grenze.isoformat()
        z['letzter_scan'] = dict(zeit=nach_laden.isoformat(), signale=len(sig), eroeffnet=0, zu_spaet=True)
        zustand_schreiben(z, zwilling)
        return []
    log.info(f"Kerzenschluss {grenze:%d.%m. %H:%M} UTC | Timeframes {', '.join(faellige_tfs(grenze))} | "
             f"{len(sig)} Signal(e)")
    ergebnis = [_einstieg(ex, s, tg, log, zwilling, h1.get(s['coin'])) for s in sig]
    z = zustand_lesen(zwilling)
    z['letzte_grenze'] = grenze.isoformat()
    z['letzter_scan'] = dict(zeit=pd.Timestamp.now(tz='UTC').isoformat(), signale=len(sig),
                             eroeffnet=sum(1 for e in ergebnis if e == 'eroeffnet'))
    zustand_schreiben(z, zwilling)
    return ergebnis


def _einstieg(ex, s, tg, log, zwilling, h1=None):
    coin, sym, seite = s['coin'], R.symbol(s['coin']), s['seite']
    name = f"{coin} {s['tf']} {_seite_txt(seite)}"
    offen = {R.coin_von(p['symbol']) for p in ex.fetch_all_positions()}
    if coin in offen or any(t['coin'] == coin for t in positionen_lesen(zwilling)):
        log.info(f"{name}: Coin hat schon eine Position -> uebersprungen.")
        return 'coin belegt'
    if len(offen) >= R.MAX_POSITIONEN:
        log.info(f"{name}: {R.MAX_POSITIONEN} Positionen offen -> uebersprungen.")
        return 'max. positionen'
    vp, mn, max_hebel = ex.markt_info(sym)
    hebel = R.hebel_fuer(max_hebel)
    sl_abstand, tp_abstand = R.SL_ATR * s['atr'], R.TP_ATR * s['atr']
    frei = ex.fetch_balance_usdt()
    k, grund = R.groesse(frei, s['ref'], seite, sl_abstand, mn, vp, hebel)
    if grund:
        log.info(f"{name}: {grund} (frei {frei:.2f} USDT).")
        return grund
    ex.cancel_all_orders_for_symbol(sym)                      # liegen gebliebene Trigger des Coins weg
    ex.set_margin_mode(sym, R.MARGIN_MODUS)
    if not ex.set_leverage(sym, hebel, R.MARGIN_MODUS):
        log.error(f"{name}: Hebel {hebel}x nicht gesetzt -> kein Trade.")
        _tg(tg, f"❌ mbot v2 {name}: Hebel {hebel}x liess sich nicht setzen, Signal nicht gehandelt.")
        return 'hebel'
    log.info(f"{name}: Einstieg {k} Kontrakte | frei {frei:.2f} USDT | Hebel {hebel}x | Risiko {R.RISIKO_PCT} % | "
             f"Signal Schluss {s['ref']:.6g}, ATR {s['atr']:.6g}, Spanne {s['gross']:.2f} ATR")
    try:
        ex.place_market_order(sym, 'buy' if seite > 0 else 'sell', k, margin_mode=R.MARGIN_MODUS)
    except Exception as e:
        log.error(f"{name}: Einstieg fehlgeschlagen: {e}")
        _tg(tg, f"❌ mbot v2 {name}: Einstieg fehlgeschlagen: {e}")
        return 'order fehlgeschlagen'
    pos = None
    for _ in range(5):
        time.sleep(1.0)
        pos = next((p for p in ex.fetch_open_positions(sym) if p.get('side') == _seite_txt(seite)), None)
        if pos:
            break
    if pos is None:
        log.critical(f"{name}: Order gesendet, aber keine Position sichtbar -- bitte pruefen!")
        _tg(tg, f"🚨 mbot v2 {name}: Order gesendet, keine Position sichtbar -- bitte pruefen!")
        return 'position unsichtbar'
    fill = float(pos.get('entryPrice') or s['ref'])
    menge = abs(float(pos.get('contracts') or k))
    sl, tp = fill - seite * sl_abstand, fill + seite * tp_abstand
    schliess = 'sell' if seite > 0 else 'buy'
    try:
        ex.place_trigger_market_order(sym, schliess, menge, sl, reduce=True)
    except Exception as e:
        log.critical(f"{name}: SL nicht gesetzt ({e}) -> Position wird geschlossen.")
        try:
            ex.close_position(sym)
        except Exception as ce:
            log.critical(f"{name}: Schliessen fehlgeschlagen: {ce}")
        _tg(tg, f"🚨 mbot v2 {name}: SL liess sich nicht setzen -> Position geschlossen. Fehler: {e}")
        return 'sl fehlgeschlagen'
    try:
        ex.place_trigger_market_order(sym, schliess, menge, tp, reduce=True)
    except Exception as e:
        log.error(f"{name}: TP nicht gesetzt ({e}); der naechste Lauf setzt ihn nach.")
    t = dict(coin=coin, symbol=sym, tf=s['tf'], seite=seite, seite_txt=_seite_txt(seite), entry=fill, sl=sl, tp=tp,
             kontrakte=menge, hebel=hebel, atr=s['atr'], ref=s['ref'], gross=round(s['gross'], 3),
             signal_zeit=s['zeit'].isoformat(), eroeffnet=datetime.now(timezone.utc).isoformat())
    positionen_schreiben(positionen_lesen(zwilling) + [t], zwilling)
    sl_p, tp_p = abs(fill - sl) / fill * 100, abs(tp - fill) / fill * 100
    log.info(f"{name}: eroeffnet @ {fill:.6g} | SL {sl:.6g} (-{sl_p:.2f} %) | TP {tp:.6g} (+{tp_p:.2f} %)")
    _tg(tg, f"🚀 mbot v2 {'🟢 LONG' if seite > 0 else '🔴 SHORT'} {coin} ({s['tf']})\n"
            f"Entry {fill:.6g} | SL {sl:.6g} (-{sl_p:.2f} %) | TP {tp:.6g} (+{tp_p:.2f} %)\n"
            f"Menge {menge:g} | Hebel {hebel}x | Risiko {R.RISIKO_PCT:g} % von {frei:.2f} USDT frei\n"
            f"Signalkerze: Spanne {s['gross']:.2f} x ATR")
    liq = pos.get('liquidationPrice')
    chart.senden(tg, h1, s, coin, fill, sl, tp, hebel, float(liq) if liq else None, log)
    return 'eroeffnet'
