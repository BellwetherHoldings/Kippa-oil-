"""Dated-source schema for the geopolitical registry and chokepoint observations."""
import json
from datetime import date, timedelta

import pytest

from src.intelligence.geopolitical import strait_status as ss

REF = {"url": "https://example.org/briefing.pdf", "published": "2026-11-27",
       "publisher": "Example", "claim": "clearance 55% of pre-war"}


def _obs(**over):
    base = dict(strait_status="partially_open", change_from_previous="more_open",
                estimated_shipping_capacity_percent=55, commercial_shipping="limited",
                military_risk="extreme", insurance_risk="extreme",
                expected_supply_impact="bullish", confidence=0.7, summary="t",
                sources=[REF["url"]], source_refs=[dict(REF)])
    base.update(over)
    return base


def test_valid_source_refs_pass():
    assert ss.validate_status(_obs(), require_source_refs=True) == []


@pytest.mark.parametrize("field", ["url", "published", "publisher", "claim"])
def test_each_source_field_required(field):
    ref = dict(REF); ref.pop(field)
    with pytest.raises(ss.StatusValidationError):
        ss.validate_status(_obs(source_refs=[ref]))


def test_future_publication_date_rejected():
    ref = dict(REF, published=(date.today() + timedelta(days=2)).isoformat())
    with pytest.raises(ss.StatusValidationError):
        ss.validate_status(_obs(source_refs=[ref]))


def test_required_mode_rejects_missing_refs():
    obj = _obs(); obj.pop("source_refs")
    assert ss.validate_status(obj) == []            # legacy entries still load
    with pytest.raises(ss.StatusValidationError):
        ss.validate_status(obj, require_source_refs=True)


def test_capacity_must_match_its_basis():
    good = {"metric": "Total Hormuz clearance, 7d avg", "unit": "kbd",
            "value": 9507, "baseline": 17149, "publisher_percent": 55}
    ss.validate_status(_obs(capacity_basis=good))
    with pytest.raises(ss.StatusValidationError):
        ss.validate_status(_obs(estimated_shipping_capacity_percent=45, capacity_basis=good))


def test_newest_sourced_ignores_unsourced_entries():
    reg = {"events": [{"id": "a", "source_refs": [dict(REF)]}, {"id": "b"}],
           "chokepoint_status": [
               {"chokepoint": "strait_of_hormuz", "observed_date": "2026-11-25",
                "source_refs": [dict(REF)]},
               {"chokepoint": "bab_el_mandeb", "observed_date": "2026-08-21"}]}
    n = ss.newest_sourced(reg)
    assert n["events"] == {"a": "2026-11-27", "b": None}
    assert n["chokepoints"] == {"strait_of_hormuz": "2026-11-25", "bab_el_mandeb": None}
    assert n["overall"] == "2026-11-27"


def test_ingest_requires_refs_when_asked(tmp_path):
    reg = tmp_path / "events.json"
    reg.write_text(json.dumps({"events": [], "chokepoint_status": []}))
    obj = _obs(); obj.pop("source_refs")
    with pytest.raises(ss.StatusValidationError):
        ss.ingest(obj, observed_date="2026-11-25", path=reg, require_source_refs=True)
    ss.ingest(_obs(), observed_date="2026-11-25", path=reg, require_source_refs=True)
    assert json.loads(reg.read_text())["chokepoint_status"][-1]["source_refs"][0]["published"] == "2026-11-27"


def test_live_registry_dated_entries_are_valid():
    reg = ss.load_registry()
    for o in reg["chokepoint_status"]:
        if "source_refs" in o:
            ss.validate_status(o, require_source_refs=True)
    for ev in reg["events"]:
        if "source_refs" in ev:
            ss.validate_source_refs(ev["source_refs"])
            assert ev["last_update"] <= max(r["published"] for r in ev["source_refs"]) \
                or ev["last_update"] == ev.get("severity_last_assessed")


def test_geo_warns_when_severity_older_than_status(tmp_path):
    """A sourced status confirmation must not pass silently for a re-score."""
    from src.intelligence.geopolitical.engine import GeopoliticalIntelligenceEngine
    reg = ss.load_registry()
    reg.pop("scoring", None)          # legacy-severity mode
    for ev in reg["events"]:
        if ev["id"] == "hormuz-closure-2026":
            ev["last_update"] = (date.today() - timedelta(days=1)).isoformat()
            ev["severity_last_assessed"] = (date.today() - timedelta(days=60)).isoformat()
    path = tmp_path / "events.json"
    path.write_text(json.dumps(reg))
    result = GeopoliticalIntelligenceEngine(events_path=path).run()
    ws = [w for w in result.warnings if "owner re-score pending" in w]
    assert any("hormuz-closure-2026" in w for w in ws)
