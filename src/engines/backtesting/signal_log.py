"""
Signal Log — full component-vector capture, one row per observation.

Governed by docs/010_Backtesting.md. The watch loop records only the
composite scalar and its label; every component signal, weight, freshness
confidence and damping factor behind that number is discarded at the end
of the cycle. That is the platform's largest silent data loss: the
composite is a weighted sum of seven inputs, and keeping only the sum
makes it impossible to ask afterwards WHICH input was carrying a call.

This module appends the whole vector to data/signal_log.jsonl so the
question can be answered later. It is append-only and never rewrites
history (invariant: historical information must remain preserved).

Rows are training data, not decisions. Nothing here feeds the live
composite — doc 010 invariant 6 keeps backtesting independent from
production decision-making.

Usage:
    python src/cli/oil.py signal log          # capture current read
    python src/cli/oil.py signal logstats     # summarise what's captured
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.base import DATA_DIR, load_artifact

SIGNAL_LOG = DATA_DIR / "signal_log.jsonl"

SCHEMA_VERSION = 2


def _artifact(name: str) -> dict[str, Any] | None:
    """Load a published artifact's data payload, or None if unavailable."""
    art = load_artifact(name, require_success=True)
    return art["data"] if art else None


def capture(trigger: str = "manual") -> dict[str, Any] | None:
    """Snapshot the current signal stack into one log row.

    Returns the row, or None when the composite is unavailable (there is
    nothing meaningful to record without it). Never raises on a missing
    optional artifact — a partial row with explicit nulls is more useful
    than no row, and the null itself is data about platform health.
    """
    comp = _artifact("composite_signal")
    if not comp:
        return None

    now = datetime.now(timezone.utc)

    # -- the vector: every component, not just the sum --------------------
    components = {}
    for c in comp.get("components", []):
        components[c["component"]] = {
            "signal": c.get("signal"),
            "confidence": c.get("confidence"),
            "weight": c.get("weight"),
            "effective_weight": c.get("effective_weight"),
            "as_of": c.get("as_of"),
            "staleness_days": c.get("staleness_days"),
            **({"transform": c["transform"]} if c.get("transform") else {}),
        }

    # -- context that makes a row interpretable years from now ------------
    geo = _artifact("geopolitical_risk") or {}
    risk = _artifact("risk_assessment") or {}
    conf = _artifact("confidence_assessment") or {}
    strat = _artifact("strategy_recommendation") or {}
    fc = _artifact("price_forecast") or {}
    supply = _artifact("supply_chain_stress") or {}

    # damping factors are the platform's most opinionated transform;
    # log them explicitly so a later replay can strip or vary them
    damping = {}
    # The geo engine publishes these under "realized_impact" (older code
    # read "realized_conditions", which never existed, so every row logged
    # an empty dict). Both keys are accepted.
    for cp, cond in (geo.get("realized_impact")
                     or geo.get("realized_conditions") or {}).items():
        damping[cp] = {
            "capacity_percent": cond.get("capacity_percent"),
            "capacity_factor": cond.get("capacity_factor"),
            "inventory_factor": cond.get("inventory_factor"),
            "damped_to": cond.get("combined_factor", cond.get("damped_to")),
            "observed_date": cond.get("observed_date"),
        }

    row = {
        "schema": SCHEMA_VERSION,
        "at": now.isoformat(timespec="seconds"),
        "trigger": trigger,
        "composite": comp.get("composite_score"),
        "label": comp.get("label"),
        "weights_source": comp.get("weights_source"),
        "components": components,
        "geo_risk": geo.get("risk_score"),
        "geo_chokepoints_disrupted": geo.get("chokepoints_disrupted"),
        # geo publishes "contributions" with "event_score" (the old
        # "contributing_events"/"contribution" keys never existed).
        "geo_event_contributions": {
            e["id"]: e.get("event_score", e.get("contribution"))
            for e in (geo.get("contributions")
                      or geo.get("contributing_events") or [])
        },
        "geo_evidence_as_of": geo.get("as_of"),
        "damping": damping,
        "supply_stress": supply.get("stress_score"),
        "risk_score": risk.get("risk_score"),
        "confidence_score": conf.get("confidence_score"),
        "confidence_tier": conf.get("tier"),
        "strategy_stance": strat.get("stance"),
        "strategy_size_pct": strat.get("size_pct"),
        "strategy_conviction": strat.get("conviction"),
        "forecast_4w": fc.get("point"),
        "wti": fc.get("anchor_price"),
    }

    SIGNAL_LOG.parent.mkdir(parents=True, exist_ok=True)
    with SIGNAL_LOG.open("a") as fh:
        fh.write(json.dumps(row) + "\n")
    return row


