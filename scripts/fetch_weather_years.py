"""Fetch historical German load / wind / solar (2015-2024) from Energy-Charts.

Source: Energy-Charts.info (Fraunhofer ISE) public_power API, country=de,
15-min values (CC BY 4.0). Monthly requests; hourly means are written to
data/processed/weather_years_hourly.csv.gz (derived, attributed). Raw JSON
is cached in data/raw/ (git-ignored).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "energy_charts_public_power"
OUT = ROOT / "data" / "processed" / "weather_years_hourly.csv.gz"
URL = "https://api.energy-charts.info/public_power"
KEEP = {"Load": "load_mw", "Wind onshore": "wind_onshore_mw",
        "Wind offshore": "wind_offshore_mw", "Solar": "solar_mw"}


def fetch_month(y: int, m: int) -> dict:
    RAW.mkdir(parents=True, exist_ok=True)
    f = RAW / f"de_{y}_{m:02d}.json"
    if f.exists():
        return json.loads(f.read_text())
    start = pd.Timestamp(year=y, month=m, day=1, tz="Europe/Berlin")
    end = start + pd.offsets.MonthBegin(1) - pd.Timedelta(minutes=15)
    params = {"country": "de", "start": start.isoformat(), "end": end.isoformat()}
    for attempt in range(5):
        r = requests.get(URL, params=params, timeout=120)
        if r.status_code == 200:
            f.write_text(r.text)
            return r.json()
        time.sleep(5 * (attempt + 1))
    r.raise_for_status()


def to_frame(d: dict) -> pd.DataFrame:
    idx = pd.to_datetime(d["unix_seconds"], unit="s", utc=True)
    cols = {KEEP[p["name"]]: p["data"] for p in d["production_types"] if p["name"] in KEEP}
    return pd.DataFrame(cols, index=idx, dtype=float)


def main(y0: int = 2015, y1: int = 2024) -> None:
    parts = []
    for y in range(y0, y1 + 1):
        for m in range(1, 13):
            parts.append(to_frame(fetch_month(y, m)))
            print(y, m, len(parts[-1]), flush=True)
    q = pd.concat(parts).sort_index()
    q = q[~q.index.duplicated()]
    h = q.resample("1h").mean()
    h.index.name = "timestamp"
    h.to_csv(OUT, float_format="%.1f")
    print("wrote", OUT, h.shape, h.isna().sum().to_dict())


if __name__ == "__main__":
    main(*(int(a) for a in sys.argv[1:3]))
