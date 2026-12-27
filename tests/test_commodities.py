"""Commodities are configuration, and loading one is not validating it.

Roadmap item `multi-commodity`. Taken whole it is a months-long change — 37
source files mention crude or WTI — so this covers the honest increment:
commodities become declarative, the surprise computation is REUSED rather than
reimplemented so results are comparable, and the question "does this approach
work on anything but crude" is MEASURED (see
research/multi_commodity_edge_2026-12-27.md) rather than assumed.

The measurement found something real: product inventory surprises predict
product prices (gasoline IC −0.179, distillate −0.127) where crude surprises
do not predict crude. It survived Bonferroni over 8 pre-registered tests, an
autocorrelation correction that cut the effective sample from 1845 to 501, and
residualising on the prior week's crude move.

AND IT IS STILL NOT A TRADING SIGNAL, because EIA retail survey prices are not
a tradable instrument. The tests below pin that distinction, because it is the
only thing standing between this result and a fourth fabricated edge.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def spec():
    return json.loads((ROOT / "config" / "commodities.json").read_text())


# -------------------------------------------------------- it is declarative

def test_commodities_are_configuration_not_code(spec):
    import src.data.commodities as c
    assert set(c.declared()) == set(spec["commodities"])
    assert len(c.declared()) >= 4


def test_every_commodity_declares_its_series(spec):
    for name, s in spec["commodities"].items():
        assert s["stocks_series"], f"{name} has no stocks series"
        assert s["label"] and s["stocks_units"]
        # price may legitimately be null — propane has none — but then the
        # entry must say so rather than look complete.
        if not s.get("price_series"):
            assert s.get("note"), f"{name} has no price series and no note"


def test_exactly_one_commodity_is_the_platform_primary(spec):
    primary = [n for n, s in spec["commodities"].items()
               if s.get("is_platform_primary")]
    assert primary == ["crude"]


def test_the_config_warns_that_loading_is_not_validating(spec):
    assert "does NOT mean" in spec["_warning"]
    assert "nothing here feeds the composite" in spec["_warning"]


# ------------------------------------------- the arithmetic is shared, not copied

def test_the_surprise_computation_is_reused_not_reimplemented():
    """Identical arithmetic is what makes the commodities comparable. A second
    implementation would make every cross-commodity number meaningless."""
    src = (ROOT / "src" / "data" / "commodities.py").read_text()
    assert "from src.engines.scoring.inventory_surprise import compute_surprise" in src
    for invented in ("def compute_surprise", "rolling(", "isocalendar"):
        assert invented not in src, (
            f"{invented!r} suggests the surprise maths was re-implemented")


def test_the_panel_is_publication_aligned_by_default():
    """Entering on the EIA `period` date rather than the release manufactured
    a crude edge of -0.13 that collapsed to +0.007. Any commodity measured
    here would inherit that error on all of them at once."""
    import inspect
    import src.data.commodities as c
    sig = inspect.signature(c.build_panel)
    assert sig.parameters["release_lag_days"].default == 6


# ------------------------------------------- a commodity without a price

def test_a_commodity_with_no_price_cannot_be_return_tested():
    """Propane has stocks but no price series. It must refuse clearly rather
    than return an empty panel that reads as 'no signal'."""
    import src.data.commodities as c
    s = c.panel_summary("propane")
    assert s["available"] is False
    assert "no price series" in s["reason"]


# ----------------------------------------------- nothing got a vote

def test_no_commodity_is_wired_into_the_composite():
    comp = (ROOT / "src" / "engines" / "scoring" / "composite_signal.py").read_text()
    assert "commodities" not in comp
    for name in ("natural_gas", "distillate", "gasoline", "propane"):
        assert name not in comp, (
            f"{name} reached the composite; a retail-price relationship is "
            f"not a tradable signal")


# ------------------------------------------------------- the research record

def _note_text() -> str:
    """Collapse whitespace: the note is wrapped markdown, so a phrase can span
    a line break. Matching raw text made these tests brittle against the
    document's formatting rather than its content."""
    import re
    p = ROOT / "research" / "multi_commodity_edge_2026-12-27.md"
    assert p.exists()
    return re.sub(r"\s+", " ", p.read_text())


def test_the_research_note_records_the_tradability_limit():
    """The single most important sentence in the finding."""
    txt = _note_text()
    assert "not a tradable instrument" in txt
    assert "not a trading signal" in txt
    assert "Bonferroni" in txt
    assert "Autocorrelation" in txt or "autocorrelation" in txt


def test_the_research_note_states_the_test_count_up_front():
    """8 pre-registered tests, so the correction threshold is not chosen after
    seeing which result looked best."""
    txt = _note_text()
    assert "8 tests declared before running" in txt
    assert "p < 0.0063" in txt
