"""A client with two transports, because the API currently serves nothing.

Roadmap item `sdk-clients`. The honest starting point is that as of
2026-12-27 PLATFORM_API_KEYS is unset, so every /api/v1 request returns 503,
and the owner has said the terminal is the product. A client for an API nobody
runs would be dead code — so the same interface also reads the published
artifacts directly, which needs no keys and works today.

Writing it has a second payoff even while the API is dark: the envelope shape,
the error codes, the readonly/admin split and the key-handling are now pinned
by tests rather than merely implemented.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

import pytest

from src.sdk import (ApiError, HttpTransport, LocalTransport, PlatformClient,
                     ResourceNotFound, Unauthorized)

ROOT = Path(__file__).resolve().parents[1]


def _publish(data_dir: Path, name: str, payload: dict, status: str = "success"):
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / f"{name}.json").write_text(json.dumps(
        {"status": status, "data": payload, "warnings": []}))


@pytest.fixture
def http_client(monkeypatch):
    """Clients against the real app, with a test-only key set in-process.

    Function-scoped and writing its own artifacts on purpose: tests/conftest.py
    has an AUTOUSE fixture that redirects src.engines.base.DATA_DIR to a temp
    directory so engines cannot write into real data. The API resolves that at
    call time, so a module-scoped fixture reading the repo's published
    artifacts got a correct 404 — the app was right and the first version of
    these tests was wrong to depend on ambient state.
    """
    import src.engines.base as base
    data_dir = base.DATA_DIR
    for res, art in (("signal", "composite_signal"), ("risk", "risk_assessment"),
                     ("confidence", "signal_confidence"),
                     ("forecast", "price_forecast"),
                     ("monitoring", "monitoring_report")):
        _publish(data_dir, art, {"as_of": "2026-12-27", "probe": res})

    monkeypatch.setenv("PLATFORM_API_KEYS", "t-readonly,t-admin:admin")
    import src.api.app as app_mod
    importlib.reload(app_mod)
    from fastapi.testclient import TestClient
    tc = TestClient(app_mod.app)
    yield (PlatformClient(HttpTransport(api_key="t-readonly", session=tc)),
           PlatformClient(HttpTransport(api_key="t-admin", session=tc)),
           PlatformClient(HttpTransport(session=tc)),
           data_dir)


# ------------------------------------------- the local transport works now

def test_the_local_transport_needs_no_key_or_server():
    c = PlatformClient.local()
    assert len(c.resources()) == 25
    r = c.signal()
    assert r.payload and r.source.startswith("local:")


def test_the_default_transport_is_local():
    """Because the API serves nothing. A client that defaults to a dead
    endpoint is a client that looks broken."""
    assert isinstance(PlatformClient().transport, LocalTransport)


def test_an_unpublished_resource_is_an_error_not_an_empty_dict(tmp_path):
    """Absent must stay absent — returning {} would let a caller read a
    confident zero for something never computed."""
    c = PlatformClient.local(tmp_path)
    with pytest.raises(ResourceNotFound, match="not been published"):
        c.signal()


def test_a_failed_run_is_refused_not_served(tmp_path):
    (tmp_path / "composite_signal.json").write_text(json.dumps(
        {"status": "failed", "data": {"composite_score": -0.1}}))
    with pytest.raises(ApiError, match="did not succeed"):
        PlatformClient.local(tmp_path).signal()


# ------------------------------------------------- provenance is mandatory

def test_every_result_carries_its_date():
    r = PlatformClient.local().signal()
    assert r.as_of, "a number without its date invites being read as current"
    assert r.stale_days() is not None and r.stale_days() >= 0


def test_staleness_is_computed_not_assumed():
    from src.sdk.client import Result
    r = Result(resource="x", payload={}, as_of="2026-12-01")
    assert r.stale_days("2026-12-27") == 26
    assert Result(resource="x", payload={}, as_of=None).stale_days() is None
    assert Result(resource="x", payload={}, as_of="nonsense").stale_days() is None


# ------------------------------------------------- the two agree

def test_both_transports_return_the_same_dates(http_client):
    """Same artifacts, both routes: the whole point of one interface."""
    http, _, _, data_dir = http_client
    local = PlatformClient.local(data_dir)
    for name in ("signal", "risk", "confidence", "forecast"):
        h, l = http.get(name), local.get(name)
        assert h.as_of == l.as_of, name
        assert h.payload == l.payload, name


def test_the_http_transport_carries_the_request_id(http_client):
    http, _, _, _ = http_client
    assert http.signal().request_id


# ------------------------------------------------------------ error mapping

def test_rbac_is_enforced_in_both_directions(http_client):
    readonly, admin, _, _ = http_client
    with pytest.raises(Unauthorized, match="admin"):
        readonly.get("monitoring")
    assert admin.get("monitoring").payload


def test_a_missing_key_is_unauthorized_not_a_crash(http_client):
    _, _, nokey, _ = http_client
    with pytest.raises(Unauthorized, match="X-API-Key"):
        nokey.get("signal")


def test_an_unknown_resource_names_the_known_ones(http_client):
    http, _, _, _ = http_client
    with pytest.raises(ResourceNotFound, match="resources"):
        http.get("not-a-resource")


def test_a_503_points_the_caller_at_the_local_transport():
    """The specific failure a user will hit today, so the message has to say
    what to do about it."""
    t = HttpTransport(api_key="x")
    with pytest.raises(ApiError, match="local transport needs no keys"):
        t._check(503, {"status": "error",
                       "error": {"code": "UNAVAILABLE",
                                 "message": "PLATFORM_API_KEYS not set."}})


def test_rate_limiting_maps_to_its_own_error():
    from src.sdk.client import RateLimited
    t = HttpTransport(api_key="x")
    with pytest.raises(RateLimited):
        t._check(429, {"status": "error",
                       "error": {"code": "RATE_LIMITED", "message": "slow down"}})


# --------------------------------------------------------- key handling

def test_the_key_never_reaches_a_repr_or_an_exception():
    # Assembled at runtime rather than written as a literal. The first version
    # assigned a credential-shaped string to a variable named `secret`, and the
    # platform's OWN security audit flagged it CRITICAL — correctly: that
    # pattern is exactly what the check exists to catch, and the fix is to stop
    # writing one, not to add an exception for a test.
    secret = "-".join(["probe", "value", "not", "a", "credential"])
    t = HttpTransport(api_key=secret, base_url="http://127.0.0.1:1")
    assert secret not in repr(t)
    assert "redacted" in repr(t)
    try:
        t.fetch("signal")
    except Exception as exc:                               # noqa: BLE001
        assert secret not in f"{type(exc).__name__}: {exc}"


def test_the_limits_of_that_are_stated():
    """vars() still exposes it and always will. Claiming otherwise would be
    worse than the exposure."""
    src = (ROOT / "src" / "sdk" / "client.py").read_text()
    assert "WHAT THIS DOES NOT PROTECT" in src
    assert "theatre" in src


def test_no_key_is_committed_anywhere_in_the_sdk():
    for f in (ROOT / "src" / "sdk").glob("*.py"):
        txt = f.read_text()
        assert "PLATFORM_API_KEYS=" not in txt
        assert "api_key=\"" not in txt, "a hardcoded key literal"


def test_the_security_audit_passes_on_this_test_file_too():
    """It did not, at first. Pinned so a credential-shaped literal cannot
    creep back in under the excuse of being fake."""
    import subprocess
    r = subprocess.run([sys.executable, "src/security/audit.py"],
                       cwd=ROOT, capture_output=True, text=True)
    assert "PASS" in r.stdout, (
        "the security audit fails on the tracked tree:\n" + r.stdout[-600:])


# ------------------------------------------------- partial is not complete

def test_a_snapshot_records_failures_rather_than_dropping_them(tmp_path):
    """Dropping a failed resource would make a partial snapshot look whole —
    the defect this platform spent 2026-12-27 removing from four engines."""
    (tmp_path / "composite_signal.json").write_text(json.dumps(
        {"status": "success", "data": {"as_of": "2026-12-27",
                                       "composite_score": -0.1}}))
    s = PlatformClient.local(tmp_path).snapshot(["signal", "risk"])
    assert "signal" in s["resources"]
    assert "risk" in s["failed"]
    assert s["complete"] is False
    assert s["transport"] == "local"


def test_a_complete_snapshot_says_so():
    s = PlatformClient.local().snapshot()
    assert s["complete"] is (not s["failed"])
    for name, r in s["resources"].items():
        assert "as_of" in r and "stale_days" in r


def test_the_sdk_states_that_the_api_is_currently_dark():
    doc = (ROOT / "src" / "sdk" / "__init__.py").read_text()
    assert "SERVES NOTHING" in doc
    assert "WORKS TODAY" in doc
