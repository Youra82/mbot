#!/bin/bash
# mbot v2 -- Status: offene Positionen (Tracker), letzter Kerzenschluss-Scan, letzte Log-Zeilen
PROJECT_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" &> /dev/null && pwd)
cd "$PROJECT_ROOT"
PY=.venv/bin/python3; [ -x "$PY" ] || PY=python3
$PY - <<'PYEOF'
import json, os, sys
sys.path.insert(0, 'src')
from mbot.v2 import handel, regeln as R
print("=" * 70)
print(" mbot v2 -- Status")
print(f" Regeln: k {R.K_SPANNE} | SL {R.SL_ATR} ATR | TP {R.TP_ATR} ATR | Hebel {R.HEBEL} | Risiko {R.RISIKO_PCT} % | "
      f"max. {R.MAX_POSITIONEN} | {len(R.COINS)} Coins | {'/'.join(R.TIMEFRAMES)}")
print("=" * 70)
for zw, name in ((False, 'Echtgeld'), (True, 'Papier-Zwilling')):
    pos, z = handel.positionen_lesen(zw), handel.zustand_lesen(zw)
    print(f"\n[{name}] v2-Start: {z.get('v2_start', '-')} | letzter Kerzenschluss: {z.get('letzte_grenze', '-')} "
          f"| letzter Scan: {z.get('letzter_scan', '-')}")
    if not pos:
        print("  keine offenen Positionen")
    for p in pos:
        print(f"  {p['coin']:8s} {p['tf']:3s} {p['seite_txt']:5s} Entry {p['entry']:<12.6g} SL {p['sl']:<12.6g} "
              f"TP {p['tp']:<12.6g} Menge {p['kontrakte']:g} Hebel {p['hebel']}x seit {p['eroeffnet'][:16]}")
PYEOF
echo; echo "--- letzte Log-Zeilen (logs/mbot.log) ---"
tail -n 15 logs/mbot.log 2>/dev/null || echo "(noch kein Log)"
