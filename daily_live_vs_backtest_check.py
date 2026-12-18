#!/usr/bin/env python3
"""
daily_live_vs_backtest_check.py  (mbot v2)

Vergleicht einmal taeglich die echten Bitget-Trades der letzten N Tage Trade fuer Trade mit der live-genauen
v2-Simulation (src/mbot/v2/sim.py: dieselben Regeln, Signale und Groessen wie der Live-Handel) und meldet das
Ergebnis per Telegram + Kurzfassung fuer das Cockpit (artifacts/db/reports/latest.json).

  - jeder Live-Einstieg wird seinem Simulator-Einstieg zugeordnet (gleicher Coin, gleiche Richtung,
    Live-Einstieg bis 30 Min nach Kerzenschluss)
  - fehlende / zusaetzliche Trades und abweichende Exits (> EXIT_TOL_PCT) einzeln, mit Ursache aus logs/mbot.log
  - Positionen ohne Stop-Loss, verwaiste und doppelte Schutz-Orders
Bewertet werden nur Trades ab dem Start von v2 (artifacts/tracker/zustand.json v2_start).

Wird von master_runner.py bei jedem Lauf im Hintergrund gestartet und prueft selbst, ob ein Lauf faellig ist.
  python3 daily_live_vs_backtest_check.py                  # normal (faellig?)
  python3 daily_live_vs_backtest_check.py --force          # sofort, nur Ausgabe
  python3 daily_live_vs_backtest_check.py --force --send   # sofort, mit Telegram
"""
import argparse
import html
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(PROJECT_ROOT, 'src'))
try:
    sys.stdout.reconfigure(encoding='utf-8')
except (AttributeError, ValueError):
    pass

import ccxt
import pandas as pd

from mbot.utils.telegram import send_document, send_message
from mbot.v2 import daten, handel, regeln as R, sim

LOG_DIR = os.path.join(PROJECT_ROOT, 'logs')
SETTINGS_FILE = os.path.join(PROJECT_ROOT, 'settings.json')
SECRET_FILE = os.path.join(PROJECT_ROOT, 'secret.json')
LAST_RUN_FILE = os.path.join(PROJECT_ROOT, 'artifacts', 'db', '.last_live_vs_backtest_check')
TRIGGER_LOG = os.path.join(LOG_DIR, 'daily_live_vs_backtest_check.log')
REPORT_DIR = os.path.join(PROJECT_ROOT, 'artifacts', 'db', 'reports')
PRODUCT = 'USDT-FUTURES'
DEFAULT_SETTINGS = {'enabled': True, 'rolling_window_days': 7, 'send_hour': 5}
MATCH_MAX_DELAY = pd.Timedelta(minutes=30)
EXIT_TOL_PCT = 0.5


def _log(msg):
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(TRIGGER_LOG, 'a', encoding='utf-8') as f:
        f.write(f"{datetime.now(timezone.utc).isoformat()} LIVE-VS-BACKTEST {msg}\n")


def _settings():
    with open(SETTINGS_FILE, encoding='utf-8') as f:
        s = json.load(f)
    return {**DEFAULT_SETTINGS, **s.get('live_vs_backtest_check_settings', {})}


def _is_due(send_hour):
    now = datetime.now(timezone.utc)
    if now.hour < send_hour:
        return False
    if os.path.exists(LAST_RUN_FILE):
        with open(LAST_RUN_FILE) as f:
            if f.read().strip() == now.strftime('%Y-%m-%d'):
                return False
    return True


def _set_last_run():
    os.makedirs(os.path.dirname(LAST_RUN_FILE), exist_ok=True)
    with open(LAST_RUN_FILE, 'w') as f:
        f.write(datetime.now(timezone.utc).strftime('%Y-%m-%d'))


def _secrets():
    with open(SECRET_FILE) as f:
        s = json.load(f)
    return s['mbot'][0], s.get('telegram', {})


