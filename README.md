# mbot v2 – Ausbruchskerzen-Portfolio (Bitget USDT-Perps)

![mbot v2: Kerzen → Signal → Reihenfolge → Größe → Order → Kontrolle](docs/images/ablauf.png)

mbot handelt **eine** feste Strategie auf 69 Coins und drei Timeframes (8h, 12h, 1d). Er wartet auf eine
**ungewöhnlich große, kräftige Kerze**, steigt direkt nach ihrem Schluss in ihre Richtung ein und hängt sofort
Stop-Loss und Gewinnziel an die Position. Es gibt keine Configs je Coin, keinen Optimierer und keine
Wochenauswahl. Alle Regeln stehen in **einer** Datei: [`src/mbot/v2/regeln.py`](src/mbot/v2/regeln.py).
Live-Handel, Papier-Zwilling, Backtest und Tagesvergleich benutzen dieselben Funktionen.

| Kurz gesagt (Stand 20.12.2026, live-genaue Simulation `mbot.v2.sim` auf Bitget-Kerzen) | |
|---|---|
| Strategie | große Kerze (≥ 2,5 × ATR, Körper ≥ 50 %) → mitgehen, SL 1,5 ATR, TP 3 ATR |
| 100 USDT ab 01.01.2026 | **458 USDT**, Höchststand 588, größter Rückgang **50 %** |
| Trades 2026 | 728, Trefferquote 40 % (TP ist doppelt so weit weg wie der SL) |
| Hebel / Risiko | 10 fest (isolated), 2 % des freien Guthabens je Trade, höchstens 20 Positionen |
| Simulation = Börse | am echten Konto geprüft (21.09.–18.12.): echt 52,1 → 67,9 USDT, Simulation 64,3; 96 % gleiche Ausstiegsart |
| live | seit 18.12.2026 12:00 UTC, dazu ein Papier-Zwilling |

---

## Inhalt

