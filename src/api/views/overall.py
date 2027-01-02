"""The whole picture: what the platform currently believes, in one place."""
from __future__ import annotations

from .base import Metric, View, ViewDetail


def _f(d, *path):
    cur = d
    for k in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


class Overall(View):
    title = "Overall picture"
    subtitle = "Every engine's headline, side by side"
    doc = "001"
    artifact = "system_run"
    order = 10
    help_text = ("One row per engine. Each is the number that engine published "
                 "and the date it was measured. Nothing here is recomputed.")

    def detail(self) -> ViewDetail:
        run = self.load_artifact("system_run") or {}
        comp = self.load_artifact("composite_signal")
        strat = self.load_artifact("strategy_recommendation")
        risk = self.load_artifact("risk_assessment")
        conf = self.load_artifact("signal_confidence")
        geo = self.load_artifact("geopolitical_risk")
        sup = self.load_artifact("supply_chain_stress")
        sen = self.load_artifact("market_sentiment")
        mac = self.load_artifact("macro_conditions")
        fc = self.load_artifact("price_forecast")
        bt = self.load_artifact("backtest_report")

        m: list[Metric] = []

        # WHICH ENGINES ACTUALLY DRIVE THE SIGNAL. Weights v5 retired
        # supply_chain_stress, market_sentiment, macro_conditions and
        # inventory_surprise as composite components, replacing them with the
        # doc roll-ups. Those engines still run and still publish, so they
        # still belong on this screen — but shown beside the composite with
        # no marking, a reader would reasonably assume they feed it. They do
        # not. Read from the weights file so this cannot drift from the truth.
        try:
            import json as _json
            from pathlib import Path as _P
            _w = _json.loads((_P(__file__).resolve().parents[3] / "config"
                              / "weights.json").read_text())
            in_composite = set(_w["weights"])
            weights_version = _w.get("version")
        except Exception:                                  # noqa: BLE001
            in_composite, weights_version = set(), None

        # engine headline label -> the component name it would carry
        COMPONENT_OF = {
            "Geopolitical risk": "geopolitical_risk",
            "Supply chain stress": "supply_chain_stress",
            "Market sentiment": "market_sentiment",
            "Macro conditions": "macro_conditions",
        }

        def add(label, value, as_of, context, tone="neutral", units="", extreme=""):
            comp = COMPONENT_OF.get(label)
            if comp is not None and value is not None:
                if comp in in_composite:
                    context = f"{context} Feeds the signal."
                else:
                    context = (f"{context} NOT a signal input under weights "
                               f"v{weights_version} — a platform reading only; "
                               f"its data reaches the composite through the "
                               f"doc roll-up that replaced it.")
            # A missing artifact yields None and renders as "no data" — never a
            # placeholder that reads like a measurement.
            m.append(Metric(label=label, value=value, as_of=as_of, units=units,
                            context=context, tone=tone, extreme=extreme))

        direction = _f(strat, "stance", "direction")
        size = _f(strat, "stance", "suggested_size_0_1")
        add("Strategy stance", direction.upper() if isinstance(direction, str) else None,
            _f(strat, "as_of"),
            f"Suggested size {size:.0%} of a full position." if isinstance(size, (int, float))
            else "What the platform would do, if anything.",
            tone="warn" if direction == "flat" else "neutral")

        add("Composite signal", _f(comp, "composite_score"), _f(comp, "as_of"),
            f"{_f(comp, 'label') or 'no label'} — the blended score, -1 to +1. "
            "Read the edge verdict below before acting on it.")

        add("Overall risk", _f(risk, "overall_risk_score"), _f(risk, "as_of"),
            f"{_f(risk, 'overall_risk_level') or '?'}; biggest category: "
            f"{_f(risk, 'top_risk') or '?'}.", tone="bad", units="/100")

        add("Signal confidence", _f(conf, "confidence_score"), _f(conf, "as_of"),
            f"{_f(conf, 'confidence_tier') or '?'} — how much the inputs can be "
            "trusted, not how right the answer is.", units="/100")

        geo_ctx = f"{_f(geo, 'risk_level') or '?'}"
        geo_tone = "neutral"
        if _f(geo, "measurement_complete") is False:
            geo_ctx = (f"{geo_ctx} as scored — {_f(geo, 'unmeasured_event_count')} "
                       f"event(s) could not be measured")
            geo_tone = "warn"
        add("Geopolitical risk", _f(geo, "risk_score"), _f(geo, "as_of"), geo_ctx,
            tone=geo_tone, units="/100")

        add("Supply chain stress", _f(sup, "stress_score"), _f(sup, "as_of"),
            f"{_f(sup, 'stress_level') or '?'} across "
            f"{_f(sup, 'metrics_scored') or '?'} measures.", units="/100")

        add("Market sentiment", _f(sen, "sentiment_signal"), _f(sen, "as_of"),
            f"{_f(sen, 'sentiment_label') or '?'} — speculators' net futures "
            "position, not news tone.")

        add("Macro conditions", _f(mac, "macro_signal"), _f(mac, "as_of"),
            f"{_f(mac, 'macro_label') or '?'} from "
            f"{_f(mac, 'indicators_scored') or '?'} indicators.")

        pf, iv = _f(fc, "point_forecast"), _f(fc, "interval_95")
        band = (f"95% range ${iv[0]:,.2f} to ${iv[1]:,.2f} — wide enough to "
                f"contain almost anything." if isinstance(iv, list) and len(iv) == 2
                else "No interval published.")
        add("4-week price forecast", pf, _f(fc, "as_of"), band, units=" $")

        notes = []
        # First thing on the overall view when it applies: the geopolitical
        # number can fall while the situation worsens, and this is the screen
        # most likely to be glanced at before a trade.
        from src.intelligence.geopolitical.engine import gap_note
        _gap = gap_note(geo)
        if _gap:
            notes.append(_gap)
        sample = _f(bt, "sample") or {}
        sigs = _f(bt, "signals") or []
        verdicts = [s.get("verdict_1w") for s in sigs if isinstance(s, dict)]
        if verdicts:
            notes.append(
                f"EDGE VERDICT, kept next to the signal on purpose: over "
                f"{sample.get('weeks', '?')} weeks "
                f"({sample.get('from', '?')} to {sample.get('to', '?')}), "
                + "; ".join(f"{s.get('signal')} is {s.get('verdict_1w')}"
                            for s in sigs if isinstance(s, dict))
                + ". The platform does not currently measure an edge in these."
            )
        nb = _f(bt, "not_backtestable_yet")
        if nb:
            names = nb if isinstance(nb, list) else [nb]
            notes.append(
                "NOT BACKTESTABLE AT ALL: " + ", ".join(str(n) for n in names)
                + ". These have no validated history behind them. They are "
                "situational awareness, not tested signals."
            )
        if _f(comp, "degraded_vs_benchmark"):
            notes.append("The composite is running degraded against its benchmark "
                         "components.")

        green = _f(run, "docs_green")
        return ViewDetail(
            as_of=_f(run, "as_of") or _f(comp, "as_of"),
            headline=str(green) if green is not None else "",
            headline_label="engines reporting green",
            level=_f(strat, "stance", "direction") or "",
            summary=("Everything each engine published, with the date it was "
                     "measured. Click a domain to open it."),
            metrics=m, notes=notes,
        )
