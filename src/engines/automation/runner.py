"""
Automation Runner — sequential workflows with retries and audit logging.

Governed by docs/013_Automation.md. Executes named workflows from
config/workflows.json. Each step retries on failure (bounded), failures
are isolated per the workflow's on_failure policy, and every step
execution is appended to logs/automation_audit.jsonl (invariant: every
automated action must be logged). Scheduling is external by design —
point cron (or a hosted Routine) at:

    python src/cli/oil.py auto run weekly_full_run

Usage:
    python src/engines/automation/runner.py <workflow>
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.base import DATA_DIR, LOG_DIR

WORKFLOWS_PATH = _REPO_ROOT / "config" / "workflows.json"
AUDIT_LOG = LOG_DIR / "automation_audit.jsonl"
RETRY_DELAY_S = 2


# -- step registry -----------------------------------------------------------

def _step_data_pull() -> None:
    from src.data import eia_client
    eia_client.main()
    from src.data import live_prices
    live_prices.save_live_prices()


def _step_inventory_surprise() -> None:
    from src.engines.scoring.inventory_surprise import InventorySurpriseEngine
    result = InventorySurpriseEngine().run()
    if not result.ok:
        raise RuntimeError(result.error)


def _engine_step(import_path: str, cls_name: str) -> Callable[[], None]:
    def step() -> None:
        module = __import__(import_path, fromlist=[cls_name])
        result = getattr(module, cls_name)().run()
        if not result.ok:
            raise RuntimeError(result.error)
    return step


def _step_capture_signal() -> None:
    """Record the full component vector to data/signal_log.jsonl.

    This existed only inside the watch LOOP (src/engines/automation/watch.py),
    which nothing runs — so the workflow simulated a signal log that nothing
    was feeding. The mirror of the failure the comment on sim_ledger already
    records: "a signal log that is captured but never simulated tells you
    nothing, which is exactly what happened between 08-10 and 08-19."

    It matters more since the weights v3 -> v4 split on 2026-12-27: sim_ledger
    now uses only rows from the weighting in force, so without capture here it
    would have no current-regime rows at all and would fail indefinitely.
    """
    from src.engines.backtesting.signal_log import capture
    row = capture(trigger="workflow")
    print(f"  signal captured: composite={row.get('composite')} "
          f"under {row.get('weights_source')}")


def _step_news_sentiment() -> None:
    """Publish the research-only news narrative score. Never raises."""
    from src.intelligence.market_sentiment.news_narrative import publish
    d = publish()
    print(f"  news sentiment: {d['news_sentiment']} "
          f"({d['items_with_sentiment_terms']} scoring items) — research only")


def _step_supply_impact() -> None:
    """Doc 020: seven physical-system scores. Additive."""
    from src.intelligence.supply_chain.impact import publish
    d = publish()
    print(f"  supply impact: {len(d['scores_measured'])}/7 scores")


def _step_sentiment_impact() -> None:
    """Doc 021: seven sentiment scores, long and short separated. Additive."""
    from src.intelligence.market_sentiment.impact import publish
    d = publish()
    print(f"  sentiment impact: {len(d['scores_measured'])}/7 scores")


def _step_macro_intelligence() -> None:
    """Doc 023: nine categories, seven impact scores. Additive; the composite's
    macro_conditions input is untouched."""
    from src.intelligence.macroeconomic.intelligence import publish
    d = publish()
    print(f"  macro intelligence: {len(d['categories_measured'])}/9 categories, "
          f"{len(d['impact_scores_measured'])}/7 scores, "
          f"{d['series_usable']}/{d['series_declared']} series")


def _step_impact_scoring() -> None:
    """Score every event on doc 019's seven dimensions. Additive; never
    touches risk_score or the composite."""
    from src.intelligence.geopolitical.impact_scoring import publish
    d = publish()
    print(f"  impact: {d['events_with_a_score']}/{d['events_total']} events "
          f"scored ({d['scored_without_rubric']} the rubric cannot see)")


def _step_registry_watch() -> None:
    """Flag geopolitical evidence that is aging toward unscoreable.

    RSS only in the automated path. GDELT throttles this container's shared
    egress IP well past its documented limit and answered 0 of 7 queries on
    2026-12-27, so putting it in a 30-minute cycle would add 40 seconds of
    sleep to produce nothing. It stays available for manual sweeps via
    `python -m src.intelligence.geopolitical.news_watch`.

    Reads the registry, never writes it.
    """
    from src.intelligence.geopolitical.news_watch import build_review_queue
    q = build_review_queue(with_news=True)
    s = q["staleness"]
    need = s["needs_attention"]
    print(f"  registry: {s['counts']}" + (f", {len(need)} need attention"
                                          if need else ""))
    for r in s["events"]:
        if r["state"] == "decaying" and r["days_until_horizon"] is not None \
                and r["days_until_horizon"] <= 30:
            print(f"    ! {r['event']} — {r['days_until_horizon']}d to "
                  f"unscoreable")


def _step_capture_history() -> None:
    """Append this run's headline values to the historical series.

    Deliberately LAST in every workflow that has it: it records what the other
    steps published, so running it earlier would store the previous cycle's
    numbers. It also must not be able to fail a workflow — losing one day of
    history is a small loss, failing the run that produced the day's signal is
    not.
    """
    from src.data.artifact_history import capture
    result = capture()
    print(f"  history: +{result['rows_added']} row(s), "
          f"{result['rows_total']} total")


STEPS: dict[str, Callable[[], None]] = {
    "data_pull": _step_data_pull,
    "capture_signal": _step_capture_signal,
    "news_sentiment": _step_news_sentiment,
    "supply_impact": _step_supply_impact,
    "sentiment_impact": _step_sentiment_impact,
    "macro_intelligence": _step_macro_intelligence,
    "impact_scoring": _step_impact_scoring,
    "registry_watch": _step_registry_watch,
    "capture_history": _step_capture_history,
    "data_quality": _engine_step("src.data.quality", "DataQualityEngine"),
    "inventory_surprise": _step_inventory_surprise,
    "composite_signal": _engine_step(
        "src.engines.scoring.composite_signal", "CompositeSignalEngine"),
    "risk_assessment": _engine_step(
        "src.engines.risk.engine", "RiskEngine"),
    "signal_confidence": _engine_step(
        "src.engines.confidence.engine", "ConfidenceEngine"),
    "backtest": _engine_step(
        "src.engines.backtesting.engine", "BacktestingEngine"),
    "forecast": _engine_step(
        "src.engines.forecast.engine", "ForecastEngine"),
    "simulation": _engine_step(
        "src.engines.simulation.engine", "SimulationEngine"),
    "strategy": _engine_step(
        "src.engines.strategy.engine", "StrategyEngine"),
    "monitoring": _engine_step(
        "src.monitoring.engine", "MonitoringEngine"),
    # Research validation. These never touch production decisions
    # (doc 010 invariant 6) but they must run on a schedule rather than
    # when someone remembers: a signal log that is captured but never
    # simulated tells you nothing, which is exactly what happened between
    # 08-10 and 08-19.
    "sim_ledger": _engine_step(
        "src.engines.backtesting.sim_ledger", "SimLedgerEngine"),
    "gate_sweep": _engine_step(
        "src.engines.backtesting.gate_sweep", "GateSweepEngine"),
    "intraday_sim": _engine_step(
        "src.engines.backtesting.intraday_sim", "IntradaySimEngine"),
}


def _audit(record: dict[str, Any]) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with AUDIT_LOG.open("a") as fh:
        fh.write(json.dumps(record) + "\n")


def run_workflow(name: str) -> dict[str, Any]:
    config = json.loads(WORKFLOWS_PATH.read_text())["workflows"]
    if name not in config:
        raise ValueError(
            f"Unknown workflow '{name}'. Available: {sorted(config)}")
    wf = config[name]
    unknown = [s for s in wf["steps"] if s not in STEPS]
    if unknown:
        raise ValueError(f"Workflow '{name}' has unknown steps: {unknown}")

    started = datetime.now(timezone.utc)
    results: list[dict[str, Any]] = []

    for step_name in wf["steps"]:
        attempts = 0
        status, error = "success", None
        t0 = time.perf_counter()
        while True:
            attempts += 1
            try:
                STEPS[step_name]()
                status, error = "success", None
                break
            except Exception as exc:
                status, error = "failed", f"{type(exc).__name__}: {exc}"
                if attempts > wf["max_retries"]:
                    break
                time.sleep(RETRY_DELAY_S)

        record = {
            "workflow": name,
            "step": step_name,
            "status": status,
            "attempts": attempts,
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "error": error,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _audit(record)
        results.append(record)

        if status == "failed" and wf["on_failure"] == "abort":
            break

    summary = {
        "workflow": name,
        "started_utc": started.isoformat(timespec="seconds"),
        "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "steps_total": len(results),
        "steps_failed": sum(1 for r in results if r["status"] == "failed"),
        "steps": results,
    }
    _audit({"workflow": name, "event": "summary", **{
        k: v for k, v in summary.items() if k != "steps"}})
    (DATA_DIR / "last_workflow_run.json").write_text(
        json.dumps(summary, indent=2))
    return summary


def main(argv: list[str] | None = None) -> None:
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        raise SystemExit("usage: runner.py <workflow>  "
                         "(see config/workflows.json)")
    summary = run_workflow(argv[0])
    print(f"\nWorkflow '{summary['workflow']}': "
          f"{summary['steps_total'] - summary['steps_failed']}/"
          f"{summary['steps_total']} steps succeeded")
    for r in summary["steps"]:
        mark = "✓" if r["status"] == "success" else "✗"
        extra = f" — {r['error']}" if r["error"] else ""
        print(f"  {mark} {r['step']} ({r['attempts']} attempt(s), "
              f"{r['duration_ms']}ms){extra}")


if __name__ == "__main__":
    main()
