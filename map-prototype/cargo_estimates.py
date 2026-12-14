#!/usr/bin/env python3
"""Phase 2: estimate what each tanker is carrying, from AIS alone.

AIS gives ship type, length, beam, current draught, destination text and positions. It does not give cargo.
This module turns those into a labelled estimate:
  class      from length (and AIS type for gas carriers)
  laden      current draught vs the class's typical laden and ballast draughts
  commodity  last loading terminal visited (terminal zones below), else the class's usual trade
  volume     class nominal capacity x 0.95 fill if laden, else 0

Every output carries a `basis` list saying which evidence was used, so the site can show its working.
All numbers are typical industry figures, rounded; treat results as estimates, not cargo records.

    python cargo_estimates.py gulf_ais.sqlite      # prints a per-ship table and Gulf totals
"""
import math, re, sqlite3, sys

# --- Ship classes -----------------------------------------------------------------------------------------------
# name, min length m, typical laden draught m, typical ballast draught m, nominal capacity, unit, usual commodity
OIL_CLASSES = [
    ("VLCC",          320, 21.0, 10.0, 2_000_000, "bbl", "crude"),
    ("Suezmax",       260, 16.0,  8.5, 1_000_000, "bbl", "crude"),
    ("Aframax / LR2", 220, 14.0,  7.5,   750_000, "bbl", "crude or products"),
    ("MR / LR1",      170, 11.5,  6.5,   330_000, "bbl", "products"),
    ("Small tanker",    0,  8.0,  4.5,   100_000, "bbl", "products"),
]
GAS_CLASSES = [  # AIS type 84 or a gas terminal; LNG carriers ride deep even in ballast, so thresholds are tight
    ("Q-Max LNG",        340, 12.0, 9.5, 266_000, "m3", "LNG"),
    ("Q-Flex LNG",       305, 12.0, 9.5, 216_000, "m3", "LNG"),
    ("LNG carrier",      270, 11.5, 9.0, 174_000, "m3", "LNG"),
    ("VLGC (LPG)",       210, 12.0, 8.0,  84_000, "m3", "LPG"),
    ("Small gas carrier",  0,  9.0, 6.0,  20_000, "m3", "LPG"),
]
FILL = 0.95
M3_LNG_TO_BCF = 600 * 35.3147 / 1e9        # 1 m3 LNG ~ 600 m3 of gas
M3_TO_BBL = 6.2898

# --- Terminal zones ---------------------------------------------------------------------------------------------
# name, lat, lon (loading area, often offshore buoys), radius km, what loads there
TERMINALS = [
    ("Ras Tanura",          26.78, 50.40, 18, ["crude"]),
    ("Ju'aymah",            26.98, 50.35, 15, ["crude", "LPG"]),
    ("Ras Laffan",          26.05, 51.75, 22, ["LNG", "LPG"]),
    ("Das Island",          25.25, 52.85, 15, ["LNG", "crude"]),
    ("Ruwais",              24.40, 52.60, 15, ["products", "LPG"]),
    ("Kharg Island",        29.20, 50.45, 18, ["crude"]),
    ("Basra Oil Terminal",  29.60, 48.85, 18, ["crude"]),
    ("Mina al-Ahmadi",      29.05, 48.45, 15, ["crude", "products"]),
    ("Mina al-Fahal",       23.75, 58.60, 15, ["crude"]),
    ("Qalhat",              22.85, 59.55, 15, ["LNG"]),
    ("Jask",                25.45, 57.85, 12, ["crude"]),
    ("Fujairah",            25.15, 56.50, 14, ["crude", "products"]),
    ("Jebel Ali",           25.15, 54.95, 12, ["products"]),
    ("Sohar",               24.60, 56.85, 10, ["products"]),
]
DEST_ALIASES = {  # messy AIS destination text -> terminal
    "Ras Tanura": ["RAS TANURA", "RASTANURA", "SA RTA"], "Ju'aymah": ["JUAYMAH", "JU AYMAH"],
    "Ras Laffan": ["RAS LAFFAN", "RASLAFFAN", "QA RLF"], "Das Island": ["DAS ISLAND", "AE DAS"],
    "Ruwais": ["RUWAIS", "AE RUW"], "Kharg Island": ["KHARG", "IR KHK"], "Basra Oil Terminal": ["BASRAH", "BASRA", "IQ BSR"],
    "Mina al-Ahmadi": ["MINA AL AHMADI", "AHMADI", "KW MEA"], "Mina al-Fahal": ["MINA AL FAHAL", "OM MFH"],
    "Qalhat": ["QALHAT", "OM QAL"], "Jask": ["JASK"], "Fujairah": ["FUJAIRAH", "AE FJR"], "Jebel Ali": ["JEBEL ALI", "AE JEA"],
    "Sohar": ["SOHAR", "OM SOH"],
}
GULF_GATE_LON = 56.45   # west of this (and north of 24.5N) counts as inside the Persian Gulf