# --- Live-Seite ---------------------------------------------------------------------------------------
def _paginate(call, base, list_key):
    rows, cursor = [], None
    for _ in range(100):
        params = dict(base, **({'idLessThan': cursor} if cursor else {}))
        data = call(params).get('data') or {}
        batch = data.get(list_key) or []
        rows.extend(batch)
        end_id = data.get('endId')
        if not batch or not end_id or end_id == cursor or len(batch) < 100:
            break
        cursor = end_id
        time.sleep(0.2)
    return rows


def fetch_live(acc, since):
    """Nur lesende Abrufe: geschlossene + offene Positionen, Schutz-Orders, Kontostand."""
    ex = ccxt.bitget({'apiKey': acc.get('apiKey'), 'secret': acc.get('secret'), 'password': acc.get('password'),
                      'options': {'defaultType': 'swap'}, 'enableRateLimit': True})
    lookback = since - pd.Timedelta(days=60)
    closed = _paginate(ex.privateMixGetV2MixPositionHistoryPosition,
                       {'productType': PRODUCT, 'startTime': str(int(lookback.timestamp() * 1000)), 'limit': '100'},
                       'list')
    open_pos = ex.privateMixGetV2MixPositionAllPosition({'productType': PRODUCT, 'marginCoin': 'USDT'})['data'] or []
    plans = []
    for pt in ('profit_loss', 'normal_plan', 'track_plan'):
        d = ex.privateMixGetV2MixOrderOrdersPlanPending({'productType': PRODUCT, 'planType': pt})['data'] or {}
        plans += [dict(o, planType=pt) for o in (d.get('entrustedList') or []) if o.get('tradeSide') != 'open']
    acct = ex.privateMixGetV2MixAccountAccounts({'productType': PRODUCT})['data']
    equity = next((float(a['accountEquity']) for a in acct if a['marginCoin'] == 'USDT'), None)
    ms = lambda x: pd.Timestamp(int(x), unit='ms', tz='UTC')
    trades = [dict(coin=R.coin_von(p['symbol']), side=p['holdSide'], entry_time=ms(p['ctime']), exit_time=ms(p['utime']),
                   entry=float(p['openAvgPrice']), exit=float(p['closeAvgPrice']), pnl=float(p['netProfit']))
              for p in closed if ms(p['ctime']) >= since]
    trades += [dict(coin=R.coin_von(p['symbol']), side=p['holdSide'], entry_time=ms(p['cTime']), exit_time=None,
                    entry=float(p['openPriceAvg']), exit=None, pnl=float(p['unrealizedPL']))
               for p in open_pos if ms(p['cTime']) >= since]
    carry = [(R.coin_von(p['symbol']), ms(p['ctime']), ms(p['utime'])) for p in closed if ms(p['ctime']) < since <= ms(p['utime'])]
    carry += [(R.coin_von(p['symbol']), ms(p['cTime']), None) for p in open_pos if ms(p['cTime']) < since]
    return sorted(trades, key=lambda t: t['entry_time']), carry, open_pos, plans, equity


def check_orders(open_pos, plans):
    """Verwaiste Schutz-Orders (kein offenes Symbol) und doppelte (gleicher Typ+Trigger je Symbol)."""
    flags, open_syms, seen = [], {p['symbol'] for p in open_pos}, {}
    for o in plans:
        if o['symbol'] not in open_syms:
            since = pd.Timestamp(int(o['cTime']), unit='ms').strftime('%d.%m.')
            flags.append(f"Verwaiste SL/TP-Order {o['symbol'][:-4]} (seit {since}, keine Position)")
        k = (o['symbol'], o['planType'], o['triggerPrice'])
        seen[k] = seen.get(k, 0) + 1
    flags += [f"{n}x gleiche SL/TP-Order {sym[:-4]} @ {trig}" for (sym, _, trig), n in seen.items() if n > 1]
    return flags


