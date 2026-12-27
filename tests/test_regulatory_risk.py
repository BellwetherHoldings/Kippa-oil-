"""Regulatory was the last risk category with no source behind it.

`overall_risk_score` is 0.6*max + 0.4*mean over the ASSESSED categories, so an
unscored category contributed nothing and a real regulatory risk read here as
no risk at all. That is the unmeasured-reads-as-fine pattern, and regulatory
was the only instance left after the sweep of 2026-12-27.

WHAT THIS SOURCE DOES AND DOES NOT CLAIM. It does not forecast what a
government will decide — nothing available here would support that, and a
number for it would be invention. It measures the narrower thing that actually
bit this platform: a dated instrument can lapse, be revoked or be superseded
without the platform noticing, and every analysis resting on it then rests on
a fiction. The registry's own `instrument` block exists for that reason, and
records the precedent: OFAC Iran General License X ended 45 days EARLIER than
its stated expiry, having been published here as a live countdown for five
days.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

import src.intelligence.geopolitical.regulatory as reg

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------- the category is covered

def test_nothing_is_permanently_uncovered_any_more():
    from src.engines.risk.engine import BASE_UNCOVERED_CATEGORIES
    assert BASE_UNCOVERED_CATEGORIES == []


def test_the_assessment_has_the_shape_the_engine_consumes():
    a = reg.assess()
    assert a is not None, "the registry has instrument blocks; expected an assessment"
    for f in ("category", "probability", "impact", "score", "basis",
              "mitigation"):
        assert f in a, f"missing {f}"
    assert a["category"] == "regulatory"
    assert 0.0 <= a["probability"] <= 1.0
    assert 0.0 <= a["impact"] <= 1.0
    assert a["score"] == pytest.approx(100 * a["probability"] * a["impact"],
                                       abs=0.2)


def test_no_instruments_means_the_category_goes_back_to_uncovered(monkeypatch):
    """Absent must stay absent. Returning a confident zero here would be the
    exact defect this work removed."""
    monkeypatch.setattr(reg, "_instruments", lambda today: [])
    monkeypatch.setattr(reg, "_quota_state", lambda today: {"available": False})
    assert reg.assess() is None


# ------------------------------------- probability semantics are declared

def test_probability_is_labelled_as_coverage_not_a_forecast():
    """The first version multiplied coverage 1.0 by raw materiality 0.7,
    scoring 70 and making regulatory the platform's TOP risk — above an active
    chokepoint closure. Unverified is not wrong."""
    a = reg.assess()
    assert "COVERAGE" in a["probability_semantics"]
    assert "not an event forecast" in a["probability_semantics"]


def test_impact_separates_materiality_from_the_chance_of_being_wrong():
    a = reg.assess()
    d = a["impact_derivation"]
    # impact is published ROUNDED, so that the published score ties out from
    # the published probability and impact. Compare to the rounding, not to
    # full precision.
    assert d["impact"] == pytest.approx(
        d["materiality"] * d["p_status_wrong_given_unverified"], abs=0.005)
    assert "n=" in d["basis"] and "establishes no rate" in d["basis"]


def test_the_tiny_sample_is_disclosed_everywhere_it_is_used():
    a = reg.assess()
    assert "far too few to be a rate" in a["basis"]
    assert "establishes no rate" in a["impact_derivation"]["basis"]


def test_it_does_not_claim_to_forecast_regulatory_action():
    a = reg.assess()
    assert "does NOT" in a["measurement"] and "forecast" in a["measurement"]


# ------------------------------------------------- the measurement itself

def test_verification_age_drives_the_unverified_count():
    today = date.today()
    insts = reg._instruments(today)
    assert insts, "expected instrument blocks in the registry"
    for i in insts:
        age = i["verification_age_days"]
        if age is None:
            assert i["status_unknown"] is True
        else:
            assert i["status_is_current"] is (age <= reg.VERIFIED_FRESH_DAYS)
            assert i["status_unknown"] is (age >= reg.VERIFIED_STALE_DAYS)


def test_re_verifying_everything_today_drops_the_risk_to_zero(monkeypatch):
    """The mitigation must actually mitigate — otherwise the score is just a
    number that never moves."""
    today = date.today()
    fresh = [dict(i, last_verified=today.isoformat(), verification_age_days=0,
                  status_is_current=True, status_unknown=False)
             for i in reg._instruments(today)]
    monkeypatch.setattr(reg, "_instruments", lambda t: fresh)
    monkeypatch.setattr(reg, "_quota_state", lambda t: {
        "available": True, "last_confirmed": today.isoformat(),
        "confirmation_age_days": 0, "stale": False,
        "applies_to_month": "2026-12"})
    a = reg.assess()
    assert a["probability"] == 0.0 and a["score"] == 0.0


def test_an_early_termination_is_recorded_as_precedent():
    """The registry's own record of the failure this exists to prevent."""
    insts = reg._instruments(date.today())
    early = [i for i in insts if i["ended_early"]]
    assert early, "expected the General License X precedent in the registry"
    assert early[0]["days_early"] == 45


def test_an_open_ended_instrument_raises_materiality():
    today = date.today()
    base = reg._instruments(today)
    assert any(i["open_ended"] for i in base), "expected the UAE trade measure"
    closed = [dict(i, open_ended=False) for i in base]
    import contextlib
    with contextlib.ExitStack() as st:
        mp = pytest.MonkeyPatch(); st.callback(mp.undo)
        mp.setattr(reg, "_instruments", lambda t: closed)
        lower = reg.assess()["impact_derivation"]["materiality"]
    assert reg.assess()["impact_derivation"]["materiality"] > lower


# ------------------------------------------------------- engine integration

def test_the_published_artifact_is_complete_and_consistent():
    p = ROOT / "data" / "risk_assessment.json"
    if not p.exists():
        pytest.skip("risk artifact absent")
    d = json.loads(p.read_text())["data"]
    assert d["categories_declared"] == (
        d["categories_assessed"] + len(d["categories_not_covered"]))
    if not d["categories_not_covered"]:
        assert d["complete"] is True and d["category_coverage"] == 1.0
        assert "not assessed" not in d["risk_level_qualified"]


# NOTE: "a broken regulatory source must not break the engine" is tested in
# tests/test_wave2.py::test_risk_reports_uncovered_categories, which uses this
# repo's standard artifact fixture. A version here depended on whatever
# artifacts happened to be on disk and failed for want of them rather than for
# the behaviour under test, so it was removed rather than duplicated badly.
