#!/bin/bash
# mbot v2 -- Installation
echo "=== mbot v2 Installation ==="
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
mkdir -p logs artifacts/tracker artifacts/cache/kerzen_1h
chmod +x *.sh
if [ ! -f "secret.json" ]; then
    echo "WARNUNG: secret.json fehlt (Bitget-Schluessel unter \"mbot\", Telegram unter \"telegram\")."
fi
echo ""
echo "Kerzen-Cache einmalig fuellen (ca. 600 Tage, 69 Coins, dauert einige Minuten):"
echo "  .venv/bin/python3 run_backtest.py --von $(date -u -d '-30 days' +%F 2>/dev/null || echo 2026-01-01)"
echo "Cronjob (alle 15 Minuten; der Bot handelt nur direkt nach 00/08/12/16 UTC):"
echo "  */15 * * * * /usr/bin/flock -n $(pwd)/mbot.lock /bin/sh -c \"sleep 5; cd $(pwd) && .venv/bin/python3 master_runner.py >> logs/cron.log 2>&1\""
