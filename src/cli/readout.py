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


def build(do_refresh: bool = True, capture: bool = False) -> dict[str, Any]:
    today = _today()
    steps = refresh() if do_refresh else [{"step": "refresh", "ok": None,
                                           "note": "skipped (--no-refresh)"}]
    comp = _artifact("composite_signal")
    if capture and comp is not None:
        from src.engines.backtesting import signal_log
        signal_log.capture(trigger="readout")
    st = staleness(comp, today)
    ctx = wti_context()
    return {
        "generated_local": datetime.now(TZ).isoformat(timespec="seconds"),
        "timezone": "America/Chicago",
        "header": STALE_HEADER if st["stale"] else FRESH_HEADER,
        "staleness": st,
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
                 f"(median {ms['wk_median']}, max {ms['wk_max']}, n={ms['wk_n']}) · "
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
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oil-readout", description=__doc__.split("\n")[1])
    ap.add_argument("--no-refresh", action="store_true", help="read existing artifacts only")
    ap.add_argument("--capture", action="store_true",
                    help="append this cycle to data/signal_log.jsonl")
    ap.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    ap.add_argument("--out-md", default=str(DATA / "readout.md"))
    ap.add_argument("--out-json", default=str(DATA / "readout.json"))
    a = ap.parse_args(argv)
    try:
        r = build(do_refresh=not a.no_refresh, capture=a.capture)
    except Exception as exc:  # noqa: BLE001
        print(f"readout failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    md = to_markdown(r)
    Path(a.out_md).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out_md).write_text(md)
    Path(a.out_json).write_text(json.dumps(r, indent=2, default=str))
    print(json.dumps(r, indent=2, default=str) if a.json else md)
    return 2 if r["staleness"]["stale"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
