"""
Oil readout — one headless command: refresh what it can, then report.

    python src/cli/readout.py [--no-refresh] [--capture] [--json]
                              [--out-md PATH] [--out-json PATH]
    python src/cli/oil.py readout run

Sections, in this order:
  (a) staleness header + table: every composite component's as_of and age,
      plus the age of the newest data/signal_log.jsonl row. The header reads
      "STALE — CONTEXT ONLY" if ANY of them is more than 10 days old, if a
      component is missing, or if the composite is degraded.
  (b) composite and direction gate (long / flat / short at |0.20|). When
      stale the gate is suppressed to "CONTEXT ONLY".
  (c) WTI price context (CL=F via Yahoo, delayed; EIA RWTC spot).
  (d) MCL sizing for ETF DH / Phidias Premium / ETF DTF at 25/33/50% from
      src/engines/strategy/prop_sizing.py. Sizing never uses the composite
      or the strategy engine's suggested size.
  (e) next EIA WPSR and STEO release dates, read from eia.gov schedule pages.
      If a page cannot be read the date is reported as unknown, never guessed.

Writes data/readout.json and data/readout.md (both gitignored).
Exit codes: 0 = fresh, 2 = stale (context only), 1 = readout failed.
JSON contract (schema_version 2): top-level keys schema_version, status
("fresh" | "stale" | "error"), exit_code, generated_local, timezone, header,
staleness, sourced_evidence, diff (null unless --diff-previous), refresh,
composite, composite_warnings, wti, sizing, calendar. On failure only
schema_version, status, exit_code, error and generated_local are written.
No prompts; no secrets are read into the output.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import io
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

TZ = ZoneInfo("America/Chicago")
STALE_DAYS = 10
GATE = 0.20
DATA = _REPO_ROOT / "data"
WEIGHTS = _REPO_ROOT / "config" / "weights.json"
SIGNAL_LOG = DATA / "signal_log.jsonl"
WPSR_SCHEDULE_URL = "https://www.eia.gov/petroleum/supply/weekly/schedule.php"
STEO_URL = "https://www.eia.gov/outlooks/steo/"
STALE_HEADER = "STALE — CONTEXT ONLY"
FRESH_HEADER = "FRESH — all inputs within 10 days"


def _today() -> date:
    return datetime.now(TZ).date()


def _quiet(fn, *a, **kw):
    """Run fn with its stdout captured (engines print banners)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        return fn(*a, **kw)


# ---------------------------------------------------------------------------
# refresh
# ---------------------------------------------------------------------------

def refresh() -> list[dict[str, Any]]:
    """Refresh every reachable input. Each step reports ok/error; a failed
    step leaves the previous artifact (and its real as_of) in place."""
    steps: list[dict[str, Any]] = []

    def step(name, fn):
        try:
            _quiet(fn)
            steps.append({"step": name, "ok": True})
        except Exception as exc:  # noqa: BLE001 — report, keep going
            msg = f"{type(exc).__name__}: {exc}"
            steps.append({"step": name, "ok": False, "error": msg[:300]})

    def eia():
        from src.data import eia_client
        eia_client.main()

    def live():
        from src.data import live_prices
        live_prices.save_live_prices()

    def engine(path, cls):
        def run():
            mod = __import__(path, fromlist=[cls])
            res = getattr(mod, cls)().run()
            if not res.ok:
                raise RuntimeError(res.error)
        return run

    step("eia_pull (WPSR crude + RWTC spot)", eia)
    step("cl_live_prices (Yahoo CL=F)", live)
    step("inventory_surprise", engine(
        "src.engines.scoring.inventory_surprise", "InventorySurpriseEngine"))
    # composite runs geo, chokepoint, supply chain (EIA), CFTC sentiment,
    # FRED macro and price momentum internally
    step("composite_signal (+geo, supply, CFTC, FRED, momentum)", engine(
        "src.engines.scoring.composite_signal", "CompositeSignalEngine"))
    return steps


# ---------------------------------------------------------------------------
# assembling the readout
# ---------------------------------------------------------------------------

def _artifact(name: str) -> dict[str, Any] | None:
    p = DATA / f"{name}.json"
    if not p.exists():
        return None
    blob = json.loads(p.read_text())
    if blob.get("status") not in (None, "success"):
        return None
    return blob.get("data", blob)


