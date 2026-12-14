"""Fetch Bank of England daily yield curves and write raw/boe_curves.csv.

Fills the two gaps the IADB series leave: a UK 2-year gilt yield and the OIS (SONIA swap) curve,
which is the cleanest read of what the market expects Bank Rate to do.

Source: Bank of England, "Yield curves" statistics (no API; zipped Excel files).
  https://www.bankofengland.co.uk/statistics/yield-curves
Terms: BoE statistics may be reused with acknowledgement ("Source: Bank of England").

Columns written (percent, continuously compounded spot rates, as the BoE publishes them):
  date, gilt_2y, gilt_5y, ois_1y, ois_2y, ois_5y, infl_5y (implied RPI inflation)

Usage
  python fetch_boe_curves.py --test        # download the current-month file only, print what it found
  python fetch_boe_curves.py               # first run: archives + current month; later runs: current month only
  python fetch_boe_curves.py --full        # force the full archive download again
  python fetch_boe_curves.py --zip a.zip   # parse zips you downloaded by hand (any of the BoE yield-curve zips)

Needs: requests, pandas, openpyxl.
"""
import argparse
import io
import sys
import zipfile
from pathlib import Path

import warnings

import pandas as pd

warnings.filterwarnings("ignore", message="Could not infer format")

HERE = Path(__file__).resolve().parent
OUT = HERE / "raw" / "boe_curves.csv"
BASE = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/"
LATEST = "latest-yield-curve-data.zip"                     # current month, all curves (small)
ARCHIVES = ["glcnominalddata.zip", "oisddata.zip", "glcinflationddata.zip"]  # full daily history (tens of MB)
START = "2025-01-01"
UA = {"User-Agent": "Mozilla/5.0 (compatible; macro-research-script/1.0)"}

# (curve keyword in file name, maturity in years, output column)
WANT = [("nominal", 2, "gilt_2y"), ("nominal", 5, "gilt_5y"),
        ("ois", 1, "ois_1y"), ("ois", 2, "ois_2y"), ("ois", 5, "ois_5y"),
        ("inflation", 5, "infl_5y")]


def curve_kind(name):
    n = name.lower()
    for k in ("nominal", "ois", "inflation", "real"):
        if k in n:
            return k
    return None


def parse_sheet(raw):
    """raw = DataFrame read with header=None. Returns DataFrame indexed by date, columns = maturity in years.
    Layout: some title rows, a header row of maturities (first cell e.g. 'years:'), then one row per date."""
    first = pd.to_datetime(raw.iloc[:, 0], errors="coerce", dayfirst=True)
    date_rows = first.notna()
    if not date_rows.any():
        return None
    start = date_rows.idxmax()
    header = None
    for i in range(start):   # the maturity row: labelled 'years'/'months', else numbers rising to 5+
        label = str(raw.iloc[i, 0]).lower()
        vals = pd.to_numeric(raw.iloc[i, 1:], errors="coerce")
        nums = vals.dropna()
        rising = len(nums) >= 3 and nums.is_monotonic_increasing and nums.max() >= 5
        if ("year" in label or "month" in label) and len(nums) >= 3 or rising:
            header = vals
            if "year" in label or "month" in label:
                break
    if header is None:
        return None
    body = raw.loc[date_rows, :].copy()
    out = body.iloc[:, 1:].apply(pd.to_numeric, errors="coerce")
    out.columns = header.values
    out = out.loc[:, pd.notna(out.columns)]
    out.index = first[date_rows].values
    return out


def pick_sheet(xl):
    """Prefer the whole spot curve (maturities in years); fall back to the short-end spot sheet (months)."""
    names = xl.sheet_names
    whole = [s for s in names if "spot" in s.lower() and "short" not in s.lower()]
    short = [s for s in names if "spot" in s.lower() and "short" in s.lower()]
    if whole:
        return whole[0], 1.0
    if short:
        return short[0], 1 / 12   # months -> years
    return None, None


