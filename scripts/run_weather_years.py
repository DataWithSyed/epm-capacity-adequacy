"""v0.2.0: weather-year LOLE screen, seasonal maintenance, surplus vs 2.77 h, Garver ELCC.

Writes results/weather_years_*.csv, results/summary_v02.json and
figures/04_weather_year_lole.png, figures/05_elcc.png.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from adequacy import data, fleet  # noqa: E402
from adequacy import weather_years as W  # noqa: E402
from adequacy.paths import FIGURES, RESULTS  # noqa: E402

ATTR = "Data: Energy-Charts.info (CC BY 4.0), 2015-2024 weather years on 2026 fleet; deratings/maintenance ASSUMED"
FLEET_YEAR = 2026


def main() -> None:
    RESULTS.mkdir(exist_ok=True)
    FIGURES.mkdir(exist_ok=True)
    inst = data.load_installed()
    panel = data.load_panel()
    wy = W.load_weather_years()
    load_mean = float(panel.loc[panel.index.year == 2025, "load_mw"].mean())
    k = W.level_correction(wy, inst, panel)
    rl = W.synthetic_residual_load(wy, inst, FLEET_YEAR, load_mean, k=k)
    rl_raw = W.synthetic_residual_load(wy, inst, FLEET_YEAR, load_mean)
    ins = fleet.installed_mw(inst, FLEET_YEAR)

    # --- validation: weather years on the 2025 fleet vs observed 2025 ------
    rl25 = W.synthetic_residual_load(wy, inst, 2025, load_mean, k=k)
    obs = panel.loc[panel.index.year == 2025, "residual_load_mw"]
    val = rl25.groupby("wy")["residual_load_mw"].agg(
        mean_mw="mean", p99_mw=lambda s: s.quantile(0.99), max_mw="max",
        hours_gt_60gw=lambda s: int((s > 60000).sum()))
    val.loc["observed_2025"] = [obs.mean(), obs.quantile(0.99), obs.max(), int((obs > 60000).sum())]
    val.to_csv(RESULTS / "weather_years_validation_2025_fleet.csv", float_format="%.1f")

    # --- per weather-year LOLE on the 2026 fleet ---------------------------
    rows = []
    caps = {}
    for mname, mprof in [("flat", W.NO_MAINTENANCE), ("maintenance_ASSUMED", W.MAINTENANCE_ASSUMED)]:
        for scale in (1.0, 0.9, 0.8):
            cap = W.sample_monthly_capacity(ins, mprof, derating_scale=scale)
            caps[(mname, scale)] = cap
            for imp in (0.0, 5000.0, 10000.0):
                for rlname, r in [("level_corrected", rl), ("raw_stock_ratio", rl_raw)]:
                    g = W.lole_by_year(cap, r, imports_mw=imp)
                    for y, row in g.iterrows():
                        rows.append({"maintenance": mname, "derating_scale": scale, "imports_mw": imp,
                                     "vre_level": rlname, "weather_year": int(y), **row.to_dict()})
    t = pd.DataFrame(rows)
    t.to_csv(RESULTS / "weather_years_lole.csv", index=False, float_format="%.4f")
    pooled = (t.groupby(["vre_level", "maintenance", "derating_scale", "imports_mw"])
               .agg(lole_mean_h=("lole_h", "mean"), lole_max_h=("lole_h", "max"),
                    worst_year=("lole_h", lambda s: int(t.loc[s.idxmax(), "weather_year"])),
                    eue_mean_gwh=("eue_gwh", "mean"), years_above_2_77=("lole_h", lambda s: int((s > W.RELIABILITY_STANDARD_H).sum())))
               .reset_index())
    pooled.to_csv(RESULTS / "weather_years_lole_pooled.csv", index=False, float_format="%.4f")

    # --- firm surplus vs the 2.77 h/a calibration point --------------------
    surplus = []
    for (mname, scale), cap in caps.items():
        for imp in (0.0, 5000.0):
            d = W.load_shift_to_target(cap, rl, imports_mw=imp)
            surplus.append({"maintenance": mname, "derating_scale": scale, "imports_mw": imp,
                            "load_shift_to_2_77h_mw": d})
    sp = pd.DataFrame(surplus)
    sp.to_csv(RESULTS / "weather_years_surplus.csv", index=False, float_format="%.2f")

    # --- month / weather-year attribution at the calibrated system ---------
    cap = caps[("maintenance_ASSUMED", 1.0)]
    D = float(sp.query("maintenance=='maintenance_ASSUMED' and derating_scale==1.0 and imports_mw==0")
              ["load_shift_to_2_77h_mw"].iloc[0])
    capf = caps[("flat", 1.0)]
    Df = float(sp.query("maintenance=='flat' and derating_scale==1.0 and imports_mw==0")
               ["load_shift_to_2_77h_mw"].iloc[0])
    att = []
    for mname, c, d in [("maintenance_ASSUMED", cap, D), ("flat", capf, Df)]:
        lp = W.hourly_lolp(c, rl["residual_load_mw"] + d)
        by_m = lp.groupby(lp.index.month).sum() / rl["wy"].nunique()
        for m, v in by_m.items():
            att.append({"maintenance": mname, "month": int(m), "lole_h_per_year": float(v)})
    pd.DataFrame(att).to_csv(RESULTS / "weather_years_lole_by_month.csv", index=False, float_format="%.4f")
    by_year_cal = W.lole_by_year(cap, rl, shift_mw=D)
    by_year_cal.to_csv(RESULTS / "weather_years_lole_calibrated.csv", float_format="%.4f")

    # --- Garver ELCC at the calibrated system -----------------------------
    cf = W.capacity_factors(wy, inst)
    res = {
        "firm_1gw_perfect": 1000.0,
        "wind_onshore_1gw": cf["wind_onshore_cf"] * 1000.0 * k["wind_onshore_mw"],
        "wind_offshore_1gw": cf["wind_offshore_cf"] * 1000.0 * k["wind_offshore_mw"],
        "solar_1gw": cf["solar_cf"] * 1000.0 * k["solar_mw"],
        "wind_onshore_10gw": cf["wind_onshore_cf"] * 10000.0 * k["wind_onshore_mw"],
        "solar_10gw": cf["solar_cf"] * 10000.0 * k["solar_mw"],
    }
    years = sorted(rl["wy"].unique())
    el = []
    for name, gen in res.items():
        mw = 10000.0 if name.endswith("10gw") else 1000.0
        e = W.elcc(cap, rl, gen, D)
        # jackknife over weather years (re-calibrate D on the 9 remaining years)
        jk = []
        for y in years:
            m = rl["wy"] != y
            sub = rl[m]
            g = gen[m] if isinstance(gen, pd.Series) else gen
            dj = W.load_shift_to_target(cap, sub)
            jk.append(W.elcc(cap, sub, g, dj))
        el.append({"resource": name, "nameplate_mw": mw, "elcc_mw": e, "elcc_pct": 100 * e / mw,
                   "jackknife_min_pct": 100 * min(jk) / mw, "jackknife_max_pct": 100 * max(jk) / mw,
                   "mean_cf_pct": 100 * float(np.mean(gen)) / mw})
    elt = pd.DataFrame(el)
    elt.to_csv(RESULTS / "weather_years_elcc.csv", index=False, float_format="%.2f")

    # --- figures ------------------------------------------------------------
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.3))
    sel = t[(t.vre_level == "level_corrected") & (t.imports_mw == 0) & (t.derating_scale == 0.8)]
    for mname, col in [("flat", "#4c72b0"), ("maintenance_ASSUMED", "#c44e52")]:
        s = sel[sel.maintenance == mname]
        ax[0].bar(s.weather_year + (-0.2 if mname == "flat" else 0.2), s.lole_h, width=0.4, color=col, label=mname)
    ax[0].axhline(W.RELIABILITY_STANDARD_H, color="k", ls="--", lw=1, label="2.77 h/a (calibration point)")
    ax[0].set_title("LOLE by weather year, 2026 fleet, deratings x0.8, no imports")
    ax[0].set_ylabel("h / year"); ax[0].legend(fontsize=8)
    a = pd.DataFrame(att)
    for mname, col in [("flat", "#4c72b0"), ("maintenance_ASSUMED", "#c44e52")]:
        s = a[a.maintenance == mname]
        ax[1].plot(s.month, s.lole_h_per_year, marker="o", color=col, label=mname)
    ax[1].set_xticks(range(1, 13)); ax[1].set_xlabel("month")
    ax[1].set_title("Where the risk sits at the 2.77 h calibrated system")
    ax[1].set_ylabel("LOLE contribution (h / year)"); ax[1].legend(fontsize=8)
    fig.text(0.01, 0.01, ATTR, fontsize=7, color="grey")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(FIGURES / "04_weather_year_lole.png", dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    e = elt.set_index("resource")
    ax.barh(e.index, e.elcc_pct, color="#55a868",
            xerr=[e.elcc_pct - e.jackknife_min_pct, e.jackknife_max_pct - e.elcc_pct], capsize=3, label="ELCC")
    ax.scatter(e.mean_cf_pct, e.index, color="k", marker="|", s=200, label="mean capacity factor")
    ax.set_xlabel("% of nameplate"); ax.set_title("Garver ELCC at the 2.77 h calibrated 2026 system")
    ax.legend(fontsize=8)
    fig.text(0.01, 0.01, ATTR, fontsize=6, color="grey")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(FIGURES / "05_elcc.png", dpi=130)
    plt.close(fig)

    summary = {
        "fleet_year": FLEET_YEAR, "weather_years": [int(y) for y in years], "hours": int(len(rl)),
        "load_mean_target_mw": load_mean, "vre_level_correction_k": k,
        "residual_load_2026_fleet": rl.groupby("wy")["residual_load_mw"].agg(["mean", "max"]).round(0).to_dict(),
        "pooled": pooled.to_dict(orient="records"), "surplus": sp.to_dict(orient="records"),
        "calibrated_shift_mw": {"maintenance_ASSUMED": D, "flat": Df},
        "elcc": elt.to_dict(orient="records"),
    }
    (RESULTS / "summary_v02.json").write_text(json.dumps(summary, indent=2, default=float))
    print(val.round(0).to_string())
    print(pooled[(pooled.vre_level == "level_corrected")].round(3).to_string())
    print(sp.round(0).to_string())
    print(pd.DataFrame(att).pivot(index="month", columns="maintenance", values="lole_h_per_year").round(3).to_string())
    print(by_year_cal.round(3).to_string())
    print(elt.round(1).to_string())


if __name__ == "__main__":
    main()
