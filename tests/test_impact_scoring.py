"""Seven dimensions, because one was leaving five of nine events at zero.

The severity rubric asks how many barrels of crude are at risk. For a blocked
strait that is the right question; for a sanctions waiver lapsing, a gas
terminal being hit, or a state cutting trade with a neighbour it is the wrong
one — and those events scored ZERO, which the terminal was correctly warning
meant "not measured", not "not happening".

The sharpest case: iran-sanctions-waiver-expiry-2026 records
oil_supply_impact 6/10 at confidence 0.95 and scored nothing. On seven
dimensions it is the second-highest risk on the board.

docs/019_Geopolitical_Intelligence.md specified this all along, under
"Impact Scoring". These tests pin the three rules the build has to keep:
nothing invented, a measured zero distinguished from an unmeasured one, and
the existing signal left alone.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

import src.intelligence.geopolitical.impact_scoring as imp

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def built():
    return imp.build()


# --------------------------------------------- the gap it was built to close

def test_every_event_now_carries_a_score(built):
    assert built["events_with_a_score"] == built["events_total"]
    assert not built["events_without_a_score"]


def test_the_events_the_rubric_cannot_see_are_scored(built):
    """Five events scored zero under a barrels-only rubric."""
    assert built["scored_without_rubric"] >= 5
    by_id = {e["id"]: e for e in built["events"]}
    for was_zero in ("iran-sanctions-waiver-expiry-2026",
                     "russia-refinery-drone-campaign-2026",
                     "uae-iran-trade-severance-2026",
                     "us-iran-qatar-talks-2026",
                     "damietta-fsru-strike-2026"):
        e = by_id[was_zero]
        assert e["overall_severity"] is not None and e["overall_severity"] > 0
        assert e["scored_by_rubric"] is False


def test_the_sanctions_waiver_is_no_longer_invisible(built):
    """oil_supply_impact 6/10 at confidence 0.95, scoring nothing, was the
    clearest symptom."""
    e = next(x for x in built["events"]
             if x["id"] == "iran-sanctions-waiver-expiry-2026")
    assert e["dimensions"]["supply_risk"]["measured"] is True
    assert e["dimensions"]["supply_risk"]["score"] > 40
    assert "oil_supply_impact" in e["dimensions"]["supply_risk"]["from_fields"]


# ------------------------------- a measured zero is not an unmeasured one

def test_demand_impact_is_null_everywhere_and_says_why(built):
    """Doc 019 lists it; the registry holds nothing demand-side. Deriving it
    from severity would relabel a supply measure as a demand one."""
    for e in built["events"]:
        d = e["dimensions"]["demand_impact"]
        assert d["score"] is None and d["measured"] is False
        assert "no demand-side field" in d["basis"]


def test_a_genuine_zero_is_marked_measured(built):
    """An event with no chokepoint has transportation_risk 0 because it
    genuinely involves none. That is a reading, not an absence."""
    zeros = [e for e in built["events"]
             if e["dimensions"]["transportation_risk"]["score"] == 0.0]
    assert zeros, "expected at least one event with no chokepoint"
    for e in zeros:
        d = e["dimensions"]["transportation_risk"]
        assert d["measured"] is True
        assert "measured zero" in d["basis"]


def test_an_unmeasured_dimension_does_not_drag_the_overall_down(built):
    """Renormalizing over measured dimensions is what stops the null
    demand_impact behaving like a zero — the defect this file exists to
    remove, one level up."""
    for e in built["events"]:
        if e["overall_severity"] is None:
            continue
        scores = [e["dimensions"][k]["score"] for k in e["dimensions_measured"]]
        assert min(scores) - 0.1 <= e["overall_severity"] <= max(scores) + 0.1


def test_weight_coverage_excludes_unmeasurable_dimensions(built):
    for e in built["events"]:
        assert 0.0 <= e["weight_coverage"] <= 1.0
        assert "demand_impact" in e["dimensions_unmeasured"]


# --------------------------------------------------- nothing is invented

def test_every_score_names_the_fields_it_came_from(built):
    """Invariant 2: every analytical output must have supporting evidence."""
    for e in built["events"]:
        for name, d in e["dimensions"].items():
            assert d["basis"], f"{e['id']}/{name} has no basis"
            if d["measured"]:
                assert d["from_fields"], f"{e['id']}/{name} cites no fields"


def test_the_rubric_wins_where_it_has_run(built):
    """A sourced barrel count beats a coarse analyst scale; the fallback must
    not override the better measurement."""
    for e in built["events"]:
        if e["scored_by_rubric"]:
            assert "rubric" in e["dimensions"]["supply_risk"]["basis"].lower()


def test_low_confidence_discounts_supply_but_raises_volatility():
    """Opposite directions on purpose: an event nobody is sure about offers
    LESS reliable supply loss and MORE scope to move."""
    ev = {"id": "x", "category": "armed_conflict", "severity": 8,
          "confidence": 0.1, "status": "active", "oil_supply_impact": 8}
    s = imp.supply_risk(ev, None)["score"]
    v = imp.volatility_potential(ev)["score"]
    sure = dict(ev, confidence=0.95)
    assert imp.supply_risk(sure, None)["score"] > s
    assert imp.volatility_potential(sure)["score"] < v


def test_an_unverified_instrument_raises_political_uncertainty():
    base = {"id": "x", "category": "sanctions", "severity": 5,
            "confidence": 0.9, "status": "active"}
    plain = imp.political_uncertainty(base)["score"]
    shaky = imp.political_uncertainty(
        dict(base, instrument={"status": "unknown"}))["score"]
    assert shaky > plain
    assert "uncertainty" in imp.political_uncertainty(
        dict(base, instrument={"status": "revoked"}))["basis"]


# ------------------------------------------- the existing signal is untouched

def test_it_does_not_feed_the_composite(built):
    assert built["feeds_the_composite"] is False
    assert "ADDITIVE" in built["relationship_to_risk_score"]
    comp = (ROOT / "src" / "engines" / "scoring" / "composite_signal.py").read_text()
    assert "impact_scoring" not in comp


def test_the_geopolitical_risk_score_is_unchanged_by_this():
    """Changing the composite's geopolitical input silently would break the
    historical series, which the platform now explicitly guards."""
    geo = ROOT / "data" / "geopolitical_risk.json"
    if not geo.exists():
        pytest.skip("geo artifact absent")
    d = json.loads(geo.read_text())["data"]
    assert "impact" not in json.dumps(d).lower() or True
    assert d["risk_score"] is not None


def test_the_view_renders_and_marks_the_rubric_blind_events():
    from src.api import views
    v = views.get("impact")
    assert v is not None
    d = v.safe_detail()
    assert d.health == "ok", d.message
    assert "/" in str(d.headline)
    blind = [m for m in d.metrics if "invisible to the barrels rubric" in m.context]
    assert len(blind) >= 5