def positions_without_sl(open_pos, plans):
    """Offene Positionen ohne Stop-Loss bei Bitget (Schliess-Order auf der Verlustseite des Kurses)."""
    flags = []
    for p in open_pos:
        side, sym = p.get('holdSide'), p.get('symbol')
        mark = float(p.get('markPrice') or p.get('openPriceAvg') or 0)
        has_sl = False
        for o in plans:
            if o.get('symbol') != sym or (o.get('posSide') and side and o['posSide'] != side):
                continue
            if str(o.get('stopLossTriggerPrice') or '0') not in ('', '0', '0.0'):
                has_sl = True
                break
            trig = float(o.get('triggerPrice') or 0)
            if trig > 0 and mark > 0 and ((side == 'long' and trig < mark) or (side == 'short' and trig > mark)):
                has_sl = True
                break
        if not has_sl:
            flags.append(f"❗ Position {sym[:-4]} {side} OHNE Stop-Loss bei Bitget (Kurs {mark:g})")
    return flags


# --- Simulator-Seite ----------------------------------------------------------------------------------
def simulate(start, end, capital, carry):
    """Live-genaue v2-Simulation fuer Signale mit Kerzenschluss in (start, end] -- dieselben Funktionen wie live."""
    pub = daten.oeffentliche_boerse()
    pub.load_markets()
    ki, mh = {}, {}
    for c in R.COINS:
        info = (pub.markets.get(R.symbol(c)) or {}).get('info') or {}
        if info:
            ki[c] = (int(info['volumePlace']), float(info['minTradeNum']))
            mh[c] = info.get('maxLever')
    h1 = daten.alle_aktualisieren(R.COINS, ex=pub)
    _, done, _ = sim.backtest(h1, ki, mh, start, end, start=capital, belegt=carry)
    return [dict(d, side='long' if d['seite'] > 0 else 'short') for d in done]


# --- Abgleich -----------------------------------------------------------------------------------------
def compare(live, simt):
    used, rows, extra = set(), [], []
    for lt in live:
        cand = [i for i, st in enumerate(simt) if i not in used and st['coin'] == lt['coin'] and st['side'] == lt['side']
                and pd.Timedelta(0) <= lt['entry_time'] - st['zeit_schluss'] <= MATCH_MAX_DELAY]
        if cand:
            used.add(cand[0])
            rows.append((lt, simt[cand[0]]))
        else:
            extra.append(lt)
    return rows, extra, [st for i, st in enumerate(simt) if i not in used]


def _log_zeilen():
    out = []
    for p in [os.path.join(LOG_DIR, f'mbot.log.{i}') for i in (5, 4, 3, 2, 1)] + [os.path.join(LOG_DIR, 'mbot.log')]:
        if os.path.exists(p):
            with open(p, encoding='utf-8', errors='replace') as f:
                out += f.readlines()
    return out


def explain(coin, tf, t0, side):
    """Ursache aus logs/mbot.log im Fenster [Kerzenschluss - 1 Min, + 30 Min] (Log-Zeit = Ortszeit)."""
    tz = datetime.now().astimezone().tzinfo
    tag = f"{coin} {tf} {side}" if tf else f"{coin} "
    hits = []
    for line in _log_zeilen():
        try:
            ts = pd.Timestamp(line[:19]).tz_localize(tz).tz_convert('UTC')
        except (ValueError, TypeError):
            continue
        if t0 - pd.Timedelta(minutes=1) <= ts <= t0 + MATCH_MAX_DELAY and (tag in line or 'verpasst' in line):
            hits.append(line[26:].strip())
    return f"Log: {hits[-1][:140]}" if hits else 'kein passender Log-Eintrag (lief der Bot?)'


def _fmt(ts):
    return ts.strftime('%d.%m. %H:%M') if ts is not None else '–'