def _warnings(name: str) -> list[str]:
    p = DATA / f"{name}.json"
    if not p.exists():
        return []
    return list(json.loads(p.read_text()).get("warnings") or [])


def _last_log_row() -> dict[str, Any] | None:
    if not SIGNAL_LOG.exists():
        return None
    last = None
    for line in SIGNAL_LOG.read_text().splitlines():
        line = line.strip()
        if line:
            try:
                last = json.loads(line)
            except json.JSONDecodeError:
                continue
    return last


def staleness(comp: dict[str, Any] | None, today: date) -> dict[str, Any]:
    expected = list(json.loads(WEIGHTS.read_text())["weights"])
    by_name = {c["component"]: c for c in (comp or {}).get("components", [])}
    rows = []
    for name in expected:
        c = by_name.get(name)
        if c is None:
            rows.append({"component": name, "as_of": None, "days_old": None,
                         "stale": True, "note": "missing from composite"})
            continue
        age = (today - date.fromisoformat(c["as_of"])).days
        rows.append({"component": name, "as_of": c["as_of"], "days_old": age,
                     "stale": age > STALE_DAYS,
                     "confidence": c.get("confidence"),
                     "effective_weight": c.get("effective_weight")})
    last = _last_log_row()
    log_at = last["at"] if last else None
    log_age = None
    if log_at:
        log_age = (today - datetime.fromisoformat(log_at).astimezone(TZ).date()).days
    reasons = [f"{r['component']} {r['days_old']}d old" if r["as_of"]
               else f"{r['component']} missing" for r in rows if r["stale"]]
    if log_age is None or log_age > STALE_DAYS:
        reasons.append(f"signal_log newest row {log_age}d old" if log_age is not None
                       else "signal_log empty")
    if comp is None:
        reasons.append("composite not published")
    elif comp.get("degraded_vs_benchmark"):
        reasons.append("composite degraded (benchmark component missing)")
    return {"stale": bool(reasons), "reasons": reasons, "components": rows,
            "signal_log_newest_row_utc": log_at, "signal_log_age_days": log_age}


def sourced_evidence(today: date) -> dict[str, Any]:
    """Newest DATED source per event and chokepoint (registry source_refs).
    Informational: shows which parts of the geo input are actually sourced
    and how old each severity assessment is."""
    from src.intelligence.geopolitical import strait_status as ss
    reg = ss.load_registry()
    ns = ss.newest_sourced(reg)

    def age(d):
        return (today - date.fromisoformat(d)).days if d else None
    events = []
    for ev in reg.get("events", []):
        if ev.get("status") not in ("active", "monitoring"):
            continue
        src = ns["events"].get(ev["id"])
        assessed, basis = ev.get("severity_last_assessed"), "legacy hand-set"
        if reg.get("scoring") == "rubric_v1":
            # Defect 8: in rubric mode the severity date is the rubric's
            # measurement date; the legacy hand-set date is kept separately.
            assessed, basis = None, "unscored (rubric)"
            if ev.get("rubric"):
                from src.intelligence.geopolitical import severity_rubric as sr
                try:
                    rr = sr.score_event(ev["rubric"], today)
                    if rr.get("scored"):
                        assessed, basis = rr["as_of"], "rubric measurement"
                except sr.RubricError:
                    basis = "rubric invalid"
        events.append({"id": ev["id"], "status": ev["status"],
                       "last_sourced": src, "sourced_days_old": age(src),
                       "last_update": ev.get("last_update"),
                       "severity_last_assessed": assessed,
                       "severity_basis": basis,
                       "legacy_severity_assessed": ev.get("severity_last_assessed"),
                       "severity_days_old": age(assessed)})
    chokepoints = []
    for cp in sorted({o.get("chokepoint") for o in reg.get("chokepoint_status", [])}):
        latest = ss.latest_status(cp)
        chokepoints.append({
            "chokepoint": cp,
            "latest_observation": latest["observed_date"] if latest else None,
            "days_old": age(latest["observed_date"]) if latest else None,
            "capacity_percent": latest.get("estimated_shipping_capacity_percent") if latest else None,
            "dated_source": bool(latest and latest.get("source_refs")),
            "newest_sourced_observation": ns["chokepoints"].get(cp)})
    return {"newest_sourced_date": ns["overall"],
            "newest_sourced_days_old": age(ns["overall"]),
            "events": events, "chokepoints": chokepoints}


