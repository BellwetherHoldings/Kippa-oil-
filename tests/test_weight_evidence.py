"""The weights are a judgement. The record must not claim otherwise.

config/weights.json v3 set inventory_surprise to 26% citing "Spearman IC
+0.131 at 1w — predictive in both sample halves (+0.203 / +0.061)". Those
figures are LOOKAHEAD CONTAMINATED: they entered on the EIA `period` date,
which is the week the data describes, roughly six days before publication.

Re-measured with publication alignment, the IC is -0.0268. The contaminated
entry reproduces the stored numbers to three decimals on the second half,
which is how it was identified.

The weights were NOT changed — no evidence supports any alternative either,
and that is an owner decision under invariant 8. What was changed is the
record, because a false provenance claim is a defect whatever the right weight
turns out to be.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
WEIGHTS = ROOT / "config" / "weights.json"


@pytest.fixture(scope="module")
def panel():
    p = ROOT / "data" / "feature_panel.csv"
    if not p.exists():
        pytest.skip("feature panel absent")
    return pd.read_csv(p, parse_dates=["period"]).dropna(
        subset=["surprise_z", "momentum_5d", "fwd_ret_1w"])


# ------------------------------------------------- the record is corrected

def test_the_contamination_is_recorded_not_quietly_replaced():
    w = json.loads(WEIGHTS.read_text())
    ev = w["evidence"]
    assert "CORRECTION_2026-12-27" in ev
    assert "LOOKAHEAD" in ev["CORRECTION_2026-12-27"]
    assert ev.get("superseded_evidence"), (
        "the old evidence must be kept, not deleted — a corrected record that "
        "hides what it corrected is not a record")


def test_the_old_contaminated_figures_are_still_visible():
    """So nobody re-derives the weight from them by accident."""
    old = json.loads(WEIGHTS.read_text())["evidence"]["superseded_evidence"]
    joined = json.dumps(old)
    assert "+0.131" in joined or "0.131" in joined


def test_the_record_calls_the_weights_a_judgement():
    ev = json.loads(WEIGHTS.read_text())["evidence"]
    assert "JUDGEMENT, not an optimisation" in ev["weights_are_therefore"]
    assert "It does not" in ev["weights_are_therefore"], (
        "the record must say plainly that the original justification no "
        "longer stands")


def test_the_weight_change_was_an_owner_decision_with_its_reason_recorded():
    """This test previously asserted inventory stayed at 0.26, because
    correcting a rationale is not licence to change the signal. The owner then
    made the call to cut it, so the property worth holding changed: the change
    must be recorded as a DECISION with an honest reason, not presented as an
    improvement the evidence supports — because it is not one."""
    w = json.loads(WEIGHTS.read_text())
    assert sum(w["weights"].values()) == pytest.approx(1.0, abs=1e-9)
    # v4 cut inventory to 13%; v5 retired it as a separate component, its data
    # now reaching the composite through supply_chain_impact. Both were owner
    # decisions and both must carry an honest rationale.
    by_version = {c["version"]: c for c in w["changelog"] if "version" in c}
    v4 = by_version[4]
    assert v4["decided_by"] == "owner"
    assert "NOT because the change can be shown to improve the signal" in \
        v4["rationale"]
    assert v4["breaks_history"].startswith("YES")
    if w["version"] >= 5:
        v5 = by_version[5]
        assert v5["decided_by"] == "owner"
        assert v5["breaks_history"].startswith("YES")
        assert "no_backtest_exists" in v5, (
            "a composition with no history must say so")
        assert "inventory_surprise" not in w["weights"]
        assert "inventory_is_not_gone" in v5, (
            "retiring a component must say where its data went")


def test_the_disruption_budget_was_not_quietly_inflated():
    """geopolitical_risk + chokepoint_capacity is a declared 0.30 budget that
    was SPLIT when chokepoint came online, not grown. A proportional spread of
    the freed weight across all six would have pushed it to 0.3526 — an
    unrequested design change."""
    cfg = json.loads(WEIGHTS.read_text())
    w = cfg["weights"]
    # Held across both v4 and v5: the disruption budget is SPLIT between these
    # two, never grown. v5 changed four other components and left it alone.
    assert w["geopolitical_risk"] + w["chokepoint_capacity"] == pytest.approx(0.30)
    assert w["geopolitical_risk"] == 0.18 and w["chokepoint_capacity"] == 0.12
    note = next(c["redistribution_note"] for c in cfg["changelog"]
                if c.get("version") == 4)
    assert "0.3526" in note and "nobody asked for" in note


# ------------------------------------------------- the measurement holds

def test_the_corrected_ic_is_reproducible(panel):
    sig = np.clip(-panel.surprise_z / 3.0, -1, 1)
    rho, _ = stats.spearmanr(sig, panel.fwd_ret_1w)
    assert rho == pytest.approx(-0.0215, abs=0.01), (
        f"IC is now {rho:+.4f}; the corrected record cites about -0.02 to "
        f"-0.03 and would need updating")


def test_no_split_of_the_budget_is_detectable(panel):
    """The finding that makes the weight unoptimisable: every candidate is
    indistinguishable from zero."""
    inv = np.clip(-panel.surprise_z / 3.0, -1, 1)
    mom = np.clip(panel.momentum_5d / 0.05, -1, 1)
    threshold = 2.0 / np.sqrt(len(panel) - 1)
    for share in (1.0, 0.76, 0.5, 0.25, 0.0):
        rho, _ = stats.spearmanr(share * inv + (1 - share) * mom,
                                 panel.fwd_ret_1w)
        assert abs(rho) < threshold, (
            f"split {share:.0%} now gives IC {rho:+.4f}, above the {threshold:.4f} "
            f"detectability threshold — re-run the weight analysis")


def test_the_splits_are_not_distinguishable_from_each_other(panel):
    inv = np.clip(-panel.surprise_z / 3.0, -1, 1)
    mom = np.clip(panel.momentum_5d / 0.05, -1, 1)
    a = stats.spearmanr(inv, panel.fwd_ret_1w)[0]
    b = stats.spearmanr(0.5 * inv + 0.5 * mom, panel.fwd_ret_1w)[0]
    se = np.sqrt(2 / (len(panel) - 3))
    z = (np.arctanh(a) - np.arctanh(b)) / se
    p = 2 * (1 - stats.norm.cdf(abs(z)))
    assert p > 0.05, (
        f"100/0 and 50/50 now differ at p={p:.3f}; the weight may have become "
        f"decidable on evidence")


# ------------------------------------------------- the research record

def test_the_analysis_is_written_down():
    p = ROOT / "research" / "inventory_weight_2026-12-27.md"
    assert p.exists()
    import re
    txt = re.sub(r"\s+", " ", p.read_text())
    assert "lookahead-contaminated" in txt.lower()
    assert "cannot be shown to improve the signal" in txt
    assert "Not done:" in txt, "it must state what was deliberately left alone"


def test_a_weights_change_is_announced_as_breaking_comparability():
    """Until 2026-12-27 the composite only detected components appearing or
    vanishing, so a weight change — which makes every prior row a different
    statistic just as surely — passed with comparable_to_history still true."""
    src = (ROOT / "src" / "engines" / "scoring" / "composite_signal.py").read_text()
    assert "_previous_weights_version" in src
    assert "WEIGHTS CHANGED" in src
    assert "weights_version_change is None" in src, (
        "comparable_to_history must take the weights version into account")


def test_history_can_be_segmented_by_weights_version():
    """The mechanism that makes the break survivable: every logged row carries
    the version that produced it."""
    import json as _json
    log = ROOT / "data" / "signal_log.jsonl"
    if not log.exists():
        pytest.skip("signal log absent")
    seen = set()
    for line in log.read_text().splitlines():
        try:
            seen.add(_json.loads(line).get("weights_source"))
        except Exception:                                  # noqa: BLE001
            continue
    assert seen and None not in seen, (
        "a logged composite with no weights_source cannot be placed in a "
        "regime")
