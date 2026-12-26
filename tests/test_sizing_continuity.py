"""Position size must not jump on a tenth of a confidence point.

THE DEFECT. Size was `SIZE_BY_TIER[tier]`, a step function on the doc 008
boundaries at 40/60/75/90:

    confidence 74.9  ->  tier moderate   ->  size 0.50
    confidence 75.0  ->  tier high       ->  size 0.75     +50%

Confidence is assembled from four noisy factors (freshness, agreement,
realized volatility, coverage). Nothing about it is precise to a tenth of a
point, so the boundary was manufacturing a large, arbitrary decision out of
measurement noise — and the platform was sitting at 72.8, close enough that a
rounding difference upstream could have moved real money. It also meant a
real improvement from 60 to 74 bought nothing at all.

The curve is anchored to the MIDDLE of each tier band at that tier's
documented size, so the published policy is preserved on average within a
tier rather than being quietly halved or inflated. Below 40 there is still no
position at all; that gate was the one deliberate part of the step function.
"""

from __future__ import annotations

import pytest

from src.engines.confidence.engine import TIERS as CONFIDENCE_TIERS, _tier
from src.engines.strategy.engine import (
    NO_POSITION_BELOW,
    SIZE_BY_TIER,
    _size_anchors,
    _tier_bands,
    confidence_size_multiplier as size,
)

BOUNDARIES = [float(lo) for lo, _ in CONFIDENCE_TIERS if lo > 0]


# ------------------------------------------------------------- the cliff

@pytest.mark.parametrize("boundary", BOUNDARIES)
def test_no_cliff_at_any_tier_boundary(boundary):
    """A tenth of a point either side of a boundary must not change size
    materially. This is the whole defect."""
    below, at = size(boundary - 0.1), size(boundary)
    assert at - below < 0.01, (
        f"size jumps {below:.3f} -> {at:.3f} across the {boundary} boundary; "
        f"a tenth of a confidence point must not resize a position"
    )


@pytest.mark.parametrize("boundary", BOUNDARIES)
def test_the_old_step_function_really_did_cliff_here(boundary):
    """Guards the test above from becoming vacuous: if someone 'simplifies'
    back to SIZE_BY_TIER[tier], these boundaries are where it breaks."""
    old_below = SIZE_BY_TIER[_tier(boundary - 0.1)]
    old_at = SIZE_BY_TIER[_tier(boundary)]
    assert old_at > old_below, (
        f"expected the documented tier table to step up at {boundary}"
    )


def test_smallest_measurable_change_cannot_move_size_more_than_a_hair():
    step = max(size(c / 10 + 0.1) - size(c / 10) for c in range(0, 1000))
    assert step <= 0.005, f"largest jump per 0.1 confidence point is {step}"


# -------------------------------------------------------- shape guarantees

def test_monotonic_non_decreasing():
    vals = [size(c / 10) for c in range(0, 1001)]
    assert all(b >= a - 1e-12 for a, b in zip(vals, vals[1:])), (
        "more confidence must never buy a smaller position"
    )


def test_bounded_zero_to_one():
    vals = [size(c / 10) for c in range(0, 1001)]
    assert min(vals) == 0.0 and max(vals) == 1.0


def test_out_of_range_input_is_clamped_not_extrapolated():
    assert size(-50) == 0.0
    assert size(0) == 0.0
    assert size(150) == 1.0
    assert size(1e9) == 1.0


# ------------------------------------------------------- the safety gate

def test_no_position_at_all_below_the_gate():
    """The old step function's very_low -> 0.0 was deliberate. It stays an
    absolute zero, not a small number that rounds to one."""
    for c in [0, 10, 25, 39, 39.9, NO_POSITION_BELOW - 1e-9]:
        assert size(c) == 0.0, f"confidence {c} must size to exactly zero"


def test_the_gate_itself_does_not_cliff():
    """The old table went 0.000 -> 0.250 the instant confidence touched 40 —
    a position materializing out of nothing. The worst cliff of the four."""
    assert size(NO_POSITION_BELOW) == 0.0
    assert SIZE_BY_TIER[_tier(NO_POSITION_BELOW)] == 0.25, (
        "precondition: the old table did conjure a quarter position at 40"
    )
    assert size(NO_POSITION_BELOW + 0.1) < 0.01


# ------------------------------------------- policy preserved, not changed

def test_each_tier_midpoint_still_sizes_exactly_as_documented():
    """The curve must not be a backdoor change to how much the platform
    risks. Anchoring at band midpoints keeps every documented size reachable
    at the centre of its own band."""
    for lo, hi, name in _tier_bands():
        if SIZE_BY_TIER[name] == 0.0:
            continue
        mid = (lo + hi) / 2
        assert size(mid) == pytest.approx(SIZE_BY_TIER[name], abs=1e-9), (
            f"{name} midpoint {mid} sizes {size(mid)}, documented "
            f"{SIZE_BY_TIER[name]}"
        )


def test_the_curve_is_derived_from_the_confidence_engines_own_tiers():
    """Not a second hand-written copy of 40/60/75/90. The coverage denominator
    in the confidence engine drifted for exactly that reason."""
    bands = _tier_bands()
    assert [n for _, _, n in bands] == [
        n for _, n in sorted(CONFIDENCE_TIERS)]
    assert {lo for lo, _, _ in bands} == {float(lo) for lo, _ in CONFIDENCE_TIERS}


def test_anchors_are_sorted_and_span_the_range():
    a = _size_anchors()
    assert a == sorted(a)
    assert a[0] == (0.0, 0.0) and a[-1] == (100.0, 1.0)


# --------------------------------------------------------- end to end

def test_published_recommendation_reports_the_multiplier_it_used():
    import json
    from pathlib import Path
    p = Path(__file__).resolve().parents[1] / "data" / "strategy_recommendation.json"
    if not p.exists():
        pytest.skip("strategy artifact absent")
    d = json.loads(p.read_text())["data"]
    joined = " ".join(d.get("reasoning", []))
    assert "size multiplier" in joined
    assert "continuous in confidence" in joined, (
        "a reader must be able to tell the size came from a curve, not a tier"
    )
