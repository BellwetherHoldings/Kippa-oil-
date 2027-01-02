"""Geopolitical: events, chokepoints, and what could not be measured."""
from __future__ import annotations

from .base import Metric, View, ViewDetail


class Geopolitical(View):
    title = "Geopolitical"
    subtitle = "Conflict, sanctions, chokepoints"
    doc = "019"
    artifact = "geopolitical_risk"
    order = 20
    help_text = ("Supply risk from conflict and shipping chokepoints, 0 to 100. "
                 "Events the rubric cannot read contribute zero, so always read "
                 "the measurement note before trusting a calm number.")

    def detail(self) -> ViewDetail:
        g = self.load_artifact()
        if not g:
            return ViewDetail(as_of=None, health="failed",
                              message="geopolitical_risk.json has not been published.")

        m, notes, markers = [], [], []
        # Measurement behind evidence: the FIRST note, because during an
        # escalation it changes how every number on this view should be read.
        from src.intelligence.geopolitical.engine import gap_note
        _gap = gap_note(g)
        if _gap:
            notes.append(_gap)

        for c in g.get("contributions") or []:
            score = c.get("event_score")
            m.append(Metric(
                label=c.get("id", "?"),
                value=score,
                as_of=c.get("rubric_as_of") or c.get("last_update"),
                context=(f"{c.get('category', '?')}, {c.get('status', '?')}"
                         + (f", chokepoint {c['chokepoint']}" if c.get("chokepoint") else "")
                         + f". Hand-set severity {c.get('severity', '?')}/10."),
                tone="bad" if isinstance(score, (int, float)) and score >= 0.2 else "neutral",
            ))
            if c.get("rubric_as_of"):
                markers.append({"date": str(c["rubric_as_of"])[:10],
                                "label": c.get("id", "event")})

        share = g.get("seaborne_trade_share_at_risk")
        if share is not None:
            m.append(Metric(
                label="Seaborne oil trade at risk", value=share, as_of=g.get("as_of"),
                context="Share of world seaborne oil crossing the chokepoints that "
                        "are MEASURED as disrupted.",
                tone="bad" if share else "neutral",
                extreme=", ".join(g.get("chokepoints_disrupted") or []) or "none measured",
            ))

        if g.get("measurement_complete") is False:
            unshare = g.get("unmeasured_seaborne_trade_share")
            note = (f"MEASUREMENT INCOMPLETE. {g.get('unmeasured_event_count')} "
                    f"active or monitored event(s) could not be scored and count "
                    f"as zero.")
            if unshare:
                note += (f" Chokepoints carrying {unshare:.0%} of seaborne oil trade "
                         f"are NOT being measured. That is unmeasured exposure, not "
                         f"measured safety.")
            notes.append(note)
        else:
            notes.append("Every crude chokepoint on this score is measured. Nothing "
                         "is silently counting as zero.")

        # Evidence aging toward unscoreable. The original failure here was not
        # that evidence went stale — it will always go stale — but that nobody
        # was told until a closed strait was already scoring zero. A queue file
        # nobody opens repeats that, so the warning belongs on the screen.
        try:
            from src.intelligence.geopolitical.news_watch import staleness_report
            st = staleness_report()
            aging = [r for r in st["events"]
                     if r["state"] == "decaying"
                     and (r["days_until_horizon"] or 999) <= 30]
            undated = [r["event"] for r in st["events"]
                       if r["state"] == "undated"]
            if aging:
                notes.append(
                    "EVIDENCE AGING OUT — "
                    + "; ".join(f"{r['event']} in {r['days_until_horizon']}d"
                                for r in aging)
                    + ". Past the horizon an event stops being scored at all, "
                      "which is how a closed strait once read as calm. "
                      "Refreshing means adding a dated, quoted source by hand."
                )
            if undated:
                notes.append(
                    f"{len(undated)} event(s) carry no dated source at all, so "
                    f"they can neither age nor be trusted: "
                    + ", ".join(undated[:6]) + "."
                )
        except Exception:                                  # noqa: BLE001
            notes.append("Staleness watch unavailable this run.")

        excluded = g.get("excluded_by_design") or []
        if excluded:
            notes.append(
                f"Out of scope BY DESIGN, not a gap ({len(excluded)}): "
                + "; ".join(f"{e.get('id')} — {e.get('reason', '')[:90]}"
                            for e in excluded[:6])
            )

        return ViewDetail(
            as_of=g.get("as_of"),
            headline=g.get("risk_score"), headline_label="geopolitical risk, 0-100",
            level=g.get("risk_level_qualified") or g.get("risk_level") or "",
            summary=(f"{len(g.get('contributions') or [])} event(s) scored; "
                     f"price bias reads '{g.get('direction_for_prices', '?')}'."),
            metrics=m, notes=notes, markers=markers,
        )
