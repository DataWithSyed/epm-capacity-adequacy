"""Weather-year resampling, seasonal maintenance and ELCC (v0.2.0).

v0.1.0 screened adequacy on the *observed* 2025-26 residual-load path only.
This module replays ten historical weather years (2015-2024, Energy-Charts
hourly load / wind / solar, CC BY 4.0) on today's fleet:

* wind and solar output of weather year y are turned into hourly capacity
  factors with the mean of the year-end installed stock of y-1 and y
  (Energy-Charts yearly stock) and multiplied by the target-year stock;
* the hourly load *shape* of year y is kept and scaled to a target mean
  load (default: observed 2025 mean of the lab panel);
* residual load = scaled load - rescaled wind - rescaled solar.

Known biases (documented, not corrected): old-fleet capacity factors (newer
turbines have higher CF -> wind understated), curtailment inside the
historical output, load shape of a more industrial 2015-2018 system.

On top of the unit-outage Monte Carlo of `lole.py` an **ASSUMED** monthly
planned-maintenance profile can remove extra thermal capacity outside
winter. Pooled LOLE = mean over weather years of the annual LOLE.

`load_shift_to_target` finds the flat load shift D such that the pooled
LOLE equals a target (default 2.77 h/a, the DE-LU reliability standard of
2021, used here *only as a calibration point*; this screen is not a
compliance check). D > 0 means "firm surplus" on this screen.

`elcc` follows Garver (1966): at the calibrated system, add a resource and
find the extra flat load that restores the target LOLE.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import lole
from .fleet import FLEET
from .paths import PROCESSED

TZ = "Europe/Berlin"
VRE = {"wind_onshore_mw": "wind_onshore", "wind_offshore_mw": "wind_offshore", "solar_mw": "solar_ac"}
THERMAL = ("lignite", "hard_coal", "gas", "oil", "other_non_renewable", "biomass")

# ASSUMED extra planned-outage share of thermal nameplate by calendar month
# (maintenance concentrated in the low-demand season; zero in Dec-Feb so the
# winter peak is unchanged vs v0.1.0). Screening judgement, register A-C11.
MAINTENANCE_ASSUMED = {1: 0.0, 2: 0.0, 3: 0.03, 4: 0.08, 5: 0.12, 6: 0.15, 7: 0.15,
                       8: 0.15, 9: 0.12, 10: 0.08, 11: 0.03, 12: 0.0}
NO_MAINTENANCE = {m: 0.0 for m in range(1, 13)}
RELIABILITY_STANDARD_H = 2.77  # DE-LU LOLE standard (BMWK/MENAT joint declaration 2021)


def load_weather_years(path=None) -> pd.DataFrame:
    p = path or PROCESSED / "weather_years_hourly.csv.gz"
    d = pd.read_csv(p)
    d["timestamp"] = pd.to_datetime(d["timestamp"], utc=True).dt.tz_convert(TZ)
    d = d.set_index("timestamp").sort_index()
    d["wy"] = d.index.year
    return d


def avg_installed_mw(installed: pd.DataFrame, key: str, year: int) -> float:
    """Mean of year-end stock y-1 and y (GW -> MW)."""
    a, b = installed.loc[year - 1, key], installed.loc[year, key]
    return float(np.nanmean([a, b])) * 1000.0


def installed_path_mw(idx: pd.DatetimeIndex, installed: pd.DataFrame, key: str) -> np.ndarray:
    """Hourly installed stock (MW), linear within each year between year-end stocks.

    Energy-Charts reports year-end stock; fast build-out years (offshore
    2015: 1.0 -> 3.4 GW) would otherwise give CF > 1 late in the year.
    """
    y = idx.year.to_numpy()
    start = pd.to_datetime([f"{v}-01-01" for v in y]).tz_localize(idx.tz)
    frac = ((idx - start) / pd.Timedelta(days=1)).to_numpy() / np.where(pd.DatetimeIndex(start).is_leap_year, 366, 365)
    a = np.array([installed.loc[v - 1, key] for v in y], dtype=float)
    b = np.array([installed.loc[v, key] for v in y], dtype=float)
    return (a + (b - a) * frac) * 1000.0


def capacity_factors(wy: pd.DataFrame, installed: pd.DataFrame) -> pd.DataFrame:
    """Hourly CF = public net output / interpolated installed stock, clipped to [0, 1]."""
    out = pd.DataFrame(index=wy.index)
    for col, key in VRE.items():
        cap = installed_path_mw(wy.index, installed, key)
        out[col.replace("_mw", "_cf")] = (wy[col].to_numpy() / cap).clip(0.0, 1.0)
    out["wy"] = wy["wy"]
    return out


def level_correction(wy: pd.DataFrame, installed: pd.DataFrame, panel: pd.DataFrame | None = None,
                     ref_years: tuple[int, ...] = (2023, 2024, 2025)) -> dict[str, float]:
    """k_tech = mean public-series CF of `ref_years` / mean CF of all weather years.

    Public net generation excludes self-consumed rooftop PV and includes
    curtailment, so the CF on total installed stock drifts (solar 0.110 in
    2015 -> 0.080 in 2024-25). Scaling old weather years by the stock ratio
    alone would overstate today's public-series output. k re-anchors the
    *average level* to recent years and keeps the hourly and inter-annual
    weather variation. Years missing from `wy` are taken from `panel`.
    """
    cf = capacity_factors(wy, installed)
    out = {}
    for col, key in VRE.items():
        c = col.replace("_mw", "_cf")
        ref = []
        for y in ref_years:
            if y in set(cf["wy"]):
                ref.append(cf.loc[cf["wy"] == y, c].mean())
            elif panel is not None and (panel.index.year == y).any():
                ref.append(panel.loc[panel.index.year == y, col].mean() / avg_installed_mw(installed, key, y))
        out[col] = float(np.mean(ref) / cf.groupby("wy")[c].mean().mean()) if ref else 1.0
    return out


def synthetic_residual_load(wy: pd.DataFrame, installed: pd.DataFrame, fleet_year: int = 2026,
                            load_mean_mw: float = 53175.5, vre_scale: float = 1.0,
                            k: dict[str, float] | None = None) -> pd.DataFrame:
    """Residual load of each weather year on the `fleet_year` VRE stock.

    `k` = optional per-tech level correction (see `level_correction`).
    """
    k = k or {}
    cf = capacity_factors(wy, installed)
    load = wy["load_mw"] * wy["wy"].map(load_mean_mw / wy.groupby("wy")["load_mw"].mean())
    out = pd.DataFrame({"wy": wy["wy"], "load_mw": load})
    vre = 0.0
    for col, key in VRE.items():
        g = cf[col.replace("_mw", "_cf")] * float(installed.loc[fleet_year, key]) * 1000.0 * vre_scale * k.get(col, 1.0)
        out[col] = g
        vre = vre + g
    out["residual_load_mw"] = out["load_mw"] - vre
    return out


@dataclass
class MonthlyCapacity:
    """Sorted capacity draws per calendar month (12 x N)."""
    draws: np.ndarray  # shape (12, N), sorted along axis 1

    @property
    def n(self) -> int:
        return self.draws.shape[1]


def sample_monthly_capacity(installed_mw: dict[str, float], maintenance: dict[int, float] = MAINTENANCE_ASSUMED,
                            n_draws: int = 20000, seed: int = 42, derating_scale: float = 1.0,
                            extra_firm_mw: float = 0.0) -> MonthlyCapacity:
    """Unit-outage Monte Carlo with month-specific thermal availability.

    Thermal units' availability p becomes p*scale - maintenance[m] (floored
    at 0); the same random stream (seed) is used for every month so months
    differ only by the maintenance profile.
    """
    units = lole.unit_counts(installed_mw)
    out = np.zeros((12, n_draws))
    for m in range(1, 13):
        rng = np.random.default_rng(seed)
        tot = np.zeros(n_draws)
        for name, (n, unit, p) in units.items():
            pa = min(1.0, p * derating_scale)
            if name in THERMAL:
                pa = max(0.0, pa - maintenance[m])
            tot += rng.binomial(n, pa, size=n_draws) * unit
        out[m - 1] = np.sort(tot + extra_firm_mw)
    return MonthlyCapacity(out)


def hourly_lolp(cap: MonthlyCapacity, need_mw: pd.Series) -> pd.Series:
    """LOLP_t = P(C_month(t) < need_t)."""
    months = need_mw.index.month.to_numpy()
    v = need_mw.to_numpy()
    p = np.empty(len(v))
    for m in range(1, 13):
        sel = months == m
        p[sel] = np.searchsorted(cap.draws[m - 1], v[sel], side="left") / cap.n
    return pd.Series(p, index=need_mw.index, name="lolp")


def lole_by_year(cap: MonthlyCapacity, rl: pd.DataFrame, imports_mw: float = 0.0,
                 shift_mw: float = 0.0, extra_gen_mw: pd.Series | float = 0.0) -> pd.DataFrame:
    """Annual LOLE (h), EUE (GWh) and hours with LOLP>1 % per weather year."""
    need = rl["residual_load_mw"] - imports_mw + shift_mw - extra_gen_mw
    lp = hourly_lolp(cap, need)
    # EUE: E[max(0, need - C)] per hour, month by month
    eue = np.zeros(len(need))
    months = need.index.month.to_numpy()
    v = need.to_numpy()
    for m in range(1, 13):
        sel = months == m
        c = cap.draws[m - 1]
        k = np.searchsorted(c, v[sel], side="left")
        prefix = np.concatenate([[0.0], np.cumsum(c)])
        eue[sel] = (k * v[sel] - prefix[k]) / cap.n
    df = pd.DataFrame({"wy": rl["wy"].to_numpy(), "lolp": lp.to_numpy(), "eue_mwh": eue,
                       "gt1": (lp.to_numpy() > 0.01)})
    g = df.groupby("wy").agg(lole_h=("lolp", "sum"), eue_gwh=("eue_mwh", lambda s: s.sum() / 1000.0),
                             hours_lolp_gt_1pct=("gt1", "sum"))
    return g


def pooled_lole(cap, rl, **kw) -> float:
    return float(lole_by_year(cap, rl, **kw)["lole_h"].mean())


def _bisect(f, lo: float, hi: float, target: float, tol: float = 1.0, it: int = 80) -> float:
    """Find x in [lo, hi] with f(x) ~ target for f increasing in x."""
    flo, fhi = f(lo), f(hi)
    if not (flo <= target <= fhi):
        raise ValueError(f"target {target} not bracketed: f({lo})={flo}, f({hi})={fhi}")
    for _ in range(it):
        mid = 0.5 * (lo + hi)
        if f(mid) < target:
            lo = mid
        else:
            hi = mid
        if hi - lo < tol:
            break
    return 0.5 * (lo + hi)


def load_shift_to_target(cap, rl, target_h: float = RELIABILITY_STANDARD_H, imports_mw: float = 0.0,
                         lo: float = -60000.0, hi: float = 60000.0) -> float:
    """Flat load shift D (MW) with pooled LOLE(RL + D) = target. D>0 = surplus."""
    return _bisect(lambda d: pooled_lole(cap, rl, imports_mw=imports_mw, shift_mw=d), lo, hi, target_h)


def elcc(cap, rl, extra_gen_mw: pd.Series | float, base_shift_mw: float,
         target_h: float = RELIABILITY_STANDARD_H, imports_mw: float = 0.0, span_mw: float = 20000.0) -> float:
    """Garver ELCC (MW): extra flat load the resource carries at equal LOLE."""
    d = _bisect(lambda x: pooled_lole(cap, rl, imports_mw=imports_mw, shift_mw=base_shift_mw + x,
                                      extra_gen_mw=extra_gen_mw), -span_mw, span_mw, target_h, tol=0.5)
    return d


def tech_installed_mw(installed: pd.DataFrame, year: int) -> dict[str, float]:
    from .fleet import installed_mw
    return installed_mw(installed, year)


__all__ = [n for n in dir() if not n.startswith("_")] + ["FLEET"]
