# master_runner.py
"""
mbot Master Runner (Multi-Position)

Logik:
  1. Startet Auto-Optimizer-Scheduler im Hintergrund (prueft ob Optimierung faellig)
  2. Liest settings.json -> aktive Symbole aus active_strategies (immer)
  3. Liest active_positions.json -> welche Strategien haben offene Trades?

  FALL A: Aktive Positionen vorhanden
    -> Fuer JEDE aktive Position 'run.py --mode check' ausfuehren
    -> Prueft ob Position noch offen
    -> Falls geschlossen: Position wird in run.py aus State entfernt

  FALL B: Freie Strategien vorhanden (max_open_positions nicht erreicht)
    -> Fuer jede FREIE Strategie 'run.py --mode signal' ausfuehren
    -> Mehrere Strategien koennen gleichzeitig Signale finden und traden
    -> Stoppe wenn max_open_positions erreicht

Wird per Cronjob alle 1-5 Minuten ausgefuehrt (je nach Timeframe der Strategien).
"""

import json
import subprocess
import sys
import os
import time
import logging

SCRIPT_DIR   = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = SCRIPT_DIR
sys.path.append(os.path.join(PROJECT_ROOT, 'src'))

# Logging
log_dir  = os.path.join(PROJECT_ROOT, 'logs')
os.makedirs(log_dir, exist_ok=True)
log_file = os.path.join(log_dir, 'master_runner.log')
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file),
        logging.StreamHandler(),
    ]
)

ACTIVE_POSITIONS_PATH = os.path.join(PROJECT_ROOT, 'artifacts', 'tracker', 'active_positions.json')
# Papier-Zwilling ("echtgeld": {"aktiv": true, "zwilling": true}): gleiche Strategien zusaetzlich im Papierkonto
ZWILLING_POSITIONS_PATH = os.path.join(PROJECT_ROOT, 'artifacts', 'tracker_zwilling', 'active_positions.json')
RUN_SCRIPT            = os.path.join(PROJECT_ROOT, 'src', 'mbot', 'strategy', 'run.py')
CONFIGS_DIR           = os.path.join(PROJECT_ROOT, 'src', 'mbot', 'strategy', 'configs')
AUTO_OPT_SCRIPT       = os.path.join(PROJECT_ROOT, 'auto_optimizer_scheduler.py')


def zwilling_aktiv(settings: dict) -> bool:
    """settings.json "echtgeld": {"aktiv": true, "zwilling": true}. Fehlt der Block, handelt mbot wie bisher nur
    mit Echtgeld (kein Zwilling)."""
    eg = settings.get('echtgeld') if isinstance(settings.get('echtgeld'), dict) else {}
    return bool(eg.get('aktiv', True)) and eg.get('zwilling') is True


def read_active_positions(path: str = ACTIVE_POSITIONS_PATH) -> list:
    """Liest alle aktiven Positionen aus active_positions.json."""
    if not os.path.exists(path):
        return []
    try:
        with open(path, 'r') as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def load_strategies_from_configs() -> list:
    """Laedt aktive Strategien aus den generierten Config-Dateien."""
    if not os.path.exists(CONFIGS_DIR):
        return []
    strategies = []
    for fn in sorted(os.listdir(CONFIGS_DIR)):
        if not fn.startswith('config_') or not fn.endswith('_mers.json'):
            continue
        path = os.path.join(CONFIGS_DIR, fn)
        try:
            with open(path, 'r') as f:
                cfg = json.load(f)
            market = cfg.get('market', {})
            symbol = market.get('symbol')
            tf     = market.get('timeframe')
            if symbol and tf:
                strategies.append({'symbol': symbol, 'timeframe': tf, 'active': True})
        except Exception as e:
            logging.warning(f"Fehler beim Lesen von {fn}: {e}")
    return strategies


def _speicher_frei_mb():
    """MemAvailable in MB (Linux); None, wenn unbekannt (dann keine Bremse)."""
    try:
        with open('/proc/meminfo') as f:
            for z in f:
                if z.startswith('MemAvailable:'):
                    return int(z.split()[1]) // 1024
    except Exception:
        return None
    return None


