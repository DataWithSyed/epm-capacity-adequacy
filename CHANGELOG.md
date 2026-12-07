# Changelog

## 0.2.0 (2026-12-07)

- New `adequacy.weather_years`: ten historical weather years (Energy-Charts 2015-2024 load / wind / solar, CC BY 4.0) replayed on the 2026 fleet, with installed stock interpolated within the year and a VRE level correction k for the drift in public-series CF.
- ASSUMED seasonal thermal maintenance profile (A-C11) in a month-by-month unit-outage Monte Carlo. The flat profile reproduces the v0.1.0 draws exactly.
- Firm surplus against a 2.77 h/a calibration point and Garver (1966) ELCC with a weather-year jackknife.
- `scripts/fetch_weather_years.py`, `scripts/run_weather_years.py`, `docs/weather_years.md`, figures 04-05 and seven new results files.
- Validation of the weather years on the 2025 fleet against observed 2025 residual load.
- `scipy` added to the requirements; the existing Spearman test needed it.
- 20 tests (9 new). v0.1.0 results are unchanged.

## 0.1.0 (2026-11-13)

- Initial release: residual-load duration curves, scarcity hours, derated margins, LOLE Monte Carlo screen and the H2-2026 underpricing test.
