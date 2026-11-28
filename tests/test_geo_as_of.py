"""Geopolitical as_of must be the registry's evidence date, not the run date."""
import json
from datetime import date

from src.intelligence.geopolitical.engine import GeopoliticalIntelligenceEngine


def _event(eid, last_update):
    return {"id": eid, "category": "armed_conflict", "region": "x", "countries": [],
            "chokepoint": None, "description": "test", "severity": 5,
            "oil_supply_impact": 5, "confidence": 1.0, "status": "active",
            "start_date": "2026-01-01", "last_update": last_update,
            "sources": ["https://example.org/test"]}


def test_as_of_is_newest_event_update(tmp_path):
    reg = tmp_path / "events.json"
    reg.write_text(json.dumps({"events": [_event("a", "2026-08-16"),
                                          _event("b", "2026-08-22")],
                               "chokepoint_status": []}))
    eng = GeopoliticalIntelligenceEngine()
    eng.events_path = reg
    res = eng.run()
    assert res.ok, res.error
    assert res.data["as_of"] == "2026-08-22"
    assert res.data["run_date"] == date.today().isoformat()
    stale = min(c["days_since_update"] for c in res.data["contributions"])
    assert stale == (date.today() - date(2026, 8, 22)).days
