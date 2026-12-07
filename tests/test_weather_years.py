import numpy as np
import pandas as pd
import pytest

from adequacy import data, fleet, lole
from adequacy import weather_years as W


@pytest.fixture(scope="module")
def inst():
    return data.load_installed()


@pytest.fixture(scope="module")
def wy():
    return W.load_weather_years()


def test_weather_years_complete(wy):
    counts = wy.groupby("wy").size()
    assert list(counts.index) == list(range(2015, 2025))
    # hourly, allowing for leap years and one trailing hour cut at the end
    assert all(8759 <= n <= 8784 for n in counts)
    assert wy[["load_mw", "wind_onshore_mw", "wind_offshore_mw", "solar_mw"]].notna().all().all()
    assert (wy["load_mw"] > 25000).all()


def test_capacity_factors_bounded(wy, inst):
    cf = W.capacity_factors(wy, inst)
    for c in ("wind_onshore_cf", "wind_offshore_cf", "solar_cf"):
        assert cf[c].min() >= 0.0
        assert cf[c].max() <= 1.0
        assert (cf[c] >= 0.999).mean() < 1e-3  # stock interpolation keeps CF > 1 to a handful of hours
    assert 0.15 < cf["wind_onshore_cf"].mean() < 0.25


def test_load_scaling_and_identity(wy, inst):
    rl = W.synthetic_residual_load(wy, inst, 2026, load_mean_mw=50000.0)
    assert rl.groupby("wy")["load_mw"].mean().sub(50000.0).abs().max() < 1e-6
    ident = rl["load_mw"] - rl["wind_onshore_mw"] - rl["wind_offshore_mw"] - rl["solar_mw"]
    assert (rl["residual_load_mw"] - ident).abs().max() < 1e-6
    # more VRE never raises residual load
    rl2 = W.synthetic_residual_load(wy, inst, 2026, load_mean_mw=50000.0, vre_scale=1.5)
    assert (rl2["residual_load_mw"] <= rl["residual_load_mw"] + 1e-9).all()


def test_level_correction_reanchors_mean_cf(wy, inst):
    k = W.level_correction(wy, inst, ref_years=(2023, 2024))
    cf = W.capacity_factors(wy, inst)
    ref = cf[cf.wy.isin([2023, 2024])].groupby("wy")["solar_cf"].mean().mean()
    assert k["solar_mw"] * cf.groupby("wy")["solar_cf"].mean().mean() == pytest.approx(ref)


def test_no_maintenance_matches_v01_draws(inst):
    ins = fleet.installed_mw(inst, 2026)
    m = W.sample_monthly_capacity(ins, W.NO_MAINTENANCE, n_draws=5000, seed=7)
    v1 = np.sort(lole.sample_capacity(ins, n_draws=5000, seed=7))
    for i in range(12):
        np.testing.assert_allclose(m.draws[i], v1)


def test_maintenance_only_removes_capacity_outside_winter(inst):
    ins = fleet.installed_mw(inst, 2026)
    flat = W.sample_monthly_capacity(ins, W.NO_MAINTENANCE, n_draws=5000)
    mt = W.sample_monthly_capacity(ins, W.MAINTENANCE_ASSUMED, n_draws=5000)
    for m in (1, 2, 12):
        np.testing.assert_allclose(mt.draws[m - 1], flat.draws[m - 1])
    assert mt.draws[6].mean() < flat.draws[6].mean() - 5000  # July maintenance ~15 % of thermal


def _toy():
    idx = pd.date_range("2030-01-01", periods=24 * 60, freq="h", tz="Europe/Berlin")
    rng = np.random.default_rng(1)
    rl = pd.DataFrame({"wy": np.where(np.arange(len(idx)) < len(idx) / 2, 1, 2),
                       "residual_load_mw": 900 + 80 * rng.standard_normal(len(idx))}, index=idx)
    draws = np.sort(rng.normal(1000, 50, 4000))
    cap = W.MonthlyCapacity(np.tile(draws, (12, 1)))
    return rl, cap


def test_lole_monotone_and_eue_closed_form():
    rl, cap = _toy()
    a = W.pooled_lole(cap, rl)
    b = W.pooled_lole(cap, rl, shift_mw=50)
    c = W.pooled_lole(cap, rl, imports_mw=50)
    assert b > a > c
    g = W.lole_by_year(cap, rl)
    need = rl["residual_load_mw"].to_numpy()
    brute = np.maximum(0, need[:, None] - cap.draws[0][None, :]).mean(axis=1)
    assert g["eue_gwh"].sum() == pytest.approx(brute.sum() / 1000.0, rel=1e-9)


def test_calibration_hits_target():
    rl, cap = _toy()
    d = W.load_shift_to_target(cap, rl, target_h=5.0, lo=-2000, hi=2000)
    assert W.pooled_lole(cap, rl, shift_mw=d) == pytest.approx(5.0, abs=0.2)


def test_elcc_firm_is_nameplate_and_zero_gen_is_zero():
    rl, cap = _toy()
    d = W.load_shift_to_target(cap, rl, target_h=5.0, lo=-2000, hi=2000)
    assert W.elcc(cap, rl, 30.0, d, target_h=5.0, span_mw=500) == pytest.approx(30.0, abs=1.0)
    assert W.elcc(cap, rl, 0.0, d, target_h=5.0, span_mw=500) == pytest.approx(0.0, abs=1.0)
    # a resource producing only in hours far from the risk carries ~nothing
    gen = pd.Series(np.where(rl["residual_load_mw"] < 800, 30.0, 0.0), index=rl.index)
    assert W.elcc(cap, rl, gen, d, target_h=5.0, span_mw=500) < 3.0
