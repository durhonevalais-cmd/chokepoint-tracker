# Chokepoint Cargo Tracker

Estimated oil flows through 28 shipping chokepoints (IMF PortWatch, calibrated to US EIA), and how the 2026 Hormuz closure is feeding through to UK rates and inflation.

## How it updates

`.github/workflows/update.yml` refreshes the data every day at 07:30 UTC, takes a ship snapshot every hour, and can be run by hand from the Actions tab:

1. `update_all.py` refreshes every source and rebuilds the page data:
   - `map-prototype/fetch_portwatch.py`, `build_chokepoints.py`: IMF PortWatch transits and tanker tonnage
   - `macro/fetch_macro.py`: Brent and monthly TTF (FRED), Bank Rate and gilts (Bank of England), German 2-year (Bundesbank)
   - `macro/fetch_boe_curves.py`: Bank of England OIS, gilt and inflation curves
   - `macro/fetch_acer_gas.py`: daily gas price from ACER's LNG price assessment
   - `macro/transmission.py`: the rates analysis
2. New data is committed back to this repository.
3. Every hour, `map-prototype/fetch_live_ships.py` takes the latest position of tankers near the main chokepoints from Open Waters AIS (Data: AISHub contributors). It is published but never committed, so no position history is kept or offered for download.
4. `build_public.py` copies `map-prototype/site` to `_site` and GitHub Pages publishes it.

If a source fails, its previous data stays and the rest still updates. Hand-entered figures (Ofgem caps, ECB rate path, CPI weights, pipeline capacities) are in `inputs/manual_inputs.json`.

## Sources

IMF PortWatch; US EIA; Bank of England; FRED (Federal Reserve Bank of St. Louis); Deutsche Bundesbank; ACER (Source: ACER); Ofgem; ONS; Lloyd's List Intelligence; Open Waters AIS / AISHub contributors; Natural Earth (public domain); Leaflet (BSD-2-Clause, see `map-prototype/site/lib`). Analysis and estimates are the author's own.
