#!/usr/bin/env python3
"""Refresh raw/ from the IMF PortWatch ArcGIS API (free; IMF PortWatch terms apply).

Monthly and yearly sums come from the API's statistics queries; Hormuz daily counts are paged.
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
            time.sleep(65)   # the service allows a fixed number of request units a minute


def day_of(a):
    d = a.get("date")
    if isinstance(d, (int, float)):
        return dt.datetime.fromtimestamp(d / 1000, dt.timezone.utc).date()
    if isinstance(d, str) and len(d) >= 10:
        return dt.date.fromisoformat(d[:10])
    raise ValueError(f"unreadable date {d!r}")


def stats(year):
    out = json.dumps([{"statisticType": "sum", "onStatisticField": "n_tanker", "outStatisticFieldName": "n"},
                      {"statisticType": "sum", "onStatisticField": "capacity_tanker", "outStatisticFieldName": "c"}])
    return [f["attributes"] for f in q(where=f"year={year}", groupByFieldsForStatistics="portid,year,month",
                                       outStatistics=out)["features"]]


# PortWatch allows 10,000 "request units" a minute and a query costs roughly one unit per row it scans,
# so ask for one year at a time and wait a minute between queries.
tank, cap = {}, {}
for y in range(2025, dt.date.today().year + 1):
    for a in stats(y):
        m = (int(a["year"]), int(a["month"]))
        tank.setdefault(a["portid"], {})[m] = int(a["n"] or 0)
        cap.setdefault(a["portid"], {})[m[0]] = cap.get(a["portid"], {}).get(m[0], 0) + (a["c"] or 0)
    print(f"  {y}: done", flush=True)
    time.sleep(65)
hz, offset = {}, 0
for _ in range(5):
    j = q(where="portid='chokepoint6' AND year>2024", outFields="date,n_tanker", orderByFields="date",
          resultOffset=offset, resultRecordCount=1000, returnGeometry="false")
    page = [f["attributes"] for f in j["features"]]
    for a in page:
        hz[day_of(a)] = int(a.get("n_tanker") or 0)
    offset += len(page)
    if len(page) < 1000 and not j.get("exceededTransferLimit"):
        break
print(f"{len(tank)} chokepoints, {len(hz)} Hormuz days")

months = sorted({m for v in tank.values() for m in v})
if len(tank) < 25 or len(months) < 23 or len(hz) < 600:   # sanity check before overwriting good data
    raise SystemExit(f"PortWatch answer looks incomplete ({len(tank)} chokepoints, {len(months)} months, {len(hz)} days); raw/ left unchanged")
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
