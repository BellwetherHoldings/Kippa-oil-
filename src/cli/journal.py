"""
Manual trade journal CLI (local only; never places orders).

    python src/cli/journal.py init ETF_DH_100K --phase evaluation --start-date 2026-11-30
    python src/cli/journal.py add ETF_DH_100K long 2 83.10 "2026-11-30T09:45" --stop 75.10 --fees 3.76
    python src/cli/journal.py close 1 84.20 "2026-12-01T13:05"
    python src/cli/journal.py mark ETF_DH_100K 82.40
    python src/cli/journal.py status [ACCOUNT] [--json]
    python src/cli/journal.py list
    python src/cli/journal.py export trades.csv

Times without an offset are America/Chicago. Exit code 3 if any account has
a BREACH or RISK flag (so a script can stop on it), else 0.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.strategy import journal as jr  # noqa: E402


def _fmt_status(s: dict) -> str:
    L = [f"## {s['account']} ({s['phase']}) — session {s['as_of_session']}",
         f"- Realized balance ${s['realized_balance']:,.2f} (P&L ${s['realized_pnl']:+,.2f}); "
         f"open P&L ${s['open_pnl']:+,.2f}; equity ${s['equity']:,.2f}",
         f"- Drawdown floor ${s['floor']:,.2f}; room ${s['room_to_floor']:,.2f}"]
    if "dll_headroom_today" in s:
        L.append(f"- Daily loss limit ${s['dll']:,.0f}: headroom today ${s['dll_headroom_today']:,.2f} "
                 f"(from prior close ${s['dll_reference_balance']:,.2f})")
    if s.get("open_risk_to_stops_usd") is not None and s["open_trades"]:
        L.append(f"- Open risk to stops ${s['open_risk_to_stops_usd']:,.2f}")
    if "target" in s:
        t = s["target"]
        L.append(f"- Target ${t['target_usd']:,} : {t['pct']:.0%} done; trading days "
                 f"{t['trading_days']}/{t['min_trading_days']}{' — PASSED' if t['passed'] else ''}")
    if "safety_net" in s:
        L.append(f"- Safety net ${s['safety_net']['usd']:,}: progress ${s['safety_net']['progress_usd']:,.2f}")
    if "atd" in s:
        a = s["atd"]
        L.append(f"- ATDs {a['count']}/{a['required_cycle_1']} (next day must make >= ${a['next_day_needs_usd']:,.0f})")
    if "consistency" in s and s["consistency"]["best_day_pct"] is not None:
        c = s["consistency"]
        L.append(f"- Consistency: best day {c['best_day_pct']:.0%} of total (cap {c['cap']:.0%})")
    if "weekly_trade" in s:
        L.append(f"- Weekly trade requirement: {'met' if s['weekly_trade']['done_this_week'] else 'NOT met yet'} this week")
    for f in s["flags"]:
        L.append(f"- ⚠ {f}")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="journal")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init"); p.add_argument("account"); p.add_argument("--phase", default="evaluation")
    p.add_argument("--start-balance", type=float, default=100_000.0); p.add_argument("--start-date")
    p = sub.add_parser("add"); p.add_argument("account"); p.add_argument("side")
    p.add_argument("contracts", type=int); p.add_argument("entry", type=float); p.add_argument("entry_time")
    p.add_argument("--stop", type=float); p.add_argument("--exit", type=float); p.add_argument("--exit-time")
    p.add_argument("--fees", type=float, default=0.0); p.add_argument("--symbol", default="MCL")
    p.add_argument("--note", default="")
    p = sub.add_parser("close"); p.add_argument("id", type=int); p.add_argument("exit", type=float)
    p.add_argument("exit_time"); p.add_argument("--fees", type=float)
    p = sub.add_parser("mark"); p.add_argument("account"); p.add_argument("price", type=float)
    p.add_argument("--at")
    p = sub.add_parser("status"); p.add_argument("account", nargs="?"); p.add_argument("--json", action="store_true")
    sub.add_parser("list")
    p = sub.add_parser("export"); p.add_argument("path")
    ap.add_argument("--journal", default=str(jr.JOURNAL_PATH))
    a = ap.parse_args(argv)
    path = Path(a.journal)
    j = jr.load(path)
    try:
        if a.cmd == "init":
            print(json.dumps(jr.init_account(j, a.account, a.phase, a.start_balance, a.start_date)))
            jr.save(j, path)
        elif a.cmd == "add":
            print(json.dumps(jr.add_trade(j, a.account, a.side, a.contracts, a.entry, a.entry_time,
                                          a.stop, a.exit, a.exit_time, a.fees, a.symbol, a.note)))
            jr.save(j, path)
        elif a.cmd == "close":
            print(json.dumps(jr.close_trade(j, a.id, a.exit, a.exit_time, a.fees)))
            jr.save(j, path)
        elif a.cmd == "mark":
            jr.mark(j, a.account, a.price, a.at)
            jr.save(j, path)
            print(f"marked {a.account} at {a.price}")
        elif a.cmd == "list":
            for t in j["trades"]:
                p = jr.trade_pnl(t)
                pnl = "" if p is None else "net P&L $" + format(p - t["fees"], "+,.2f")
                print(f"#{t['id']} {t['account']} {t['side']} {t['contracts']} {t['symbol']} "
                      f"@ {t['entry']} ({t['entry_time']}) -> {t['exit'] or 'OPEN'} {pnl}")
        elif a.cmd == "export":
            print(f"{jr.export_csv(j, Path(a.path))} trades -> {a.path}")
        elif a.cmd == "status":
            accts = [a.account] if a.account else list(j["accounts"])
            if not accts:
                print("No accounts yet. Start with: journal init ETF_DH_100K --phase evaluation")
                return 0
            sts = [jr.status(j, k) for k in accts]
            print(json.dumps(sts, indent=2) if a.json else "\n\n".join(_fmt_status(s) for s in sts))
            if any(f.startswith(("BREACH", "RISK")) for s in sts for f in s["flags"]):
                return 3
    except jr.JournalError as exc:
        print(f"journal: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
