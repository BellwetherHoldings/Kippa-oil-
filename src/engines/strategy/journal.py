"""
Paper / manual trade journal with prop-rule tracking (workstream 5).

Jakob places every order himself; this module only RECORDS what he did and
checks it against the account rules. It never talks to a broker.

Storage (local, gitignored): data/journal/journal.json
    {"accounts": {KEY: {"account": KEY, "phase": "evaluation"|"funded",
                        "start_balance": 100000.0, "start_date": "YYYY-MM-DD",
                        "marks": {"price": .., "at": ..}}},
     "trades": [{"id": 1, "account": KEY, "symbol": "MCL", "side": "long"|"short",
                 "contracts": 2, "entry": 83.1, "entry_time": ISO, "stop": 81.0,
                 "exit": null|84.0, "exit_time": null|ISO, "fees": 3.76,
                 "note": ".."}]}

Trading day: CME session convention in New York time — anything at or after
18:00 ET belongs to the NEXT day's session; Sunday evening counts as Monday
(ETF help page). Times without an offset are read as America/Chicago (the
owner's zone).

Rule checks (facts from config/prop_rules.json + config/prop_requirements.json):
  * trailing floor (EOD, realized balance) and its lock; static floor for DTF
  * daily loss limit headroom (ETF DH: $1,500 from prior day's ending balance,
    open losses count intraday)
  * ETF weekly trade requirement (>= 1 genuine trade per calendar week)
  * ATD count (funded: realized >= min $ AND >= pct of best day)
  * Phidias 30% consistency (funded/CASH)
  * evaluation target progress / funded safety-net progress
  * warnings BEFORE a breach: open risk at stop vs DLL headroom / floor room
"""

from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_REPO_ROOT = Path(__file__).resolve().parents[3]
JOURNAL_DIR = _REPO_ROOT / "data" / "journal"
JOURNAL_PATH = JOURNAL_DIR / "journal.json"
RULES_PATH = _REPO_ROOT / "config" / "prop_rules.json"
REQS_PATH = _REPO_ROOT / "config" / "prop_requirements.json"
NY = ZoneInfo("America/New_York")
LOCAL = ZoneInfo("America/Chicago")
USD_PER_POINT = {"MCL": 100.0, "CL": 1000.0}


class JournalError(ValueError):
    pass


# ---------------------------------------------------------------------------
# storage
# ---------------------------------------------------------------------------

def load(path: Path = JOURNAL_PATH) -> dict[str, Any]:
    if not path.exists():
        return {"accounts": {}, "trades": []}
    return json.loads(path.read_text())


def save(j: dict[str, Any], path: Path = JOURNAL_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(j, indent=2))
    tmp.replace(path)


def _rules() -> dict[str, Any]:
    return json.loads(RULES_PATH.read_text())


def _reqs() -> dict[str, Any]:
    return json.loads(REQS_PATH.read_text()) if REQS_PATH.exists() else {"accounts": {}}


def parse_time(s: str) -> datetime:
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LOCAL)
    return dt


def session_date(ts: datetime) -> date:
    """CME session day: >= 18:00 ET rolls to the next day; Sat/Sun -> Monday."""
    et = ts.astimezone(NY)
    d = et.date() + (timedelta(days=1) if et.hour >= 18 else timedelta(0))
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


# ---------------------------------------------------------------------------
# mutations
# ---------------------------------------------------------------------------

def init_account(j: dict[str, Any], account: str, phase: str = "evaluation",
                 start_balance: float = 100_000.0, start_date: str | None = None) -> dict:
    if account not in _rules()["accounts"]:
        raise JournalError(f"unknown account {account!r}; see config/prop_rules.json")
    if phase not in ("evaluation", "funded"):
        raise JournalError("phase must be evaluation or funded")
    j["accounts"][account] = {"account": account, "phase": phase,
                              "start_balance": float(start_balance),
                              "start_date": start_date or date.today().isoformat(),
                              "marks": None}
    return j["accounts"][account]


def add_trade(j: dict[str, Any], account: str, side: str, contracts: int, entry: float,
              entry_time: str, stop: float | None = None, exit: float | None = None,
              exit_time: str | None = None, fees: float = 0.0, symbol: str = "MCL",
              note: str = "") -> dict:
    if account not in j["accounts"]:
        raise JournalError(f"account {account} not initialised (journal init {account})")
    if side not in ("long", "short"):
        raise JournalError("side must be long or short")
    if int(contracts) <= 0:
        raise JournalError("contracts must be positive")
    if symbol not in USD_PER_POINT:
        raise JournalError(f"symbol must be one of {sorted(USD_PER_POINT)}")
    if (exit is None) != (exit_time is None):
        raise JournalError("give both --exit and --exit-time, or neither")
    et = parse_time(entry_time)
    if exit_time and parse_time(exit_time) < et:
        raise JournalError("exit_time is before entry_time")
    if stop is not None:
        if (side == "long" and stop >= entry) or (side == "short" and stop <= entry):
            raise JournalError("stop is on the wrong side of entry")
    t = {"id": max([x["id"] for x in j["trades"]], default=0) + 1, "account": account,
         "symbol": symbol, "side": side, "contracts": int(contracts), "entry": float(entry),
         "entry_time": et.isoformat(), "stop": stop, "exit": exit,
         "exit_time": parse_time(exit_time).isoformat() if exit_time else None,
         "fees": float(fees), "note": note}
    j["trades"].append(t)
    return t


