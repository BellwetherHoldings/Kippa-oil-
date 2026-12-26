"""Evidence-based severity rubric (severity_rubric.py) and its engine wiring."""
import copy
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from src.intelligence.geopolitical import severity_rubric as sr
from src.intelligence.geopolitical import strait_status as ss
from src.intelligence.geopolitical.engine import GeopoliticalIntelligenceEngine

T = date(2026, 11, 28)


def _ref(pub="2026-11-25"):
    return [{"url": "https://example.org/a", "published": pub,
             "publisher": "Example", "claim": "a sourced claim"}]


def _rub(vol=5450, as_of="2026-11-25", prior=None, duration="open_ended",
         active=True, last_incident="2026-11-27", offsets=None, direction="supply_loss",
         alts=None):
    inp = {
        "crude_direction": {"value": direction, "refs": _ref()},
        "volume_at_risk": {"value_kbd": vol, "as_of": as_of, "refs": _ref(as_of)},
        "duration": ({"class": duration, "refs": _ref()} if duration != "unknown"
                     else {"class": "unknown"}),
        "enforcement": ({"active": active, "last_incident": last_incident, "refs": _ref()}
                        if active is not None else {"active": None}),
        "offsets": offsets or {"mode": "embedded", "refs": _ref()},
    }
    if prior is not None:
        inp["prior_volume"] = {"value_kbd": prior, "as_of": "2026-11-18", "refs": _ref("2026-11-18")}
    if alts:
        inp["volume_alternatives"] = [{"value_kbd": a, "as_of": "2026-11-20", "refs": _ref()}
                                      for a in alts]
    return {"version": 1, "inputs": inp, "override": None, "override_log": []}


def test_basic_math_half_scale():
    r = sr.score_event(_rub(vol=5450, prior=5450), T)
    assert r["scored"]
    assert r["severity"] == 5.0            # 10 x 5450/10900
    assert r["confidence"] == 1.0
    assert r["score"] == 0.5


def test_volume_caps_at_scale():
    assert sr.score_event(_rub(vol=20000, prior=20000), T)["severity"] == 10.0


def test_missing_volume_is_unscored():
    r = _rub()
    r["inputs"]["volume_at_risk"] = {"value_kbd": None}
    assert sr.score_event(r, T)["scored"] is False


def test_stale_volume_is_discounted_not_discarded():
    """This test used to assert that 31-day-old evidence was UNSCORED.

    That was the cliff, and it is the defect that scored a closed Strait of
    Hormuz at zero for being one day past a 30-day gate. 31 days now scores,
    with confidence reduced for its age.
    """
    old = (T - timedelta(days=31)).isoformat()
    out = sr.score_event(_rub(as_of=old), T)
    assert out["scored"] is True, "31-day-old evidence must still be scored"
    fresh = sr.score_event(_rub(), T)
    assert out["confidence"] < fresh["confidence"], (
        "stale evidence must cost confidence")
    assert any("31d old" in p for p in out["penalties"]), out["penalties"]


def test_volume_past_the_horizon_is_unscored():
    beyond = (T - timedelta(days=sr.MEASUREMENT_HORIZON_DAYS + 1)).isoformat()
    out = sr.score_event(_rub(as_of=beyond), T)
    assert out["scored"] is False and "older than" in out["reason"]


def test_the_horizon_itself_is_not_a_cliff():
    """Exclusion beyond the horizon introduces no jump, because confidence has
    already decayed to zero by the time it applies."""
    just_inside = (T - timedelta(days=sr.MEASUREMENT_HORIZON_DAYS - 1)).isoformat()
    out = sr.score_event(_rub(as_of=just_inside), T)
    if out["scored"]:
        assert out["confidence"] < 0.05, (
            f"confidence {out['confidence']} one day inside the horizon is too "
            f"high for the cut-off to be smooth")


