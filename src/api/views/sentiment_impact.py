"""Sentiment detail: doc 021's seven scores — long and short separated."""
from __future__ import annotations

from .base import Metric, View, ViewDetail

ORDER = ("overall_market_sentiment", "bullish_sentiment", "bearish_sentiment",
         "institutional_confidence", "news_momentum", "market_uncertainty",
         "narrative_strength")
DIRECTIONAL = {"overall_market_sentiment", "bullish_sentiment",
               "institutional_confidence", "news_momentum"}


class SentimentImpactView(View):
    title = "Sentiment detail"
    subtitle = "seven scores: the long side and the short side, separately"
    doc = "docs/021_Market_Sentiment_Intelligence.md"
    artifact = "sentiment_impact"
    order = 65
    stale_after_days = 14
    help_text = (
        "The sentiment panel is one signed number, which forces bullish and "
        "bearish onto a single axis — a market crowded on BOTH sides looks "
        "the same as a quiet one. Doc 021 asks for them separately and these "
        "are the seven scores it specifies. Market uncertainty and narrative "
        "strength are magnitudes with no direction, so they are deliberately "
        "left out of the overall figure. 'n/a' means not measured: news "
        "momentum needs a time series and the news engine only started "
        "publishing on 2026-12-27. Nothing here feeds the trading signal."
    )

    def detail(self) -> ViewDetail:
        a = self.load_artifact()
        if a is None:
            return ViewDetail(as_of=None, headline="not published",
                              summary="Run the sentiment impact engine.")
        ms = []
        for k in ORDER:
            v = a["scores"][k]
            s = v["score"]
            if s is None:
                tone = "neutral"
            elif k == "bearish_sentiment":
                tone = "bad" if s >= 65 else "warn" if s >= 40 else "good"
            elif k in DIRECTIONAL:
                tone = "good" if s >= 60 else "warn" if s >= 35 else "bad"
            else:
                tone = "warn" if s >= 60 else "neutral"
            ms.append(Metric(label=k.replace("_", " "),
                             value="n/a" if s is None else f"{s:.0f}",
                             units="of 100", tone=tone,
                             context=v["basis"][:150]))
        ov = a["scores"]["overall_market_sentiment"]["score"]
        notes = [a["relationship_to_sentiment_signal"]]
        if a.get("news_history_days", 0) < 5:
            notes.append(
                f"News momentum is null, not zero: it is a change over time "
                f"and {a['news_history_days']} day(s) of news sentiment have "
                f"been recorded. artifact-history is accumulating it daily.")
        return ViewDetail(
            as_of=a.get("as_of"),
            headline="n/a" if ov is None else f"{ov:.0f}",
            headline_label="overall market sentiment, 0-100",
            level=("net bullish" if ov and ov > 55 else
                   "net bearish" if ov and ov < 45 else "balanced"),
            summary="Doc 021 Sentiment Scoring. Long and short are measured "
                    "independently so a crowded market cannot read as a "
                    "quiet one.",
            metrics=ms, notes=notes)
