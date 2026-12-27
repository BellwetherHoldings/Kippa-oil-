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
        assert v.artifact or v.source_file, (
            f"{v.key()} names no source artifact and no source file; every "
            f"view must declare where its numbers come from")
        if v.artifact:
            assert not v.artifact.endswith(".json"), (
                f"{v.key()}: artifact is a stem, .json is appended")
        if v.source_file:
            assert "." in v.source_file, (
                f"{v.key()}: source_file should be a filename with an "
                f"extension, not a stem")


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

def test_positioning_draws_real_history_or_says_it_has_none():
    """The engine now persists its 156 weekly reports. Either the series is
    real and dated, or the view says the file is missing — never a line
    inferred from a single point."""
    d = view_pkg.get("positioning").safe_detail()
    if d.health == "failed":
        pytest.skip("market_sentiment not published")
    if d.series:
        assert len(d.series) >= 52, "too few points to call a trend"
        assert d.series_label, "a drawn series must say what it is"
        for pt in d.series:
            assert pt["date"] and pt["value"] is not None
        dates = [p["date"] for p in d.series]
        assert dates == sorted(dates), "series must be in date order"
        assert len(dates) == len(set(dates)), "duplicate weeks in the series"
    else:
        assert any("NO SERIES" in n for n in d.notes), (
            "with no file the view must say so, not draw a guess"
        )


def test_positioning_markers_are_point_in_time_not_hindsight():
    """A marker must mean 'this was already extreme then', not 'this looks
    extreme now that we know the whole window'."""
    d = view_pkg.get("positioning").safe_detail()
    if not d.series:
        pytest.skip("no positioning history in this checkout")
    dates = {p["date"] for p in d.series}
    for m in d.markers:
        assert m["date"] in dates, "a marker must sit on a real observation"
        assert "z " in m["label"], "a marker must show the reading that earned it"
    # the first TRAILING_WEEKS observations cannot be scored: nothing precedes
    # them. If any marker lands there, the window is reaching into the future.
    from src.api.views.positioning import TRAILING_WEEKS
    early = {p["date"] for p in d.series[:TRAILING_WEEKS]}
    assert not (early & {m["date"] for m in d.markers}), (
        "a marker inside the first trailing window means the z was computed "
        "with data from after the point it describes"
    )


def test_positioning_still_states_what_it_cannot_see():
    """Having a trend line must not quietly imply it can see order flow."""
    d = view_pkg.get("positioning").safe_detail()
    if d.health == "failed":
        pytest.skip("market_sentiment not published")
    assert any("resting stop" in n or "does not tell you orders are coming" in n
               for n in d.notes), (
        "must still state that it cannot see stops or large orders"
    )


def test_published_history_stores_no_z_score():
    """A stored z would be computed against the whole window, so every row
    would carry a number unknowable on its own date. Keep it out of the file."""
    path = ROOT / "data" / "cftc_positioning.csv"
    if not path.exists():
        pytest.skip("history not generated in this checkout")
    header = path.read_text().splitlines()[0].lower()
    for banned in ("z_score", "zscore", "_z", "signal", "percentile"):
        assert banned not in header, (
            f"'{banned}' in the history header: a derived score stored per row "
            f"invites exactly the lookahead this file exists to avoid"
        )
    assert "date" in header and "net_noncommercial_contracts" in header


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


def test_every_card_the_terminal_renders_is_screen_reader_labelled():
    """An end-to-end check found 7 of 9 cards labelled: the board panels had
    aria-labels, the two DOMAIN cards did not. A card announced as an unnamed
    group has to be read character by character to identify."""
    page = (ROOT / "src" / "api" / "terminal.html").read_text()
    # the board panel path
    assert 'class="card" role="listitem"' in page
    # both domain-card paths
    assert page.count('class="card" role="region" aria-label=') == 2, (
        "a domain card is rendered without aria-label")
    assert "headLabel" in page and "metricLabel" in page


def test_the_domain_label_names_the_domain_and_its_headline():
    page = (ROOT / "src" / "api" / "terminal.html").read_text()
    assert "d.headline_label" in page and "d.level" in page, (
        "the label must carry the headline, not just the title")


def test_the_overall_view_says_which_engines_feed_the_signal():
    """Weights v5 retired supply_chain_stress, market_sentiment and
    macro_conditions as composite components. Those engines still run and
    still belong on the screen — but shown beside the composite with no
    marking, a reader would reasonably assume they drive it. They do not."""
    import json as _json
    from src.api import views as _vp
    weights = _json.loads((ROOT / "config" / "weights.json").read_text())
    declared = set(weights["weights"])
    d = _vp.get("overall").safe_detail()
    labels = {"Geopolitical risk": "geopolitical_risk",
              "Supply chain stress": "supply_chain_stress",
              "Market sentiment": "market_sentiment",
              "Macro conditions": "macro_conditions"}
    seen = 0
    for mtr in d.metrics:
        comp = labels.get(mtr.label)
        if comp is None or mtr.value is None:
            continue
        seen += 1
        if comp in declared:
            assert "Feeds the signal" in mtr.context, mtr.label
        else:
            assert "NOT a signal input" in mtr.context, (
                f"{mtr.label} is not a composite component but the screen "
                f"does not say so")
    assert seen >= 3, "expected the engine headline rows"


def test_the_feeds_the_signal_marking_is_read_from_the_weights_file():
    """Hardcoding the list would drift the moment the composition changes
    again — which it did twice in one day."""
    src = (ROOT / "src" / "api" / "views" / "overall.py").read_text()
    assert "weights.json" in src and "in_composite" in src
