"""Refresh the market series transmission.py reads from raw/ (run daily, on a normal machine).

  raw/brent_fred.csv        FRED DCOILBRENTEU (or EIA RBRTE if FRED is slow), Brent spot, $/bbl, daily
  raw/ttf_monthly_fred.csv  FRED PNGASEUUSDM, TTF gas, $/MMBtu, monthly
  raw/boe_rates.csv         BoE database IUDBEDR (Bank Rate), IUDSNPY (5y gilt), IUDMNPY (10y gilt)
  raw/boe_infl_sonia.csv    BoE database IUDSIZC (5y implied RPI inflation), IUDSOIA (SONIA)
  raw/de2y_bundesbank.csv   Bundesbank BBSIS German 2-year zero-coupon yield

Each source is independent: if one fails, its old file is kept and the run carries on.
Usage:  python fetch_macro.py        Needs: requests, pandas.
"""
import io
import sys
import time
from pathlib import Path

import pandas as pd
import requests

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
START = "2025-01-01"
UA = {"User-Agent": "Mozilla/5.0 (compatible; macro-research-script/1.0)"}


def get(url, tries=2, read=90, **kw):
    for attempt in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=(20, read), **kw)
            r.raise_for_status()
            return r
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(15)


def eia_brent():
    """Fallback when FRED is slow from cloud machines: EIA's daily Brent spot spreadsheet (no key needed)."""
    blob = get("https://www.eia.gov/dnav/pet/hist_xls/RBRTEd.xls").content
    df = pd.read_excel(io.BytesIO(blob), sheet_name="Data 1", skiprows=2)
    df.columns = ["date", "brent"]
    df = df.dropna()
    df = df[pd.to_datetime(df.date) >= START].assign(date=lambda x: pd.to_datetime(x.date).dt.strftime("%Y-%m-%d"))
    df.to_csv(RAW / "brent_fred.csv", index=False)
    return f"{len(df)} rows to {df.date.iloc[-1]} (EIA)"


def brent():
    try:
        return fred("DCOILBRENTEU", "brent", "brent_fred.csv")
    except Exception as e:
        print(f"     FRED failed ({type(e).__name__}); trying EIA")
        return eia_brent()


def fred(series, col, out, monthly=False):
    t = get("https://fred.stlouisfed.org/graph/fredgraph.csv", tries=1, read=60, params={"id": series, "cosd": START}).text
    df = pd.read_csv(io.StringIO(t))
    df.columns = ["date", col]
    df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna()
    if monthly:
        df = df.assign(month=pd.to_datetime(df.date).dt.strftime("%Y-%m"))[["month", col]]
    df.to_csv(RAW / out, index=False)
    return f"{len(df)} rows to {df.iloc[-1, 0]}"


def boe(codes, out):
    params = {"csv.x": "yes", "Datefrom": pd.Timestamp(START).strftime("%d/%b/%Y"), "Dateto": "now",
              "SeriesCodes": ",".join(codes), "CSVF": "TN", "UsingCodes": "Y", "VPD": "Y", "VFD": "N"}
    t = get("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp", params=params).text
    df = pd.read_csv(io.StringIO(t))
    if "DATE" not in df.columns or not set(codes) <= set(df.columns):
        raise RuntimeError(f"unexpected columns {list(df.columns)[:6]}")
    df = df[["DATE"] + codes]
    df.to_csv(RAW / out, index=False)
    return f"{len(df)} rows to {df.DATE.iloc[-1]}"


def bundesbank():
    key = "BBSIS/D.I.ZST.ZI.EUR.S1311.B.A604.R02XX.R.A.A._Z._Z.A"
    j = get(f"https://api.statistiken.bundesbank.de/rest/data/{key}", params={"format": "json", "startPeriod": START}).json()
    data = j.get("data", j)
    dates = [v["id"] for v in data["structure"]["dimensions"]["observation"][0]["values"]]
    series = next(iter(data["dataSets"][0]["series"].values()))["observations"]
    rows = [(dates[int(i)], float(v[0])) for i, v in series.items() if v and v[0] is not None]
    df = pd.DataFrame(sorted(rows), columns=["date", "de2y"])
    df.to_csv(RAW / "de2y_bundesbank.csv", index=False)
    return f"{len(df)} rows to {df.date.iloc[-1]}"


JOBS = [
    ("Brent (FRED, else EIA)", brent),
    ("TTF monthly (FRED)", lambda: fred("PNGASEUUSDM", "ttf_usd_mmbtu", "ttf_monthly_fred.csv", monthly=True)),
    ("Bank Rate + gilts (BoE)", lambda: boe(["IUDBEDR", "IUDSNPY", "IUDMNPY"], "boe_rates.csv")),
    ("Inflation + SONIA (BoE)", lambda: boe(["IUDSIZC", "IUDSOIA"], "boe_infl_sonia.csv")),
    ("German 2y (Bundesbank)", bundesbank),
]

if __name__ == "__main__":
    RAW.mkdir(exist_ok=True)
    bad = 0
    for name, job in JOBS:
        try:
            print(f"OK   {name}: {job()}")
        except Exception as e:
            bad += 1
            print(f"FAIL {name}: {e}  (kept the old file)")
    sys.exit(1 if bad == len(JOBS) else 0)
