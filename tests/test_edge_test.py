"""Edge test mechanics (src/engines/backtesting/edge_test.py) on synthetic data."""
import math
from datetime import date, datetime

import pandas as pd
import pytest

from src.engines.backtesting import edge_test as et
from src.engines.strategy import prop_sizing as ps


def test_chart_dates_are_new_york_dates_in_summer_and_winter():
    # midnight New York: 04:00 UTC in July (EDT), 05:00 UTC in January (EST)
    import calendar
    jul = calendar.timegm((2020, 7, 15, 4, 0, 0))
    jan = calendar.timegm((2021, 1, 15, 5, 0, 0))
    payload = {"chart": {"result": [{"timestamp": [jul, jan], "indicators": {"quote": [
        {"open": [1, 1], "high": [2, 2], "low": [0.5, 0.5], "close": [1.5, 1.5]}]}}]}}
    df = et.parse_chart(payload)
    assert [d.date() for d in df["date"]] == [date(2020, 7, 15), date(2021, 1, 15)]


@pytest.mark.parametrize("ym,expected", [
    ((2020, 5), date(2020, 4, 21)),      # the negative-price expiry
    ((2026, 1), date(2025, 12, 19)),     # 25 Dec holiday
    ((2026, 12), date(2026, 11, 20)),
])
def test_cl_last_trade_rule(ym, expected):
    assert et.cl_last_trade(*ym) == expected


def _bars(closes, start="2026-01-05"):
    dates = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"date": dates, "open": closes, "high": [c + 0.5 for c in closes],
                         "low": [c - 0.5 for c in closes], "close": closes})


def test_adjust_replaces_roll_gap_with_spot_change():
    closes = [60.0] * 30
    cl = _bars(closes, "2026-01-05")
    rolls = sorted(et.roll_days(cl["date"]))
    r = cl.index[cl["date"] == rolls[0]][0]
    cl.loc[r:, ["open", "high", "low", "close"]] += 3.0        # contango jump at roll
    spot = cl[["date"]].copy()
    spot["close"] = 60.0
    px = et.adjust(cl, spot)
    assert px.attrs["rolls_replaced"] >= 1
    assert abs(px["close"].iloc[-1] - 60.0) < 1e-9             # jump removed
    assert abs((px["high"] - px["close"]).iloc[-1] - 0.5) < 1e-9


def test_entry_is_never_before_publication():
    cl = _bars([60 + 0.1 * i for i in range(80)], "2026-01-05")
    px = et.adjust(cl, None)
    surprise = pd.DataFrame({"period": pd.to_datetime(["2026-02-06", "2026-02-13"]),
                             "surprise_z": [1.0, -1.0]})
    panel = et.weekly_panel(px, surprise)
    for _, r in panel.iterrows():
        # EIA week ending Friday -> published Wednesday; entry >= Thursday
        assert (r["entry_date"] - r["period"]).days >= et.ENTRY_LAG_DAYS


def test_stop_and_gap_through_fills():
    bars = _bars([100, 100, 99, 97, 96, 95, 94])
    bars["open"] = bars["close"].shift(1).fillna(100)        # no gaps
    bars["low"] = bars[["open", "close"]].min(axis=1) - 0.2
    px = et.adjust(bars, None)
    t = et.simulate_trade(px, 0, +1, atr=1.0)                 # stop at 98
    assert t["exit"] == "stop" and t["points"] == pytest.approx(-2.0)
    bars = _bars([100, 100, 100, 100, 100, 100])
    bars.loc[2, ["open", "high", "low", "close"]] = [95, 95.5, 94.5, 95]
    t = et.simulate_trade(et.adjust(bars, None), 0, +1, atr=1.0)
    assert t["exit"] == "stop_gap" and t["points"] == pytest.approx(-5.0)


def test_round_turn_cost():
    assert et.round_turn_cost(1) == pytest.approx(2 * 0.94 + 2 * 1.0)
    assert et.round_turn_cost(2) == pytest.approx(2 * 0.94 + 4 * 1.0)


def test_metrics_drawdown_and_hit_rate():
    m = et.metrics([{"usd": x, "exit": "time"} for x in (100, -50, -70, 200)])
    assert m["n"] == 4 and m["hit_rate"] == 0.5
    assert m["max_dd_usd"] == 120 and m["expectancy_usd"] == 45.0


def test_stop_aware_cap_keeps_stop_inside_dll():
    rules = ps.load_rules()
    dh = rules["accounts"]["ETF_DH_100K"]
    mcl = rules["instruments"]["MCL"]
    out = ps.stop_aware_contracts(dh, mcl, gap_engine_n=5, stop_points=3.0, fraction=0.5)
    # 0.5 x 3500 / 300 = 5 ; 0.9 x 1500 / 300 = 4  -> 4
    assert out["contracts"] == 4 and out["binding"] == "stop<DLL"
    assert out["risk_at_stop_usd"] < dh["dll"]
    phid = rules["accounts"]["PHIDIAS_PREMIUM_100K"]
    assert ps.stop_aware_contracts(phid, mcl, 9, 8.0, 0.25)["contracts"] == 0  # 750/800
    with pytest.raises(ValueError):
        ps.stop_aware_contracts(dh, mcl, 1, 0.0, 0.25)


def test_prop_sim_runs_on_synthetic_trend():
    n = 600
    closes = [50 + 0.05 * i + 0.8 * math.sin(i / 3) for i in range(n)]
    cl = _bars(closes, "2016-01-04")
    px = et.adjust(cl, None)
    periods = pd.date_range("2016-02-05", periods=100, freq="7D")
    surprise = pd.DataFrame({"period": periods, "surprise_z": [-1.5] * len(periods)})
    panel = et.weekly_panel(px, surprise)
    dirs = et.directions(panel, "kippa_reduced")
    r = et.prop_sim(px, panel, dirs, 3.88, fraction=0.5, start_stride=5)
    assert r["starts"] > 0
    total = r["p_pass"] + r["p_fail_dll"] + r["p_fail_trailing"] + r["p_timeout"]
    assert total == pytest.approx(1.0, abs=0.01)
