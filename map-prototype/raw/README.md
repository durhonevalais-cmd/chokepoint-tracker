Raw IMF PortWatch pulls used for the prototype (fetched 7 Dec 2026 via the public ArcGIS API).
- monthly_tanker_transits.csv: SUM(n_tanker) per chokepoint per month, Daily_Chokepoints_Data, year>2024.
  Nov 2026 covers 1-29 Nov only (PortWatch lag).
- hormuz_daily.csv: date,n_tanker,n_total for chokepoint6, 2025-01-01 to 2026-11-29.
Refresh with fetch_portwatch.py on a machine that can reach services9.arcgis.com.
