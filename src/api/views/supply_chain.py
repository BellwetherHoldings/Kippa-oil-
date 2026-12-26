"""Supply chain: refining, reserves, imports, production."""
from __future__ import annotations

from .base import Metric, View, ViewDetail

_PLAIN = {
    "refinery_utilization": "How hard US refineries are running. Near 100% means "
                            "no slack: an outage cannot be absorbed.",
    "spr_level": "The Strategic Petroleum Reserve — the national emergency "
                 "cushion. A low level removes the shock absorber.",
    "crude_imports": "Crude arriving into the US by sea and pipeline.",
    "crude_production": "US crude pumped at home.",
}


class SupplyChain(View):
    title = "Supply chain"
    subtitle = "Refining, reserves, imports, production"
    doc = "020"
    artifact = "supply_chain_stress"
    order = 30
    help_text = ("Physical stress in the oil system, 0 to 100. Built from four "
                 "measures, each shown with where it sits against its own last "
                 "three years.")

    def detail(self) -> ViewDetail:
        s = self.load_artifact()
        if not s:
            return ViewDetail(as_of=None, health="failed",
                              message="supply_chain_stress.json has not been published.")
        m, notes = [], []
        for c in s.get("components") or []:
            pct = c.get("percentile_3y")
            extreme = ""
            tone = "neutral"
            if isinstance(pct, (int, float)):
                extreme = f"{pct:.0%} of its 3-year range"
                if pct >= 0.95:
                    extreme = f"{pct:.0%} of 3 years — at the TOP of its range"
                    tone = "warn"
                elif pct <= 0.05:
                    extreme = f"{pct:.0%} of 3 years — at the BOTTOM of its range"
                    tone = "warn"
            ch = c.get("change_4w")
            ctx = _PLAIN.get(c.get("metric"), "")
            if isinstance(ch, (int, float)):
                ctx += f" Four-week change {ch:+,.1f}."
            if isinstance(c.get("weight"), (int, float)):
                ctx += f" Weight {c['weight']:.0%} of this score."
            m.append(Metric(label=c.get("label") or c.get("metric", "?"),
                            value=c.get("latest_value"), as_of=c.get("as_of"),
                            context=ctx.strip(), tone=tone, extreme=extreme))

        tops = [c for c in (s.get("components") or [])
                if isinstance(c.get("percentile_3y"), (int, float))
                and (c["percentile_3y"] >= 0.95 or c["percentile_3y"] <= 0.05)]
        if tops:
            notes.append(
                "At the edge of its 3-year range: "
                + "; ".join(f"{c.get('label')} ({c['percentile_3y']:.0%})" for c in tops)
                + ". A measure pinned at an extreme has no room left to move in "
                  "that direction, which is itself the risk."
            )
        if s.get("staleness_days") is not None:
            notes.append(f"Oldest input is {s['staleness_days']} day(s) old.")
        return ViewDetail(
            as_of=s.get("as_of"), headline=s.get("stress_score"),
            headline_label="supply stress, 0-100",
            level=s.get("stress_level") or "",
            summary=f"{s.get('metrics_scored', '?')} measures scored; price bias "
                    f"reads '{s.get('direction_for_prices', '?')}'.",
            metrics=m, notes=notes,
        )