def rubric_view(today: date) -> dict[str, Any]:
    """Severity rubric results straight from the registry (old vs new)."""
    from src.intelligence.geopolitical import severity_rubric as sr
    from src.intelligence.geopolitical import strait_status as ss
    reg = ss.load_registry()
    if reg.get("scoring") != "rubric_v1":
        return {"mode": "legacy_severity", "events": []}
    rows = []
    for ev in reg.get("events", []):
        if ev.get("status") not in ("active", "monitoring"):
            continue
        row = {"id": ev["id"], "status": ev["status"],
               "legacy_severity": ev.get("severity"),
               "legacy_impact": ev.get("oil_supply_impact"),
               "legacy_assessed": ev.get("severity_last_assessed")}
        rub = ev.get("rubric")
        if rub is None:
            row.update(scored=False, reason=ev.get("rubric_exempt") or "no rubric inputs")
        else:
            try:
                r = sr.score_event(rub, today)
            except sr.RubricError as exc:
                r = {"scored": False, "reason": f"rubric invalid: {exc}", "steps": []}
            row.update({k: r.get(k) for k in (
                "scored", "reason", "severity", "computed_severity", "confidence",
                "score", "as_of", "override", "steps", "penalties",
                "estimate_range_kbd")})
            if ev["status"] == "monitoring" and r.get("score") is not None:
                row["score"] = round(r["score"] * 0.5, 4)
            for k in ("scope_note", "tail_exposure_info", "product_impact_info"):
                if rub.get(k):
                    row[k] = rub[k]
        rows.append(row)
    return {"mode": "rubric_v1", "scale": sr.scale_note(), "events": rows}


DIFF_FIELDS = ("signal", "as_of", "confidence", "effective_weight")


def diff_previous(prev: dict[str, Any] | None, comp: dict[str, Any] | None,
                  cl_close: float | None = None) -> dict[str, Any]:
    """Changes between the previous signal_log row and the current composite.
    Pure function so a weekly job can diff week over week."""
    if prev is None or comp is None:
        return {"available": False,
                "reason": "no previous signal_log row" if prev is None
                else "composite not published"}
    cur = {c["component"]: c for c in comp.get("components", [])}
    old = prev.get("components") or {}
    comps = {}
    for name in sorted(set(cur) | set(old)):
        a, b = old.get(name), cur.get(name)
        if a is None or b is None:
            comps[name] = {"change": "added" if a is None else "removed"}
            continue
        row = {}
        for f in DIFF_FIELDS:
            if a.get(f) != b.get(f):
                row[f] = {"from": a.get(f), "to": b.get(f)}
                if isinstance(a.get(f), (int, float)) and isinstance(b.get(f), (int, float)):
                    row[f]["delta"] = round(b[f] - a[f], 4)
        if row:
            comps[name] = row
    c0, c1 = prev.get("composite"), comp.get("composite_score")
    out = {
        "available": True,
        "previous_row_utc": prev.get("at"),
        "previous_trigger": prev.get("trigger"),
        "composite": {"from": c0, "to": c1,
                      "delta": round(c1 - c0, 4) if None not in (c0, c1) else None},
        "label": {"from": prev.get("label"), "to": comp.get("label")},
        "raw_gate": {"from": _raw_gate(c0), "to": _raw_gate(c1)},
        "components": comps,
    }
    if prev.get("wti") is not None and cl_close is not None:
        out["wti"] = {"from": prev["wti"], "to": cl_close,
                      "delta": round(cl_close - prev["wti"], 2)}
    return out


def _raw_gate(score: float | None) -> str | None:
    if score is None:
        return None
    return "long" if score >= GATE else "short" if score <= -GATE else "flat"


def gate(comp: dict[str, Any] | None, stale: bool) -> dict[str, Any]:
    if comp is None:
        return {"composite": None, "label": None, "gate": "UNAVAILABLE"}
    score = comp["composite_score"]
    raw = "long" if score >= GATE else "short" if score <= -GATE else "flat"
    return {
        "composite": score, "label": comp.get("label"),
        "raw_gate": raw, "gate_threshold": GATE,
        "gate": "CONTEXT ONLY (suppressed: stale inputs)" if stale else raw,
        "note": ("Direction gate only. Kippa never sets contract count; "
                 "see sizing section."),
    }


