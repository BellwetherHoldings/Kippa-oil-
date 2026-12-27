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


def test_the_weights_themselves_were_not_changed():
    """Correcting a rationale is not licence to change the signal."""
    w = json.loads(WEIGHTS.read_text())["weights"]
    assert w["inventory_surprise"] == 0.26
    assert sum(w.values()) == pytest.approx(1.0, abs=1e-9)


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