def _speicher_abwarten(log=print, mindest_mb=1000, max_warten_s=600):
    """Zwilling: nur starten, wenn genug Speicher frei ist (die Echtgeld-Spitze hat Vorrang). Wartet hoechstens
    max_warten_s; False = weiter knapp -> diese Strategie in diesem Lauf auslassen."""
    t0 = time.time()
    while True:
        frei = _speicher_frei_mb()
        if frei is None or frei >= mindest_mb:
            return True
        if time.time() - t0 >= max_warten_s:
            log(f"[ZWILLING] nur {frei} MB frei -- Strategie in diesem Lauf ausgelassen")
            return False
        time.sleep(10)


# "Optimierung laeuft"-Marken aller Bots auf diesem Rechner (Pfade relativ zum gemeinsamen Bot-Ordner). Laeuft eine,
# setzt die Zwillingsrunde aus: Optimierer und Zwillinge sollen den MiniPC nie gleichzeitig belasten. Marken aelter als
# 12 h stammen von abgebrochenen Laeufen (z. B. OOM) und zaehlen nicht.
OPTIMIERER_MARKEN = ['mbot/artifacts/cache/.optimization_in_progress', 'stbot/data/cache/.optimization_in_progress',
                     'zerobot/data/cache/.optimization_in_progress', 'fibot/.optimization_in_progress',
                     'dnabot/artifacts/cache/.optimization_in_progress', 'ltbbot/data/cache/.optimization_in_progress',
                     'ltbbot/data/cache/.parameter_search_in_progress', 'jaegerbot/artifacts/db/.optimization_in_progress']


def _optimierung_laeuft(max_alter_h=12):
    """Name des Bots, dessen Optimierung gerade laeuft, sonst None."""
    basis = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    jetzt = time.time()
    for rel in OPTIMIERER_MARKEN:
        try:
            if jetzt - os.path.getmtime(os.path.join(basis, rel)) < max_alter_h * 3600:
                return rel.split('/')[0]
        except OSError:
            pass
    return None


def run_strategy(python_exe: str, symbol: str, timeframe: str, mode: str, wait: bool = True,
                 zwilling: bool = False):
    """Startet run.py als Subprocess. Falls wait=True: wartet bis Prozess fertig.
    zwilling=True: MBOT_ZWILLING=1 -> Papierkonto statt Bitget (run.py / trade_manager.py)."""
    cmd = [python_exe, RUN_SCRIPT, '--symbol', symbol, '--timeframe', timeframe, '--mode', mode]
    env = dict(os.environ, MBOT_ZWILLING='1' if zwilling else '0')
    logging.info(f"Starte{' (ZWILLING)' if zwilling else ''}: {' '.join(cmd)}")
    if zwilling and not _speicher_abwarten(logging.info):
        return
    try:
        if wait:
            result = subprocess.run(cmd, timeout=120, env=env)
            if result.returncode != 0:
                logging.warning(f"run.py fuer {symbol} beendet mit Code {result.returncode}")
        else:
            subprocess.Popen(cmd, env=env)
    except subprocess.TimeoutExpired:
        logging.error(f"Timeout bei {symbol} ({mode}) nach 120s")
    except Exception as e:
        logging.error(f"Fehler beim Starten von run.py fuer {symbol}: {e}")


def _record_team(active_strategies: list):
    """Teamhistorie: welches Portfolio ab wann live lief (fuer Live-vs-Backtest-Abgleich)."""
    try:
        sys.path.insert(0, os.path.join(PROJECT_ROOT, 'src'))
        from mbot.utils.team_history import record_team, strategy_key
        keys = [strategy_key(s['symbol'], s['timeframe']) for s in active_strategies]
        if record_team(keys, source='master_runner'):
            logging.info(f"Teamhistorie: neues Team aufgezeichnet ({len(keys)} Strategien).")
    except Exception as e:
        logging.warning(f"Teamhistorie nicht geschrieben: {e}")


class _ZwillingMarke(logging.Filter):
    """Zwillingsrunde im master_runner.log mit [ZWILLING] markieren (der Tagesabgleich ueberspringt diese Zeilen)."""
    def filter(self, record):
        record.msg = f"[ZWILLING] {record.msg}"
        return True


