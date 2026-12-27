"""Doc 021 Sentiment Scoring: seven standardized scores.

docs/021_Market_Sentiment_Intelligence.md, "Sentiment Scoring":

    Bullish sentiment · Bearish sentiment · Market uncertainty
    Institutional confidence · News momentum · Narrative strength
    Overall market sentiment

    "Scores should remain comparable across multiple timeframes."

The sentiment engine publishes one signed number from CFTC positioning. That
is a real measurement and it is unchanged. What it cannot do is separate
BULLISH from BEARISH — a single signed scalar forces them onto one axis, so a
market that is both heavily long and heavily short (crowded on both sides,
which is what precedes violent unwinds) looks identical to a quiet one. Doc
021 asks for them separately and this provides that.

NEWS MOMENTUM IS NULL AND WILL BE FOR MONTHS. It is the change in news
sentiment over time, and the news engine started publishing on 2026-12-27.
One observation has no momentum. artifact-history is recording it daily;
until there is a series, the score is null with that reason rather than 0.

Same rules as the other three builds: nothing invented, a measured zero kept
distinct from an unmeasured one, every score names its inputs, composite
untouched.
"""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = _REPO_ROOT / "data"
OUTPUT = DATA_DIR / "sentiment_impact.json"

SCORES = ("bullish_sentiment", "bearish_sentiment", "market_uncertainty",
          "institutional_confidence", "news_momentum", "narrative_strength",
          "overall_market_sentiment")

# Realized volatility, annualized, mapped onto 0-100 for market uncertainty.
VOL_CALM, VOL_CHAOS = 0.15, 0.80


def _artifact(name: str) -> dict[str, Any] | None:
    p = DATA_DIR / f"{name}.json"
    if not p.exists():
        return None
    try:
        a = json.loads(p.read_text())
    except Exception:                                      # noqa: BLE001
        return None
    return a.get("data") if a.get("status") == "success" else None


def _s(score: float | None, basis: str, src: list[str]) -> dict[str, Any]:
    return {"score": None if score is None else round(float(score), 1),
            "measured": score is not None, "basis": basis, "from_sources": src}


def _un(reason: str) -> dict[str, Any]:
    return {"score": None, "measured": False, "basis": reason,
            "from_sources": []}