def close_trade(j: dict[str, Any], trade_id: int, exit: float, exit_time: str,
                fees: float | None = None) -> dict:
    t = next((x for x in j["trades"] if x["id"] == trade_id), None)
    if t is None:
        raise JournalError(f"no trade {trade_id}")
    if t["exit"] is not None:
        raise JournalError(f"trade {trade_id} is already closed")
    if parse_time(exit_time) < parse_time(t["entry_time"]):
        raise JournalError("exit_time is before entry_time")
    t["exit"], t["exit_time"] = float(exit), parse_time(exit_time).isoformat()
    if fees is not None:
        t["fees"] = float(fees)
    return t


def mark(j: dict[str, Any], account: str, price: float, at: str | None = None) -> None:
    j["accounts"][account]["marks"] = {"price": float(price),
                                       "at": (parse_time(at) if at else datetime.now(LOCAL)).isoformat()}


# ---------------------------------------------------------------------------
# P&L and rule status
# ---------------------------------------------------------------------------

def trade_pnl(t: dict[str, Any], price: float | None = None) -> float | None:
    px = t["exit"] if t["exit"] is not None else price
    if px is None:
        return None
    sign = 1 if t["side"] == "long" else -1
    return sign * (px - t["entry"]) * t["contracts"] * USD_PER_POINT[t["symbol"]]


