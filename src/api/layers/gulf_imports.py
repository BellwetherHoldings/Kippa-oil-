"""
Persian Gulf crude into the US — its own panel.

An independent, physical check on whether a chokepoint disruption is real.
The event registry's volume_at_risk is hand-curated and goes stale; this
is measured landed cargo, dated by the EIA.

Source: EIA-814 company-level imports (api.eia.gov crude-oil-imports),
restricted to destinationId=US and aggregated over Gulf origin countries.

Caches to data/gulf_imports.csv so the panel still renders when the feed
is down. It never invents a month: a gap in the source is a gap here.

Honest limits, surfaced in the UI (not buried here):
  - EIA publishes this ~3 months in arrears. It cannot describe today.
  - Gulf barrels are only ~2% of US imports; Asia is the main destination.
    A recovery in US-landed volume is suggestive, not proof a strait is open.
"""

from __future__ import annotations

import csv
import json
import os
import statistics
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .base import HEALTH_FAILED, Layer, LayerResult

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CACHE = _REPO_ROOT / "data" / "gulf_imports.csv"

_API = "https://api.eia.gov/v2/crude-oil-imports/data/"
_PAGE = 5000
_TIMEOUT = 90

#: Producers whose seaborne exports transit (or historically transited) Hormuz.
GULF_ORIGINS = {
    "Saudi Arabia", "Iraq", "Kuwait", "United Arab Emirates",
    "Qatar", "Iran", "Bahrain", "Oman",
}

#: Compare against the most recent full year, not a 10-year mean. US Gulf
#: imports fell from ~54,000 to ~15,000 thousand bbl/month between 2016 and
#: 2025 as shale displaced them; a long mean would read that structural
#: decline as a disruption.
BASELINE_YEAR = "2025"


class GulfImports(Layer):
    name = "Gulf crude into the US"
    source = "EIA-814 company-level imports (api.eia.gov), destination US"
    refresh_minutes = 10080  # weekly; the series only updates monthly
    render = "panel"
    stale_after_days = 150  # EIA publishes ~3 months in arrears
    help_text = (
        "How much crude the US actually received from Persian Gulf "
        "countries each month, compared with the 2025 average. A collapse "
        "to zero means cargoes stopped: that is hard evidence a shipping "
        "route was shut. A return to the normal range means they resumed. "
        "This arrives about three months late, so it tells you what did "
        "happen, not what is happening today."
    )

    def load(self) -> LayerResult:
        months = _read_cache()
        fetch_error = ""

        if _cache_is_due(months):
            try:
                fetched = _fetch_all()
                if fetched:
                    months = fetched
                    _write_cache(months)
            except Exception as exc:  # noqa: BLE001 - fall back to cache
                fetch_error = f"{type(exc).__name__}: {exc}"

        if not months:
            return LayerResult(
                as_of=None,
                health=HEALTH_FAILED,
                summary="No Gulf import data available.",
                message=(
                    fetch_error
                    or "No cache at data/gulf_imports.csv and no EIA key to "
                       "fetch with. Add EIA_API_KEY to .env."
                ),
            )

        ordered = sorted(months.items())
        points = [{"month": m, "quantity": q} for m, q in ordered]

        baseline_vals = [q for m, q in ordered if m.startswith(BASELINE_YEAR)]
        baseline = statistics.mean(baseline_vals) if baseline_vals else None

        for point in points:
            point["vs_baseline_pct"] = (
                None if not baseline else 100 * (point["quantity"] / baseline - 1)
            )

        newest_month, newest_q = ordered[-1]
        summary = _summarise(points, baseline, newest_month, newest_q)

        extra = {
            "baseline_year": BASELINE_YEAR,
            "baseline_monthly": baseline,
            "origins": sorted(GULF_ORIGINS),
            "shutoff_months": [p["month"] for p in points if p["quantity"] == 0],
            "caveat": (
                "Published ~3 months in arrears and covers US-landed cargo "
                "only (~2% of US imports). Suggestive of a route's state, "
                "not proof of it."
            ),
        }
        if fetch_error:
            extra["fetch_error"] = fetch_error
            extra["served_from"] = "cache"

        return LayerResult(
            as_of=newest_month,
            points=points,
            summary=summary,
            units="thousand barrels per month",
            extra=extra,
        )


def _summarise(points, baseline, newest_month, newest_q) -> str:
    shutoffs = [p["month"] for p in points if p["quantity"] == 0]
    if baseline:
        pct = 100 * (newest_q / baseline - 1)
        state = "in the normal range" if abs(pct) <= 25 else (
            "well below normal" if pct < 0 else "well above normal"
        )
        head = (
            f"{newest_month}: {newest_q:,.0f} thousand barrels, "
            f"{pct:+.0f}% against the {BASELINE_YEAR} average — {state}."
        )
    else:
        head = f"{newest_month}: {newest_q:,.0f} thousand barrels."

    if shutoffs:
        head += (
            f" Cargoes stopped completely in {', '.join(shutoffs[-3:])}"
            f" ({len(shutoffs)} month(s) at zero in this series)."
        )
    return head


def _cache_is_due(months: dict[str, float]) -> bool:
    if not months or not _CACHE.exists():
        return True
    age_s = (
        datetime.now(timezone.utc).timestamp() - _CACHE.stat().st_mtime
    )
    return age_s > GulfImports.refresh_minutes * 60


def _fetch_all() -> dict[str, float]:
    key = os.getenv("EIA_API_KEY")
    if not key:
        raise RuntimeError("EIA_API_KEY is not set")

    totals: dict[str, float] = {}
    offset = 0
    while True:
        payload = _fetch_page(key, offset)
        rows = payload.get("data", [])
        if not rows:
            break
        for row in rows:
            if row.get("originName") not in GULF_ORIGINS:
                continue
            raw = row.get("quantity")
            if raw in (None, ""):
                continue  # a missing cargo figure is skipped, never zero-filled
            totals[row["period"]] = totals.get(row["period"], 0.0) + float(raw)
        offset += _PAGE
        if offset >= int(payload.get("total", 0)):
            break
    return totals


def _fetch_page(key: str, offset: int) -> dict:
    params = [
        ("frequency", "monthly"),
        ("data[0]", "quantity"),
        ("facets[destinationId][]", "US"),
        ("start", "2016-01"),
        ("sort[0][column]", "period"),
        ("sort[0][direction]", "asc"),
        ("offset", str(offset)),
        ("length", str(_PAGE)),
        ("api_key", key),
    ]
    url = _API + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=_TIMEOUT) as response:
        return json.load(response).get("response", {})


def _read_cache() -> dict[str, float]:
    if not _CACHE.exists():
        return {}
    out: dict[str, float] = {}
    try:
        with _CACHE.open(newline="") as fh:
            for row in csv.DictReader(fh):
                if row.get("month") and row.get("quantity") not in (None, ""):
                    out[row["month"]] = float(row["quantity"])
    except (OSError, ValueError):
        return {}
    return out


def _write_cache(months: dict[str, float]) -> None:
    _CACHE.parent.mkdir(parents=True, exist_ok=True)
    with _CACHE.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["month", "quantity"])
        for month, quantity in sorted(months.items()):
            writer.writerow([month, f"{quantity:.0f}"])
