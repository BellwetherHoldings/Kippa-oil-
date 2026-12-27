"""Doc 019 Impact Scoring: seven dimensions, not one.

THE PROBLEM THIS SOLVES. The severity rubric asks a single question — how many
barrels of crude are at risk — and answers it well. But five of nine events in
the registry are not crude supply losses, so the only dimension that exists
cannot see them, and they count as ZERO in the geopolitical score. A diplomatic
channel collapsing, a strike on gas infrastructure, and a state cutting all
trade with a neighbour are not "no risk". They are risk the rubric has no axis
for.

The clearest case: iran-sanctions-waiver-expiry-2026 carries
oil_supply_impact 6 of 10 at confidence 0.95 — high impact, near-certain — and
scores zero because nobody has written a kbd figure for it.

docs/019_Geopolitical_Intelligence.md already specifies the answer under
"Impact Scoring":

    Supply risk · Demand impact · Transportation risk · Infrastructure risk
    Political uncertainty · Volatility potential · Overall geopolitical severity
    "Scores should be normalized for comparison across events."

This builds those.

THREE RULES IT KEEPS.

  NOTHING IS INVENTED. Every dimension is derived from fields the registry
  actually records, and each score publishes the fields it came from. Where
  the registry holds nothing that speaks to a dimension, the score is None
  with a stated reason — never 0. demand_impact is exactly that case today,
  and saying so is the point rather than an embarrassment.

  A GENUINE ZERO AND AN UNMEASURED ONE ARE DIFFERENT. An event with no
  chokepoint has transportation_risk 0 because it genuinely involves no
  chokepoint — that is measured, and it is recorded as measured. An event
  whose dimension cannot be assessed returns None. The whole platform spent
  2026-12-27 removing the confusion between these two.

  IT DOES NOT TOUCH THE EXISTING SCORE. risk_score, the rubric and the
  composite are left exactly as they are, and this publishes alongside them.
  Changing the composite's geopolitical input silently would break the
  historical series again, a boundary the platform now explicitly guards.
  Switching the composite onto this is a separate, deliberate decision.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parents[2]
REGISTRY = _HERE / "events.json"
DATA_DIR = _REPO_ROOT / "data"
OUTPUT = DATA_DIR / "geopolitical_impact.json"

DIMENSIONS = (
    "supply_risk", "demand_impact", "transportation_risk",
    "infrastructure_risk", "political_uncertainty", "volatility_potential",
)

# Weights for the overall severity roll-up. Renormalized over whatever is
# MEASURED, so an unmeasurable dimension cannot drag the overall score toward
# zero — the defect this file exists to remove, reintroduced one level up.
DIMENSION_WEIGHTS = {
    "supply_risk": 0.34,
    "transportation_risk": 0.20,
    "infrastructure_risk": 0.14,
    "political_uncertainty": 0.16,
    "volatility_potential": 0.16,
    "demand_impact": 0.00,   # measurable from nothing in this registry; see below
}

INFRASTRUCTURE_CATEGORIES = {"infrastructure_attack",
                             "energy_infrastructure_attack"}
POLITICAL_CATEGORIES = {"diplomatic_negotiation", "sanctions",
                        "economic_warfare", "armed_conflict"}
TRANSPORT_CATEGORIES = {"chokepoint_disruption"}
UNRESOLVED_STATUSES = {"active", "monitoring"}


def _score(value: float | None, basis: str, fields: list[str],
           measured: bool = True) -> dict[str, Any]:
    return {"score": (None if value is None else round(float(value), 1)),
            "measured": measured and value is not None,
            "basis": basis, "from_fields": fields}


def _unmeasured(reason: str) -> dict[str, Any]:
    return {"score": None, "measured": False, "basis": reason,
            "from_fields": []}


# --------------------------------------------------------------- dimensions

def supply_risk(ev: dict[str, Any], rubric_severity: float | None
                ) -> dict[str, Any]:
    """Barrels where the rubric measured them; the analyst scale otherwise.

    The rubric is authoritative when it has run — it is sourced, derived and
    tested. When it has not, oil_supply_impact (0-10, recorded on every event
    with its own sources) is a coarser but real reading, and a coarse reading
    is worth more than a silent zero.
    """
    if rubric_severity is not None:
        return _score(rubric_severity * 10.0,
                      f"severity rubric, sourced barrels at risk "
                      f"({rubric_severity}/10)", ["rubric.severity"])
    impact = ev.get("oil_supply_impact")
    if impact is None:
        return _unmeasured("no rubric result and no oil_supply_impact recorded")
    conf = float(ev.get("confidence") or 0.0)
    return _score(float(impact) * 10.0 * conf,
                  f"analyst oil_supply_impact {impact}/10 discounted by "
                  f"confidence {conf}; coarser than the rubric, which has no "
                  f"barrel figure for this event",
                  ["oil_supply_impact", "confidence"])


def demand_impact(ev: dict[str, Any]) -> dict[str, Any]:
    """Not measurable from this registry, and that is the honest answer.

    Doc 019 lists it, and nothing recorded per event speaks to demand: the
    fields are supply-side throughout (barrels at risk, chokepoints,
    infrastructure, enforcement). Scoring it from severity would be dressing
    a supply number up as a demand one. It returns None so the overall score
    renormalizes over what IS measured, and the gap is visible rather than
    absorbed.
    """
    return _unmeasured(
        "no demand-side field exists in the event registry; doc 019 lists "
        "this dimension but nothing recorded supports it. Deriving it from "
        "severity would relabel a supply measure as a demand one.")


def transportation_risk(ev: dict[str, Any],
                        chokepoint_capacity: dict[str, float]) -> dict[str, Any]:
    """Measured from the chokepoint's own capacity shortfall where there is one."""
    cp = ev.get("chokepoint")
    if cp:
        pct = chokepoint_capacity.get(cp)
        if pct is not None:
            return _score(max(0.0, 100.0 - float(pct)),
                          f"{cp} measured at {pct}% of capacity; shortfall is "
                          f"the transportation risk",
                          ["chokepoint", "chokepoint_status.capacity"])
        return _score(float(ev.get("severity") or 0) * 10.0,
                      f"event names chokepoint {cp} but no capacity reading "
                      f"exists for it; falls back to analyst severity",
                      ["chokepoint", "severity"])
    if ev.get("category") in TRANSPORT_CATEGORIES:
        return _score(float(ev.get("severity") or 0) * 10.0,
                      "chokepoint_disruption with no named chokepoint",
                      ["category", "severity"])
    # A MEASURED zero, not an absence: this event involves no chokepoint.
    return _score(0.0, "no chokepoint involvement recorded for this event — "
                       "a measured zero, not an unmeasured one", ["chokepoint"])


