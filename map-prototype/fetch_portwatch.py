#!/usr/bin/env python3
"""Refresh raw/ from the IMF PortWatch ArcGIS API (free; IMF PortWatch terms apply).

Pages through the daily rows since 2025 and sums them here, which avoids the API's statistics quirks.
    pip install requests
    python fetch_portwatch.py
then `python build_chokepoints.py`.
"""
import datetime as dt
import json
import os
import time

import requests

URL = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/Daily_Chokepoints_Data/FeatureServer/0/query"
RAW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw")
UA = {"User-Agent": "chokepoint-cargo-tracker/0.2"}
FIELDS = "portid,date,year,month,n_tanker,capacity_tanker"


def q(**p):
    p.setdefault("f", "json")
    for attempt in range(3):
        try:
            r = requests.get(URL, params=p, headers=UA, timeout=(20, 60))
            r.raise_for_status()
            j = r.json()
            if "features" in j:
                return j
            raise RuntimeError(json.dumps(j)[:400])
        except Exception as e:
            if attempt == 2:
                raise
            print("retrying after:", e)
            time.sleep(10)


def day_of(a):
    d = a.get("date")
    if isinstance(d, (int, float)):
        return dt.datetime.fromtimestamp(d / 1000, dt.timezone.utc).date()
    if isinstance(d, str) and len(d) >= 10:
        return dt.date.fromisoformat(d[:10])
    raise ValueError(f"unreadable date {d!r}")


rows, offset = [], 0
for _ in range(60):   # at most 60 pages of 2,000 rows; stops early when the service says there is no more
    j = q(where="year>2024", outFields=FIELDS, orderByFields="date,portid", resultOffset=offset,
          resultRecordCount=2000, returnGeometry="false")
    page = [f["attributes"] for f in j["features"]]
    rows += page
    offset += len(page)
    print(f"  page {_ + 1}: {len(page)} rows", flush=True)
    if not page or (len(page) < 2000 and not j.get("exceededTransferLimit")):
        break
print(f"{len(rows)} daily rows")

tank, cap, hz = {}, {}, {}
for a in rows:
    d, pid = day_of(a), a["portid"]
    m = (d.year, d.month)
    tank.setdefault(pid, {})[m] = tank.get(pid, {}).get(m, 0) + (a.get("n_tanker") or 0)
    cap.setdefault(pid, {})[d.year] = cap.get(pid, {}).get(d.year, 0) + (a.get("capacity_tanker") or 0)
    if pid == "chokepoint6":
        hz[d] = a.get("n_tanker") or 0

months = sorted({m for v in tank.values() for m in v})
years = sorted({y for v in cap.values() for y in v})
order = lambda s: int(s.replace("chokepoint", ""))
last = max(hz)

with open(os.path.join(RAW, "monthly_tanker_transits.txt"), "w") as f:
    f.write(f"# portid: SUM(n_tanker) per month, {months[0]} .. {months[-1]} (last month to day {last.day})\n")
    for pid in sorted(tank, key=order):
        f.write(pid + " " + " ".join(str(tank[pid].get(m, 0)) for m in months) + "\n")
with open(os.path.join(RAW, "capacity_tanker_by_year.txt"), "w") as f:
    f.write(f"# portid: SUM(capacity_tanker) (deadweight tonnes of tankers transiting), years {years[0]}..{years[-1]}\n")
    for pid in sorted(cap, key=order):
        f.write(pid + " " + " ".join(str(round(cap[pid].get(y, 0))) for y in years) + "\n")
with open(os.path.join(RAW, "hormuz_daily_tanker.txt"), "w") as f:
    f.write("# chokepoint6 daily n_tanker, one line per month starting day 1\n")
    d, cur = min(hz), None
    while d <= last:
        k = f"{d.year}-{d.month:02d}"
        if k != cur:
            f.write(("\n" if cur else "") + k)
            cur = k
        f.write(" " + str(hz.get(d, 0)))
        d += dt.timedelta(days=1)
    f.write("\n")
print(f"{len(tank)} chokepoints x {len(months)} months, years {years}; Hormuz to {last}")
