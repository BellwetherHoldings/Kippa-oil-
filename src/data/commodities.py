"""Build an inventory-surprise panel for any declared commodity.

Roadmap item `multi-commodity`, listed as "expand to natural gas, refined
products, and other commodities". That is a months-long architectural change
if taken whole — 37 source files mention crude or WTI — so this is the
smallest increment that is genuinely useful and genuinely honest:

  1. Commodities become CONFIGURATION (config/commodities.json) rather than
     hardcoded series ids, so adding one is a config change.
  2. The surprise computation is REUSED, not reimplemented. compute_surprise
     from the crude engine is called directly, so every commodity's z-score
     is produced by identical arithmetic and the results are comparable.
  3. Nothing is wired into the composite. Loading is not validating.

WHY THIS ONE IS DIFFERENT FROM THE OTHER RECENT ADDITIONS. The news sentiment
and the geopolitical feature could not be validated because they had no
history. These do: natural gas storage goes back to 2010 in weekly form and
Henry Hub prices to 1997, distillate and gasoline stocks to the early 1990s.
So the question "does the platform's inventory-surprise approach work on
anything other than crude" is answerable TODAY, and it is answered in
research/multi_commodity_edge_2026-12-27.md rather than assumed either way.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = _REPO_ROOT / "config" / "commodities.json"
DATA_DIR = _REPO_ROOT / "data"


def declared() -> dict[str, dict[str, Any]]:
    return json.loads(CONFIG.read_text())["commodities"]


def load_stocks(name: str) -> pd.DataFrame:
    """Weekly stock level and change for one commodity."""
    from src.data.eia_client import get_series
    spec = declared()[name]
    df = get_series(spec["stocks_series"]).copy()
    df["period"] = pd.to_datetime(df["period"])
    df = df.sort_values("period").reset_index(drop=True)
    df["weekly_change"] = df["value"].diff()
    return df[["period", "value", "weekly_change"]]


def load_prices(name: str) -> pd.DataFrame | None:
    spec = declared()[name]
    if not spec.get("price_series"):
        return None
    from src.data.eia_client import get_series
    df = get_series(spec["price_series"]).copy()
    df["period"] = pd.to_datetime(df["period"])
    return (df.sort_values("period")
              .rename(columns={"value": "price"})[["period", "price"]]
              .reset_index(drop=True))


def build_panel(name: str, horizon_days: int = 7,
                release_lag_days: int = 6) -> pd.DataFrame:
    """Surprise z-score against forward return, aligned to PUBLICATION.

    release_lag_days defaults to 6 for the same reason it does in the crude
    panel: EIA's `period` is the week described, not the day it was released.
    Entering on the period date rather than the release produced an apparent
    crude edge of -0.13 (p 0.0003) that collapsed to +0.007 (p 0.85) once
    aligned properly. Any commodity measured here inherits that correction;
    getting it wrong would manufacture an edge on every one of them at once.
    """
    from src.engines.scoring.inventory_surprise import compute_surprise

    stocks = load_stocks(name)
    surprise = compute_surprise(stocks).dropna(subset=["surprise_z"])
    prices = load_prices(name)
    if prices is None or prices.empty:
        raise ValueError(f"{name} has no price series; cannot return-test it")

    rows = []
    px = prices.sort_values("period").reset_index(drop=True)
    for _, r in surprise.iterrows():
        entry_target = r["period"] + pd.Timedelta(days=release_lag_days)
        e = px[px.period >= entry_target]
        if e.empty:
            continue
        e0 = e.iloc[0]
        x = px[px.period >= e0.period + pd.Timedelta(days=horizon_days)]
        if x.empty:
            continue
        rows.append({
            "period": r["period"],
            "entry_date": e0.period,
            "entry_price": float(e0.price),
            "surprise_z": float(r["surprise_z"]),
            "fwd_ret": float(x.iloc[0].price) / float(e0.price) - 1.0,
        })
    return pd.DataFrame(rows)


def panel_summary(name: str) -> dict[str, Any]:
    try:
        p = build_panel(name)
    except Exception as exc:                               # noqa: BLE001
        return {"commodity": name, "available": False,
                "reason": f"{type(exc).__name__}: {exc}"}
    return {
        "commodity": name,
        "available": True,
        "rows": len(p),
        "from": p.period.min().date().isoformat() if len(p) else None,
        "to": p.period.max().date().isoformat() if len(p) else None,
    }


def main() -> None:
    for name, spec in declared().items():
        s = panel_summary(name)
        if s["available"]:
            print(f"  {name:<14} {s['rows']:>5} rows  {s['from']} -> {s['to']}"
                  f"   {spec['label']}")
        else:
            print(f"  {name:<14} unavailable — {s['reason'][:60]}")


if __name__ == "__main__":
    main()
