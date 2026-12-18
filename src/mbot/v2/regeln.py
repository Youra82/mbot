# src/mbot/v2/regeln.py
"""
mbot v2 -- alle festen Regeln an EINER Stelle.

Diese Datei ist die einzige Quelle fuer Live-Handel, Backtest und Tagesvergleich: Signal-Schwellen,
Ausstieg, Hebel, Risiko, Positionsgroesse und Reihenfolge gleichzeitiger Signale. Es gibt keine
Configs je Coin, keinen Optimierer und keine Wochenauswahl.

Festgelegt am 18.12.2026: v2-Portfolio-Kandidat (Forschung Runde 32, Variante A0), live-genau geprueft
mit der am echten Bitget-Konto gemessenen Mechanik (forschung/mbot_livegenau_2026_12).
"""
import math

# --- Signal (je geschlossene Kerze) ---------------------------------------------------------------
K_SPANNE = 2.5          # Kerzenspanne (True Range) >= 2,5 x ATR der Vorkerze
KOERPER_MIN = 0.5       # Koerper >= 50 % der Spanne (Hoch - Tief)
ATR_VERH_MIN = 0.985    # ATR14 / ATR50 (gleitende Mittel der True Range) >= 0,985
ABSTAND_MIN = 5         # mindestens 5 Kerzen seit dem letzten Signal auf derselben Coin/Timeframe-Reihe
ATR_SPAN = 14           # ATR = EMA(14) der True Range (adjust=False)
AUFWAERM = 110          # die ersten 110 Kerzen einer Reihe liefern kein Signal

# --- Ausstieg und Konto --------------------------------------------------------------------------
SL_ATR = 1.5            # Stop-Loss = Fuellpreis -/+ 1,5 x ATR der Signalkerze
TP_ATR = 3.0            # Take-Profit = Fuellpreis +/- 3 x ATR der Signalkerze
HEBEL = 10              # fest; nur wenn Bitget fuer einen Coin weniger erlaubt, dessen Hoechsthebel
MARGIN_MODUS = 'isolated'
RISIKO_PCT = 2.0        # 2 % des FREIEN Guthabens je Trade
MAX_POSITIONEN = 20     # hoechstens 20 offene Positionen, je Coin nur eine
MIN_NOTIONAL = 5.0      # Bitget: Positionswert mindestens 5 USDT

# --- Timeframes: Reihenfolge = Vorrang bei gleichzeitigen Signalen ---------------------------------
TIMEFRAMES = ('1d', '12h', '8h')
TF_RANG = {'1d': 0, '12h': 1, '8h': 2}
TF_STUNDEN = {'8h': 8, '12h': 12, '1d': 24}
TF_REGEL = {'8h': '8h', '12h': '12h', '1d': '1D'}     # pandas-resample, UTC, Beginn = linke Kante

# --- Coins (Pool A, 69 Bitget-USDT-Perps) ----------------------------------------------------------
COINS = (
    'AAVE', 'ACE', 'ADA', 'AGLD', 'ALGO', 'APE', 'APT', 'AR', 'ARB', 'ATOM', 'AVAX', 'BAT', 'BCH', 'BIGTIME',
    'BNB', 'BSV', 'BTC', 'CKB', 'COMP', 'CRV', 'DASH', 'DOGE', 'DOT', 'ENS', 'ETC', 'ETH', 'FET', 'FIL',
    'GALA', 'HBAR', 'ICP', 'INJ', 'IOTA', 'IOTX', 'JASMY', 'JOE', 'JTO', 'KAS', 'LDO', 'LINK', 'LIT', 'LPT',
    'LTC', 'MEME', 'MINA', 'NEAR', 'NMR', 'OP', 'PENDLE', 'PYTH', 'QNT', 'RUNE', 'SAND', 'SEI', 'SOL', 'STX',
    'SUI', 'SUSHI', 'TIA', 'TRB', 'TRX', 'UNI', 'WLD', 'WOO', 'XLM', 'XMR', 'XRP', 'ZEC', 'ZEN',
)


def symbol(coin: str) -> str:
    """'BTC' -> 'BTC/USDT:USDT' (ccxt-Schreibweise der Bitget-USDT-Perps)."""
    return f'{coin}/USDT:USDT'


def coin_von(sym: str) -> str:
    """'BTC/USDT:USDT' oder 'BTCUSDT' -> 'BTC'."""
    s = sym.split('/')[0]
    return s[:-4] if s.endswith('USDT') else s


def hebel_fuer(max_hebel) -> int:
    """Fester Hebel 10; erlaubt Bitget fuer einen Coin weniger (WOO: 5), dann dessen Hoechsthebel."""
    try:
        m = int(float(max_hebel))
    except (TypeError, ValueError):
        return HEBEL
    return max(1, min(HEBEL, m))


def calculate_contracts(balance_usdt: float, entry_price: float, sl_price: float, min_amount: float,
                        risk_per_trade_pct: float = RISIKO_PCT) -> float:
    """Risiko-basierte Kontraktzahl: (Guthaben x Risiko %) / SL-Abstand, mindestens min_amount."""
    risk_amount = balance_usdt * risk_per_trade_pct / 100.0
    sl_distance = abs(entry_price - sl_price)
    if sl_distance <= 0:
        return min_amount
    return max(risk_amount / sl_distance, min_amount)


def groesse(frei: float, ref: float, seite: int, sl_abstand: float, min_menge: float, mengen_stellen: int,
            hebel: int):
    """Kontraktzahl fuer einen Einstieg, identisch in Live und Backtest.

    frei        freies Guthaben (Bitget 'available' = Kontostand minus Margin offener Positionen)
    ref         Schlusskurs der Signalkerze
    sl_abstand  SL_ATR x ATR der Signalkerze
    Rueckgabe (kontrakte, None) oder (0.0, Grund). Gekappte Groessen werden NICHT gehandelt: Bitget hat sie
    live meist abgelehnt (40762), die gepruefte Simulation rechnet sie als abgelehnt.
    """
    if frei < MIN_NOTIONAL:
        return 0.0, 'freies Guthaben < 5 USDT'
    k = calculate_contracts(frei, ref, ref - seite * sl_abstand, min_menge, RISIKO_PCT)
    if k > frei * hebel / ref * 0.99:
        return 0.0, 'Groesse ueber Margin-Grenze (gekappt -> kein Trade)'
    k = math.floor(k * 10 ** mengen_stellen + 1e-9) / 10 ** mengen_stellen
    if k < min_menge or k * ref < MIN_NOTIONAL:
        return 0.0, 'Groesse unter Bitget-Minimum'
    return k, None


def reihenfolge(signale: list) -> list:
    """Gleichzeitige Signale: 1d vor 12h vor 8h, dann groessere Kerze (Spanne/ATR) zuerst."""
    return sorted(signale, key=lambda s: (s['zeit_schluss'], TF_RANG[s['tf']], -s['gross']))
