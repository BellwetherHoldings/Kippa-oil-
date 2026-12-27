"""Supply detail: doc 020's seven scores — where the strain is, not just how much."""
from __future__ import annotations

from .base import Metric, View, ViewDetail

ORDER = ("operational_severity", "market_impact", "supply_availability",
         "transportation_efficiency", "infrastructure_resilience",
         "inventory_pressure", "delivery_delays")
# High is BAD for these; high is GOOD for the rest.
HIGH_IS_STRAIN = {"operational_severity", "inventory_pressure",
                  "delivery_delays", "market_impact"}


class SupplyImpactView(View):
    title = "Supply detail"
    subtitle = "seven scores: where the physical strain actually is"
    doc = "docs/020_Supply_Chain_Intelligence.md"
    artifact = "supply_chain_impact"
    order = 35
    stale_after_days = 21
    help_text = (
        "The supply chain panel gives one stress number. It cannot say which "
        "part of the system is strained — refineries running flat out and an "
        "empty strategic reserve are very different problems. These are the "
        "seven scores doc 020 asks for. Operational severity is the WORST "
        "single strain, not the average, because a system fails at its "
        "weakest point. 'n/a' means not measured, which is not zero. Nothing "
        "here feeds the trading signal."
    )

    def detail(self) -> ViewDetail:
        a = self.load_artifact()
        if a is None:
            return ViewDetail(as_of=None, headline="not published",
                              summary="Run the supply chain impact engine.")
        ms = []
        for k in ORDER:
            v = a["scores"][k]
            s = v["score"]
            if s is None:
                tone = "neutral"
            elif k in HIGH_IS_STRAIN:
                tone = "bad" if s >= 65 else "warn" if s >= 40 else "good"
            else:
                tone = "good" if s >= 60 else "warn" if s >= 35 else "bad"
            ms.append(Metric(label=k.replace("_", " "),
                             value="n/a" if s is None else f"{s:.0f}",
                             units="of 100", tone=tone,
                             context=v["basis"][:150]))
        return ViewDetail(
            as_of=a.get("as_of"),
            headline=("n/a" if a["scores"]["operational_severity"]["score"] is None
                      else f"{a['scores']['operational_severity']['score']:.0f}"),
            headline_label="operational severity, worst single strain",
            level=f"{len(a['scores_measured'])}/7 scored",
            summary="Doc 020 Impact Scoring. Severity is the worst strain, "
                    "not the mean — an average lets four healthy readings "
                    "hide one critical one.",
            metrics=ms,
            notes=[a["relationship_to_stress_score"]])
