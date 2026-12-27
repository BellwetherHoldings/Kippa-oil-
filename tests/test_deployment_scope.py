"""Out of scope is not the same as passing, and must never become it.

The owner's decision on 2026-12-27: the HTTP API is not operated. The terminal
is the platform's interface and reads published artifacts directly; the SDK's
local transport needs no keys either. So env:PLATFORM_API_KEYS is excluded from
the readiness verdict.

THIS IS THE MOVE THIS ENGINE WAS WARNED ABOUT, so the distinction has to be
exact:

    FRED_API_KEY        PASSES, because the capability IS PRESENT — a keyless
                        fallback delivers every indicator and is verified on
                        each run.
    PLATFORM_API_KEYS   OUT OF SCOPE, because the capability is genuinely
                        ABSENT and not wanted.

An out-of-scope gate is still evaluated, still reported, and still shows
passed: false. Only the verdict excludes it. Marking it passed would be a lie;
hiding it would be worse. These tests exist so neither can happen quietly.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.deployment.engine import (OUT_OF_SCOPE_GATES, DeploymentReadinessEngine,
                                   _scope_of)

ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------- out of scope is not passing

def test_an_out_of_scope_gate_still_reports_its_real_state():
    in_scope, why = _scope_of("env:PLATFORM_API_KEYS", passed=False)
    assert in_scope is False and why
    # the crucial part: the function does not touch `passed`
    assert "not operated" in why


def test_the_published_gate_is_still_marked_failing():
    p = ROOT / "data" / "deployment_readiness.json"
    if not p.exists():
        pytest.skip("deployment artifact absent")
    gates = {g["gate"]: g for g in json.loads(p.read_text())["data"]["gates"]}
    g = gates.get("env:PLATFORM_API_KEYS")
    if g is None:
        pytest.skip("gate absent")
    if not g["counts_toward_readiness"]:
        assert g["passed"] is False, (
            "an out-of-scope gate was relabelled as passing")
        assert g["out_of_scope_reason"]


def test_the_artifact_says_the_verdict_is_conditional():
    p = ROOT / "data" / "deployment_readiness.json"
    if not p.exists():
        pytest.skip("deployment artifact absent")
    d = json.loads(p.read_text())["data"]
    assert d["gates_total"] >= d["gates_counted"]
    assert d["readiness_is_conditional_on_scope"] is bool(d["gates_out_of_scope"])
    if d["gates_out_of_scope"]:
        assert d["gates_counted"] < d["gates_total"]


def test_a_warning_names_every_excluded_gate_as_failing():
    """Excluding it from the count must not remove it from view."""
    p = ROOT / "data" / "deployment_readiness.json"
    if not p.exists():
        pytest.skip("deployment artifact absent")
    raw = json.loads(p.read_text())
    joined = " ".join(raw.get("warnings") or [])
    for g in raw["data"]["gates_out_of_scope"]:
        assert g in joined, f"{g} excluded but not mentioned in warnings"
        assert "OUT OF SCOPE (failing, not counted)" in joined


# ------------------------------------------------------- scope reverses

def test_setting_the_key_brings_the_gate_back_into_scope():
    """Scope is data-driven, not a hardcoded suppression. If the capability
    exists again, it counts again, with nothing to edit."""
    in_scope, why = _scope_of("env:PLATFORM_API_KEYS", passed=True)
    assert in_scope is True and why is None


def test_a_gate_not_declared_out_of_scope_still_fails_readiness():
    """The exclusion list must be narrow. Any other failing gate still counts."""
    for name in ("security_audit", "data_tier_writable",
                 "config/environments.json", "env:EIA_API_KEY",
                 "env:FRED_API_KEY"):
        in_scope, why = _scope_of(name, passed=False)
        assert in_scope is True, f"{name} must still count when failing"
        assert why is None


def test_only_the_api_key_is_out_of_scope():
    assert set(OUT_OF_SCOPE_GATES) == {"env:PLATFORM_API_KEYS"}


def test_the_reason_explains_how_to_reverse_it():
    reason = OUT_OF_SCOPE_GATES["env:PLATFORM_API_KEYS"]
    assert "setting the key" in reason
    assert "remain" in reason, "it must say the API code is not being deleted"


# ------------------------------------------------- the verdict is honest

def test_readiness_follows_only_the_in_scope_gates():
    result = DeploymentReadinessEngine().run()
    assert result.ok
    d = result.data
    counted_failures = [g["gate"] for g in d["gates"]
                        if not g["passed"] and g["counts_toward_readiness"]]
    assert d["ready"] is (not counted_failures)
    assert d["gates_failed"] == counted_failures


def test_the_api_still_reports_its_own_status_honestly():
    """Out of scope for DEPLOYMENT readiness does not mean the API engine
    stops telling the truth about itself."""
    p = ROOT / "data" / "api_status.json"
    if not p.exists():
        pytest.skip("api status artifact absent")
    raw = json.loads(p.read_text())
    joined = " ".join(raw.get("warnings") or [])
    assert "PLATFORM_API_KEYS" in joined, (
        "the API engine must keep reporting that it serves nothing")
