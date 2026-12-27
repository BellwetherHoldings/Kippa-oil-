"""Drift is a claim about a CHANGE, so it needs a test of the change.

`drift_detected` used to fire on a threshold-and-sign heuristic: the IC fell
below IC_WEAK, or its sign flipped while the early half cleared IC_WEAK.
Neither asks whether the two halves differ by more than sampling noise. At 401
weeks a half, SE(IC) is about 0.050, so two readings a tenth apart are
unremarkable — and on the live sample the heuristic fired for BOTH series
while the proper test supports only one:

    inventory_surprise   +0.0524 -> -0.0869   Fisher z +1.97   p 0.049  drift
    price_momentum_5d    +0.0597 -> -0.0725   Fisher z +1.87   p 0.062  noise

A correction to something stated when this was first raised: the old flag was
not simply "overstating what two noisy halves establish". Both halves are
individually insignificant in both series (p 0.295 and 0.082 for inventory) and
yet inventory's DIFFERENCE is borderline significant. Two weak estimates of
opposite sign can differ reliably; that is a different question from whether
either is individually reliable, and the new field set reports both.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from scipy import stats

from src.engines.backtesting.engine import DRIFT_ALPHA, _norm_cdf

ROOT = Path(__file__).resolve().parents[1]


def _fisher_p(r1, r2, n1, n2):
    se = math.sqrt(1.0 / (n1 - 3) + 1.0 / (n2 - 3))
    z = (math.atanh(r1) - math.atanh(r2)) / se
    return z, 2.0 * (1.0 - _norm_cdf(abs(z)))


# ------------------------------------------------------- the maths is right

def test_the_normal_cdf_matches_scipy():
    """Hand-rolled to avoid a scipy import in the engine; verified against it
    here, where scipy is already a test dependency."""
    for x in (-3.5, -1.96, -0.5, 0.0, 0.5, 1.96, 3.5):
        assert _norm_cdf(x) == pytest.approx(stats.norm.cdf(x), abs=1e-12)


def test_the_difference_test_matches_a_known_result():
    z, p = _fisher_p(0.0524, -0.0869, 401, 401)
    assert z == pytest.approx(1.969, abs=0.005)
    assert p == pytest.approx(0.049, abs=0.002)


def test_identical_halves_are_never_drift():
    z, p = _fisher_p(0.30, 0.30, 400, 400)
    assert z == pytest.approx(0.0, abs=1e-12) and p > 0.99


def test_a_large_genuine_change_is_detected():
    z, p = _fisher_p(0.40, -0.10, 400, 400)
    assert p < 0.001, "a half-point swing in IC must register"


# --------------------------------------- a sign flip alone is not evidence

def test_a_sign_flip_without_significance_is_not_drift():
    """Exactly the momentum case."""
    z, p = _fisher_p(0.0597, -0.0725, 401, 401)
    assert 0.05 < p < 0.10
    assert p >= DRIFT_ALPHA, "would be flagged as drift on noise"


def test_tiny_opposite_ics_are_not_drift():
    """The old rule needed |ic_early| >= 0.03 and a sign change. +0.031 to
    -0.001 satisfied that and is obviously nothing."""
    z, p = _fisher_p(0.031, -0.001, 401, 401)
    assert p > 0.5


# ------------------------------------------------- the published artifact

@pytest.fixture(scope="module")
def drift():
    p = ROOT / "data" / "backtest_report.json"
    if not p.exists():
        pytest.skip("backtest artifact absent")
    return json.loads(p.read_text())["data"]["drift"]


def test_every_series_publishes_the_evidence_not_just_a_verdict(drift):
    for label, d in drift.items():
        for field in ("z_difference", "p_value", "n_per_half",
                      "ic_standard_error_per_half", "ic_sign_changed",
                      "first_half_significant", "second_half_significant",
                      "test"):
            assert field in d, f"{label} missing {field}"


def test_the_verdict_follows_the_p_value(drift):
    for label, d in drift.items():
        assert d["drift_detected"] is (d["p_value"] < DRIFT_ALPHA), (
            f"{label}: verdict {d['drift_detected']} does not follow "
            f"p={d['p_value']}")


def test_the_published_p_value_is_reproducible(drift):
    for label, d in drift.items():
        n1, n2 = d["n_per_half"]
        _, p = _fisher_p(d["ic_first_half"], d["ic_second_half"], n1, n2)
        assert p == pytest.approx(d["p_value"], abs=0.002), label


def test_an_unsupported_sign_flip_is_still_visible(drift):
    """The old flag had a real purpose: draw the eye. A stricter rule must not
    hide a sign change, only stop calling it drift."""
    for label, d in drift.items():
        if d["ic_sign_changed"] and not d["drift_detected"]:
            report = json.loads(
                (ROOT / "data" / "backtest_report.json").read_text())
            joined = " ".join(report.get("warnings", []))
            assert "changed sign" in joined and "not significant" in joined, (
                f"{label} flipped sign unsupported but no warning says so")


def test_half_significance_is_reported_separately_from_the_difference(drift):
    """Both halves can be individually insignificant while differing
    significantly. Conflating the two is what the first version of this
    criticism got wrong."""
    for label, d in drift.items():
        n1, _ = d["n_per_half"]
        thresh = 2.0 / math.sqrt(n1 - 1)
        assert d["first_half_significant"] is (
            abs(d["ic_first_half"]) > thresh), label
