"""Macro: the dollar, inflation expectations, industrial activity."""
from __future__ import annotations

from .base import Metric, View, ViewDetail

_PLAIN = {
    "dollar_index": "Oil is priced in dollars. A stronger dollar makes oil dearer "
                    "everywhere else, which usually weighs on demand.",
    "inflation_expectations": "What bond markets expect inflation to average. "
                              "Falling expectations often travel with weaker "
                              "commodity demand.",
    "industrial_production": "How much the US is actually making. Factories burn "
                             "fuel, so this is a demand read.",
}


class Macro(View):
    title = "Macro"
    subtitle = "Dollar, inflation expectations, industry"
    doc = "—"
    artifact = "macro_conditions"
    order = 50
    help_text = ("The economic backdrop, -1 to +1. Negative is a headwind for "
                 "oil demand. Each indicator shows its own measurement date, "
                 "because they are published on very different schedules.")

    def detail(self) -> ViewDetail:
        mc = self.load_artifact()
        if not mc:
            return ViewDetail(as_of=None, health="failed",
                              message="macro_conditions.json has not been published.")
        m, notes = [], []
        for c in mc.get("components") or []:
            sig = c.get("signal")
            ctx = _PLAIN.get(c.get("indicator"), "")
            if c.get("detail"):
                ctx = f"{ctx} {c['detail']}".strip()
            if isinstance(c.get("weight"), (int, float)):
                ctx += f" Weight {c['weight']:.0%}."
            m.append(Metric(
                label=c.get("label") or c.get("indicator", "?"), value=sig,
                as_of=c.get("as_of"), context=ctx.strip(),
                tone="bad" if isinstance(sig, (int, float)) and sig <= -0.5 else "neutral",
                extreme=(f"raw {c['raw']}" if c.get("raw") is not None else ""),
            ))
        dates = [c.get("as_of") for c in (mc.get("components") or []) if c.get("as_of")]
        if dates and min(dates) != max(dates):
            notes.append(
                f"These indicators are NOT measured on the same day: the oldest is "
                f"{min(dates)} and the newest {max(dates)}. Industrial production is "
                f"published monthly and lags; the dollar moves daily. Comparing them "
                f"as if simultaneous would overstate how current this picture is."
            )
        if mc.get("staleness_days") is not None:
            notes.append(f"Oldest input is {mc['staleness_days']} day(s) old.")
        return ViewDetail(
            as_of=mc.get("as_of"), headline=mc.get("macro_signal"),
            headline_label="macro signal, -1 to +1",
            level=mc.get("macro_label") or "",
            summary=f"{mc.get('indicators_scored', '?')} indicators scored.",
            metrics=m, notes=notes,
        )
