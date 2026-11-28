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


def test_key_set_uses_keyed_api(monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "k-TESTKEY-123")
    monkeypatch.setattr(eia_client, "_paginate_eia", lambda url, params: [
        {"period": "2026-11-13", "value": "417797"},
        {"period": "2026-11-20", "value": "418906"}])
    monkeypatch.setattr(eia_client, "_public_xls",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no fallback")))
    inv = eia_client.get_crude_inventories()
    assert inv["weekly_change"].iloc[-1] == 1109.0
    assert eia_client._SOURCE_LOG["WCESTUS1"]["path"] == "keyed_api"


def test_keyed_failure_falls_back_without_leaking_key(monkeypatch):
    key = "k-SECRET-should-never-appear"
    monkeypatch.setenv("EIA_API_KEY", key)

    def fail(url, params):
        raise RuntimeError(f"EIA API request failed (endpoint: {url}, status: 403) {key}")

    def public(code, freq, start="2010-01-01"):
        eia_client._SOURCE_LOG[code] = {"path": "public_xls"}
        return pd.DataFrame({"period": pd.to_datetime(["2026-11-20"]), "value": [418906.0]})

    monkeypatch.setattr(eia_client, "_paginate_eia", fail)
    monkeypatch.setattr(eia_client, "_public_xls", public)
    eia_client.get_crude_inventories()
    entry = eia_client._SOURCE_LOG["WCESTUS1"]
    assert entry["path"] == "public_xls"
    assert key not in str(entry) and "<redacted>" in entry["keyed_api_error"]


def test_source_log_never_contains_key(monkeypatch, tmp_path):
    key = "k-SECRET-xyz"
    monkeypatch.setenv("EIA_API_KEY", key)
    monkeypatch.setattr(eia_client, "DATA_DIR", tmp_path)
    eia_client._write_source_log()
    text = (tmp_path / "eia_source.json").read_text()
    assert key not in text and '"api_key_configured": true' in text