def km(lat1, lon1, lat2, lon2):
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return 6371 * math.hypot(x, math.radians(lat2 - lat1))


def terminal_at(lat, lon):
    for t in TERMINALS:
        if km(lat, lon, t[1], t[2]) <= t[3]:
            return t
    return None


def dest_terminal(dest):
    d = re.sub(r"[^A-Z ]", " ", (dest or "").upper())
    for name, keys in DEST_ALIASES.items():
        if any(k in d for k in keys):
            return name
    return None


def inside_gulf(lat, lon):
    return lon < GULF_GATE_LON and lat > 24.0


def last_loading_terminal(track):
    """track: list of (ts, lat, lon, sog) oldest first. A stop (sog < 1 kn for 2+ fixes) inside a zone counts as a call."""
    last, run = None, []
    for ts, lat, lon, sog in track:
        t = terminal_at(lat, lon) if sog is not None and sog < 1 else None
        if t and run and run[-1][0] == t[0]:
            run.append((t[0], ts))
            if len(run) >= 2:
                last = (t, run[0][1], ts)
        else:
            run = [(t[0], ts)] if t else []
    return last   # (terminal tuple, first stop ts, last stop ts) or None


def estimate(v, track):
    """v: dict with type, length, draught, dest. track: [(ts, lat, lon, sog)] oldest first."""
    basis = []
    call = last_loading_terminal(track)
    term = call[0] if call else None
    gas = v.get("type") == 84 or (term is not None and term[4][0] in ("LNG", "LPG") and (v.get("length") or 0) >= 200)
    classes = GAS_CLASSES if gas else OIL_CLASSES
    L = v.get("length") or 0
    cls = next(c for c in classes if L >= c[1])
    basis.append(f"class from length {L} m" + (" and AIS type 84 (gas)" if v.get("type") == 84 else ""))
    if not L:
        basis[-1] = "length not sent: assumed smallest class"

    d = v.get("draught")
    if d:
        mid = (cls[2] + cls[3]) / 2
        if d >= mid + 0.15 * (cls[2] - cls[3]):
            laden = "laden"
        elif d <= mid - 0.15 * (cls[2] - cls[3]):
            laden = "ballast"
        else:
            laden = "unsure"
        basis.append(f"draught {d} m vs about {cls[2]} m laden / {cls[3]} m ballast for a {cls[0]}")
    else:
        laden = "unsure"
        basis.append("no draught sent")

    commodity = cls[6]
    if term:
        fits = [c for c in term[4] if (c in ("LNG", "LPG")) == gas] or term[4]
        commodity = fits[0]
        basis.append(f"stopped at {term[0]} (loads {', '.join(term[4])})")
    else:
        dt = dest_terminal(v.get("dest"))
        if dt:
            basis.append(f"destination text points to {dt}" + (" (going to load)" if laden != "laden" else ""))
        basis.append(f"commodity from class: {cls[0]} usually carries {cls[6]}")

    vol = cls[4] * FILL if laden == "laden" else 0
    out = {"cls": cls[0], "laden": laden, "commodity": commodity, "unit": cls[5], "vol": round(vol),
           "terminal": term[0] if term else None, "loaded_at": call[2] if call else None,
           "dest_terminal": dest_terminal(v.get("dest")), "basis": basis}
    if cls[5] == "m3" and commodity == "LNG":
        out["bcf"] = round(vol * M3_LNG_TO_BCF, 2)
    return out


def load(db_path):
    db = sqlite3.connect(db_path)
    rows = db.execute("SELECT mmsi, ship_type, length, draught, destination, name FROM vessels "
                      "WHERE ship_type BETWEEN 80 AND 89").fetchall()
    for mmsi, typ, length, draught, dest, name in rows:
        track = db.execute("SELECT ts, lat, lon, sog FROM positions WHERE mmsi=? AND lat IS NOT NULL ORDER BY ts",
                           (mmsi,)).fetchall()
        if track:
            yield mmsi, name, track[-1], estimate({"type": typ, "length": length, "draught": draught, "dest": dest}, track)


def main(db_path):
    tot = {}
    print(f"{'name':18s} {'class':16s} {'state':8s} {'commodity':18s} {'volume':>12s}  last terminal")
    for mmsi, name, last, e in load(db_path):
        where = "inside Gulf" if inside_gulf(last[1], last[2]) else "outside"
        if e["laden"] == "laden":
            k = (e["commodity"], e["unit"], where)
            tot[k] = tot.get(k, 0) + e["vol"]
        print(f"{(name or str(mmsi))[:18]:18s} {e['cls']:16s} {e['laden']:8s} {e['commodity']:18s} "
              f"{e['vol']:>10,} {e['unit']:3s} {e['terminal'] or ''}")
    print("\nLaden volume by commodity and location (estimates):")
    for (c, u, w), v in sorted(tot.items()):
        print(f"  {c:18s} {w:12s} {v:>14,.0f} {u}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "gulf_ais.sqlite")
