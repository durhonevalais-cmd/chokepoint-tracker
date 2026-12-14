#!/usr/bin/env python3
"""Refresh raw/ from the IMF PortWatch ArcGIS API (free; IMF PortWatch terms apply).

PortWatch allows 10,000 "request units" a minute and a query costs about one unit per row it scans,
so this asks for one month at a time, a few seconds apart, and only re-fetches the last three
months once the history is saved (older months do not change).
    python fetch_portwatch.py           # update
    python fetch_portwatch.py --full    # re-fetch every month since Jan 2025 (about 4 minutes)
then `python build_chokepoints.py`.
"""
import datetime as dt
import json
import os
import sys
import time

import requests

URL = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/Daily_Chokepoints_Data/FeatureServer/0/query"
RAW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw")
F_TANK, F_CAPM, F_CAPY, F_HZ = (os.path.join(RAW, n) for n in (
    "monthly_tanker_transits.txt", "monthly_tanker_capacity.txt", "capacity_tanker_by_year.txt", "hormuz_daily_tanker.txt"))
UA = {"User-Agent": "chokepoint-tracker/1.0 (+https://github.com/durhonevalais-cmd/chokepoint-tracker)"}
START = (2025, 1)


def q(**p):
    p.setdefault("f", "json")
    for attempt in range(2):
        r = requests.get(URL, params=p, headers=UA, timeout=(20, 60))
        r.raise_for_status()
        j = r.json()
        if "features" in j:
            return j
        if attempt == 1 or j.get("error", {}).get("code") != 429:
            raise RuntimeError(json.dumps(j)[:400])
        print("  quota reached, waiting a minute", flush=True)
        time.sleep(65)


HUB_CSV = "https://portwatch.imf.org/api/download/v1/items/3da2b9ca97684916b75c4013f95d18ab/csv?layers=0&redirect=true"


def from_hub_csv(todo):
    """Fallback when the query API is over its shared quota: PortWatch's cached full CSV download."""
    import io
    import pandas as pd
    r = requests.get(HUB_CSV, headers=UA, timeout=(20, 300))
    r.raise_for_status()
    df = pd.read_csv(io.BytesIO(r.content), low_memory=False)
    df.columns = [c.lower() for c in df.columns]
    d = pd.to_datetime(df["date"], utc=True, errors="coerce", format="mixed")
    df = df.assign(day=d.dt.date, year=d.dt.year, month=d.dt.month).dropna(subset=["day"])
    df = df[df.year >= START[0]]
    g = df.groupby(["portid", "year", "month"])[["n_tanker", "capacity_tanker"]].sum()
    stats = {(int(y), int(m)): {} for y, m in todo}
    for (pid, y, m), row in g.iterrows():
        if (int(y), int(m)) in stats:
            stats[(int(y), int(m))][pid] = (row.n_tanker, row.capacity_tanker)
    hz = {dd: int(n) for dd, n in df[df.portid == "chokepoint6"][["day", "n_tanker"]].itertuples(index=False)}
    print(f"  hub CSV: {len(df)} rows", flush=True)
    return stats, hz


def month_list(end):
    y, m, out = *START, []
    while (y, m) <= end:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def read_monthly(path):
    """{portid: {(y, m): value}} from a file of one line per chokepoint, values from Jan 2025 on."""
    out = {}
    if not os.path.exists(path):
        return out
    for line in open(path):
        if line.startswith("#") or not line.strip():
            continue
        k, *v = line.split()
        out[k] = dict(zip(month_list((2100, 12)), map(float, v)))
    return out


def write_monthly(path, data, months, header, fmt):
    order = lambda s: int(s.replace("chokepoint", ""))
    with open(path, "w") as f:
        f.write(header + "\n")
        for pid in sorted(data, key=order):
            f.write(pid + " " + " ".join(fmt(data[pid].get(m, 0)) for m in months) + "\n")


def day_of(d):
    if isinstance(d, (int, float)):
        return dt.datetime.fromtimestamp(d / 1000, dt.timezone.utc).date()
    return dt.date.fromisoformat(str(d)[:10])


