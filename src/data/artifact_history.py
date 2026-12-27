"""Accumulate a historical series from each engine's published headline.

ROADMAP: artifact-history. This exists because of a concrete failure. On
2026-12-27 a geopolitical feature could not be added to the price forecast,
not because the idea was wrong but because there was nothing to estimate it
from: 21 distinct days of geopolitical risk score, 3 distinct values, zero
observations before the crisis. 14 of 802 panel weeks could carry a value.
The engines had been publishing a headline every run for months and nothing
was keeping it.

Nothing here pays off today. It pays off in a year, which is exactly why it
has to start now — every day it is not running is a day of history that does
not exist later.

TWO TIMESTAMPS, AND THE DIFFERENCE BETWEEN THEM IS THE WHOLE POINT.

  captured_at  when this platform KNEW the value. This is the one a forecast
               may condition on, because it is the only one that was
               available at the time.
  as_of        when the underlying thing was MEASURED. Always on or before
               captured_at, sometimes by weeks.

Conflating them is precisely how this session nearly shipped a fabricated
edge: aligning inventory surprise to the EIA *period* date rather than its
publication date produced an IC of -0.13 (p 0.0003) that collapsed to +0.007
(p 0.85) once aligned to when the number was actually published. Both columns
are stored, always, so a future modeller has to choose deliberately rather
than inherit whichever the file happened to carry.

LONG FORMAT, ON PURPOSE. One row per (captured_at, series, value). A new
series is a new row, never a schema migration, so adding an engine later
cannot invalidate what is already stored.

NEVER BACKFILLED. Seeding from data/signal_log.jsonl is legitimate because
those rows were genuinely recorded at the time and carry their own timestamp.
Nothing is interpolated, smoothed, or carried backwards. A series simply
begins when capture began, and says so.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = _REPO_ROOT / "data"
HISTORY_CSV = DATA_DIR / "artifact_history.csv"
SIGNAL_LOG = DATA_DIR / "signal_log.jsonl"

FIELDS = ("captured_at", "series", "value", "as_of", "source")

# artifact stem -> {series name: field in artifact["data"]}
SERIES: dict[str, dict[str, str]] = {
    "composite_signal": {
        "composite_score": "composite_score",
        # The composite is a DIFFERENT STATISTIC either side of a weights
        # change. Without this, the series silently mixes regimes and a future
        # modeller has no way to segment it — which is precisely what this
        # whole file exists to prevent. Captured as a number so it fits the
        # long format with no migration; join on captured_at to split the
        # series at each boundary.
        "composite_weights_version": "_weights_version",
    },
    "geopolitical_risk": {
        "geopolitical_risk": "risk_score",
        "geo_unmeasured_events": "unmeasured_event_count",
        "geo_seaborne_share_at_risk": "seaborne_trade_share_at_risk",
    },
    "supply_chain_stress": {"supply_chain_stress": "stress_score"},
    "market_sentiment": {
        "market_sentiment": "sentiment_signal",
        "cftc_net_noncommercial": "net_noncommercial_contracts",
        "cftc_positioning_z3y": "positioning_zscore_3y",
    },
    "macro_conditions": {"macro_signal": "macro_signal"},
    "signal_confidence": {"confidence_score": "confidence_score"},
    "risk_assessment": {"platform_risk_score": "overall_risk_score"},
    "price_forecast": {
        "forecast_4w_point": "point_forecast",
        "forecast_4w_expected_return": "expected_return_4w",
    },
    "price_momentum": {"wti_close": "last_close"},
    "data_quality_report": {"data_quality_overall": "overall_quality"},
    # Research-only, deliberately not in the composite. Recorded here from day
    # one precisely BECAUSE it cannot be validated yet: the geopolitical
    # feature was impossible to estimate for want of exactly this history.
    "news_narrative": {"news_sentiment": "news_sentiment"},
}

# Fields in signal_log.jsonl that seed a series, with the artifact-equivalent
# name so seeded and live rows land in the same series.
SEED_FIELDS: dict[str, str] = {
    "composite": "composite_score",
    # signal_log.jsonl records weights_source on every row, so the historical
    # regime is READ, not inferred. Without it the seeded composite history
    # and the live history would sit in one undifferentiated series across a
    # weights boundary.
    "weights_source": "composite_weights_version",
    "geo_risk": "geopolitical_risk",
    "supply_stress": "supply_chain_stress",
    "confidence_score": "confidence_score",
    "risk_score": "platform_risk_score",
    "forecast_4w": "forecast_4w_point",
    "wti": "wti_close",
}


def _display_path(p: Path) -> str:
    try:
        return str(p.relative_to(_REPO_ROOT))
    except ValueError:
        return str(p)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read() -> list[dict[str, str]]:
    if not HISTORY_CSV.exists():
        return []
    with HISTORY_CSV.open(newline="") as fh:
        return list(csv.DictReader(fh))


def _key(row: dict[str, Any]) -> tuple:
    """Identity for de-duplication.

    Keyed on the captured DAY rather than the instant: the terminal refreshes
    every 30 minutes, and 48 identical rows a day is noise, not history. A
    genuinely new measurement changes `as_of` or `value` and is kept.
    """
    return (str(row["captured_at"])[:10], row["series"],
            str(row["as_of"]), str(row["value"]))


def _write(rows: list[dict[str, Any]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = HISTORY_CSV.with_suffix(".csv.tmp")
    with tmp.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for r in sorted(rows, key=lambda r: (str(r["captured_at"]), r["series"])):
            w.writerow({k: r.get(k, "") for k in FIELDS})
    tmp.replace(HISTORY_CSV)


def _artifact(stem: str) -> dict[str, Any] | None:
    p = DATA_DIR / f"{stem}.json"
    if not p.exists():
        return None
    try:
        art = json.loads(p.read_text())
    except Exception:                                      # noqa: BLE001
        return None
    if art.get("status") != "success":
        return None
    return art.get("data") or None


def capture(now: str | None = None) -> dict[str, Any]:
    """Append today's headline values. Returns a summary; never raises."""
    now = now or _now()
    existing = _read()
    seen = {_key(r) for r in existing}
    added: list[dict[str, Any]] = []
    skipped_absent: list[str] = []

    for stem, mapping in SERIES.items():
        data = _artifact(stem)
        if data is None:
            skipped_absent.append(stem)
            continue
        as_of = data.get("as_of") or ""
        for series, field in mapping.items():
            if field == "_weights_version":
                # "config/weights.json v4" -> 4
                import re as _re
                m = _re.search(r"v(\d+)\s*$", str(data.get("weights_source", "")))
                val = int(m.group(1)) if m else None
            else:
                val = data.get(field)
            if val is None or isinstance(val, bool):
                continue
            if not isinstance(val, (int, float)):
                continue
            row = {"captured_at": now, "series": series, "value": val,
                   "as_of": as_of, "source": f"{stem}.json"}
            if _key(row) in seen:
                continue
            seen.add(_key(row))
            added.append(row)

    write_error = None
    if added:
        try:
            _write(existing + added)
        except Exception as exc:                           # noqa: BLE001
            # Losing one day of history is a small loss. Failing the workflow
            # that just produced the day's signal is not. The docstring
            # promises this cannot raise, so it must not.
            write_error = f"{type(exc).__name__}: {exc}"
            added = []
    return {
        "captured_at": now,
        "write_error": write_error,
        "rows_added": len(added),
        "rows_total": len(existing) + len(added),
        "series_written": sorted({r["series"] for r in added}),
        "artifacts_absent": skipped_absent,
        # relative_to() RAISES when the path is not under the repo root, and
        # this function promises never to raise. Fall back to the full path.
        "csv": _display_path(HISTORY_CSV),
    }


