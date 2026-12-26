"""Refineries: throughput and the feedstock reaching them.

A deliberately narrow view. Refining is where crude becomes product, and
when utilization is pinned at the top of its range the system has no slack
to absorb an outage. That fact is buried as one row inside supply chain, so
it gets a place of its own here.
"""
from __future__ import annotations

import csv

from .base import DATA_DIR, Metric, View, ViewDetail

_INTEREST = ("refinery_utilization", "crude_production", "crude_imports")


class Refineries(View):
    title = "Refineries"
    subtitle = "Throughput, and what is feeding it"
    doc = "020"
    artifact = "supply_chain_stress"
    order = 40
    help_text = ("How hard refineries are running, and whether enough crude is "
                 "reaching them. Utilization near 100% means an outage cannot "
                 "be absorbed by running the rest harder.")

    def detail(self) -> ViewDetail:
        s = self.load_artifact()
        if not s:
            return ViewDetail(as_of=None, health="failed",
                              message="supply_chain_stress.json has not been published.")
        comps = {c.get("metric"): c for c in (s.get("components") or [])}
        util = comps.get("refinery_utilization")
        if not util:
            return ViewDetail(as_of=None, health="failed",
                              message="No refinery_utilization measure in the "
                                      "published supply-chain artifact.")
        m, notes = [], []
        for key in _INTEREST:
            c = comps.get(key)
            if not c:
                continue
            pct = c.get("percentile_3y")
            tone = "warn" if isinstance(pct, (int, float)) and (
                pct >= 0.95 or pct <= 0.05) else "neutral"
            m.append(Metric(
                label=c.get("label") or key, value=c.get("latest_value"),
                as_of=c.get("as_of"), tone=tone,
                extreme=(f"{pct:.0%} of its 3-year range"
                         if isinstance(pct, (int, float)) else ""),
                context=(f"Four-week change {c['change_4w']:+,.1f}."
                         if isinstance(c.get("change_4w"), (int, float)) else ""),
            ))

        # Inventory is the buffer behind refinery runs; read it from the same
        # file the EIA report-days layer uses rather than republishing it.
        try:
            with open(DATA_DIR / "crude_inventories.csv", newline="") as fh:
                rows = [r for r in csv.DictReader(fh) if r.get("value")]
            if rows:
                last = rows[-1]
                m.append(Metric(
                    label="Crude stocks behind the refineries",
                    value=float(last["value"]), units="kbbl",
                    as_of=last.get("period"),
                    context="Commercial crude inventory — the buffer refineries "
                            "draw on when supply is interrupted.",
                ))
        except (OSError, ValueError, KeyError):
            notes.append("Crude inventory file could not be read; the stock row "
                         "is missing rather than guessed.")

        u = util.get("latest_value")
        pct = util.get("percentile_3y")
        if isinstance(pct, (int, float)) and pct >= 0.95:
            notes.append(
                f"Utilization is at the {pct:.0%} mark of its three-year range "
                f"({u}%). There is effectively no spare refining capacity in this "
                f"reading: an unplanned outage shows up in products quickly "
                f"because nothing else can be pushed harder to cover it."
            )
        return ViewDetail(
            as_of=util.get("as_of"), headline=u, headline_label="refinery utilization, %",
            level=("no spare capacity" if isinstance(pct, (int, float)) and pct >= 0.95
                   else "within range"),
            summary="Refinery runs with the crude supply reaching them.",
            metrics=m, notes=notes,
        )
