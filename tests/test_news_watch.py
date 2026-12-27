"""News ingestion may read the registry. It may never write it.

Roadmap item `news-ingestion`, built to remove the CAUSE of this platform's
worst published error: evidence aged out silently and nobody was told, so a
closed Strait of Hormuz scored zero and rendered as calm.

THE LOAD-BEARING TEST HERE IS test_the_registry_is_never_written. The registry
is hand-curated and source-validated — every value carries a publisher, a
publication date, and a claim quoting its source. An automated feed with write
access would eventually overwrite well-sourced evidence with something weaker,
which is exactly the mistake made BY HAND earlier in this session when a
two-month-old import series was nearly used to overrule a Kpler reading two
months newer. Doc 001 invariant 8.

The second property: a source that did not answer must not look like a source
with no news. The first version of this module returned [] for both and
reported both as "no results" — the unmeasured-reads-as-fine defect,
reintroduced in the code written to address a different instance of it.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

import src.intelligence.geopolitical.news_watch as nw

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "src" / "intelligence" / "geopolitical" / "events.json"


# ------------------------------------------------- the registry is read-only

def test_the_registry_is_never_written():
    """Run everything that touches the registry and prove the bytes are
    identical afterwards."""
    before = REGISTRY.read_bytes()
    nw.staleness_report()
    nw.build_review_queue(with_news=False)
    assert REGISTRY.read_bytes() == before, (
        "events.json changed; nothing in this module may write the registry")


def test_no_write_path_to_the_registry_exists_in_the_source():
    src = (ROOT / "src" / "intelligence" / "geopolitical"
           / "news_watch.py").read_text()
    for forbidden in ("REGISTRY.write_text", "REGISTRY.write_bytes",
                      "REGISTRY.open('w'", 'REGISTRY.open("w"'):
        assert forbidden not in src, f"found a registry write: {forbidden}"


def test_the_queue_says_it_is_only_a_queue():
    q = nw.build_review_queue(with_news=False)
    assert q["registry_is_read_only_here"] is True
    assert "by hand" in q["how_to_act"]
    assert "Nothing automated" in q["how_to_act"]


# ----------------------------------------------------- staleness is reliable

def test_staleness_uses_the_rubrics_own_thresholds():
    """Not a second copy of 14/60 — if the rubric changes, this follows."""
    from src.intelligence.geopolitical.severity_rubric import (
        FULL_TRUST_DAYS, MEASUREMENT_HORIZON_DAYS)
    s = nw.staleness_report()
    assert s["full_trust_days"] == FULL_TRUST_DAYS
    assert s["horizon_days"] == MEASUREMENT_HORIZON_DAYS


def test_every_event_is_classified_and_none_is_skipped():
    reg = json.loads(REGISTRY.read_text())
    s = nw.staleness_report()
    assert len(s["events"]) == len(reg["events"]), (
        "an event vanished from the report; a skipped event is an event "
        "nobody is watching")
    for r in s["events"]:
        assert r["state"] in ("fresh", "decaying", "past_horizon", "undated")


def test_an_undated_event_is_not_called_fresh():
    """Four events have no dated source. 'No date' must never read as 'new'."""
    for r in nw.staleness_report()["events"]:
        if r["newest_source"] is None:
            assert r["state"] == "undated"
            assert r["confidence_factor"] is None
            assert r["event"] in nw.staleness_report()["needs_attention"]


def test_staleness_tracks_the_clock():
    """Run it far in the future: everything must age out, nothing stay fresh."""
    future = date.today() + timedelta(days=400)
    s = nw.staleness_report(future)
    assert s["counts"].get("fresh", 0) == 0
    assert all(r["state"] in ("past_horizon", "undated") for r in s["events"])


def test_staleness_needs_no_network(monkeypatch):
    """The reliable half must work when every source is down."""
    monkeypatch.setattr(nw, "_get", lambda url: (None, "network disabled"))
    s = nw.staleness_report()
    assert s["events"] and s["counts"]


# ------------------------------------- a silent source is not a quiet world

def test_a_refused_source_is_reported_as_unavailable_not_empty(monkeypatch):
    monkeypatch.setattr(nw, "_get", lambda url: (None, "HTTPError: 403"))
    d = nw.discover(["hormuz-closure-2026"], use_gdelt=False)
    for name, s in d["sources"].items():
        assert s["status"] == nw.SOURCE_UNAVAILABLE
        assert s["reason"]
    assert d["coverage_is_incomplete"] is True
    assert d["sources_unavailable"]


def test_a_rate_limited_gdelt_is_an_error_not_zero_articles(monkeypatch):
    """GDELT answers a throttled request with prose. Parsing that as 'no
    articles' would be a lie about what happened."""
    monkeypatch.setattr(nw, "_get",
                        lambda url: (b"Please limit requests to one every 5 "
                                     b"seconds", None))
    monkeypatch.setattr(nw, "_last_gdelt_call", 0.0)
    arts, err = nw._gdelt("test", 1)
    assert arts == [] and err and "refused" in err


def test_a_working_source_is_not_marked_incomplete(monkeypatch):
    feed = (b"<rss><channel><item><title>Hormuz tanker struck</title>"
            b"<link>https://www.aljazeera.com/x</link>"
            b"<pubDate>Sat, 26 Dec 2026 10:00:00 GMT</pubDate>"
            b"<description>A tanker was struck in the strait.</description>"
            b"</item></channel></rss>")
    monkeypatch.setattr(nw, "_get", lambda url: (feed, None))
    d = nw.discover(["hormuz-closure-2026"], use_gdelt=False)
    assert d["coverage_is_incomplete"] is False
    assert len(d["leads"]) == len(nw.RSS_FEEDS)
    assert d["leads"][0]["published"] == "2026-12-26"
    assert d["leads"][0]["matched_terms"] == ["hormuz"]


# -------------------------------------------- a headline is not evidence

def test_every_lead_is_labelled_as_a_lead(monkeypatch):
    feed = (b"<rss><channel><item><title>Hormuz closed</title>"
            b"<link>https://www.aljazeera.com/y</link>"
            b"<pubDate>Sat, 26 Dec 2026 10:00:00 GMT</pubDate>"
            b"<description>x</description></item></channel></rss>")
    monkeypatch.setattr(nw, "_get", lambda url: (feed, None))
    for lead in nw.discover(["hormuz-closure-2026"], use_gdelt=False)["leads"]:
        assert lead["evidence_status"] == (
            "lead_only_requires_reading_the_article")


def test_the_caveat_states_why_a_lead_cannot_be_evidence(monkeypatch):
    monkeypatch.setattr(nw, "_get", lambda url: (None, "offline"))
    d = nw.discover(["hormuz-closure-2026"], use_gdelt=False)
    assert "quotes its source" in d["caveat"]


def test_every_tracked_event_has_search_terms():
    reg = json.loads(REGISTRY.read_text())
    for ev in reg["events"]:
        assert ev["id"] in nw.EVENT_TERMS, (
            f"{ev['id']} has no RSS search terms — it would never surface")
        assert ev["id"] in nw.EVENT_QUERIES, f"{ev['id']} has no GDELT query"
