"""A risk score that FALLS during an escalation is worse than one that is late.

On 2027-01-02, two days before the owner intended to start trading:

  - US-Israeli strikes on Iran resumed (Al Jazeera, 1-2 Jan), Iran fired
    missiles back, and explosions were reported in BANDAR ABBAS — Iran's
    principal port on the Strait of Hormuz and its main naval base.
  - The newest chokepoint MEASUREMENT was still Kpler's of 2026-12-20.
  - geopolitical risk read 17.7 / "LOW", DOWN from 38.5, because age decay
    cut a stale measurement and no new one existed.

The registry knew about the escalation. The score did not, and moved the
wrong way. Fresh news cannot fix that — only a fresh MEASUREMENT can — but
the platform must at minimum say that its measurement is behind its own
evidence, rather than publishing a falling number in silence.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.intelligence.geopolitical.engine import _measurement_gap

ROOT = Path(__file__).resolve().parents[1]


def test_the_gap_is_measured_in_days():
    assert _measurement_gap("2026-12-20", "2027-01-02") == 13
    assert _measurement_gap("2027-01-02", "2027-01-02") == 0


def test_evidence_older_than_measurement_is_not_a_negative_gap():
    assert _measurement_gap("2027-01-02", "2026-12-20") == 0


def test_it_accepts_the_dict_newest_sourced_actually_returns():
    """newest_sourced is a DICT of per-event dates with an 'overall' key, not
    a date string. The first version passed the dict to fromisoformat, which
    raised, returned None, and silently disabled the warning — while the
    score read 17.7 'low' during an active escalation."""
    nested = {"events": {"x": "2027-01-02"},
              "chokepoints": {"strait_of_hormuz": "2026-12-20"},
              "overall": "2027-01-02"}
    assert _measurement_gap("2026-12-20", nested) == 13


def test_unparseable_inputs_return_none_not_zero():
    """None means 'cannot tell'. Zero would mean 'no gap', which is a claim."""
    assert _measurement_gap(None, "2027-01-02") is None
    assert _measurement_gap("2026-12-20", None) is None
    assert _measurement_gap("not-a-date", "2027-01-02") is None


def test_the_published_artifact_warns_when_measurement_lags():
    p = ROOT / "data" / "geopolitical_risk.json"
    if not p.exists():
        pytest.skip("geo artifact absent")
    raw = json.loads(p.read_text())
    gap = raw["data"].get("measurement_vs_evidence_gap_days")
    if gap and gap >= 7:
        joined = " ".join(raw.get("warnings") or [])
        assert "MEASUREMENT IS" in joined and "DAYS BEHIND THE EVIDENCE" in joined
        assert "can FALL while the situation worsens" in joined
        assert "not a fresh headline" in joined, (
            "it must say a new MEASUREMENT is required, not more news")


def test_the_warning_prints_a_date_not_a_dict():
    """The first version interpolated the whole nested dict into the warning
    text, which made it unreadable at the point it mattered most."""
    src = (ROOT / "src" / "intelligence" / "geopolitical" / "engine.py").read_text()
    assert "(data['newest_sourced'] or {}).get('overall')" in src
    assert "{data['newest_sourced']}. Age decay" not in src
