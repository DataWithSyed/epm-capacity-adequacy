# v0.2.0: weather-year LOLE screen, seasonal maintenance and ELCC

v0.1.0 screened adequacy only on the observed 2025-26 residual-load path. That is one weather sample with no deep cold Dunkelflaute. v0.2.0 replays **ten historical weather years (2015-2024)** on the **2026 fleet**. It adds an **ASSUMED seasonal maintenance profile**, measures the **firm surplus** against a 2.77 h/a calibration point, and computes **Garver ELCC** values for wind and solar. Code: `src/adequacy/weather_years.py`. Runner: `scripts/run_weather_years.py` (~85 s). Data fetch: `scripts/fetch_weather_years.py`.

## Data

The data are Energy-Charts.info (Fraunhofer ISE) `public_power` values for country `de`, at 15-minute resolution, 2015-01-01 to 2024-12-31. The series used are Load, Wind onshore, Wind offshore and Solar (CC BY 4.0, fetched 2026-12-07). They are averaged to hourly values in `data/processed/weather_years_hourly.csv.gz` (87,671 h, no gaps). Installed stock is the Energy-Charts yearly stock already shipped in `installed_gw.csv`.

## Method

1. **Capacity factors.** CF_t = public net output / installed stock. The stock is interpolated linearly within each year between the year-end values, because a flat yearly mean gave offshore CF = 1.34 in late 2015 while that fleet tripled. After interpolation, only 4 offshore hours exceed 1.0, and they are clipped.
2. **Level correction (k).** Public net generation excludes self-consumed rooftop PV and already includes curtailment. As a result, the solar CF on total stock drifts from 0.111 (2015) to 0.081 (2024) and 0.080 (2025). Scaling 2015 weather by the stock ratio alone would overstate today's public-series solar. k re-anchors each technology's *average* CF to the 2023-2025 mean and keeps the hourly and inter-annual weather variation: onshore **1.000**, offshore **0.873**, solar **0.816**. The uncorrected "raw stock ratio" variant is in `results/weather_years_lole.csv` (`vre_level=raw_stock_ratio`).
3. **Load.** The hourly shape of each weather year is scaled to the observed 2025 mean load of the lab panel (53,176 MW).
4. **Residual load** = scaled load − CF × 2026 stock × k (onshore 71.8 GW, offshore 11.7 GW, solar AC 120.7 GW).
5. **Capacity.** This uses the v0.1.0 unit-outage Monte Carlo (same ASSUMED deratings and unit sizes, 20,000 draws). It now runs month by month. With the ASSUMED maintenance profile (A-C11), the availability of thermal units is reduced by 0 (Dec-Feb), 3 % (Mar, Nov), 8 % (Apr, Oct), 12 % (May, Sep) and 15 % (Jun-Aug) of nameplate. With no maintenance, the draws equal v0.1.0 exactly (test).
6. **Pooled LOLE** = mean over the 10 weather years of the annual Σ LOLP. EUE uses the same closed form as v0.1.0.
7. **Firm surplus.** The flat load shift D that brings pooled LOLE to **2.77 h/a** is found by bisection. 2.77 h/a is the DE-LU reliability standard set in the 2021 joint declaration of the German and Luxembourg ministries (Regulation (EU) 2019/943 Art. 25). Here it is used **only as a calibration point**. This isolated-zone screen is not the ERAA / BNetzA probabilistic market model and is not a compliance check.
8. **ELCC (Garver 1966).** At the calibrated system (D applied, maintenance ASSUMED, no imports), a resource is added and the extra flat load that restores 2.77 h/a is found. The ranges come from a jackknife over weather years: D is re-calibrated and ELCC recomputed with one year left out.

## Validation: weather years on the 2025 fleet vs observed 2025