def infrastructure_risk(ev: dict[str, Any]) -> dict[str, Any]:
    cat = ev.get("category")
    sev, conf = ev.get("severity"), float(ev.get("confidence") or 0.0)
    if cat in INFRASTRUCTURE_CATEGORIES:
        if sev is None:
            return _unmeasured("infrastructure event with no severity recorded")
        return _score(float(sev) * 10.0 * conf,
                      f"{cat}, analyst severity {sev}/10 at confidence {conf}",
                      ["category", "severity", "confidence"])
    return _score(0.0, f"category {cat} is not an attack on infrastructure — "
                       f"a measured zero", ["category"])


def political_uncertainty(ev: dict[str, Any]) -> dict[str, Any]:
    """Category and severity, raised when a dated instrument is unverified.

    An instrument whose status nobody has confirmed is uncertainty in the most
    literal sense, and the registry already tracks last_verified for exactly
    that reason.
    """
    cat = ev.get("category")
    sev, conf = ev.get("severity"), float(ev.get("confidence") or 0.0)
    if cat not in POLITICAL_CATEGORIES:
        return _score(0.0, f"category {cat} is not a political event — "
                           f"a measured zero", ["category"])
    if sev is None:
        return _unmeasured("political event with no severity recorded")
    base = float(sev) * 10.0 * conf
    fields = ["category", "severity", "confidence"]
    note = f"{cat}, severity {sev}/10 at confidence {conf}"
    inst = ev.get("instrument") or {}
    if inst:
        fields.append("instrument.status")
        st = inst.get("status")
        if st in ("unknown", "revoked", "expired", "superseded"):
            base = min(100.0, base * 1.25)
            note += (f"; the governing instrument is {st}, which is itself "
                     f"uncertainty (+25%)")
    return _score(base, note, fields)


