"""Doc 023 Macroeconomic Intelligence: nine indicator categories, seven scores.

WHY THIS EXISTS. The macroeconomic engine has fed 12.95% of the composite
since it was written, from three FRED series, producing one scalar. It had no
governing document — docs/023 was missing from this repository until
2026-12-27 — so nothing said what it was supposed to be. Its three sibling
intelligence systems each specify Intelligence Categories, Event
Classification and Impact Scoring, and their engines were built to match.

docs/023 asks for nine Core Economic Indicator categories, regional analysis,
economic cycle identification, and SEVEN standardized impact scores:

    demand strength · inflation pressure · monetary tightening
    recession probability · industrial activity · consumer activity
    overall macroeconomic impact

This builds those from 30 FRED series, every one fetch-tested on 2026-12-27
and every one reachable with no API key.

FOUR RULES, THE SAME ONES THE GEOPOLITICAL BUILD KEPT.

  NOTHING IS INVENTED. Every score names the series it came from and the
  observation date of each. A category with no usable series scores None with
  a reason, never 0.

  STALE IS NOT MISSING AND NEITHER IS ZERO. Each series carries a maximum age
  for its own cadence — daily, monthly, quarterly. Past that it is EXCLUDED
  and reported as excluded. This matters more here than anywhere else in the
  platform: FRED's keyless international series are largely abandoned, with
  Japan CPI stopping in 2021 and the OECD leading indicator in 2022. Scoring
  those as current would be the worst kind of wrong — confident and years out
  of date.

  REGIONAL COVERAGE IS DECLARED, NOT FAKED. Doc 023 asks for nine regions and
  lists "country-specific bias" and "ignoring international markets" among
  its anti-patterns. On the keyless path only the Euro area has a current
  series. That is recorded as a named gap with each region's last observation,
  rather than quietly shipping a US-only system labelled global.

  IT DOES NOT TOUCH THE COMPOSITE. engine.py, macro_conditions.json and the
  12.95% weight are unchanged. This publishes alongside. Switching the
  composite onto these scores changes the signal and breaks the historical
  series at a boundary the platform now guards — a deliberate decision, not a
  side effect.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = _REPO_ROOT / "data"
OUTPUT = DATA_DIR / "macro_intelligence.json"

# Maximum age before a series is excluded, by publication cadence.
MAX_AGE_DAYS = {"daily": 12, "monthly": 75, "quarterly": 210}

# PER-SERIES OVERRIDES, because the right limit is a series' PUBLICATION LAG,
# not its frequency. JOLTS and the BEA trade balance are monthly but release
# roughly two months after their reference month, so at 87 days both were
# being excluded as stale when they were simply current. That is the mirror
# of the error this file guards against — treating present data as absent —
# and it cost two of nine categories a series before it was caught.
#
# This is matching the rule to reality, not relaxing it to gain data: the
# abandoned international series are 635 to 2035 days old and remain excluded
# by an order of magnitude.
MAX_AGE_OVERRIDE = {
    "JTSJOL": 100,    # JOLTS, ~2-month release lag
    "BOPGSTB": 100,   # BEA goods and services balance, ~2-month lag
}

# series id -> (label, cadence, higher_is, category)
#   higher_is: what a HIGHER reading means for the economy, not for oil price.
#   The translation to an oil view happens in the impact scores, once.
SERIES: dict[str, dict[str, Any]] = {
    # 1. GDP
    "GDPC1":            {"label": "Real GDP (level)", "cadence": "quarterly",
                         "higher_is": "expansion", "category": "gdp"},
    "A191RL1Q225SBEA":  {"label": "Real GDP growth, annualized %",
                         "cadence": "quarterly", "higher_is": "expansion",
                         "category": "gdp"},
    # 2. Inflation
    "CPIAUCSL":         {"label": "CPI, all items", "cadence": "monthly",
                         "higher_is": "inflation", "category": "inflation"},
    "CPILFESL":         {"label": "Core CPI", "cadence": "monthly",
                         "higher_is": "inflation", "category": "inflation"},
    "PPIACO":           {"label": "PPI, all commodities", "cadence": "monthly",
                         "higher_is": "inflation", "category": "inflation"},
    "T10YIE":           {"label": "10y breakeven inflation", "cadence": "daily",
                         "higher_is": "inflation", "category": "inflation"},
    "T5YIE":            {"label": "5y breakeven inflation", "cadence": "daily",
                         "higher_is": "inflation", "category": "inflation"},
    # 3. Interest rates
    "DFF":              {"label": "Fed funds effective rate", "cadence": "daily",
                         "higher_is": "tightening", "category": "interest_rates"},
    "DGS10":            {"label": "10-year Treasury yield", "cadence": "daily",
                         "higher_is": "tightening", "category": "interest_rates"},
    "DGS2":             {"label": "2-year Treasury yield", "cadence": "daily",
                         "higher_is": "tightening", "category": "interest_rates"},
    "T10Y2Y":           {"label": "10y minus 2y spread", "cadence": "daily",
                         "higher_is": "steepening", "category": "interest_rates"},
    "T10Y3M":           {"label": "10y minus 3m spread", "cadence": "daily",
                         "higher_is": "steepening", "category": "interest_rates"},
    "BAA10Y":           {"label": "Baa corporate credit spread",
                         "cadence": "daily", "higher_is": "stress",
                         "category": "interest_rates"},
    # 4. Employment
    "UNRATE":           {"label": "Unemployment rate", "cadence": "monthly",
                         "higher_is": "weakness", "category": "employment"},
    "CIVPART":          {"label": "Labor force participation",
                         "cadence": "monthly", "higher_is": "strength",
                         "category": "employment"},
    "PAYEMS":           {"label": "Nonfarm payrolls", "cadence": "monthly",
                         "higher_is": "strength", "category": "employment"},
    "JTSJOL":           {"label": "Job openings", "cadence": "monthly",
                         "higher_is": "strength", "category": "employment"},
    "CES0500000003":    {"label": "Average hourly earnings",
                         "cadence": "monthly", "higher_is": "strength",
                         "category": "employment"},
    # 5. Manufacturing
    "INDPRO":           {"label": "Industrial production", "cadence": "monthly",
                         "higher_is": "strength", "category": "manufacturing"},
    "IPMAN":            {"label": "Manufacturing output", "cadence": "monthly",
                         "higher_is": "strength", "category": "manufacturing"},
    "TCU":              {"label": "Capacity utilization", "cadence": "monthly",
                         "higher_is": "strength", "category": "manufacturing"},
    # 6. Consumer spending
    "RSAFS":            {"label": "Retail sales", "cadence": "monthly",
                         "higher_is": "strength", "category": "consumer_spending"},
    "UMCSENT":          {"label": "Consumer sentiment", "cadence": "monthly",
                         "higher_is": "strength", "category": "consumer_spending"},
    "PCE":              {"label": "Personal consumption expenditures",
                         "cadence": "monthly", "higher_is": "strength",
                         "category": "consumer_spending"},
    "DSPIC96":          {"label": "Real disposable income", "cadence": "monthly",
                         "higher_is": "strength", "category": "consumer_spending"},
    # 7. Currency
    "DTWEXBGS":         {"label": "Broad dollar index", "cadence": "daily",
                         "higher_is": "dollar_strength", "category": "currency"},
    "DTWEXAFEGS":       {"label": "Advanced-economy dollar index",
                         "cadence": "daily", "higher_is": "dollar_strength",
                         "category": "currency"},
    # 8. International trade
    "BOPGSTB":          {"label": "Trade balance, goods and services",
                         "cadence": "monthly", "higher_is": "surplus",
                         "category": "international_trade"},
    "EXPGS":            {"label": "Exports", "cadence": "quarterly",
                         "higher_is": "strength", "category": "international_trade"},
    "IMPGS":            {"label": "Imports", "cadence": "quarterly",
                         "higher_is": "strength", "category": "international_trade"},
    # 9. Economic cycle
    "USREC":            {"label": "NBER recession indicator", "cadence": "monthly",
                         "higher_is": "recession", "category": "economic_cycle"},
}

CATEGORIES = ("gdp", "inflation", "interest_rates", "employment",
              "manufacturing", "consumer_spending", "currency",
              "international_trade", "economic_cycle")

# Doc 023 asks for nine regions. Only the Euro area has a series still being
# published on the keyless path; the rest are recorded with their last
# observation so the gap is a fact rather than an omission.
# Keyed to the region names doc 023 actually uses, so coverage is not
# understated by a naming mismatch: "Euro area" and the doc's "Europe" are
# the same region and the first version reported Europe as having no series
# at all while the Euro-area CPI was being fetched and used.
REGIONAL_SERIES = {
    "Europe":        "CP0000EZ19M086NEST",
    "China":         "CHNCPIALLMINMEI",
    "Japan":         "JPNCPIALLMINMEI",
    "India":         "INDCPIALLMINMEI",
    "Latin America": "BRACPIALLMINMEI",
}
REGIONS_REQUIRED = ("North America", "Europe", "China", "India", "Japan",
                    "Southeast Asia", "Middle East", "Latin America", "Africa")

IMPACT_SCORES = ("demand_strength", "inflation_pressure", "monetary_tightening",
                 "recession_probability", "industrial_activity",
                 "consumer_activity", "overall_macroeconomic_impact")


# ----------------------------------------------------------------- fetching

def _fetch(sid: str, today: date) -> dict[str, Any]:
    from .engine import _fred_series
    spec = SERIES.get(sid) or {"cadence": "monthly", "label": sid,
                               "category": "regional"}
    try:
        df = _fred_series(sid, start="2010-01-01")
    except Exception as exc:                               # noqa: BLE001
        return {"id": sid, "ok": False, "reason": f"{type(exc).__name__}",
                "label": spec["label"]}
    if df.empty:
        return {"id": sid, "ok": False, "reason": "no observations",
                "label": spec["label"]}
    last = df.date.max().date()
    age = (today - last).days
    limit = MAX_AGE_OVERRIDE.get(sid, MAX_AGE_DAYS[spec["cadence"]])
    vals = df.value.astype(float)
    return {
        "id": sid, "label": spec["label"], "category": spec["category"],
        "cadence": spec["cadence"], "ok": True,
        "as_of": last.isoformat(), "age_days": age, "max_age_days": limit,
        "fresh": age <= limit,
        "latest": round(float(vals.iloc[-1]), 4),
        "change_3m": _pct_change(df, 63),
        "change_12m": _pct_change(df, 252),
        "z_3y": _zscore(vals),
        "observations": len(df),
    }


def _pct_change(df, periods: int) -> float | None:
    v = df.value.astype(float)
    n = min(periods, len(v) - 1)
    if n <= 0 or v.iloc[-1 - n] == 0:
        return None
    return round(float(v.iloc[-1] / v.iloc[-1 - n] - 1.0), 5)


def _zscore(v) -> float | None:
    tail = v.tail(756)
    if len(tail) < 24 or tail.std() == 0:
        return None
    return round(float((tail.iloc[-1] - tail.mean()) / tail.std()), 3)


def fetch_all(today: date | None = None) -> dict[str, dict[str, Any]]:
    today = today or date.today()
    ids = list(SERIES) + [s for s in REGIONAL_SERIES.values()
                          if s not in SERIES]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda s: _fetch(s, today), ids))
    return {r["id"]: r for r in results}


# --------------------------------------------------------------- categories

def build_categories(obs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for cat in CATEGORIES:
        members = [o for o in obs.values() if o.get("category") == cat]
        usable = [o for o in members if o.get("ok") and o.get("fresh")]
        stale = [o for o in members if o.get("ok") and not o.get("fresh")]
        failed = [o for o in members if not o.get("ok")]
        out[cat] = {
            "series_declared": len(members),
            "series_usable": len(usable),
            "series": sorted(
                ({"id": o["id"], "label": o["label"], "as_of": o.get("as_of"),
                  "age_days": o.get("age_days"), "fresh": o.get("fresh"),
                  "latest": o.get("latest"), "change_3m": o.get("change_3m"),
                  "change_12m": o.get("change_12m"), "z_3y": o.get("z_3y")}
                 for o in members if o.get("ok")),
                key=lambda d: d["id"]),
            "excluded_stale": [{"id": o["id"], "as_of": o["as_of"],
                                "age_days": o["age_days"],
                                "limit": o["max_age_days"]} for o in stale],
            "failed": [{"id": o["id"], "reason": o["reason"]} for o in failed],
            "measured": bool(usable),
            "coverage": round(len(usable) / len(members), 3) if members else 0.0,
        }
    return out


# ------------------------------------------------------------ impact scores

def _mean_z(obs: dict[str, dict], ids: list[str], invert: bool = False
            ) -> tuple[float | None, list[str], list[str]]:
    used, skipped, zs = [], [], []
    for sid in ids:
        o = obs.get(sid)
        if not o or not o.get("ok") or not o.get("fresh") or o.get("z_3y") is None:
            skipped.append(sid)
            continue
        zs.append(-o["z_3y"] if invert else o["z_3y"])
        used.append(sid)
    if not zs:
        return None, used, skipped
    return sum(zs) / len(zs), used, skipped


def _to_100(z: float | None) -> float | None:
    """A 3-year z-score onto 0-100, with +-2.5 sigma as the ends."""
    if z is None:
        return None
    return round(max(0.0, min(100.0, 50.0 + 20.0 * z)), 1)


def _score(name: str, z: float | None, used: list[str], skipped: list[str],
           reads: str) -> dict[str, Any]:
    if z is None:
        return {"score": None, "measured": False,
                "basis": f"no fresh series available for {name}",
                "from_series": [], "skipped_series": skipped}
    return {"score": _to_100(z), "measured": True, "mean_z": round(z, 3),
            "basis": reads, "from_series": used, "skipped_series": skipped}


def build_impact(obs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    s: dict[str, Any] = {}

    z, u, k = _mean_z(obs, ["A191RL1Q225SBEA", "PAYEMS", "RSAFS", "PCE",
                            "DSPIC96", "BOPGSTB"])
    s["demand_strength"] = _score(
        "demand strength", z, u, k,
        "GDP growth, payrolls, retail sales, consumption, real income and the "
        "trade balance against their own 3-year history. Higher = more oil "
        "demand.")

    z, u, k = _mean_z(obs, ["CPIAUCSL", "CPILFESL", "PPIACO", "T10YIE", "T5YIE"])
    s["inflation_pressure"] = _score(
        "inflation pressure", z, u, k,
        "Headline and core CPI, producer prices and 5y/10y breakevens. Higher "
        "= more price pressure, which cuts purchasing power and raises "
        "production cost.")

    z, u, k = _mean_z(obs, ["DFF", "DGS2", "DGS10", "BAA10Y"])
    s["monetary_tightening"] = _score(
        "monetary tightening", z, u, k,
        "Policy rate, 2y and 10y yields and the Baa credit spread. Higher = "
        "tighter money, which doc 023 notes reduces activity and energy "
        "consumption.")

    # Inverted: an INVERTED curve (low/negative spread) predicts recession, so
    # a LOW reading must raise the score.
    z, u, k = _mean_z(obs, ["T10Y3M", "T10Y2Y"], invert=True)
    z2, u2, k2 = _mean_z(obs, ["UNRATE", "USREC"])
    parts = [x for x in (z, z2) if x is not None]
    s["recession_probability"] = _score(
        "recession probability",
        (sum(parts) / len(parts)) if parts else None,
        u + u2, k + k2,
        "Yield-curve spreads INVERTED (an inverted curve is the classic "
        "recession signal, so a low spread raises this), plus the "
        "unemployment rate and the NBER recession indicator.")

    z, u, k = _mean_z(obs, ["INDPRO", "IPMAN", "TCU"])
    s["industrial_activity"] = _score(
        "industrial activity", z, u, k,
        "Industrial production, manufacturing output and capacity "
        "utilization. Doc 023: manufacturing is a major energy consumer.")

    z, u, k = _mean_z(obs, ["RSAFS", "UMCSENT", "PCE", "DSPIC96"])
    s["consumer_activity"] = _score(
        "consumer activity", z, u, k,
        "Retail sales, consumer sentiment, consumption and real disposable "
        "income. Consumer activity drives petroleum demand directly.")

    # Overall: oil-relevant direction, renormalized over MEASURED scores only.
    # Sign is what each means FOR CRUDE PRICE, decided once, here.
    oil_sign = {"demand_strength": +1.0, "industrial_activity": +1.0,
                "consumer_activity": +1.0, "inflation_pressure": -0.5,
                "monetary_tightening": -1.0, "recession_probability": -1.0}
    measured = {k2: v for k2, v in s.items() if v["measured"]}
    if measured:
        num = sum(oil_sign[k2] * (v["score"] - 50.0) for k2, v in measured.items())
        den = sum(abs(oil_sign[k2]) for k2 in measured)
        s["overall_macroeconomic_impact"] = {
            "score": round(max(0.0, min(100.0, 50.0 + num / den)), 1),
            "measured": True,
            "basis": ("the six scores above combined by what each means for "
                      "CRUDE PRICE: demand, industrial and consumer activity "
                      "positive; monetary tightening and recession "
                      "probability negative; inflation pressure half-weight "
                      "negative because it cuts purchasing power while also "
                      "lifting nominal commodity prices. Renormalized over "
                      "the scores that are measured, so an unmeasurable one "
                      "cannot drag it toward the middle."),
            "from_scores": sorted(measured),
            "skipped_scores": sorted(set(s) - set(measured)),
        }
    else:
        s["overall_macroeconomic_impact"] = {
            "score": None, "measured": False,
            "basis": "no component score could be measured",
            "from_scores": [], "skipped_scores": sorted(s)}
    return s


# ------------------------------------------------------------------ regions

def build_regions(obs: dict[str, dict[str, Any]], today: date) -> dict[str, Any]:
    rows = []
    for region, sid in REGIONAL_SERIES.items():
        o = obs.get(sid) or {}
        rows.append({
            "region": region, "series": sid,
            "available": bool(o.get("ok")),
            "as_of": o.get("as_of"), "age_days": o.get("age_days"),
            "usable": bool(o.get("fresh")),
            "latest": o.get("latest"),
        })
    covered = [r["region"] for r in rows if r["usable"]]
    no_series = [r for r in REGIONS_REQUIRED
                 if r not in REGIONAL_SERIES and r != "North America"]
    return {
        "required_by_doc": list(REGIONS_REQUIRED),
        "north_america": "covered by the US series throughout this engine",
        "regions_with_a_usable_series": covered,
        "regions_with_a_stale_series": [
            {"region": r["region"], "as_of": r["as_of"],
             "age_days": r["age_days"]}
            for r in rows if r["available"] and not r["usable"]],
        "regions_with_no_series_at_all": no_series,
        "detail": rows,
        "coverage": round((len(covered) + 1) / len(REGIONS_REQUIRED), 3),
        "honest_summary": (
            f"Doc 023 asks for {len(REGIONS_REQUIRED)} regions. "
            f"{len(covered) + 1} have a usable series (North America plus "
            f"{', '.join(covered) or 'none'}). FRED's keyless international "
            f"series are largely discontinued — Japan CPI stops in 2021, the "
            f"OECD leading indicator in 2022 — so the rest are listed with "
            f"their last observation rather than scored as if current. This "
            f"engine is therefore US-weighted, which doc 023 names as an "
            f"anti-pattern: it is a stated gap, not a design choice."),
    }


# ------------------------------------------------------------------- build

def build(today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    obs = fetch_all(today)
    cats = build_categories(obs)
    impact = build_impact(obs)
    regions = build_regions(obs, today)

    measured_cats = [c for c, v in cats.items() if v["measured"]]
    measured_scores = [k for k, v in impact.items() if v["measured"]]
    usable = [o for o in obs.values() if o.get("ok") and o.get("fresh")]
    stale = [o for o in obs.values() if o.get("ok") and not o.get("fresh")]
    failed = [o for o in obs.values() if not o.get("ok")]

    return {
        "as_of": today.isoformat(),
        "doc": "023 Macroeconomic Intelligence",
        "categories_required": list(CATEGORIES),
        "categories_measured": measured_cats,
        "categories": cats,
        "impact_scores_required": list(IMPACT_SCORES),
        "impact_scores_measured": measured_scores,
        "impact": impact,
        "regions": regions,
        "series_declared": len(obs),
        "series_usable": len(usable),
        "series_excluded_stale": [
            {"id": o["id"], "as_of": o["as_of"], "age_days": o["age_days"]}
            for o in stale],
        "series_failed": [{"id": o["id"], "reason": o["reason"]}
                          for o in failed],
        "complete": (len(measured_cats) == len(CATEGORIES)
                     and len(measured_scores) == len(IMPACT_SCORES)),
        "feeds_the_composite": False,
        "relationship_to_macro_conditions": (
            "ADDITIVE. engine.py, data/macro_conditions.json and the 12.95% "
            "composite weight are unchanged. Switching the composite onto "
            "these scores would change the signal and break the historical "
            "series at a boundary the platform guards — a deliberate "
            "decision, not a side effect of building the document out."),
    }


def _warnings(d: dict[str, Any]) -> list[str]:
    w = []
    missing_c = set(d["categories_required"]) - set(d["categories_measured"])
    if missing_c:
        w.append(f"{len(missing_c)} of 9 indicator categories have no fresh "
                 f"series: {', '.join(sorted(missing_c))}")
    missing_s = set(d["impact_scores_required"]) - set(d["impact_scores_measured"])
    if missing_s:
        w.append(f"{len(missing_s)} of 7 impact scores could not be measured: "
                 f"{', '.join(sorted(missing_s))}")
    if d["series_excluded_stale"]:
        w.append(f"{len(d['series_excluded_stale'])} series excluded as stale "
                 f"past their cadence limit — counted as absent, not as zero")
    if d["series_failed"]:
        w.append(f"{len(d['series_failed'])} series failed to fetch: "
                 f"{', '.join(s['id'] for s in d['series_failed'])}")
    r = d["regions"]
    w.append(f"Regional coverage {r['coverage']:.0%} — "
             f"{len(r['regions_with_no_series_at_all'])} of the nine regions "
             f"doc 023 requires have no series at all. This engine is "
             f"US-weighted, which doc 023 lists as an anti-pattern.")
    w.append("RESEARCH ONLY — not wired into the composite, confidence or "
             "sizing.")
    return w


def publish(today: date | None = None) -> dict[str, Any]:
    out = build(today)
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(json.dumps(
            {"status": "success", "data": out, "warnings": _warnings(out)},
            indent=2) + "\n")
    except Exception as exc:                               # noqa: BLE001
        out["write_error"] = f"{type(exc).__name__}: {exc}"
    return out


def main() -> None:
    d = publish()
    print("Macroeconomic Intelligence — doc 023")
    print("=" * 72)
    print(f"  {len(d['categories_measured'])}/9 indicator categories, "
          f"{len(d['impact_scores_measured'])}/7 impact scores, "
          f"{d['series_usable']}/{d['series_declared']} series usable\n")
    print("  IMPACT SCORES (0-100)")
    for k in IMPACT_SCORES:
        v = d["impact"][k]
        val = "  n/a" if v["score"] is None else f"{v['score']:>5.1f}"
        n = len(v.get("from_series") or v.get("from_scores") or [])
        print(f"    {k:<32} {val}   from {n} series")
    print("\n  CATEGORIES")
    for c in CATEGORIES:
        v = d["categories"][c]
        flag = "" if v["measured"] else "   NOT MEASURED"
        print(f"    {c:<24} {v['series_usable']}/{v['series_declared']} "
              f"usable{flag}")
    r = d["regions"]
    print(f"\n  REGIONS: {r['coverage']:.0%} — usable: North America, "
          f"{', '.join(r['regions_with_a_usable_series']) or 'none'}")
    if r["regions_with_a_stale_series"]:
        print("    stale: " + ", ".join(
            f"{x['region']} ({x['age_days']}d)"
            for x in r["regions_with_a_stale_series"]))
    print(f"    no series at all: {', '.join(r['regions_with_no_series_at_all'])}")
    print(f"\n  Feeds the composite: {d['feeds_the_composite']}")


if __name__ == "__main__":
    main()