def read_zip(blob, label=""):
    """Return {kind: DataFrame(date x maturity_years)} for every workbook in a zip."""
    found = {}
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for name in z.namelist():
            if not name.lower().endswith((".xlsx", ".xls")) or "monthly" in name.lower():
                continue
            kind = curve_kind(name)
            if kind not in ("nominal", "ois", "inflation"):
                continue
            xl = pd.ExcelFile(io.BytesIO(z.read(name)))
            sheet, scale = pick_sheet(xl)
            if not sheet:
                print(f"  {label}{name}: no spot sheet in {xl.sheet_names}")
                continue
            raw = xl.parse(sheet, header=None)
            df = parse_sheet(raw)
            if df is None or df.empty:
                print(f"  {label}{name} [{sheet}]: could not find the maturity header or dates")
                continue
            df.columns = [round(float(c) * scale, 4) for c in df.columns]
            if max(df.columns) < 5:   # header not found properly: show the top of the sheet for debugging
                print(f"  {label}{name}: odd maturities; top of sheet:\n{raw.iloc[:8, :5].to_string()}")
            df = df.loc[df.index >= pd.Timestamp(START)]
            if df.empty:
                continue
            print(f"  {label}{name} [{sheet}]: {len(df)} days {df.index.min().date()}..{df.index.max().date()}, "
                  f"maturities {df.columns.min()}..{df.columns.max()}y")
            found[kind] = pd.concat([found[kind], df]) if kind in found else df
    return found


def to_table(curves):
    cols = {}
    for kind, mat, col in WANT:
        df = curves.get(kind)
        if df is None:
            continue
        hit = [c for c in df.columns if abs(c - mat) < 1e-6]
        if hit:
            s = df[hit[0]]
            cols[col] = s[~s.index.duplicated(keep="last")]
    if not cols:
        return pd.DataFrame()
    t = pd.DataFrame(cols).sort_index()
    t.index.name = "date"
    return t.dropna(how="all").round(4)


def get(name):
    import requests
    r = requests.get(BASE + name, headers=UA, timeout=180)
    r.raise_for_status()
    if not r.content.startswith(b"PK"):
        raise RuntimeError(f"{name}: not a zip (got {r.headers.get('content-type')})")
    print(f"downloaded {name}: {len(r.content) / 1e6:.1f} MB")
    return r.content


def merge(curves, new):
    for k, df in new.items():
        curves[k] = pd.concat([curves[k], df]) if k in curves else df
    return curves


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help="current-month file only; prints, writes nothing")
    ap.add_argument("--zip", nargs="*", help="parse local zip files instead of downloading")
    ap.add_argument("--full", action="store_true", help="re-download the full archives even if raw/boe_curves.csv exists")
    a = ap.parse_args()

    curves = {}
    if a.zip:
        for p in a.zip:
            merge(curves, read_zip(Path(p).read_bytes(), f"{Path(p).name}/"))
    else:
        # daily runs only need the current-month file once the history is saved
        names = [LATEST] if a.test or (OUT.exists() and not a.full) else ARCHIVES + [LATEST]
        for n in names:
            try:
                merge(curves, read_zip(get(n), f"{n}/"))
            except Exception as e:
                print(f"FAILED {n}: {e}")
    t = to_table(curves)
    if t.empty:
        sys.exit("No usable curves found. Paste the lines above back to Claude.")
    missing = [c for _, _, c in WANT if c not in t.columns]
    print(f"\n{len(t)} days, {t.index.min().date()}..{t.index.max().date()}; missing columns: {missing or 'none'}")
    print(t.tail(5).to_string())
    if a.test:
        print("\nTest OK. Run without --test to write", OUT)
        return
    if OUT.exists():   # keep history we already have, newest values win
        old = pd.read_csv(OUT, parse_dates=["date"], index_col="date")
        t = pd.concat([old, t])
        t = t[~t.index.duplicated(keep="last")].sort_index()
    OUT.parent.mkdir(exist_ok=True)
    t.to_csv(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
