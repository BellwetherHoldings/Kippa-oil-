"""Candidate sweep: point-in-time features and walk-forward parameter choice."""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.engines.backtesting import candidate_sweep as cs  # noqa: E402


def _px(n=600, seed_step=0.3):
    d = pd.bdate_range("2010-01-04", periods=n)
    c = [70 + (i % 7) * seed_step for i in range(n)]
    return pd.DataFrame({"date": d, "open": c, "high": [x + 1 for x in c],
                         "low": [x - 1 for x in c], "close": c, "raw_close": c,
                         "roll": [False] * n})


def test_cot_report_used_only_after_lag():
    cot = pd.DataFrame({"date": pd.date_range("2010-01-05", periods=300, freq="7D"),
                        "noncomm_positions_long_all": range(300, 600),
                        "noncomm_positions_short_all": [100] * 300,
                        "open_interest_all": [1000] * 300})
    px = _px()
    panel = pd.DataFrame({"entry_idx": [500], "entry_date": [px["date"].iat[500]],
                          "atr": [1.0], "surprise_z": [0.0], "trend20": [0], "score": [0.0]})
    out = cs.add_features(px, panel, cot, None)
    rep = pd.Timestamp(out["cot_report"].iat[0])
    assert rep + pd.Timedelta(days=cs.COT_LAG_DAYS) <= panel["entry_date"].iat[0]
    assert rep + pd.Timedelta(days=cs.COT_LAG_DAYS + 7) > panel["entry_date"].iat[0]


def test_cot_z_uses_prior_reports_only():
    cot = pd.DataFrame({"date": pd.date_range("2010-01-05", periods=200, freq="7D"),
                        "noncomm_positions_long_all": [200] * 199 + [900],
                        "noncomm_positions_short_all": [100] * 200,
                        "open_interest_all": [1000] * 200})
    cot.loc[:198, "noncomm_positions_long_all"] = [200 + (i % 5) for i in range(199)]
    f = cs.cot_features(cot)
    assert f["cot_z"].iat[-1] > 10           # the spike is measured against prior history
    assert f["cot_z"].iloc[:51].isna().all()  # needs 52 prior reports


def test_curve_uses_prior_session():
    px = _px()
    d = px["date"].iat[400]
    curve = pd.DataFrame({"period": [px["date"].iat[399], d],
                          "value_c1": [100.0, 100.0], "value_c2": [99.0, 102.0]})
    panel = pd.DataFrame({"entry_idx": [400], "entry_date": [d], "atr": [1.0],
                          "surprise_z": [0.0], "trend20": [0], "score": [0.0]})
    out = cs.add_features(px, panel, None, curve)
    assert out["slope_pct"].iat[0] == 1.0     # prior day's backwardation, not same-day contango


def test_wf_choice_uses_prior_years_only(monkeypatch):
    years = list(range(2010, 2016))
    panel = pd.DataFrame({"entry_date": [pd.Timestamp(f"{y}-06-01") for y in years for _ in range(40)],
                          "entry_idx": range(240), "v": [1.0] * 240})
    calls = []

    def fake_run(px, pnl, dirs, cost):
        n = sum(1 for x in dirs if x)
        calls.append(n)
        return [{"usd": 1.0}] * n
    monkeypatch.setattr(cs.et, "run_trades", fake_run)
    fam = {"grid": (1, 2), "rule": lambda r, g: 1}
    dirs, choice = cs.wf_dirs(None, panel, fam, 3.88)
    assert set(choice) == set(range(2013, 2016))
    assert all(d == 0 for d, y in zip(dirs, panel["entry_date"].dt.year) if y < 2013)
    # training sets for 2013 contain only 2010-2012 entries (120)
    assert calls[0] == 120


def test_bonferroni_p():
    assert abs(cs.p_two_sided(1.96) - 0.05) < 0.001
    assert cs.p_two_sided(None) is None
