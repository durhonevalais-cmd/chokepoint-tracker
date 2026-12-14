"""Hormuz shock -> energy -> CPI -> rates. Event study + pass-through + policy pricing.

Inputs: macro/raw/*.csv (market data) and map-prototype/raw/hormuz_daily_tanker.txt (IMF PortWatch).
Outputs: macro/out/*.csv, macro/out/*.png, macro/out/summary.json

    python transmission.py
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
INPUTS = json.loads((HERE.parent / "inputs" / "manual_inputs.json").read_text())  # hand-entered figures, shared with the map
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
PORTWATCH = HERE.parent / "map-prototype" / "raw" / "hormuz_daily_tanker.txt"

# --------------------------------------------------------------------------- data

def load_transits():
    rows = []
    for line in PORTWATCH.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        month, *vals = line.split()
        for d, v in enumerate(vals, 1):
            rows.append((pd.Timestamp(f"{month}-{d:02d}"), int(v)))
    s = pd.Series(dict(rows), name="transits").sort_index()
    return s


def load_panel():
    brent = pd.read_csv(RAW / "brent_fred.csv", parse_dates=["date"], index_col="date")["brent"]
    boe = pd.read_csv(RAW / "boe_rates.csv")
    boe.index = pd.to_datetime(boe.pop("DATE"), format="%d %b %Y")
    boe.columns = ["bank_rate", "uk5y", "uk10y"]
    inf = pd.read_csv(RAW / "boe_infl_sonia.csv")
    inf.index = pd.to_datetime(inf.pop("DATE"), format="%d %b %Y")
    inf.columns = ["uk5y_be", "sonia"]
    de = pd.read_csv(RAW / "de2y_bundesbank.csv", parse_dates=["date"], index_col="date")["de2y"]
    parts = [brent, boe, inf, de]
    if (RAW / "boe_curves.csv").exists():          # from fetch_boe_curves.py: 2y gilt + OIS
        parts.append(pd.read_csv(RAW / "boe_curves.csv", parse_dates=["date"], index_col="date"))
    if (RAW / "gas_daily_acer.csv").exists():      # from fetch_acer_gas.py: daily TTF estimate, EUR/MWh
        parts.append(pd.read_csv(RAW / "gas_daily_acer.csv", parse_dates=["date"], index_col="date")[["ttf_est"]]
                     .rename(columns={"ttf_est": "ttf_daily"}))
    df = pd.concat(parts, axis=1, sort=True)
    df["bank_rate"] = df["bank_rate"].ffill()          # a policy rate holds until changed
    df["uk5y_real"] = df["uk5y"] - df["uk5y_be"]  # rough: RPI breakeven, zero vs par
    # ECB deposit facility rate path from inputs/manual_inputs.json
    dfr = pd.Series(float("nan"), index=df.index)
    for ch in INPUTS["ecb_deposit_rate_pct"]["changes"]:
        dfr[df.index >= ch["from"]] = ch["rate"]
    df["ecb_dfr"] = dfr.ffill().bfill()
    tr = load_transits()
    df = df.join(tr, how="outer")
    df["transits_7d"] = df["transits"].rolling(7, min_periods=4).mean()
    return df.loc["2026-01-01":]

# --------------------------------------------------------------------------- event study

# Dates are the first trading day the news was in prices. Physical episodes come from the
# PortWatch transit series itself; the rest are market-only shocks with no change in visible transits.
EVENTS = [
    ("2026-03-02", "Strait closes", "physical", "Transits fall from ~50/day to ~1/day after war starts 28 Feb"),
    ("2026-06-18", "Partial reopening", "physical", "Visible transits rise to 10-20/day for ~3 weeks"),
    ("2026-07-08", "Re-closure", "physical", "Transits drop back below 5/day"),
    ("2026-09-10", "September escalation", "market", "Brent +10% in a day, no change in visible transits"),
    ("2026-11-04", "November de-escalation", "market", "Brent -14% in a day, no change in visible transits"),
]
WINDOWS = [1, 5, 20]  # trading days after event, measured from close of the day before


def event_table(df):
    mk = df.dropna(subset=["brent", "uk5y", "de2y"])
    out = []
    for date, name, kind, note in EVENTS:
        t0 = mk.index[mk.index < date][-1]
        i0 = mk.index.get_loc(t0)
        tr_before = df["transits"].loc[:t0].tail(14).mean()
        for h in WINDOWS:
            if i0 + h >= len(mk):
                continue
            t1 = mk.index[i0 + h]
            a, b = mk.loc[t0], mk.loc[t1]
            tr_after = df["transits"].loc[mk.index[i0 + 1]:t1].mean()
            out.append(dict(
                event=name, kind=kind, date=date, horizon_days=h, t0=t0.date(), t1=t1.date(),
                transits_before=round(tr_before, 1), transits_after=round(tr_after, 1),
                brent_pct=round(100 * (b.brent / a.brent - 1), 1),
                uk5y_bp=round(100 * (b.uk5y - a.uk5y)),
                uk5y_be_bp=round(100 * (b.uk5y_be - a.uk5y_be)),
                uk5y_real_bp=round(100 * (b.uk5y_real - a.uk5y_real)),
                de2y_bp=round(100 * (b.de2y - a.de2y)),
                note=note,
            ))
    return pd.DataFrame(out)

# --------------------------------------------------------------------------- betas

def weekly_betas(df):
    """Weekly (Friday) changes of rates on Brent log change, pre-war vs war, HAC(2) SEs.
    Weekly rather than daily because Brent settles after the gilt and Bund closes."""
    w = df[["brent", "uk5y", "uk5y_be", "uk5y_real", "de2y"]].resample("W-FRI").last().dropna()
    dw = pd.DataFrame({"dlogbrent": 100 * np.log(w.brent).diff()})
    for c in ["uk5y", "uk5y_be", "uk5y_real", "de2y"]:
        dw[c] = 100 * w[c].diff()  # bp
    dw = dw.dropna()
    res = []
    for regime, sub in [("war (Mar-Dec 2026)", dw.loc["2026-03-01":]), ("all 2026", dw)]:
        for c in ["uk5y", "uk5y_be", "uk5y_real", "de2y"]:
            X = sm.add_constant(sub["dlogbrent"])
            m = sm.OLS(sub[c], X).fit(cov_type="HAC", cov_kwds={"maxlags": 2})
            res.append(dict(regime=regime, series=c, n_weeks=len(sub),
                            bp_per_10pct_brent=round(10 * m.params["dlogbrent"], 1),
                            se=round(10 * m.bse["dlogbrent"], 1), r2=round(m.rsquared, 2)))
    return pd.DataFrame(res), dw

# --------------------------------------------------------------------------- pass-through

# Ofgem typical dual-fuel direct debit bill, annualised, on the pre-July-2026 TDCV basis so the series is
# comparable across the July consumption-value change (Ofgem press releases; Jan 2027 = 2,451 on old basis).
OFGEM_CAP = INPUTS["ofgem_cap_gbp"]["values"]
# Assumed CPI weights (share of basket). Check against ONS Annex A, tables W1-W3, before publishing.
_W = INPUTS["cpi_weights"]
W_UK_HOUSEHOLD_ENERGY = _W["uk_household_energy"]["value"]   # ONS CJVF 2026: 31.98 per 1000
W_UK_MOTOR_FUEL = _W["uk_motor_fuel"]["value"]               # ONS CJXR 2026: 26.37 per 1000
W_EA_ENERGY = _W["ea_energy"]["value"]                       # Eurostat 2026 HICP energy: 90.3 per 1000


def ofgem_monthly():
    """Monthly cap level (the cap holds for the quarter) and its y/y rate."""
    idx = pd.period_range("2025-10", "2027-12", freq="M")
    s = pd.Series(np.nan, index=idx)
    for k, v in OFGEM_CAP.items():
        s[pd.Period(k, "M")] = v
    s = s.ffill()
    return s


def uk_energy_contribution(apr27_change):
    """Household-energy contribution to UK CPI y/y, given an assumed % change in the April 2027 cap.
    Electricity VAT cut (5% -> 0% from Oct 2026) knocks ~2.4% off the electricity half; ignored here,
    which slightly overstates Oct 2026 onward."""
    s = ofgem_monthly()
    s[s.index >= pd.Period("2027-04", "M")] = OFGEM_CAP["2027-01"] * (1 + apr27_change)
    s[s.index >= pd.Period("2027-07", "M")] = np.nan  # beyond the horizon we can say anything about
    yoy = 100 * (s / s.shift(12) - 1)
    return pd.DataFrame({"cap": s, "cap_yoy_pct": yoy, "cpi_contrib_pp": W_UK_HOUSEHOLD_ENERGY * yoy})


def ttf_to_cap_check():
    """How far does the cap lag gas? Compare each cap's % change with TTF's % change over the
    window Ofgem observes (roughly the 3 months ending ~6 weeks before the cap starts)."""
    ttf = pd.read_csv(RAW / "ttf_monthly_fred.csv")
    ttf.index = pd.PeriodIndex(ttf.pop("month"), freq="M")
    ttf = ttf["ttf_usd_mmbtu"]
    rows = []
    caps = list(OFGEM_CAP.items())
    for (k0, v0), (k1, v1) in zip(caps, caps[1:]):
        p1 = pd.Period(k1, "M")
        win1 = [p1 - 5, p1 - 4, p1 - 3]   # e.g. Jan cap: Aug-Oct
        win0 = [p - 3 for p in win1]
        if all(p in ttf.index for p in win1 + win0):
            g = 100 * (ttf[win1].mean() / ttf[win0].mean() - 1)
        else:
            g = np.nan
        rows.append(dict(cap_from=k1, cap_change_pct=round(100 * (v1 / v0 - 1), 1),
                         ttf_window=f"{win1[0]}..{win1[-1]}", ttf_window_change_pct=round(g, 1)))
    return pd.DataFrame(rows)

# --------------------------------------------------------------------------- policy pricing

def pricing_table(df):
    """Crude 'priced tightening' = market yield minus policy rate, in 25bp steps.
    UK uses the 5y gilt (IADB has no 2y), so it carries more term premium than the Bund 2y."""
    pts = {"pre-war (27 Feb)": "2026-02-27", "peak stress (15 Sep)": "2026-09-15", "latest": None}
    rows = []
    for lab, d in pts.items():
        sub = df.dropna(subset=["uk5y"]) if d is None else df.loc[:d].dropna(subset=["uk5y"])
        r = sub.iloc[-1]
        de = df.dropna(subset=["de2y"]).loc[:d].iloc[-1] if d else df.dropna(subset=["de2y"]).iloc[-1]
        rows.append(dict(point=lab, uk_date=str(sub.index[-1].date()), bank_rate=r.bank_rate, uk5y=round(r.uk5y, 2),
                         uk_spread_bp=round(100 * (r.uk5y - r.bank_rate)),
                         ea_date=str(de.name.date()), ecb_dfr=de.ecb_dfr, de2y=round(de.de2y, 2),
                         ea_spread_bp=round(100 * (de.de2y - de.ecb_dfr)),
                         ea_hikes_priced=round((de.de2y - de.ecb_dfr) / 0.25, 1)))
        if "ois_2y" in df:   # BoE OIS curve available: the cleaner measure of expected Bank Rate
            o = df.dropna(subset=["ois_2y"]).loc[:d] if d else df.dropna(subset=["ois_2y"])
            if len(o):
                o = o.iloc[-1]
                rows[-1].update(ois_date=str(o.name.date()), ois_2y=round(o.ois_2y, 2),
                                gilt_2y=round(o.get("gilt_2y", float("nan")), 2),
                                uk_ois_spread_bp=round(100 * (o.ois_2y - o.bank_rate)),
                                uk_hikes_priced=round((o.ois_2y - o.bank_rate) / 0.25, 1))
    return pd.DataFrame(rows)

# --------------------------------------------------------------------------- charts

INK, MUTED, GRID = "#1f2328", "#6e7781", "#e6e8eb"
C1, C2, C3 = "#2f6fb3", "#c8553d", "#7a9a3a"


def style(ax):
    ax.grid(axis="y", color=GRID, lw=0.8)
    for s in ["top", "right"]:
        ax.spines[s].set_visible(False)
    ax.spines["left"].set_color(GRID)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=8)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))


def shade_events(ax):
    for date, name, kind, _ in EVENTS:
        ax.axvline(pd.Timestamp(date), color=MUTED if kind == "market" else INK, lw=0.6,
                   ls=":" if kind == "market" else "--")


def chart_dashboard(df):
    fig, axes = plt.subplots(4, 1, figsize=(8, 9), sharex=True)
    d = df.loc["2026-01-01":]
    ax = axes[0]; style(ax); shade_events(ax)
    ax.fill_between(d.index, d.transits_7d, color=C1, alpha=0.25, lw=0)
    ax.plot(d.index, d.transits_7d, color=C1, lw=1.4)
    ax.set_title("Hormuz tanker transits, 7-day avg (IMF PortWatch)", loc="left", fontsize=9, color=INK)
    ax = axes[1]; style(ax); shade_events(ax)
    ax.plot(d.brent.dropna().index, d.brent.dropna(), color=C2, lw=1.4)
    ax.set_title("Brent, $/bbl", loc="left", fontsize=9, color=INK)
    ax = axes[2]; style(ax); shade_events(ax)
    x = d.dropna(subset=["uk5y"])
    ax.plot(x.index, x.uk5y, color=C1, lw=1.4, label="5y gilt")
    ax.plot(x.index, x.uk5y_be, color=C2, lw=1.4, label="5y implied inflation (RPI)")
    ax.step(x.index, x.bank_rate, color=MUTED, lw=1, where="post", label="Bank Rate")
    ax.legend(frameon=False, fontsize=7, loc="upper left")
    ax.set_title("UK, %", loc="left", fontsize=9, color=INK)
    ax = axes[3]; style(ax); shade_events(ax)
    x = d.dropna(subset=["de2y"])
    ax.plot(x.index, x.de2y, color=C1, lw=1.4, label="German 2y")
    ax.step(x.index, x.ecb_dfr, color=MUTED, lw=1, where="post", label="ECB deposit rate")
    ax.legend(frameon=False, fontsize=7, loc="upper left")
    ax.set_title("Euro area, %", loc="left", fontsize=9, color=INK)
    fig.tight_layout()
    fig.savefig(OUT / "dashboard.png", dpi=160)
    plt.close(fig)


def chart_scatter(dw):
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.4))
    for ax, c, lab in [(axes[0], "uk5y_be", "UK 5y implied inflation, bp"), (axes[1], "de2y", "German 2y, bp")]:
        style(ax)
        ax.xaxis.set_major_formatter(matplotlib.ticker.ScalarFormatter())
        war = dw.index >= "2026-03-01"
        ax.scatter(dw.dlogbrent[~war], dw[c][~war], s=12, color=MUTED, label="Jan-Feb")
        ax.scatter(dw.dlogbrent[war], dw[c][war], s=12, color=C2, label="Mar-Dec")
        b = np.polyfit(dw.dlogbrent[war], dw[c][war], 1)
        xs = np.linspace(dw.dlogbrent.min(), dw.dlogbrent.max(), 10)
        ax.plot(xs, np.polyval(b, xs), color=INK, lw=1)
        ax.set_xlabel("weekly Brent change, %", fontsize=8, color=MUTED)
        ax.set_title(lab, loc="left", fontsize=9, color=INK)
    axes[0].legend(frameon=False, fontsize=7)
    fig.tight_layout()
    fig.savefig(OUT / "weekly_betas.png", dpi=160)
    plt.close(fig)

# --------------------------------------------------------------------------- page data

def _rows(frame):
    frame = frame.astype(object).where(pd.notna(frame), None)
    return json.loads(frame.to_json(orient="records", date_format="iso", default_handler=str))


def export_dash(df, ev, betas, lag, base, pr):
    """One JSON file per dataset for the published page: {rows, meta} with this script attached."""
    d = OUT / "dash"; d.mkdir(exist_ok=True)
    code = Path(__file__).read_text()
    meta = lambda inputs: [{"label": "transmission.py", "value": code, "type": "code", "lang": "python"},
                           {"label": "Input", "value": inputs}]
    wk = df[["transits", "brent", "uk5y", "uk5y_be", "bank_rate", "de2y", "ecb_dfr"]].resample("W-FRI").agg(
        {"transits": "mean", "brent": "last", "uk5y": "last", "uk5y_be": "last", "bank_rate": "last",
         "de2y": "last", "ecb_dfr": "last"}).round(3)
    wk.index.name = "week"; wk = wk.reset_index(); wk["week"] = wk.week.dt.strftime("%Y-%m-%d")
    wk["transits"] = wk.transits.round(1)
    sets = {
        "weekly": (wk, "PortWatch Hormuz daily tanker transits; FRED DCOILBRENTEU; BoE IADB IUDSNPY, IUDSIZC, IUDBEDR; Bundesbank 2y zero yield"),
        "events": (ev.assign(t0=ev.t0.astype(str), t1=ev.t1.astype(str)), "weekly panel inputs, daily"),
        "betas": (betas, "weekly changes, Jan-Dec 2026"),
        "ofgem": (lag, "Ofgem cap announcements; FRED PNGASEUUSDM (TTF, monthly)"),
        "uk_energy": (base.dropna().round(2).rename_axis("month").reset_index().assign(month=lambda x: x.month.astype(str)),
                      "Ofgem caps (pre-July-2026 consumption basis), assumed CPI weight 3.2%"),
        "pricing": (pr, "BoE IADB; Bundesbank; ECB deposit rate from ECB press releases"),
    }
    for k, (frame, inp) in sets.items():
        (d / f"{k}.json").write_text(json.dumps({"rows": _rows(frame), "meta": meta(inp)}))


# --------------------------------------------------------------------------- main

SITE_DATA = HERE.parent / "map-prototype" / "site" / "data" / "macro.json"


def export_site(df, ev, betas, base, pr):
    """One compact file for the tracker's 'UK rates' tab: daily series since Jan 2026 plus the summary tables."""
    cols = {"transits_7d": "tr", "brent": "brent", "ttf_daily": "ttf", "bank_rate": "br", "ois_2y": "ois2",
            "gilt_2y": "g2", "infl_5y": "inf5", "uk5y_be": "be5", "uk5y": "uk5", "de2y": "de2", "ecb_dfr": "dfr"}
    d = df.reindex(columns=list(cols)).rename(columns=cols)
    d = d[d[["brent", "ois2", "uk5", "ttf"]].notna().any(axis=1)].loc["2026-01-01":]
    d[["br", "dfr"]] = d[["br", "dfr"]].ffill()
    d = d.round({"tr": 1, "brent": 2, "ttf": 2, "br": 2, "ois2": 3, "g2": 3, "inf5": 3, "be5": 3, "uk5": 3, "de2": 3, "dfr": 2})
    rows = [[i.strftime("%Y-%m-%d")] + [None if pd.isna(v) else float(v) for v in r] for i, r in zip(d.index, d.values)]
    e20 = ev[ev.horizon_days == 20]
    out = dict(
        updated=pd.Timestamp.now().strftime("%Y-%m-%d"),
        cols=["date"] + list(cols.values()), rows=rows,
        events=[dict(date=r.date, name=r.event, kind=r.kind, note=r.note, brent_pct=r.brent_pct, uk5y_bp=r.uk5y_bp,
                     be_bp=r.uk5y_be_bp, de2y_bp=r.de2y_bp, tr_before=r.transits_before, tr_after=r.transits_after)
                for r in e20.itertuples()],
        betas=betas[betas.regime.str.startswith("war")].to_dict("records"),
        pricing=pr.to_dict("records"),
        uk_energy=[dict(month=str(k), cap=v.cap, contrib=round(v.cpi_contrib_pp, 2)) for k, v in base.dropna().iterrows()],
        weights={k: v["value"] for k, v in INPUTS["cpi_weights"].items()},
        ofgem=INPUTS["ofgem_cap_gbp"]["values"],
    )
    SITE_DATA.write_text(json.dumps(out, separators=(",", ":"), default=lambda o: None if pd.isna(o) else str(o)))
    print("wrote", SITE_DATA, f"{SITE_DATA.stat().st_size / 1e3:.0f} kB")


