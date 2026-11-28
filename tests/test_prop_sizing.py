"""Prop MCL sizing: verified-rule presets, formula parity, no signal input."""
import importlib.util
import inspect
from pathlib import Path

import pytest

from src.engines.strategy import prop_sizing as ps

STATS = {"first_date": "2025-11-26", "last_date": "2026-11-25", "last_close": 83.68,
         "n_bars": 251, "atr14": 3.9959, "wk_n": 51, "wk_median": 0.7,
         "wk_p95": 4.57, "wk_max": 7.98}   # /workspace/futures/sizing/market_stats.json, 2026-11-27


def _run(**kw):
    res = ps.PropSizingEngine(stats=STATS, **kw).run()
    assert res.ok, res.error
    return res.data


def test_rules_presets_match_verified_values():
    r = ps.load_rules()["accounts"]
    dh = r["ETF_DH_100K"]
    assert (dh["dd_buffer"], dh["dll"], dh["cap_micros"]) == (3500.0, 1500.0, 20)
    assert r["PHIDIAS_PREMIUM_100K"]["dll"] is None
    assert r["PHIDIAS_PREMIUM_100K"]["cap_micros"] == 140
    assert (r["ETF_DTF_100K"]["dd_buffer"], r["ETF_DTF_100K"]["cap_micros"]) == (5000.0, 3)
    assert ps.load_rules()["instruments"]["MCL"]["usd_per_unit"] == 100.0


def test_dh_mcl_worked_example_1_2_3():
    # /workspace/futures/sizing/worked_examples_2026-11-27.md, gap 4.57
    d = _run()
    assert [x["contracts"] for x in d["accounts"]["ETF_DH_100K"]["rows"]] == [1, 2, 3]


def test_dh_worst_gap_caps_at_one():
    d = _run(gap_basis="wk_max")
    assert [x["contracts"] for x in d["accounts"]["ETF_DH_100K"]["rows"]] == [1, 1, 1]


def test_cl_untradeable_on_dh():
    d = _run(symbol="CL", accounts=["ETF_DH_100K"])
    assert all(x["contracts"] == 0 and x["verdict"] == "UNTRADEABLE"
               for x in d["accounts"]["ETF_DH_100K"]["rows"])


def test_gap_never_touches_dll():
    d = _run()
    for x in d["accounts"]["ETF_DH_100K"]["rows"]:
        assert x["gap_cost_at_n"] < 1500


def test_sizing_takes_no_signal_input():
    code = inspect.getsource(ps).split('"""', 2)[2]   # skip module docstring
    for forbidden in ("suggested_size", "composite_signal", "conviction_0_1",
                      "strategy_recommendation"):
        assert forbidden not in code
    src = code
    params = inspect.signature(ps.size).parameters
    assert set(params) == {"account", "spec", "atr", "gap", "fractions", "buffer", "atr_guard"}
    assert "load_artifact" not in src


REF = Path("/workspace/futures/sizing/sizing_engine.py")


@pytest.mark.skipif(not REF.exists(), reason="reference sizing engine not on this machine")
def test_parity_with_reference_engine():
    spec = importlib.util.spec_from_file_location("ref_sizing", REF)
    ref = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ref)
    rules = ps.load_rules()
    for acct in rules["default_accounts"]:
        for sym in ("MCL", "CL"):
            for gap in (STATS["wk_median"], STATS["wk_p95"], STATS["wk_max"], 2.0):
                mine = ps.size(rules["accounts"][acct], rules["instruments"][sym],
                               STATS["atr14"], gap)
                theirs = ref.size(acct, sym, STATS["atr14"], gap)
                assert [x["contracts"] for x in mine["rows"]] == \
                       [x["contracts"] for x in theirs["rows"]], (acct, sym, gap)
