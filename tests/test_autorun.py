"""The terminal keeps its own data fresh, and stays read-only doing it.

Scheduling in this repo was "external by design" and the cron was never
created, so all four workflows had never run and the screen showed whatever
someone last published by hand. The terminal now schedules itself.

The property that must not rot: the trigger is the CLOCK, not a request.
A self-refreshing screen is still a read-only screen.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.api import autorun
from src.api.terminal import app

client = TestClient(app)


# ------------------------------------------------------- still read-only

def test_no_http_method_can_trigger_a_run():
    """If this ever passes with 2xx, the terminal has grown a write route."""
    for path in ("/api/autorun", "/api/board", "/"):
        for method in ("post", "put", "patch", "delete"):
            r = getattr(client, method)(path)
            assert r.status_code in (404, 405), (
                f"{method.upper()} {path} returned {r.status_code}; the "
                f"terminal must expose no way to change anything over HTTP"
            )


def test_the_app_declares_no_write_routes_at_all():
    for route in app.routes:
        for method in getattr(route, "methods", set()) or set():
            assert method in {"GET", "HEAD", "OPTIONS"}, (
                f"{method} {getattr(route, 'path', '?')} is a write route"
            )


# ------------------------------------------------------------- the status

def test_status_is_readable_and_complete():
    r = client.get("/api/autorun")
    assert r.status_code == 200
    s = r.json()
    for field in ("enabled", "workflow", "interval_minutes", "running",
                  "last_result", "last_error", "next_run_utc", "runs_completed",
                  "failed_steps"):
        assert field in s, f"autorun status missing {field}"


def test_status_never_claims_success_it_did_not_have():
    s = autorun.status()
    if s["last_result"] is None:
        assert s["last_finished_utc"] is None or s["runs_completed"] == 0
    if s["last_result"] == "ok":
        assert not s["failed_steps"], "called ok with failed steps recorded"
    if s["last_result"] == "failed":
        assert s["last_error"] or s["failed_steps"], (
            "a failure must say what failed"
        )


# ----------------------------------------------------- failure isolation

def test_a_broken_workflow_does_not_take_the_screen_down(monkeypatch):
    """Stale data that says it is stale beats a blank page."""
    import src.engines.automation.runner as runner
    monkeypatch.setattr(runner, "run_workflow",
                        lambda name: (_ for _ in ()).throw(RuntimeError("boom")))
    s = autorun.run_once()
    assert s["last_result"] == "failed"
    assert "boom" in (s["last_error"] or "")
    assert s["running"] is False, "a crashed run must not leave the flag stuck"
    # and the terminal still serves
    assert client.get("/api/board").status_code == 200
    assert client.get("/").status_code == 200


def test_a_partial_run_is_called_partial_not_ok(monkeypatch):
    import src.engines.automation.runner as runner
    monkeypatch.setattr(runner, "run_workflow", lambda name: {
        "steps_total": 8, "steps_failed": 2,
        "steps": [{"step": "data_pull", "status": "failed"},
                  {"step": "monitoring", "status": "failed"}]
                 + [{"step": f"s{i}", "status": "success"} for i in range(6)],
    })
    s = autorun.run_once()
    assert s["last_result"] == "partial"
    assert set(s["failed_steps"]) == {"data_pull", "monitoring"}


def test_disabling_is_honoured():
    autorun.stop()
    assert autorun.status()["enabled"] is False
    assert autorun.status()["next_run_utc"] is None


# -------------------------------------------------- one domain per screen

def test_each_domain_can_own_a_screen():
    from src.api import views as view_pkg
    for v in view_pkg.discover():
        r = client.get(f"/d/{v.key()}")
        assert r.status_code == 200, v.key()
        assert f'data-only-domain="{v.key()}"' in r.text


def test_an_unknown_domain_url_is_a_clean_404():
    r = client.get("/d/not-a-domain")
    assert r.status_code == 404 and "No domain named" in r.text


def test_single_domain_mode_hides_the_rest_of_the_page():
    page = client.get("/d/positioning").text
    assert "body[data-only-domain] #domainNav" in page
    assert "body[data-only-domain] #layerPanels" in page