| | mean RL (GW) | p99 (GW) | max (GW) | hours > 60 GW |
|---|---:|---:|---:|---:|
| weather years 2015-2024 (range) | 25.6-29.4 | 57.2-61.7 | 64.4-69.5 | 34-140 |
| observed 2025 | 30.2 | 62.6 | 68.3 | 166 |

The peak statistics are in the observed range. 2025 sits at the high end of the mean and p99, which fits its weak-wind first quarter.

## Results (2026 fleet, level-corrected VRE)

Pooled LOLE, h/a (worst weather year in brackets):

| derating scale | imports | flat | maintenance ASSUMED |
|---:|---:|---:|---:|
| 1.0 (base) | 0 | 0.000 | 0.003 (2015: 0.025) |
| 0.9 | 0 | 1.86 (2023: 3.9) | 4.52 (2015: 10.3) |
| 0.9 | 5 GW | 0.02 | 0.10 |
| 0.8 | 0 | 57.2 (2015: 88.5) | 127.4 (2016: 172.6) |
| 0.8 | 5 GW | 9.5 | 20.1 |
| 0.8 | 10 GW | 0.36 | 1.09 |

Flat load shift to reach 2.77 h/a (positive = firm surplus on this screen), no imports:

| derating scale | flat | maintenance ASSUMED |
|---:|---:|---:|
| 1.0 | **+8.6 GW** | **+7.2 GW** |
| 0.9 | +0.6 GW | −0.8 GW |
| 0.8 | −7.3 GW | −8.6 GW |

5 GW of imports adds exactly 5 GW to each value, because imports enter as a flat allowance.

Findings:

- **With the base ASSUMED deratings the 2026 fleet clears every weather year.** The worst is 0.025 h (2015, with maintenance), and about 7-9 GW of extra flat load would be needed to reach 2.77 h/a. This confirms the v0.1.0 conclusion on ten weather years instead of one. It is still an isolated-zone screen: an availability shortfall of about 10 % (scale 0.9) removes the surplus, so **the conclusion depends on the deratings, not on the weather**.
- **The weather year matters by a factor of about 20.** At the calibrated system the annual LOLE ranges from 0.33 h (2018, 2021) to 6.98 h (2015) and 6.69 h (2023). These two worst years carry 49 % of the pooled LOLE.
- **The maintenance profile moves the risk out of winter.** Without maintenance, 82 % of the calibrated LOLE falls in Dec-Feb. With the ASSUMED profile, November (0.93 h) and October (0.61 h) become the riskiest months, because 3-8 % of thermal capacity is still out while load is rising. Maintenance placement is worth about 1.4 GW of surplus (8.6 → 7.2 GW). This is a sensitivity on an assumed profile, not an observation of German outage plans.
- **The ELCC of wind and solar is very low at the margin.** At the calibrated 2026 system: onshore wind **2.4 %** of nameplate (jackknife 2.4-2.6 %; mean CF 20.2 %), offshore **7.3 %** (6.1-8.2 %; CF 32.3 %), solar **0.4 %** (0.3-0.5 %; CF 8.3 %). +10 GW of onshore carries 237 MW (2.4 %). The binding hours are winter-evening calm periods, in which today's 72 GW onshore fleet already produces little, so extra turbines add little firm capacity. The sanity check is a 1 GW perfectly firm block, which returns 999.9 MW.

## Limitations

- Old-fleet CFs: newer turbines have higher CF and better low-wind output, so wind ELCC is probably understated. Historical curtailment is inside the series, and the k correction fixes only the average level.
- The load shape of 2015-2018 belongs to a more industrial system with fewer heat pumps. Scaling to the 2025 mean keeps the old shape and does not model new electrified heating peaks. That omission understates winter risk.
- The fleet is time-invariant within the year. Outages are independent and there is no common-mode cold-weather outage. Storage gets the v0.1.0 20 % capacity credit with no energy limit, demand response is not modelled, and imports are a flat allowance.
- Ten weather years is a short climate sample. Official studies use 30+ climate years.
