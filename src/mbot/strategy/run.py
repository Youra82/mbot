# src/mbot/strategy/run.py
"""
mbot - Strategy Runner (MDEF-MERS Hybrid)

Modi:
  --mode signal  : Signal pruefen (MERS), Trade platzieren wenn Signal vorhanden
  --mode check   : Offene Position pruefen, State-Exit pruefen, Global State loeschen falls geschlossen

Signal-Parameter werden aus der generierten Config-Datei geladen:
  src/mbot/strategy/configs/config_BTCUSDTUSDT_15m_mers.json
  (erstellt von run_pipeline.sh via optimizer.py)

Risiko-Parameter (Hebel, Margin-Mode) kommen aus settings.json.
SL/TP werden ATR-basiert direkt vom MERS-Signal berechnet.

Wird vom master_runner.py aufgerufen.
"""

import os
import sys
import json
import logging
import argparse
from logging.handlers import RotatingFileHandler

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.append(os.path.join(PROJECT_ROOT, 'src'))

from mbot.utils.exchange import Exchange, PapierExchange
from mbot.utils.telegram import send_message
from mbot.utils.guardian import guardian_decorator
from mbot.utils.trade_manager import (
    is_strategy_free,
    is_candle_cooldown_active,
    execute_signal_trade,
    check_position_status,
    ensure_position_protected,
    housekeeper_routine,
    read_position,
    clear_position,
    read_active_positions,
)
from mbot.strategy.mers_signal import get_mers_signal

# Papier-Zwilling: der master_runner startet run.py ein zweites Mal mit MBOT_ZWILLING=1, wenn settings.json
# "echtgeld": {"aktiv": true, "zwilling": true} steht. Dann: Papierkonto statt Bitget-Orders, eigener Tracker
# (artifacts/tracker_zwilling), eigenes Log (*_zwilling.log), kein Telegram, kein Schluessel noetig.
ZWILLING   = os.environ.get('MBOT_ZWILLING') == '1'
PAPIER_KONTO = os.path.join(PROJECT_ROOT, 'artifacts', 'papier', 'konto.json')


# ============================================================
# Logging Setup
# ============================================================

def setup_logging(symbol: str, timeframe: str) -> logging.Logger:
    safe_name = f"{symbol.replace('/', '').replace(':', '')}_{timeframe}" + ('_zwilling' if ZWILLING else '')
    log_dir   = os.path.join(PROJECT_ROOT, 'logs')
    os.makedirs(log_dir, exist_ok=True)
    log_file  = os.path.join(log_dir, f'mbot_{safe_name}.log')

    logger_name = f'mbot_{safe_name}'
    logger = logging.getLogger(logger_name)

    if not logger.handlers:
        logger.setLevel(logging.INFO)
        fh = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=3)
        fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
        logger.addHandler(fh)
        ch = logging.StreamHandler()
        ch.setFormatter(logging.Formatter(
            f'%(asctime)s [{safe_name}] %(levelname)s: %(message)s', datefmt='%H:%M:%S'
        ))
        logger.addHandler(ch)
        logger.propagate = False

    return logger


# ============================================================
# Dekorierte Ausfuehrungs-Funktion
# ============================================================

