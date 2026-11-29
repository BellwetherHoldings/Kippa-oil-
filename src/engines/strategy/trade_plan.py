"""
Trade plan generator for MANUAL execution (workstream 4).

Kippa is decision support. This module writes a checklist; Jakob decides and
places every order himself. There is no broker/order code here and there
must never be (ETF ToS (ac)/(x); Phidias bans automated trading).

Inputs (all already produced elsewhere):
  * the readout dict (src/cli/readout.py build()): staleness, direction gate,
    WTI context, prop sizing market stats (ATR14), live WPSR/STEO dates;
  * journal status per account (src/engines/strategy/journal.py) — remaining
    drawdown room and today's DLL headroom; if there is no journal the plan
    assumes a fresh account and SAYS so;
  * config/event_calendar.json + config/prop_requirements.json.

Rules:
  1. NO TRADE when the readout is stale (any component > 10 days) or errored.
  2. NO TRADE when the composite is inside the |gate| (neutral/flat).
  3. Otherwise a direction IDEA with: entry reference, stop = ATR_MULT x ATR14
     from entry (never shrunk to fit size), contracts from
     prop_sizing.stop_aware_contracts using the journal's remaining room,
     invalidation, 5-session time stop (the horizon the edge test used).
  4. 0 contracts for an account = untradeable on that account.
  5. Every plan carries the edge-test verdict (research/2026-11-28_edge_test.md):
     no demonstrated out-of-sample edge.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from src.engines.strategy import event_calendar
from src.engines.strategy.prop_sizing import stop_aware_contracts

_REPO_ROOT = Path(__file__).resolve().parents[3]
RULES_PATH = _REPO_ROOT / "config" / "prop_rules.json"
POLICY_PATH = _REPO_ROOT / "config" / "plan_policy.json"
REQS_PATH = _REPO_ROOT / "config" / "prop_requirements.json"
EDGE_NOTE = "research/2026-11-28_edge_test.md"
EDGE_JSON = _REPO_ROOT / "research" / "2026-11-28_edge_test.json"
# newest first: the first two readable files supply the verdict quoted in every plan
EDGE_SOURCES = (
    (_REPO_ROOT / "research" / "2026-11-29_candidate_sweep.json", "research/2026-11-29_candidate_sweep.md"),
    (_REPO_ROOT / "research" / "2026-11-29_edge_test_rerun.json", EDGE_NOTE),
    (EDGE_JSON, EDGE_NOTE),
)
ATR_MULT = 2.0
HOLD_SESSIONS = 5
COST_RT_USD = 3.88      # assumption, see EDGE_NOTE (2 x $0.94 Phidias MCL + 1 tick/side slippage)
DEFAULT_FRACTION = 0.25
ACCOUNTS = ("ETF_DH_100K", "PHIDIAS_PREMIUM_100K", "ETF_DTF_100K")


def load_policy(path: Path | None = None) -> dict[str, Any]:
    try:
        return json.loads((path or POLICY_PATH).read_text())
    except (OSError, ValueError):
        return {"use_kippa_direction_for_entries": False}


def edge_verdict() -> str:
    parts = []
    for path, note in EDGE_SOURCES:
        try:
            v = json.loads(path.read_text()).get("verdict")
        except (OSError, ValueError):
            continue
        if v:
            parts.append(f"{v} (see {note})")
        if len(parts) == 2:
            break
    if parts:
        return " | ".join(parts)
    return (f"No demonstrated out-of-sample edge for the Kippa direction gate "
            f"(see {EDGE_NOTE}). Treat any idea as discretionary.")


def _gap_n(sizing: dict[str, Any], account: str, fraction: float) -> int | None:
    rows = ((sizing.get("accounts") or {}).get(account) or {}).get("rows") or []
    for r in rows:
        if abs(r["fraction"] - fraction) < 1e-9:
            return r["contracts"]
    return None


def size_accounts(readout: dict[str, Any], journal: dict[str, dict] | None, fraction: float,
                  stop_points: float) -> list[dict[str, Any]]:
    rules = json.loads(RULES_PATH.read_text())["accounts"]
    sizing = readout.get("sizing") or {}
    spec = {"usd_per_unit": sizing.get("usd_per_unit", 100.0)}
    out = []
    for acc in ACCOUNTS:
        rule = rules[acc]
        js = (journal or {}).get(acc)
        buffer = rule["dd_buffer"]
        dll = rule.get("dll")
        basis = "assumed fresh account (no journal)"
        if js:
            buffer = min(buffer, max(0.0, js["room_to_floor"]))
            if "dll_headroom_today" in js:
                dll = max(0.0, js["dll_headroom_today"])
            elif dll is not None:
                dll = None if js.get("dll_note") else dll
            basis = f"journal as of session {js['as_of_session']}"
        gap_n = _gap_n(sizing, acc, fraction)
        row: dict[str, Any] = {"account": acc, "basis": basis, "room_to_floor": buffer,
                               "dll_headroom": dll, "fraction": fraction}
        if gap_n is None:
            row.update(contracts=0, note="no gap-engine size for this fraction — untradeable")
        elif buffer <= 0 or (dll is not None and dll <= 0):
            row.update(contracts=0, note="no drawdown room or DLL headroom left — untradeable")
        else:
            r = stop_aware_contracts({"dd_buffer": buffer, "dll": dll}, spec, gap_n,
                                     stop_points, fraction, COST_RT_USD)
            row.update(r)
            if r["contracts"] == 0:
                row["note"] = "0 contracts: the ATR stop does not fit the risk budget — untradeable (stop NOT shrunk)"
        cap = rule["cap_micros"]
        if row.get("contracts", 0) > cap:
            row["contracts"], row["note"] = cap, f"capped at firm micro limit {cap}"
        out.append(row)
    return out


def build_plan(readout: dict[str, Any], journal: dict[str, dict] | None = None,
               today: date | None = None, fraction: float = DEFAULT_FRACTION,
               cal: dict[str, Any] | None = None,
               policy: dict[str, Any] | None = None) -> dict[str, Any]:
    today = today or date.fromisoformat(readout["generated_local"][:10])
    reqs = json.loads(REQS_PATH.read_text())["accounts"]
    comp = readout.get("composite") or {}
    st = readout.get("staleness") or {}
    wti = (readout.get("wti") or {}).get("cl_front") or {}
    ms = (readout.get("sizing") or {}).get("market_stats") or {}
    atr = ms.get("atr14") or ms.get("atr")
    cal_view = event_calendar.upcoming(readout.get("calendar"), today, 7, cal)

    reasons: list[str] = []
    if readout.get("status") == "error":
        reasons.append(f"readout failed: {readout.get('error')}")
    if st.get("stale") or readout.get("status") == "stale":
        reasons.append("readout is STALE — " + "; ".join(st.get("reasons") or ["see staleness table"]))
    raw = comp.get("raw_gate")
    if raw not in ("long", "short"):
        reasons.append(f"composite {comp.get('composite')} is inside the ±{comp.get('gate_threshold', 0.2)} "
                       f"gate ({comp.get('label', 'neutral')}) — no direction")
    policy = policy if policy is not None else load_policy()
    if raw in ("long", "short") and not policy.get("use_kippa_direction_for_entries", False):
        reasons.append(f"Kippa direction ({raw}) is CONTEXT ONLY by owner policy "
                       "(config/plan_policy.json use_kippa_direction_for_entries=false) — "
                       "no systematic entry; any discretionary trade is Jakob's own call")
    if not atr:
        reasons.append("ATR14 unavailable from prop_sizing — cannot place a stop")
    if not wti.get("close"):
        reasons.append("no CL reference price")

    plan: dict[str, Any] = {
        "date": today.isoformat(), "decision": "NO TRADE" if reasons else "TRADE IDEA (manual, discretionary)",
        "reasons": reasons, "edge_verdict": edge_verdict(),
        "composite": {k: comp.get(k) for k in ("composite", "label", "raw_gate", "gate_threshold", "gate")},
        "readout_status": readout.get("status"), "events": cal_view,
        "execution": "Manual only. Kippa never places, modifies or cancels orders.",
    }
    stop_pts = round(ATR_MULT * atr, 2) if atr else None
    plan["risk_reference"] = {"atr14": atr, "atr_mult": ATR_MULT, "stop_points": stop_pts,
                              "stop_usd_per_mcl": round(stop_pts * 100, 2) if stop_pts else None,
                              "cost_rt_usd_assumed": COST_RT_USD,
                              "cl_close": wti.get("close"), "cl_date": wti.get("date"),
                              "price_source": wti.get("source")}
    if stop_pts:
        plan["sizing"] = size_accounts(readout, journal, fraction, stop_pts)
    if not reasons:
        side = raw
        ref = wti["close"]
        stop = round(ref - stop_pts, 2) if side == "long" else round(ref + stop_pts, 2)
        plan["idea"] = {
            "side": side, "entry": f"at market in regular hours, outside every blackout window; reference "
                                   f"{ref} (CL=F delayed close {wti.get('date')}) — re-anchor the stop to your actual fill",
            "stop_rule": f"fill {'−' if side == 'long' else '+'} {stop_pts} pts (2 × ATR14)",
            "stop_at_reference": stop, "time_stop": f"exit by the close of session {HOLD_SESSIONS} after entry",
            "invalidation": [
                "stop hit (never widened, never shrunk)",
                "readout turns STALE or the gate flips/flattens on the next run",
                f"{HOLD_SESSIONS}-session time stop",
                "a whole-day blackout event (e.g. OPEC+) inside the hold: flatten before it or accept gap risk explicitly",
            ]}
        if all(r.get("contracts", 0) == 0 for r in plan.get("sizing", [])):
            plan["decision"] = "NO TRADE"
            plan["reasons"].append("0 contracts on every account with the ATR stop — untradeable")

    # requirements
    req_lines = []
    for acc in ACCOUNTS:
        r = reqs.get(acc, {})
        js = (journal or {}).get(acc)
        wk = r.get("weekly_trade_requirement", {})
        if wk.get("value"):
            done = js and js.get("weekly_trade", {}).get("done_this_week")
            msg = f"{acc}: weekly trade — {wk['value']} [{wk['status']}]"
            if js is not None:
                msg += " — met this week" if done else " — NOT met this week"
            if plan["decision"] == "NO TRADE" and not done:
                msg += (" → if no qualifying setup appears this week, file ETF's self-serve trading-break form "
                        "(once per quarter). Do NOT place a scratch trade: ETF says those do not count.")
            req_lines.append(msg)
        atd = r.get("atd_rule_funded", {})
        if atd.get("value"):
            v = atd["value"]
            req_lines.append(f"{acc}: funded ATD = day realized ≥ ${v['min_realized_usd']} and ≥ "
                             f"{v['min_pct_of_best_day']:.0%} of best day; {v['required_per_cycle']} per cycle "
                             f"[{atd['status']}]")
        cons = r.get("consistency_cap", {})
        if isinstance(cons.get("value"), dict):
            req_lines.append(f"{acc}: funded consistency — best day ≤ {cons['value']['max_best_day_pct_of_total']:.0%} "
                             f"of total profit [{cons['status']}]")
        if js:
            for f in js.get("flags", []):
                req_lines.append(f"{acc}: {f}")
    plan["requirements"] = req_lines
    plan["checklist"] = checklist(plan)
    return plan


def checklist(plan: dict[str, Any]) -> list[str]:
    c = ["[ ] Readout run today and header read (STALE = context only)"]
    if plan["decision"] == "NO TRADE":
        c.append("[ ] NO TRADE today: " + " | ".join(plan["reasons"]))
        c.append("[ ] Weekly-activity rule: check requirements below; never scratch-trade")
        c.append("[ ] Re-run the brief after the next data refresh (CFTC COT / WPSR)")
        return c
    i = plan["idea"]
    c += [f"[ ] Direction idea: {i['side'].upper()} — remember: {plan['edge_verdict']}",
          "[ ] No blackout window active at entry (see events)",
          f"[ ] Enter manually: {i['entry']}",
          f"[ ] Place the protective stop immediately: {i['stop_rule']} (≈ {i['stop_at_reference']} at reference)",
          "[ ] Contracts ≤ the plan's per-account number; 0 = skip that account",
          "[ ] Log it: python src/cli/journal.py add ACCOUNT SIDE N ENTRY TIME --stop STOP --fees FEES",
          f"[ ] Time stop: {i['time_stop']}",
          "[ ] journal status shows no RISK/BREACH flag after entry"]
    return c


def to_markdown(plan: dict[str, Any]) -> str:
    L = [f"# Kippa trade plan — {plan['date']}", "",
         f"**Decision: {plan['decision']}**", ""]
    for r in plan["reasons"]:
        L.append(f"- {r}")
    L += ["", f"> {plan['edge_verdict']}", f"> {plan['execution']}", ""]
    c = plan["composite"]
    L.append(f"Composite {c['composite']} ({c['label']}), raw gate {c['raw_gate']}, gate shown: {c['gate']}")
    rr = plan["risk_reference"]
    L.append(f"CL {rr['cl_close']} ({rr['cl_date']}; {rr['price_source']}); ATR14 {rr['atr14']}; "
             f"stop {rr['atr_mult']}×ATR = {rr['stop_points']} pts = ${rr['stop_usd_per_mcl']}/MCL; "
             f"costs assumed ${rr['cost_rt_usd_assumed']} RT/MCL")
    if plan.get("idea"):
        i = plan["idea"]
        L += ["", "## Idea", f"- Side: **{i['side']}**", f"- Entry: {i['entry']}",
              f"- Stop: {i['stop_rule']} (≈ {i['stop_at_reference']})", f"- Time stop: {i['time_stop']}",
              "- Invalidation: " + "; ".join(i["invalidation"])]
    if plan.get("sizing"):
        L += ["", "## Size if a trade were taken (stop-aware, never feeds from Kippa's suggested size)", "",
              "| Account | Basis | Room to floor | DLL headroom | Contracts | Risk at stop | Binding | Note |",
              "|---|---|---|---|---|---|---|---|"]
        for r in plan["sizing"]:
            dll = "none" if r["dll_headroom"] is None else f"${r['dll_headroom']:,.0f}"
            L.append(f"| {r['account']} | {r['basis']} | ${r['room_to_floor']:,.0f} | {dll} | "
                     f"{r.get('contracts', 0)} | ${r.get('risk_at_stop_usd', 0):,.0f} | {r.get('binding', '')} | "
                     f"{r.get('note', '')} |")
    ev = plan["events"]
    L += ["", f"## Events, next {ev['window_days']} days (sourced dates only)", "",
          "| Date | Event | Time CT | Blackout (policy) | Source |", "|---|---|---|---|---|"]
    for e in ev["events"]:
        L.append(f"| {e['date']} | {e['kind']}: {e['title']} | {e.get('time_ct', '—')} "
                 f"({e.get('time_status') or 'n/a'}) | {e['blackout']} | {e.get('source')} |")
    for u in ev["unknown"]:
        L.append(f"- Unknown: {u}")
    L.append(f"- {ev['policy_note']}")
    L += ["", "## Prop requirements", ""] + [f"- {r}" for r in plan["requirements"]]
    L += ["", "## Checklist", ""] + [f"- {x}" for x in plan["checklist"]]
    return "\n".join(L) + "\n"
