"""
Market Sentiment Intelligence Engine — institutional positioning from CFTC.

Governed by docs/021_Market_Sentiment_Intelligence.md. Reads the CFTC
Commitments of Traders (legacy, futures-only) public dataset for NYMEX
WTI crude and scores speculative positioning: net non-commercial length
as a share of open interest, standardized against 3 years of history.
Institutional positioning is the strongest free sentiment proxy available
(futures positioning intelligence, doc 021).

No API key required — publicreporting.cftc.gov is a public Socrata API.

Usage:
    python src/intelligence/market_sentiment/engine.py

Publishes:
    data/market_sentiment.json
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import requests

_REPO_ROOT = Path(__file__).resolve().parents[3]
# The scored history was being computed and thrown away: the engine held 156
# weekly reports, published only the latest reading, and every downstream
# consumer was left with a single point. Persisting it here costs nothing and
# is what lets a view draw an actual trend instead of a note apologising for
# its absence. The signal itself is untouched — this only writes down what
# score_positioning already computed.
HISTORY_CSV = _REPO_ROOT / "data" / "cftc_positioning.csv"
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.base import Engine

COT_URL = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
NYMEX_WTI_CODE = "067651"     # CRUDE OIL, LIGHT SWEET — NYMEX
HISTORY_WEEKS = 156
FULL_SCORE_Z = 2.0            # |z| of net positioning that maps to ±1


ANNUAL_URL = "https://www.cftc.gov/files/dea/history/deacot{year}.zip"
_ANNUAL_COLS = {
    "As of Date in Form YYYY-MM-DD": "date",
    "CFTC Contract Market Code": "code",
    "Noncommercial Positions-Long (All)": "noncomm_positions_long_all",
    "Noncommercial Positions-Short (All)": "noncomm_positions_short_all",
    "Open Interest (All)": "open_interest_all",
}
_NUM = ("noncomm_positions_long_all", "noncomm_positions_short_all",
        "open_interest_all")


def fetch_cot_socrata(timeout: int = 30) -> pd.DataFrame:
    """Legacy futures-only COT for NYMEX WTI from CFTC's public Socrata API."""
    resp = requests.get(
        COT_URL,
        params={
            "$where": f"cftc_contract_market_code='{NYMEX_WTI_CODE}'",
            "$order": "report_date_as_yyyy_mm_dd ASC",
            "$limit": 5000,
            "$select": ",".join(["report_date_as_yyyy_mm_dd", *_NUM]),
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    rows = resp.json()
    if not rows:
        raise ValueError("CFTC Socrata returned no rows for NYMEX WTI.")
    df = pd.DataFrame(rows).rename(columns={"report_date_as_yyyy_mm_dd": "date"})
    return df[["date", *_NUM]]


def parse_annual_file(text: str) -> pd.DataFrame:
    """Parse one CFTC legacy futures-only annual file (annual.txt inside
    deacotYYYY.zip) down to NYMEX WTI rows."""
    import io
    raw = pd.read_csv(io.StringIO(text), dtype=str, skipinitialspace=True)
    raw.columns = [c.strip() for c in raw.columns]
    missing = [c for c in _ANNUAL_COLS if c not in raw.columns]
    if missing:
        raise ValueError(f"CFTC annual file missing columns: {missing}")
    df = raw[list(_ANNUAL_COLS)].rename(columns=_ANNUAL_COLS)
    df["code"] = df["code"].str.strip()
    df = df[df["code"] == NYMEX_WTI_CODE]
    return df[["date", *_NUM]]


def fetch_cot_annual(years: list[int], timeout: int = 60) -> pd.DataFrame:
    """Keyless fallback: CFTC's public historical compressed files."""
    import io
    import zipfile
    frames = []
    for y in years:
        resp = requests.get(ANNUAL_URL.format(year=y), timeout=timeout)
        resp.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            name = zf.namelist()[0]
            frames.append(parse_annual_file(zf.read(name).decode("latin-1")))
    if not frames:
        raise ValueError("no CFTC annual files fetched")
    return pd.concat(frames, ignore_index=True)


def clean_history(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    for col in _NUM:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return (df.dropna()
            .drop_duplicates(subset=["date"], keep="last")
            .sort_values("date")
            .reset_index(drop=True)
            .tail(HISTORY_WEEKS))


def _write_history(df: pd.DataFrame) -> int | None:
    """Persist the weekly series. Returns rows written, or None on failure.

    Only columns that were actually measured or directly derived from them.
    No z-score column: a stored z would be computed against this window's own
    mean and standard deviation, so every historical row would carry a number
    that could not have been known on its own date. That is the same
    lookahead that makes a backtest lie, and it has no place in a file other
    code will read as history.
    """
    try:
        out = df[["date", "net_noncomm", "net_pct_oi", "open_interest_all",
                  "noncomm_positions_long_all", "noncomm_positions_short_all"]].copy()
        out["date"] = out["date"].dt.date
        out = out.rename(columns={
            "net_noncomm": "net_noncommercial_contracts",
            "net_pct_oi": "net_pct_open_interest",
            "open_interest_all": "open_interest",
            "noncomm_positions_long_all": "noncommercial_long",
            "noncomm_positions_short_all": "noncommercial_short",
        })
        # MERGE WITH WHAT IS ALREADY ON DISK. This used to write `out`
        # straight over the file, so a short fetch DESTROYED accumulated
        # history: on 2026-12-27 the file went from 156 weeks starting
        # 2024-01-09 to 60 weeks starting 2025-09-02, losing the most recent
        # two months as well as the oldest year, while market_sentiment.json
        # still advertised 156 rows. Doc 001 invariant 6 — historical
        # information must remain preserved — and the same lesson as
        # artifact-history: a RECORD accumulates, it is not replaced by the
        # latest snapshot.
        HISTORY_CSV.parent.mkdir(parents=True, exist_ok=True)
        if HISTORY_CSV.exists():
            try:
                prior = pd.read_csv(HISTORY_CSV)
                prior["date"] = pd.to_datetime(prior["date"]).dt.date
                before = len(prior)
                out = (pd.concat([prior, out], ignore_index=True)
                       .drop_duplicates(subset=["date"], keep="last")
                       .sort_values("date")
                       .reset_index(drop=True))
                # Trim only from the OLD end, and only past the window.
                if len(out) > HISTORY_WEEKS:
                    out = out.tail(HISTORY_WEEKS).reset_index(drop=True)
                if len(out) < before:
                    # Cannot happen via merge; if it ever does, keep the file.
                    return None
            except Exception:                           # noqa: BLE001
                # An unreadable existing file is not a licence to delete it.
                return None
        out.to_csv(HISTORY_CSV, index=False)
        return len(out)
    except Exception:                                   # noqa: BLE001
        return None


def score_positioning(df: pd.DataFrame) -> dict[str, Any]:
    """Pure scoring step: net non-commercial length as a share of OI,
    z-scored over the history window, mapped to [-1, +1]."""
    if len(df) < 52:
        raise ValueError(f"Only {len(df)} weeks of COT history — need ≥52.")
    df = df.copy()
    df["net_noncomm"] = (df["noncomm_positions_long_all"]
                         - df["noncomm_positions_short_all"])
    df["net_pct_oi"] = df["net_noncomm"] / df["open_interest_all"]
    latest = df.iloc[-1]
    hist = df["net_pct_oi"]
    z = float((latest["net_pct_oi"] - hist.mean()) / hist.std())
    signal = max(-1.0, min(1.0, z / FULL_SCORE_Z))
    change_4w = float(latest["net_noncomm"] - df.iloc[-5]["net_noncomm"]) \
        if len(df) >= 5 else 0.0
    return {"df": df, "latest": latest, "z": z, "signal": signal,
            "change_4w": change_4w}


class MarketSentimentEngine(Engine):
    name = "market_sentiment"
    version = "1.1"
    output_name = "market_sentiment"

    def execute(
        self, inputs: dict[str, Any], warnings: list[str]
    ) -> tuple[dict[str, Any], list[str]]:
        source = "socrata"
        try:
            raw = fetch_cot_socrata()
        except Exception as exc:  # noqa: BLE001 — fall back, say so
            warnings.append(f"CFTC Socrata API failed ({type(exc).__name__}); "
                            f"using CFTC annual history files instead.")
            this_year = date.today().year
            raw = fetch_cot_annual([this_year - 3, this_year - 2,
                                    this_year - 1, this_year])
            source = "annual_files"
        df = clean_history(raw)
        sc = score_positioning(df)
        df, latest, z, signal, change_4w = (sc["df"], sc["latest"], sc["z"],
                                            sc["signal"], sc["change_4w"])

        report_date = latest["date"].date()
        staleness = (date.today() - report_date).days
        if staleness > 12:
            warnings.append(
                f"Latest COT report is {staleness} days old — CFTC publishes "
                f"Friday for the prior Tuesday; check for a release gap."
            )

        if signal > 0.2:
            label = "bullish"
        elif signal < -0.2:
            label = "bearish"
        else:
            label = "neutral"

        history_written = _write_history(df)
        if history_written is None:
            warnings.append(
                "Could not write the positioning history to "
                f"{HISTORY_CSV.name}; the latest reading is still published, "
                "but any view of the trend will show no series rather than a "
                "guessed one."
            )

        data = {
            "sentiment_signal": round(signal, 3),
            "sentiment_label": label,
            "as_of": report_date.isoformat(),
            "staleness_days": staleness,
            "net_noncommercial_contracts": int(latest["net_noncomm"]),
            "net_pct_open_interest": round(float(latest["net_pct_oi"]), 4),
            "positioning_zscore_3y": round(z, 2),
            "net_change_4w_contracts": int(change_4w),
            "open_interest": int(latest["open_interest_all"]),
            "weeks_of_history": len(df),
            "source": source,
            "source_url": COT_URL if source == "socrata" else ANNUAL_URL,
            # Where the full weekly series was written, so a consumer does not
            # have to re-fetch CFTC to draw a trend.
            "history_csv": str(HISTORY_CSV.relative_to(_REPO_ROOT))
                           if history_written else None,
            "history_rows": history_written,
            "history_from": (df["date"].iloc[0].date().isoformat()
                             if len(df) else None),
        }
        evidence = [
            f"CFTC Commitments of Traders (legacy futures-only), NYMEX WTI "
            f"code {NYMEX_WTI_CODE}, report dated {report_date} "
            f"({len(df)} weekly reports) — "
            f"{COT_URL if source == 'socrata' else ANNUAL_URL}"
        ]
        return data, evidence

    def verify_output(self, data: dict[str, Any]) -> None:
        super().verify_output(data)
        if not -1.0 <= data["sentiment_signal"] <= 1.0:
            raise ValueError(f"signal out of bounds: {data['sentiment_signal']}")


def main() -> None:
    result = MarketSentimentEngine().run()
    if not result.ok:
        raise SystemExit(f"Engine failed: {result.error}")

    d = result.data
    print("Market Sentiment — Institutional Positioning (CFTC COT)")
    print("=" * 60)
    print(f"  Sentiment:   {d['sentiment_signal']:+.2f}  "
          f"({d['sentiment_label'].upper()})")
    print(f"  As of {d['as_of']} ({d['staleness_days']}d old)")
    print(f"  Net non-commercial: {d['net_noncommercial_contracts']:+,} contracts "
          f"({d['net_pct_open_interest']:+.1%} of OI)")
    print(f"  3y positioning z:   {d['positioning_zscore_3y']:+.2f}")
    print(f"  4w change:          {d['net_change_4w_contracts']:+,} contracts")
    for w in result.warnings:
        print(f"  ⚠ {w}")
    print(f"\n  Published → data/market_sentiment.json")


if __name__ == "__main__":
    main()
