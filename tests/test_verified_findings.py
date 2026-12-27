"""Re-derives the session's headline numbers so they cannot rot into folklore.

One reported finding this session was a Pearson correlation quoted as a
Spearman IC, and it was caught only because it was re-derived before being
built on. research/findings_verification_2026-12-27.md records the full
re-check. These tests pin the ones that other code or decisions rest on, so a
data or code change that moves them fails loudly instead of leaving a stale
number in a commit message.

Tolerances are deliberately loose: the point is to catch a number that has
MOVED, not to freeze a digit.
"""

from __future__ import annotations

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
        subset=["surprise_z", "fwd_ret_1w", "fwd_ret_4w"])


def _ic(x, y):
    rho, p = stats.spearmanr(x, y)
    n = len(x)
    return rho, rho * np.sqrt((n - 2) / (1 - rho ** 2)), p, n


# ------------------------------------------------- the no-edge result itself

def test_inventory_has_no_measurable_one_week_edge(panel):
    """The platform publishes -0.022. The sign is on the SIGNAL (-surprise_z,
    because a build is bearish); the raw feature gives +0.0215."""
    rho, t, p, n = _ic(-panel.surprise_z / 3.0, panel.fwd_ret_1w)
    assert abs(rho) < 0.05, f"IC moved to {rho:+.4f}"
    assert p > 0.05, "an edge appeared; re-run the alignment checks first"


def test_the_saturation_clip_still_cannot_move_the_ic(panel):
    """Grounds for not prioritising the saturation fix."""
    z = panel.surprise_z.values
    r = panel.fwd_ret_1w.values
    clipped = np.clip(-z / 3.0, -1, 1)
    unclipped = -z / 3.0
    d = abs(stats.spearmanr(clipped, r)[0] - stats.spearmanr(unclipped, r)[0])
    assert d < 1e-4, f"clip now shifts the IC by {d:.2e}"
    assert (np.abs(z) >= 3).sum() < 0.02 * len(z), (
        "saturated rows are no longer a rounding error; revisit the clip")


# --------------------------------------------------------- statistical power

def test_the_power_arithmetic():
    n = 802
    se = 1 / np.sqrt(n - 1)
    assert se == pytest.approx(0.0353, abs=0.0005)
    assert 2 * se == pytest.approx(0.0707, abs=0.001)
    assert (2 / 0.03) ** 2 + 1 == pytest.approx(4445, abs=2)
    assert ((2 / 0.02) ** 2 + 1) / 52 == pytest.approx(192, abs=1)


def test_the_null_standard_error_matches_the_formula():
    rng = np.random.default_rng(7)
    n = 802
    ics = [stats.spearmanr(rng.normal(size=n), rng.normal(size=n))[0]
           for _ in range(600)]
    assert np.std(ics) == pytest.approx(1 / np.sqrt(n - 1), abs=0.006)


# ------------------------------------------- the finding that was retracted

def test_the_magnitude_finding_is_still_too_weak_to_use(panel):
    """Reported as IC +0.1007 p 0.004. That was Pearson. The rank version:"""
    rho, t, p, n = _ic(panel.surprise_z.abs(), panel.fwd_ret_1w.abs())
    assert p > 0.01, (
        f"|z| -> |1w| is now rho={rho:+.4f} p={p:.4f}; if this has genuinely "
        f"strengthened, re-run the crisis-exclusion and regime splits before "
        f"using it for anything")


def test_pearson_and_spearman_still_disagree_here(panel):
    """The diagnostic that exposed the error. Keeping it visible means the
    next person sees the divergence rather than picking the flattering one."""
    az, ar = panel.surprise_z.abs(), panel.fwd_ret_1w.abs()
    pear = stats.pearsonr(az, ar)[0]
    spear = stats.spearmanr(az, ar)[0]
    assert pear > spear, (
        "Pearson no longer exceeds Spearman; the tail-vs-rank story has "
        "changed and the retraction should be revisited")


def test_it_still_fails_the_crisis_exclusion(panel):
    s = panel[~panel.period.dt.year.isin([2020, 2026])]
    rho, t, p, n = _ic(s.surprise_z.abs(), s.fwd_ret_1w.abs())
    assert p > 0.05, (
        f"excluding 2020/2026 now gives p={p:.4f}; this was the test the "
        f"finding failed")


# -------------------------------------------------------------- the record

def test_the_verification_record_exists():
    p = ROOT / "research" / "findings_verification_2026-12-27.md"
    assert p.exists(), "the re-verification record must stay in the repo"
    txt = p.read_text()
    assert "Pearson" in txt and "retracted" in txt.lower()
    assert "lookahead" in txt.lower()
