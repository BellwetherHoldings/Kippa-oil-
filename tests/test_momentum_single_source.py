"""Defect 3: momentum must not compute returns across the RWTC/CL=F splice."""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.engines.analytics.price_momentum import single_source  # noqa: E402


def _df(n_rwtc, n_cl):
    d = pd.date_range("2020-01-01", periods=n_rwtc + n_cl, freq="B")
    return pd.DataFrame({"date": d, "close": [50.0] * n_rwtc + [80.0] * n_cl,
                         "source": ["RWTC"] * n_rwtc + ["CL=F"] * n_cl})


def test_uses_newest_source_when_long_enough():
    out = single_source(_df(1000, 300))
    assert set(out["source"]) == {"CL=F"} and len(out) == 300


def test_falls_back_to_longest_single_source_with_warning():
    w: list[str] = []
    out = single_source(_df(1000, 50), w)
    assert set(out["source"]) == {"RWTC"} and len(out) == 1000
    assert w and "rather than splicing" in w[0]


def test_single_source_untouched():
    df = _df(300, 0)
    assert len(single_source(df)) == 300