def status(j: dict[str, Any], account: str, today: date | None = None) -> dict[str, Any]:
    today = today or session_date(datetime.now(LOCAL))
    acct = j["accounts"][account]
    rule = _rules()["accounts"][account]
    req = _reqs()["accounts"].get(account, {})
    trades = [t for t in j["trades"] if t["account"] == account]
    closed = [t for t in trades if t["exit"] is not None]
    open_ = [t for t in trades if t["exit"] is None]
    start = acct["start_balance"]
    buf, dll = rule["dd_buffer"], rule.get("dll")

    # realized P&L by session day
    daily: dict[date, float] = {}
    for t in closed:
        d = session_date(parse_time(t["exit_time"]))
        daily[d] = daily.get(d, 0.0) + trade_pnl(t) - t["fees"]
    trade_days = sorted({session_date(parse_time(t["entry_time"])) for t in trades} |
                        {session_date(parse_time(t["exit_time"])) for t in closed})

    # EOD realized balance path -> trailing floor
    bal, max_eod = start, start
    lock = start + 100.0 if rule["dd_type"] != "static" else None
    for d in sorted(daily):
        bal += daily[d]
        if d < today:
            max_eod = max(max_eod, bal)
    if rule["dd_type"] == "static":
        floor = start - buf
    else:
        floor = min(max_eod - buf, lock)
    prior_close_bal = start + sum(v for d, v in daily.items() if d < today)
    today_realized = daily.get(today, 0.0)

    mk = acct.get("marks") or {}
    open_pnl = 0.0
    open_risk = 0.0
    unknown_open = []
    for t in open_:
        p = trade_pnl(t, mk.get("price"))
        if p is None:
            unknown_open.append(t["id"])
        else:
            open_pnl += p
        if t.get("stop") is not None:
            sign = 1 if t["side"] == "long" else -1
            ref = mk.get("price", t["entry"])
            open_risk += max(0.0, sign * (ref - t["stop"])) * t["contracts"] * USD_PER_POINT[t["symbol"]]
        else:
            open_risk = float("inf")
    equity = bal + open_pnl
    out: dict[str, Any] = {
        "account": account, "phase": acct["phase"], "as_of_session": today.isoformat(),
        "start_balance": start, "realized_balance": round(bal, 2),
        "open_pnl": round(open_pnl, 2), "equity": round(equity, 2),
        "open_trades": [t["id"] for t in open_], "open_without_mark": unknown_open,
        "open_risk_to_stops_usd": None if open_risk == float("inf") else round(open_risk, 2),
        "max_eod_realized": round(max_eod, 2), "floor": round(floor, 2),
        "room_to_floor": round(equity - floor, 2),
        "trading_days": len(trade_days), "closed_trades": len(closed),
        "realized_pnl": round(bal - start, 2),
        "flags": [],
    }
    flags = out["flags"]
    sn_val = req.get("safety_net_usd", {}).get("value")
    if dll and acct["phase"] == "funded" and sn_val and (prior_close_bal - start) >= sn_val \
            and account.startswith("ETF_DH"):
        out["dll_note"] = "Safety net reached: DH daily loss limit removed (ETF DH page)"
        dll = None
    if dll:
        used = -(today_realized + open_pnl)
        out["dll"] = dll
        out["dll_headroom_today"] = round(dll - max(0.0, used), 2)
        out["dll_reference_balance"] = round(prior_close_bal, 2)
        if out["dll_headroom_today"] <= 0:
            flags.append("BREACH: daily loss limit reached")
        elif open_risk == float("inf") and open_:
            flags.append("RISK: open position without a recorded stop — DLL exposure unknown")
        elif open_risk >= out["dll_headroom_today"]:
            flags.append(f"RISK: open risk to stops ${open_risk:,.0f} >= DLL headroom "
                         f"${out['dll_headroom_today']:,.0f} — a stop-out would breach the DLL")
        elif out["dll_headroom_today"] < 0.5 * dll:
            flags.append(f"WARN: DLL headroom ${out['dll_headroom_today']:,.0f} is under half the limit")
    if out["room_to_floor"] <= 0:
        flags.append("BREACH: equity at or below the drawdown floor")
    elif open_risk != float("inf") and open_risk >= out["room_to_floor"]:
        flags.append(f"RISK: open risk to stops ${open_risk:,.0f} >= room to floor ${out['room_to_floor']:,.0f}")
    elif out["room_to_floor"] < 0.33 * buf:
        flags.append(f"WARN: room to floor ${out['room_to_floor']:,.0f} is under a third of the buffer")
    if unknown_open:
        flags.append(f"INFO: open trades {unknown_open} have no mark — run `journal mark {account} PRICE`")

    # weekly trade requirement (ETF)
    wk = req.get("weekly_trade_requirement", {})
    if wk.get("value"):
        monday = today - timedelta(days=today.weekday())
        this_week = [d for d in trade_days if monday <= d <= today]
        out["weekly_trade"] = {"done_this_week": bool(this_week), "rule": wk["value"],
                               "status": wk["status"], "source": wk["source"]}
        if not this_week:
            flags.append("ACTIVITY: no trade logged this calendar week — ETF requires one genuine "
                         "trade per week (scratch trades do not count) or an approved trading break")

    # evaluation target / funded safety net
    tgt = req.get("profit_target_usd", {}).get("value")
    if acct["phase"] == "evaluation" and tgt:
        min_days = req.get("min_trading_days_eval", {}).get("value") or 0
        out["target"] = {"target_usd": tgt, "progress_usd": out["realized_pnl"],
                         "pct": round(out["realized_pnl"] / tgt, 3),
                         "min_trading_days": min_days, "trading_days": len(trade_days),
                         "passed": out["realized_pnl"] >= tgt and len(trade_days) >= min_days}
    sn = req.get("safety_net_usd", {}).get("value")
    if acct["phase"] == "funded" and sn:
        out["safety_net"] = {"usd": sn, "progress_usd": out["realized_pnl"],
                             "reached": out["realized_pnl"] >= sn}

    # ATDs (funded)
    atd = req.get("atd_rule_funded", {}).get("value")
    if acct["phase"] == "funded" and atd:
        best = max([v for v in daily.values()], default=0.0)
        days = [d for d, v in daily.items()
                if v >= atd["min_realized_usd"] and best > 0 and v >= atd["min_pct_of_best_day"] * best]
        out["atd"] = {"count": len(days), "required_cycle_1": atd["required_per_cycle"][0],
                      "best_day_usd": round(best, 2),
                      "next_day_needs_usd": round(max(atd["min_realized_usd"],
                                                      atd["min_pct_of_best_day"] * best), 2)}

    # Phidias-style consistency (funded)
    cons = req.get("consistency_cap", {}).get("value")
    if acct["phase"] == "funded" and isinstance(cons, dict):
        total = sum(daily.values())
        best = max(daily.values(), default=0.0)
        pct = (best / total) if total > 0 else None
        out["consistency"] = {"best_day_usd": round(best, 2), "total_usd": round(total, 2),
                              "best_day_pct": None if pct is None else round(pct, 3),
                              "cap": cons["max_best_day_pct_of_total"]}
        if pct is not None and pct > cons["max_best_day_pct_of_total"]:
            need = best / cons["max_best_day_pct_of_total"] - total
            flags.append(f"CONSISTENCY: best day is {pct:.0%} of total profit (cap "
                         f"{cons['max_best_day_pct_of_total']:.0%}); ${need:,.0f} more total profit "
                         f"needed before a payout")
    return out


def export_csv(j: dict[str, Any], path: Path) -> int:
    fields = ["id", "account", "symbol", "side", "contracts", "entry", "entry_time", "stop",
              "exit", "exit_time", "fees", "pnl_usd", "net_usd", "note"]
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for t in j["trades"]:
            p = trade_pnl(t)
            w.writerow({**{k: t.get(k) for k in fields if k in t},
                        "pnl_usd": None if p is None else round(p, 2),
                        "net_usd": None if p is None else round(p - t["fees"], 2)})
    return len(j["trades"])