def wti_context() -> dict[str, Any]:
    import pandas as pd
    out: dict[str, Any] = {}
    live = DATA / "wti_live.csv"
    if live.exists():
        df = pd.read_csv(live, parse_dates=["date"]).dropna()
        last = df.iloc[-1]
        def ret(n):
            return round(float(last["close"] / df.iloc[-1 - n]["close"] - 1), 4) \
                if len(df) > n else None
        out["cl_front"] = {"close": round(float(last["close"]), 2),
                           "date": str(last["date"].date()),
                           "ret_5d": ret(5), "ret_20d": ret(20),
                           "source": "Yahoo chart API CL=F (delayed, continuous front month)"}
    spot = DATA / "wti_prices.csv"
    if spot.exists():
        df = pd.read_csv(spot, parse_dates=["date"]).dropna()
        out["wti_spot_rwtc"] = {"close": round(float(df.iloc[-1]["close"]), 2),
                                "date": str(df.iloc[-1]["date"].date()),
                                "source": "EIA RWTC Cushing spot (public history file)"}
    inv = DATA / "inventory_surprise.csv"
    if inv.exists():
        df = pd.read_csv(inv, parse_dates=["period"]).dropna(subset=["surprise_z"])
        r = df.iloc[-1]
        out["us_crude_stocks"] = {
            "week_ending": str(r["period"].date()),
            "level_kbbl": int(r["value"]),
            "weekly_change_kbbl": int(r["weekly_change"]),
            "seasonal_expected_kbbl": round(float(r["expected_change"]), 1),
            "surprise_z": round(float(r["surprise_z"]), 3),
            "basis": "EIA WCESTUS1 vs prior-5y same-week mean (seasonal, NOT analyst consensus)",
        }
    return out


def sizing() -> dict[str, Any]:
    from src.engines.strategy.prop_sizing import PropSizingEngine
    res = PropSizingEngine().run()
    if not res.ok:
        return {"error": res.error}
    return res.data


def _fetch_text(url: str) -> str:
    import requests
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    r.raise_for_status()
    t = re.sub(r"<[^>]+>", " ", r.text)
    return html.unescape(re.sub(r"\s+", " ", t))


_DATE = r"([A-Z][a-z]+ \d{1,2}, \d{4})"


def next_wpsr(last_week_ending: date | None, today: date,
              schedule_text: str | None) -> dict[str, Any]:
    """Next WPSR from EIA's published rule (Wednesday 10:30 a.m. ET for the
    week ending the prior Friday) plus its holiday exception table."""
    if schedule_text is None or last_week_ending is None:
        return {"date": None, "status": "unknown — schedule page unreadable"}
    if "10:30 a.m. eastern time on Wednesday" not in schedule_text:
        return {"date": None, "status": "unknown — schedule rule text changed"}
    exceptions = {}
    for wk, alt, day, tm in re.findall(
            _DATE + r" " + _DATE + r" (\w+day) (\d{1,2}:\d{2} [ap]\.m\.)", schedule_text):
        exceptions[datetime.strptime(wk, "%B %d, %Y").date()] = (
            datetime.strptime(alt, "%B %d, %Y").date(), tm)
    wk = last_week_ending + timedelta(days=7)
    while True:
        rel, tm = exceptions.get(wk, (wk + timedelta(days=5), "10:30 a.m."))
        if rel >= today:
            return {"date": rel.isoformat(), "time_et": tm,
                    "data_week_ending": wk.isoformat(),
                    "status": "derived from EIA schedule page",
                    "source": WPSR_SCHEDULE_URL}
        wk += timedelta(days=7)


def next_steo(steo_text: str | None) -> dict[str, Any]:
    if steo_text is None:
        return {"date": None, "status": "unknown — STEO page unreadable"}
    m = re.search(r"Next Release Date: " + _DATE, steo_text)
    if not m:
        return {"date": None, "status": "unknown — no 'Next Release Date' on page"}
    d = datetime.strptime(m.group(1), "%B %d, %Y").date()
    return {"date": d.isoformat(), "status": "read from EIA STEO page",
            "source": STEO_URL}