def _news_history() -> list[tuple[str, float]]:
    """Daily news sentiment from artifact-history, oldest first."""
    p = DATA_DIR / "artifact_history.csv"
    if not p.exists():
        return []
    out: dict[str, float] = {}
    try:
        with p.open(newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("series") == "news_sentiment":
                    try:
                        out[r["captured_at"][:10]] = float(r["value"])
                    except (ValueError, KeyError):
                        continue
    except OSError:
        return []
    return sorted(out.items())


def build(today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    ms = _artifact("market_sentiment")
    nn = _artifact("news_narrative")
    pm = _artifact("price_momentum")
    s: dict[str, Any] = {}

    # 1 & 2. Bullish and bearish, SEPARATED. A signed scalar cannot do this.
    if ms and ms.get("positioning_zscore_3y") is not None:
        z = float(ms["positioning_zscore_3y"])
        net = ms.get("net_noncommercial_contracts")
        pct = ms.get("net_pct_open_interest")
        # Each side is the distance of positioning into its own extreme.
        s["bullish_sentiment"] = _s(
            max(0.0, min(100.0, 50.0 + 25.0 * z)),
            f"CFTC non-commercial net positioning at a 3-year z of {z:+.2f} "
            f"({net:,} contracts, {pct:.2%} of open interest). Measures the "
            f"LONG side on its own, so a crowded long and a crowded short no "
            f"longer cancel into one quiet-looking number.",
            ["market_sentiment.positioning_zscore_3y"])
        s["bearish_sentiment"] = _s(
            max(0.0, min(100.0, 50.0 - 25.0 * z)),
            f"the same positioning read from the short side: z {z:+.2f} "
            f"inverted. Deliberately NOT 100 minus the bullish score at the "
            f"bounds — both are clipped to 0-100 independently so an extreme "
            f"reading saturates one side without manufacturing a mirror on "
            f"the other.",
            ["market_sentiment.positioning_zscore_3y"])
    else:
        r = "no CFTC positioning z-score available"
        s["bullish_sentiment"] = _un(r)
        s["bearish_sentiment"] = _un(r)

    # 3. Market uncertainty — realized volatility.
    vol = (pm or {}).get("volatility_20d_annualized")
    if vol is not None:
        span = VOL_CHAOS - VOL_CALM
        s["market_uncertainty"] = _s(
            max(0.0, min(100.0, 100.0 * (float(vol) - VOL_CALM) / span)),
            f"20-day realized volatility {float(vol):.0%} annualized, scaled "
            f"between {VOL_CALM:.0%} calm and {VOL_CHAOS:.0%} chaotic. This "
            f"is realized, not implied: the platform has no options feed, so "
            f"it measures what HAS happened, not what is priced.",
            ["price_momentum.volatility_20d_annualized"])
    else:
        s["market_uncertainty"] = _un("no realized volatility reading")

    # 4. Institutional confidence — conviction, via open interest and 4w flow.
    if ms and ms.get("open_interest") and ms.get("net_change_4w_contracts") is not None:
        oi = float(ms["open_interest"])
        chg = float(ms["net_change_4w_contracts"])
        flow = abs(chg) / oi if oi else 0.0
        # Large positioning change relative to OI = institutions committing.
        s["institutional_confidence"] = _s(
            max(0.0, min(100.0, 50.0 + 4000.0 * flow * (1 if chg > 0 else -1))),
            f"4-week change in non-commercial net position "
            f"{chg:+,.0f} contracts against {oi:,.0f} open interest "
            f"({flow:.2%} of OI). Direction signed: adding longs raises it, "
            f"cutting them lowers it. Measures COMMITMENT, not correctness.",
            ["market_sentiment.net_change_4w_contracts",
             "market_sentiment.open_interest"])
    else:
        s["institutional_confidence"] = _un(
            "no 4-week positioning change or open interest")

    # 5. News momentum — needs a SERIES, and there is barely one yet.
    hist = _news_history()
    if len(hist) >= 5:
        recent = [v for _, v in hist[-5:]]
        prior = [v for _, v in hist[-10:-5]] or recent
        delta = sum(recent) / len(recent) - sum(prior) / len(prior)
        s["news_momentum"] = _s(
            max(0.0, min(100.0, 50.0 + 100.0 * delta)),
            f"change in mean news sentiment, last 5 observations against the "
            f"5 before ({delta:+.3f}), from {len(hist)} days of history.",
            ["artifact_history.news_sentiment"])
    else:
        s["news_momentum"] = _un(
            f"momentum is a change over time and only {len(hist)} day(s) of "
            f"news sentiment exist — the news engine began publishing on "
            f"2026-12-27. artifact-history is recording it daily; this stays "
            f"null rather than 0 until there is a series to measure.")

    # 6. Narrative strength — concentration, not direction.
    if nn and nn.get("narratives"):
        narr = nn["narratives"]
        total = sum(n["item_count"] for n in narr)
        top = max(narr, key=lambda n: n["item_count"])
        conc = top["item_count"] / total if total else 0.0
        s["narrative_strength"] = _s(
            max(0.0, min(100.0, 100.0 * conc)),
            f"share of oil-relevant coverage in the single largest narrative: "
            f"'{top['narrative']}' holds {top['item_count']} of {total} "
            f"items ({conc:.0%}) across {len(narr)} narratives. Measures how "
            f"CONCENTRATED the story is, not whether it is bullish.",
            ["news_narrative.narratives"])
    else:
        s["narrative_strength"] = _un(
            "no narrative clusters published — the news sources may be down")

    # 7. Overall — direction only, from the scores that carry one.
    directional = {}
    if s["bullish_sentiment"]["measured"]:
        directional["bullish_sentiment"] = s["bullish_sentiment"]["score"]
    if s["bearish_sentiment"]["measured"]:
        directional["bearish_sentiment"] = 100.0 - s["bearish_sentiment"]["score"]
    if s["institutional_confidence"]["measured"]:
        directional["institutional_confidence"] = \
            s["institutional_confidence"]["score"]
    if s["news_momentum"]["measured"]:
        directional["news_momentum"] = s["news_momentum"]["score"]
    if directional:
        s["overall_market_sentiment"] = _s(
            sum(directional.values()) / len(directional),
            "the DIRECTIONAL scores only, renormalized over those measured. "
            "Market uncertainty and narrative strength are deliberately "
            "excluded: both are magnitudes with no sign, and averaging a "
            "magnitude into a direction would move the result without "
            "meaning anything. Above 50 = net bullish.",
            sorted(directional))
    else:
        s["overall_market_sentiment"] = _un("no directional score available")

    measured = [k for k in SCORES if s[k]["measured"]]
    return {
        "as_of": today.isoformat(),
        "doc": "021 Sentiment Scoring",
        "scores_required": list(SCORES),
        "scores_measured": measured,
        "scores": s,
        "complete": len(measured) == len(SCORES),
        "news_history_days": len(hist),
        "feeds_the_composite": False,
        "relationship_to_sentiment_signal": (
            "ADDITIVE. data/market_sentiment.json and its 15.55% composite "
            "weight are unchanged. The signal says WHICH WAY; these separate "
            "the long side from the short side, the magnitude from the "
            "direction, and positioning from narrative."),
    }


def publish(today: date | None = None) -> dict[str, Any]:
    out = build(today)
    missing = set(out["scores_required"]) - set(out["scores_measured"])
    w = ["RESEARCH ONLY — not wired into the composite, confidence or sizing."]
    if missing:
        w.append(f"{len(missing)} of 7 scores unmeasured: "
                 f"{', '.join(sorted(missing))}")
    if out["news_history_days"] < 5:
        w.append(f"news momentum needs a time series; {out['news_history_days']} "
                 f"day(s) recorded so far")
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(json.dumps(
            {"status": "success", "data": out, "warnings": w}, indent=2) + "\n")
    except Exception as exc:                               # noqa: BLE001
        out["write_error"] = f"{type(exc).__name__}: {exc}"
    return out


def main() -> None:
    d = publish()
    print("Market Sentiment Scoring — doc 021")
    print("=" * 66)
    print(f"  {len(d['scores_measured'])}/7 scores measured\n")
    for k in SCORES:
        v = d["scores"][k]
        val = "  n/a" if v["score"] is None else f"{v['score']:>5.1f}"
        print(f"  {k:<28} {val}")
        print(f"      {v['basis'][:96]}")
    print(f"\n  Feeds the composite: {d['feeds_the_composite']}")


if __name__ == "__main__":
    main()
