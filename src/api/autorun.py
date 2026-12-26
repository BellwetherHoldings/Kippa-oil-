"""Keeps the terminal's own data fresh, with nothing outside it required.

The platform's workflows were always defined (config/workflows.json) and
runnable (`oil auto run <workflow>`), but scheduling was left "external by
design" — a cron nobody created. The result: all four workflows had never
run, and the screen showed whatever someone last published by hand.

So the terminal schedules itself. Open it and it stays current; close it
and nothing is left running. No cron, no service, no second machine.

Two properties worth keeping:

  * NO HTTP ROUTE TRIGGERS THIS. The trigger is the clock, not a request.
    The terminal has no POST, PUT, PATCH or DELETE, and this does not add
    one — a read-only screen stays read-only even though its data moves.
  * A FAILED RUN MUST NOT COST YOU THE SCREEN. Every failure is caught,
    recorded and shown. Stale data that says it is stale beats a blank page.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

WORKFLOW = os.getenv("KIPPA_AUTORUN_WORKFLOW", "watch_cycle")
# 0 disables. Default 30 minutes: the slowest input here is weekly (CFTC,
# EIA) and the fastest is the price feed, so anything under ~15 minutes is
# re-fetching data that has not changed.
INTERVAL_MINUTES = int(os.getenv("KIPPA_AUTORUN_MINUTES", "30"))
FIRST_RUN_DELAY_S = int(os.getenv("KIPPA_AUTORUN_FIRST_DELAY", "20"))

_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None

_state: dict[str, Any] = {
    "enabled": INTERVAL_MINUTES > 0,
    "workflow": WORKFLOW,
    "interval_minutes": INTERVAL_MINUTES,
    "running": False,
    "last_started_utc": None,
    "last_finished_utc": None,
    "last_result": None,          # "ok" | "partial" | "failed"
    "last_error": None,
    "steps_total": None,
    "steps_failed": None,
    "failed_steps": [],
    "next_run_utc": None,
    "runs_completed": 0,
}


def status() -> dict[str, Any]:
    with _lock:
        return dict(_state)


def _set(**kw: Any) -> None:
    with _lock:
        _state.update(kw)


def run_once() -> dict[str, Any]:
    """Run the workflow now, in this thread. Never raises."""
    # Imported late: a broken automation module must not stop the terminal
    # from serving the data it already has.
    try:
        from src.engines.automation.runner import run_workflow
    except Exception as exc:                              # noqa: BLE001
        _set(last_result="failed",
             last_error=f"automation unavailable: {type(exc).__name__}: {exc}")
        return status()

    _set(running=True, last_started_utc=_now(), last_error=None)
    try:
        summary = run_workflow(WORKFLOW)
        failed = [s.get("step") for s in summary.get("steps", [])
                  if s.get("status") == "failed"]
        total = summary.get("steps_total")
        nfail = summary.get("steps_failed") or 0
        _set(
            last_result=("ok" if nfail == 0
                         else "failed" if nfail == total else "partial"),
            steps_total=total, steps_failed=nfail, failed_steps=failed,
            last_error=None,
            runs_completed=_state["runs_completed"] + 1,
        )
    except Exception as exc:                              # noqa: BLE001
        _set(last_result="failed",
             last_error=f"{type(exc).__name__}: {exc}",
             steps_failed=None, failed_steps=[])
    finally:
        _set(running=False, last_finished_utc=_now(),
             next_run_utc=_next_run_at())
    return status()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _next_run_at() -> str | None:
    if INTERVAL_MINUTES <= 0:
        return None
    return (datetime.now(timezone.utc)
            + timedelta(minutes=INTERVAL_MINUTES)).isoformat(timespec="seconds")


def _loop() -> None:
    # Serve the page first, refresh second: a person who just double-clicked
    # should see their data, not a spinner waiting on the network.
    if _stop.wait(FIRST_RUN_DELAY_S):
        return
    while not _stop.is_set():
        run_once()
        if _stop.wait(INTERVAL_MINUTES * 60):
            return


def start() -> None:
    """Begin the schedule. Safe to call twice; the second is a no-op."""
    global _thread
    if INTERVAL_MINUTES <= 0:
        _set(enabled=False, next_run_utc=None)
        return
    if _thread is not None and _thread.is_alive():
        return
    _stop.clear()
    _set(enabled=True, next_run_utc=(
        datetime.now(timezone.utc)
        + timedelta(seconds=FIRST_RUN_DELAY_S)).isoformat(timespec="seconds"))
    _thread = threading.Thread(target=_loop, name="kippa-autorun", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
    _set(enabled=False, next_run_utc=None)
