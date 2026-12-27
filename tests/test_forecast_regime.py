"""The forecast has no geopolitical term, and must say so structurally.

WHAT WAS ASKED FOR AND WHY IT WAS NOT BUILT. The obvious fix for the
regime-blindness warning is to regress forward returns on the platform's own
geopolitical risk score. That was tried and measured before anything was
written:

    usable weeks with any geo value   14 of 802  (1.7%)
    weeks with no geo value          788 of 802 (98.3%)
    distinct values of the regressor  3
    observations before the crisis    0
    fitted coefficient               -0.02592  (se 0.04370, t -0.59, dof 9)

A coefficient identified by 14 overlapping weeks inside a single episode,
from three distinct values, with no pre-crisis variation, is a fitted
artifact — and since the live forecast sits inside that same episode,
including it would be fitting the thing it claims to predict. It would have
looked exactly like regime awareness on the screen.

So the model stays a fundamentals baseline. What changed is that the
limitation is now structural rather than a sentence in a warnings array, and
the size of the blind spot is quantified from the scenario simulation, which
is regime-specific where the regression is not.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def forecast():
    p = ROOT / "data" / "price_forecast.json"
    if not p.exists():
        pytest.skip("forecast artifact absent")
    return json.loads(p.read_text())


# ------------------------------------------------- no fabricated coefficient

def test_no_geopolitical_coefficient_was_added():
    """The defect was a missing term. Inventing one is worse than lacking it."""
    from src.engines.forecast.engine import FEATURES
    for f in FEATURES:
        assert "geo" not in f.lower() and "risk" not in f.lower(), (
            f"feature {f!r} looks like a geopolitical regressor; it is not "
            f"estimable from 14 weeks of one episode"
        )


def test_the_non_estimability_is_recorded_with_its_numbers(forecast):
    """So nobody rediscovers this, or quietly adds the fake version."""
    d = forecast["data"]["model"]["geopolitical_feature"]
    assert d["estimable"] is False
    assert d["usable_weeks"] < 0.05 * d["total_weeks"], (
        "if coverage ever becomes substantial, re-run the estimability check "
        "rather than trusting this stored verdict")
    assert d["observations_before_crisis"] == 0
    assert abs(d["t_statistic"]) < 2.0, (
        "a stored verdict of 'not estimable' must be consistent with the "
        "stored t-statistic")
    assert d["distinct_values"] <= 5
    assert d["conclusion"]


# ------------------------------------------- the limitation is structural

def test_regime_blindness_is_a_field_not_only_a_sentence(forecast):
    """A downstream consumer must be able to branch on this without parsing
    English out of a warnings array."""
    assert forecast["data"]["regime_aware"] is False
    assert "no geopolitical term" in forecast["data"]["model"]["type"]


def test_the_warning_still_says_it_in_words_too(forecast):
    joined = " ".join(forecast.get("warnings", []))
    assert "WITHOUT a geopolitical" in joined
    assert "not estimable" in joined, (
        "the warning must record that the alternative was tried, not just "
        "that the feature is absent")


# --------------------------------------------- the blind spot is quantified

def test_the_interval_gap_is_measured_against_the_scenarios(forecast):
    rc = forecast["data"].get("regime_context")
    if rc is None:
        pytest.skip("simulation artifact absent this run")
    assert rc["basis"].endswith("NOT this regression")
    lo, hi = rc["regression_interval_95"]
    s_lo, s_hi = rc["scenario_span_95"]
    assert s_hi >= hi, "scenario span should reach at least the regression top"
    assert rc["upside_not_covered_usd"] == pytest.approx(max(0.0, s_hi - hi), abs=0.02)
    assert rc["downside_not_covered_usd"] == pytest.approx(max(0.0, lo - s_lo), abs=0.02)


def test_the_union_comparison_does_not_stand_alone(forecast):
    """Comparing a four-scenario union against one interval overstates the
    gap. The baseline-only comparison must be published beside it, and must
    admit that it still flatters the regression (90% vs 95% coverage)."""
    rc = forecast["data"].get("regime_context")
    if rc is None:
        pytest.skip("simulation artifact absent this run")
    fair = rc.get("baseline_comparison")
    if fair is None:
        pytest.skip("baseline scenario absent")
    assert fair["ratio"] is not None and fair["ratio"] > 0
    assert "caveat" in fair and "flattered" in fair["caveat"]


def test_a_missing_simulation_does_not_break_the_forecast():
    """Regime context is an addition, not a dependency."""
    from src.engines.forecast.engine import _regime_context
    assert _regime_context(None, [50.0, 100.0]) is None
    assert _regime_context({"status": "success", "data": {"scenarios": []}},
                           [50.0, 100.0]) is None


def test_regime_context_is_never_mistaken_for_a_forecast(forecast):
    rc = forecast["data"].get("regime_context")
    if rc is None:
        pytest.skip("simulation artifact absent this run")
    for key in ("point_forecast", "expected_return", "expected_return_4w"):
        assert key not in rc, (
            f"regime_context must not carry {key}; it sizes the blind spot, "
            f"it does not fill it"
        )