def test_ambiguous_direction_is_unscored():
    out = sr.score_event(_rub(direction="ambiguous"), T)
    assert out["scored"] is False and "ambiguous" in out["reason"]


def test_unknowns_use_neutral_multiplier_and_cut_confidence():
    r = sr.score_event(_rub(duration="unknown", active=None,
                            offsets={"mode": "unknown"}), T)
    assert r["multipliers"]["duration"] == 0.7
    assert r["multipliers"]["enforcement"] == 0.875
    # duration .8 x enforcement .85 x offsets .85 x trend-unknown .9
    assert r["confidence"] == round(0.8 * 0.85 * 0.85 * 0.9, 3)


def test_trend_bands():
    assert sr.score_event(_rub(vol=1100, prior=1000), T)["trend"] == "worsening"
    assert sr.score_event(_rub(vol=1090, prior=1000), T)["trend"] == "stable"
    assert sr.score_event(_rub(vol=900, prior=1000), T)["trend"] == "improving"
    assert sr.score_event(_rub(vol=100, prior=0), T)["trend"] == "worsening"


def test_conflicting_estimates_cut_confidence():
    r = sr.score_event(_rub(vol=7000, prior=7000, alts=[2500]), T)
    assert r["confidence"] == sr.CONFLICT_PENALTY
    assert r["estimate_range_kbd"] == (2500.0, 7000.0)
    assert sr.score_event(_rub(vol=4000, prior=4000, alts=[2500]), T)["confidence"] == 1.0


def test_old_enforcement_counts_inactive():
    r = sr.score_event(_rub(prior=5450, last_incident="2026-11-01"), T)
    assert r["multipliers"]["enforcement"] == 0.75


def test_offsets_subtracted():
    r = sr.score_event(_rub(vol=5450, prior=5450,
                            offsets={"mode": "kbd", "value_kbd": 2725, "refs": _ref()}), T)
    assert r["severity"] == 2.5


def test_unsourced_value_rejected():
    r = _rub()
    r["inputs"]["volume_at_risk"]["refs"] = []
    with pytest.raises(sr.RubricError):
        sr.score_event(r, T)
    r = _rub()
    r["inputs"]["duration"] = {"class": "months"}       # class without refs
    with pytest.raises(sr.RubricError):
        sr.score_event(r, T)


def test_override_needs_audit_log_and_keeps_computed():
    r = _rub(prior=5450)
    r["override"] = {"severity": 8, "by": "jakob", "at": "2026-11-28T09:00-06:00",
                     "reason": "test"}
    with pytest.raises(sr.RubricError):
        sr.score_event(r, T)
    r["override_log"].append(dict(r["override"]))
    out = sr.score_event(r, T)
    assert out["severity"] == 8 and out["computed_severity"] == 5.0
    assert out["override"]["by"] == "jakob"
    assert any("OVERRIDE" in s for s in out["steps"])
    r["override"]["reason"] = ""
    with pytest.raises(sr.RubricError):
        sr.score_event(r, T)


def test_documented_table_still_reproduces_from_its_frozen_registry():
    """research/2026-11-28_severity_rubric.md, recomputed on 2026-11-28.

    This asserts against a FROZEN SNAPSHOT of the registry, not the live one.
    It used to read the live registry, which meant every legitimate evidence
    refresh broke it: pinning live data to a fixed date asserts that the
    registry never gets new sources, which is the opposite of what we want it
    to do. The snapshot keeps the published research table verifiable forever;
    drift in the live registry is caught by the test below instead.
    """
    snap = json.loads((Path(__file__).parent / "fixtures"
                       / "registry_2026-11-28.json").read_text())
    assert snap.get("scoring") == "rubric_v1"
    got = {ev["id"]: sr.score_event(ev["rubric"], T)
           for ev in snap["events"] if ev.get("rubric")}
    assert got["hormuz-closure-2026"]["severity"] == 6.49
    assert got["hormuz-closure-2026"]["confidence"] == 0.7
    assert got["us-israel-iran-conflict-2026"]["severity"] == 1.93
    assert got["bab-el-mandeb-houthi-blockade-2026"]["severity"] == 0.16
    assert got["russia-refinery-drone-campaign-2026"]["scored"] is False