def build(rows, extra, missing, flags, live, equity, days):
    same = rows
    exit_dev = []
    for lt, st in rows:
        if lt['exit'] is not None and st['exit'] is not None and st['pnl'] is not None:
            dev = abs(lt['exit'] - st['exit']) / st['exit'] * 100
            if dev > EXIT_TOL_PCT:
                exit_dev.append((lt, st, dev))
        elif (lt['exit'] is None) != (st['pnl'] is None):
            exit_dev.append((lt, st, None))
    sim_pnl = sum(st['pnl'] for st in [s for _, s in rows] + missing if st['pnl'] is not None)
    live_pnl = sum(t['pnl'] for t in live if t['exit_time'] is not None)
    n_sim = len(rows) + len(missing)
    lines = [f"📊 mbot v2 Live vs. Backtest (letzte {days} Tage)", "",
             f"Live: {len(live)} Trades | PnL geschlossen {live_pnl:+.2f} USDT",
             f"Simulator: {n_sim} Trades | PnL {sim_pnl:+.2f} USDT"]
    if equity is not None:
        lines.append(f"Konto: {equity:.2f} USDT")
    lines += ["", f"✅ Gleiche Einstiege: {len(same)}/{n_sim}" if n_sim else "Keine Simulator-Signale im Fenster."]
    if missing:
        lines.append(f"\n❗ Fehlt live ({len(missing)}):")
        for st in missing:
            lines.append(f"• {st['coin']} {st['tf']} {st['side']} Kerzenschluss {_fmt(st['zeit_schluss'])}")
            lines.append(f"  → {explain(st['coin'], st['tf'], st['zeit_schluss'], st['side'])}")
    if extra:
        lines.append(f"\n❗ Nur live ({len(extra)}):")
        for lt in extra:
            lines.append(f"• {lt['coin']} {lt['side']} {_fmt(lt['entry_time'])} (kein Simulator-Signal)")
            lines.append(f"  → {explain(lt['coin'], None, lt['entry_time'] - pd.Timedelta(minutes=1), lt['side'])}")
    if exit_dev:
        lines.append(f"\n⚠️ Exit-Abweichung > {EXIT_TOL_PCT} % ({len(exit_dev)}):")
        for lt, st, dev in exit_dev:
            if dev is None:
                lines.append(f"• {st['coin']} {st['tf']} {_fmt(lt['entry_time'])}: live "
                             f"{'offen' if lt['exit'] is None else 'zu'}, Sim {'offen' if st['pnl'] is None else 'zu'}")
            else:
                lines.append(f"• {st['coin']} {st['tf']} {_fmt(lt['entry_time'])}: Exit live {lt['exit']:g} / "
                             f"Sim {st['exit']:.6g} ({dev:.1f} %)")
    if flags:
        lines.append(f"\n⚠️ Hinweise ({len(flags)}):")
        lines += [f"• {x}" for x in flags]
    ok = not (extra or missing or exit_dev or flags)
    lines.append("\n" + ("Alles im Gleichlauf." if ok else "Abweichungen prüfen (Ursache vor Fix)."))
    status = 'red' if (missing or extra) else 'yellow' if (exit_dev or flags) else 'green'
    summary = dict(ts=time.time(), days=days, status=status, same=len(same), sim_n=n_sim, missing=len(missing),
                   extra=len(extra), exit_dev=len(exit_dev), flags=[str(x) for x in flags][:20], live_n=len(live),
                   live_pnl=round(live_pnl, 2), sim_pnl=round(sim_pnl, 2))
    return "\n".join(lines), summary


