"""
EIA report days — markers on the price chart.

Each marker is the reference week of an EIA Weekly Petroleum Status Report
(the inventory print). Built from data we already hold in
data/crude_inventories.csv — no network call, no key.

This is the worked example for docs/ADDING_A_LAYER.md.
"""

from __future__ import annotations

import csv
from pathlib import Path

from .base import HEALTH_FAILED, Layer, LayerResult

_REPO_ROOT = Path(__file__).resolve().parents[3]
_INVENTORIES = _REPO_ROOT / "data" / "crude_inventories.csv"

#: Only mark report weeks this recent, so the chart does not fill with flags.
_MAX_MARKERS = 120


class EIAReportDays(Layer):
    name = "EIA report days"
    source = "data/crude_inventories.csv (EIA Weekly Petroleum Status Report)"
    refresh_minutes = 1440
    render = "price_markers"
    stale_after_days = 21
    help_text = (
        "A flag on each week the EIA published its crude inventory report. "
        "Prices often jump on these days, so they explain sudden moves. "
        "The number on each flag is that week's change in stock, in "
        "thousands of barrels — a plus means stock built up, a minus means "
        "it was drawn down."
    )

    def load(self) -> LayerResult:
        if not _INVENTORIES.exists():
            return LayerResult(
                as_of=None,
                health=HEALTH_FAILED,
                summary="No inventory file yet.",
                message=(
                    "data/crude_inventories.csv is missing. Run "
                    "`oil data pull` (needs an EIA key in .env)."
                ),
            )

        rows: list[dict[str, str]] = []
        with _INVENTORIES.open(newline="") as fh:
            for row in csv.DictReader(fh):
                if row.get("period"):
                    rows.append(row)

        if not rows:
            return LayerResult(
                as_of=None,
                health=HEALTH_FAILED,
                summary="Inventory file is empty.",
                message="data/crude_inventories.csv parsed to zero rows.",
            )

        rows = rows[-_MAX_MARKERS:]
        points = []
        for row in rows:
            change = row.get("weekly_change") or ""
            try:
                change_val = float(change) if change else None
            except ValueError:
                change_val = None
            points.append(
                {
                    "date": row["period"],
                    "label": "EIA",
                    "change": change_val,
                    "level": _as_float(row.get("value")),
                }
            )

        newest = rows[-1]["period"]
        latest_change = points[-1]["change"]
        if latest_change is None:
            summary = f"{len(points)} report weeks marked."
        else:
            direction = "build" if latest_change > 0 else "draw"
            summary = (
                f"{len(points)} report weeks marked. Latest {newest}: "
                f"{abs(latest_change):,.0f} thousand barrel {direction}."
            )

        return LayerResult(
            as_of=newest,
            points=points,
            summary=summary,
            units="thousand barrels",
        )


def _as_float(raw: str | None) -> float | None:
    if raw in (None, ""):
        return None
    try:
        return float(raw)
    except ValueError:
        return None
