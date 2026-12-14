#!/usr/bin/env python3
"""Build site/data/chokepoints.json from IMF PortWatch pulls (raw/*.txt) plus EIA reference flows.

    python fetch_portwatch.py        # refresh raw/ (needs access to services9.arcgis.com)
    python build_chokepoints.py
"""
import json, os
HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")

# PortWatch chokepoint id -> name, lat, lon (from PortWatch_chokepoints_database)
CP = {
 1: ("Suez Canal", 30.593, 32.437), 2: ("Panama Canal", 9.121, -79.767), 3: ("Bosporus Strait", 41.169, 29.092),
 4: ("Bab el-Mandeb", 12.789, 43.350), 5: ("Malacca Strait", 1.517, 102.665), 6: ("Strait of Hormuz", 26.297, 56.860),
 7: ("Cape of Good Hope", -34.927, 20.883), 8: ("Gibraltar Strait", 35.942, -5.755), 9: ("Dover Strait", 51.030, 1.506),
 10: ("Oresund Strait", 55.508, 12.851), 11: ("Taiwan Strait", 24.724, 119.831), 12: ("Korea Strait", 34.131, 129.209),
 13: ("Tsugaru Strait", 41.328, 140.353), 14: ("Luzon Strait", 20.489, 121.352), 15: ("Lombok Strait", -8.419, 115.801),
 16: ("Ombai Strait", -8.399, 125.091), 17: ("Bohai Strait", 38.373, 120.900), 18: ("Torres Strait", -9.863, 142.248),
 19: ("Sunda Strait", -5.967, 105.775), 20: ("Makassar Strait", 0.352, 119.257), 21: ("Magellan Strait", -52.640, -69.595),
 22: ("Yucatan Channel", 21.815, -85.647), 23: ("Windward Passage", 19.986, -73.698), 24: ("Mona Passage", 18.449, -67.711),
 25: ("Balabac Strait", 7.414, 117.115), 26: ("Bering Strait", 65.966, -165.550), 27: ("Mindoro Strait", 12.468, 120.403),
 28: ("Kerch Strait", 45.267, 36.544),
}
# EIA World Oil Transit Chokepoints (updated 3 Mar 2026): oil mb/d 2024, 1H25; LNG Bcf/d 1H25; alternative route.
EIA = {
 5: (22.5, 23.2, 9.2, "Sunda or Lombok straits; Myanmar-China pipeline"),
 6: (20.7, 20.9, 11.4, "Saudi East-West and UAE Habshan-Fujairah pipelines, about 4.7 mb/d spare; Iran Goreh-Jask about 0.3 mb/d"),
 1: (4.8, 4.9, 0.9, "SUMED pipeline (2.5 mb/d capacity) or the Cape of Good Hope"),
 4: (4.1, 4.2, 0.0, "Cape of Good Hope; Saudi East-West pipeline to Yanbu feeds the Red Sea"),
 10: (4.9, 4.9, 1.6, "Kiel Canal for small product tankers (about 0.2 mb/d). EIA figure covers all Danish Straits"),
 3: (3.3, 3.3, None, "Baku-Tbilisi-Ceyhan and Iraq-Turkiye pipelines"),
 2: (2.0, 2.3, None, "Trans-Panama Pipeline (0.86 mb/d) or around South America"),
 7: (9.3, 9.1, 5.7, "Not a chokepoint: the detour for Suez, Bab el-Mandeb and Panama"),
}
MAJOR = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11}
import datetime


def load(name):
    out = {}
    for line in open(os.path.join(RAW, name)):
        if line.startswith("#") or not line.strip(): continue
        k, *v = line.split(); out[k] = list(map(int, v))
    return out

import calendar
monthly = load("monthly_tanker_transits.txt")
n = len(next(iter(monthly.values())))
MONTHS = [f"{2025 + i // 12}-{i % 12 + 1:02d}" for i in range(n)]
DAYS = [calendar.monthrange(2025 + i // 12, i % 12 + 1)[1] for i in range(n)]
# PortWatch lags about a week: the newest month is partial. Days covered = days in Hormuz's daily file for that month.
_hz_last = [l.split() for l in open(os.path.join(RAW, "hormuz_daily_tanker.txt")) if l[:1].isdigit()][-1]
LAST_DAY = len(_hz_last) - 1 if _hz_last[0] == MONTHS[-1] else DAYS[-1]
DAYS[-1] = LAST_DAY
# Volume proxy: PortWatch tanker deadweight per day x 7.33 bbl/t, scaled per chokepoint so 2025 matches EIA 1H25 oil flow.
BBL_PER_T = 7.33
cap = load("capacity_tanker_by_year.txt")          # DWT summed per year: 2025, 2026
fits = {}
for i, e in EIA.items():
    if i == 10: continue                            # Oresund is one of three Danish routes; EIA total doesn't fit it
    dwt_day = cap[f"chokepoint{i}"][0] / 365
    fits[i] = e[1] / (dwt_day * BBL_PER_T / 1e6)
MED = sorted(fits.values())[len(fits) // 2]
cps = []
for i, (name, lat, lon) in CP.items():
    s = monthly[f"chokepoint{i}"]
    per_day = [round(x / d, 1) for x, d in zip(s, DAYS)]
    base = round(sum(s[:12]) / 365, 1)
    e = EIA.get(i)
    k = f"chokepoint{i}"
    avg = [cap[k][y] / max(sum(s[12 * y:12 * y + 12]), 1) for y in range(len(cap[k]))]   # DWT per transit, by year
    f = fits.get(i, MED)
    mbd = [round(t * avg[min(j // 12, len(avg) - 1)] * BBL_PER_T * f / 1e6, 2) for j, t in enumerate(per_day)]
    cps.append({"id": i, "name": name, "lat": lat, "lon": lon, "major": i in MAJOR, "tpd": per_day, "base2025": base,
                "mbd": mbd, "mbd2025": round(cap[k][0] / 365 * BBL_PER_T * f / 1e6, 2), "calibrated": i in fits,
                "fit": round(f, 2), "dwt_per_transit": [round(a) for a in avg],
                "eia": {"oil2024": e[0], "oil1h25": e[1], "lng1h25": e[2], "alt": e[3]} if e else None})
hz = load("hormuz_daily_tanker.txt")
daily = {"start": "2025-01-01", "values": [v for k in sorted(hz) for v in hz[k]]}
print("calibration factors:", {k: round(v, 2) for k, v in fits.items()}, "median", round(MED, 2))
json.dump({"bbl_per_t": BBL_PER_T, "fit_median": round(MED, 2), "fits": {str(k): round(v, 2) for k, v in fits.items()}, "source": "IMF PortWatch, Daily_Chokepoints_Data (AIS-based transit counts)", "pulled": datetime.date.today().isoformat(),
           "months": MONTHS, "partial_last": LAST_DAY, "chokepoints": cps, "hormuz_daily": daily},
          open(os.path.join(HERE, "site/data/chokepoints.json"), "w"), separators=(",", ":"))
print(len(cps), "chokepoints;", len(daily["values"]), "Hormuz days")
for c in sorted(cps, key=lambda c: c["tpd"][-1] / max(c["base2025"], .1))[:6] + sorted(cps, key=lambda c: -c["tpd"][-1] / max(c["base2025"], .1))[:4]:
    print(f'{c["name"]:20s} 2025 {c["base2025"]:6.1f}/d  Nov26 {c["tpd"][-1]:6.1f}/d  {100*(c["tpd"][-1]/c["base2025"]-1):+.0f}%')
