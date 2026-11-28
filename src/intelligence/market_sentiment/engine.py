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
        resp = requests.get(ANNUAL_URL.format(year=y), timeout=timeout,
                            headers={"User-Agent": "Mozilla/5.0"})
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
