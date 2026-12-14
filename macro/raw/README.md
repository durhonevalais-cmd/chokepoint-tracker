Raw pulls for the macro transmission layer (fetched 9 Dec 2026 through the web fetch tool, since this sandbox's proxy blocks direct downloads).
- brent_fred.csv: FRED DCOILBRENTEU, Brent spot $/bbl, daily (to 1 Dec 2026).
- boe_rates.csv: BoE IADB IUDBEDR Bank Rate, IUDSNPY 5y nominal gilt par yield, IUDMNPY 10y. (No 2y gilt series exists in IADB.)
- boe_infl_sonia.csv: BoE IADB IUDSIZC 5y implied inflation (RPI, zero coupon), IUDSOIA SONIA.
- de2y_bundesbank.csv: Bundesbank BBSIS German 2y zero yield (proxy for EA 2y; ECB data portal unreachable from here).
- ttf_monthly_fred.csv: FRED PNGASEUUSDM, IMF TTF gas $/MMBtu, monthly (to Oct 2026).
Transcribed by a fetch tool, so re-pull with fetch_macro.py on a normal machine before publishing numbers (script added 11 Dec 2026).
