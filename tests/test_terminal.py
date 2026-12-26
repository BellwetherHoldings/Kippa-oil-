"""
Kippa terminal tests.

Covers the two failure modes that matter on a trading screen: a feed that
is down, and data files that are not there. Neither may take the screen
down, and neither may produce a number that looks real.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api import layers as layer_pkg
from src.api import terminal
from src.api.layers.base import HEALTH_FAILED, HEALTH_OK, HEALTH_STALE, Layer, LayerResult

_REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def client():
    return TestClient(terminal.app)


# --------------------------------------------------------------- basics

def test_health_ok(client):
    body = client.get("/api/health").json()
    assert body["ok"] is True
    assert body["page_present"] is True


def test_page_serves(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Kippa Terminal" in r.text


def test_board_panels_all_carry_a_date_field(client):
    board = client.get("/api/board").json()
    assert board["panels"], "board returned no panels"
    for panel in board["panels"]:
        assert "as_of" in panel
        assert "age_days" in panel
        assert panel["help"], f"{panel['key']} has no plain-words help"


def test_board_never_invents_a_value_for_a_missing_artifact(client, monkeypatch):
    monkeypatch.setattr(terminal, "DATA_DIR", _REPO_ROOT / "tests" / "_nonexistent")
    board = client.get("/api/board").json()
    for panel in board["panels"]:
        assert panel["missing"] is True
        assert panel["value"] is None, "a missing artifact produced a number"


def test_no_data_files_at_all_still_renders(client, monkeypatch, tmp_path):
    """Empty data dir: the screen degrades, it does not 500."""
    monkeypatch.setattr(terminal, "DATA_DIR", tmp_path)
    assert client.get("/").status_code == 200
    board = client.get("/api/board")
    assert board.status_code == 200
    assert board.json()["price"]["available"] is False


def test_price_block_reports_gaps_rather_than_filling_them(client):
    price = client.get("/api/board").json()["price"]
    if not price["available"]:
        pytest.skip("no price file in this checkout")
    dates = [p["date"] for p in price["series"]]
    assert len(dates) == len(set(dates)), "duplicate dates in price series"
    assert dates == sorted(dates), "price series is not in date order"


# --------------------------------------------------------------- layers

def test_layers_are_discovered_automatically(client):
    body = client.get("/api/layers").json()
    keys = {layer["key"] for layer in body["layers"]}
    assert "eia_report_days" in keys, "the worked example layer was not found"
    assert body["import_errors"] == []


def test_every_layer_declares_its_contract(client):
    for layer in client.get("/api/layers").json()["layers"]:
        assert layer["name"] and layer["source"]
        assert layer["render"] in {"price_line", "price_markers", "panel"}
        assert layer["refresh_minutes"] > 0
        assert layer["help_text"], f"{layer['key']} has no plain-words help"


def test_unknown_layer_404s(client):
    assert client.get("/api/layers/not_a_real_layer").status_code == 404


def test_a_layer_that_raises_is_isolated():
    """One broken layer reports itself broken; it does not raise."""

    class Exploding(Layer):
        name = "exploding"
        def load(self):
            raise RuntimeError("feed is down")

    result = Exploding().safe_load()
    assert result.health == HEALTH_FAILED
    assert "feed is down" in result.message
    assert result.points == []


def test_a_layer_with_no_date_is_rejected():
    """No date, no display — an undated number must not render as fresh."""

    class Undated(Layer):
        name = "undated"
        def load(self):
            return LayerResult(as_of=None, points=[{"x": 1}], summary="looks fine")

    result = Undated().safe_load()
    assert result.health == HEALTH_FAILED
    assert "no date" in result.message.lower()


def test_old_data_is_marked_stale_not_fresh():
    class Ancient(Layer):
        name = "ancient"
        stale_after_days = 5
        def load(self):
            return LayerResult(as_of="2020-01-01", summary="old")

    result = Ancient().safe_load()
    assert result.health == HEALTH_STALE
    assert "old" in result.message.lower()


def test_fresh_data_stays_ok():
    from datetime import date

    class Fresh(Layer):
        name = "fresh"
        def load(self):
            return LayerResult(as_of=date.today().isoformat(), summary="new")

    assert Fresh().safe_load().health == HEALTH_OK


def test_broken_layer_file_does_not_break_discovery(tmp_path, monkeypatch):
    """A layer file with a syntax error is reported, not fatal."""
    bad = Path(layer_pkg.__file__).parent / "zz_tmp_broken_layer.py"
    bad.write_text("this is not valid python <<<\n")
    try:
        found = layer_pkg.discover()
        assert any(l.key() == "eia_report_days" for l in found), \
            "a broken file stopped the good layers from loading"
        assert "zz_tmp_broken_layer" in layer_pkg.import_errors
    finally:
        bad.unlink(missing_ok=True)


def test_gulf_layer_serves_from_cache_when_the_feed_is_down(monkeypatch):
    """Feed down: fall back to the saved copy and say so. Never a blank panel."""
    from src.api.layers import gulf_imports as gi

    if not gi._CACHE.exists():
        pytest.skip("no cached gulf import data in this checkout")

    def boom(*_a, **_k):
        raise OSError("network unreachable")

    monkeypatch.setattr(gi, "_fetch_all", boom)
    monkeypatch.setattr(gi, "_cache_is_due", lambda _m: True)

    result = gi.GulfImports().safe_load()
    assert result.points, "cache fallback produced no data"
    assert result.as_of is not None
    assert result.extra.get("served_from") == "cache"
    assert "network unreachable" in result.extra.get("fetch_error", "")


def test_gulf_layer_without_a_key_or_cache_fails_honestly(monkeypatch, tmp_path):
    from src.api.layers import gulf_imports as gi

    monkeypatch.setattr(gi, "_CACHE", tmp_path / "nope.csv")
    monkeypatch.delenv("EIA_API_KEY", raising=False)

    result = gi.GulfImports().safe_load()
    assert result.health == HEALTH_FAILED
    assert result.as_of is None
    assert not result.points


# ------------------------------------------------------- honesty & safety

def test_backtest_verdict_is_always_present_next_to_the_signal(client):
    edge = client.get("/api/board").json()["edge"]
    assert "headline" in edge and edge["headline"]
    assert "detail" in edge


def test_integrity_block_surfaces_unscored_events(client):
    integrity = client.get("/api/board").json()["integrity"]
    assert "notes" in integrity and isinstance(integrity["notes"], list)
    assert integrity["count"] == len(integrity["notes"])


def test_understated_panel_carries_a_caveat(client):
    """A score suppressed by unscored events must not render as reassuring."""
    geo = next(p for p in client.get("/api/board").json()["panels"] if p["key"] == "geo")
    unscored = geo["sub"] and "not counted" in geo["sub"]
    if unscored:
        assert geo["caveat"], "geo score is understated but carries no caveat"
        assert "understated" in geo["caveat"].lower()


def test_terminal_binds_localhost_only():
    assert terminal.HOST == "127.0.0.1"


def test_terminal_exposes_no_write_or_order_routes():
    """Read-only by construction: no POST/PUT/DELETE, nothing order-shaped."""
    banned = {"POST", "PUT", "PATCH", "DELETE"}
    for route in terminal.app.routes:
        methods = getattr(route, "methods", set()) or set()
        assert not (methods & banned), f"{route.path} exposes {methods & banned}"
        assert not any(
            word in route.path.lower()
            for word in ("order", "trade", "execute", "buy", "sell", "broker")
        ), f"{route.path} looks order-shaped"


def test_terminal_never_serves_a_secret(client):
    """No endpoint may leak the contents of .env."""
    for path in ("/", "/api/board", "/api/layers", "/api/health"):
        body = client.get(path).text
        assert "EIA_API_KEY" not in body
        assert "PLATFORM_API_KEYS" not in body


def test_page_meets_the_accessibility_floor():
    """The requirements the owner set, asserted rather than assumed."""
    page = (Path(terminal.__file__).parent / "terminal.html").read_text()
    assert 'lang="en"' in page
    assert "viewport" in page
    assert 'aria-live' in page
    assert "prefers-color-scheme" in page
    assert "--fs:15px" in page, "base text must be at least 14px"
    assert 'data-size="large"' in page and 'data-size="xlarge"' in page
    assert "skip" in page, "no skip-to-content link"
    # direction must never be colour alone: symbols ride along
    assert "▲" in page and "▼" in page


# ---------------------------------------------------------------------------
# The geo panel must warn when the number is understated and stay quiet when
# it is not. Keying the warning off len(unscored_events) failed that: events
# excluded from the score ON PURPOSE lit the alarm permanently, and an alarm
# that never clears teaches the reader to skip it.
# ---------------------------------------------------------------------------

def _geo(**over):
    base = {"measurement_complete": True, "unmeasured_event_count": 0,
            "unmeasured_seaborne_trade_share": 0, "unmeasured_severity_max": None,
            "excluded_by_design_count": 0, "excluded_by_design": [],
            "risk_level": "elevated", "unscored_events": []}
    base.update(over)
    return {"data": base}


def test_measurement_failure_raises_the_alarm():
    from src.api import terminal as tm
    geo = _geo(measurement_complete=False, unmeasured_event_count=2,
               unmeasured_seaborne_trade_share=0.34, unmeasured_severity_max=10,
               unscored_events=[{"id": "a"}, {"id": "b"}])
    caveat = tm._geo_caveat(geo)
    assert caveat and "understated" in caveat
    assert "34%" in caveat, "unmeasured chokepoint exposure must be stated"
    assert "not measured" in caveat and "all clear" not in caveat.split("not 'all clear'")[0]
    assert tm._geo_note(geo) is None, "the caveat already carries it"
    assert "could not be measured" in tm._geo_sub(geo)


def test_deliberate_exclusions_do_not_raise_the_alarm():
    """A fully measured panel must not be painted as understated."""
    from src.api import terminal as tm
    geo = _geo(excluded_by_design_count=5,
               excluded_by_design=[{"id": f"e{i}", "reason": "out of scope"}
                                   for i in range(5)],
               unscored_events=[{"id": f"e{i}"} for i in range(5)])
    assert tm._geo_caveat(geo) is None, (
        "events excluded by design are not a measurement failure and must not "
        "trigger the understated treatment"
    )
    note = tm._geo_note(geo)
    assert note and "Not a gap" in note
    assert "out of scope by design" in tm._geo_sub(geo)


def test_a_clean_board_says_nothing_extra():
    from src.api import terminal as tm
    geo = _geo()
    assert tm._geo_caveat(geo) is None
    assert tm._geo_note(geo) is None
    assert tm._geo_sub(geo) == "elevated"


def test_note_never_changes_panel_tone_in_the_page():
    """caveat gets the amber border; note must not."""
    page = (Path(__file__).resolve().parents[1] / "src" / "api"
            / "terminal.html").read_text()
    assert 'p.caveat?' in page and 'border-color:var(--warn)' in page
    note_block = page.split("p.note?")[1][:160]
    assert "var(--warn)" not in note_block, (
        "a neutral scope note must not borrow the warning colour"
    )
    assert "Scope:" in note_block
