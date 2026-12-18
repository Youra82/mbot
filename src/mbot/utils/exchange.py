# src/mbot/utils/exchange.py
import ccxt
import pandas as pd
from datetime import datetime, timezone
import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)


class Exchange:
    def __init__(self, account_config):
        self.account = account_config
        self.exchange = ccxt.bitget({
            'apiKey': self.account.get('apiKey'),
            'secret': self.account.get('secret'),
            'password': self.account.get('password'),
            'options': {'defaultType': 'swap'},
            'enableRateLimit': True,
        })
        try:
            self.markets = self.exchange.load_markets()
            logger.info("Maerkte erfolgreich geladen.")
        except Exception as e:
            logger.critical(f"Maerkte konnten nicht geladen werden: {e}")
            self.markets = {}

    # --- OHLCV ---

    def fetch_recent_ohlcv(self, symbol, timeframe, limit=200):
        if not self.markets:
            return pd.DataFrame()
        timeframe_ms = self.exchange.parse_timeframe(timeframe) * 1000
        since = self.exchange.milliseconds() - timeframe_ms * limit
        all_ohlcv = []
        last_ts = None
        net_retries = 0

        # Ueberlappend paginieren (naechste Seite ab der letzten erhaltenen Kerze): mit
        # "letzte + tf" fehlte an der Seitengrenze eine Kerze (26.10.2026: 1d-Fenster ohne
        # 09.07.2026, 199 statt 200 Kerzen) -- Indikatoren liefen live auf einem Fenster mit Loch.
        while since < self.exchange.milliseconds():
            try:
                ohlcv = self.exchange.fetch_ohlcv(symbol, timeframe, since, 200)
            except ccxt.NetworkError as e:   # inkl. 429 / RateLimitExceeded
                net_retries += 1
                if net_retries > 5:
                    logger.error(f"OHLCV {symbol} ({timeframe}): {e} -- gebe auf.")
                    return pd.DataFrame()
                logger.warning(f"OHLCV {symbol} ({timeframe}): {type(e).__name__} -- Retry {net_retries}/5")
                time.sleep(2 * net_retries)
                continue
            except Exception as e:
                logger.error(f"Fehler beim OHLCV-Abruf {symbol} ({timeframe}): {e}")
                return pd.DataFrame()
            net_retries = 0
            ohlcv = [c for c in ohlcv if last_ts is None or c[0] > last_ts]
            if not ohlcv:
                break
            all_ohlcv.extend(ohlcv)
            last_ts = ohlcv[-1][0]
            since = last_ts
            time.sleep(self.exchange.rateLimit / 1000)

        if not all_ohlcv:
            return pd.DataFrame()

        df = pd.DataFrame(all_ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms', utc=True)
        df.set_index('timestamp', inplace=True)
        df.sort_index(inplace=True)
        df = df[~df.index.duplicated(keep='last')]
        if len(df) > limit:
            df = df.iloc[-limit:]
        return df

    # --- Balance ---

    def fetch_balance_usdt(self) -> float:
        if not self.markets:
            return 0.0
        try:
            params = {'marginCoin': 'USDT', 'productType': 'USDT-FUTURES'}
            balance = self.exchange.fetch_balance(params=params)
            usdt = 0.0
            if 'USDT' in balance and balance['USDT'].get('free') is not None:
                usdt = float(balance['USDT']['free'])
            elif 'info' in balance and isinstance(balance['info'], list):
                for item in balance['info']:
                    if item.get('marginCoin') == 'USDT':
                        usdt = float(item.get('available', 0.0))
                        break
            if usdt == 0.0 and 'total' in balance and 'USDT' in balance['total']:
                usdt = float(balance['total']['USDT'])
            logger.info(f"Verfuegbares Guthaben: {usdt:.2f} USDT")
            return usdt
        except ccxt.AuthenticationError as e:
            logger.critical(f"Authentifizierungsfehler: {e}")
            return 0.0
        except Exception as e:
            logger.error(f"Fehler beim Abrufen des Guthabens: {e}", exc_info=True)
            return 0.0

    # --- Precision helpers ---

    def amount_to_precision(self, symbol: str, amount: float) -> str:
        try:
            return self.exchange.amount_to_precision(symbol, amount)
        except Exception:
            return str(amount)

    def price_to_precision(self, symbol: str, price: float) -> str:
        try:
            return self.exchange.price_to_precision(symbol, price)
        except Exception:
            return str(price)

    def fetch_min_amount_tradable(self, symbol: str) -> float:
        try:
            if symbol not in self.markets:
                self.markets = self.exchange.load_markets()
            min_amount = self.markets[symbol].get('limits', {}).get('amount', {}).get('min')
            return float(min_amount) if min_amount is not None else 0.0
        except Exception:
            return 0.0

    # --- Positions ---

    def fetch_open_positions(self, symbol: str) -> list:
        """
        Wirft eine Exception weiter, wenn der Status nicht sicher ermittelt werden kann.
        Ein leeres Ergebnis ("[]") bedeutet damit garantiert "wirklich keine Position" -
        niemals "API-Aufruf fehlgeschlagen". Aufrufer (z.B. der Housekeeper) duerfen ein
        fehlgeschlagenes [] sonst faelschlich als "Position/SL/TP wurden bereits
        geschlossen" lesen und dann echte, noch aktive SL/TP-Trigger stornieren, waehrend
        die Position auf der Exchange ungeschuetzt weiterlaeuft (Liquidations-Risiko).
        """
        # Maerkte beim Start nicht geladen (API-Hickser) -> NICHT still [] liefern,
        # sonst haelt der Check-Zyklus die Position fuer geschlossen und der
        # Housekeeper storniert die echten SL/TP-Trigger (BNB-Vorfall 2026-10-07).
        self._ensure_markets()
        params = {'productType': 'USDT-FUTURES', 'marginCoin': 'USDT'}
        last_err = None
        for attempt in range(2):
            try:
                positions = self.exchange.fetch_positions([symbol], params=params)
                open_pos = []
                for p in positions:
                    try:
                        contracts = p.get('contracts') or p.get('contractSize')
                        if contracts is not None and abs(float(contracts)) > 1e-9:
                            open_pos.append(p)
                    except (ValueError, TypeError):
                        continue
                return open_pos
            except Exception as e:
                last_err = e
                if attempt == 0:
                    logger.warning(f"Positions-Abruf fuer {symbol} fehlgeschlagen ({e}), 1 Retry...")
                    time.sleep(2)
        logger.error(f"Fehler beim Abrufen offener Positionen fuer {symbol}: {last_err}", exc_info=True)
        raise last_err

    def fetch_all_positions(self) -> list:
        """Alle offenen USDT-Futures-Positionen in EINEM Abruf. Wirft bei Fehlern weiter (nie still [])."""
        self._ensure_markets()
        params = {'productType': 'USDT-FUTURES', 'marginCoin': 'USDT'}
        last_err = None
        for attempt in range(2):
            try:
                out = []
                for p in self.exchange.fetch_positions(None, params=params):
                    try:
                        if abs(float(p.get('contracts') or 0)) > 1e-9:
                            out.append(p)
                    except (ValueError, TypeError):
                        continue
                return out
            except Exception as e:
                last_err = e
                if attempt == 0:
                    logger.warning(f"Positions-Abruf (alle) fehlgeschlagen ({e}), 1 Retry...")
                    time.sleep(2)
        raise last_err

    def markt_info(self, symbol: str):
        """(Mengen-Nachkommastellen, Mindestmenge, Hoechsthebel) aus den Bitget-Kontraktdaten."""
        self._ensure_markets()
        if symbol not in self.markets:
            self.markets = self.exchange.load_markets(True)
        info = self.markets[symbol].get('info') or {}
        return int(info['volumePlace']), float(info['minTradeNum']), int(float(info.get('maxLever') or 10))

    def letzte_geschlossene(self, symbol: str, seit_ms: int):
        """Zuletzt geschlossene Position eines Symbols seit seit_ms (Bitget-Positionshistorie):
        dict(exit, pnl, zeit_ms) oder None."""
        try:
            raw = self.exchange.market(symbol)['id']
            d = self.exchange.privateMixGetV2MixPositionHistoryPosition(
                {'productType': 'USDT-FUTURES', 'symbol': raw, 'startTime': str(int(seit_ms)), 'limit': '20'})
            rows = (d.get('data') or {}).get('list') or []
            if not rows:
                return None
            r = max(rows, key=lambda x: int(x.get('utime') or 0))
            return {'exit': float(r.get('closeAvgPrice') or 0), 'pnl': float(r.get('netProfit') or 0),
                    'zeit_ms': int(r.get('utime') or 0)}
        except Exception as e:
            logger.warning(f"Positionshistorie {symbol} nicht abrufbar: {e}")
            return None

    def _ensure_markets(self):
        """Laedt die Maerkte nach, falls sie beim Start fehlten; wirft bei Fehlschlag."""
        if self.markets:
            return
        last_err = None
        for attempt in range(2):
            try:
                self.markets = self.exchange.load_markets()
                return
            except Exception as e:
                last_err = e
                if attempt == 0:
                    time.sleep(2)
        raise RuntimeError(f"Maerkte nicht verfuegbar, Positionsstatus unbekannt: {last_err}")

    def fetch_open_trigger_orders(self, symbol: str) -> list:
        """Alle offenen Trigger-Orders (Plan + Positions-TP/SL) fuer ein Symbol.
        Wirft bei API-Fehlern weiter: 'unbekannt' darf nie als 'keine Orders' gelten,
        sonst wuerden doppelte SL/TP platziert."""
        self._ensure_markets()
        orders = []
        for plan_type in ['normal_plan', 'profit_loss']:
            orders.extend(self.exchange.fetch_open_orders(
                symbol, params={'trigger': True, 'planType': plan_type,
                                'productType': 'USDT-FUTURES'}
            ))
        return orders

    # --- Margin / Leverage ---

    def set_margin_mode(self, symbol: str, margin_mode: str = 'isolated'):
        try:
            params = {'productType': 'USDT-FUTURES', 'marginCoin': 'USDT'}
            self.exchange.set_margin_mode(margin_mode.lower(), symbol, params=params)
            logger.info(f"Margin-Modus fuer {symbol}: {margin_mode}")
        except ccxt.ExchangeError as e:
            if any(x in str(e) for x in ['Margin mode is the same', '40051']):
                logger.debug(f"Margin-Modus bereits {margin_mode}.")
            else:
                logger.error(f"Fehler beim Setzen des Margin-Modus: {e}")
        except Exception as e:
            logger.error(f"Fehler bei Margin-Modus: {e}")

    def set_leverage(self, symbol: str, leverage: int, margin_mode: str = 'isolated') -> bool:
        """True, wenn der Hebel danach sicher 'leverage' ist (gesetzt oder schon so)."""
        try:
            params = {'productType': 'USDT-FUTURES', 'marginCoin': 'USDT', 'marginMode': margin_mode.lower()}
            self.exchange.set_leverage(leverage, symbol, params=params)
            logger.info(f"Hebel fuer {symbol} auf {leverage}x gesetzt.")
            return True
        except ccxt.ExchangeError as e:
            if any(x in str(e) for x in ['Leverage not changed', '40052']):
                logger.debug(f"Hebel bereits {leverage}x.")
                return True
            logger.error(f"Fehler beim Setzen des Hebels: {e}")
        except Exception as e:
            logger.error(f"Fehler bei Hebel: {e}")
        return False

    # --- Orders ---

    def place_market_order(self, symbol: str, side: str, amount: float, reduce: bool = False,
                            margin_mode: str = 'isolated', hold_side: Optional[str] = None):
        try:
            params = {
                'productType': 'USDT-FUTURES',
                'marginCoin':  'USDT',
                'marginMode':  margin_mode,
                'hedged':      True,
                'reduceOnly':  reduce,
            }
            amount_str = self.amount_to_precision(symbol, amount)
            logger.info(f"Market Order: {side.upper()} {amount_str} {symbol} hedged=True reduce={reduce}")
            return self.exchange.create_order(symbol, 'market', side, float(amount_str), params=params)
        except ccxt.InsufficientFunds as e:
            logger.error(f"Nicht genuegend Guthaben: {e}")
            raise
        except Exception as e:
            logger.error(f"Fehler bei Market Order: {e}", exc_info=True)
            raise

    def place_trigger_market_order(self, symbol: str, side: str, amount: float,
                                    trigger_price: float, reduce: bool = False,
                                    hold_side: Optional[str] = None):
        """TP/SL Trigger Order (reduceOnly)."""
        try:
            amount_str = self.amount_to_precision(symbol, amount)
            tp_str = self.price_to_precision(symbol, trigger_price)
            params = {
                'triggerPrice': tp_str,
                'reduceOnly':   reduce,
                'productType':  'USDT-FUTURES',
                'marginMode':   'isolated',
                'hedged':       True,
            }
            if hold_side:
                params['holdSide'] = hold_side
            logger.info(f"Trigger Market Order: {side.upper()} {amount_str} {symbol} @ {tp_str} hedged=True")
            return self.exchange.create_order(symbol, 'market', side, float(amount_str), params=params)
        except Exception as e:
            logger.error(f"Fehler bei Trigger Order: {e}", exc_info=True)
            raise

    def cancel_all_orders_for_symbol(self, symbol: str):
        """Storniert alle offenen Orders (normal + trigger)."""
        for stop_flag in [False, True]:
            try:
                self.exchange.cancel_all_orders(
                    symbol, params={'productType': 'USDT-FUTURES', 'stop': stop_flag}
                )
                time.sleep(0.5)
            except ccxt.ExchangeError as e:
                if any(x in str(e) for x in ['Order not found', 'no order to cancel', '22001']):
                    pass
                else:
                    logger.error(f"Fehler beim Stornieren von Orders (stop={stop_flag}): {e}")
            except Exception as e:
                logger.error(f"Fehler beim Stornieren: {e}")

    def close_position(self, symbol: str):
        """Schliesst eine offene Position via Market Order."""
        try:
            positions = self.fetch_open_positions(symbol)
            if not positions:
                logger.warning(f"Keine offene Position zum Schliessen fuer {symbol}.")
                return None
            pos = positions[0]
            pos_side = pos['side']  # 'long' or 'short'
            close_side = 'sell' if pos_side == 'long' else 'buy'
            amount = float(pos.get('contracts') or pos.get('contractSize'))
            logger.info(f"Schliesse {pos_side} Position fuer {symbol} ({amount} Kontrakte).")
            return self.place_market_order(symbol, close_side, amount, reduce=True)
        except Exception as e:
            logger.error(f"Fehler beim Schliessen der Position: {e}")
            raise


class PapierExchange(Exchange):
    """Papier-Zwilling (settings.json "echtgeld": {"aktiv": true, "zwilling": true}): gleiche Schnittstelle wie
    Exchange, Kerzen/Kurse/Maerkte oeffentlich von Bitget, Buchung im Papierkonto artifacts/papier/konto.json
    (utils/papier.py, wie jaegerbot/fibot). Es wird nie eine Order an Bitget geschickt -- kein Schluessel noetig.
    SL/TP-Trigger (reduceOnly) werden als Stopp/Ziel der Papierposition gebucht; abgerechnet wird mit 1m-Kerzen
    bei jedem Positionsabruf."""
    papier = True

    def __init__(self, konto_pfad, start):
        super().__init__({})
        from mbot.utils.papier import PapierKonto
        self.konto = PapierKonto(konto_pfad, start, self.exchange)
        self._lev = {}

    def _pos(self, p, kurs=None):
        info = {'posSide': p['side'], 'cTime': str(p['opened_ms'])}
        if kurs:
            info['markPrice'] = kurs
        return {'symbol': p['symbol'], 'side': p['side'], 'contracts': p['qty'], 'entryPrice': p['entry'],
                'markPrice': kurs, 'unrealizedPnl': self.konto.offen_pnl(p, kurs) if kurs else 0.0,
                'initialMargin': p['margin'], 'leverage': p['lev'], 'liquidationPrice': p['liq'],
                'timestamp': p['opened_ms'], 'info': info}

    def fetch_balance_usdt(self) -> float:
        self.konto.abrechnen()
        logger.info(f"PAPIER verfuegbares Guthaben: {self.konto.s['cash']:.2f} USDT")
        return float(self.konto.s['cash'])

    def fetch_open_positions(self, symbol: str) -> list:
        self.konto.abrechnen()
        out = []
        for p in self.konto.positionen:
            if p['symbol'] != symbol:
                continue
            try:
                kurs = self.konto.kurs(symbol)
            except Exception:
                kurs = None
            out.append(self._pos(p, kurs))
        return out

    def fetch_all_positions(self) -> list:
        self.konto.abrechnen()
        out = []
        for p in self.konto.positionen:
            try:
                kurs = self.konto.kurs(p['symbol'])
            except Exception:
                kurs = None
            out.append(self._pos(p, kurs))
        return out

    def letzte_geschlossene(self, symbol: str, seit_ms: int):
        c = [x for x in self.konto.s['closed'] if x['symbol'] == symbol and x['closed_ms'] >= seit_ms]
        if not c:
            return None
        x = c[-1]
        return {'exit': x['exit'], 'pnl': x['pnl'], 'zeit_ms': x['closed_ms']}

    def fetch_open_trigger_orders(self, symbol: str) -> list:
        out = []
        for p in self.konto.positionen:
            if p['symbol'] != symbol:
                continue
            for art in ('sl', 'tp'):
                if p.get(art):
                    out.append({'id': f"papier-{art}", 'symbol': symbol, 'triggerPrice': p[art],
                                'amount': p['qty'], 'info': {'posSide': p['side'], 'papier': art}})
        return out

    def set_margin_mode(self, symbol: str, margin_mode: str = 'isolated'):
        return True

    def set_leverage(self, symbol: str, leverage: int, margin_mode: str = 'isolated'):
        self._lev[symbol] = int(leverage)
        return True

    def place_market_order(self, symbol: str, side: str, amount: float, reduce: bool = False,
                           margin_mode: str = 'isolated', hold_side: Optional[str] = None):
        kurs = self.konto.kurs(symbol)
        amt = float(self.amount_to_precision(symbol, amount))
        if reduce:
            pos_side = 'long' if side == 'sell' else 'short'
            p = self.konto.position(symbol, pos_side)
            if p is None:
                logger.warning(f"PAPIER: keine {pos_side}-Position {symbol} zum Schliessen.")
                return {'id': 'papier-close', 'average': kurs, 'filled': 0.0}
            self.konto.schliessen(p, kurs, 'Market')
            logger.info(f"PAPIER Market reduce: {pos_side.upper()} {symbol} geschlossen @ {kurs}")
            return {'id': 'papier-close', 'average': kurs, 'filled': p['qty']}
        pos_side = 'long' if side == 'buy' else 'short'
        p = self.konto.eroeffnen(symbol, pos_side, amt, kurs, self._lev.get(symbol, 1))
        logger.info(f"PAPIER Market: {pos_side.upper()} {amt} {symbol} @ {p['entry']:.6g}")
        return {'id': f"papier-{p['opened_ms']}", 'average': p['entry'], 'filled': amt, 'amount': amt}

    def place_trigger_market_order(self, symbol: str, side: str, amount: float,
                                   trigger_price: float, reduce: bool = False,
                                   hold_side: Optional[str] = None):
        pos_side = hold_side or ('long' if side == 'sell' else 'short')
        p = self.konto.position(symbol, pos_side)
        if p is None:
            raise RuntimeError(f"PAPIER: keine {pos_side}-Position {symbol} fuer Trigger @ {trigger_price}")
        px = float(self.price_to_precision(symbol, trigger_price))
        art = 'sl' if ((px < p['entry']) if pos_side == 'long' else (px > p['entry'])) else 'tp'
        self.konto.setze(symbol, pos_side, **{art: px})
        logger.info(f"PAPIER {art.upper()} {pos_side.upper()} {symbol} @ {px}")
        return {'id': f"papier-{art}", 'triggerPrice': px}

    def cancel_all_orders_for_symbol(self, symbol: str):
        """Wie an der Boerse: storniert SL/TP -- die Papierposition bleibt (dann ungeschuetzt) offen."""
        for p in self.konto.positionen:
            if p['symbol'] == symbol and (p.get('sl') or p.get('tp')):
                p['sl'] = p['tp'] = None
                self.konto.save()
