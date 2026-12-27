"""Docs 020 and 021 Impact Scoring, completing all four intelligence systems.

Each engine published ONE number. Doc 020 asks for seven scores and doc 021
for seven more, and in both cases the single number hides something specific:

  Supply chain stress 62.7 cannot say WHERE the strain is. Refineries pinned
  at the top of their 3-year range and an SPR at the bottom of its own are
  very different problems that average to the same figure.

  Sentiment -0.88 forces bullish and bearish onto one axis, so a market
  crowded on BOTH sides — which is what precedes violent unwinds — reads the
  same as a quiet one.

Same four rules as the geopolitical and macroeconomic builds.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import src.intelligence.market_sentiment.impact as si
import src.intelligence.supply_chain.impact as sc

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def supply():
    return sc.build()


@pytest.fixture(scope="module")
def sent():
    return si.build()


# ------------------------------------------------- the documents are covered

def test_supply_declares_the_seven_scores_doc_020_names():
    for k in ("supply_availability", "transportation_efficiency",
              "infrastructure_resilience", "inventory_pressure",
              "delivery_delays", "market_impact", "operational_severity"):
        assert k in sc.SCORES
    assert len(sc.SCORES) == 7


def test_sentiment_declares_the_seven_scores_doc_021_names():
    for k in ("bullish_sentiment", "bearish_sentiment", "market_uncertainty",
              "institutional_confidence", "news_momentum",
              "narrative_strength", "overall_market_sentiment"):
        assert k in si.SCORES
    assert len(si.SCORES) == 7


def test_supply_scores_all_seven_today(supply):
    assert supply["complete"] is True, supply["scores_measured"]


def test_every_score_names_its_sources(supply, sent):
    for d in (supply, sent):
        for name, v in d["scores"].items():
            assert v["basis"], f"{name} has no basis"
            if v["measured"]:
                assert v["from_sources"], f"{name} cites no source"
                assert 0.0 <= v["score"] <= 100.0, name


# --------------------------------------- the inversions are deliberate

def test_high_refinery_utilization_is_LOW_resilience(supply):
    """Running flat out means no slack to absorb an outage. Scoring it as
    high resilience would invert the meaning of the most loaded metric."""
    v = supply["scores"]["infrastructure_resilience"]
    assert "INVERTED on purpose" in v["basis"]
    assert v["score"] is not None and v["score"] <= 40, (
        "refinery utilization is at the top of its range; resilience must be "
        "low")


def test_operational_severity_is_the_worst_strain_not_the_mean(supply):
    """An average lets four healthy readings hide one critical one."""
    v = supply["scores"]["operational_severity"]
    assert "WORST single strain" in v["basis"]
    strains = []
    for k in ("supply_availability", "transportation_efficiency",
              "infrastructure_resilience"):
        if supply["scores"][k]["measured"]:
            strains.append(100.0 - supply["scores"][k]["score"])
    for k in ("inventory_pressure", "delivery_delays"):
        if supply["scores"][k]["measured"]:
            strains.append(supply["scores"][k]["score"])
    assert v["score"] == pytest.approx(max(strains), abs=0.11)


def test_bullish_and_bearish_are_measured_independently(sent):
    """A signed scalar cannot express a market crowded on both sides."""
    b, s = sent["scores"]["bullish_sentiment"], sent["scores"]["bearish_sentiment"]
    assert b["measured"] and s["measured"]
    assert "LONG side on its own" in b["basis"]
    assert "NOT 100 minus" in s["basis"], (
        "the two must clip independently, not be forced to mirror")


def test_the_overall_sentiment_excludes_magnitudes(sent):
    """Averaging a direction-free magnitude into a direction moves the number
    without meaning anything."""
    v = sent["scores"]["overall_market_sentiment"]
    assert "market_uncertainty" not in (v.get("from_sources") or [])
    assert "narrative_strength" not in (v.get("from_sources") or [])
    assert "magnitudes with no sign" in v["basis"]


# ------------------------------------- unmeasured is null, never zero

def test_news_momentum_is_null_until_a_series_exists(sent):
    """Momentum is a change over time. The news engine began publishing on
    2026-12-27, so there is nothing to difference yet."""
    v = sent["scores"]["news_momentum"]
    if sent["news_history_days"] < 5:
        assert v["score"] is None and v["measured"] is False
        assert "change over time" in v["basis"]
        assert "null rather than 0" in v["basis"]


def test_an_unmeasured_score_is_excluded_from_the_rollup(sent):
    v = sent["scores"]["overall_market_sentiment"]
    if v["measured"]:
        for src in v["from_sources"]:
            assert sent["scores"][src]["measured"], (
                f"{src} is unmeasured but fed the overall score")


def test_a_missing_artifact_yields_null_not_zero(monkeypatch):
    monkeypatch.setattr(si, "_artifact", lambda name: None)
    d = si.build()
    for k in ("bullish_sentiment", "market_uncertainty",
              "institutional_confidence"):
        assert d["scores"][k]["score"] is None
        assert d["scores"][k]["measured"] is False
    assert d["complete"] is False


# ------------------------------------------- the composite is untouched

def test_both_now_feed_the_composite_and_the_strait_is_not_tripled(supply):
    """These asserted the opposite until weights v5, when the owner switched
    the composite onto the doc roll-ups.

    The property that matters now is the one that could silently corrupt the
    signal: supply must contribute market_impact_ex_transport, NOT
    market_impact. geopolitical_risk already scores chokepoint volume loss
    and chokepoint_capacity carries its trend, so the full roll-up would
    count the same strait three times."""
    import json as _json
    w = _json.loads((ROOT / "config" / "weights.json").read_text())["weights"]
    assert "supply_chain_impact" in w and "sentiment_impact" in w
    assert "supply_chain_stress" not in w and "market_sentiment" not in w
    comp = (ROOT / "src" / "engines" / "scoring" / "composite_signal.py").read_text()
    assert '"market_impact_ex_transport"' in comp
    assert '"market_impact",\n' not in comp.split("_impact_component(")[-1][:400]
    ex = supply["scores"]["market_impact_ex_transport"]
    assert ex["measured"] and "transportation_efficiency" not in ex["from_sources"]


def test_the_original_engines_still_publish_unchanged():
    for art, field in (("supply_chain_stress", "stress_score"),
                       ("market_sentiment", "sentiment_signal")):
        p = ROOT / "data" / f"{art}.json"
        if not p.exists():
            continue
        assert field in json.loads(p.read_text())["data"]


def test_all_four_intelligence_systems_now_have_impact_scoring():
    """019 geopolitical, 020 supply chain, 021 sentiment, 023 macro."""
    for mod in ("src/intelligence/geopolitical/impact_scoring.py",
                "src/intelligence/supply_chain/impact.py",
                "src/intelligence/market_sentiment/impact.py",
                "src/intelligence/macroeconomic/intelligence.py"):
        assert (ROOT / mod).exists(), mod


def test_both_views_render():
    from src.api import views
    for key in ("supply_impact", "sentiment_impact"):
        v = views.get(key)
        assert v is not None, key
        d = v.safe_detail()
        assert d.health == "ok", (key, d.message)
        assert len(d.metrics) == 7
