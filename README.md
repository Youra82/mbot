# mbot v2 – Ausbruchskerzen-Portfolio (Bitget USDT-Perps)

mbot handelt **eine** feste Strategie auf 69 Coins und drei Timeframes. Es gibt keine Configs je Coin,
keinen Optimierer und keine Wochenauswahl. Alle Regeln stehen in **einer** Datei:
[`src/mbot/v2/regeln.py`](src/mbot/v2/regeln.py). Live-Handel, Backtest und Tagesvergleich benutzen
dieselben Funktionen.

## Strategie

| Teil | Regel |
|---|---|
| Kerzen | Bitget-1h-Kerzen, UTC-ausgerichtet gebündelt zu **8h** (00/08/16), **12h** (00/12), **1d** (00) |
| Signal | Kerzenspanne (True Range) ≥ **2,5 × ATR** der Vorkerze (ATR = EMA14 der True Range) |
| | Körper ≥ **50 %** der Spanne (Hoch – Tief) |
| | ATR14/ATR50 (Mittel der True Range) ≥ **0,985** |
| | mindestens **5 Kerzen** Abstand zum letzten Signal derselben Reihe; die ersten 110 Kerzen zählen nicht |
| Richtung | Farbe der Signalkerze: grün = Long, rot = Short |
| Einstieg | Market-Order direkt nach Kerzenschluss |
| Ausstieg | SL **1,5 × ATR**, TP **3 × ATR** ab dem echten Füllpreis (Trigger-Market, Mark-Preis) |
| Hebel | **10** fest, isolated. Nur WOO: 5 (Bitget-Höchsthebel). Die Liquidation darf vor dem SL liegen. |
| Größe | **2 %** des freien Guthabens / SL-Abstand; abgerundet auf Bitget-Mengenstellen |
| | Größe über der Margin-Grenze (frei × Hebel / Kurs × 0,99) → **kein** Trade |
| | unter Bitget-Minimum oder < 5 USDT → kein Trade |
| Positionen | höchstens **20**, je Coin **eine** |
| Gleichzeitige Signale | 1d vor 12h vor 8h, dann größere Kerze (Spanne/ATR) zuerst |
| Coins | 69 Coins (Pool A), Liste in `regeln.py` |

Festgelegt am 18.12.2026 (Forschung Runde 32, Kandidat A0). Geprüft mit der am echten mbot-Konto gemessenen
Mechanik (Gebühr 0,06 %, Einstieg +0,03 %, SL 0,03 % / TP 0,01 % Schlupf, Liquidation, freies Guthaben).

## Live-Ablauf

Cron alle 15 Minuten → `master_runner.py`:

1. **Positionen prüfen.** Geschlossene Positionen werden ausgetragen (Telegram mit Ergebnis), Rest-Orders
   storniert. Fehlende SL/TP werden aus dem Tracker neu gesetzt. Liegt der Kurs schon jenseits, wird
   geschlossen. Positionen ohne v2-Tracker werden nicht angefasst, zählen aber als belegt.
2. **Signale handeln**, nur direkt nach einem Kerzenschluss (00/08/12/16 UTC):
   - 20 s warten, dann die 1h-Kerzen aller 69 Coins aktualisieren (`artifacts/cache/kerzen_1h`).
   - Signale der fälligen Timeframes auf der eben geschlossenen Kerze suchen.
   - In Vorrang-Reihenfolge handeln.
   - Mehr als 20 Minuten nach dem Kerzenschluss wird nicht mehr eingestiegen (Meldung „verpasst“).
3. **Tagesvergleich Live gegen Backtest**, einmal täglich ab 05 UTC (`daily_live_vs_backtest_check.py`):
   - Telegram-Meldung und HTML-Seite.
   - Kurzfassung für das Cockpit unter `artifacts/db/reports/latest.json`.

Papier-Zwilling: `master_runner.py --zwilling` (eigener Cron, Papierkonto `artifacts/papier/konto.json`,
Tracker `artifacts/tracker_zwilling`, keine Orders, kein Telegram). Schalter in `settings.json` → `echtgeld.zwilling`.

## Dateien

| Datei | Inhalt |
|---|---|
| `src/mbot/v2/regeln.py` | alle Regeln, Positionsgröße, Reihenfolge, Coin-Liste |
| `src/mbot/v2/signal.py` | Kerzen bündeln, Signal finden |
| `src/mbot/v2/sim.py` | live-genaue Simulation (Ausstieg, Konto) |
| `src/mbot/v2/daten.py` | Kerzenspeicher (Bitget 1h, öffentlich) |
| `src/mbot/v2/handel.py` | Live-Handel (Positionen prüfen, Signale handeln) |
| `src/mbot/utils/` | Bitget-Anbindung, Papierkonto, Telegram, Fehlerwächter |
| `master_runner.py` | Einstieg für Cron |
| `run_backtest.py` | Backtest mit derselben Logik |
| `daily_live_vs_backtest_check.py` | täglicher Abgleich Live gegen Simulation |
| `show_status.sh` | offene Positionen, letzter Scan, Log |

## Installation

```bash
git clone https://github.com/Youra82/mbot.git && cd mbot
./install.sh
# secret.json: {"mbot": [{"apiKey": "...", "secret": "...", "password": "..."}], "telegram": {"bot_token": "...", "chat_id": "..."}}
.venv/bin/python3 run_backtest.py --von 2026-01-01     # füllt den Kerzenspeicher (~600 Tage) und rechnet 2026
```

Cron:

```
*/15 * * * * /usr/bin/flock -n /home/<user>/mbot/mbot.lock /bin/sh -c "sleep 5; cd /home/<user>/mbot && .venv/bin/python3 master_runner.py >> logs/cron.log 2>&1"
```

## Wartung

- `./update.sh` holt den GitHub-Stand. **Achtung:** Es setzt alle Dateien zurück, auch `settings.json`.
  Nur `secret.json` bleibt erhalten.
- `./show_status.sh` zeigt den Zustand.
- `./run_tests.sh` startet die Tests. Sie laufen ohne Netz und ohne Börse.
- Logs: `logs/mbot.log` (Echtgeld), `logs/mbot_zwilling.log`, `logs/cron.log`.
