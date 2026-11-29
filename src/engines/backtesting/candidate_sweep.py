"""
Candidate strategy sweep on MCL (overnight 2026-11-29).

Runs every candidate through the SAME honest framework as edge_test.py:
roll-adjusted CL=F daily bars, weekly entry at the close of the first session
>= EIA week-end + 6 days (Thursday; after WPSR publication even in holiday
weeks), 5-session hold, 2 x ATR14 stop with gap-through fills, $3.88 round
turn base / $5.88 stress (see edge_test.COST_SOURCES), 1 MCL = $100/pt.

Walk-forward: each family has a small parameter grid fixed IN ADVANCE. For
every test year Y >= 2013 the parameter is chosen on trades entered before
Y only (highest mean $/trade with >= 30 trades; else the middle value), then
traded in Y. Only those out-of-sample trades are reported as OOS.

Multiple testing: k = number of families tested; each family's OOS t-stat is
converted to a two-sided normal p-value and compared with Bonferroni 0.05/k.
The in-sample configuration count is also reported. Nothing is called an edge
unless the OOS mean is positive under STRESS costs AND p < 0.05/k.

Inputs and their timing (no lookahead):
  * inventory surprise z (EIA WCESTUS1 vs prior-5y same week) — published
    Wed 10:30 ET (Thu in holiday weeks); entry is Thursday close.
  * post-EIA reaction: close(entry) - close(entry - 2 sessions), in ATR14
    units (covers the release session in normal and holiday weeks).
  * CFTC COT legacy noncommercial net % of OI (NYMEX WTI 067651, CFTC Socrata
    6dca-aqww), z-scored over the prior 156 reports only. A report dated
    Tuesday T is used only when T + 7 days <= entry date (released Fri T+3
    15:30 ET; holiday delays of 1-2 days still precede the entry).
  * Curve: EIA RCLC1/RCLC2 (NYMEX contract 1 and 2 daily settlements, EIA
    public history files) — the series ENDS 2024-04-05, so this family is
    tested 2013 to 2024-04 only. Uses the prior session's settle.
  * Trend: sign of the N-session change of the adjusted close.

Not testable with the data on hand (stated, not guessed): intraday /
session-of-day effects (Yahoo keeps only ~60 days of 30-minute bars).

Usage:
    python src/engines/backtesting/candidate_sweep.py [--fetch] [--out research/...json]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.backtesting import edge_test as et  # noqa: E402

DATA = et.DATA
COT_CSV = DATA / "cot_wti_history.csv"
CURVE_CSV = DATA / "eia_cl_c1_c2.csv"
FIRST_TEST_YEAR = 2013
COT_Z_WINDOW = 156
COT_LAG_DAYS = 7
MIN_TRAIN_TRADES = 30
PROP_FRACTION = 0.25     # owner default (assumed) — research/2026-11-29_overnight_plan.md


def _sign(x: float) -> int:
    return 1 if x > 0 else -1 if x < 0 else 0


# ---------------------------------------------------------------------------
# features (all point-in-time at the entry close)
# ---------------------------------------------------------------------------

def cot_features(cot: pd.DataFrame) -> pd.DataFrame:
    c = cot.copy()
    c["date"] = pd.to_datetime(c["date"])
    for col in ("noncomm_positions_long_all", "noncomm_positions_short_all", "open_interest_all"):
        c[col] = pd.to_numeric(c[col], errors="coerce")
    c = c.dropna().drop_duplicates("date").sort_values("date").reset_index(drop=True)
    c["net_pct"] = (c["noncomm_positions_long_all"] - c["noncomm_positions_short_all"]) / c["open_interest_all"]
    prior = c["net_pct"].shift(1).rolling(COT_Z_WINDOW, min_periods=52)
    c["cot_z"] = (c["net_pct"] - prior.mean()) / prior.std()
    c["available"] = c["date"] + pd.Timedelta(days=COT_LAG_DAYS)
    return c[["date", "available", "net_pct", "cot_z"]]


def add_features(px: pd.DataFrame, panel: pd.DataFrame, cot: pd.DataFrame | None,
                 curve: pd.DataFrame | None) -> pd.DataFrame:
    p = panel.copy()
    close = px["close"]
    p["react"] = [(close.iat[i] - close.iat[i - 2]) / a if a == a and a > 0 else float("nan")
                  for i, a in zip(p["entry_idx"], p["atr"])]
    for n in (10, 20, 50, 100):
        p[f"tr{n}"] = [(_sign(close.iat[i] - close.iat[i - n]) if i - n >= 0 else 0)
                       for i in p["entry_idx"]]
    if cot is not None:
        cf = cot_features(cot).dropna(subset=["cot_z"])
        idx = cf["available"].searchsorted(p["entry_date"], side="right") - 1
        p["cot_z"] = [float(cf["cot_z"].iat[k]) if k >= 0 else float("nan") for k in idx]
        p["cot_report"] = [str(cf["date"].iat[k].date()) if k >= 0 else None for k in idx]
    else:
        p["cot_z"] = float("nan")
    if curve is not None:
        cv = curve.copy()
        cv["period"] = pd.to_datetime(cv["period"])
        cv = cv.sort_values("period").reset_index(drop=True)
        cv["slope_pct"] = 100 * (cv["value_c1"] - cv["value_c2"]) / cv["value_c1"]
        idx = cv["period"].searchsorted(p["entry_date"], side="left") - 1   # prior session
        last = cv["period"].iat[-1]
        p["slope_pct"] = [float(cv["slope_pct"].iat[k]) if k >= 0 and d <= last + pd.Timedelta(days=3)
                          else float("nan") for k, d in zip(idx, p["entry_date"])]
    else:
        p["slope_pct"] = float("nan")
    return p


# ---------------------------------------------------------------------------
# candidate families: name -> (grid, rule(row, param) -> direction, note)
# ---------------------------------------------------------------------------

def _thr(v: float, g: float, sgn: int) -> int:
    if v != v:
        return 0
    return sgn * _sign(v) if abs(v) >= g else 0


FAMILIES: dict[str, dict[str, Any]] = {
    "inventory_follow": {"grid": (0.5, 1.0, 1.5),
                         "rule": lambda r, g: _thr(r["surprise_z"], g, -1),
                         "desc": "short a build / long a draw when |surprise z| >= g"},
    "inventory_fade": {"grid": (0.5, 1.0, 1.5),
                       "rule": lambda r, g: _thr(r["surprise_z"], g, +1),
                       "desc": "the opposite of inventory_follow"},
    "post_eia_reversion": {"grid": (0.5, 1.0, 1.5),
                           "rule": lambda r, g: _thr(r["react"], g, -1),
                           "desc": "fade the 2-session move through the WPSR when |move| >= g ATR"},
    "post_eia_continuation": {"grid": (0.5, 1.0, 1.5),
                              "rule": lambda r, g: _thr(r["react"], g, +1),
                              "desc": "follow the 2-session move through the WPSR"},
    "cot_contrarian": {"grid": (1.0, 1.5, 2.0),
                       "rule": lambda r, g: _thr(r["cot_z"], g, -1),
                       "desc": "fade extreme noncommercial net length (z over prior 156 reports)"},
    "cot_follow": {"grid": (1.0, 1.5, 2.0),
                   "rule": lambda r, g: _thr(r["cot_z"], g, +1),
                   "desc": "follow extreme noncommercial positioning"},
    "curve_carry": {"grid": (0.0, 0.5, 1.0),
                    "rule": lambda r, g: (_sign(r["slope_pct"]) if r["slope_pct"] == r["slope_pct"]
                                          and abs(r["slope_pct"]) > g else 0),
                    "desc": "long backwardation / short contango when |C1-C2|/C1 > g %",
                    "end": "2024-04-05"},
    "trend_tsmom": {"grid": (10, 20, 50, 100),
                    "rule": lambda r, n: int(r[f"tr{n}"]),
                    "desc": "sign of the N-session change (N chosen walk-forward)"},
    "trend_x_inventory": {"grid": (0.5, 1.0, 1.5),
                          "rule": lambda r, g: (lambda d: d if d == r["trend20"] else 0)(
                              _thr(r["surprise_z"], g, -1)),
                          "desc": "inventory_follow only when it agrees with the 20-session trend"},
}
BASELINES = {
    "always_long": lambda r: 1,
    "always_short": lambda r: -1,
    "kippa_reduced": lambda r: (1 if r["score"] >= et.GATE else -1 if r["score"] <= -et.GATE else 0),
}


def dirs_for(panel: pd.DataFrame, rule: Callable, param: Any = None) -> list[int]:
    if param is None:
        return [int(rule(r)) for _, r in panel.iterrows()]
    return [int(rule(r, param)) for _, r in panel.iterrows()]


def wf_dirs(px, panel, fam: dict[str, Any], cost: float) -> tuple[list[int], dict[int, Any]]:
    """Directions over the whole panel, 0 before FIRST_TEST_YEAR, with the
    parameter for year Y chosen on trades entered before Y only."""
    years = panel["entry_date"].dt.year
    grid = fam["grid"]
    all_dirs = {g: dirs_for(panel, fam["rule"], g) for g in grid}
    out = [0] * len(panel)
    choice: dict[int, Any] = {}
    for y in sorted(set(years)):
        if y < FIRST_TEST_YEAR:
            continue
        tr_mask = (years < y).tolist()
        best, best_e = grid[len(grid) // 2], None
        for g in grid:
            d = [x if m else 0 for x, m in zip(all_dirs[g], tr_mask)]
            tr = et.run_trades(px, panel, d, cost)
            if len(tr) < MIN_TRAIN_TRADES:
                continue
            e = sum(t["usd"] for t in tr) / len(tr)
            if best_e is None or e > best_e:
                best, best_e = g, e
        choice[int(y)] = best
        for k, yy in enumerate(years):
            if yy == y:
                out[k] = all_dirs[best][k]
    return out, choice


def p_two_sided(t: float | None) -> float | None:
    if t is None:
        return None
    return math.erfc(abs(t) / math.sqrt(2))


def _oos_metrics(px, panel, dirs, end: str | None) -> dict[str, Any]:
    base = et.run_trades(px, panel, dirs, et.round_turn_cost(1))
    stress = et.run_trades(px, panel, dirs, et.round_turn_cost(2))
    if end:
        base = [t for t in base if t["entry_date"] <= end]
        stress = [t for t in stress if t["entry_date"] <= end]
    mb, ms = et.metrics(base), et.metrics(stress)
    return {"base": mb, "stress": ms,
            "window": f"{FIRST_TEST_YEAR}-01 .. {(base[-1]['entry_date'] if base else '—')}"}


def run(fetch: bool = False) -> dict[str, Any]:
    cl = et.fetch_cl_daily() if (fetch or not et.CL_CSV.exists()) else \
        pd.read_csv(et.CL_CSV, parse_dates=["date"])
    spot = pd.read_csv(DATA / "wti_prices.csv", parse_dates=["date"])
    surprise = pd.read_csv(DATA / "inventory_surprise.csv", parse_dates=["period"])
    px = et.adjust(cl, spot)
    panel = et.weekly_panel(px, surprise)
    cot = pd.read_csv(COT_CSV) if COT_CSV.exists() else None
    curve = pd.read_csv(CURVE_CSV) if CURVE_CSV.exists() else None
    panel = add_features(px, panel, cot, curve)
    base_cost = et.round_turn_cost(1)
    k = len(FAMILIES)
    alpha = 0.05 / k
    configs = sum(len(f["grid"]) for f in FAMILIES.values()) + len(BASELINES)
    res: dict[str, Any] = {
        "generated": datetime.now(et.NY).isoformat(timespec="seconds"),
        "prices": {"first": str(cl["date"].iat[0].date()), "last": str(cl["date"].iat[-1].date()),
                   "bars": len(cl)},
        "inputs": {
            "cot": {"rows": None if cot is None else len(cot),
                    "last_report": None if cot is None else str(pd.to_datetime(cot["date"]).max().date()),
                    "source": "https://publicreporting.cftc.gov/resource/6dca-aqww.json (legacy futures-only, NYMEX WTI 067651)"},
            "curve": {"rows": None if curve is None else len(curve),
                      "last": None if curve is None else str(pd.to_datetime(curve["period"]).max().date()),
                      "source": "https://www.eia.gov/dnav/pet/hist_xls/RCLC1d.xls and RCLC2d.xls"},
            "inventory": "data/inventory_surprise.csv (EIA WCESTUS1 vs prior-5y same-week mean)",
        },
        "costs": {"round_turn_base": base_cost, "round_turn_stress": et.round_turn_cost(2),
                  **et.COST_SOURCES},
        "multiple_testing": {"families": k, "configurations_in_sample": configs,
                             "bonferroni_alpha": round(alpha, 5),
                             "rule": "edge only if OOS stress-cost mean > 0 AND two-sided p < alpha"},
        "families": {}, "baselines": {},
    }
    for name, fam in FAMILIES.items():
        dirs, choice = wf_dirs(px, panel, fam, base_cost)
        m = _oos_metrics(px, panel, dirs, fam.get("end"))
        p = p_two_sided(m["base"].get("t_stat"))
        prop = et.prop_sim(px, panel, dirs, base_cost, fraction=PROP_FRACTION, stop_aware=True,
                           start_year=FIRST_TEST_YEAR, end_date=fam.get("end"))
        edge = (m["stress"].get("expectancy_usd", -1) > 0 and p is not None and p < alpha)
        res["families"][name] = {"desc": fam["desc"], "grid": list(fam["grid"]),
                                 "param_by_year": choice, **m, "p_two_sided": p and round(p, 4),
                                 "edge": edge, "prop_dh": prop}
        print(f"{name}: n={m['base'].get('n')} e={m['base'].get('expectancy_usd')} "
              f"t={m['base'].get('t_stat')} pass={prop['p_pass']}", file=sys.stderr)
    for name, rule in BASELINES.items():
        dirs = dirs_for(panel, rule)
        dirs = [d if y >= FIRST_TEST_YEAR else 0 for d, y in zip(dirs, panel["entry_date"].dt.year)]
        m = _oos_metrics(px, panel, dirs, None)
        prop = et.prop_sim(px, panel, dirs, base_cost, fraction=PROP_FRACTION, stop_aware=True,
                           start_year=FIRST_TEST_YEAR)
        res["baselines"][name] = {**m, "p_two_sided": (lambda q: q and round(q, 4))(
            p_two_sided(m["base"].get("t_stat"))), "prop_dh": prop}
    winners = [n for n, f in res["families"].items() if f["edge"]]
    res["verdict"] = (f"EDGE CANDIDATES (survive Bonferroni {alpha:.4f} and stress costs): {winners}"
                      if winners else
                      f"NO CANDIDATE SURVIVES: 0 of {k} families have a positive stress-cost OOS "
                      f"mean with p < {alpha:.4f} (Bonferroni over {k} families; "
                      f"{configs} in-sample configurations tried).")
    return res


def table(res: dict[str, Any]) -> str:
    L = ["| Strategy | n (OOS) | Hit | $/trade base | $/trade stress | t | p (2-sided) | OOS window | DH pass | DH DLL fail | DH trailing fail | DH timeout | DH median sessions to pass |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    rows = [(n, f) for n, f in res["families"].items()] + \
           [(f"{n} (baseline)", f) for n, f in res["baselines"].items()]
    for n, f in rows:
        b, s, pr = f["base"], f["stress"], f["prop_dh"]
        L.append(f"| {n} | {b.get('n', 0)} | {b.get('hit_rate', '—')} | {b.get('expectancy_usd', '—')} | "
                 f"{s.get('expectancy_usd', '—')} | {b.get('t_stat', '—')} | {f.get('p_two_sided', '—')} | "
                 f"{f['window']} | {pr['p_pass']} | {pr['p_fail_dll']} | {pr['p_fail_trailing']} | "
                 f"{pr['p_timeout']} | {pr['median_sessions_to_pass'] or '—'} |")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--out", default=str(DATA / "candidate_sweep.json"))
    ap.add_argument("--from-json", help="re-print the table from a saved result")
    a = ap.parse_args(argv)
    if a.from_json:
        r = json.loads(Path(a.from_json).read_text())
        print(table(r) + "\n\n" + r["verdict"])
        return 0
    r = run(fetch=a.fetch)
    Path(a.out).write_text(json.dumps(r, indent=2, default=str))
    print(table(r))
    print("\n" + r["verdict"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