def main():
    today = dt.date.today()
    months = month_list((today.year, today.month))
    tank, capm = read_monthly(F_TANK), read_monthly(F_CAPM)
    full = "--full" in sys.argv or not capm
    todo = months if full else months[-3:]
    stats = json.dumps([{"statisticType": "sum", "onStatisticField": "n_tanker", "outStatisticFieldName": "n"},
                        {"statisticType": "sum", "onStatisticField": "capacity_tanker", "outStatisticFieldName": "c"}])
    hz = {}
    if os.path.exists(F_HZ):
        for line in open(F_HZ):
            if line[:1].isdigit():
                k, *v = line.split()
                y, m = map(int, k.split("-"))
                hz.update({dt.date(y, m, i + 1): int(x) for i, x in enumerate(v)})
    got = 0
    try:
        for y, m in todo:
            rows = q(where=f"year={y} AND month={m}", groupByFieldsForStatistics="portid", outStatistics=stats)["features"]
            for a in (f["attributes"] for f in rows):
                tank.setdefault(a["portid"], {})[(y, m)] = a["n"] or 0
                capm.setdefault(a["portid"], {})[(y, m)] = a["c"] or 0
            got += bool(rows)
            print(f"  {y}-{m:02d}: {len(rows)} chokepoints", flush=True)
            time.sleep(8)
        y0, m0 = todo[0]
        rows = q(where=f"portid='chokepoint6' AND (year>{y0} OR (year={y0} AND month>={m0}))", outFields="date,n_tanker",
                 orderByFields="date", resultRecordCount=2000, returnGeometry="false")["features"]
        for a in (f["attributes"] for f in rows):
            hz[day_of(a["date"])] = int(a["n_tanker"] or 0)
    except Exception as e:
        print(f"  query API failed ({str(e)[:120]}); using the full CSV download instead", flush=True)
        st, hz_csv = from_hub_csv(months)
        got = 0
        for (y, m), per in st.items():
            for pid, (n, c) in per.items():
                tank.setdefault(pid, {})[(y, m)] = n
                capm.setdefault(pid, {})[(y, m)] = c
            got += bool(per)
        hz.update(hz_csv)
    last = max(hz)
    months = [mm for mm in months if mm <= (last.year, last.month)]
    if len(tank) < 25 or len(months) < 23 or not got:
        raise SystemExit(f"PortWatch answer looks incomplete ({len(tank)} chokepoints, {len(months)} months); raw/ left unchanged")

    span = f"{months[0][0]}-{months[0][1]:02d} .. {months[-1][0]}-{months[-1][1]:02d} (last month to day {last.day})"
    write_monthly(F_TANK, tank, months, f"# portid: SUM(n_tanker) per month, {span}", lambda v: str(int(v)))
    write_monthly(F_CAPM, capm, months, f"# portid: SUM(capacity_tanker) dwt per month, {span}", lambda v: str(round(v)))
    years = sorted({y for y, _ in months})
    capy = {pid: {y: sum(v for (yy, _), v in d.items() if yy == y and (yy, _) in months) for y in years} for pid, d in capm.items()}
    with open(F_CAPY, "w") as f:
        f.write(f"# portid: SUM(capacity_tanker) (deadweight tonnes of tankers transiting), years {years[0]}..{years[-1]}\n")
        for pid in sorted(capy, key=lambda s: int(s.replace("chokepoint", ""))):
            f.write(pid + " " + " ".join(str(round(capy[pid][y])) for y in years) + "\n")
    with open(F_HZ, "w") as f:
        f.write("# chokepoint6 daily n_tanker, one line per month starting day 1\n")
        d, cur = dt.date(*START, 1), None
        while d <= last:
            k = f"{d.year}-{d.month:02d}"
            if k != cur:
                f.write(("\n" if cur else "") + k)
                cur = k
            f.write(" " + str(hz.get(d, 0)))
            d += dt.timedelta(days=1)
        f.write("\n")
    print(f"{len(tank)} chokepoints x {len(months)} months; Hormuz to {last}")


if __name__ == "__main__":
    main()
