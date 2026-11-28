"""CFTC COT fetch: annual-file parsing, scoring, and Socrata -> annual fallback (no network)."""
import pandas as pd
import pytest

from src.intelligence.market_sentiment import engine as ms

HEADER = ('"Market and Exchange Names","As of Date in Form YYMMDD","As of Date in Form YYYY-MM-DD",'
          '"CFTC Contract Market Code","CFTC Market Code in Initials","CFTC Region Code",'
          '"CFTC Commodity Code","Open Interest (All)","Noncommercial Positions-Long (All)",'
          '"Noncommercial Positions-Short (All)"')
# Two real NYMEX WTI rows from deacot2026.zip (fetched 2026-11-28) plus a non-WTI row.
SAMPLE = "\n".join([
    HEADER,
    '"WTI-PHYSICAL - NEW YORK MERCANTILE EXCHANGE",261117,2026-11-17,067651,NYME,01,067 , 1869789,  303469,  240333',
    '"WTI-PHYSICAL - NEW YORK MERCANTILE EXCHANGE",261110,2026-11-10,067651,NYME,01,067 , 1917473,  316374,  242392',
    '"GOLD - COMMODITY EXCHANGE INC.",261117,2026-11-17,088691,CMX,01,088 , 500000,  200000,  50000',
])


def test_parse_annual_keeps_only_wti():
    df = ms.parse_annual_file(SAMPLE)
    assert len(df) == 2
    clean = ms.clean_history(df)
    last = clean.iloc[-1]
    assert str(last["date"].date()) == "2026-11-17"
    assert last["noncomm_positions_long_all"] - last["noncomm_positions_short_all"] == 63136


def test_parse_annual_rejects_wrong_layout():
    with pytest.raises(ValueError):
        ms.parse_annual_file('"a","b"\n1,2')


def _synthetic(n=60):
    dates = pd.date_range("2025-09-02", periods=n, freq="7D")
    longs = [300000 + 1000 * i for i in range(n)]
    return pd.DataFrame({"date": dates, "noncomm_positions_long_all": longs,
                         "noncomm_positions_short_all": [200000] * n,
                         "open_interest_all": [1_800_000] * n})


def test_score_bounds_and_direction():
    sc = ms.score_positioning(ms.clean_history(_synthetic()))
    assert -1.0 <= sc["signal"] <= 1.0
    assert sc["signal"] > 0          # rising net length -> latest above mean
    assert sc["change_4w"] == 4000


def test_score_needs_a_year():
    with pytest.raises(ValueError):
        ms.score_positioning(ms.clean_history(_synthetic(30)))


def test_falls_back_to_annual_files(monkeypatch):
    def boom(*a, **k):
        raise ConnectionError("socrata down")
    seen = {}

    def annual(years, timeout=60):
        seen["years"] = years
        return _synthetic()

    monkeypatch.setattr(ms, "fetch_cot_socrata", boom)
    monkeypatch.setattr(ms, "fetch_cot_annual", annual)
    res = ms.MarketSentimentEngine().run()
    assert res.ok, res.error
    assert res.data["source"] == "annual_files"
    assert len(seen["years"]) == 4
    assert any("annual history files" in w for w in res.warnings)
