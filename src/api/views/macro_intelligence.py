"""Macro: the nine categories and seven scores doc 023 asks for.

The macro engine fed 12.95% of the composite from three series and one scalar,
because its governing document was missing from the repository. Doc 023 asks
for nine indicator categories and seven standardized impact scores. This shows
them.
"""
from __future__ import annotations

from .base import Metric, View, ViewDetail

SCORE_ORDER = ("overall_macroeconomic_impact", "demand_strength",
               "industrial_activity", "consumer_activity",
               "inflation_pressure", "monetary_tightening",
               "recession_probability")

# What a HIGH reading means for crude price. Colour must never be the only
# signal, so the wording carries it too.
OIL_READING = {
    "demand_strength": "higher = more oil demand",
    "industrial_activity": "higher = more industrial energy use",
    "consumer_activity": "higher = more petroleum demand",
    "inflation_pressure": "higher = cost pressure, cuts purchasing power",
    "monetary_tightening": "higher = tighter money, less activity",
    "recession_probability": "higher = demand destruction ahead",
    "overall_macroeconomic_impact": "above 50 = macro supports crude",
}
BEARISH_WHEN_HIGH = {"inflation_pressure", "monetary_tightening",
                     "recession_probability"}


class MacroIntelligenceView(View):
    title = "Macro detail"
    subtitle = "nine indicator categories, seven impact scores"
    doc = "docs/023_Macroeconomic_Intelligence.md"
    artifact = "macro_intelligence"
    order = 55
    stale_after_days = 14
    help_text = (
        "The macro panel on the main screen is one number from three data "
        "series. This is what the governing document actually asks for: nine "
        "categories of economic indicator and seven scores built from 30 "
        "series. Each score is 0-100 against its own three-year history, so "
        "50 is normal and the ends are roughly two and a half standard "
        "deviations. A score reading 'n/a' means no fresh series supported "
        "it — that is not a zero. Nothing here feeds the trading signal yet."
    )

    def detail(self) -> ViewDetail:
        art = self.load_artifact()
        if art is None:
            return ViewDetail(as_of=None, headline="not published",
                              summary="Run the macro intelligence engine.")

        impact, cats = art["impact"], art["categories"]
        metrics = []
        for k in SCORE_ORDER:
            v = impact.get(k) or {}
            s = v.get("score")
            if s is None:
                tone = "neutral"
            elif k in BEARISH_WHEN_HIGH:
                tone = "bad" if s >= 60 else "warn" if s >= 45 else "good"
            else:
                tone = "good" if s >= 60 else "warn" if s >= 40 else "bad"
            n = len(v.get("from_series") or v.get("from_scores") or [])
            metrics.append(Metric(
                label=k.replace("_", " "),
                value="n/a" if s is None else f"{s:.0f}",
                units="of 100",
                context=f"{OIL_READING.get(k, '')} · {n} series"
                        if s is not None else v.get("basis", "")[:70],
                tone=tone))

        for c in art["categories_required"]:
            v = cats[c]
            metrics.append(Metric(
                label=f"  {c.replace('_', ' ')}",
                value=f"{v['series_usable']}/{v['series_declared']}",
                units="series",
                context=("fresh" if v["measured"] else "NO FRESH SERIES")
                        + (f" · {len(v['excluded_stale'])} excluded as stale"
                           if v["excluded_stale"] else ""),
                tone="good" if v["measured"] else "bad"))

        r = art["regions"]
        notes = [
            f"{len(art['categories_measured'])} of 9 categories and "
            f"{len(art['impact_scores_measured'])} of 7 impact scores are "
            f"measured, from {art['series_usable']} of "
            f"{art['series_declared']} series.",
            r["honest_summary"],
            art["relationship_to_macro_conditions"],
        ]
        if art["series_excluded_stale"]:
            notes.insert(1, (
                f"{len(art['series_excluded_stale'])} series excluded as "
                f"stale and counted as ABSENT, not as zero: "
                + ", ".join(f"{s['id']} ({s['age_days']}d)"
                            for s in art["series_excluded_stale"][:6]) + "."))

        ov = (impact.get("overall_macroeconomic_impact") or {}).get("score")
        return ViewDetail(
            as_of=art.get("as_of"),
            headline="n/a" if ov is None else f"{ov:.0f}",
            headline_label="overall macro impact, 0-100",
            level=("supports crude" if ov and ov > 55 else
                   "weighs on crude" if ov and ov < 45 else "neutral"),
            summary=(f"{len(art['categories_measured'])}/9 categories, "
                     f"{len(art['impact_scores_measured'])}/7 scores. "
                     f"50 is normal against three years of each series."),
            metrics=metrics, notes=notes)