1. [So handelt der Bot](#so-handelt-der-bot)
2. [So läuft ein Trade auf dem Chart ab](#so-läuft-ein-trade-auf-dem-chart-ab)
3. [Echte Beispiele](#echte-beispiele)
4. [Ergebnis 2026](#ergebnis-2026)
5. [Positionsgröße, Hebel und Liquidation](#positionsgröße-hebel-und-liquidation)
6. [Zeitplan](#zeitplan)
7. [Alle Regeln](#alle-regeln)
8. [Live-Ablauf](#live-ablauf)
9. [Telegram](#telegram)
10. [Dateien](#dateien)
11. [Installation, Start, Update](#installation-start-update)
12. [Bilder neu erzeugen](#bilder-neu-erzeugen)

---

## So handelt der Bot

![Strategie schematisch: ruhige Kerzen, dann eine Ausbruchskerze, Einstieg nach Schluss, SL und TP](docs/images/strategie.png)

*Die Idee in einem Bild: Nach ruhigen Kerzen kommt eine Kerze, die mindestens 2,5-mal so groß ist wie die
übliche Kerzengröße (ATR) und einen kräftigen Körper hat. Grün heißt Long, rot heißt Short. mbot kauft bzw.
verkauft direkt nach dem Kerzenschluss. Der Stop-Loss liegt 1,5 ATR entfernt, das Gewinnziel 3 ATR. Ein
Gewinner bringt also doppelt so viel, wie ein Verlierer kostet.*

Die vier Bedingungen für ein Signal:

| | Bedingung | Bedeutung |
|---|---|---|
| ① | Spanne (True Range) ≥ **2,5 × ATR** der Vorkerze | die Kerze ist ungewöhnlich groß |
| ② | Körper ≥ **50 %** der Spanne | kein langer Docht, der Markt hat sich wirklich bewegt |
| ③ | ATR14 / ATR50 ≥ **0,985** | die Schwankung nimmt gerade zu, der Markt „wacht auf“ |
| ④ | ≥ **5 Kerzen** seit dem letzten Signal derselben Reihe | keine Signal-Häufung |

## So läuft ein Trade auf dem Chart ab

![Echter Trade NEAR 12h Long Schritt für Schritt: Signalkerze, Einstieg, SL/TP an der Börse, Überwachung, Ziel erreicht](docs/images/trade_ablauf.png)

*Ein echter Trade aus der Simulation mit dem Live-Code: NEAR 12h Long. ① Die 12h-Kerze schließt am
04.09.2026 um 12:00 UTC und erfüllt alle vier Bedingungen. ② Rund eine Minute später kauft mbot per
Market-Order (Füllpreis 2,1721). ③ SL (1,9834) und TP (2,5494) liegen sofort als Trigger-Orders an der Börse,
berechnet ab dem echten Füllpreis. Bei Hebel 10 läge die Liquidation bei 1,9657, also knapp hinter dem SL.
④ Alle 15 Minuten prüft der Bot, ob beide Orders noch da sind. ⑤ Nach 107 Stunden wird das Ziel erreicht:
+16,84 USDT.*

## Echte Beispiele

![Sechs echte Trades 2026: Long und Short, Gewinner und Verlierer, auf 8h, 12h und 1d](docs/images/beispiele.png)

*Sechs Trades aus 2026, je drei Long und drei Short, auf allen drei Timeframes. Die umrahmte Kerze ist die
Signalkerze. Gelb ist der Einstieg, grün das Ziel, rot der Stop-Loss. Verlierer gehören dazu: Weniger als
jeder zweite Trade trifft. Das reicht, weil das Ziel doppelt so weit weg ist wie der Stop.*

## Ergebnis 2026

![100 USDT ab 01.01.2026 bis heute: Kontostand und Monatsergebnisse](docs/images/equity_2026.png)

*100 USDT Startkapital, alle Signale, die der Live-Code ab 01.01.2026 gehandelt hätte. Gebühr 0,06 %,
Schlupf, Liquidation und die Grenzen „max. 20 Positionen“ und „ein Trade je Coin“ sind eingerechnet. Die
Kurve schwankt stark: Im Oktober gingen 41 % verloren. Das ist der Preis für Hebel 10 und 2 % Risiko.*

![Woher der Gewinn kommt: Ausstiegsarten, Gewinn je Timeframe, Long gegen Short](docs/images/ergebnisse.png)

*Woher der Gewinn kommt: 288 Trades endeten am Ziel, 279 am Stop-Loss und 161 durch Liquidation (bei Hebel 10
liegt sie oft knapp vor dem SL). Alle drei Timeframes und beide Richtungen tragen etwa gleich viel bei.*

| Monat 2026 | Jan | Feb | Mär | Apr | Mai | Jun | Jul | Aug | Sep | Okt | Nov | Dez |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Ergebnis | +1 % | +38 % | +1 % | −1 % | +66 % | +23 % | −11 % | +102 % | +4 % | −41 % | +22 % | +20 % |

Nicht eröffnet wurden 2026 406 Signale, weil der Coin schon belegt war, und 195, weil bereits 20 Positionen
offen waren.

## Positionsgröße, Hebel und Liquidation

![Rechenweg der Positionsgröße am Beispiel WLD: Preisleiter mit TP, Einstieg, SL, Liquidation und Balken für Guthaben, Positionswert, Margin, Risiko, Chance](docs/images/risiko.png)

*Die Größe hängt nur vom Abstand zum Stop-Loss ab: Menge = 2 % des freien Guthabens ÷ SL-Abstand. Bei
100 USDT riskiert ein Trade also 2 USDT und kann 4 USDT gewinnen. Der Hebel 10 bestimmt nur, wie viel
Margin gebunden wird (hier 2,25 USDT). Liegt die Liquidation vor dem SL, endet der Trade dort. Das ist so
gewollt und in der Simulation eingerechnet.*

## Zeitplan

![Wann mbot einsteigt: Kerzenschlüsse 00, 08, 12 und 16 UTC für 8h, 12h und 1d](docs/images/zeitplan.png)

*Signale gibt es nur direkt nach einem Kerzenschluss: 8h um 00/08/16 UTC, 12h um 00/12 UTC, 1d um 00 UTC.
Der Cron läuft alle 15 Minuten. Mehr als 20 Minuten nach dem Kerzenschluss wird nicht mehr eingestiegen.*

## Alle Regeln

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

**Papier-Zwilling:** `master_runner.py --zwilling` (eigener Cron, Papierkonto `artifacts/papier/konto.json`,
Tracker `artifacts/tracker_zwilling`, keine Orders, kein Telegram). Schalter in `settings.json` →
`echtgeld.zwilling`. Der Zwilling handelt auch während einer laufenden Optimierung anderer Bots, wenn eine
Kerze frisch geschlossen hat.

## Telegram

Bei jedem Echtgeld-Einstieg schickt mbot zwei Nachrichten:

- **Text:** Coin, Richtung, Timeframe, Füllpreis, SL, TP, Hebel, Menge.
- **Chart** ([`src/mbot/v2/chart.py`](src/mbot/v2/chart.py)): die letzten 40 Kerzen des Signal-Timeframes,
  die umrahmte Signalkerze, Linien für Einstieg, SL, TP und Liquidation und eine Infobox mit Spanne/ATR,
  Körperanteil, ATR14/ATR50, SL-/TP-Abstand in %, Hebel und Risiko.

Schlägt der Chart fehl, wird das nur geloggt; der Handel läuft weiter. Der Papier-Zwilling sendet nichts.

## Dateien

| Datei | Inhalt |
|---|---|
| `src/mbot/v2/regeln.py` | alle Regeln, Positionsgröße, Reihenfolge, Coin-Liste |
| `src/mbot/v2/signal.py` | Kerzen bündeln, Signal finden |
| `src/mbot/v2/sim.py` | live-genaue Simulation (Ausstieg, Konto) |
| `src/mbot/v2/daten.py` | Kerzenspeicher (Bitget 1h, öffentlich) |
| `src/mbot/v2/handel.py` | Live-Handel (Positionen prüfen, Signale handeln) |
| `src/mbot/v2/chart.py` | Telegram-Chart zum Einstieg |
| `src/mbot/utils/` | Bitget-Anbindung, Papierkonto, Telegram, Fehlerwächter |
| `master_runner.py` | Einstieg für Cron |
| `run_backtest.py` | Backtest mit derselben Logik |
| `daily_live_vs_backtest_check.py` | täglicher Abgleich Live gegen Simulation |
| `show_status.sh` | offene Positionen, letzter Scan, Log |
| `docs/make_illustrations.py` | erzeugt alle Bilder dieser README |

## Installation, Start, Update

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

Wartung:

- `./update.sh` holt den GitHub-Stand. **Achtung:** Es setzt alle Dateien zurück, auch `settings.json`.
  Nur `secret.json` bleibt erhalten.
- `./show_status.sh` zeigt den Zustand.
- `./run_tests.sh` startet die Tests. Sie laufen ohne Netz und ohne Börse.
- Logs: `logs/mbot.log` (Echtgeld), `logs/mbot_zwilling.log`, `logs/cron.log`.

## Bilder neu erzeugen

```bash
python docs/make_illustrations.py                 # alle Bilder
python docs/make_illustrations.py equity risiko   # nur einzelne
```

Braucht matplotlib und den Kerzenspeicher (`artifacts/cache/kerzen_1h`). Der Backtest ab 01.01.2026 läuft
einmal und wird für alle Bilder wiederverwendet. Namen: `ablauf`, `strategie`, `trade_ablauf`, `beispiele`,
`equity`, `ergebnisse`, `risiko`, `zeitplan`.