def main():
    df = load_panel()
    df.to_csv(OUT / "panel_daily.csv")
    ev = event_table(df); ev.to_csv(OUT / "event_windows.csv", index=False)
    betas, dw = weekly_betas(df); betas.to_csv(OUT / "weekly_betas.csv", index=False)
    lag = ttf_to_cap_check(); lag.to_csv(OUT / "ofgem_vs_ttf.csv", index=False)
    scen = {}
    for lab, ch in [("Apr-27 cap flat", 0.0), ("Apr-27 cap +15%", 0.15), ("Apr-27 cap -15%", -0.15)]:
        scen[lab] = uk_energy_contribution(ch)
    pd.concat(scen, axis=1).to_csv(OUT / "uk_household_energy_scenarios.csv")
    pr = pricing_table(df); pr.to_csv(OUT / "policy_pricing.csv", index=False)
    chart_dashboard(df); chart_scatter(dw)

    base = scen["Apr-27 cap flat"]
    summary = dict(
        events=ev[ev.horizon_days == 20].to_dict("records"),
        betas=betas.to_dict("records"),
        ofgem_vs_ttf=lag.to_dict("records"),
        uk_energy_contrib_pp={str(k): round(v, 2) for k, v in base["cpi_contrib_pp"].dropna().items()},
        uk_jump_dec26_to_jan27_pp=round(base.loc[pd.Period("2027-01", "M"), "cpi_contrib_pp"]
                                        - base.loc[pd.Period("2026-12", "M"), "cpi_contrib_pp"], 2),
        ea_energy_contrib_nov26_pp=round(W_EA_ENERGY * 18.1, 2),
        pricing=pr.to_dict("records"),
    )
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
    export_dash(df, ev, betas, lag, base, pr)
    export_site(df, ev, betas, base, pr)
    pd.set_option("display.width", 200)
    print(ev.drop(columns="note").to_string(index=False)); print()
    print(betas.to_string(index=False)); print()
    print(lag.to_string(index=False)); print()
    print(base.dropna().round(2).to_string()); print()
    print(pr.to_string(index=False))


if __name__ == "__main__":
    main()