@guardian_decorator
def run_for_account(account: dict, telegram_config: dict,
                     symbol: str, timeframe: str,
                     mode: str, settings: dict, logger: logging.Logger):
    """
    Hauptausfuehrung fuer einen Account.
    mode='signal': MERS-Signal pruefen und Trade platzieren
    mode='check':  Offene Position pruefen, state-basierten Exit auswerten
    """
    logger.info(f"=== mbot MERS Start | {symbol} ({timeframe}) | Modus: {mode} ===")

    if ZWILLING:
        from mbot.utils.papier import startkapital
        exchange = PapierExchange(PAPIER_KONTO, startkapital(settings))
    else:
        exchange = Exchange(account)
    risk_config = settings.get('risk', {})

    # MERS Signal-Parameter aus generierter Config-Datei laden
    safe_name   = f"{symbol.replace('/', '').replace(':', '')}_{timeframe}"
    config_path = os.path.join(
        PROJECT_ROOT, 'src', 'mbot', 'strategy', 'configs',
        f'config_{safe_name}_mers.json'
    )
    if os.path.exists(config_path):
        with open(config_path, 'r') as cf:
            loaded_cfg = json.load(cf)
        signal_config = loaded_cfg.get('signal', {})
        # Optimierte Risiko-Parameter aus Config in risk_config uebernehmen (Config hat Vorrang)
        risk_config = dict(risk_config)
        if 'risk_per_trade_pct' in signal_config:
            risk_config['risk_per_trade_pct'] = signal_config['risk_per_trade_pct']
        if 'leverage' in signal_config:
            risk_config['leverage'] = signal_config['leverage']
        meta = loaded_cfg.get('_meta', {})
        oos_part = (f" | OOS-PnL: {meta['oos_pnl_pct']}% ({meta.get('oos_trades', '?')} Trades)"
                    if 'oos_pnl_pct' in meta else "")
        logger.info(f"Config geladen: config_{safe_name}_mers.json "
                    f"(PnL: {meta.get('pnl_pct', '?')}%{oos_part} | "
                    f"Hebel: {risk_config.get('leverage', 5)}x | "
                    f"Risk/Trade: {risk_config.get('risk_per_trade_pct', 1.0):.1f}%)")
    else:
        signal_config = settings.get('signal', {})
        logger.warning(f"Keine MERS-Config gefunden fuer {symbol} ({timeframe}). "
                       f"Verwende Defaults aus settings.json. "
                       f"Bitte zuerst run_pipeline.sh ausfuehren.")

    if mode == 'check':
        # State-basierter Exit deaktiviert — Exit nur via hartem SL/TP (wie Backtester)
        # --- Positions-Check: Ist der Trade noch offen? ---
        check_position_status(exchange, symbol, timeframe, telegram_config, logger,
                              signal_config=signal_config)

    elif mode == 'signal':
        # --- Signal-Check: Nur wenn diese Strategie noch keinen offenen Trade hat ---
        if not is_strategy_free(symbol, timeframe):
            logger.info(
                f"Strategie {symbol} ({timeframe}) hat bereits einen offenen Trade - ueberspringe."
            )
            return

        # Selbstheilung VOR Cooldown/Signal: offene, aber nicht (mehr) getrackte
        # Exchange-Position (z.B. State geloescht, SL/TP storniert) wieder absichern
        # und tracken - sonst bliebe sie ungeschuetzt, weil der Check-Modus nur
        # getrackte Positionen sieht.
        if ensure_position_protected(exchange, symbol, timeframe, signal_config,
                                     telegram_config, logger):
            logger.info(f"Exchange zeigt offene Position fuer {symbol} - kein neues Signal.")
            return

        # Candle-Cooldown: kein Re-Entry auf derselben Kerze (wie Backtester)
        if is_candle_cooldown_active(symbol, timeframe):
            logger.info(
                f"Candle-Cooldown aktiv: {symbol} ({timeframe}) - kein Re-Entry auf gleicher Kerze."
            )
            return

        # OHLCV-Daten laden (mehr Kerzen benoetigt fuer Entropy-Berechnung)
        df = exchange.fetch_recent_ohlcv(symbol, timeframe, limit=200)
        if df.empty:
            logger.warning(f"Keine OHLCV-Daten fuer {symbol}. Ueberspringe.")
            return

        # Letzte (noch offene) Kerze entfernen — Signal nur auf geschlossenen Kerzen (wie Backtester)
        df = df.iloc[:-1]

        # MERS-Signal berechnen
        signal = get_mers_signal(df, signal_config)
        logger.info(
            f"MERS-Signal {symbol}: side={signal['side']} | "
            f"Entropy-Drop={signal['entropy_drop']} | "
            f"Energie-Rise={signal['energy_rise']} | "
            f"Acc={signal['acceleration']} | "
            f"Grund: {signal['reason']}"
        )

        if signal['side'] is None:
            logger.info(f"Kein MERS-Signal fuer {symbol}.")
            return

        # Nochmal pruefen ob noch frei (race condition minimieren)
        if not is_strategy_free(symbol, timeframe):
            logger.info(f"Strategie {symbol} ({timeframe}) wurde parallel belegt, ueberspringe.")
            return

        # Sicherheitscheck gegen die ECHTE Exchange-Position (nicht nur lokalen State):
        # falls fuer dieses Symbol noch eine Position offen ist (z.B. verwaist unter
        # anderem Timeframe getrackt), auf keinen Fall einen zweiten Entry platzieren.
        if exchange.fetch_open_positions(symbol):
            logger.warning(
                f"Exchange zeigt bereits eine offene Position fuer {symbol} - ueberspringe Signal."
            )
            return

        # Housekeeper VOR dem Entry: raeumt liegen gebliebene SL/TP-Trigger-Orders
        # von vorherigen Trades auf diesem Symbol auf (Ghost-Trigger-Fix, wie titanbot).
        housekeeper_routine(exchange, symbol, logger)

        # Trade ausfuehren (SL/TP ATR-basiert aus signal['sl_price'] / signal['tp_price'])
        success = execute_signal_trade(
            exchange, symbol, timeframe, signal,
            risk_config, telegram_config, logger,
            df=df,
        )

        if success:
            logger.info(f"MERS Trade fuer {symbol} erfolgreich platziert.")
        else:
            logger.info(f"MERS Trade fuer {symbol} nicht platziert.")

    logger.info(f"=== mbot MERS Ende | {symbol} ({timeframe}) | Modus: {mode} ===")


