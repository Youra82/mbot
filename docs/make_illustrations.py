"""README-Illustrationen fuer mbot v2 aus echten Daten (docs/images/*.png).

  python docs/make_illustrations.py              # alle Bilder
  python docs/make_illustrations.py equity       # einzelne: strategie ablauf zeitplan risiko equity beispiele ergebnisse

Grundlage: Bitget-1h-Kerzenspeicher des Bots (artifacts/cache/kerzen_1h, vorher run_backtest.py laufen lassen),
Regeln aus src/mbot/v2/regeln.py, Backtest mit demselben Code wie live (mbot.v2.sim.backtest).
Farben: dataviz-Referenzpalette dunkel auf ihrer validierten Flaeche #1a1a19 (wie jaegerbot/docs).
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
os.chdir(ROOT)

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle
import numpy as np
import pandas as pd

from mbot.v2 import daten, regeln as R, sim
from mbot.v2.signal import buendeln, kennzahlen

OUT = os.path.join(ROOT, 'docs', 'images')
SURFACE, PANEL, INK, INK2, MUTED, GRID = '#1a1a19', '#232322', '#f0efec', '#c3c2b7', '#898781', '#2c2c2a'
BLUE, ORANGE, AQUA, VIOLET = '#3987e5', '#d95926', '#199e70', '#9085e9'
GOOD, CRITICAL, WARNING = '#0ca30c', '#d03b3b', '#fab219'
UP, DOWN = '#26a69a', '#ef5350'
VON, BIS = pd.Timestamp('2026-01-01', tz='UTC'), pd.Timestamp.now(tz='UTC').floor('h')
TF_FARBE = {'8h': BLUE, '12h': VIOLET, '1d': AQUA}

plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10, 'text.color': INK,
                     'axes.labelcolor': INK2, 'xtick.color': MUTED, 'ytick.color': MUTED})


# ------------------------------------------------------------------ Helfer
def _fig(w, h, rows=1, cols=1, **kw):
    fig, axes = plt.subplots(rows, cols, figsize=(w, h), facecolor=SURFACE, **kw)
    for ax in np.atleast_1d(axes).ravel():
        _ax(ax)
    return fig, axes


def _ax(ax):
    ax.set_facecolor(SURFACE)
    for side, sp in ax.spines.items():
        sp.set_visible(side == 'bottom')
        sp.set_color(GRID)
    ax.grid(axis='y', color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def _title(fig, title, sub, y=0.965):
    fig.text(0.02, y, title, fontsize=15, fontweight='bold', color=INK, va='top')
    fig.text(0.02, y - 0.06, sub, fontsize=10, color=INK2, va='top')


def _save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    fig.savefig(os.path.join(OUT, name), dpi=150, facecolor=SURFACE)
    plt.close(fig)
    print('geschrieben:', name)


def _box(ax, x, y, w, h, title, sub, color):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0.02,rounding_size=0.06',
                                facecolor=PANEL, edgecolor=color, linewidth=2))
    ax.add_patch(Rectangle((x + 0.02, y + h - 0.09), w - 0.04, 0.07, facecolor=color, edgecolor='none'))
    ax.text(x + w / 2, y + h * 0.62, title, ha='center', va='center', fontsize=12.5, fontweight='bold', color=INK)
    ax.text(x + w / 2, y + h * 0.28, sub, ha='center', va='center', fontsize=9.5, color=INK2, linespacing=1.45)


def _arrow(ax, x0, y0, x1, y1, color=MUTED):
    ax.annotate('', xy=(x1, y1), xytext=(x0, y0), arrowprops=dict(arrowstyle='-|>', color=color, lw=2))


def _kerzen(ax, d, x0=0, breite=0.62, alpha=1.0):
    O, H, L, C = (d[k].values.astype(float) for k in ('open', 'high', 'low', 'close'))
    for i in range(len(d)):
        c = UP if C[i] >= O[i] else DOWN
        ax.plot([x0 + i, x0 + i], [L[i], H[i]], color=c, linewidth=1, alpha=alpha, zorder=2)
        ax.add_patch(Rectangle((x0 + i - breite / 2, min(O[i], C[i])), breite,
                               max(abs(C[i] - O[i]), (H[i] - L[i]) * 0.01), facecolor=c, edgecolor='none',
                               alpha=alpha, zorder=3))


_CACHE = {}


def _backtest():
    """Kompletter v2-Backtest 2026 mit dem Live-Code (einmal je Lauf)."""
    if 'bt' not in _CACHE:
        pub = daten.oeffentliche_boerse()
        pub.load_markets()
        ki, mh = {}, {}
        for c in R.COINS:
            info = (pub.markets.get(R.symbol(c)) or {}).get('info') or {}
            if info:
                ki[c] = (int(info['volumePlace']), float(info['minTradeNum']))
                mh[c] = info.get('maxLever')
        h1 = {c: daten.lesen(c) for c in R.COINS}
        kurve, done, gruende = sim.backtest(h1, ki, mh, VON - pd.Timedelta(seconds=1), BIS, start=100.0)
        _CACHE['bt'] = (h1, kurve, done, gruende)
    return _CACHE['bt']


# ------------------------------------------------------------------ 1 Strategie auf einen Blick
def strategie():
    rng = np.random.default_rng(3)
    n, rows, c = 22, [], 100.0
    for i in range(n):                                   # ruhige Seitwaertsphase, ATR ~ 1
        o = c
        c = 100 + 0.55 * (o - 100) + rng.normal(0, 0.32)
        rows.append((o, max(o, c) + abs(rng.normal(0, 0.22)), min(o, c) - abs(rng.normal(0, 0.22)), c))
    o = c
    rows.append((o, o + 3.75, o - 0.25, o + 3.4))          # Signalkerze: Spanne ~ 4 ATR, Koerper ~ 85 %
    atr = float(np.mean([h - l for _, h, l, _ in rows[-15:-1]]))
    fill = rows[-1][3]
    sl, tp = fill - R.SL_ATR * atr, fill + R.TP_ATR * atr
    folge, c = [], fill                                  # angedeuteter Verlauf bis zum Ziel
    for step in (0.35, -0.2, 0.55, 0.3, -0.25, 0.6, 0.45, 0.5):
        o = c
        c = o + step * atr * 1.25
        folge.append((o, max(o, c) + 0.25 * atr, min(o, c) - 0.25 * atr, c))
    folge[-1] = (folge[-1][0], tp + 0.15 * atr, folge[-1][2], tp - 0.1 * atr)
    d = pd.DataFrame(rows, columns=['open', 'high', 'low', 'close'])
    f = pd.DataFrame(folge, columns=['open', 'high', 'low', 'close'])

    fig = plt.figure(figsize=(13.5, 6.4), facecolor=SURFACE)
    fig.text(0.02, 0.955, 'mbot v2 – so handelt er', fontsize=20, fontweight='bold', color=INK, va='top')
    fig.text(0.02, 0.885, 'Eine feste Regel für alle Coins: nach einer ungewöhnlich großen, klaren Kerze in deren Richtung '
             'einsteigen – Stop 1,5 ATR, Ziel 3 ATR.', fontsize=11, color=INK2, va='top')
    ax = fig.add_axes([0.03, 0.07, 0.6, 0.74])
    _ax(ax)
    ax.grid(False)
    ax.spines['bottom'].set_visible(False)
    _kerzen(ax, d)
    _kerzen(ax, f, x0=n + 1, alpha=0.38)
    x = n
    lo_s, hi_s = rows[-1][2], rows[-1][1]
    ax.add_patch(Rectangle((x - 0.6, lo_s - 0.1), 1.2, hi_s - lo_s + 0.2, fill=False, edgecolor=WARNING,
                           linewidth=1.7, linestyle=(0, (3, 2)), zorder=5))
    ax.annotate('', xy=(x - 1.1, hi_s), xytext=(x - 1.1, lo_s), arrowprops=dict(arrowstyle='<->', color=WARNING, lw=1.6))
    ax.text(x - 1.5, (hi_s + lo_s) / 2 + 0.55, '① Signalkerze', color=WARNING, fontsize=11, fontweight='bold',
            ha='right', va='center')
    ax.text(x - 1.5, (hi_s + lo_s) / 2 - 0.35, 'Spanne ≥ 2,5 × ATR\nKörper ≥ 50 % der Spanne', color=INK2,
            fontsize=9.5, ha='right', va='center', linespacing=1.4)
    r = rows[5]
    ax.annotate('', xy=(5 - 0.9, r[1]), xytext=(5 - 0.9, r[2]), arrowprops=dict(arrowstyle='<->', color=MUTED, lw=1.2))
    ax.text(5 - 1.2, d['low'].min() - 0.25, 'normale Kerze ≈ 1 ATR', color=MUTED, fontsize=9, ha='left', va='top')
    x0, x1 = x + 0.55, x + n * 0 + 10.5
    ax.fill_between([x0, x1], sl, fill, color=CRITICAL, alpha=0.13, linewidth=0)
    ax.fill_between([x0, x1], fill, tp, color=GOOD, alpha=0.13, linewidth=0)
    for y, lab, col, ls in ((tp, '③ TP  +3 ATR', GOOD, '--'), (fill, '② Einstieg', WARNING, '-'),
                            (sl, '③ SL  −1,5 ATR', CRITICAL, '--')):
        ax.plot([x0, x1], [y, y], color=col, linewidth=2, linestyle=ls)
        ax.text(x1 + 0.25, y, lab, color=col, fontsize=10, fontweight='bold', va='center')
    ax.scatter([x + len(f)], [tp], s=110, marker='X', color=INK, zorder=7, edgecolor=SURFACE, linewidth=1)
    ax.text(x + len(f) - 0.2, tp + 0.42 * atr, '④ Ziel erreicht', color=INK, fontsize=10, fontweight='bold', ha='right')
    ax.text(x0 + 0.6, fill - 0.75 * atr, 'Risiko 1', color=CRITICAL, fontsize=10.5, fontweight='bold')
    ax.text(x1 - 0.3, fill + 0.5 * atr, 'Chance 2', color=GOOD, fontsize=10.5, fontweight='bold', ha='right')
    ax.set_xlim(-1, x1 + 5.2)
    ax.set_ylim(min(d['low'].min(), sl) - 1.3, tp + 0.9)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.text(-0.5, tp + 0.1, 'grüne Signalkerze → LONG\nrote Signalkerze → SHORT\n(alles gespiegelt)', color=INK2, fontsize=9.5, va='top', linespacing=1.4)

    karten = [
        ('Märkte', f'{len(R.COINS)} Bitget-USDT-Perps', BLUE),
        ('Timeframes', '8h · 12h · 1d (UTC)', VIOLET),
        ('Signal', 'Spanne ≥ 2,5 ATR · Körper ≥ 50 %\nATR14/ATR50 ≥ 0,985', WARNING),
        ('Ausstieg', 'SL 1,5 ATR · TP 3 ATR', AQUA),
        ('Größe', f'{R.RISIKO_PCT:g} % vom freien Guthaben\nHebel {R.HEBEL} isolated', ORANGE),
        ('Portfolio', f'max. {R.MAX_POSITIONEN} Positionen · je Coin eine', GOOD),
    ]
    for i, (tt, s, col) in enumerate(karten):
        y = 0.7 - i * 0.118
        bx = fig.add_axes([0.665, y, 0.32, 0.1])
        bx.axis('off')
        bx.set_xlim(0, 1)
        bx.set_ylim(0, 1)
        bx.add_patch(FancyBboxPatch((0.0, 0.04), 1, 0.92, boxstyle='round,pad=0,rounding_size=0.08',
                                    facecolor=PANEL, edgecolor=GRID, linewidth=1))
        bx.add_patch(Rectangle((0.0, 0.04), 0.025, 0.92, facecolor=col, edgecolor='none'))
        bx.text(0.06, 0.5, tt, fontsize=11.5, fontweight='bold', color=col, va='center')
        bx.text(0.36, 0.5, s, fontsize=10, color=INK, va='center', linespacing=1.35)
    _save(fig, 'strategie.png')


# ------------------------------------------------------------------ 1b Ein echter Trade Schritt fuer Schritt
def trade_ablauf():
    h1, kurve, done, _ = _backtest()
    kand = []
    for d in done:
        if d['art'] != 2 or d['pnl'] is None or d['tf'] not in ('8h', '12h'):
            continue
        dauer = (d['t_out'] - d['t_in']) / pd.Timedelta(hours=int(d['tf'][:-1]))
        if 4 <= dauer <= 14 and 2.6 <= d['gross'] <= 4.5:
            kand.append(d)
    t = kand[int(np.random.default_rng(5).integers(len(kand)))]
    tf, s = t['tf'], t['seite']
    d = buendeln(h1[t['coin']], tf)
    atr, gross, anteil, aw, _ = kennzahlen(d)
    i = int(d.index.get_indexer([t['zeit']])[0])
    j = int(np.searchsorted(d.index.values, np.datetime64(t['t_out'].tz_convert(None)), side='right')) - 1
    a, b = max(0, i - 30), min(len(d), j + 6)
    w = d.iloc[a:b]
    xi, xj = i - a, j - a
    sl, tp = t['fill'] - s * t['sl_abstand'], t['fill'] + s * t['tp_abstand']
    liq = t['fill'] * (1 - s * (1 / t['hebel'] - sim.MMR))

    fig = plt.figure(figsize=(14, 7.4), facecolor=SURFACE)
    _title(fig, f"So lief ein echter Trade: {t['coin']} {tf} {'LONG' if s > 0 else 'SHORT'}",
           f"Bitget-Kerzen, Signal und Ausstieg genau wie im Live-Code berechnet (Backtest 2026) · "
           f"Signalkerze {t['zeit']:%d.%m.%Y %H:%M} UTC", y=0.975)
    ax = fig.add_axes([0.04, 0.08, 0.62, 0.76])
    _ax(ax)
    ax.grid(axis='y', color=GRID, linewidth=0.6)
    _kerzen(ax, w)
    rng_y = max(w['high'].max(), tp, sl) - min(w['low'].min(), tp, sl)
    ax.add_patch(Rectangle((xi - 0.6, w['low'].iloc[xi]), 1.2, w['high'].iloc[xi] - w['low'].iloc[xi], fill=False,
                           edgecolor=WARNING, linewidth=1.8, linestyle=(0, (3, 2)), zorder=5))
    ax.fill_between([xi + 0.5, xj + 0.5], min(sl, t['fill']), max(sl, t['fill']), color=CRITICAL, alpha=0.13, linewidth=0)
    ax.fill_between([xi + 0.5, xj + 0.5], min(tp, t['fill']), max(tp, t['fill']), color=GOOD, alpha=0.13, linewidth=0)
    for y, col, ls in ((tp, GOOD, '--'), (t['fill'], WARNING, '-'), (sl, CRITICAL, '--'), (liq, ORANGE, ':')):
        ax.plot([xi + 0.5, xj + 0.5], [y, y], color=col, linewidth=1.8, linestyle=ls)
    ax.scatter([xj + 0.5], [t['exit']], s=130, marker='X', color=INK, zorder=7, edgecolor=SURFACE, linewidth=1)

    def marke(nr, x, y, dy):
        ax.annotate(nr, xy=(x, y), xytext=(x, y + dy), ha='center', va='center', fontsize=13, fontweight='bold',
                    color=SURFACE, zorder=9,
                    bbox=dict(boxstyle='circle,pad=0.3', facecolor=WARNING, edgecolor='none'),
                    arrowprops=dict(arrowstyle='-', color=WARNING, lw=1.4))
    off = rng_y * 0.09 * s
    marke('1', xi, w['high'].iloc[xi] if s > 0 else w['low'].iloc[xi], off)
    marke('2', xi + 0.5, t['fill'], -off * 1.4)
    marke('3', xi + 2.5, sl, -off * 0.9)
    mid = (xi + xj) // 2 + 1
    marke('4', mid, w['close'].iloc[min(mid, len(w) - 1)], off * 1.6)
    marke('5', xj + 0.5, t['exit'], off)
    ax.set_xticks([k for k in range(0, len(w), 6)])
    ax.set_xticklabels([w.index[k].strftime('%d.%m.') for k in range(0, len(w), 6)])
    ax.set_xlim(-1, len(w) + 0.5)
    ax.set_ylim(min(w['low'].min(), sl, tp) - rng_y * 0.08, max(w['high'].max(), sl, tp) + rng_y * 0.14)

    dauer_h = (t['t_out'] - t['t_in']).total_seconds() / 3600
    ziel_pct = abs(tp / t['fill'] - 1) * 100
    schritte = [
        ('Signalkerze schließt', f"{t['zeit'] + pd.Timedelta(hours=int(tf[:-1])):%d.%m. %H:%M} UTC · Spanne {gross[i]:.1f} × ATR (≥ 2,5)\n"
                                 f"Körper {anteil[i] * 100:.0f} % (≥ 50 %) · ATR14/50 {aw[i]:.2f} (≥ 0,985)\n"
                                 f"{'grün → LONG' if s > 0 else 'rot → SHORT'}"),
        ('Einstieg', f"Market-Order ~60 s nach Kerzenschluss\nFüllpreis {t['fill']:.5g} · Hebel {t['hebel']} isolated\n"
                     f"Größe: 2 % vom freien Guthaben ÷ SL-Abstand"),
        ('Schutz sofort an der Börse', f"SL {sl:.5g} (1,5 ATR, {abs(sl / t['fill'] - 1) * 100:.1f} %)\n"
                                       f"TP {tp:.5g} (3 ATR, {ziel_pct:.1f} %) · Liquidation {liq:.5g}"),
        ('Bot wacht alle 15 min', 'prüft, ob SL und TP noch liegen\nsetzt fehlende nach · Telegram mit Chart'),
        ('Ziel erreicht', f"TP ausgelöst nach {dauer_h:.0f} h\nErgebnis im 2026-Backtest: {t['pnl']:+.2f} USDT"),
    ]
    for k, (kopf, text) in enumerate(schritte):
        y = 0.79 - k * 0.148
        bx = fig.add_axes([0.685, y - 0.02, 0.3, 0.135])
        bx.axis('off')
        bx.set_xlim(0, 1)
        bx.set_ylim(0, 1)
        bx.add_patch(FancyBboxPatch((0, 0.02), 1, 0.96, boxstyle='round,pad=0,rounding_size=0.06',
                                    facecolor=PANEL, edgecolor=GRID, linewidth=1))
        bx.text(0.07, 0.78, str(k + 1), ha='center', va='center', fontsize=12, fontweight='bold', color=SURFACE,
                bbox=dict(boxstyle='circle,pad=0.3', facecolor=WARNING, edgecolor='none'))
        bx.text(0.15, 0.78, kopf, fontsize=11, fontweight='bold', color=INK, va='center')
        bx.text(0.05, 0.36, text, fontsize=8.8, color=INK2, va='center', linespacing=1.4)
    _save(fig, 'trade_ablauf.png')


# ------------------------------------------------------------------ 2 Ablauf
def ablauf():
    fig = plt.figure(figsize=(12.5, 4.2), facecolor=SURFACE)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 12.5)
    ax.set_ylim(0, 4.2)
    ax.axis('off')
    ax.text(0.3, 3.85, 'mbot v2', fontsize=22, fontweight='bold', color=INK, va='top')
    ax.text(0.3, 3.3, 'Ausbruchskerzen-Portfolio · feste Regeln, kein Optimierer · eine Logik für Live, Zwilling und Backtest',
            fontsize=11, color=INK2, va='top')
    steps = [('Kerzen', 'Bitget 1h, 69 Coins\nzu 8h/12h/1d gebündelt', BLUE),
             ('Signal', 'Spanne ≥ 2,5 ATR\nKörper ≥ 50 %', WARNING),
             ('Reihenfolge', '1d vor 12h vor 8h\ngrößere Kerze zuerst', VIOLET),
             ('Größe', '2 % vom freien Guthaben\nHebel 10, max. 20 Pos.', ORANGE),
             ('Order', 'Market + SL/TP\nab echtem Füllpreis', AQUA),
             ('Kontrolle', 'alle 15 min SL/TP prüfen\nTelegram + Chart', GOOD)]
    w, gap, y = 1.72, 0.33, 0.55
    for i, (t, s, c) in enumerate(steps):
        x = 0.3 + i * (w + gap)
        _box(ax, x, y, w, 1.85, t, s, c)
        if i:
            _arrow(ax, x - gap + 0.04, y + 0.92, x - 0.04, y + 0.92)
    _save(fig, 'ablauf.png')


# ------------------------------------------------------------------ 3 Zeitplan (wann wird geprueft)
def zeitplan():
    fig, ax = _fig(12.5, 3.6)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.72, bottom=0.18)
    _title(fig, 'Wann mbot einsteigt', 'Cron alle 15 min · Einstieg nur direkt nach einem Kerzenschluss (UTC) · '
           'mehr als 20 min später wird nicht mehr eingestiegen')
    ax.grid(False)
    ax.spines['bottom'].set_visible(False)
    reihen = [('1d', [0], AQUA), ('12h', [0, 12], VIOLET), ('8h', [0, 8, 16], BLUE)]
    for k, (tf, hs, col) in enumerate(reihen):
        yk = k
        ax.plot([0, 24], [yk, yk], color=GRID, linewidth=6, solid_capstyle='round', zorder=1)
        step = 24 // len(hs)
        for h in hs:
            ax.add_patch(Rectangle((h + 0.05, yk - 0.22), step - 0.1, 0.44, facecolor=col, alpha=0.22, edgecolor=col,
                                   linewidth=1.2, zorder=2))
            ax.scatter([h], [yk], s=90, color=col, zorder=4, edgecolor=SURFACE, linewidth=1.5)
        ax.text(-0.5, yk, tf, ha='right', va='center', fontsize=12, fontweight='bold', color=col)
    for h in (0, 8, 12, 16):
        ax.axvline(h, color=WARNING, linewidth=1, linestyle=(0, (2, 3)), zorder=0)
        ax.text(h, 2.62, f'{h:02d}:00', ha='center', fontsize=10, color=WARNING, fontweight='bold')
    ax.text(24, 2.62, '24:00', ha='center', fontsize=10, color=MUTED)
    ax.set_xlim(-1.4, 24.6)
    ax.set_ylim(-0.6, 3.0)
    ax.set_yticks([])
    ax.set_xticks(range(0, 25, 2))
    ax.set_xticklabels([f'{h:02d}' for h in range(0, 25, 2)])
    ax.set_xlabel('Uhrzeit UTC (Berlin = UTC + 1)')
    _save(fig, 'zeitplan.png')


# ------------------------------------------------------------------ 4 Risiko und Hebel an einem echten Trade
def risiko():
    h1, kurve, done, _ = _backtest()
    t = next((x for x in reversed(done) if x['coin'] == 'WLD' and x['seite'] > 0), None) or done[-1]
    fill, sld, tpd, heb = t['fill'], t['sl_abstand'], t['tp_abstand'], t['hebel']
    s = t['seite']
    sl, tp = fill - s * sld, fill + s * tpd
    liq = fill * (1 - s * (1 / heb - sim.MMR))
    frei = 100.0
    risiko_usdt = frei * R.RISIKO_PCT / 100
    k = risiko_usdt / sld
    pos = k * fill
    margin = pos / heb
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(13, 5.2), facecolor=SURFACE, gridspec_kw=dict(width_ratios=[1.05, 1]))
    for a in (ax, bx):
        _ax(a)
    fig.subplots_adjust(left=0.05, right=0.97, top=0.78, bottom=0.14, wspace=0.25)
    _title(fig, 'Positionsgröße, Hebel und Liquidation',
           f'Beispiel: {t["coin"]} {t["tf"]} {"Long" if s > 0 else "Short"} vom {t["t_in"]:%d.%m.%Y} · Rechnung für 100 USDT freies Guthaben')
    # links: Preisleiter
    ax.grid(False)
    stufen = sorted(((tp, 'TP  +3 ATR', GOOD, '--'), (fill, 'Einstieg', WARNING, '-'),
                     (liq, 'Liquidation (Hebel 10)', ORANGE, ':'), (sl, 'SL  −1,5 ATR', CRITICAL, '--')),
                    key=lambda z: z[0])
    spanne = max(tp, sl, liq, fill) - min(tp, sl, liq, fill)
    lab_y, letzt = [], -1e18
    for y, *_ in stufen:  # Schilder mindestens 13 % der Spanne auseinander
        letzt = max(y, letzt + spanne * 0.13)
        lab_y.append(letzt)
    verschub = (lab_y[-1] - stufen[-1][0]) / 2
    for (y, lab, col, ls), ly in zip(stufen, lab_y):
        ly -= verschub
        ax.plot([0, 1], [y, y], color=col, linewidth=2.2, linestyle=ls)
        ax.plot([1, 1.03], [y, ly], color=col, linewidth=1)
        ax.text(1.05, ly, f'{lab}\n{y:.4g} ({(y / fill - 1) * 100:+.1f} %)', color=col, fontsize=9.5, va='center',
                fontweight='bold')
    ax.axhspan(min(sl, fill), max(sl, fill), xmax=1 / 1.9, color=CRITICAL, alpha=0.12)
    ax.axhspan(min(tp, fill), max(tp, fill), xmax=1 / 1.9, color=GOOD, alpha=0.12)
    ax.set_xlim(0, 1.9)
    ax.set_xticks([])
    ax.spines['bottom'].set_visible(False)
    ax.set_ylabel('Kurs')
    ax.text(0.5, liq + (fill - liq) * 0.35, 'liegt die Liquidation vor dem SL,\nendet der Trade dort (≈ ganze Margin)',
            color=ORANGE, fontsize=8.8, ha='center', va='center')
    # rechts: Rechenweg als Balken
    werte = [('freies Guthaben', frei, BLUE), ('Positionswert', pos, VIOLET), ('Margin (÷ Hebel 10)', margin, ORANGE),
             ('Risiko bis SL (2 %)', risiko_usdt, CRITICAL), ('Chance bis TP', risiko_usdt * R.TP_ATR / R.SL_ATR, GOOD)]
    yy = np.arange(len(werte))[::-1]
    bx.barh(yy, [v for _, v, _ in werte], color=[c for _, _, c in werte], height=0.6)
    for y, (lab, v, c) in zip(yy, werte):
        bx.text(v + max(frei, pos) * 0.015, y, f'{v:.2f} USDT', va='center', fontsize=10, color=INK, fontweight='bold')
    bx.set_yticks(yy)
    bx.set_yticklabels([l for l, _, _ in werte], fontsize=10, color=INK2)
    bx.grid(axis='x', color=GRID)
    bx.grid(axis='y', visible=False)
    bx.set_xlim(0, max(frei, pos) * 1.3)
    bx.set_xlabel('USDT')
    fig.text(0.97, 0.015, f'Menge = Risiko ÷ SL-Abstand = {risiko_usdt:.2f} ÷ {sld:.4g} = {k:.0f} Kontrakte  ·  '
             f'Margin = Positionswert ÷ Hebel', fontsize=9.5, color=INK2, ha='right')
    _save(fig, 'risiko.png')


# ------------------------------------------------------------------ 5 Equity 2026
def equity():
    h1, kurve, done, gruende = _backtest()
    k = kurve[kurve.index >= VON].copy()
    k = pd.concat([pd.Series([100.0], index=[VON]), k]).sort_index()
    k = k[~k.index.duplicated(keep='last')]
    tag = k.resample('1D').last().ffill()
    dd = (1 - tag / tag.cummax()) * 100
    me = tag.resample('ME').last()
    mon = (me / me.shift(1).fillna(100.0) - 1) * 100
    fig = plt.figure(figsize=(13, 7.2), facecolor=SURFACE)
    _title(fig, f'100 USDT ab 01.01.2026 → {tag.iloc[-1]:.0f} USDT',
           f'Backtest mit dem Live-Code (mbot.v2.sim) auf Bitget-Kerzen bis {BIS:%d.%m.%Y} · '
           f'{sum(1 for d in done if d["pnl"] is not None)} Trades · größter Rückgang {dd.max():.0f} % · Gebühren, Schlupf und Liquidation eingerechnet')
    ax = fig.add_axes([0.06, 0.42, 0.92, 0.42])
    _ax(ax)
    ax.fill_between(tag.index, 100, tag.values, where=tag.values >= 100, color=AQUA, alpha=0.18, linewidth=0)
    ax.fill_between(tag.index, 100, tag.values, where=tag.values < 100, color=CRITICAL, alpha=0.18, linewidth=0)
    ax.plot(tag.index, tag.values, color=AQUA, linewidth=2.4)
    ax.axhline(100, color=MUTED, linewidth=1, linestyle=(0, (4, 4)))
    ax.scatter([tag.index[-1]], [tag.iloc[-1]], s=60, color=AQUA, zorder=5, edgecolor=SURFACE, linewidth=1.5)
    ax.annotate(f'{tag.iloc[-1]:.0f} USDT', xy=(tag.index[-1], tag.iloc[-1]), xytext=(10, 0), textcoords='offset points', va='center',
                color=AQUA, fontsize=11.5, fontweight='bold', ha='left',
                bbox=dict(facecolor=SURFACE, edgecolor='none', boxstyle='round,pad=0.2'))
    i_max = tag.idxmax()
    ax.annotate(f'Hoch {tag.max():.0f}', xy=(i_max, tag.max()), xytext=(0, 8), textcoords='offset points',
                ha='center', color=INK2, fontsize=9)
    ax.set_ylabel('Konto (USDT)')
    ax.set_xlim(VON, tag.index[-1] + pd.Timedelta(days=34))
    ms = pd.date_range(VON, tag.index[-1], freq='MS')
    ax.set_xticks(ms)
    ax.set_xticklabels([['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez'][m.month - 1] for m in ms])
    bx = fig.add_axes([0.06, 0.07, 0.92, 0.25])
    _ax(bx)
    namen = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']
    x = np.arange(len(mon))
    bx.bar(x, mon.values, color=[GOOD if v >= 0 else CRITICAL for v in mon.values], width=0.62)
    for xi, v in zip(x, mon.values):
        bx.text(xi, v + (3 if v >= 0 else -3), f'{v:+.0f} %', ha='center', va='bottom' if v >= 0 else 'top',
                fontsize=9.5, color=INK, fontweight='bold')
    bx.axhline(0, color=MUTED, linewidth=1)
    bx.set_xticks(x)
    bx.set_xticklabels([namen[d.month - 1] for d in mon.index])
    bx.set_ylabel('Monat')
    lo, hi = min(mon.min(), 0), max(mon.max(), 0)
    bx.set_ylim(lo - 18, hi + 18)
    _save(fig, 'equity_2026.png')


# ------------------------------------------------------------------ 6 Echte Beispiel-Trades
def _panel(ax, t, h1):
    tf = t['tf']
    d = buendeln(h1, tf)
    i = int(d.index.get_indexer([t['zeit']])[0])
    t_out = t['t_out']
    j = int(np.searchsorted(d.index.values, np.datetime64(t_out.tz_convert(None)), side='right')) - 1 if t_out is not None else i
    a, b = max(0, i - 24), min(len(d), max(j + 4, i + 8))
    w = d.iloc[a:b]
    _kerzen(ax, w, x0=0)
    xi, xj = i - a, max(j - a, i - a + 1)
    s = t['seite']
    sl, tp = t['fill'] - s * t['sl_abstand'], t['fill'] + s * t['tp_abstand']
    ax.add_patch(Rectangle((xi - 0.55, w['low'].iloc[xi]), 1.1, w['high'].iloc[xi] - w['low'].iloc[xi], fill=False,
                           edgecolor=WARNING, linewidth=1.4, linestyle=(0, (3, 2)), zorder=5))
    ax.fill_between([xi + 0.5, xj + 0.5], min(sl, t['fill']), max(sl, t['fill']), color=CRITICAL, alpha=0.13)
    ax.fill_between([xi + 0.5, xj + 0.5], min(tp, t['fill']), max(tp, t['fill']), color=GOOD, alpha=0.13)
    for y, col, ls in ((tp, GOOD, '--'), (t['fill'], WARNING, '-'), (sl, CRITICAL, '--')):
        ax.plot([xi + 0.5, xj + 0.5], [y, y], color=col, linewidth=1.6, linestyle=ls)
    if t['exit'] is not None:
        ax.scatter([xj + 0.5], [t['exit']], s=70, marker='X', color=INK, zorder=6, edgecolor=SURFACE, linewidth=1)
    art = {1: 'SL', 2: 'TP', 3: 'Liquidation'}.get(t['art'], 'offen')
    ok = (t['pnl'] or 0) > 0
    ax.set_title(f"{t['coin']} {tf} {'LONG' if s > 0 else 'SHORT'} · {t['zeit']:%d.%m.%Y}",
                 fontsize=10.5, color=INK, loc='left', fontweight='bold')
    ax.text(0.98, 0.04, f"{art}  {t['pnl']:+.2f} USDT", transform=ax.transAxes, ha='right', va='bottom',
            fontsize=10, fontweight='bold', color=GOOD if ok else CRITICAL,
            bbox=dict(facecolor=PANEL, edgecolor='none', boxstyle='round,pad=0.3'))
    ax.text(0.02, 0.04, f"Spanne {t['gross']:.1f} × ATR", transform=ax.transAxes, fontsize=9, color=WARNING,
            bbox=dict(facecolor=PANEL, edgecolor='none', boxstyle='round,pad=0.3'))
    ax.set_xticks([])
    ax.set_yticks([])
    ax.grid(False)
    lo, hi = min(w['low'].min(), sl, tp), max(w['high'].max(), sl, tp)
    ax.set_ylim(lo - (hi - lo) * 0.12, hi + (hi - lo) * 0.06)
    ax.set_xlim(-1, len(w))


def beispiele():
    h1, kurve, done, _ = _backtest()
    zu = [d for d in done if d['pnl'] is not None and d['art'] in (1, 2)]
    rng = np.random.default_rng(11)
    wahl = []
    for seite, gew in ((1, True), (1, True), (1, False), (-1, True), (-1, True), (-1, False)):
        pool = [d for d in zu if d['seite'] == seite and (d['pnl'] > 0) == gew and d not in wahl]
        if pool:
            wahl.append(pool[int(rng.integers(len(pool)))])
    fig, axes = _fig(13.5, 7.6, rows=2, cols=3)
    fig.subplots_adjust(left=0.02, right=0.98, top=0.83, bottom=0.04, hspace=0.28, wspace=0.06)
    _title(fig, 'Echte Trades aus 2026', 'zufällig gezogen aus dem Backtest mit dem Live-Code: je Seite zwei Gewinner '
           'und ein Verlierer · gelb umrahmt = Signalkerze · Linien = Einstieg, SL, TP · X = Ausstieg', y=0.975)
    for ax, t in zip(np.ravel(axes), wahl):
        _panel(ax, t, h1[t['coin']])
    _save(fig, 'beispiele.png')


# ------------------------------------------------------------------ 7 Ergebnisse nach Art, Timeframe, Seite
def ergebnisse():
    h1, kurve, done, gruende = _backtest()
    zu = pd.DataFrame([d for d in done if d['pnl'] is not None])
    fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.8), facecolor=SURFACE)
    for a in axes:
        _ax(a)
    fig.subplots_adjust(left=0.05, right=0.98, top=0.74, bottom=0.12, wspace=0.32)
    _title(fig, 'Woher der Gewinn kommt (2026)', f'{len(zu)} geschlossene Trades · Trefferquote {(zu.pnl > 0).mean() * 100:.0f} % · '
           f'TP ist doppelt so weit wie SL, darum reicht weniger als jeder zweite Treffer')
    arten = zu['art'].map({1: 'SL', 2: 'TP', 3: 'Liquidation'}).value_counts().reindex(['TP', 'SL', 'Liquidation']).fillna(0)
    ax = axes[0]
    ax.bar(arten.index, arten.values, color=[GOOD, CRITICAL, ORANGE], width=0.6)
    for i, v in enumerate(arten.values):
        ax.text(i, v + arten.max() * 0.02, f'{int(v)}', ha='center', fontsize=11, fontweight='bold', color=INK)
    ax.set_title('Ausstiegsart', loc='left', fontsize=11, color=INK)
    ax.set_ylabel('Trades')
    ax = axes[1]
    g = zu.groupby('tf')['pnl'].agg(['sum', 'count']).reindex(['8h', '12h', '1d'])
    ax.bar(g.index, g['sum'], color=[TF_FARBE[t] for t in g.index], width=0.6)
    for i, (s, n) in enumerate(zip(g['sum'], g['count'])):
        ax.text(i, s + (g['sum'].abs().max() * 0.03 if s >= 0 else -g['sum'].abs().max() * 0.03), f'{s:+.0f} USDT\n{int(n)} Trades',
                ha='center', va='bottom' if s >= 0 else 'top', fontsize=9.5, color=INK)
    ax.axhline(0, color=MUTED, linewidth=1)
    ax.set_title('Gewinn je Timeframe', loc='left', fontsize=11, color=INK)
    ax.set_ylim(min(0, g['sum'].min()) * 1.35 - 5, g['sum'].max() * 1.35 + 5)
    ax = axes[2]
    s = zu.groupby('seite')['pnl'].agg(['sum', 'count']).reindex([1, -1])
    ax.bar(['Long', 'Short'], s['sum'], color=[UP, DOWN], width=0.6)
    for i, (v, n) in enumerate(zip(s['sum'], s['count'])):
        ax.text(i, v + (s['sum'].abs().max() * 0.03 if v >= 0 else -s['sum'].abs().max() * 0.03), f'{v:+.0f} USDT\n{int(n)} Trades',
                ha='center', va='bottom' if v >= 0 else 'top', fontsize=9.5, color=INK)
    ax.axhline(0, color=MUTED, linewidth=1)
    ax.set_title('Long gegen Short', loc='left', fontsize=11, color=INK)
    ax.set_ylim(min(0, s['sum'].min()) * 1.35 - 5, s['sum'].max() * 1.35 + 5)
    _save(fig, 'ergebnisse.png')
    print('Kennzahlen:', dict(trades=len(zu), treffer=round((zu.pnl > 0).mean() * 100, 1), arten=arten.to_dict(),
                              tf=g['sum'].round(1).to_dict(), seite=s['sum'].round(1).to_dict(), nicht_eroeffnet=gruende))


ALLE = dict(strategie=strategie, trade_ablauf=trade_ablauf, ablauf=ablauf, zeitplan=zeitplan, risiko=risiko, equity=equity,
            beispiele=beispiele, ergebnisse=ergebnisse)

if __name__ == '__main__':
    for name in (sys.argv[1:] or ALLE):
        ALLE[name]()
