#!/usr/bin/env python3
"""Hourly snapshot of real tankers at the tracker's chokepoints -> site/data/ships.json.

Source: Open Waters AIS REST API (https://openwaters.io/api/ais/), anonymous access, personal use.
Most positions come from AISHub's terrestrial receivers. Terms: ships may be shown on a website,
but raw positions or tracks must not be offered as a download or feed, so this file holds only the
latest position of each tanker, for display, and the page credits "Data: AISHub contributors via Open Waters".

    python fetch_live_ships.py
"""
import datetime as dt
import json
import os
import time

import requests

import cargo_estimates as ce

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "site", "data", "ships.json")
URL = "https://ais.openwaters.io/v1/vessels"
UA = {"User-Agent": "chokepoint-tracker/1.0 (+https://github.com/durhonevalais-cmd/chokepoint-tracker)"}

# minLat, minLon, maxLat, maxLon. Each box stays under 100 square degrees.
BOXES = {
    "Persian Gulf": (24.0, 48.0, 30.5, 56.5),
    "Hormuz and Gulf of Oman": (22.0, 56.5, 26.5, 61.0),
    "Malacca and Singapore": (0.5, 98.0, 6.5, 105.0),
    "Taiwan Strait": (22.0, 117.5, 26.0, 122.0),
    "Danish straits": (54.5, 9.5, 58.0, 13.5),
    "Gulf of Finland": (59.0, 24.0, 60.8, 30.5),
    "Bab el-Mandeb": (11.0, 41.5, 15.5, 45.0),
    "Suez": (27.5, 32.0, 31.5, 34.0),
    "Yanbu": (23.5, 37.5, 24.5, 38.5),
    "Panama": (7.5, -80.5, 10.0, -78.5),
}
MAX_AGE = "6h"          # drop ships not heard for 6 hours
MAX_AGE_MOVING = "2h"   # ... or 2 hours if under way


def get(bbox):
    p = {"bbox": ",".join(map(str, bbox)), "type": "80-89", "max_age": MAX_AGE, "max_age_moving": MAX_AGE_MOVING}
    for attempt in range(3):
        r = requests.get(URL, params=p, headers=UA, timeout=(20, 60))
        if r.status_code == 429 and attempt < 2:
            time.sleep(30)
            continue
        r.raise_for_status()
        return r.json()


def pick(d, *keys):
    for k in keys:
        if d.get(k) not in (None, "", 0):
            return d[k]
    return None


def main():
    now = dt.datetime.now(dt.timezone.utc).replace(second=0, microsecond=0)
    seen, vessels, tracks, per_box, failed = set(), [], [], {}, []
    for name, box in BOXES.items():
        try:
            fc = get(box)
        except Exception as e:
            failed.append(name)
            print(f"FAIL {name}: {e}")
            continue
        n = 0
        for f in fc.get("features", []):
            pr, g = f.get("properties") or {}, f.get("geometry") or {}
            if g.get("type") != "Point" or not pr.get("mmsi") or pr["mmsi"] in seen:
                continue
            lon, lat = g["coordinates"][:2]
            seen.add(pr["mmsi"])
            seen_at = pick(pr, "seen", "time", "timestamp")
            try:
                age = round((now - dt.datetime.fromisoformat(str(seen_at).replace("Z", "+00:00"))).total_seconds() / 60)
            except Exception:
                age = pr.get("age_s", 0) // 60 if pr.get("age_s") else 0
            sog = pick(pr, "sog") or 0
            v = {"mmsi": pr["mmsi"], "imo": pick(pr, "imo"), "name": (pick(pr, "name") or "").strip() or None,
                 "callsign": pick(pr, "callsign", "call_sign"), "type": pick(pr, "type"),
                 "dest": pick(pr, "destination", "dest"), "draught": pick(pr, "draught", "draft"),
                 "eta": pick(pr, "eta"), "length": pick(pr, "length", "loa"), "beam": pick(pr, "beam", "width"),
                 "flag": pick(pr, "flag"), "source": pick(pr, "source"), "area": name}
            v["est"] = ce.estimate(v, [(seen_at, lat, lon, sog)])
            vessels.append(v)
            tracks.append([[round(lat, 4), round(lon, 4), sog, round(pick(pr, "cog", "heading") or 0),
                            pick(pr, "nav_status"), max(age, 0)]])
            n += 1
        per_box[name] = n
        print(f"{name}: {n} tankers" + (" (truncated)" if fc.get("truncated") else ""))
        time.sleep(4)   # stay well under 20 area queries a minute
    if not vessels:
        raise SystemExit("No ships returned; ships.json left unchanged.")
    out = {"generated": now.isoformat(), "sample": False, "live": True, "step_min": 60,
           "frames": [now.isoformat()], "vessels": vessels, "tracks": tracks, "transits": [],
           "areas": per_box, "failed": failed,
           "gate": {"lon": 56.45, "lat": [26.15, 26.95]},
           "terminals": [{"name": t[0], "lat": t[1], "lon": t[2], "r_km": t[3], "loads": t[4]} for t in ce.TERMINALS],
           "gulf_gate_lon": ce.GULF_GATE_LON,
           "credit": "Data: AISHub contributors via Open Waters AIS"}
    with open(OUT, "w") as fh:
        json.dump(out, fh, separators=(",", ":"))
    print(f"{len(vessels)} tankers -> {OUT}")


if __name__ == "__main__":
    main()
