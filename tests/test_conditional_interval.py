"""Interval width conditions on realized volatility — and on nothing weaker.

WHAT WAS SUPPOSED TO GO HERE, AND WHY IT DID NOT.

The plan was to condition the interval on |surprise_z|, on the strength of a
finding reported earlier in this session as "IC +0.1007, t +2.85, p 0.004 —
the one result that survived every test the direction signals failed."

Re-derived from scratch against the current panel, that is wrong:

    |surprise_z| -> |fwd_ret_1w|   Spearman +0.0639  t +1.81  p 0.070
                                   Pearson  +0.0936           p 0.008

The reported figure was the PEARSON correlation quoted as an "IC", when
everywhere else in this platform IC means Spearman rank. The rank version is
not significant, and it fails every stress test the volatility relationship
passes: excluding 2020 and 2026 it falls to +0.0452 (p 0.23), and not one of
the five regime splits reaches significance. The quartile contrast that did
look robust (Q4 4.56% vs 3.71%, p 0.022) also collapses once covid and the war
are removed (p 0.074, Mann-Whitney 0.112).

Conditioning a real interval on that would have been a third fabricated edge
in one session. These tests pin the refusal.

WHAT WAS BUILT INSTEAD. Realized volatility predicts the size of this model's
own errors, and it survives everything the above fails:

    vol_20d -> |residual|    Spearman +0.2077  t +6.01  p 2.9e-09
    excluding 2020 and 2026           +0.1795           p 1.6e-06
    current regime 2025-2027          +0.2504           p 1.3e-02

Residual sd by volatility quartile: 7.29%, 10.94%, 13.10%, 22.14% — monotonic,
3.04x. Against that the published band used ONE sd for every state of the
world, moving only 46.8% to 51.9% in width across a 4.4x range of volatility.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def panel():
    p = ROOT / "data" / "feature_panel.csv"
    if not p.exists():
        pytest.skip("feature panel absent")
    return pd.read_csv(p, parse_dates=["period"]).dropna(
        subset=["surprise_z", "momentum_5d", "vol_20d", "fwd_ret_4w"])


# --------------------------------------- the relationship that justifies it

def test_volatility_predicts_this_models_own_errors(panel):
    F = ["surprise_z", "momentum_5d", "vol_20d"]
    X = np.column_stack([np.ones(len(panel))] + [panel[f].values for f in F])
    resid = panel.fwd_ret_4w.values - X @ np.linalg.lstsq(
        X, panel.fwd_ret_4w.values, rcond=None)[0]
    rho, p = stats.spearmanr(panel.vol_20d, np.abs(resid))
    assert rho > 0.1 and p < 0.001, (
        f"rho={rho:.4f} p={p:.2e}; the conditioning has lost its basis — "
        f"re-derive before trusting the published interval")


def test_it_survives_removing_the_two_crisis_years(panel):
    """The exact test the inventory-magnitude finding failed."""
    s = panel[~panel.period.dt.year.isin([2020, 2026])]
    F = ["surprise_z", "momentum_5d", "vol_20d"]
    X = np.column_stack([np.ones(len(s))] + [s[f].values for f in F])
    resid = s.fwd_ret_4w.values - X @ np.linalg.lstsq(
        X, s.fwd_ret_4w.values, rcond=None)[0]
    rho, p = stats.spearmanr(s.vol_20d, np.abs(resid))
    assert rho > 0.05 and p < 0.01, f"rho={rho:.4f} p={p:.2e} without 2020/2026"


# ------------------------------------------ the finding that was NOT used

def test_inventory_magnitude_is_not_used_to_set_the_width(panel):
    """A guard against re-adding it from the misreported figure."""
    src = (ROOT / "src" / "engines" / "forecast" / "engine.py").read_text()
    assert "VOL_FEATURE" in src
    assert "surprise" not in src.split("def _conditional_sd")[1].split("PRIMARY_TARGET")[0], (
        "the scale model must not read inventory surprise; its rank "
        "correlation with |return| is p=0.07 and fails every regime split")


def test_the_rank_correlation_really_is_too_weak_to_use(panel):
    """Keeps the refusal honest: if this ever becomes strong, revisit it —
    but on the Spearman figure, not the Pearson one."""
    rho, p = stats.spearmanr(panel.surprise_z.abs(), panel.fwd_ret_4w.abs())
    assert p > 0.01, (
        f"|surprise_z| -> |4w return| is now rho={rho:.4f} p={p:.4f}; "
        f"re-run the full stress battery before using it")


# ------------------------------------------------------- the implementation

def test_the_scale_model_uses_todays_volatility_not_the_panels_last_row():
    """A bug found and fixed in this change: it first read
    panel[VOL_FEATURE].iloc[-1] — the last TRAINING row, six weeks stale —
    rather than the live feature vector."""
    src = (ROOT / "src" / "engines" / "forecast" / "engine.py").read_text()
    assert "current[FEATURES.index(VOL_FEATURE)]" in src
    # Check the ASSIGNMENT, not the file text: the comment above the fix
    # quotes the old expression deliberately, to record what was wrong.
    assigns = [ln.strip() for ln in src.splitlines()
               if ln.strip().startswith("vol_now =")]
    assert assigns, "vol_now is no longer assigned"
    for a in assigns:
        assert "panel[" not in a, f"still reading the training panel: {a}"


def test_published_interval_matches_the_live_feature():
    p = ROOT / "data" / "price_forecast.json"
    if not p.exists():
        pytest.skip("forecast artifact absent")
    d = json.loads(p.read_text())["data"]
    h = d["horizons"]["fwd_ret_4w"]
    basis = h["interval_basis"]
    assert basis["current_vol_20d"] == d["model"]["current_features"]["vol_20d"], (
        "the interval is conditioned on a different volatility than the point "
        "forecast used")
    assert 0 <= basis["vol_percentile"] <= 100


def test_the_fixed_band_is_still_published_for_comparison():
    p = ROOT / "data" / "price_forecast.json"
    if not p.exists():
        pytest.skip("forecast artifact absent")
    h = json.loads(p.read_text())["data"]["horizons"]["fwd_ret_4w"]
    assert "interval_95_fixed_sd" in h, (
        "the change must stay auditable: publish what the old band would have "
        "been")
    assert h["residual_sd"] and h["residual_sd_conditional"]


def test_the_width_is_clamped_against_extrapolation():
    """A linear scale model extrapolated past its fitted volatility range can
    produce an absurd or negative sd. Bounded to 1/3x..3x the unconditional."""
    from src.engines.forecast.engine import _conditional_sd
    rng = np.random.default_rng(0)
    vol = np.linspace(0.1, 0.9, 400)
    # Residuals that genuinely scale with volatility, so the fitted line has a
    # real slope to extrapolate. Uncorrelated noise would give slope ~0 and
    # nothing to clamp, which is what the first version of this test got wrong.
    resid = rng.normal(0, 1, 400) * vol
    sd, info = _conditional_sd(resid, vol, 50.0, 0.1442)   # absurd volatility
    assert info["used"] is True
    assert info["raw_sd"] > 0.1442 * 3, "precondition: extrapolation must blow up"
    assert sd <= 0.1442 * 3 + 1e-9, "unclamped width escaped"
    assert info["clamped"] is True
    sd2, info2 = _conditional_sd(resid, vol, -50.0, 0.1442)
    assert sd2 >= 0.1442 / 3 - 1e-9, "negative extrapolation escaped"


def test_a_degenerate_scale_model_falls_back_to_the_fixed_sd():
    from src.engines.forecast.engine import _conditional_sd
    sd, info = _conditional_sd(np.zeros(10), np.zeros(10), 0.4, 0.1442)
    assert sd == 0.1442 and info["used"] is False
