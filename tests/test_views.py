"""Domain views: the drill-down behind each panel.

Same contract as layers, one level up. The honesty rules are the point:
a view that cannot date its data is not drawn, a view that raises takes
only itself down, and nothing here recomputes a score.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api import views as view_pkg
from src.api.terminal import app
from src.api.views.base import Metric, View, ViewDetail

client = TestClient(app)
ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- discovery

def test_views_are_discovered_without_import_errors():
    found = view_pkg.discover()
    assert found, "no views discovered"
    assert view_pkg.import_errors == {}, view_pkg.import_errors


def test_the_domains_the_user_asked_for_all_exist():
    keys = {v.key() for v in view_pkg.discover()}
    for wanted in ("overall", "geopolitical", "supply_chain", "refineries",
                   "macro", "positioning"):
        assert wanted in keys, f"missing domain: {wanted}"


def test_every_view_declares_its_contract():
    for v in view_pkg.discover():
        d = v.describe()
        assert d["title"], f"{v.key()} has no title"
        assert d["help"], f"{v.key()} has no help text"
        assert v.artifact, f"{v.key()} names no source artifact"


def test_nav_is_ordered_deterministically():
    a = [v.key() for v in view_pkg.discover()]
    b = [v.key() for v in view_pkg.discover()]
    assert a == b
    assert a[0] == "overall", "the overall picture must come first"


# ------------------------------------------------------------------ honesty

def test_every_view_dates_its_data_or_is_marked_failed():
    for v in view_pkg.discover():
        d = v.safe_detail()
        if d.health == "failed":
            assert d.message, f"{v.key()} failed with no explanation"
        else:
            assert d.as_of, f"{v.key()} rendered without a date"


def test_every_metric_carries_a_date_or_says_it_has_none():
    """A number with no date must not look measured."""
    for v in view_pkg.discover():
        for m in v.safe_detail().metrics:
            assert m.label
            if m.value is not None:
                assert m.as_of or m.context, (
                    f"{v.key()}/{m.label} has a value, no date and no context"
                )


def test_a_view_that_raises_is_isolated():
    class Exploding(View):
        title, artifact, help_text = "boom", "nope", "h"

        def detail(self):
            raise RuntimeError("deliberate")

    d = Exploding().safe_detail()
    assert d.health == "failed" and "deliberate" in d.message


def test_a_view_with_no_date_is_refused():
    class Undated(View):
        title, artifact, help_text = "undated", "x", "h"

        def detail(self):
            return ViewDetail(as_of=None, headline=1)

    d = Undated().safe_detail()
    assert d.health == "failed" and "no date" in d.message.lower()


def test_stale_data_is_labelled_stale_not_served_as_fresh():
    class Old(View):
        title, artifact, help_text = "old", "x", "h"
        stale_after_days = 1

        def detail(self):
            return ViewDetail(as_of="2020-01-01", headline=1)

    assert Old().safe_detail().health == "stale"


def test_a_missing_artifact_never_becomes_a_number():
    class Ghost(View):
        title, artifact, help_text = "ghost", "definitely_not_a_real_artifact", "h"

        def detail(self):
            got = self.load_artifact()
            return ViewDetail(as_of=None if got is None else "2026-01-01",
                              headline=None if got is None else 1)

    assert Ghost().load_artifact() is None, "absent must stay absent, not {}"
    assert Ghost().safe_detail().health == "failed"


def test_a_broken_view_file_does_not_break_discovery():
    probe = ROOT / "src" / "api" / "views" / "zz_tmp_broken_view.py"
    probe.write_text("raise ImportError('deliberately broken')\n")
    try:
        found = view_pkg.discover()
        assert found, "one bad file took the whole nav down"
        assert "zz_tmp_broken_view" in view_pkg.import_errors
    finally:
        probe.unlink()


# ----------------------------------------------------------------- the API

def test_views_endpoint_lists_the_nav():
    r = client.get("/api/views")
    assert r.status_code == 200
    body = r.json()
    assert body["views"] and body["import_errors"] == []


def test_each_view_endpoint_answers_with_its_contract():
    for v in view_pkg.discover():
        r = client.get(f"/api/views/{v.key()}")
        assert r.status_code == 200, v.key()
        b = r.json()
        for field in ("title", "help", "as_of", "health", "metrics", "notes", "doc"):
            assert field in b, f"{v.key()} response missing {field}"


def test_unknown_view_is_a_clean_404():
    r = client.get("/api/views/not-a-real-domain")
    assert r.status_code == 404 and "error" in r.json()


def test_views_never_serve_a_secret():
    import os
    secrets = [s for s in (os.getenv("EIA_API_KEY"), os.getenv("PLATFORM_API_KEYS"))
               if s]
    if not secrets:
        pytest.skip("no secrets configured in this environment")
    blob = json.dumps([client.get(f"/api/views/{v.key()}").json()
                       for v in view_pkg.discover()])
    for s in secrets:
        assert s not in blob


# -------------------------------------------------------- domain specifics

def test_positioning_refuses_to_invent_a_history_it_does_not_have():
    """The engine holds 156 weeks but publishes one. A chart from one point
    would be a fabrication, so the view must say so instead of drawing it."""
    d = view_pkg.get("positioning").safe_detail()
    if d.health == "failed":
        pytest.skip("market_sentiment not published")
    assert not d.series, "positioning must not synthesise a trend line"
    assert any("NO HISTORY" in n for n in d.notes)
    assert any("resting stop" in n or "not a live view" in n.lower() or
               "does not tell you orders are coming" in n for n in d.notes), (
        "must state that it cannot see stops or large orders"
    )


def test_geopolitical_view_surfaces_unmeasured_exposure():
    d = view_pkg.get("geopolitical").safe_detail()
    if d.health == "failed":
        pytest.skip("geopolitical_risk not published")
    geo = json.loads((ROOT / "data" / "geopolitical_risk.json").read_text())["data"]
    if geo.get("measurement_complete") is False:
        assert any("MEASUREMENT INCOMPLETE" in n for n in d.notes)
    else:
        assert any("measured" in n for n in d.notes)


def test_overall_view_keeps_the_edge_verdict_next_to_the_signal():
    d = view_pkg.get("overall").safe_detail()
    if d.health == "failed":
        pytest.skip("system_run not published")
    assert any("EDGE VERDICT" in n for n in d.notes), (
        "the no-edge finding must travel with the headline numbers"
    )


def test_refineries_flags_a_measure_pinned_at_its_extreme():
    d = view_pkg.get("refineries").safe_detail()
    if d.health == "failed":
        pytest.skip("supply_chain_stress not published")
    pinned = [m for m in d.metrics if "range" in (m.extreme or "")]
    assert pinned, "utilization must be shown against its own 3-year range"


# ------------------------------------------------------------ presentation

def test_tone_is_never_the_only_signal_in_the_page():
    page = (ROOT / "src" / "api" / "terminal.html").read_text()
    block = page.split("function mline")[1][:700]
    assert "good:" in block and "bad:" in block
    for sym in ("▼", "▲", "◆", "■"):
        assert sym in block, f"tone {sym} missing: colour would be carrying it alone"


def test_domain_nav_marks_the_current_domain_for_screen_readers():
    page = (ROOT / "src" / "api" / "terminal.html").read_text()
    assert 'aria-current=' in page
    assert 'id="domainNav"' in page and 'aria-label="Choose a domain to open"' in page
