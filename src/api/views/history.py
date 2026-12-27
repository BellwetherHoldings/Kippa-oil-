"""History: how much of a record this platform has actually kept.

The engines publish a headline every run. Until 2026-12-27 nothing stored it,
and the cost showed up concretely: a geopolitical feature could not be added
to the price forecast because there were 21 distinct days of geopolitical risk
score to estimate from, with 3 distinct values and no pre-crisis observations.

So this view answers one question per series — IS THERE ENOUGH YET? — and it
answers it with the arithmetic rather than a feeling. A weekly signal needs
roughly 800 observations before an information coefficient of 0.07 is
distinguishable from zero at n=802 (SE(IC) = 1/sqrt(n-1) = 0.035). Anything
far short of that is a record, not yet a sample.

It deliberately shows how far off each series is, including when that is
years. A progress bar that flatters is worse than no progress bar.
"""
from __future__ import annotations

import csv
from datetime import date, datetime, timezone

from .base import DATA_DIR, Metric, View, ViewDetail

# Observations at which a weekly IC of ~0.07 becomes distinguishable from
# zero at t=2. Not a target to celebrate — a scale to measure against.
USABLE_OBSERVATIONS = 800


def _rows() -> list[dict]:
    path = DATA_DIR / "artifact_history.csv"
    if not path.exists():
        return []
    try:
        with open(path, newline="") as fh:
            return list(csv.DictReader(fh))
    except OSError:
        return []


def _coverage(rows: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in rows:
        s = out.setdefault(r.get("series", "?"),
                           {"days": set(), "values": set(), "rows": 0})
        s["rows"] += 1
        s["days"].add(str(r.get("captured_at", ""))[:10])
        s["values"].add(r.get("value"))
    return out


class HistoryView(View):
    title = "History"
    subtitle = "what record exists, and whether it is a sample yet"
    doc = "docs/010_Backtesting.md"
    artifact = ""                      # no JSON artifact; see source_file
    source_file = "artifact_history.csv"
    order = 70
    stale_after_days = 7
    help_text = (
        "Every engine publishes a number each run. This is how many of those "
        "numbers have been KEPT, per series. It matters because you cannot "
        "test whether a signal works on data you never saved — and this "
        "platform discovered that the hard way when a geopolitical input "
        "could not be added to the forecast for want of history. 'Days' is "
        "how many separate days a value was recorded. 'Distinct values' "
        "matters just as much: a number that never moves teaches nothing, "
        "however many days of it you have. Nothing here is a forecast."
    )

    def detail(self) -> ViewDetail:
        rows = _rows()
        if not rows:
            return ViewDetail(
                as_of=date.today().isoformat(),
                headline="no record yet",
                headline_label="series kept",
                summary=("Nothing has been captured. The history file is "
                         "absent, so no series exists to measure."),
                notes=["Capture runs as the last step of every workflow; if "
                       "this stays empty, that step is not running."],
            )

        cov = _coverage(rows)
        latest = max(str(r.get("captured_at", "")) for r in rows)[:10]
        # Report the LONGEST series, not the count of series: a hundred series
        # one day old is not a record of anything.
        best = max(cov.values(), key=lambda v: len(v["days"]))
        best_days = len(best["days"])

        metrics = []
        for name, v in sorted(cov.items(), key=lambda kv: -len(kv[1]["days"])):
            days, vals = len(v["days"]), len(v["values"])
            short = max(0, USABLE_OBSERVATIONS - days)
            if vals <= 1:
                ctx = "constant so far — carries no information yet"
                tone = "bad"
            elif days < 60:
                ctx = f"{short} more days to a testable sample (~{short/365:.1f}y)"
                tone = "warn"
            elif days < USABLE_OBSERVATIONS:
                ctx = f"{short} more days (~{short/365:.1f}y) to a testable sample"
                tone = "warn"
            else:
                ctx = "long enough to test against"
                tone = "good"
            metrics.append(Metric(
                label=name.replace("_", " "),
                value=f"{days}d",
                units=f"{vals} distinct",
                context=ctx,
                tone=tone,
            ))

        notes = [
            f"A weekly signal needs roughly {USABLE_OBSERVATIONS} observations "
            f"before an IC of 0.07 separates from zero. The longest series "
            f"here is {best_days} days. Most of this will not be usable for "
            f"years, and saying otherwise would be dishonest.",
            "Two timestamps are stored for every value: when the platform "
            "KNEW it, and when the underlying thing was MEASURED. Only the "
            "first may be used to condition a forecast — using the second is "
            "the lookahead error that produced a false inventory edge in this "
            "repository.",
            "Nothing is backfilled. A series begins when capture began. The "
            "rows before 2026-12-27 were seeded from signal_log.jsonl, which "
            "recorded them at the time.",
        ]

        return ViewDetail(
            as_of=latest,
            headline=f"{best_days}",
            headline_label="longest series (days)",
            level=f"{len(cov)} series tracked",
            summary=(
                f"{len(rows)} values kept across {len(cov)} series. The "
                f"longest run is {best_days} days. This exists so that a "
                f"future version of this platform can test ideas the current "
                f"one cannot."
            ),
            metrics=metrics,
            notes=notes,
        )
