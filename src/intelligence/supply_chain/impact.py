"""Doc 020 Impact Scoring: seven scores for the physical oil system.

docs/020_Supply_Chain_Intelligence.md, "Impact Scoring":

    Supply availability · Transportation efficiency · Infrastructure resilience
    Inventory pressure · Delivery delays · Market impact · Operational severity

The supply chain engine publishes one number — stress 62.7/100 from four EIA
metrics. That is a real measurement and it stays exactly as it is. What it
cannot do is say WHICH PART of the physical system is under strain, which is
what these seven answer. Refinery utilization pinned at the top of its 3-year
range and the SPR at the bottom of its own are two very different problems
and the single stress number cannot distinguish them.

Same four rules as the geopolitical and macroeconomic builds: nothing
invented, a measured zero distinguished from an unmeasured one, every score
names its inputs, and the composite is untouched.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = _REPO_ROOT / "data"
OUTPUT = DATA_DIR / "supply_chain_impact.json"

SCORES = ("supply_availability", "transportation_efficiency",
          "infrastructure_resilience", "inventory_pressure",
          "delivery_delays", "market_impact", "operational_severity")


def _artifact(name: str) -> dict[str, Any] | None:
    p = DATA_DIR / f"{name}.json"
    if not p.exists():
        return None
    try:
        a = json.loads(p.read_text())
    except Exception:                                      # noqa: BLE001
        return None
    return a.get("data") if a.get("status") == "success" else None


def _s(score: float | None, basis: str, src: list[str]) -> dict[str, Any]:
    return {"score": None if score is None else round(float(score), 1),
            "measured": score is not None, "basis": basis, "from_sources": src}


def _un(reason: str) -> dict[str, Any]:
    return {"score": None, "measured": False, "basis": reason,
            "from_sources": []}


def _metric(sc: dict[str, Any] | None, name: str) -> dict[str, Any] | None:
    if not sc:
        return None
    return next((c for c in sc.get("components", [])
                 if c.get("metric") == name), None)


def build(today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    sc = _artifact("supply_chain_stress")
    geo = _artifact("geopolitical_risk")
    inv = _artifact("inventory_surprise") or {}
    try:
        from .network import simulate
        net = simulate()
    except Exception:                                      # noqa: BLE001
        net = None

    s: dict[str, Any] = {}

    # 1. Supply availability — how much crude the system can actually offer.
    spr = _metric(sc, "spr_level")
    prod = _metric(sc, "crude_production")
    imp = _metric(sc, "crude_imports")
    parts = [(m, m.get("percentile_3y")) for m in (spr, prod, imp) if m]
    usable = [(m, p) for m, p in parts if p is not None]
    if usable:
        # Higher percentile = more available. SPR counts double: it is the
        # buffer of last resort and is at the bottom of its 3-year range.
        wsum = sum(2.0 if m is spr else 1.0 for m, _ in usable)
        avail = sum((2.0 if m is spr else 1.0) * p for m, p in usable) / wsum
        s["supply_availability"] = _s(
            avail * 100.0,
            "SPR level, crude production and imports as 3-year percentiles; "
            "SPR double-weighted as the buffer of last resort. Higher = more "
            "crude available.",
            [f"supply_chain_stress.{m['metric']}" for m, _ in usable])
    else:
        s["supply_availability"] = _un("no supply metric carries a percentile")

    # 2. Transportation efficiency — the chokepoints, measured.
    if net:
        base = sum(c["baseline_kbd"] for c in
                   json.loads((_REPO_ROOT / "config" / "supply_network.json")
                              .read_text())["chokepoints"].values())
        eff = 100.0 * net["egress_kbd"] / base if base else None
        s["transportation_efficiency"] = _s(
            min(100.0, eff) if eff is not None else None,
            f"modelled Gulf egress {net['egress_kbd']:,.0f} kbd against a "
            f"{base:,.0f} kbd pre-war chokepoint baseline, at the latest "
            f"sourced capacities (Hormuz "
            f"{net['inputs']['hormuz_percent']}%, Bab el-Mandeb "
            f"{net['inputs']['bab_el_mandeb_percent']}%). Bound by: "
            f"{', '.join(net['binding_constraints'])}.",
            ["supply_network flow model", "chokepoint_status"])
    else:
        s["transportation_efficiency"] = _un("flow model unavailable")

    # 3. Infrastructure resilience — slack, not throughput.
    ru = _metric(sc, "refinery_utilization")
    if ru and ru.get("percentile_3y") is not None:
        # High utilization is LOW resilience: a system at the top of its range
        # has no spare capacity to absorb an outage.
        s["infrastructure_resilience"] = _s(
            100.0 * (1.0 - ru["percentile_3y"]),
            f"refinery utilization at the {ru['percentile_3y']:.0%} percentile "
            f"of its 3-year range. INVERTED on purpose: running flat out is "
            f"low resilience, not high — there is no slack left to absorb an "
            f"outage.",
            ["supply_chain_stress.refinery_utilization"])
    else:
        s["infrastructure_resilience"] = _un(
            "refinery utilization percentile unavailable")

    # 4. Inventory pressure — stocks against their own seasonal norm.
    z = inv.get("latest_surprise_z") if isinstance(inv, dict) else None
    if z is None:
        try:
            import csv
            with (DATA_DIR / "inventory_surprise.csv").open() as fh:
                rows = [r for r in csv.DictReader(fh) if r.get("surprise_z")]
            z = float(rows[-1]["surprise_z"]) if rows else None
        except Exception:                                  # noqa: BLE001
            z = None
    if z is not None:
        # Positive surprise = bigger build than seasonal = LESS pressure.
        s["inventory_pressure"] = _s(
            max(0.0, min(100.0, 50.0 - 20.0 * z)),
            f"weekly crude inventory surprise z={z:+.2f} against its "
            f"seasonal norm. A larger-than-seasonal BUILD lowers pressure, so "
            f"the sign is inverted; 50 is a normal week.",
            ["inventory_surprise.csv"])
    else:
        s["inventory_pressure"] = _un("no inventory surprise reading")

    # 5. Delivery delays — vessel transit, not volume.
    reg_p = (_REPO_ROOT / "src" / "intelligence" / "geopolitical"
             / "events.json")
    transit = None
    try:
        reg = json.loads(reg_p.read_text())
        obs = [o for o in reg.get("chokepoint_status", [])
               if o.get("chokepoint") == "strait_of_hormuz"
               and o.get("commercial_shipping")]
        if obs:
            latest = sorted(obs, key=lambda o: o["observed_date"])[-1]
            level = {"none": 0.0, "limited": 0.25, "moderate": 0.6,
                     "normal": 1.0}.get(latest["commercial_shipping"])
            if level is not None:
                transit = (latest, level)
    except Exception:                                      # noqa: BLE001
        transit = None
    if transit:
        latest, level = transit
        s["delivery_delays"] = _s(
            100.0 * (1.0 - level),
            f"commercial shipping through the Strait of Hormuz recorded as "
            f"'{latest['commercial_shipping']}' on {latest['observed_date']}. "
            f"This is the VESSEL measure, not the volume one — the registry "
            f"records 9 crossings a day against 50 pre-war while volume runs "
            f"at 54%, and the two disagree by a factor of three.",
            ["chokepoint_status.commercial_shipping"])
    else:
        s["delivery_delays"] = _un(
            "no commercial_shipping reading recorded for a chokepoint")

    # 6. Market impact — what the physical picture means for crude price.
    inputs = {k: s[k]["score"] for k in
              ("supply_availability", "transportation_efficiency",
               "infrastructure_resilience", "inventory_pressure",
               "delivery_delays") if s[k]["measured"]}
    if inputs:
        # Each enters as pressure ON price: scarcity and friction are bullish.
        bullish = 0.0
        for k, v in inputs.items():
            bullish += (100.0 - v) if k in ("supply_availability",
                                            "transportation_efficiency",
                                            "infrastructure_resilience") else v
        s["market_impact"] = _s(
            bullish / len(inputs),
            "the physical scores turned into pressure on crude price: low "
            "availability, low transport efficiency and low resilience are "
            "BULLISH, so they are inverted; inventory pressure and delivery "
            "delays are bullish as they stand. Renormalized over the scores "
            "that are measured. Above 50 = physical system pushing price up.",
            sorted(inputs))
    else:
        s["market_impact"] = _un("no physical score available to combine")

    # 7. Operational severity — how stressed the system is, direction-free.
    sev_inputs = {k: s[k]["score"] for k in
                  ("supply_availability", "transportation_efficiency",
                   "infrastructure_resilience", "inventory_pressure",
                   "delivery_delays") if s[k]["measured"]}
    if sev_inputs:
        strain = {k: (100.0 - v) if k in ("supply_availability",
                                          "transportation_efficiency",
                                          "infrastructure_resilience") else v
                  for k, v in sev_inputs.items()}
        s["operational_severity"] = _s(
            max(strain.values()),
            f"the WORST single strain rather than the average, because a "
            f"system fails at its weakest point: "
            f"{max(strain, key=strain.get).replace('_', ' ')} at "
            f"{max(strain.values()):.0f}. An average would let four healthy "
            f"readings hide one critical one.",
            sorted(sev_inputs))
    else:
        s["operational_severity"] = _un("no physical score available")

    # A COMPOSITE-SAFE VARIANT. market_impact includes transportation
    # efficiency, but geopolitical_risk already scores chokepoint volume loss
    # through its rubric and chokepoint_capacity carries the trend tilt. Using
    # the full market_impact as a composite input would count the same strait
    # three times — the hazard this repository already named "defect 7" and
    # solved once with hormuz_level_in_geo(). This variant drops transport so
    # the composite can use it without that.
    ex = {k: v for k, v in inputs.items() if k != "transportation_efficiency"} \
        if inputs else {}
    if ex:
        bull = 0.0
        for k, v in ex.items():
            bull += (100.0 - v) if k in ("supply_availability",
                                         "infrastructure_resilience") else v
        s["market_impact_ex_transport"] = _s(
            bull / len(ex),
            "market_impact with transportation efficiency REMOVED, for use as "
            "a composite input: geopolitical_risk already carries chokepoint "
            "volume loss and chokepoint_capacity carries its trend, so "
            "including transport here would count the same strait three "
            "times.",
            sorted(ex))
    else:
        s["market_impact_ex_transport"] = _un(
            "no physical score available to combine")

    measured = [k for k in SCORES if s[k]["measured"]]
    return {
        "as_of": today.isoformat(),
        "doc": "020 Impact Scoring",
        "scores_required": list(SCORES),
        "scores_measured": measured,
        "scores": s,
        "complete": len(measured) == len(SCORES),
        "feeds_the_composite": False,
        "relationship_to_stress_score": (
            "ADDITIVE. data/supply_chain_stress.json and its 18.14% composite "
            "weight are unchanged. The stress score says HOW MUCH strain; "
            "these say WHERE it is."),
    }


def publish(today: date | None = None) -> dict[str, Any]:
    out = build(today)
    missing = set(out["scores_required"]) - set(out["scores_measured"])
    w = ["RESEARCH ONLY — not wired into the composite, confidence or sizing."]
    if missing:
        w.append(f"{len(missing)} of 7 scores unmeasured: "
                 f"{', '.join(sorted(missing))}")
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(json.dumps(
            {"status": "success", "data": out, "warnings": w}, indent=2) + "\n")
    except Exception as exc:                               # noqa: BLE001
        out["write_error"] = f"{type(exc).__name__}: {exc}"
    return out


def main() -> None:
    d = publish()
    print("Supply Chain Impact Scoring — doc 020")
    print("=" * 66)
    print(f"  {len(d['scores_measured'])}/7 scores measured\n")
    for k in SCORES:
        v = d["scores"][k]
        val = "  n/a" if v["score"] is None else f"{v['score']:>5.1f}"
        print(f"  {k:<28} {val}")
        print(f"      {v['basis'][:96]}")
    print(f"\n  Feeds the composite: {d['feeds_the_composite']}")


if __name__ == "__main__":
    main()