def seed_from_signal_log() -> dict[str, Any]:
    """One-time seed from rows that were genuinely recorded at the time.

    Not a backfill: every row carries its own `at` timestamp from when the
    signal actually ran. Nothing is interpolated or carried backwards.
    """
    if not SIGNAL_LOG.exists():
        return {"rows_added": 0, "reason": "signal_log.jsonl absent"}
    existing = _read()
    seen = {_key(r) for r in existing}
    added: list[dict[str, Any]] = []
    for line in SIGNAL_LOG.read_text().splitlines():
        try:
            r = json.loads(line)
        except Exception:                                  # noqa: BLE001
            continue
        at = r.get("at")
        if not at:
            continue
        for field, series in SEED_FIELDS.items():
            val = r.get(field)
            if val is None or isinstance(val, bool):
                continue
            if series == "composite_weights_version":
                import re as _re
                m = _re.search(r"v(\d+)\s*$", str(val))
                if not m:
                    continue
                val = int(m.group(1))
            if not isinstance(val, (int, float)):
                continue
            # geo carries its own measurement date in the log; everything else
            # was measured the day it was logged as far as the log records.
            as_of = (r.get("geo_evidence_as_of") or "") \
                if series == "geopolitical_risk" else at[:10]
            row = {"captured_at": at, "series": series, "value": val,
                   "as_of": as_of, "source": "signal_log.jsonl (seed)"}
            if _key(row) in seen:
                continue
            seen.add(_key(row))
            added.append(row)
    if added:
        try:
            _write(existing + added)
        except Exception as exc:                           # noqa: BLE001
            return {"rows_added": 0, "write_error": f"{type(exc).__name__}: {exc}"}
    return {"rows_added": len(added), "rows_total": len(existing) + len(added),
            "series_seeded": sorted({r["series"] for r in added})}


def summary() -> dict[str, Any]:
    """Per-series coverage: the question 'is this estimable yet?'"""
    rows = _read()
    out: dict[str, Any] = {}
    for r in rows:
        s = out.setdefault(r["series"], {"rows": 0, "days": set(),
                                         "values": set(), "first": None,
                                         "last": None})
        s["rows"] += 1
        d = r["captured_at"][:10]
        s["days"].add(d)
        s["values"].add(r["value"])
        s["first"] = d if s["first"] is None else min(s["first"], d)
        s["last"] = d if s["last"] is None else max(s["last"], d)
    return {k: {"rows": v["rows"], "distinct_days": len(v["days"]),
                "distinct_values": len(v["values"]),
                "first": v["first"], "last": v["last"]}
            for k, v in sorted(out.items())}


def main() -> None:
    import sys
    if "--seed" in sys.argv:
        print(json.dumps(seed_from_signal_log(), indent=2))
    print(json.dumps(capture(), indent=2))
    print("\nCoverage:")
    for s, v in summary().items():
        print(f"  {s:<30} {v['distinct_days']:>4}d  {v['distinct_values']:>4} values  "
              f"{v['first']} -> {v['last']}")


if __name__ == "__main__":
    main()
