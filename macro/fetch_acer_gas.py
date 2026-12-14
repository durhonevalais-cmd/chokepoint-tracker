"""Daily European gas price from ACER's LNG price assessments, written to raw/gas_daily_acer.csv.

Why: TTF futures settlements are not free to republish (ICE Endex). ACER, the EU energy regulator,
publishes a daily EU LNG price and its spread to the TTF front-month, so
    TTF front-month (approx.) = EU LNG price - (EU LNG minus TTF spread)
That gives a daily TTF read we can show with credit.

Source: ACER, LNG price assessments (TERMINAL), https://aegis.acer.europa.eu/terminal/
Terms: ACER's legal notice allows reuse, commercial or not, with acknowledgement ("Source: ACER").
       It also mentions separately "licensed material"; if in doubt, email ACER to confirm before publishing.
Publication: working days only, one page per day at .../price_assessments/file/<id>, ids increase by one.

Usage
  python fetch_acer_gas.py --test            # fetch one known page (id 896 = 14 Aug 2026) and show the parse
  python fetch_acer_gas.py                   # walk forward from the last id saved (or --from-id) and append
  python fetch_acer_gas.py --from-id 760     # backfill from an earlier id

If this file is missing, transmission.py falls back to monthly TTF from FRED.
Needs: requests, pandas, pypdf.
"""
import argparse
import html
import re
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "raw" / "gas_daily_acer.csv"
URL = "https://aegis.acer.europa.eu/terminal/price_assessments/file/{}"
UA = {"User-Agent": "Mozilla/5.0 (compatible; macro-research-script/1.0)"}
KNOWN_ID = 896
NUM = r"(-?\d{1,3}(?:[.,]\d{1,4}))"


def text_of(page):
    page = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page))).strip()


def num(s):
    return float(s.replace(",", "."))


def parse(t):
    """Return dict(date, eu_lng, nwe_lng, se_lng, spread_vs_ttf, ttf_est) or None."""
    d = re.search(r"Publication date:?\s*(\d{2}/\d{2}/\d{4})", t) or re.search(r"(\d{2}/\d{2}/\d{4})", t)
    per = r"\s*(?:H[12]\s+[A-Z]{3}\s+\d{2}\s+)?"          # delivery period label, e.g. 'H1 SEP 26'
    spread = re.search(r"EU LNG\s*(?:minus|-|–)\s*TTF(?:\s*MA)?\s*" + NUM, t, re.I)
    eu = re.search(r"\bEU LNG" + per + NUM, t)
    nwe = re.search(r"\bNWE LNG" + per + NUM, t)
    se = re.search(r"\bSE LNG" + per + NUM, t)
    period = re.search(r"Reference period:?\s*(H[12]\s+[A-Z]{3}\s+\d{2})", t)
    if not (d and eu and spread):
        return None
    r = dict(date=pd.to_datetime(d.group(1), dayfirst=True).date(), eu_lng=num(eu.group(1)),
             nwe_lng=num(nwe.group(1)) if nwe else None, se_lng=num(se.group(1)) if se else None,
             spread_vs_ttf=num(spread.group(1)), period=period.group(1) if period else None)
    r["ttf_est"] = round(r["eu_lng"] - r["spread_vs_ttf"], 3)
    return r


def pdf_text(blob):
    import io
    from pypdf import PdfReader
    pages = PdfReader(io.BytesIO(blob)).pages
    return re.sub(r"\s+", " ", " ".join(p.extract_text() or "" for p in pages)).strip()


def fetch(session, i):
    r = session.get(URL.format(i), headers=UA, timeout=60)
    if r.status_code == 404:
        return None, "404"
    r.raise_for_status()
    if r.content[:5] == b"%PDF-":      # the daily report is served as a PDF
        t = pdf_text(r.content)
    else:
        t = text_of(r.text)
    return parse(t), t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--from-id", type=int)
    ap.add_argument("--max", type=int, default=400, help="most pages to fetch in one run")
    a = ap.parse_args()
    import requests
    s = requests.Session()

    if a.test:
        row, t = fetch(s, KNOWN_ID)
        print("Page text (first 2000 characters):\n", (t or "")[:2000], "\n")
        if row is None:
            print("Could not parse: paste everything above back to Claude.")
            sys.exit(1)
        print(row)
        print("Expected about: 2026-08-14, eu_lng 59.377, spread -2.047, ttf_est 61.424")
        return

    old = pd.read_csv(OUT, dtype={"date": str}) if OUT.exists() else pd.DataFrame()
    start = a.from_id or (int(old["id"].max()) + 1 if len(old) else KNOWN_ID)
    rows, misses, i = [], 0, start
    while misses < 5 and len(rows) + misses < a.max:   # 5 empty ids in a row = caught up
        try:
            row, _ = fetch(s, i)
        except Exception as e:
            print(f"id {i}: {e}")
            row = None
        if row:
            row["id"] = i
            rows.append(row)
            misses = 0
        else:
            misses += 1
        i += 1
    if not rows:
        print("nothing new"); return
    new = pd.DataFrame(rows)
    new["date"] = new["date"].astype(str)
    df = pd.concat([old, new]).drop_duplicates("date", keep="last").sort_values("date")
    OUT.parent.mkdir(exist_ok=True)
    df.to_csv(OUT, index=False)
    print(f"added {len(new)} days, now {len(df)} ({df.date.min()}..{df.date.max()}) -> {OUT}")


if __name__ == "__main__":
    main()