def test_live_registry_is_scoreable_and_declares_its_exemptions():
    """Drift check on the LIVE registry, with no date pinned.

    Every active or monitoring event must either carry a rubric or say in
    writing why it is exempt, and every rubric present must be structurally
    valid as of today. This is what we actually want enforced on live data;
    it holds through any refresh.
    """
    reg = ss.load_registry()
    assert reg.get("scoring") == "rubric_v1"
    for ev in reg["events"]:
        if ev.get("status") in ("active", "monitoring"):
            assert ev.get("rubric") or ev.get("rubric_exempt"), ev["id"]
        if ev.get("rubric"):
            sr.validate_rubric(ev["rubric"])          # raises on bad structure


def _ev(eid, rubric=None, status="active"):
    e = {"id": eid, "category": "armed_conflict", "region": "x", "countries": [],
         "chokepoint": None, "description": "t", "severity": 9, "oil_supply_impact": 9,
         "confidence": 1.0, "status": status, "start_date": "2026-01-01",
         "last_update": date.today().isoformat(), "sources": ["https://example.org/x"]}
    if rubric:
        e["rubric"] = rubric
    return e


def test_engine_rubric_mode(tmp_path):
    today = date.today()
    d = lambda n: (today - timedelta(days=n)).isoformat()
    rub = _rub(vol=5450, as_of=d(2), last_incident=d(1))
    for b in rub["inputs"].values():
        for r in b.get("refs", []):
            r["published"] = d(2)
    rub2 = copy.deepcopy(rub)
    rub2["inputs"]["volume_at_risk"]["as_of"] = d(5)
    reg = {"scoring": "rubric_v1", "chokepoint_status": [],
           "events": [_ev("a", rub), _ev("b", rub2), _ev("legacy")]}
    p = tmp_path / "events.json"
    p.write_text(json.dumps(reg))
    res = GeopoliticalIntelligenceEngine(events_path=p).run()
    assert res.ok, res.error
    data = res.data
    assert data["scoring"] == "rubric_v1"
    # each scored 0.5 x confidence 0.9 (trend unknown) -> soft-OR
    s = 0.5 * 0.9
    assert data["risk_score"] == round(100 * (1 - (1 - s) ** 2), 1)
    assert [u["id"] for u in data["unscored_events"]] == ["legacy"]
    assert data["staleness_days"] == 5          # oldest measurement
    assert any("UNSCORED" in w for w in res.warnings)


def test_instrument_warnings_only_for_scored_events(tmp_path):
    """Defect 6: an unscored event's stale instrument is a note, not a warning."""
    today = date.today()
    d = lambda n: (today - timedelta(days=n)).isoformat()
    rub = _rub(vol=5450, as_of=d(2), last_incident=d(1))
    for b in rub["inputs"].values():
        for r in b.get("refs", []):
            r["published"] = d(2)
    stale_inst = {"name": "Old licence", "status": "in_force", "last_verified": d(90)}
    scored = _ev("scored", rub)
    scored["instrument"] = dict(stale_inst, name="Scored licence")
    unscored = _ev("unscored")
    unscored["instrument"] = stale_inst
    reg = {"scoring": "rubric_v1", "chokepoint_status": [], "events": [scored, unscored]}
    p = tmp_path / "events.json"
    p.write_text(json.dumps(reg))
    res = GeopoliticalIntelligenceEngine(events_path=p).run()
    assert res.ok, res.error
    assert any("Scored licence" in w for w in res.warnings)
    assert not any("Old licence" in w for w in res.warnings)
    u = res.data["unscored_events"][0]
    assert any("Old licence" in n for n in u["instrument_notes"])
