"""Impact: every event scored on the seven dimensions doc 019 specifies.

The geopolitical score answers one question — barrels of crude at risk — and
answers it well. Five of nine events are not crude supply losses, so that
question could not see them and they counted as ZERO. "Not measured" was
rendering as "not happening", which is the warning the terminal has been
carrying at the top of the screen.

This view shows what those events score once the other six dimensions exist.
It is ADDITIVE: the geopolitical risk score, the rubric and the composite are
untouched.
"""
from __future__ import annotations

from .base import DATA_DIR, Metric, View, ViewDetail

DIM_SHORT = {
    "supply_risk": "supply",
    "demand_impact": "demand",
    "transportation_risk": "transport",
    "infrastructure_risk": "infrastructure",
    "political_uncertainty": "political",
    "volatility_potential": "volatility",
}


def _tone(score: float | None) -> str:
    if score is None:
        return "neutral"
    return "bad" if score >= 50 else "warn" if score >= 25 else "good"


class ImpactView(View):
    title = "Impact"
    subtitle = "every event, scored on seven dimensions instead of one"
    doc = "docs/019_Geopolitical_Intelligence.md"
    artifact = "geopolitical_impact"
    order = 25
    stale_after_days = 45
    help_text = (
        "The main geopolitical score asks one question: how many barrels of "
        "crude are at risk. That is the right question for a blocked strait "
        "and the wrong one for a sanctions waiver lapsing or a gas terminal "
        "being hit — those scored ZERO, which read as 'nothing happening'. "
        "Doc 019 specifies seven dimensions and this scores all of them. A "
        "dash means NOT MEASURED, which is different from a zero: demand "
        "impact shows a dash for every event because nothing in the registry "
        "records demand, and inventing it would be worse than admitting it. "
        "Nothing here feeds the trading signal yet."
    )

    def detail(self) -> ViewDetail:
        art = self.load_artifact()
        if art is None:
            return ViewDetail(
                as_of=None, headline="not published",
                summary="Run the impact scoring engine to populate this.")

        evs = art.get("events") or []
        scored = [e for e in evs if e.get("overall_severity") is not None]
        rubric_blind = [e for e in scored if not e.get("scored_by_rubric")]

        metrics = []
        for e in evs:
            ov = e.get("overall_severity")
            dims = e.get("dimensions") or {}
            top = sorted(
                ((DIM_SHORT.get(k, k), (v or {}).get("score"))
                 for k, v in dims.items() if (v or {}).get("score")),
                key=lambda kv: -(kv[1] or 0))[:3]
            ctx = ", ".join(f"{n} {s:.0f}" for n, s in top) or "nothing scored"
            if not e.get("scored_by_rubric"):
                ctx += " — invisible to the barrels rubric"
            metrics.append(Metric(
                label=e["id"].replace("-2026", "").replace("-", " "),
                value="—" if ov is None else f"{ov:.0f}",
                units="of 100",
                context=ctx,
                tone=_tone(ov),
            ))

        notes = [
            f"{len(scored)} of {art['events_total']} events now carry a score. "
            f"{len(rubric_blind)} of them score ONLY because these dimensions "
            f"exist — the barrels rubric cannot see them, and they counted as "
            f"zero in the geopolitical number.",
            "A dash is NOT a zero. demand_impact is a dash for every event "
            "because the registry records nothing demand-side; doc 019 lists "
            "the dimension and the data does not support it. The overall "
            "score renormalizes over what IS measured, so the gap neither "
            "inflates nor deflates it.",
            art.get("relationship_to_risk_score", ""),
        ]

        return ViewDetail(
            as_of=art.get("as_of"),
            headline=f"{len(scored)}/{art['events_total']}",
            headline_label="events scored",
            level=f"{len(rubric_blind)} the rubric could not see",
            summary=(
                f"Seven dimensions per doc 019: supply, demand, transport, "
                f"infrastructure, political uncertainty, volatility, and an "
                f"overall roll-up. Highest: "
                f"{scored[0]['id'] if scored else 'none'}."),
            metrics=metrics,
            notes=[n for n in notes if n],
        )
