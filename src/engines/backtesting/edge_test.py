"""
Honest edge test for the Kippa direction gate on MCL (workstream 3).

What it does:
  * Prices: CL=F daily OHLC from Yahoo (2010-), dated in America/New_York
    (per-bar zone conversion; the old fixed-offset method shifted summer bars
    by a day). Contract rolls are removed with an additive back-adjustment:
    on the first session after each CL last-trade date, the roll-contaminated
    close-to-close change is replaced by the EIA Cushing spot (RWTC) change
    for that day. Intraday open/high/low are re-based on the adjusted close.
  * Signal timing, no lookahead: the EIA week ending Friday P is published the
    following Wednesday 10:30 ET (Thursday in holiday weeks). Entry is the
    close of the first session on/after P + 6 days (Thursday) — never before
    publication. Momentum/ATR use only bars up to the entry close.
  * Strategies (1 MCL unless sized): the reduced Kippa composite (inventory
    -tanh(z/3) and 5-day momentum, live weights 0.26/0.08 renormalised, gate
    |0.20|), inventory-only, and two baselines decided in advance: always
    long, and a 20-session trend rule (sign of the 20-session change).
  * Trade: enter at the entry close, exit at the close 5 sessions later
    (next weekly entry) or at a 2.0 x ATR14 stop (gap-through fills at the
    open). A trade spanning a roll pays one extra round turn.
  * Costs per MCL round turn: commission 2 x $0.94 (Phidias rules page,
    Rithmic MCL, verified 2026-11-27; the ETF rate was not found in saved
    pages) + slippage 1 tick ($1) per side (ASSUMPTION, unsourced) = $3.88.
    A stress case uses 2 ticks per side = $5.88.
  * Splits: fixed eras, plus a walk-forward where the gate is the ONLY tuned
    parameter, picked each year on the expanding training window only; the
    out-of-sample years are reported separately.
  * Prop simulation (ETF Diamond Hands 100K rules from config/prop_rules.json):
    from every historical start week, run the strategy with contracts from
    prop_sizing.size() at point-in-time ATR14 / 1y weekend-gap p95, mark
    open P&L intraday, and record pass ($5,000 target, >= 5 trading days),
    hard DLL breach ($1,500 from prior close, intraday), trailing-floor
    breach ($3,500 EOD trailing, locks at $100,100), or timeout (252 sessions).

What it cannot do: geopolitical, chokepoint, supply-stress, CFTC and macro
components cannot be reconstructed point-in-time (no history), so the LIVE
seven-component composite has never been tested. This tests the reduced
composite only.

Usage:
    python src/engines/backtesting/edge_test.py [--fetch] [--out research/...json]
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics as st
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.strategy import prop_sizing  # noqa: E402

DATA = _REPO_ROOT / "data"
CL_CSV = DATA / "cl_daily.csv"
NY = ZoneInfo("America/New_York")
CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/CL=F"

USD_PER_POINT = 100.0                 # MCL
COMMISSION_SIDE = 0.94                # Phidias rules page, Rithmic MCL, 2026-11-27
SLIP_TICKS_SIDE = 1                   # assumption
TICK_USD = 1.0
STOP_ATR = 2.0
HOLD_SESSIONS = 5
ENTRY_LAG_DAYS = 6                    # Friday week-end -> Thursday close
GATE = 0.20
W_INV, W_MOM = 0.26, 0.08             # config/weights.json v3
GATE_GRID = (0.10, 0.20, 0.30, 0.40)
SEED = 20261128

COST_SOURCES = {
    "commission": "https://phidiaspropfirm.com/rules (Commissions per Asset, CME Group "
                  "(Rithmic): MCL $0.94 / side; Tradovate/NinjaTrader micro: $0.90 / side; "
                  "saved 2026-11-27)",
    "slippage": "ASSUMPTION: 1 tick ($1) per side base, 2 ticks stress — not sourced",
}


def round_turn_cost(slip_ticks: int = SLIP_TICKS_SIDE) -> float:
    return round(2 * COMMISSION_SIDE + 2 * slip_ticks * TICK_USD, 2)


# ---------------------------------------------------------------------------
# data
# ---------------------------------------------------------------------------

def parse_chart(payload: dict[str, Any]) -> pd.DataFrame:
    res = payload["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    rows = []
    for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"]):
        if None in (o, h, l, c):
            continue
        rows.append((datetime.fromtimestamp(t, NY).date(), o, h, l, c))
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close"])
    df["date"] = pd.to_datetime(df["date"])
    return df.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)


def fetch_cl_daily(start: str = "2010-01-01") -> pd.DataFrame:
    import requests
    p1 = int(datetime.fromisoformat(start).replace(tzinfo=NY).timestamp())
    p2 = int(datetime.now(NY).timestamp())
    r = requests.get(CHART_URL, params={"period1": p1, "period2": p2, "interval": "1d"},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    r.raise_for_status()
    df = parse_chart(r.json())
    today = datetime.now(NY).date()
    df = df[df["date"].dt.date < today]       # drop a possibly in-progress bar
    df.to_csv(CL_CSV, index=False)
    return df


def _is_bday(d: date) -> bool:
    # weekends plus the fixed-date NYMEX holidays (Jan 1, Jul 4, Dec 25);
    # moving holidays are ignored (rare +-1 day error in the roll date)
    return d.weekday() < 5 and (d.month, d.day) not in ((1, 1), (7, 4), (12, 25))


def _bdays_before(d: date, n: int) -> date:
    while n:
        d -= timedelta(days=1)
        if _is_bday(d):
            n -= 1
    return d


def cl_last_trade(year: int, month: int) -> date:
    """CME CL rule: trading terminates 3 business days before the 25th of the
    month before the delivery month; if the 25th is not a business day, 3
    business days before the last business day preceding the 25th.
    Weekends and fixed-date holidays only (rare +-1 day error)."""
    py, pm = (year, month - 1) if month > 1 else (year - 1, 12)
    d25 = date(py, pm, 25)
    if not _is_bday(d25):
        d25 = _bdays_before(d25, 1)
    return _bdays_before(d25, 3)


def roll_days(dates: pd.Series) -> set[pd.Timestamp]:
    """First session after each CL last-trade date."""
    ds = sorted(pd.to_datetime(dates))
    out: set[pd.Timestamp] = set()
    y0, y1 = ds[0].year, ds[-1].year + 1
    for y in range(y0, y1 + 1):
        for m in range(1, 13):
            lt = pd.Timestamp(cl_last_trade(y, m))
            nxt = next((d for d in ds if d > lt), None)
            if nxt is not None and ds[0] < nxt:
                out.add(nxt)
    return out


def adjust(cl: pd.DataFrame, spot: pd.DataFrame | None) -> pd.DataFrame:
    """Additively back-adjusted OHLC with roll gaps replaced."""
    df = cl.copy().sort_values("date").reset_index(drop=True)
    rolls = roll_days(df["date"])
    sp = None
    if spot is not None:
        sp = spot.set_index("date")["close"]
    d = df["close"].diff().fillna(0.0).tolist()
    replaced = 0
    for i in range(1, len(df)):
        if df.at[i, "date"] in rolls:
            a, b = df.at[i - 1, "date"], df.at[i, "date"]
            if sp is not None and a in sp.index and b in sp.index:
                d[i] = float(sp[b] - sp[a])
            else:
                d[i] = 0.0
            replaced += 1
    adj = df["close"].iloc[0] + pd.Series(d).cumsum()
    out = pd.DataFrame({
        "date": df["date"], "raw_close": df["close"],
        "close": adj, "open": adj - (df["close"] - df["open"]),
        "high": adj + (df["high"] - df["close"]), "low": adj + (df["low"] - df["close"]),
        "roll": df["date"].isin(rolls),
    })
    out.attrs["rolls_replaced"] = replaced
    return out


def atr14(px: pd.DataFrame) -> pd.Series:
    pc = px["close"].shift(1)
    tr = pd.concat([px["high"] - px["low"], (px["high"] - pc).abs(),
                    (px["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()


def weekend_gap_p95(px: pd.DataFrame, window: int = 252) -> pd.Series:
    gaps = []
    for i in range(len(px)):
        if i and (px["date"].iat[i] - px["date"].iat[i - 1]).days >= 3:
            gaps.append(abs(px["open"].iat[i] - px["close"].iat[i - 1]))
        else:
            gaps.append(float("nan"))
    g = pd.Series(gaps)
    out = []
    for i in range(len(px)):
        lo = max(0, i - window + 1)
        vals = sorted(x for x in g.iloc[lo:i + 1] if x == x)
        out.append(vals[int(0.95 * (len(vals) - 1))] if len(vals) >= 20 else float("nan"))
    return pd.Series(out)


# ---------------------------------------------------------------------------
# signals
# ---------------------------------------------------------------------------

def weekly_panel(px: pd.DataFrame, surprise: pd.DataFrame) -> pd.DataFrame:
    px = px.reset_index(drop=True)
    dates = px["date"]
    atr = atr14(px)
    rows = []
    for _, wk in surprise.dropna(subset=["surprise_z"]).iterrows():
        avail = wk["period"] + pd.Timedelta(days=ENTRY_LAG_DAYS)
        i = int(dates.searchsorted(avail))
        if i < 25 or i >= len(px):
            continue
        c = px["close"].iat[i]
        level = px["raw_close"].iat[i]
        ret5 = (c - px["close"].iat[i - 5]) / abs(level) if level else 0.0
        chg20 = c - px["close"].iat[i - 20]
        inv = -math.tanh(float(wk["surprise_z"]) / 3.0)
        mom = max(-1.0, min(1.0, ret5 / 0.10))
        rows.append({"period": wk["period"], "entry_idx": i, "entry_date": dates.iat[i],
                     "surprise_z": float(wk["surprise_z"]), "inv": inv, "mom": mom,
                     "score": (W_INV * inv + W_MOM * mom) / (W_INV + W_MOM),
                     "trend20": 1 if chg20 > 0 else -1 if chg20 < 0 else 0,
                     "atr": float(atr.iat[i])})
    return pd.DataFrame(rows)


def directions(panel: pd.DataFrame, strategy: str, gate: float = GATE) -> list[int]:
    out = []
    for _, r in panel.iterrows():
        if strategy == "kippa_reduced":
            s = r["score"]
        elif strategy == "inventory_only":
            s = r["inv"]
        elif strategy == "always_long":
            out.append(1)
            continue
        elif strategy == "trend_20d":
            out.append(int(r["trend20"]))
            continue
        else:
            raise ValueError(strategy)
        out.append(1 if s >= gate else -1 if s <= -gate else 0)
    return out


# ---------------------------------------------------------------------------
# trades (1 MCL)
# ---------------------------------------------------------------------------

def simulate_trade(px: pd.DataFrame, i: int, direction: int, atr: float,
                   hold: int = HOLD_SESSIONS, stop_atr: float = STOP_ATR) -> dict[str, Any]:
    entry = px["close"].iat[i]
    stop = entry - direction * stop_atr * atr
    last = min(i + hold, len(px) - 1)
    exit_px, exit_i, how = px["close"].iat[last], last, "time"
    for j in range(i + 1, last + 1):
        o, lo, hi = px["open"].iat[j], px["low"].iat[j], px["high"].iat[j]
        if direction > 0:
            if o <= stop:
                exit_px, exit_i, how = o, j, "stop_gap"
                break
            if lo <= stop:
                exit_px, exit_i, how = stop, j, "stop"
                break
        else:
            if o >= stop:
                exit_px, exit_i, how = o, j, "stop_gap"
                break
            if hi >= stop:
                exit_px, exit_i, how = stop, j, "stop"
                break
    rolls = int(px["roll"].iloc[i + 1:exit_i + 1].sum())
    return {"entry_i": i, "exit_i": exit_i, "dir": direction, "points":
            direction * (exit_px - entry), "exit": how, "rolls": rolls}


def run_trades(px: pd.DataFrame, panel: pd.DataFrame, dirs: list[int],
               cost_rt: float, stop_atr: float = STOP_ATR) -> list[dict[str, Any]]:
    trades, busy_until = [], -1
    for (_, r), d in zip(panel.iterrows(), dirs):
        i = int(r["entry_idx"])
        if d == 0 or i < busy_until or not (r["atr"] == r["atr"]) or i + 1 >= len(px):
            continue
        t = simulate_trade(px, i, d, r["atr"], stop_atr=stop_atr)
        t["usd"] = t["points"] * USD_PER_POINT - cost_rt * (1 + t["rolls"])
        t["entry_date"] = str(px["date"].iat[i].date())
        trades.append(t)
        busy_until = t["exit_i"]
    return trades


def metrics(trades: list[dict[str, Any]]) -> dict[str, Any]:
    if not trades:
        return {"n": 0}
    u = [t["usd"] for t in trades]
    eq, peak, mdd = 0.0, 0.0, 0.0
    for x in u:
        eq += x
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    sd = st.pstdev(u) if len(u) > 1 else 0.0
    mean = sum(u) / len(u)
    return {"n": len(u), "hit_rate": round(sum(x > 0 for x in u) / len(u), 3),
            "expectancy_usd": round(mean, 2), "median_usd": round(st.median(u), 2),
            "total_usd": round(sum(u), 0), "max_dd_usd": round(mdd, 0),
            "t_stat": round(mean / (sd / math.sqrt(len(u))), 2) if sd else None,
            "stops": sum(t["exit"] != "time" for t in trades)}


def by_era(trades, eras):
    out = {}
    for name, (a, b) in eras.items():
        out[name] = metrics([t for t in trades if a <= t["entry_date"][:4] <= b])
    return out


def walk_forward(px, panel, cost_rt, first_test_year: int = 2013):
    """Gate is the only tuned parameter; chosen per year on prior data only."""
    years = sorted({d.year for d in panel["entry_date"]})
    oos, choices = [], {}
    for y in years:
        if y < first_test_year:
            continue
        train = panel[panel["entry_date"].dt.year < y]
        test = panel[panel["entry_date"].dt.year == y]
        best, best_e = GATE, -1e18
        for g in GATE_GRID:
            tr = run_trades(px, train, directions(train, "kippa_reduced", g), cost_rt)
            if len(tr) < 30:
                continue
            e = sum(t["usd"] for t in tr) / len(tr)
            if e > best_e:
                best, best_e = g, e
        choices[y] = best
        oos += run_trades(px, test, directions(test, "kippa_reduced", best), cost_rt)
    return {"gate_by_year": choices, "oos": metrics(oos)}


# ---------------------------------------------------------------------------
# prop simulation (ETF Diamond Hands 100K)
# ---------------------------------------------------------------------------

def prop_sim(px: pd.DataFrame, panel: pd.DataFrame, dirs: list[int], cost_rt: float,
             fraction: float = 0.33, account_key: str = "ETF_DH_100K",
             stop_aware: bool = True,
             horizon: int = 252, target: float = 5000.0, min_days: int = 5,
             start_stride: int = 1) -> dict[str, Any]:
    rules = prop_sizing.load_rules()
    acct = rules["accounts"][account_key]
    spec = rules["instruments"]["MCL"]
    buf, dll = acct["dd_buffer"], acct["dll"]
    gap95 = weekend_gap_p95(px)
    sigs = [(int(r["entry_idx"]), d, r["atr"]) for (_, r), d in zip(panel.iterrows(), dirs)]
    outcomes = {"pass": 0, "fail_dll": 0, "fail_trailing": 0, "timeout": 0}
    days_to_pass, zero_size = [], 0
    starts = [k for k in range(len(sigs)) if px["date"].iat[sigs[k][0]].year >= 2011][::start_stride]
    for k0 in starts:
        start_i = sigs[k0][0]
        bal, max_eod = 100_000.0, 100_000.0
        floor = 100_000.0 - buf
        traded_days: set[int] = set()
        res = None
        k = k0
        i = start_i
        end_i = min(start_i + horizon, len(px) - 1)
        while i < end_i and res is None:
            while k < len(sigs) and sigs[k][0] < i:
                k += 1
            if k >= len(sigs) or sigs[k][0] >= end_i:
                break
            ei, d, atr = sigs[k]
            k += 1
            if d == 0 or atr != atr or gap95.iat[ei] != gap95.iat[ei]:
                i = ei + 1
                continue
            n = prop_sizing.size(acct, spec, atr, float(gap95.iat[ei]),
                                 fractions=(fraction,))["rows"][0]["contracts"]
            if stop_aware:
                n = prop_sizing.stop_aware_contracts(
                    acct, spec, n, STOP_ATR * atr, fraction, cost_rt)["contracts"]
            if n == 0:
                zero_size += 1
                i = ei + 1
                continue
            t = simulate_trade(px, ei, d, atr)
            entry = px["close"].iat[ei]
            bal -= n * cost_rt / 2 * (1 + t["rolls"])        # entry side (+roll)
            traded_days.add(ei)
            prev_close_eq = bal
            for j in range(ei + 1, t["exit_i"] + 1):
                traded_days.add(j)
                worst = px["low"].iat[j] if d > 0 else px["high"].iat[j]
                if j == t["exit_i"] and t["exit"] != "time":
                    # the stop (or the gap-through open) is the worst price we
                    # hold through; prices beyond it happen after we are out
                    worst_eq = bal + n * USD_PER_POINT * t["points"]
                else:
                    worst_eq = bal + n * USD_PER_POINT * d * (worst - entry)
                if dll and worst_eq <= prev_close_eq - dll:
                    res = "fail_dll"
                    break
                if worst_eq <= floor:
                    res = "fail_trailing"
                    break
                close_px = (entry + d * t["points"]) if j == t["exit_i"] else px["close"].iat[j]
                eq = bal + n * USD_PER_POINT * d * (close_px - entry)
                if j == t["exit_i"]:
                    bal = eq - n * cost_rt / 2
                    eq = bal
                    max_eod = max(max_eod, bal)          # realized balance only
                    floor = min(max_eod - buf, 100_000.0 + 100.0)
                prev_close_eq = eq
            if res is None and bal - 100_000.0 >= target and len(traded_days) >= min_days:
                res = "pass"
                days_to_pass.append(t["exit_i"] - start_i)
            i = t["exit_i"]
        outcomes[res or "timeout"] += 1
    total = sum(outcomes.values())
    return {"account": account_key, "fraction": fraction, "stop_aware": stop_aware,
            "starts": total,
            "p_pass": round(outcomes["pass"] / total, 3) if total else None,
            "p_fail_dll": round(outcomes["fail_dll"] / total, 3) if total else None,
            "p_fail_trailing": round(outcomes["fail_trailing"] / total, 3) if total else None,
            "p_timeout": round(outcomes["timeout"] / total, 3) if total else None,
            "median_sessions_to_pass": (int(st.median(days_to_pass)) if days_to_pass else None),
            "zero_size_signals_skipped": zero_size}


# ---------------------------------------------------------------------------

ERAS = {"2010-2014": ("2010", "2014"), "2015-2019": ("2015", "2019"),
        "2020-2022": ("2020", "2022"), "2023-2026": ("2023", "2026")}
STRATEGIES = ("kippa_reduced", "inventory_only", "always_long", "trend_20d")


def run(fetch: bool = False) -> dict[str, Any]:
    cl = fetch_cl_daily() if (fetch or not CL_CSV.exists()) else pd.read_csv(CL_CSV, parse_dates=["date"])
    spot = pd.read_csv(DATA / "wti_prices.csv", parse_dates=["date"])
    surprise = pd.read_csv(DATA / "inventory_surprise.csv", parse_dates=["period"])
    px = adjust(cl, spot)
    panel = weekly_panel(px, surprise)
    base, stress = round_turn_cost(1), round_turn_cost(2)
    out: dict[str, Any] = {
        "generated": datetime.now(NY).isoformat(timespec="seconds"),
        "prices": {"first": str(cl["date"].iat[0].date()), "last": str(cl["date"].iat[-1].date()),
                   "bars": len(cl), "rolls_replaced": px.attrs["rolls_replaced"],
                   "source": "Yahoo chart API CL=F daily (delayed, third-party); roll days "
                             "replaced by EIA RWTC spot change"},
        "panel_weeks": len(panel),
        "costs": {"round_turn_base": base, "round_turn_stress": stress, **COST_SOURCES},
        "rules": {"entry": f"close of first session >= EIA week-end + {ENTRY_LAG_DAYS}d",
                  "hold_sessions": HOLD_SESSIONS, "stop_atr": STOP_ATR, "gate": GATE},
        "strategies": {}, "walk_forward": {}, "prop": {},
    }
    for s in STRATEGIES:
        dirs = directions(panel, s)
        tb = run_trades(px, panel, dirs, base)
        ts = run_trades(px, panel, dirs, stress)
        out["strategies"][s] = {"base": metrics(tb), "stress": metrics(ts),
                                "eras_base": by_era(tb, ERAS)}
    out["walk_forward"] = walk_forward(px, panel, base)
    for s in ("kippa_reduced", "always_long", "trend_20d"):
        dirs = directions(panel, s)
        out["prop"][s] = [prop_sim(px, panel, dirs, base, fraction=f, stop_aware=sa)
                          for sa in (True, False) for f in (0.25, 0.33, 0.50)]
    return out


def verdict(r: dict[str, Any]) -> str:
    k = r["strategies"]["kippa_reduced"]["base"]
    L = r["strategies"]["always_long"]["base"]
    T = r["strategies"]["trend_20d"]["base"]
    wf = r["walk_forward"]["oos"]
    parts = []
    if k.get("n", 0) == 0:
        return "NO TRADES"
    sig = k.get("t_stat") is not None and abs(k["t_stat"]) >= 2
    if k["expectancy_usd"] <= 0:
        parts.append("NO EDGE: the reduced Kippa gate loses money per trade after costs")
    elif not sig:
        parts.append(f"NO DEMONSTRATED EDGE: expectancy ${k['expectancy_usd']:+.2f}/MCL/trade "
                     f"but t={k['t_stat']} (< 2) over {k['n']} trades")
    else:
        parts.append(f"POSSIBLE EDGE: ${k['expectancy_usd']:+.2f}/MCL/trade, t={k['t_stat']}")
    parts.append(f"baselines: always-long ${L['expectancy_usd']:+.2f}, trend-20d "
                 f"${T['expectancy_usd']:+.2f}; walk-forward OOS ${wf.get('expectancy_usd', 0):+.2f} "
                 f"over {wf.get('n', 0)} trades")
    return "; ".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--out", default=str(DATA / "edge_test.json"))
    a = ap.parse_args(argv)
    r = run(fetch=a.fetch)
    r["verdict"] = verdict(r)
    Path(a.out).write_text(json.dumps(r, indent=2, default=str))
    print(json.dumps(r, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
