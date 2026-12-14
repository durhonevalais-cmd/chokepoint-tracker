#!/usr/bin/env python3
"""Refresh raw/ from the IMF PortWatch ArcGIS API (free; IMF PortWatch terms apply).

Run on your own machine or the Pi, then `python build_chokepoints.py`.
    pip install requests
    python fetch_portwatch.py
"""
import json, os, requests
URL = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/Daily_Chokepoints_Data/FeatureServer/0/query"
RAW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw")
UA = {"User-Agent": "chokepoint-cargo-tracker/0.1"}

def q(**p):
    p.setdefault("f", "json")
    r = requests.get(URL, params=p, headers=UA, timeout=60); r.raise_for_status()
    return [f["attributes"] for f in r.json()["features"]]

rows = q(where="year>2024", groupByFieldsForStatistics="portid,year,month",
         outStatistics=json.dumps([{"statisticType": "sum", "onStatisticField": "n_tanker", "outStatisticFieldName": "n"}]))
months = sorted({(r["year"], r["month"]) for r in rows})
by = {}
for r in rows:
    by.setdefault(r["portid"], {})[(r["year"], r["month"])] = r["n"]
with open(os.path.join(RAW, "monthly_tanker_transits.txt"), "w") as f:
    f.write(f"# portid: SUM(n_tanker) per month, {months[0]} .. {months[-1]}\n")
    for pid in sorted(by, key=lambda s: int(s.replace("chokepoint", ""))):
        f.write(pid + " " + " ".join(str(by[pid].get(m, 0)) for m in months) + "\n")

daily, offset = [], 0
while True:  # page through, the service caps each response
    page = q(where="portid='chokepoint6' AND year>2024", outFields="date,n_tanker",
             orderByFields="date", resultOffset=offset, resultRecordCount=1000)
    daily += page; offset += len(page)
    if len(page) < 1000: break
with open(os.path.join(RAW, "hormuz_daily_tanker.txt"), "w") as f:
    f.write("# chokepoint6 daily n_tanker, one line per month starting day 1\n")
    cur = {}
    for r in daily:
        d = r["date"][:10] if isinstance(r["date"], str) else None
        if d: cur.setdefault(d[:7], []).append(str(r["n_tanker"]))
    for k in sorted(cur): f.write(k + " " + " ".join(cur[k]) + "\n")

# Tanker deadweight tonnage per chokepoint per year (the volume proxy in build_chokepoints.py)
caps = q(where="year>2024", groupByFieldsForStatistics="portid,year",
         outStatistics=json.dumps([{"statisticType": "sum", "onStatisticField": "capacity_tanker", "outStatisticFieldName": "c"}]))
years = sorted({r["year"] for r in caps})
cy = {}
for r in caps:
    cy.setdefault(r["portid"], {})[r["year"]] = r["c"]
with open(os.path.join(RAW, "capacity_tanker_by_year.txt"), "w") as f:
    f.write(f"# portid: SUM(capacity_tanker) (deadweight tonnes of tankers transiting), years {years[0]}..{years[-1]}\n")
    for pid in sorted(cy, key=lambda s: int(s.replace("chokepoint", ""))):
        f.write(pid + " " + " ".join(str(round(cy[pid].get(y, 0) or 0)) for y in years) + "\n")
print(f"{len(by)} chokepoints x {len(months)} months; {len(daily)} Hormuz days; capacity for {years}")
