"""
Prop-account MCL sizing — the DEFAULT sizing path (gap-first).

Ports the formula from Jakob's verified sizing engine
(/workspace/futures/sizing/sizing_engine.py) so Kippa sizes against the
accounts actually traded: ETF Diamond Hands 100K, Phidias Premium 100K and
ETF Direct-to-Funded 100K (rules in config/prop_rules.json). Lucid
(src/engines/strategy/lucid.py) is kept but is not the default.

For each account and fraction f of the drawdown buffer:

    contracts = min( floor(f * buffer / gap$),          # gap budget
                     largest n with n * gap$ < DLL,      # one gap never touches the DLL
                     largest n with n * ATR$ < DLL (or buffer if no DLL),
                     position cap )

The gap is an INPUT (default: 1-year p95 weekend gap of CL=F), never solved
for, and the stop is never shrunk to make a size fit. A result of 0 means
untradeable at that fraction.

QUARANTINE: this engine never reads the composite's suggested_size or any
conviction number. Kippa may only contribute a direction gate, and only when
fresh (see src/readout.py).

Market inputs: Yahoo chart API CL=F, 1y daily OHLC — third-party, delayed,
continuous front month (roll-contaminated). Indicative, not exchange-primary.

Usage:
    python src/cli/oil.py prop size [ACCOUNT]
    python src/cli/oil.py prop rules
Publishes:
    data/prop_sizing.json
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.base import Engine

RULES_PATH = _REPO_ROOT / "config" / "prop_rules.json"
CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/CL=F"


def load_rules() -> dict[str, Any]:
    return json.loads(RULES_PATH.read_text())


# ---------------------------------------------------------------------------
# Pure sizing math (identical to /workspace/futures/sizing/sizing_engine.size)
# ---------------------------------------------------------------------------

def size(account: dict[str, Any], spec: dict[str, Any], atr: float, gap: float,
         fractions=(0.25, 0.33, 0.50), buffer: float | None = None,
         atr_guard: bool = True) -> dict[str, Any]:
    buf = account["dd_buffer"] if buffer is None else buffer
    atr_usd = atr * spec["usd_per_unit"]
    gap_usd = gap * spec["usd_per_unit"]
    cap = account["cap_micros"] if spec["kind"] == "micro" else account["cap_minis"]
    dll = account["dll"]
    dll_max = math.ceil(dll / gap_usd) - 1 if (dll and gap_usd > 0) else None
    lim = dll if dll else buf
    atr_max = (math.ceil(lim / atr_usd) - 1) if (atr_guard and atr_usd > 0) else None
    rows = []
    for f in fractions:
        by_frac = math.floor(f * buf / gap_usd) if gap_usd > 0 else cap
        n = min(x for x in (by_frac, dll_max, atr_max, cap) if x is not None)
        binding = [k for k, v in (("fraction", by_frac), ("gap<DLL", dll_max),
                                  ("ATR<DLL" if dll else "ATR<buffer", atr_max),
                                  ("position cap", cap)) if v == n]
        n = max(n, 0)
        rows.append({
            "fraction": f, "budget_usd": round(f * buf, 2),
            "by_fraction": by_frac, "dll_max": dll_max, "atr_max": atr_max,
            "cap": cap, "contracts": n, "binding": "/".join(binding),
            "gap_cost_at_n": round(n * gap_usd, 2),
            "atr_cost_at_n": round(n * atr_usd, 2),
            "verdict": "UNTRADEABLE" if n == 0 else f"{n} contract(s)",
        })
    return {
        "buffer": buf, "dll": dll, "atr": atr, "gap": gap,
        "atr_usd_1": round(atr_usd, 2), "gap_usd_1": round(gap_usd, 2),
        "gap_breaches_dll_1": dll is not None and gap_usd >= dll,
        "rows": rows,
    }


def stop_aware_contracts(account: dict[str, Any], spec: dict[str, Any],
                         gap_engine_n: int, stop_points: float, fraction: float,
                         cost_rt: float = 0.0, dll_cushion: float = 0.9) -> dict[str, Any]:
    """Cap the gap-engine count so a STOP-OUT stays inside the risk budget.

    The gap engine sizes for an adverse weekend gap; it does not know where
    the stop is. The 2026-11-28 edge test found that with a 2xATR stop the
    gap-engine count put a single stop-out at or beyond the $1,500 DH daily
    loss limit in most weeks. This adds two caps (the stop is never moved):

        n * (stop$ + cost) <= fraction * buffer          (risk per trade)
        n * (stop$ + cost) <= dll_cushion * DLL          (stop never touches DLL)
    """
    stop_usd = stop_points * spec["usd_per_unit"] + cost_rt
    if stop_usd <= 0:
        raise ValueError("stop distance must be positive")
    by_risk = math.floor(fraction * account["dd_buffer"] / stop_usd)
    by_dll = (math.floor(dll_cushion * account["dll"] / stop_usd)
              if account.get("dll") else None)
    caps = {"gap_engine": gap_engine_n, "risk_budget": by_risk, "stop<DLL": by_dll}
    n = max(0, min(v for v in caps.values() if v is not None))
    return {"contracts": n, "stop_usd_per_contract": round(stop_usd, 2),
            "risk_at_stop_usd": round(n * stop_usd, 2), "caps": caps,
            "binding": "/".join(k for k, v in caps.items() if v == n)}


# ---------------------------------------------------------------------------
# Market inputs: ATR(14, Wilder) and weekend-gap stats from CL=F daily OHLC
# ---------------------------------------------------------------------------

def fetch_daily_ohlc(range_: str = "1y") -> tuple[list[tuple], dict[str, Any]]:
    """CL=F daily bars dated in exchange time. Excludes today's bar (it may be
    an in-progress session). Returns (rows, meta); rows = (day, o, h, l, c)."""
    import requests

    from src.data.user_agents import headers_for
    resp = requests.get(CHART_URL,
                        params={"range": range_, "interval": "1d"},
                        headers=headers_for(CHART_URL), timeout=30)
    resp.raise_for_status()
    res = resp.json()["chart"]["result"][0]
    meta = res["meta"]
    q = res["indicators"]["quote"][0]
    # TIMEZONE FIX (2026-11-28 audit): the old code added the CURRENT
    # gmtoffset to every bar, so in winter every summer (EDT) bar landed on
    # the previous calendar day. Convert each bar in the exchange zone.
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(meta.get("exchangeTimezoneName") or "America/New_York")
    today_exch = datetime.now(tz).date()
    rows = []
    for t, o, h, l, c in zip(res["timestamp"], q["open"], q["high"],
                             q["low"], q["close"]):
        if None in (o, h, l, c):
            continue
        day = datetime.fromtimestamp(t, tz).date()
        if day >= today_exch:
            continue
        rows.append((day, o, h, l, c))
    return rows, meta


def market_stats(rows: list[tuple]) -> dict[str, Any]:
    """ATR(14, Wilder) and |first-session open - prior close| across
    calendar gaps >= 3 days (weekends/holidays)."""
    if len(rows) < 30:
        raise ValueError(f"only {len(rows)} daily bars — need >= 30")
    tr = [max(rows[i][2] - rows[i][3], abs(rows[i][2] - rows[i - 1][4]),
              abs(rows[i][3] - rows[i - 1][4])) for i in range(1, len(rows))]
    atr = sum(tr[:14]) / 14
    for x in tr[14:]:
        atr = (atr * 13 + x) / 14
    # Defect 4 (2026-11-28 audit): on the continuous CL=F series the first
    # session after a CL last-trade date jumps to the next contract, so the
    # "gap" there is partly the calendar spread, not market risk. Exclude
    # those sessions; report how many were dropped.
    from src.data.cme_calendar import roll_sessions
    rolls = roll_sessions(r[0] for r in rows)
    gaps = [i for i in range(1, len(rows)) if (rows[i][0] - rows[i - 1][0]).days >= 3]
    kept = [i for i in gaps if rows[i][0] not in rolls]
    if len(kept) < 10:          # not enough clean weekends: keep all, say so
        kept = gaps
    wk = sorted(abs(rows[i][1] - rows[i - 1][4]) for i in kept)
    return {
        "first_date": str(rows[0][0]), "last_date": str(rows[-1][0]),
        "last_close": round(rows[-1][4], 4), "n_bars": len(rows),
        "atr14": round(atr, 4), "wk_n": len(wk),
        "wk_median": round(statistics.median(wk), 4),
        "wk_p95": round(wk[int(0.95 * (len(wk) - 1))], 4),
        "wk_max": round(wk[-1], 4),
        "wk_excluded_roll_sessions": len(gaps) - len(kept),
        "wk_basis": "weekend/holiday gaps on CL=F continuous, roll sessions excluded "
                    "(src/data/cme_calendar.py)",
    }


class PropSizingEngine(Engine):
    name = "prop_sizing"
    version = "1.0"
    output_name = "prop_sizing"

    def __init__(self, symbol: str = "MCL", accounts: list[str] | None = None,
                 gap_basis: str = "wk_p95",
                 stats: dict[str, Any] | None = None) -> None:
        self.symbol = symbol
        self.accounts = accounts
        self.gap_basis = gap_basis
        self._stats = stats

    def validate_input(self, inputs: dict[str, Any]) -> None:
        rules = load_rules()
        if self.symbol not in rules["instruments"]:
            raise ValueError(f"unknown instrument {self.symbol}")
        for a in self.accounts or rules["default_accounts"]:
            if a not in rules["accounts"]:
                raise ValueError(f"unknown account {a}")

    def execute(self, inputs: dict[str, Any], warnings: list[str]):
        rules = load_rules()
        spec = rules["instruments"][self.symbol]
        stats = self._stats
        source = "supplied"
        if stats is None:
            rows, _ = fetch_daily_ohlc()
            stats = market_stats(rows)
            source = "Yahoo chart API CL=F 1y daily (delayed, continuous front month)"
        gap = stats[self.gap_basis]
        fractions = tuple(rules["default_fractions"])
        out = {}
        for a in self.accounts or rules["default_accounts"]:
            acct = rules["accounts"][a]
            r = size(acct, spec, stats["atr14"], gap, fractions)
            worst = stats["wk_max"] * spec["usd_per_unit"]
            lim = acct["dll"] or acct["dd_buffer"]
            r["tail_warning"] = (
                f"1y worst weekend gap on 1 contract = ${worst:,.0f} >= "
                f"{'DLL' if acct['dll'] else 'buffer'}" if worst >= lim else None)
            r["account_name"] = acct["name"]
            r["rules_verified"] = acct["verified"]
            r["sources"] = acct["sources"]
            out[a] = r
        days_old = (date.today() - date.fromisoformat(rules["last_verified"])).days
        if days_old > 30:
            warnings.append(f"prop rules last verified {days_old} days ago — re-verify")
        data = {
            "symbol": self.symbol,
            "usd_per_unit": spec["usd_per_unit"],
            "gap_basis": self.gap_basis,
            "gap_used": gap,
            "market_stats": stats,
            "market_source": source,
            "accounts": out,
            "quarantine": "Sizing uses no Kippa signal, conviction or composite-derived size.",
        }
        evidence = [f"config/prop_rules.json (verified {rules['last_verified']})",
                    f"market stats: {source}, bars {stats['first_date']}..{stats['last_date']}"]
        return data, evidence


def _fmt(d: dict[str, Any]) -> str:
    ms = d["market_stats"]
    L = [f"{d['symbol']} sizing (${d['usd_per_unit']:,.0f}/pt) · ATR14 {ms['atr14']} · "
         f"gap ({d['gap_basis']}) {d['gap_used']} · bars to {ms['last_date']}"]
    for a, r in d["accounts"].items():
        dll = f"${r['dll']:,.0f}" if r["dll"] else "none"
        L.append(f"  {a}: buffer ${r['buffer']:,.0f}, DLL {dll}")
        for x in r["rows"]:
            L.append(f"    {int(round(x['fraction']*100))}% -> {x['contracts']}"
                     f"  (binding: {x['binding']}; gap ${x['gap_cost_at_n']:,.0f},"
                     f" 1xATR ${x['atr_cost_at_n']:,.0f})")
        if r["tail_warning"]:
            L.append(f"    ⚠ {r['tail_warning']}")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> None:
    argv = argv or []
    accounts = [argv[0]] if argv else None
    res = PropSizingEngine(accounts=accounts).run()
    if not res.ok:
        raise SystemExit(f"Engine failed: {res.error}")
    print(_fmt(res.data))
    for w in res.warnings:
        print(f"  ⚠ {w}")


if __name__ == "__main__":
    main(sys.argv[1:])
