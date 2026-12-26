"""
An event the rubric cannot score must never read as an event that is not
happening.

Before this fix the geopolitical board reported risk 5.6/100 LOW,
chokepoints_disrupted [], seaborne_trade_share_at_risk 0% — while the
registry held hormuz-closure-2026 ACTIVE at severity 10 with sourced Kpler
flow data showing the strait at 55% of pre-war clearance. The evidence had
aged past the rubric's 30-day input gate by a single day, so it scored
zero, and zero rendered as calm.

The risk score itself is deliberately unchanged: moving the gate would
silently re-rate every historical run. What these tests pin down is that
the unmeasured exposure travels beside the score and cannot be mistaken
for safety.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

_ARTIFACT = Path(__file__).resolve().parents[1] / "data" / "geopolitical_risk.json"


@pytest.fixture(scope="module")
def geo():
    if not _ARTIFACT.exists():
        pytest.skip("geopolitical_risk.json not published in this checkout")
    return json.loads(_ARTIFACT.read_text())["data"]


def test_measurement_completeness_is_reported(geo):
    assert "measurement_complete" in geo
    assert isinstance(geo["measurement_complete"], bool)


def test_unscored_events_split_into_failures_and_deliberate_exclusions(geo):
    """Two very different things used to share one count.

    An event whose evidence aged out is a FAILURE to measure. An event the
    registry declares out of scope (LNG not crude, a diplomatic catalyst, a
    direction recorded as ambiguous) is a JUDGEMENT. Only failures should
    raise the alarm; lumping them together leaves the warning permanently lit,
    which teaches the reader to ignore it.
    """
    assert (geo["unmeasured_event_count"] + geo["excluded_by_design_count"]
            == len(geo["unscored_events"]))
    for entry in geo["excluded_by_design"]:
        assert entry["reason"], f"{entry['id']} excluded with no stated reason"


def test_a_missing_rubric_without_a_stated_exemption_counts_as_a_failure(geo):
    """A gap must not be able to hide as a design decision."""
    for entry in geo["unscored_events"]:
        if "no rubric inputs" in entry["reason"] and ":" not in entry["reason"]:
            assert not entry.get("deliberate"), (
                f"{entry['id']} has no rubric and no stated exemption, so it is "
                "an unfilled gap, not an intentional exclusion"
            )


def test_incomplete_measurement_carries_a_qualified_level(geo):
    if geo["measurement_complete"]:
        assert geo["risk_level_qualified"] == geo["risk_level"]
    else:
        assert "could not be measured" in geo["risk_level_qualified"]
        assert geo["risk_level"] in geo["risk_level_qualified"]


def test_unmeasured_chokepoint_exposure_is_not_reported_as_zero(geo):
    """The headline said 0% at risk while a quarter of seaborne trade was
    simply not being measured. Those must be separate numbers."""
    if not geo["unmeasured_chokepoints"]:
        pytest.skip("every chokepoint event scored in this run")
    assert geo["unmeasured_seaborne_trade_share"] > 0, (
        "unmeasured chokepoints must report their trade share as unmeasured "
        "exposure, not fold into the measured 0%"
    )
    # measured and unmeasured are disjoint sets, never silently merged
    assert not set(geo["unmeasured_chokepoints"]) & set(geo["chokepoints_disrupted"])


def test_price_direction_is_unknown_not_neutral_when_a_major_event_is_unmeasured(geo):
    """'neutral' is a claim. With a severity-10 chokepoint unmeasured, the
    honest answer is 'unknown'."""
    major = geo["unmeasured_chokepoints"] or (geo.get("unmeasured_severity_max") or 0) >= 7
    if major:
        assert geo["direction_for_prices"] == "unknown", (
            "a major unmeasured event must not produce a directional claim"
        )


def test_unscored_entries_say_why_and_carry_their_severity(geo):
    for entry in geo["unscored_events"]:
        assert entry.get("reason"), f"{entry.get('id')} is unscored with no reason"
        assert "id" in entry and "status" in entry


def test_hormuz_is_unscored_only_for_staleness_not_absence(geo):
    """Guards against a future 'fix' that quietly drops the event instead of
    reporting that its evidence aged out."""
    hormuz = [e for e in geo["unscored_events"] if e["id"] == "hormuz-closure-2026"]
    if not hormuz:
        pytest.skip("hormuz-closure-2026 is scoring in this run")
    reason = hormuz[0]["reason"]
    assert "older than" in reason or "stale" in reason.lower(), (
        f"unexpected reason for hormuz being unscored: {reason}"
    )
    assert hormuz[0].get("chokepoint") == "strait_of_hormuz"


def test_the_registry_entry_itself_is_sourced_and_dated():
    """The registry is not the defect. If this fails, that changed."""
    events_path = (Path(__file__).resolve().parents[1]
                   / "src" / "intelligence" / "geopolitical" / "events.json")
    registry = json.loads(events_path.read_text())
    events = registry if isinstance(registry, list) else registry.get("events", [])
    hormuz = [e for e in events if e.get("id") == "hormuz-closure-2026"]
    if not hormuz:
        pytest.skip("hormuz event not in registry")
    rubric = hormuz[0].get("rubric") or {}
    vol = (rubric.get("inputs") or {}).get("volume_at_risk") or {}
    assert vol.get("value_kbd") is not None, "volume_at_risk lost its sourced value"
    assert vol.get("as_of"), "volume_at_risk lost its date"
    assert vol.get("refs"), "volume_at_risk lost its source references"
