# master_runner.py
"""
mbot v2 -- Master Runner (Cron alle 15 Minuten).

Ablauf je Lauf (src/mbot/v2/handel.py):
  1. Offene Positionen pruefen (geschlossene austragen + Telegram, fehlende SL/TP neu setzen).
  2. Direkt nach einem Kerzenschluss (00/08/12/16 UTC): Signale aller 69 Coins auf 8h/12h/1d suchen und
     handeln -- Regeln ausschliesslich aus src/mbot/v2/regeln.py.
  3. Taeglicher Live-vs-Backtest-Abgleich im Hintergrund (prueft selbst, ob faellig).

  python3 master_runner.py             Echtgeld (secret.json "mbot")
  python3 master_runner.py --zwilling  Papier-Zwilling (settings.json echtgeld.zwilling, artifacts/papier/konto.json)
"""
import json
import logging
import os
import subprocess
import sys
from logging.handlers import RotatingFileHandler

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(PROJECT_ROOT, 'src'))
LOG_DIR = os.path.join(PROJECT_ROOT, 'logs')
PAPIER_KONTO = os.path.join(PROJECT_ROOT, 'artifacts', 'papier', 'konto.json')


def _logger(zwilling: bool) -> logging.Logger:
    os.makedirs(LOG_DIR, exist_ok=True)
    log = logging.getLogger('mbot')
    if not log.handlers:
        log.setLevel(logging.INFO)
        fh = RotatingFileHandler(os.path.join(LOG_DIR, 'mbot_zwilling.log' if zwilling else 'mbot.log'),
                                 maxBytes=5 * 1024 * 1024, backupCount=5)
        fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
        log.addHandler(fh)
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter('%(asctime)s %(levelname)s: %(message)s', datefmt='%H:%M:%S'))
        log.addHandler(sh)
        log.propagate = False
        for name in ('mbot.v2.daten', 'mbot.utils.exchange'):
            logging.getLogger(name).handlers = log.handlers
            logging.getLogger(name).setLevel(logging.INFO)
            logging.getLogger(name).propagate = False
    return log


def _json(pfad):
    with open(pfad, encoding='utf-8') as f:
        return json.load(f)


def zwilling_aktiv(settings: dict) -> bool:
    eg = settings.get('echtgeld') if isinstance(settings.get('echtgeld'), dict) else {}
    return bool(eg.get('aktiv', True)) and eg.get('zwilling') is True


def _optimierung_laeuft(max_alter_h=12):
    """Laeuft gerade die Optimierung eines anderen Bots (Marke .*_in_progress)? Dann setzt der Zwilling aus,
    damit der MiniPC nie doppelt belastet wird."""
    import glob
    import time as _t
    basis = os.path.dirname(PROJECT_ROOT)
    for muster in ('*', '*/*', '*/*/*'):
        for p in glob.glob(os.path.join(basis, muster, '.*_in_progress')):
            try:
                if _t.time() - os.path.getmtime(p) < max_alter_h * 3600:
                    return os.path.relpath(p, basis).split(os.sep)[0]
            except OSError:
                pass
    return None


def _tagesabgleich_starten(python_exe):
    skript = os.path.join(PROJECT_ROOT, 'daily_live_vs_backtest_check.py')
    if os.path.exists(skript):
        with open(os.path.join(LOG_DIR, 'daily_live_vs_backtest_check.log'), 'a') as f:
            subprocess.Popen([python_exe, skript], stdout=f, stderr=subprocess.STDOUT)


def lauf(zwilling: bool = False):
    from mbot.utils.exchange import Exchange, PapierExchange
    from mbot.utils.guardian import guardian_decorator
    from mbot.v2 import handel

    log = _logger(zwilling)
    settings = _json(os.path.join(PROJECT_ROOT, 'settings.json'))
    if zwilling:
        if not zwilling_aktiv(settings):
            return
        opt = _optimierung_laeuft()
        if opt:
            if not handel.kerzenschluss_offen(zwilling=True):
                log.info(f"[ZWILLING] Optimierung von {opt} laeuft -- Zwillingsrunde ausgesetzt")
                return
            # Kerzenschluss steht an: sonst verpasst der Zwilling Signale, die Echtgeld handelt (19.12.2026 GALA)
            log.info(f"[ZWILLING] Optimierung von {opt} laeuft, aber Kerzenschluss steht an -- Zwillingsrunde laeuft")
        from mbot.utils.papier import startkapital
        ex, tg = PapierExchange(PAPIER_KONTO, startkapital(settings)), {}
    else:
        secrets = _json(os.path.join(PROJECT_ROOT, 'secret.json'))
        if not secrets.get('mbot'):
            log.critical("Keine 'mbot'-Accounts in secret.json.")
            return
        ex, tg = Exchange(secrets['mbot'][0]), secrets.get('telegram', {})
        _tagesabgleich_starten(sys.executable)

    @guardian_decorator
    def _runde(ex, tg, log):
        handel.positionen_pruefen(ex, tg, log, zwilling)
        handel.signale_handeln(ex, tg, log, zwilling)

    log.info(f"=== mbot v2 {'Papier-Zwilling' if zwilling else 'Echtgeld'} ===")
    _runde(ex, tg, log)
    log.info("=== Ende ===")


if __name__ == '__main__':
    lauf(zwilling='--zwilling' in sys.argv)