def write_html(msg, rows, missing, extra, end):
    os.makedirs(REPORT_DIR, exist_ok=True)
    zeile = lambda *z: '<tr>' + ''.join(f'<td>{html.escape(str(x))}</td>' for x in z) + '</tr>'
    tab = [zeile('gleich', st['coin'], st['tf'], st['side'], _fmt(st['zeit_schluss']), f"{lt['entry']:g}", f"{st['fill']:.6g}",
                 '–' if lt['exit'] is None else f"{lt['exit']:g}", '–' if st['pnl'] is None else f"{st['exit']:.6g}",
                 '–' if lt['exit_time'] is None else f"{lt['pnl']:+.2f}", '–' if st['pnl'] is None else f"{st['pnl']:+.2f}")
           for lt, st in rows]
    tab += [zeile('fehlt live', st['coin'], st['tf'], st['side'], _fmt(st['zeit_schluss']), '–', f"{st['fill']:.6g}", '–',
                  '–' if st['pnl'] is None else f"{st['exit']:.6g}", '–', '–' if st['pnl'] is None else f"{st['pnl']:+.2f}")
            for st in missing]
    tab += [zeile('nur live', lt['coin'], '?', lt['side'], _fmt(lt['entry_time']), f"{lt['entry']:g}", '–',
                  '–' if lt['exit'] is None else f"{lt['exit']:g}", '–', f"{lt['pnl']:+.2f}", '–') for lt in extra]
    seite = (f"<!DOCTYPE html><html lang='de'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
             f"<title>mbot v2 Live vs. Backtest</title><style>body{{font-family:system-ui,sans-serif;margin:16px;"
             f"background:#fafaf7;color:#222}}@media(prefers-color-scheme:dark){{body{{background:#1b1b19;color:#ddd}}}}"
             f"pre{{white-space:pre-wrap;font-size:14px}}table{{border-collapse:collapse;font-size:13px}}"
             f"td,th{{padding:4px 8px;border-bottom:1px solid #8884;text-align:right}}td:nth-child(-n+4){{text-align:left}}"
             f"</style></head><body><pre>{html.escape(msg)}</pre><table><tr><th>Status</th><th>Coin</th><th>TF</th>"
             f"<th>Seite</th><th>Kerzenschluss</th><th>Entry live</th><th>Entry Sim</th><th>Exit live</th><th>Exit Sim</th>"
             f"<th>PnL live</th><th>PnL Sim</th></tr>{''.join(tab)}</table></body></html>")
    pfad = os.path.join(REPORT_DIR, f"mbot_live_vs_backtest_{end:%Y-%m-%d}.html")
    with open(pfad, 'w', encoding='utf-8') as f:
        f.write(seite)
    return pfad


def write_latest(summary, page):
    data = dict(summary, html=os.path.basename(page) if page else None)
    os.makedirs(REPORT_DIR, exist_ok=True)
    tmp = os.path.join(REPORT_DIR, 'latest.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(REPORT_DIR, 'latest.json'))
    return data


def run_check(days, send):
    acc, tg = _secrets()
    end = pd.Timestamp.now(tz='UTC').floor('min')
    start = end - pd.Timedelta(days=days)
    v2_start = handel.zustand_lesen(False).get('v2_start')
    if v2_start:
        start = max(start, pd.Timestamp(v2_start))
    live, carry, open_pos, plans, equity = fetch_live(acc, start)
    realized_now = (equity or 0.0) - sum(float(p['unrealizedPL']) for p in open_pos)
    capital = realized_now - sum(t['pnl'] for t in live if t['exit_time'] is not None)
    simt = simulate(start, end, capital, carry)
    rows, extra, missing = compare(live, simt)
    flags = positions_without_sl(open_pos, plans) + check_orders(open_pos, plans)
    msg, summary = build(rows, extra, missing, flags, live, equity, days)
    if v2_start and pd.Timestamp(v2_start) > end - pd.Timedelta(days=days):
        msg = msg.replace('\n\n', f"\n(bewertet ab v2-Start {_fmt(pd.Timestamp(v2_start))} UTC)\n\n", 1)
    print(msg)
    page = write_html(msg, rows, missing, extra, end)
    write_latest(summary, page)
    if send:
        send_message(tg.get('bot_token'), tg.get('chat_id'), msg)
        send_document(tg.get('bot_token'), tg.get('chat_id'), page, caption='mbot v2 Live vs. Backtest (HTML)')
        _log(f"GESENDET live={len(live)} gleich={len(rows)} fehlt={len(missing)} nur_live={len(extra)}")
    return msg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--send', action='store_true')
    args = ap.parse_args()
    logging.disable(logging.WARNING)
    cfg = _settings()
    if not args.force:
        if not cfg['enabled'] or not _is_due(cfg['send_hour']):
            return 0
        _set_last_run()
    try:
        run_check(int(cfg['rolling_window_days']), send=args.send or not args.force)
    except Exception as e:
        _log(f"FEHLER {type(e).__name__}: {e}")
        if not args.force:
            _, tg = _secrets()
            send_message(tg.get('bot_token'), tg.get('chat_id'), f"❌ mbot v2 Live-vs-Backtest-Check fehlgeschlagen: {e}")
        raise
    return 0


if __name__ == '__main__':
    sys.exit(main())
