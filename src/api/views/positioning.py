"""Positioning: where the big money is already placed.

This is the closest thing the platform has to "large buys or stops coming".
It is the CFTC Commitments of Traders report: the net futures position of
non-commercial traders, i.e. speculators rather than hedgers. An extreme
reading is a crowded trade, and crowded trades are what unwind violently.

What it is NOT: it is not a live order book, and it cannot see resting stops
or iceberg bids. Nobody publishes those. Treating a positioning extreme as
"stops are coming" would be an invention, so this view says what the data
can support and no more.
"""
from __future__ import annotations

import csv

from .base import DATA_DIR, Metric, View, ViewDetail

EXTREME_Z = 1.5
TRAILING_WEEKS = 52          # window for the point-in-time z


def _load_history() -> list[dict]:
    """The weekly series the engine now persists. Absent file -> no series."""
    path = DATA_DIR / "cftc_positioning.csv"
    if not path.exists():
        return []
    try:
        with open(path, newline="") as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        return []
    out = []
    for r in rows:
        try:
            out.append({"date": r["date"][:10],
                        "value": float(r["net_noncommercial_contracts"]),
                        "pct_oi": float(r["net_pct_open_interest"])})
        except (KeyError, ValueError):
            continue              # a malformed row is skipped, never patched
    return out


def _trailing_z(hist: list[dict]) -> list[dict]:
    """Z-score each week against ONLY the weeks before it.

    Scoring the whole series against its own full-window mean and standard
    deviation would mark historical crowding using information from its
    future. That is hindsight dressed as a signal, and it is the same
    mistake that makes a backtest lie. Each point here sees only its own
    past, so a marker means the reading was already extreme at the time.
    """
    marked = []
    for i in range(TRAILING_WEEKS, len(hist)):
        window = [h["pct_oi"] for h in hist[i - TRAILING_WEEKS:i]]
        mean = sum(window) / len(window)
        var = sum((x - mean) ** 2 for x in window) / (len(window) - 1)
        sd = var ** 0.5
        if sd == 0:
            continue
        z = (hist[i]["pct_oi"] - mean) / sd
        if abs(z) >= EXTREME_Z:
            marked.append({"date": hist[i]["date"],
                           "label": f"crowded {'short' if z < 0 else 'long'} "
                                    f"(z {z:+.1f})"})
    return marked


class Positioning(View):
    title = "Positioning"
    subtitle = "Where speculators are already placed"
    doc = "021"
    artifact = "market_sentiment"
    order = 60
    help_text = ("The net bet of speculative traders in WTI futures, from the "
                 "weekly CFTC report. When this reaches an extreme, the trade "
                 "is crowded and prone to a sharp unwind. It is published with "
                 "a lag and is not a live view of orders.")

    def detail(self) -> ViewDetail:
        s = self.load_artifact()
        if not s:
            return ViewDetail(as_of=None, health="failed",
                              message="market_sentiment.json has not been published.")
        z = s.get("positioning_zscore_3y")
        net = s.get("net_noncommercial_contracts")
        chg = s.get("net_change_4w_contracts")
        oi = s.get("open_interest")
        m, notes, markers = [], [], []

        m.append(Metric(
            label="Net speculative position", value=net, units="contracts",
            as_of=s.get("as_of"),
            context="Positive means speculators are net long — betting on a "
                    "higher price. Each contract is 1,000 barrels.",
            extreme=(f"{net * 1000:,.0f} barrels of exposure"
                     if isinstance(net, (int, float)) else ""),
        ))
        if isinstance(z, (int, float)):
            crowded = abs(z) >= EXTREME_Z
            m.append(Metric(
                label="How unusual that is", value=round(z, 2), units="z-score",
                as_of=s.get("as_of"), tone="warn" if crowded else "neutral",
                context="Standard deviations from the 3-year average. Beyond "
                        f"{EXTREME_Z:+.1f} the trade is crowded.",
                extreme=("CROWDED — prone to a sharp unwind" if crowded
                         else "within the normal range"),
            ))
        if isinstance(chg, (int, float)):
            m.append(Metric(
                label="Four-week change", value=chg, units="contracts",
                as_of=s.get("as_of"), tone="warn" if abs(chg) > 20000 else "neutral",
                context=("Speculators have been CUTTING longs." if chg < 0
                         else "Speculators have been adding."),
            ))
        if isinstance(oi, (int, float)):
            m.append(Metric(
                label="Total open interest", value=oi, units="contracts",
                as_of=s.get("as_of"),
                context="Every open futures contract. The net position above is "
                        f"{s.get('net_pct_open_interest', 0):.1%} of it."))

        if isinstance(z, (int, float)) and abs(z) >= EXTREME_Z and s.get("as_of"):
            notes.append(
                f"CROWDED POSITIONING. At z {z:+.2f}, speculative positioning is "
                f"{abs(z):.1f} standard deviations from its 3-year norm. That is a "
                f"condition, not a forecast: crowded trades unwind sharply, but "
                f"nothing here says when or in which direction."
            )

        hist = _load_history()
        series, series_label = [], ""
        if hist:
            series = [{"date": h["date"], "value": h["value"]} for h in hist]
            series_label = "Net speculative position, contracts"
            markers = _trailing_z(hist)
            notes.append(
                f"The line is {len(series)} weekly reports, "
                f"{series[0]['date']} to {series[-1]['date']}, read from "
                f"data/cftc_positioning.csv. Markers are weeks where positioning "
                f"was already beyond {EXTREME_Z:+.1f} standard deviations measured "
                f"against the {TRAILING_WEEKS} weeks BEFORE each one — so a marker "
                f"is what was knowable at the time, not hindsight. The headline "
                f"z {z if isinstance(z, (int, float)) else '?'} is the engine's own, "
                f"measured against the whole window, so the two will not always "
                f"agree."
            )
        else:
            notes.append(
                "NO SERIES AVAILABLE. data/cftc_positioning.csv has not been "
                "written yet — run the market sentiment engine. Nothing is drawn "
                "rather than a line guessed from one point."
            )
        notes.append(
            "This cannot see resting stop orders or large bids. No public feed "
            "carries them. Positioning tells you the trade is crowded; it does "
            "not tell you orders are coming."
        )
        if s.get("staleness_days") is not None:
            notes.append(f"CFTC data is {s['staleness_days']} day(s) old; the report "
                         f"is weekly and always published with a lag.")
        return ViewDetail(
            as_of=s.get("as_of"), headline=s.get("sentiment_signal"),
            headline_label="sentiment, -1 to +1",
            level=s.get("sentiment_label") or "",
            summary="Speculative futures positioning from the weekly CFTC report.",
            metrics=m, notes=notes, markers=markers,
            series=series, series_label=series_label,
        )
