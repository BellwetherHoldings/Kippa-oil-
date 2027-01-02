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


# ---------------------------------------------------------------------------
# Task #2: the warning has to reach the SCREEN, not just the JSON
# ---------------------------------------------------------------------------

def _geo(gap, measured="2026-12-20", evidence="2027-01-02", complete=True):
    return {"data": {"measurement_vs_evidence_gap_days": gap,
                     "as_of": measured, "measurement_complete": complete,
                     "newest_sourced": {"overall": evidence},
                     "staleness_days": 36, "unscored_events": []}}


def test_gap_note_is_silent_below_a_week_and_speaks_above():
    from src.intelligence.geopolitical.engine import gap_note
    assert gap_note(_geo(3)) is None
    assert gap_note(_geo(None)) is None
    note = gap_note(_geo(13))
    assert "FLOOR, NOT A READING" in note
    assert "2026-12-20" in note and "2027-01-02" in note and "13 days" in note


def test_the_caveat_box_puts_the_gap_first_and_once():
    from src.api.terminal import _integrity_block
    comp = {"warnings": ["MEASUREMENT IS 13 DAYS BEHIND THE EVIDENCE ...",
                         "some other composite warning"]}
    b = _integrity_block(comp, _geo(13))
    assert b["notes"][0].startswith("GEOPOLITICAL RISK IS A FLOOR")
    assert sum("BEHIND THE EVIDENCE" in n or "FLOOR, NOT A READING" in n
               for n in b["notes"]) == 1, "the gap is stated twice"


def test_the_caveat_box_no_longer_mislabels_measurement_age_as_evidence_age():
    """It printed 'Newest sourced geopolitical evidence is 36 days old' one
    line above a warning that evidence was dated today."""
    from src.api.terminal import _integrity_block
    for g in (_geo(13), _geo(0)):
        joined = " ".join(_integrity_block({"warnings": []}, g)["notes"])
        assert "Newest sourced geopolitical evidence is" not in joined
    plain = " ".join(_integrity_block({"warnings": []}, _geo(0))["notes"])
    assert "measurements behind the geopolitical score are up to 36 days old" in plain


def test_the_geo_panel_goes_amber_on_a_gap():
    """It read 17.7 'low', un-flagged, while strikes on Iran had resumed."""
    from src.api.terminal import _geo_caveat
    assert _geo_caveat(_geo(0)) is None
    assert "FLOOR, NOT A READING" in _geo_caveat(_geo(13))


def test_a_failed_measurement_and_a_gap_are_both_stated():
    from src.api.terminal import _geo_caveat
    g = _geo(13, complete=False)
    g["data"].update(unmeasured_event_count=2,
                     unmeasured_seaborne_trade_share=0.2,
                     unmeasured_severity_max=9)
    c = _geo_caveat(g)
    assert "understated" in c and "FLOOR, NOT A READING" in c


def test_both_views_lead_with_the_gap_when_it_applies():
    from src.api import views
    from src.intelligence.geopolitical.engine import gap_note
    art = ROOT / "data" / "geopolitical_risk.json"
    if not art.exists() or not gap_note(json.loads(art.read_text())):
        pytest.skip("no gap in the current artifact")
    for key in ("overall", "geopolitical"):
        d = views.get(key).safe_detail()
        assert d.notes and d.notes[0].startswith("GEOPOLITICAL RISK IS A FLOOR"), key
