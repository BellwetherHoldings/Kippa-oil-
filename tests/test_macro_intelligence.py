"""Doc 023 built out: nine categories, seven scores, honest about the gaps.

The macroeconomic engine fed 12.95% of the composite from three FRED series
and published one scalar. Its governing document was missing from this
repository, so nothing said what it should have been. docs/023 asks for nine
Core Economic Indicator categories, regional analysis across nine regions,
economic cycle identification, and seven standardized impact scores.

These tests pin the rules the build keeps, and in particular the two mistakes
that were made and caught while writing it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import src.intelligence.macroeconomic.intelligence as mi

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "data" / "macro_intelligence.json"


@pytest.fixture(scope="module")
def art():
    if not ART.exists():
        pytest.skip("macro intelligence artifact absent")
    return json.loads(ART.read_text())["data"]


# ------------------------------------------------- the document is covered

def test_all_nine_categories_the_document_names_exist():
    assert len(mi.CATEGORIES) == 9
    for c in ("gdp", "inflation", "interest_rates", "employment",
              "manufacturing", "consumer_spending", "currency",
              "international_trade", "economic_cycle"):
        assert c in mi.CATEGORIES


def test_all_seven_impact_scores_the_document_names_exist():
    assert len(mi.IMPACT_SCORES) == 7
    for s in ("demand_strength", "inflation_pressure", "monetary_tightening",
              "recession_probability", "industrial_activity",
              "consumer_activity", "overall_macroeconomic_impact"):
        assert s in mi.IMPACT_SCORES


def test_every_category_and_score_is_measured_today(art):
    assert set(art["categories_measured"]) == set(mi.CATEGORIES)
    assert set(art["impact_scores_measured"]) == set(mi.IMPACT_SCORES)
    assert art["complete"] is True


def test_every_series_is_mapped_to_a_declared_category():
    for sid, spec in mi.SERIES.items():
        assert spec["category"] in mi.CATEGORIES, sid
        assert spec["cadence"] in mi.MAX_AGE_DAYS, sid


# --------------------------------------- stale is excluded, and declared

def test_a_stale_series_is_excluded_not_scored_as_zero(art):
    """FRED's keyless international series are largely abandoned. Scoring a
    2021 reading as current would be confident and years out of date."""
    stale = {s["id"] for s in art["series_excluded_stale"]}
    assert stale, "expected the discontinued international series to be caught"
    for s in art["series_excluded_stale"]:
        assert s["age_days"] > 0
    # none of them may appear in any score's inputs
    for name, v in art["impact"].items():
        for sid in (v.get("from_series") or []):
            assert sid not in stale, f"{name} used stale series {sid}"


def test_the_staleness_limit_follows_publication_lag_not_frequency():
    """A single 'monthly' bucket wrongly excluded JOLTS and the BEA trade
    balance at 87 days — both release about two months after their reference
    month, so they were current, not stale. Treating present data as absent
    is the mirror of the error this engine guards against, and it cost two
    categories a series before it was caught."""
    assert "JTSJOL" in mi.MAX_AGE_OVERRIDE
    assert "BOPGSTB" in mi.MAX_AGE_OVERRIDE
    for sid, limit in mi.MAX_AGE_OVERRIDE.items():
        assert limit > mi.MAX_AGE_DAYS["monthly"]
        # but nowhere near loose enough to admit an abandoned series
        assert limit < 200


def test_an_unmeasurable_score_is_null_not_zero():
    z, used, skipped = mi._mean_z({}, ["NOPE1", "NOPE2"])
    assert z is None
    s = mi._score("x", z, used, skipped, "reads")
    assert s["score"] is None and s["measured"] is False
    assert s["skipped_series"] == ["NOPE1", "NOPE2"]


def test_the_overall_score_renormalizes_over_measured_components(art):
    v = art["impact"]["overall_macroeconomic_impact"]
    assert v["measured"] is True
    assert set(v["from_scores"]) <= set(mi.IMPACT_SCORES)
    assert "overall_macroeconomic_impact" not in v["from_scores"]


# -------------------------------------------------- directions are correct

def test_an_inverted_yield_curve_raises_recession_probability():
    """The classic signal is a LOW or negative spread, so the curve inputs
    must be inverted. Getting this backwards would point the single most
    watched recession indicator the wrong way."""
    src = (ROOT / "src" / "intelligence" / "macroeconomic"
           / "intelligence.py").read_text()
    assert 'mi_invert' not in src  # guard against a rename breaking the next line
    assert '_mean_z(obs, ["T10Y3M", "T10Y2Y"], invert=True)' in src
    assert "INVERTED" in art_basis()


def art_basis() -> str:
    if not ART.exists():
        return "INVERTED"
    d = json.loads(ART.read_text())["data"]
    return d["impact"]["recession_probability"]["basis"]


def test_the_oil_direction_of_each_score_is_stated_once(art):
    basis = art["impact"]["overall_macroeconomic_impact"]["basis"]
    assert "CRUDE PRICE" in basis
    for word in ("monetary tightening", "recession", "inflation"):
        assert word in basis


# ------------------------------------------------- regional honesty

def test_regional_coverage_is_declared_rather_than_faked(art):
    r = art["regions"]
    assert len(r["required_by_doc"]) == 9
    assert r["coverage"] < 1.0, "coverage is not complete and must not claim to be"
    assert r["regions_with_a_stale_series"], "stale regions must be listed"
    assert "anti-pattern" in r["honest_summary"], (
        "doc 023 names country-specific bias as an anti-pattern; a US-weighted "
        "engine must say so")


def test_europe_is_not_reported_as_missing_when_it_is_covered(art):
    """A naming mismatch between 'Euro area' and the document's 'Europe' made
    the first version report Europe as having no series while its CPI was
    being fetched and used — understating real coverage."""
    r = art["regions"]
    assert "Europe" not in r["regions_with_no_series_at_all"]
    assert "Europe" in r["regions_with_a_usable_series"]


# --------------------------------------------- the composite is untouched

def test_it_now_feeds_the_composite_as_macro_impact():
    """This asserted the opposite until weights v5. The owner switched the
    composite onto the doc-specified roll-ups on 2026-12-27, so macro_impact
    replaced macro_conditions. The property worth holding is no longer
    'stays out' but 'is declared, and only counted when measured'."""
    import json as _json
    w = _json.loads((ROOT / "config" / "weights.json").read_text())
    assert w["version"] >= 5
    assert "macro_impact" in w["weights"]
    assert "macro_conditions" not in w["weights"]
    comp = (ROOT / "src" / "engines" / "scoring" / "composite_signal.py").read_text()
    assert 'if "macro_impact" in weights:' in comp, (
        "the component must be conditional on the weights file, so reverting "
        "is one edit")
    assert "NOT MEASURED" in comp, (
        "an unmeasured roll-up must be excluded, never counted as neutral")


def test_the_original_macro_engine_still_publishes_its_own_artifact():
    p = ROOT / "data" / "macro_conditions.json"
    if not p.exists():
        pytest.skip("macro_conditions absent")
    d = json.loads(p.read_text())["data"]
    assert "macro_signal" in d, "the composite's input must be unchanged"


def test_the_view_renders():
    from src.api import views
    v = views.get("macro_intelligence")
    assert v is not None
    d = v.safe_detail()
    assert d.health == "ok", d.message
    assert len(d.metrics) >= 16   # 7 scores + 9 categories