def volatility_potential(ev: dict[str, Any]) -> dict[str, Any]:
    """Severity, weighted by whether the situation is still open.

    A resolved event of severity 8 is history; an active one is a source of
    further moves. Confidence is NOT applied here on purpose: an event nobody
    is sure about is more volatile, not less, so discounting by confidence
    would point the wrong way.
    """
    sev = ev.get("severity")
    if sev is None:
        return _unmeasured("no severity recorded")
    status = ev.get("status")
    open_mult = 1.0 if status in UNRESOLVED_STATUSES else 0.3
    conf = float(ev.get("confidence") or 0.0)
    # Low confidence RAISES volatility potential, bounded.
    unsure = 1.0 + 0.3 * (1.0 - conf)
    return _score(min(100.0, float(sev) * 10.0 * open_mult * unsure),
                  f"severity {sev}/10, status {status} "
                  f"(x{open_mult} if resolved), uncertainty premium x"
                  f"{unsure:.2f} because low confidence means MORE scope to "
                  f"move, not less",
                  ["severity", "status", "confidence"])


# ------------------------------------------------------------------ roll-up

def score_event(ev: dict[str, Any], rubric_severity: float | None,
                chokepoint_capacity: dict[str, float]) -> dict[str, Any]:
    dims = {
        "supply_risk": supply_risk(ev, rubric_severity),
        "demand_impact": demand_impact(ev),
        "transportation_risk": transportation_risk(ev, chokepoint_capacity),
        "infrastructure_risk": infrastructure_risk(ev),
        "political_uncertainty": political_uncertainty(ev),
        "volatility_potential": volatility_potential(ev),
    }
    measured = {k: v for k, v in dims.items() if v["measured"]}
    unmeasured = sorted(k for k, v in dims.items() if not v["measured"])

    # Renormalize over MEASURED dimensions, so an unmeasurable one cannot drag
    # the overall toward zero.
    wsum = sum(DIMENSION_WEIGHTS[k] for k in measured)
    overall = (sum(DIMENSION_WEIGHTS[k] * measured[k]["score"]
                   for k in measured) / wsum) if wsum else None

    return {
        "id": ev["id"],
        "category": ev.get("category"),
        "status": ev.get("status"),
        "dimensions": dims,
        "overall_severity": None if overall is None else round(overall, 1),
        "dimensions_measured": sorted(measured),
        "dimensions_unmeasured": unmeasured,
        "weight_coverage": round(wsum / sum(
            w for k, w in DIMENSION_WEIGHTS.items() if w > 0), 3) if wsum else 0.0,
        "scored_by_rubric": rubric_severity is not None,
    }


def _chokepoint_capacity(reg: dict[str, Any]) -> dict[str, float]:
    """Latest measured capacity percent per chokepoint."""
    out: dict[str, float] = {}
    for obs in sorted(reg.get("chokepoint_status", []),
                      key=lambda o: str(o.get("observed_date") or "")):
        cp = obs.get("chokepoint")
        pct = obs.get("estimated_shipping_capacity_percent")
        if cp and pct is not None:
            out[cp] = float(pct)
    return out


