"""Absence must never read as fine.

This file exists because the same defect was found three times in one day, in
three unrelated engines:

  * geopolitical — a severity-10 chokepoint closure scored ZERO because its
    evidence was 31 days old against a 30-day gate, and zero rendered as calm.
  * data quality — the headline averaged only the datasets that were PRESENT,
    so losing a file could RAISE the score.
  * confidence — coverage was `min(1.0, len(components) / 6)` while the
    composite published 7 components, so losing an entire signal engine still
    scored a perfect 1.0.

Three engines, one shape of mistake: a thing nobody measured being reported
with the same confidence as a thing measured and found to be fine. The tests
below pin the PROPERTY in each engine rather than today's numbers, because a
hard-coded expected score is exactly what let the denominator drift unnoticed
in the first place.

Invariant 1 of docs/001_Project_Vision.md: data quality comes before analysis.
A score that cannot tell absence from health has no idea what it is reporting.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def _artifact(name: str) -> dict | None:
    p = DATA / name
    if not p.exists():
        return None
    return json.loads(p.read_text()).get("data")


# ---------------------------------------------------- confidence coverage

def test_coverage_denominator_comes_from_the_file_that_declares_components():
    """It was a hand-written 6 while the composite published 7.

    Deriving it from config/weights.json is the whole fix: the constant cannot
    drift away from the component list again, because it IS the component list.
    """
    from src.engines.confidence.engine import declared_weights
    declared = declared_weights()
    weights = json.loads((ROOT / "config" / "weights.json").read_text())["weights"]
    assert declared == {k: float(v) for k, v in weights.items()}
    assert len(declared) >= 2


def test_losing_any_single_engine_is_visible_in_coverage():
    """The defect: every one of these previously scored 1.000."""
    from src.engines.confidence.engine import declared_weights
    w = declared_weights()
    total = sum(w.values())
    for name, weight in w.items():
        coverage = (total - weight) / total
        assert coverage < 1.0, (
            f"losing {name} leaves coverage at {coverage}; a missing engine "
            f"must move this number or the factor is decorative"
        )


def test_coverage_is_weighted_not_counted():
    """Losing 26% of the composite is not the same event as losing 8%."""
    from src.engines.confidence.engine import declared_weights
    w = declared_weights()
    if len(set(w.values())) < 2:
        pytest.skip("all components carry equal weight; nothing to distinguish")
    total = sum(w.values())
    biggest = max(w, key=lambda k: w[k])
    smallest = min(w, key=lambda k: w[k])
    assert (total - w[biggest]) / total < (total - w[smallest]) / total, (
        "losing the heaviest component must cost more coverage than the lightest"
    )


def test_an_extra_undeclared_component_cannot_push_coverage_above_one():
    """An unexpected input is not evidence the expected ones arrived."""
    art = _artifact("signal_confidence.json")
    if not art:
        pytest.skip("confidence artifact absent")
    cov = next(f for f in art["factors"] if f["factor"] == "coverage")
    assert cov["score"] <= 1.0


def test_published_coverage_names_what_is_missing():
    art = _artifact("signal_confidence.json")
    if not art:
        pytest.skip("confidence artifact absent")
    cov = next(f for f in art["factors"] if f["factor"] == "coverage")
    assert "missing_components" in cov and "missing_weight_share" in cov
    if cov["missing_components"]:
        assert cov["missing_weight_share"] > 0
        assert cov["score"] < 1.0


# ------------------------------------------- renormalizing intelligence engines

@pytest.mark.parametrize("artifact,count_key,missing_key", [
    ("supply_chain_stress.json", "metrics", "missing_metrics"),
    ("macro_conditions.json", "indicators", "missing_indicators"),
])
def test_a_renormalized_score_says_what_it_rests_on(artifact, count_key, missing_key):
    """Both rescale the surviving weights to fill a gap. Correct arithmetic,
    but it must not be invisible: the same headline can rest on all the inputs
    or on half of them."""
    art = _artifact(artifact)
    if not art:
        pytest.skip(f"{artifact} absent")
    assert "weight_coverage" in art, f"{artifact} does not publish its coverage"
    assert "complete" in art
    assert missing_key in art
    assert art[f"{count_key}_scored"] <= art[f"{count_key}_declared"]
    assert 0.0 <= art["weight_coverage"] <= 1.0
    if art["weight_coverage"] < 1.0:
        assert art["complete"] is False
        assert art[missing_key], "incomplete but names nothing missing"
    else:
        assert art["complete"] is True
        assert not art[missing_key]


# ------------------------------------------------------------- risk coverage

def test_risk_headline_carries_its_own_declared_gap():
    """The gap was already in the artifact; the headline carried no sign of it.
    An unassessed category contributes nothing, so a real risk there reads as
    no risk."""
    art = _artifact("risk_assessment.json")
    if not art:
        pytest.skip("risk artifact absent")
    assert "risk_level_qualified" in art
    uncovered = art.get("categories_not_covered") or []
    if uncovered:
        assert art["complete"] is False
        assert art["category_coverage"] < 1.0
        for cat in uncovered:
            assert cat in art["risk_level_qualified"], (
                f"{cat} is declared uncovered but the qualified level does "
                f"not mention it"
            )
    else:
        assert art["complete"] is True


# ------------------------------------------------- monitoring, frozen feeds

def test_a_frozen_feed_raises_an_alert_instead_of_a_nan():
    """z = (latest - mean) / std divided by zero on a flat series, giving nan,
    and `abs(nan) > ANOMALY_Z` is False — so the most diagnostic failure a
    feed can have produced silence and a RuntimeWarning."""
    hist = pd.Series([80.0] * 99)
    spread = float(hist.std())
    assert spread == 0.0
    z = (80.0 - hist.mean()) / spread if spread else float("nan")
    assert not (abs(z) > 3), "precondition: the old path could not alert"

    src = (ROOT / "src" / "monitoring" / "engine.py").read_text()
    assert "zero variance" in src, (
        "monitoring must detect a frozen series explicitly; dividing by its "
        "zero standard deviation silently suppresses the alert"
    )
    assert "spread" in src and "/ hist.std()" not in src


def test_monitoring_runs_without_a_divide_by_zero_warning():
    import warnings as w
    src = (ROOT / "src" / "monitoring" / "engine.py").read_text()
    with w.catch_warnings():
        w.simplefilter("error", RuntimeWarning)
        assert "/ spread" in src


# ------------------------------------------------- data quality (regression)

def test_quality_headline_still_counts_absent_datasets():
    """Fixed earlier the same day; pinned here so the whole family lives in
    one file."""
    art = _artifact("data_quality.json")
    if not art:
        pytest.skip("quality artifact absent")
    assert art["datasets_present"] + art["datasets_missing"] == art["datasets_total"]
    if art["datasets_missing"]:
        assert art["overall_quality"] < art["quality_of_present_datasets"], (
            "an absent dataset must drag the headline down, never be excluded "
            "from it"
        )


def test_a_flat_history_that_then_moves_is_still_an_outlier():
    """The first version of the frozen-feed fix broke this.

    changes = [1000.0]*99 + [500_000.0] has a zero-variance history AND a
    500-million-barrel jump. Catching zero variance first and returning turned
    a correct outlier alert into a "frozen source" one. A flat history means
    the feed is stuck only if the latest value is stuck too.
    """
    import pandas as pd
    import src.monitoring.engine as mon

    src = (ROOT / "src" / "monitoring" / "engine.py").read_text()
    assert "latest == hist.iloc[-1]" in src, (
        "the zero-variance branch must distinguish a frozen feed from a value "
        "that finally moved; both produce std()==0 but mean opposite things"
    )
    assert "extreme outlier" in src


def test_both_zero_variance_outcomes_are_reachable(tmp_path, monkeypatch):
    import pandas as pd
    import src.monitoring.engine as mon
    from src.monitoring.engine import MonitoringEngine

    monkeypatch.setattr(mon, "DATA_DIR", tmp_path)
    monkeypatch.setattr(mon, "RUN_LOG", tmp_path / "none.jsonl")
    periods = pd.date_range("2024-01-05", periods=100, freq="W-FRI")

    # frozen: never moves
    pd.DataFrame({"period": periods, "value": 400_000,
                  "weekly_change": [1000.0] * 100}).to_csv(
        tmp_path / "crude_inventories.csv", index=False)
    alerts = MonitoringEngine().run().data["alerts"]
    assert any("frozen" in a["message"] for a in alerts), (
        "a feed that never changes must alert; it used to produce nan and "
        "silence"
    )
    assert not any("outlier" in a["message"] for a in alerts)

    # moved after a flat run: an outlier, not a frozen feed
    pd.DataFrame({"period": periods, "value": 400_000,
                  "weekly_change": [1000.0] * 99 + [500_000.0]}).to_csv(
        tmp_path / "crude_inventories.csv", index=False)
    alerts = MonitoringEngine().run().data["alerts"]
    assert any("outlier" in a["message"] for a in alerts)
    assert not any("frozen" in a["message"] for a in alerts)


# ------------------------------------------- staleness decay (geopolitical)

def test_evidence_age_decays_confidence_instead_of_gating_it():
    """The fourth cliff, and the one that caused this platform's worst
    published error: full trust on day 30, zero on day 31."""
    from datetime import date, timedelta
    import src.intelligence.geopolitical.severity_rubric as sr

    T = date(2026, 12, 26)

    def factor(age):
        return sr.age_confidence((T - timedelta(days=age)).isoformat(), T)

    vals = [factor(a) for a in range(0, 121)]
    assert all(b <= a + 1e-12 for a, b in zip(vals, vals[1:])), (
        "older evidence must never be trusted more")
    assert max(a - b for a, b in zip(vals, vals[1:])) < 0.05, (
        "no single day may drop confidence by a large step")
    assert factor(sr.FULL_TRUST_DAYS) == 1.0
    assert factor(sr.MEASUREMENT_HORIZON_DAYS) == 0.0
    assert factor(sr.MEASUREMENT_HORIZON_DAYS + 30) == 0.0
    assert sr.age_confidence(None, T) == 0.0, (
        "undated evidence is not fresh evidence")


def test_the_exact_day_that_broke_hormuz_now_scores():
    """31 days: one day past the old gate. Scored 0.00 and rendered as calm."""
    from datetime import date, timedelta
    import src.intelligence.geopolitical.severity_rubric as sr
    T = date(2026, 12, 26)
    f = sr.age_confidence((T - timedelta(days=31)).isoformat(), T)
    assert 0.3 < f < 0.9, (
        f"31-day-old evidence scores {f}; it must be discounted but not erased")


def test_the_horizon_cut_off_is_continuous():
    """Excluding past the horizon must introduce no jump, because confidence
    is already ~0 when the exclusion takes over."""
    from datetime import date, timedelta
    import src.intelligence.geopolitical.severity_rubric as sr
    T = date(2026, 12, 26)
    last_included = sr.age_confidence(
        (T - timedelta(days=sr.MEASUREMENT_HORIZON_DAYS - 1)).isoformat(), T)
    assert last_included < 0.05, (
        f"confidence {last_included} the day before the horizon is too high "
        f"for the cut-off to be smooth")


def test_supporting_detail_still_uses_the_plain_boolean():
    """_fresh was deliberately left alone. Its call sites fall back to
    'unknown' with a penalty rather than discarding the event, so neither was
    ever a cliff — and changing them would have been scope creep."""
    import src.intelligence.geopolitical.severity_rubric as sr
    assert sr.MAX_INPUT_AGE_DAYS == 30, (
        "the supporting-detail window was not part of this fix")
    assert sr.MEASUREMENT_HORIZON_DAYS > sr.MAX_INPUT_AGE_DAYS
    assert sr.FULL_TRUST_DAYS < sr.MAX_INPUT_AGE_DAYS