def calendar(ctx: dict[str, Any], today: date) -> dict[str, Any]:
    def safe(url):
        try:
            return _fetch_text(url)
        except Exception:  # noqa: BLE001
            return None
    wk = ctx.get("us_crude_stocks", {}).get("week_ending")
    return {
        "wpsr": next_wpsr(date.fromisoformat(wk) if wk else None, today,
                          safe(WPSR_SCHEDULE_URL)),
        "steo": next_steo(safe(STEO_URL)),
    }


SCHEMA_VERSION = 2
EXIT_FRESH, EXIT_ERROR, EXIT_STALE = 0, 1, 2


def build(do_refresh: bool = True, capture: bool = False,
          diff: bool = False) -> dict[str, Any]:
    today = _today()
    steps = refresh() if do_refresh else [{"step": "refresh", "ok": None,
                                           "note": "skipped (--no-refresh)"}]
    comp = _artifact("composite_signal")
    prev = _last_log_row()            # read BEFORE any capture
    if capture and comp is not None:
        from src.engines.backtesting import signal_log
        signal_log.capture(trigger="readout")
    st = staleness(comp, today)
    ctx = wti_context()
    stale = st["stale"]
    return {
        "schema_version": SCHEMA_VERSION,
        "status": "stale" if stale else "fresh",
        "exit_code": EXIT_STALE if stale else EXIT_FRESH,
        "generated_local": datetime.now(TZ).isoformat(timespec="seconds"),
        "timezone": "America/Chicago",
        "header": STALE_HEADER if st["stale"] else FRESH_HEADER,
        "staleness": st,
        "sourced_evidence": sourced_evidence(today),
        "severity_rubric": rubric_view(today),
        "diff": diff_previous(prev, comp, (ctx.get("cl_front") or {}).get("close"))
                if diff else None,
        "refresh": steps,
        "composite": gate(comp, st["stale"]),
        "composite_warnings": _warnings("composite_signal"),
        "wti": ctx,
        "sizing": sizing(),
        "calendar": calendar(ctx, today),
    }


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

