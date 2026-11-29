"""Defect 2: gate choice must be walk-forward (prior weeks only)."""
from __future__ import annotations

import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.engines.backtesting.gate_sweep import walk_forward_gate  # noqa: E402


def _dir(sample, gate):
    return [r["fwd_ret_1w"] if r["score"] > 0 else -r["fwd_ret_1w"]
            for r in sample if abs(r["score"]) >= gate]


def _met(r, _):
    return {"mean_return": st.fmean(r), "hit_rate": sum(x > 0 for x in r) / len(r),
            "profit_factor": None}


def test_gate_choice_uses_only_prior_rows():
    # first 200 weeks: high gate works; afterwards everything is reversed.
    rows = []
    for i in range(400):
        sc = 0.5 if i % 2 else 0.1
        ret = 0.01 if (i < 200) == (sc == 0.5) else -0.01
        rows.append({"period": f"w{i:03d}", "score": sc, "fwd_ret_1w": ret})
    wf = walk_forward_gate(rows, (0.05, 0.4), _dir, _met, block=52, min_train=156)
    # the first pick sees only weeks 0..155 -> chooses 0.4 (it worked there)
    assert wf["picks"][0] == {"from": "w156", "gate": 0.4}
    assert wf["oos_trades"] > 0
    # a look-ahead chooser would never be hurt by the reversal; ours is
    assert wf["mean_return"] < 0.01
