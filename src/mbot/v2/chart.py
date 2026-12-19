# src/mbot/v2/chart.py
"""
mbot v2 -- Telegram-Chart nach einem Einstieg (nur Anzeige, keine Handelslogik).

Zeigt die letzten Kerzen des Signal-Timeframes (8h/12h/1d, UTC-gebuendelt wie im Signal), markiert die
Signalkerze, zeichnet Entry/SL/TP (und den Liquidationspreis, falls im Bild) und eine Infobox mit den
v2-Signalwerten: Spanne/ATR der Vorkerze, Koerperanteil, ATR14/ATR50, ATR, R:R, Hebel, Risiko.
Fehler hier duerfen nie einen Trade stoeren: senden() faengt alles ab.
"""
import os
from datetime import datetime, timezone

from mbot.v2 import regeln as R
from mbot.v2.signal import buendeln, kennzahlen

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
HINTERGRUND = '#0d1117'


def png_erzeugen(tf_df, s: dict, coin: str, entry: float, sl: float, tp: float, hebel: int,
                 liq: float | None = None, n_kerzen: int = 40, ziel_dir: str | None = None) -> str | None:
    """tf_df: gebuendelte Kerzen bis einschliesslich Signalkerze (letzte Zeile). Rueckgabe: Pfad der PNG."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.patches as mpatches
    import matplotlib.pyplot as plt

    if tf_df is None or len(tf_df) == 0:
        return None
    _, gross, anteil, aw, _ = kennzahlen(tf_df)
    d = tf_df[['open', 'high', 'low', 'close']].iloc[-n_kerzen:]
    n = len(d)
    O, H, L, C = (d[x].values.astype(float) for x in ('open', 'high', 'low', 'close'))
    seite = s['seite']

    fig, ax = plt.subplots(figsize=(14, 7))
    fig.patch.set_facecolor(HINTERGRUND)
    ax.set_facecolor(HINTERGRUND)

    for i in range(n):
        farbe = '#26a69a' if C[i] >= O[i] else '#ef5350'
        ax.plot([i, i], [L[i], H[i]], color=farbe, linewidth=0.8, zorder=2)
        ax.add_patch(mpatches.Rectangle((i - 0.3, min(O[i], C[i])), 0.6,
                                        max(abs(C[i] - O[i]), (H[i] - L[i]) * 0.005),
                                        linewidth=0, facecolor=farbe, zorder=3))
    # Signalkerze (letzte) umrahmen
    ax.add_patch(mpatches.Rectangle((n - 1 - 0.45, L[-1]), 0.9, H[-1] - L[-1], fill=False,
                                    edgecolor='#ffd700', linewidth=1.2, linestyle=':', zorder=4))

    preise = [entry, sl, tp]
    y_min, y_max = min(L.min(), *preise), max(H.max(), *preise)
    spanne = y_max - y_min
    y_lo, y_hi = y_min - spanne * 0.08, y_max + spanne * 0.32      # oben Platz fuer die Infobox
    ax.set_xlim(-1, n + 6)                                             # rechts Platz fuer die Preisschilder
    ax.set_ylim(y_lo, y_hi)

    ax.axhspan(min(sl, entry), max(sl, entry), color='#ff1744', alpha=0.07, zorder=1)
    ax.axhspan(min(tp, entry), max(tp, entry), color='#00c853', alpha=0.07, zorder=1)

    marken = [(p, t, f, ls) for p, t, f, ls in ((tp, 'TP', '#00c853', '--'), (entry, 'Entry', '#ffd700', '--'),
                                                 (sl, 'SL', '#ff1744', '--'), (liq, 'Liq', '#ff9100', ':'))
              if p is not None and y_lo < p < y_hi]
    abstand = (y_hi - y_lo) * 0.045                                    # Schilder nicht uebereinander
    marken.sort(key=lambda m: m[0])
    text_y, zuletzt = [], None
    for p, *_ in marken:
        y = p if zuletzt is None else max(p, zuletzt + abstand)
        text_y.append(y)
        zuletzt = y
    for (p, text, farbe, ls), y in zip(marken, text_y):
        ax.axhline(p, color=farbe, linewidth=1.5, linestyle=ls, zorder=6)
        ax.text(n + 5.8, y, f'  {text}: {p:.6g}  ', color=HINTERGRUND, fontsize=8.5, va='center',
                ha='right', fontweight='bold', zorder=8,
                bbox=dict(facecolor=farbe, edgecolor='none', alpha=0.92, boxstyle='square,pad=0.25'))

    sl_pct = abs(entry - sl) / entry * 100
    tp_pct = abs(tp - entry) / entry * 100
    zeilen = [
        f"{'LONG ▲' if seite > 0 else 'SHORT ▼'}   R:R 1:{tp_pct / sl_pct:.1f}" if sl_pct else '',
        f"Spanne:   {gross[-1]:.2f} x ATR  (>= {R.K_SPANNE:g})",
        f"Koerper:  {anteil[-1] * 100:.0f} %      (>= {R.KOERPER_MIN * 100:.0f} %)",
        f"ATR14/50: {aw[-1]:.3f}     (>= {R.ATR_VERH_MIN:g})",
        f"ATR:      {s['atr']:.6g}",
        f"SL {R.SL_ATR:g} ATR (-{sl_pct:.2f} %) | TP {R.TP_ATR:g} ATR (+{tp_pct:.2f} %)",
        f"Hebel {hebel}x | Risiko {R.RISIKO_PCT:g} %",
    ]
    ax.text(0.01, 0.98, '\n'.join(z for z in zeilen if z), transform=ax.transAxes, fontsize=8, va='top',
            ha='left', color='#cccccc', fontfamily='monospace', zorder=9,
            bbox=dict(facecolor='#1a2332', edgecolor='#2a3a4a', alpha=0.88, boxstyle='round,pad=0.5'))

    ax.set_title(f"MBOT v2  |  {R.symbol(coin)}  {s['tf']}  |  {'LONG' if seite > 0 else 'SHORT'}  |  "
                 f"Signalkerze {s['zeit']:%d.%m. %H:%M} UTC  |  letzte {n} Kerzen",
                 color='#e0e0e0', fontsize=11, pad=10)
    ax.tick_params(colors='#888888', labelsize=8)
    for sp in ax.spines.values():
        sp.set_edgecolor('#2a3a4a')
    ax.set_xticks([])
    ax.yaxis.tick_right()
    ax.grid(axis='y', color='#1e2a3a', linewidth=0.4, zorder=0)
    plt.tight_layout()

    ziel_dir = ziel_dir or os.path.join(PROJECT_ROOT, 'artifacts', 'tmp')
    os.makedirs(ziel_dir, exist_ok=True)
    pfad = os.path.join(ziel_dir, f"v2_{coin}_{s['tf']}_{datetime.now(timezone.utc):%Y%m%d_%H%M%S}.png")
    fig.savefig(pfad, dpi=130, bbox_inches='tight', facecolor=HINTERGRUND)
    plt.close(fig)
    return pfad


def signal_kerzen(h1, s: dict):
    """Gebuendelte Kerzen des Signal-Timeframes bis einschliesslich Signalkerze."""
    df = buendeln(h1, s['tf'])
    return df[df.index <= s['zeit']]


def senden(tg: dict, h1, s: dict, coin: str, entry: float, sl: float, tp: float, hebel: int,
           liq: float | None, log) -> bool:
    """Chart erzeugen und per Telegram schicken; jeder Fehler wird nur geloggt."""
    if not (tg and tg.get('bot_token') and tg.get('chat_id')) or h1 is None:
        return False
    try:
        from mbot.utils.telegram import send_photo
        pfad = png_erzeugen(signal_kerzen(h1, s), s, coin, entry, sl, tp, hebel, liq)
        if not pfad:
            return False
        send_photo(tg['bot_token'], tg['chat_id'], pfad,
                   f"mbot v2 | {coin} ({s['tf']}) {'LONG' if s['seite'] > 0 else 'SHORT'} @ {entry:.6g} | "
                   f"SL {sl:.6g} | TP {tp:.6g}")
        os.remove(pfad)
        return True
    except Exception as e:
        log.warning(f"{coin}: Chart senden fehlgeschlagen: {e}")
        return False
