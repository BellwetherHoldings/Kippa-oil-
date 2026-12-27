"""A missing key fails the gate only when the capability is actually missing.

The gate was a flat presence check — bool(os.getenv(var)) — and it marked
deployment NOT READY over FRED_API_KEY while the macro engine was pulling all
three indicators through its keyless path and publishing fresh data on every
run. A gate that reports a working capability as broken trains you to ignore
gates.

The inverse is the worse error and it is the one this session spent the day
removing from four other engines: a missing input reading as fine. So a
fallback does not EXCUSE this gate, it has to be PROVEN every run, from the
dependent artifact. These tests exist to make sure the proof is real — above
all test_gate_fails_when_the_fallback_silently_degrades, without which this
change would be indistinguishable from switching the check off.
"""

from __future__ import annotations

import json

import pytest

from src.deployment.engine import ENV_KEYS, _fallback_is_working


def _write(tmp_path, name, payload):
    (tmp_path / f"{name}.json").write_text(json.dumps(payload))


def _good(**over):
    d = {"staleness_days": 3, "weight_coverage": 1.0, "missing_indicators": []}
    d.update(over)
    return {"status": "success", "data": d}


FRED = ENV_KEYS["FRED_API_KEY"]


# --------------------------------------------------- the proof must be real

def test_gate_passes_only_with_a_fresh_complete_artifact(tmp_path):
    _write(tmp_path, "macro_conditions", _good())
    ok, why = _fallback_is_working(FRED, tmp_path)
    assert ok and "fresh" in why


def test_gate_fails_when_the_fallback_silently_degrades(tmp_path):
    """THE TEST THAT MAKES THIS CHANGE HONEST.

    If the keyless path loses an indicator, coverage drops below 1.0 and the
    gate must fail again. Without this, 'verified fallback' is just a nicer
    label on an unchecked assumption.
    """
    _write(tmp_path, "macro_conditions",
           _good(weight_coverage=0.65, missing_indicators=["dollar_index"]))
    ok, why = _fallback_is_working(FRED, tmp_path)
    assert not ok
    assert "65%" in why and "dollar_index" in why


def test_gate_fails_when_the_artifact_goes_stale(tmp_path):
    _write(tmp_path, "macro_conditions", _good(staleness_days=999))
    ok, why = _fallback_is_working(FRED, tmp_path)
    assert not ok and "999d old" in why


def test_gate_fails_when_the_engine_did_not_succeed(tmp_path):
    _write(tmp_path, "macro_conditions",
           {"status": "failed", "data": _good()["data"]})
    ok, why = _fallback_is_working(FRED, tmp_path)
    assert not ok and "did not succeed" in why


def test_gate_fails_when_the_artifact_is_absent(tmp_path):
    ok, why = _fallback_is_working(FRED, tmp_path)
    assert not ok and "absent" in why


def test_gate_fails_on_an_unreadable_artifact(tmp_path):
    (tmp_path / "macro_conditions.json").write_text("{not json")
    ok, why = _fallback_is_working(FRED, tmp_path)
    assert not ok and "unreadable" in why


# ------------------------------------------- no fallback is still a failure

def test_a_key_with_no_fallback_can_never_pass_this_way(tmp_path):
    """PLATFORM_API_KEYS has no fallback by design: without it the API 503s
    every request. This change must not quietly let that gate go green."""
    spec = ENV_KEYS["PLATFORM_API_KEYS"]
    assert spec["fallback"] is None
    ok, why = _fallback_is_working(spec, tmp_path)
    assert not ok and why == "no fallback exists"


def test_every_declared_fallback_names_an_artifact_that_proves_it():
    """A fallback with nothing to verify it against is an assumption."""
    for var, spec in ENV_KEYS.items():
        if spec["fallback"] is None:
            assert spec["proves_it_works"] is None, var
        else:
            assert spec["proves_it_works"], (
                f"{var} claims a fallback but names no artifact to prove it")
            assert spec["max_staleness_days"], (
                f"{var} claims a fallback with no freshness bound")


# ----------------------------------------------------------- live artifact

def test_the_live_gate_reports_its_route():
    from pathlib import Path
    p = Path(__file__).resolve().parents[1] / "data" / "deployment_readiness.json"
    if not p.exists():
        pytest.skip("deployment artifact absent")
    gates = {g["gate"]: g for g in json.loads(p.read_text())["data"]["gates"]}
    for var in ENV_KEYS:
        g = gates.get(f"env:{var}")
        assert g is not None, f"env:{var} gate missing"
        assert g.get("via") in ("key configured", "verified fallback",
                                "unavailable"), g
        if g["via"] == "verified fallback":
            assert g["passed"] is True and g["detail"]
        if g["via"] == "unavailable":
            assert g["passed"] is False
