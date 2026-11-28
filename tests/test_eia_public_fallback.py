"""EIA no-key fallback: routing and series-id parsing (no network)."""
import pandas as pd

from src.data import eia_client


def test_split_series_id():
    assert eia_client._split_series_id("PET.WPULEUS3.W") == ("WPULEUS3", "w")
    assert eia_client._split_series_id("PET.RWTC.D") == ("RWTC", "d")


def test_no_key_routes_to_public_xls(monkeypatch):
    monkeypatch.delenv("EIA_API_KEY", raising=False)
    calls = []

    def fake(code, freq, start="2010-01-01"):
        calls.append((code, freq))
        return pd.DataFrame({"period": pd.to_datetime(["2026-11-13", "2026-11-20"]),
                             "value": [417797.0, 418906.0]})

    monkeypatch.setattr(eia_client, "_public_xls", fake)
    inv = eia_client.get_crude_inventories()
    assert calls[-1] == ("WCESTUS1", "w")
    assert inv["weekly_change"].iloc[-1] == 1109.0
    wti = eia_client.get_wti_prices()
    assert list(wti.columns) == ["date", "close"] and calls[-1] == ("RWTC", "d")
    eia_client.get_series("PET.WCRIMUS2.W")
    assert calls[-1] == ("WCRIMUS2", "w")


def test_has_api_key_is_boolean(monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "dummy-not-a-real-key")
    assert eia_client.has_api_key() is True
