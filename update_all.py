"""Refresh every data file behind the tracker, in order. Run once a day (by hand, a scheduled task, or GitHub Actions).

    python update_all.py

Steps (each runs even if an earlier one fails; the old data stays in place):
  1. map-prototype/fetch_portwatch.py    IMF PortWatch chokepoint transits
  2. map-prototype/build_chokepoints.py  -> site/data/chokepoints.json (map)
  3. macro/fetch_macro.py                Brent, TTF monthly, Bank Rate, gilts, German 2y
  4. macro/fetch_boe_curves.py           BoE OIS and gilt curves
  5. macro/fetch_acer_gas.py             daily gas price
  6. macro/transmission.py               analysis -> site/data/macro.json (UK rates tab)
Needs: requests, pandas, openpyxl, pypdf, numpy, statsmodels, matplotlib.
"""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS = [
    ("map-prototype", "fetch_portwatch.py"),
    ("map-prototype", "build_chokepoints.py"),
    ("macro", "fetch_macro.py"),
    ("macro", "fetch_boe_curves.py"),
    ("macro", "fetch_acer_gas.py"),
    ("macro", "transmission.py"),
]

results = []
for folder, script in STEPS:
    t = time.time()
    print(f"\n=== {folder}/{script}", flush=True)
    try:
        code = subprocess.run([sys.executable, "-u", script], cwd=ROOT / folder, timeout=600).returncode
    except subprocess.TimeoutExpired:
        print("  stopped after 10 minutes")
        code = -1
    results.append((f"{folder}/{script}", code, time.time() - t))

print("\nSummary")
for name, code, secs in results:
    print(f"  {'ok  ' if code == 0 else 'FAIL'} {name} ({secs:.0f}s)")
sys.exit(0 if all(c == 0 for _, c, _ in results) else 1)