class MixedWeightRegimes(ValueError):
    """Raised when rows from different composite weightings would be pooled.

    A composite computed under one set of weights is a DIFFERENT STATISTIC
    from one computed under another. Averaging a hit rate, an IC or a P&L
    across a weights boundary produces a number that describes no signal that
    ever existed. Recording the boundary was not enough — nothing stopped a
    caller pooling anyway — so this is the choke point that does.
    """


def weight_regimes(rows: list[dict[str, Any]]) -> dict[str, int]:
    """weights_source -> row count, for whatever rows are in hand."""
    out: dict[str, int] = {}
    for r in rows:
        out[str(r.get("weights_source") or "<unrecorded>")] = \
            out.get(str(r.get("weights_source") or "<unrecorded>"), 0) + 1
    return out


def _read_raw() -> list[dict[str, Any]]:
    if not SIGNAL_LOG.exists():
        return []
    rows = []
    for line in SIGNAL_LOG.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue          # truncated tail — skip, don't lose the file
    return rows


def load_rows(allow_mixed_weights: bool = False) -> list[dict[str, Any]]:
    """Read the log. Tolerates partial final lines from a killed process.

    REFUSES by default to hand back rows spanning more than one weights
    version. Pass allow_mixed_weights=True only to inspect the log as a log —
    never to compute a statistic over it. For per-regime analysis use
    load_rows_by_regime(), which makes the segmentation explicit.
    """
    rows = _read_raw()
    regimes = weight_regimes(rows)
    if len(regimes) > 1 and not allow_mixed_weights:
        detail = ", ".join(f"{k} ({n} rows)" for k, n in sorted(regimes.items()))
        raise MixedWeightRegimes(
            f"The signal log spans {len(regimes)} composite weightings: "
            f"{detail}. A composite computed under one weighting is a "
            f"different statistic from one computed under another, so any "
            f"average across them describes no signal that ever existed. "
            f"Use load_rows_by_regime() to analyse each separately, or "
            f"load_rows(allow_mixed_weights=True) only to inspect the raw log."
        )
    return rows


def load_rows_by_regime() -> dict[str, list[dict[str, Any]]]:
    """Rows grouped by weights version, newest version last."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for r in _read_raw():
        grouped.setdefault(str(r.get("weights_source") or "<unrecorded>"),
                           []).append(r)
    return dict(sorted(grouped.items()))


def latest_regime_rows() -> tuple[str | None, list[dict[str, Any]]]:
    """Only the rows from the weighting currently in force.

    This is what a performance statistic should almost always use: it is the
    only subset that describes the signal as it exists now.
    """
    from src.engines.scoring.composite_signal import _load_weights
    try:
        _, current = _load_weights()
    except Exception:                                      # noqa: BLE001
        current = None
    grouped = load_rows_by_regime()
    # Exactly one regime means there is nothing to mix, so hand it back
    # whatever it is labelled. The guard exists to stop POOLING ACROSS a
    # boundary, not to refuse a log that predates version labelling — the
    # first version conflated the two and starved every caller of a
    # single-regime log.
    if len(grouped) == 1:
        only = next(iter(grouped))
        return only, grouped[only]
    if current and str(current) in grouped:
        return str(current), grouped[str(current)]
    if current:
        # The current weighting has produced NO rows yet. Returning the
        # previous regime's rows here would be the whole defect in one line:
        # they do not describe the signal as it exists now. An empty list is
        # the honest answer, and the caller sees the version it asked about.
        return str(current), []
    if not grouped:
        return None, []
    newest = sorted(grouped)[-1]
    return newest, grouped[newest]


def stats() -> dict[str, Any]:
    """What has actually been captured, so coverage gaps are visible.

    Inspection, not a statistic, so mixed regimes are allowed here — and
    reported, so the caller can see the log is not one series.
    """
    rows = load_rows(allow_mixed_weights=True)
    if not rows:
        return {"rows": 0, "note": "signal log is empty"}

    regimes = weight_regimes(rows)
    comps: dict[str, int] = {}
    for r in rows:
        for name in (r.get("components") or {}):
            comps[name] = comps.get(name, 0) + 1

    scores = [r["composite"] for r in rows if r.get("composite") is not None]
    labels: dict[str, int] = {}
    for r in rows:
        lab = r.get("label")
        if lab:
            labels[lab] = labels.get(lab, 0) + 1

    return {
        "rows": len(rows),
        "first": rows[0].get("at"),
        "last": rows[-1].get("at"),
        "composite_min": round(min(scores), 3) if scores else None,
        "composite_max": round(max(scores), 3) if scores else None,
        "label_counts": labels,
        "component_coverage": comps,
        "distinct_days": len({(r.get("at") or "")[:10] for r in rows}),
    }


def main() -> None:
    row = capture(trigger="cli")
    if row is None:
        print("composite unavailable — nothing logged", file=sys.stderr)
        raise SystemExit(1)
    print(f"logged {row['at']}  composite {row['composite']:+.3f} "
          f"({row['label']})  {len(row['components'])} components")


if __name__ == "__main__":
    main()