def to_markdown(r: dict[str, Any]) -> str:
    st = r["staleness"]
    L = [f"# {r['header']}", "",
         f"Kippa oil readout · generated {r['generated_local']} (America/Chicago)", ""]
    if st["reasons"]:
        L.append("Stale because: " + "; ".join(st["reasons"]))
        L.append("")
    L += ["## (a) Input freshness", "",
          "| Component | as_of | Days old | Stale (>10d) |", "|---|---|---|---|"]
    for c in st["components"]:
        L.append(f"| {c['component']} | {c['as_of'] or '—'} | "
                 f"{c['days_old'] if c['days_old'] is not None else '—'} | "
                 f"{'YES' if c['stale'] else 'no'}{' (' + c['note'] + ')' if c.get('note') else ''} |")
    L.append(f"| signal_log newest row | {st['signal_log_newest_row_utc'] or '—'} | "
             f"{st['signal_log_age_days'] if st['signal_log_age_days'] is not None else '—'} | "
             f"{'YES' if (st['signal_log_age_days'] is None or st['signal_log_age_days'] > 10) else 'no'} |")
    se = r.get("sourced_evidence")
    if se:
        L += ["", f"Newest dated source in the geo registry: {se['newest_sourced_date'] or 'none'}"
              + (f" ({se['newest_sourced_days_old']}d old)" if se["newest_sourced_date"] else ""),
              "", "| Chokepoint | Latest observation | Days old | Capacity % | Dated source |",
              "|---|---|---|---|---|"]
        for c in se["chokepoints"]:
            L.append(f"| {c['chokepoint']} | {c['latest_observation'] or '—'} | "
                     f"{c['days_old'] if c['days_old'] is not None else '—'} | "
                     f"{c['capacity_percent'] if c['capacity_percent'] is not None else '—'} | "
                     f"{'yes' if c['dated_source'] else 'NO (legacy entry)'} |")
        L += ["", "| Event | Status | Last dated source | Days old | Severity measured | Basis |",
              "|---|---|---|---|---|---|"]
        for e in se["events"]:
            L.append(f"| {e['id']} | {e['status']} | {e['last_sourced'] or 'none'} | "
                     f"{e['sourced_days_old'] if e['sourced_days_old'] is not None else '—'} | "
                     f"{e['severity_last_assessed'] or '—'} | {e.get('severity_basis', '')} |")
    rv = r.get("severity_rubric") or {}
    if rv.get("mode") == "rubric_v1":
        L += ["", "### Geo severity rubric v1 (evidence-based; legacy hand-set severity not used)",
              "", f"Scale: {rv['scale']}", "",
              "| Event | Old sev × impact | New severity | Confidence | Score | Measured |",
              "|---|---|---|---|---|---|"]
        for e in rv["events"]:
            old = f"{e['legacy_severity']} × {e['legacy_impact']}"
            if e.get("scored"):
                sev = f"{e['severity']}" + (f" (OVERRIDE; computed {e['computed_severity']})"
                                           if e.get("override") else "")
                L.append(f"| {e['id']} | {old} | {sev} | {e['confidence']} | "
                         f"{e['score']} | {e['as_of']} |")
            else:
                L.append(f"| {e['id']} | {old} | UNSCORED | — | 0 | — |")
        L.append("")
        for e in rv["events"]:
            if e.get("scored"):
                L.append(f"- **{e['id']}**: " + " → ".join(
                    x for x in e["steps"] if x.startswith(("severity", "confidence", "volume", "trend"))))
            else:
                L.append(f"- **{e['id']}** unscored: {e['reason']}")
            for k in ("tail_exposure_info", "product_impact_info"):
                if e.get(k):
                    L.append(f"  - {e[k]}")
    failed = [s for s in r["refresh"] if s.get("ok") is False]
    L += ["", "Refresh: " + ", ".join(
        f"{s['step']} {'ok' if s.get('ok') else ('FAILED' if s.get('ok') is False else 'skipped')}"
        for s in r["refresh"])]
    for s in failed:
        L.append(f"- {s['step']}: {s['error']}")
    c = r["composite"]
    L += ["", "## (b) Composite and direction gate", ""]
    if c["composite"] is None:
        L.append("Composite unavailable.")
    else:
        L.append(f"- Gate: **{c['gate']}**")
        L.append(f"- Composite {c['composite']:+.3f} ({c['label']}); raw gate at "
                 f"|{c['gate_threshold']}| would be {c['raw_gate']}"
                 + (" — context only, not a signal" if r["staleness"]["stale"] else ""))
        L.append(f"- {c['note']}")
    w = r["wti"]
    L += ["", "## (c) WTI context", ""]
    if "cl_front" in w:
        f = w["cl_front"]
        L.append(f"- CL front month {f['close']} on {f['date']} "
                 f"(5d {f['ret_5d']:+.2%}, 20d {f['ret_20d']:+.2%}); {f['source']}")
    if "wti_spot_rwtc" in w:
        s = w["wti_spot_rwtc"]
        L.append(f"- WTI Cushing spot {s['close']} on {s['date']}; {s['source']}")
    if "us_crude_stocks" in w:
        u = w["us_crude_stocks"]
        L.append(f"- US commercial crude (ex-SPR), week ending {u['week_ending']}: "
                 f"{u['level_kbbl']:,} kbbl, change {u['weekly_change_kbbl']:+,} kbbl vs "
                 f"seasonal {u['seasonal_expected_kbbl']:+,.1f}; z {u['surprise_z']:+.2f} ({u['basis']})")
    s = r["sizing"]
    L += ["", "## (d) MCL sizing (prop rules; no Kippa input)", ""]
    if "error" in s:
        L.append(f"Sizing unavailable: {s['error']}")
    else:
        ms = s["market_stats"]
        L.append(f"ATR14 {ms['atr14']} · gap basis {s['gap_basis']} = {s['gap_used']} "
                 f"(median {ms['wk_median']}, max {ms['wk_max']}, n={ms['wk_n']}, roll sessions excluded {ms.get('wk_excluded_roll_sessions', 'n/a')}) · "
                 f"bars {ms['first_date']}..{ms['last_date']} · {s['market_source']}")
        L += ["", "| Account | Buffer | DLL | 25% | 33% | 50% | Tail check |",
              "|---|---|---|---|---|---|---|"]
        for a, x in s["accounts"].items():
            n = [str(row["contracts"]) for row in x["rows"]]
            L.append(f"| {a} | ${x['buffer']:,.0f} | "
                     f"{('$%s' % format(x['dll'], ',.0f')) if x['dll'] else 'none'} | "
                     + " | ".join(n) + f" | {x['tail_warning'] or 'ok'} |")
        L.append("")
        L.append("0 = untradeable at that fraction (the stop is never shrunk to fit). "
                 "Rules: config/prop_rules.json, re-verify before funding.")
        L.append("These are WEEKEND-GAP counts only. They ignore the stop; the trade plan "
                 "(src/cli/plan.py / brief.py) caps them so a 2xATR stop-out stays inside "
                 "the risk budget and 0.9 x DLL. Use the plan's number, never this one alone.")
    if r.get("composite_warnings"):
        L += ["", "### Engine warnings (from data/composite_signal.json)", ""]
        L += [f"- {x}" for x in r["composite_warnings"]]
    cal = r["calendar"]
    L += ["", "## (e) Next EIA releases", ""]
    wp = cal["wpsr"]
    L.append(f"- WPSR: {wp['date'] or 'unknown'}"
             + (f" {wp['time_et']} ET (week ending {wp['data_week_ending']}); {wp['status']}"
                if wp["date"] else f" ({wp['status']})"))
    sp = cal["steo"]
    L.append(f"- STEO: {sp['date'] or 'unknown'} ({sp['status']})")
    d = r.get("diff")
    if d is not None:
        L += ["", "## (f) Changes since the previous signal_log row", ""]
        if not d["available"]:
            L.append(f"Not available: {d['reason']}.")
        else:
            c = d["composite"]
            L.append(f"- Previous row: {d['previous_row_utc']} ({d['previous_trigger']})")
            L.append(f"- Composite {c['from']} → {c['to']}"
                     + (f" (Δ {c['delta']:+.3f})" if c["delta"] is not None else ""))
            L.append(f"- Label {d['label']['from']} → {d['label']['to']}; raw gate "
                     f"{d['raw_gate']['from']} → {d['raw_gate']['to']}")
            if d.get("wti"):
                L.append(f"- WTI {d['wti']['from']} → {d['wti']['to']} (Δ {d['wti']['delta']:+.2f})")
            if d["components"]:
                L += ["", "| Component | Field | From | To |", "|---|---|---|---|"]
                for name, ch in d["components"].items():
                    if "change" in ch:
                        L.append(f"| {name} | — | {ch['change']} | |")
                        continue
                    for f, v in ch.items():
                        L.append(f"| {name} | {f} | {v['from']} | {v['to']} |")
            else:
                L.append("- No component changes.")
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oil-readout", description=__doc__.split("\n")[1])
    ap.add_argument("--no-refresh", action="store_true", help="read existing artifacts only")
    ap.add_argument("--capture", action="store_true",
                    help="append this cycle to data/signal_log.jsonl")
    ap.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    ap.add_argument("--diff-previous", action="store_true",
                    help="add section (f): changes since the last signal_log row "
                         "(read before --capture appends a new one)")
    ap.add_argument("--out-md", default=str(DATA / "readout.md"))
    ap.add_argument("--out-json", default=str(DATA / "readout.json"))
    a = ap.parse_args(argv)
    try:
        r = build(do_refresh=not a.no_refresh, capture=a.capture,
                  diff=a.diff_previous)
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"
        print(f"readout failed: {msg}", file=sys.stderr)
        try:  # keep the JSON contract even on failure
            Path(a.out_json).write_text(json.dumps({
                "schema_version": SCHEMA_VERSION, "status": "error",
                "exit_code": EXIT_ERROR, "error": msg[:500],
                "generated_local": datetime.now(TZ).isoformat(timespec="seconds")},
                indent=2))
        except OSError:
            pass
        return EXIT_ERROR
    md = to_markdown(r)
    Path(a.out_md).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out_md).write_text(md)
    Path(a.out_json).write_text(json.dumps(r, indent=2, default=str))
    print(json.dumps(r, indent=2, default=str) if a.json else md)
    return r["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