# ============================================================
# Main
# ============================================================

def main():
    parser = argparse.ArgumentParser(description='mbot MERS Strategy Runner')
    parser.add_argument('--symbol',    required=True, type=str, help='Handelspaar (z.B. BTC/USDT:USDT)')
    parser.add_argument('--timeframe', required=True, type=str, help='Zeitrahmen (z.B. 15m)')
    parser.add_argument('--mode',      required=True, type=str,
                        choices=['signal', 'check'],
                        help='signal=Signal pruefen | check=Position pruefen')
    args = parser.parse_args()

    symbol    = args.symbol
    timeframe = args.timeframe
    mode      = args.mode

    logger = setup_logging(symbol, timeframe)

    try:
        settings_path = os.path.join(PROJECT_ROOT, 'settings.json')
        with open(settings_path, 'r') as f:
            settings = json.load(f)

        if ZWILLING:                       # Papier-Zwilling: kein Schluessel, kein Telegram
            accounts, telegram_config = [{}], {}
        else:
            secret_path = os.path.join(PROJECT_ROOT, 'secret.json')
            with open(secret_path, 'r') as f:
                secrets = json.load(f)

            accounts = secrets.get('mbot', [])
            if not accounts:
                logger.critical("Keine 'mbot'-Accounts in secret.json gefunden.")
                sys.exit(1)

            telegram_config = secrets.get('telegram', {})

    except FileNotFoundError as e:
        logger.critical(f"Datei nicht gefunden: {e}")
        sys.exit(1)
    except json.JSONDecodeError as e:
        logger.critical(f"JSON-Fehler: {e}")
        sys.exit(1)
    except Exception as e:
        logger.critical(f"Initialisierungsfehler: {e}", exc_info=True)
        sys.exit(1)

    account = accounts[0]
    try:
        run_for_account(account, telegram_config, symbol, timeframe, mode, settings, logger)
    except Exception as e:
        logger.error(f"Fehler beim Ausfuehren fuer {symbol}: {e}", exc_info=True)
        sys.exit(1)

    logger.info(f"mbot-Lauf fuer {symbol} ({timeframe}) abgeschlossen.")


if __name__ == '__main__':
    main()
