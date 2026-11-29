"""
News blackout calendar for the manual trade plan (workstream 4).

Sources, merged, sourced dates only:
  * config/event_calendar.json — OPEC+, FOMC, CFTC COT dates read from the
    publisher's own page (each entry has source + retrieved date);
  * the readout's live calendar section — next EIA WPSR and STEO, read from
    eia.gov on every run. If the readout could not read a date it is
    reported as unknown, never guessed.

Blackout windows are a Kippa POLICY in config/event_calendar.json, not a
prop-firm rule (ETF and Phidias allow news trading). Times marked
unverified are carried through as unverified.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_REPO_ROOT = Path(__file__).resolve().parents[3]
CALENDAR_PATH = _REPO_ROOT / "config" / "event_calendar.json"
NY = ZoneInfo("America/New_York")
CT = ZoneInfo("America/Chicago")


def load(path: Path = CALENDAR_PATH) -> dict[str, Any]:
    return json.loads(path.read_text())


def _window(kind: str, d: date, time_et: str | None, policy: dict[str, Any]) -> dict[str, Any]:
    p = policy.get(kind, {})
    if p.get("whole_day") or not time_et:
        return {"blackout": "whole day" if p.get("whole_day") else "time unknown — treat whole day",
                "start_ct": None, "end_ct": None}
    hh, mm = (int(x) for x in time_et.split(":"))
    t = datetime(d.year, d.month, d.day, hh, mm, tzinfo=NY)
    b, a = p.get("minutes_before", 0), p.get("minutes_after", 0)
    if not b and not a:
        return {"blackout": "none (informational)", "start_ct": None, "end_ct": None,
                "time_ct": t.astimezone(CT).strftime("%H:%M")}
    s, e = (t - timedelta(minutes=b)).astimezone(CT), (t + timedelta(minutes=a)).astimezone(CT)
    return {"blackout": f"{s:%H:%M}–{e:%H:%M} CT", "start_ct": s.isoformat(),
            "end_ct": e.isoformat(), "time_ct": t.astimezone(CT).strftime("%H:%M")}


def upcoming(readout_calendar: dict[str, Any] | None, today: date, days: int = 7,
             cal: dict[str, Any] | None = None) -> dict[str, Any]:
    cal = cal or load()
    policy = cal.get("blackout_policy", {})
    out: list[dict[str, Any]] = []
    unknown: list[str] = []
    horizon = today + timedelta(days=days)

    rc = readout_calendar or {}
    w = rc.get("wpsr") or {}
    if w.get("date"):
        out.append({"kind": "WPSR", "date": w["date"], "title": "EIA Weekly Petroleum Status Report",
                    "time_et": "10:30", "time_status": "EIA schedule page", "source": w.get("source")})
    else:
        unknown.append("WPSR date unknown (readout could not read the EIA schedule page)")
    s = rc.get("steo") or {}
    if s.get("date"):
        out.append({"kind": "STEO", "date": s["date"], "title": "EIA Short-Term Energy Outlook",
                    "time_et": policy.get("STEO", {}).get("time_et"),
                    "time_status": policy.get("STEO", {}).get("time_status", "unverified"),
                    "source": s.get("source")})
    else:
        unknown.append("STEO date unknown (readout could not read the EIA STEO page)")
    for e in cal.get("events", []):
        out.append({**e, "time_et": e.get("time_et") or policy.get(e["kind"], {}).get("time_et"),
                    "time_status": e.get("time_status") or policy.get(e["kind"], {}).get("time_status")
                    or ("not listed by source" if not policy.get(e["kind"], {}).get("time_et") else "unverified (Kippa policy default)")})
    sel = []
    for e in out:
        d = date.fromisoformat(e["date"])
        if today <= d <= horizon:
            sel.append({**e, **_window(e["kind"], d, e.get("time_et"), policy),
                        "days_away": (d - today).days})
    sel.sort(key=lambda e: (e["date"], e.get("time_et") or ""))
    latest = max((date.fromisoformat(e["date"]) for e in cal.get("events", [])), default=None)
    if latest is None or latest < horizon:
        unknown.append("config/event_calendar.json has no sourced events past "
                       f"{latest} — add the next OPEC+/FOMC/COT dates from their own pages")
    unknown += list(cal.get("known_unknowns", []))
    return {"window_days": days, "events": sel, "unknown": unknown,
            "policy_note": "Blackouts are Kippa policy, not a prop rule; news trading is allowed by ETF and Phidias."}
