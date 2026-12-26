"""Readout: staleness header, gate suppression, EIA calendar parsing (no network)."""
import json
from datetime import date

import pytest

from src.cli import readout as ro

SCHED = ("The standard release time and day of the week will be at 10:30 a.m. eastern "
         "time on Wednesday with the following exceptions. Data for the week ending "
         "Alternate release date Release day Release time Holiday "
         "November 6, 2026 November 12, 2026 Thursday 12:00 p.m. Veterans Day "
         "January 15, 2027 January 21, 2027 Thursday 12:00 p.m. Martin Luther King Jr. Day")


def test_wpsr_standard_wednesday():
    r = ro.next_wpsr(date(2026, 11, 20), date(2026, 11, 28), SCHED)
    assert r["date"] == "2026-12-02" and r["time_et"] == "10:30 a.m."
    assert r["data_week_ending"] == "2026-11-27"


def test_wpsr_holiday_exception():
    r = ro.next_wpsr(date(2026, 10, 30), date(2026, 11, 5), SCHED)
    assert r["date"] == "2026-11-12" and r["time_et"] == "12:00 p.m."


def test_wpsr_unknown_without_page():
    assert ro.next_wpsr(date(2026, 11, 20), date(2026, 11, 28), None)["date"] is None


def test_steo_parse():
    assert ro.next_steo("Release Date: November 10, 2026 Next Release Date: December 8, 2026")["date"] == "2026-12-08"
    assert ro.next_steo("nothing here")["date"] is None


def _comp(ages, today):
    from datetime import timedelta
    names = list(json.loads(ro.WEIGHTS.read_text())["weights"])
    return {"composite_score": 0.35, "label": "bullish", "degraded_vs_benchmark": False,
            "components": [{"component": n, "as_of": (today - timedelta(days=ages.get(n, 1))).isoformat(),
                            "confidence": 1.0, "effective_weight": 0.1} for n in names]}


@pytest.fixture
def fresh_log(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    log = tmp_path / "signal_log.jsonl"
    log.write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat()}) + "\n")
    monkeypatch.setattr(ro, "SIGNAL_LOG", log)
    return log


def test_fresh_inputs_open_gate(fresh_log):
    today = ro._today()
    st = ro.staleness(_comp({}, today), today)
    assert not st["stale"]
    g = ro.gate(_comp({}, today), st["stale"])
    assert g["gate"] == "long"


def test_one_stale_component_suppresses_gate(fresh_log):
    today = ro._today()
    comp = _comp({"chokepoint_capacity": 11}, today)
    st = ro.staleness(comp, today)
    assert st["stale"] and any("chokepoint_capacity" in x for x in st["reasons"])
    assert ro.gate(comp, st["stale"])["gate"].startswith("CONTEXT ONLY")


def test_exactly_ten_days_is_not_stale(fresh_log):
    today = ro._today()
    assert not ro.staleness(_comp({"inventory_surprise": 10}, today), today)["stale"]


def test_missing_component_is_stale(fresh_log):
    today = ro._today()
    comp = _comp({}, today)
    comp["components"] = comp["components"][1:]
    assert ro.staleness(comp, today)["stale"]


def test_old_signal_log_is_stale(tmp_path, monkeypatch):
    log = tmp_path / "signal_log.jsonl"
    log.write_text(json.dumps({"at": "2026-09-02T00:46:25+00:00"}) + "\n")
    monkeypatch.setattr(ro, "SIGNAL_LOG", log)
    today = ro._today()
    st = ro.staleness(_comp({}, today), today)
    assert st["stale"] and st["signal_log_age_days"] > 10


def test_gate_thresholds():
    assert ro.gate({"composite_score": -0.25, "label": "bearish"}, False)["gate"] == "short"
    assert ro.gate({"composite_score": 0.19, "label": "neutral"}, False)["gate"] == "flat"
    assert ro.gate(None, False)["gate"] == "UNAVAILABLE"


def test_severity_date_is_rubric_measurement_in_rubric_mode():
    """Defect 8: rubric mode must not show the legacy hand-set date.

    Asserts WHICH date is surfaced, not a literal value. The earlier version
    pinned today to 2026-11-28 while reading the LIVE registry, so the moment
    the registry gained a newer source that source read as "published in the
    future", the rubric failed validation and severity_basis flipped to
    "rubric invalid". A test of live data must not freeze the clock.
    """
    from datetime import date as _d

    from src.cli import readout as ro
    from src.intelligence.geopolitical import strait_status as ss

    se = ro.sourced_evidence(_d.today())
    ev = {e["id"]: e for e in se["events"]}
    h = ev["hormuz-closure-2026"]
    assert h["severity_basis"] == "rubric measurement"
    # The surfaced date is the rubric measurement, never the hand-set assessment.
    assert h["legacy_severity_assessed"] == "2026-08-19"
    assert h["severity_last_assessed"] != h["legacy_severity_assessed"]
    live = {e["id"]: e for e in ss.load_registry()["events"]}
    expected = (live["hormuz-closure-2026"]["rubric"]["inputs"]
                ["volume_at_risk"]["as_of"])
    assert h["severity_last_assessed"] == expected
    assert ev["damietta-fsru-strike-2026"]["severity_last_assessed"] is None