def handelsrunde(python_exe: str, active_strategies: list, max_open_positions: int, zwilling: bool = False):
    """FALL A (Positions-Check) + FALL B (Signal-Check) fuer Echtgeld oder den Papier-Zwilling."""
    positions_path = ZWILLING_POSITIONS_PATH if zwilling else ACTIVE_POSITIONS_PATH
    active_strategy_keys = {(s['symbol'], s['timeframe']) for s in active_strategies}

    # ==========================================================
    # FALL A: Position-Check fuer ALLE getrackten Positionen
    # ==========================================================
    # WICHTIG: auch Positionen pruefen, deren (symbol, timeframe) nicht mehr
    # in active_strategies steht (z.B. weil der Auto-Optimizer die Strategie
    # inzwischen entfernt/umkonfiguriert hat). Werden solche "verwaisten"
    # Positionen NIE gecheckt, bleibt der zugehoerige SL- oder TP-Trigger
    # (das jeweils nicht ausgeloeste Gegenstueck) fuer immer auf der Boerse
    # stehen -> Ghost-Trigger. Der Housekeeper (in --mode check) raeumt das
    # zuverlaessig auf, sobald die Exchange keine offene Position mehr zeigt.
    all_positions = read_active_positions(positions_path)
    orphaned      = [p for p in all_positions
                     if (p.get('symbol'), p.get('timeframe')) not in active_strategy_keys]

    for p in orphaned:
        logging.warning(
            f"  Verwaiste Position (nicht mehr in active_strategies): "
            f"{p.get('symbol')} ({p.get('timeframe')}) - wird trotzdem geprueft/aufgeraeumt."
        )

    if all_positions:
        logging.info(f"Offene Trades: {len(all_positions)} -> Pruefe alle Positionen (inkl. verwaister)...")
        for pos in all_positions:
            sym = pos.get('symbol')
            tf  = pos.get('timeframe')
            if not sym or not tf:
                continue
            logging.info(f"  Position-Check: {sym} ({tf})")
            run_strategy(python_exe, sym, tf, mode='check', wait=True, zwilling=zwilling)
    else:
        logging.info("Keine offenen Trades.")

    # ==========================================================
    # FALL B: Signal-Check fuer freie Strategien
    # ==========================================================
    # Aktuellen State nach den Checks neu einlesen (ALLE Positionen zaehlen
    # fuer max_open_positions/Symbol-Sperre, nicht nur die aktiven Strategien -
    # eine verwaiste Position blockiert weiterhin Kapital/das Symbol).
    all_positions = read_active_positions(positions_path)
    busy_symbols  = {p.get('symbol') for p in all_positions if p.get('symbol')}
    active_keys   = {(p.get('symbol'), p.get('timeframe')) for p in all_positions}
    num_open      = len(all_positions)

    if num_open >= max_open_positions:
        logging.info(f"Max. Positionen ({max_open_positions}) belegt. Kein Signal-Check.")
        return

    logging.info(
        f"Offene Trades: {num_open}/{max_open_positions}. "
        f"Pruefe Signale fuer freie Strategien..."
    )

    for strategy in active_strategies:
        sym = strategy.get('symbol')
        tf  = strategy.get('timeframe')

        if not sym or not tf:
            logging.warning(f"Unvollstaendige Strategie: {strategy}")
            continue

        if (sym, tf) in active_keys:
            logging.info(f"  {sym} ({tf}): bereits in Trade, ueberspringe.")
            continue

        if sym in busy_symbols:
            logging.info(
                f"  {sym} ({tf}): Symbol hat noch eine andere getrackte Position "
                f"(vermutlich verwaist) - ueberspringe zur Sicherheit."
            )
            continue

        logging.info(f"  Signal-Check: {sym} ({tf})")
        run_strategy(python_exe, sym, tf, mode='signal', wait=True, zwilling=zwilling)

        # State neu einlesen um aktuellen Stand zu kennen
        all_positions = read_active_positions(positions_path)
        busy_symbols  = {p.get('symbol') for p in all_positions if p.get('symbol')}
        active_keys   = {(p.get('symbol'), p.get('timeframe')) for p in all_positions}
        num_open      = len(all_positions)

        if num_open >= max_open_positions:
            logging.info(f"Max. Positionen ({max_open_positions}) erreicht. Stoppe Signal-Suche.")
            break

        time.sleep(1)