def build(today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    reg = json.loads(REGISTRY.read_text())
    caps = _chokepoint_capacity(reg)

    # Rubric severities, so supply_risk defers to the measured barrels where
    # they exist. Importing here keeps this module usable if the rubric fails.
    rubric_sev: dict[str, float] = {}
    try:
        from .severity_rubric import score_event as rubric_score
        for ev in reg.get("events", []):
            r = ev.get("rubric")
            if not r:
                continue
            try:
                out = rubric_score(r, today)
            except Exception:                              # noqa: BLE001
                continue
            if out.get("scored"):
                rubric_sev[ev["id"]] = out["severity"]
    except Exception:                                      # noqa: BLE001
        pass

    scored = [score_event(ev, rubric_sev.get(ev["id"]), caps)
              for ev in reg.get("events", [])]
    with_overall = [s for s in scored if s["overall_severity"] is not None]

    return {
        "as_of": today.isoformat(),
        "doc": "019 Impact Scoring",
        "events_total": len(scored),
        "events_with_a_score": len(with_overall),
        "events_without_a_score": [s["id"] for s in scored
                                   if s["overall_severity"] is None],
        "scored_by_rubric": sum(1 for s in scored if s["scored_by_rubric"]),
        "scored_without_rubric": sum(1 for s in scored
                                     if not s["scored_by_rubric"]
                                     and s["overall_severity"] is not None),
        "dimensions": list(DIMENSIONS),
        "dimension_weights": DIMENSION_WEIGHTS,
        "events": sorted(with_overall,
                         key=lambda s: -(s["overall_severity"] or 0))
                  + [s for s in scored if s["overall_severity"] is None],
        "feeds_the_composite": False,
        "relationship_to_risk_score": (
            "ADDITIVE. data/geopolitical_risk.json, the severity rubric and "
            "the composite are unchanged. This publishes alongside them. "
            "Switching the composite onto these dimensions would change the "
            "signal and break the historical series, which is a deliberate "
            "decision, not a side effect of adding scoring."),
        "unmeasured_note": (
            "A dimension with score null is NOT zero. demand_impact is null "
            "for every event because the registry holds no demand-side field; "
            "overall_severity renormalizes over the dimensions that are "
            "measured so the gap neither inflates nor deflates the result."),
    }


def publish(today: date | None = None) -> dict[str, Any]:
    out = build(today)
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        warnings = []
        if out["events_without_a_score"]:
            warnings.append(
                f"{len(out['events_without_a_score'])} event(s) still have no "
                f"score on any dimension: "
                f"{', '.join(out['events_without_a_score'])}")
        warnings.append(
            "demand_impact is unmeasurable from the current registry — doc 019 "
            "lists it and no recorded field supports it.")
        OUTPUT.write_text(json.dumps(
            {"status": "success", "data": out, "warnings": warnings},
            indent=2) + "\n")
    except Exception as exc:                               # noqa: BLE001
        out["write_error"] = f"{type(exc).__name__}: {exc}"
    return out


def main() -> None:
    d = publish()
    print("Geopolitical Impact Scoring — doc 019, seven dimensions")
    print("=" * 72)
    print(f"  {d['events_with_a_score']} of {d['events_total']} events now "
          f"carry a score "
          f"({d['scored_by_rubric']} via the barrels rubric, "
          f"{d['scored_without_rubric']} that the rubric could not see)\n")
    hdr = f"  {'event':<36} {'ovr':>5} {'sup':>5} {'trn':>5} {'inf':>5} {'pol':>5} {'vol':>5}"
    print(hdr); print("  " + "-" * (len(hdr) - 2))
    for s in d["events"]:
        g = lambda k: ("  —  " if s["dimensions"][k]["score"] is None
                       else f"{s['dimensions'][k]['score']:>5.0f}")
        ov = "  —  " if s["overall_severity"] is None else f"{s['overall_severity']:>5.1f}"
        print(f"  {s['id'][:36]:<36} {ov} {g('supply_risk')} "
              f"{g('transportation_risk')} {g('infrastructure_risk')} "
              f"{g('political_uncertainty')} {g('volatility_potential')}")
    print(f"\n  demand_impact: null for every event — {d['unmeasured_note'][:60]}...")
    print(f"  Feeds the composite: {d['feeds_the_composite']}")


if __name__ == "__main__":
    main()