def main():
    logging.info("=" * 55)
    logging.info("mbot Master Runner (Multi-Position)")
    logging.info("=" * 55)

    # --- Python-Interpreter ---
    python_exe = os.path.join(PROJECT_ROOT, '.venv', 'bin', 'python3')
    if not os.path.exists(python_exe):
        python_exe = os.path.join(PROJECT_ROOT, '.venv', 'Scripts', 'python.exe')
    if not os.path.exists(python_exe):
        python_exe = sys.executable
        logging.warning(f"Kein .venv gefunden, verwende: {python_exe}")

    # --- Auto-Optimizer im Hintergrund pruefen ---
    if os.path.exists(AUTO_OPT_SCRIPT):
        logging.info("[Auto-Optimizer] Pruefe ob Optimierung faellig...")
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, 'auto_optimizer_trigger.log'), 'a') as log_f:
            subprocess.Popen(
                [python_exe, AUTO_OPT_SCRIPT],
                stdout=log_f,
                stderr=subprocess.STDOUT,
            )

    # --- Taeglicher Live-vs-Backtest-Abgleich im Hintergrund (prueft selbst, ob faellig) ---
    daily_check = os.path.join(PROJECT_ROOT, 'daily_live_vs_backtest_check.py')
    if os.path.exists(daily_check):
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, 'daily_live_vs_backtest_check.log'), 'a') as log_f:
            subprocess.Popen([python_exe, daily_check], stdout=log_f, stderr=subprocess.STDOUT)

    # --- Settings laden ---
    try:
        with open(os.path.join(PROJECT_ROOT, 'settings.json'), 'r') as f:
            settings = json.load(f)
        with open(os.path.join(PROJECT_ROOT, 'secret.json'), 'r') as f:
            secrets = json.load(f)
    except FileNotFoundError as e:
        logging.critical(f"Datei nicht gefunden: {e}")
        return
    except json.JSONDecodeError as e:
        logging.critical(f"JSON-Fehler: {e}")
        return

    if not secrets.get('mbot'):
        logging.critical("Keine 'mbot'-Accounts in secret.json gefunden.")
        return

    live_settings      = settings.get('live_trading_settings', {})
    use_auto_optimizer = live_settings.get('use_auto_optimizer_results', False)
    max_open_positions = int(live_settings.get('max_open_positions', 10))

    if use_auto_optimizer:
        logging.info("Modus: Auto-Optimizer (Strategien aus settings.json active_strategies).")
    else:
        logging.info("Modus: Manuell (Strategien aus settings.json active_strategies).")
    active_strategies = [s for s in live_settings.get('active_strategies', [])
                         if isinstance(s, dict) and s.get('active')]

    if not active_strategies:
        logging.warning("Keine aktiven Strategien gefunden.")
        return

    logging.info(f"Aktive Strategien: {len(active_strategies)} | Max. Positionen: {max_open_positions}")
    _record_team(active_strategies)

    handelsrunde(python_exe, active_strategies, max_open_positions)
    # Der Papier-Zwilling laeuft NICHT hier, sondern versetzt per eigenem Cron: master_runner.py --zwilling
    logging.info("Master Runner beendet.")


def zwilling_main():
    """Nur der Papier-Zwilling (settings.json "echtgeld": {"aktiv": true, "zwilling": true}), aufgerufen mit
    --zwilling von einem eigenen, versetzten Cron-Eintrag; Strategien nacheinander (handelsrunde wartet je
    run.py). Keine Optimizer, kein Tagesabgleich, keine Schluessel."""
    with open(os.path.join(PROJECT_ROOT, 'settings.json'), 'r') as f:
        settings = json.load(f)
    if not zwilling_aktiv(settings):
        return
    opt = _optimierung_laeuft()
    if opt:
        print(f"[ZWILLING] Optimierung von {opt} laeuft -- Zwillingsrunde ausgesetzt", flush=True)
        return
    python_exe = os.path.join(PROJECT_ROOT, '.venv', 'bin', 'python3')
    if not os.path.exists(python_exe):
        python_exe = os.path.join(PROJECT_ROOT, '.venv', 'Scripts', 'python.exe')
    if not os.path.exists(python_exe):
        python_exe = sys.executable
    live_settings = settings.get('live_trading_settings', {})
    active_strategies = [s for s in live_settings.get('active_strategies', [])
                         if isinstance(s, dict) and s.get('active')]
    marke = _ZwillingMarke()
    logging.getLogger().addFilter(marke)
    try:
        logging.info("Papier-Zwilling (artifacts/papier/konto.json)")
        if active_strategies:
            handelsrunde(python_exe, active_strategies, int(live_settings.get('max_open_positions', 10)),
                         zwilling=True)
        logging.info("Zwilling beendet.")
    except Exception as e:
        logging.error(f"Zwilling-Fehler: {e}", exc_info=True)
    finally:
        logging.getLogger().removeFilter(marke)


if __name__ == '__main__':
    if '--zwilling' in sys.argv:
        zwilling_main()
    else:
        main()
