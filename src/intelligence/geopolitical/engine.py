"""
Geopolitical Intelligence Engine — event-driven supply risk scoring.

Governed by docs/019_Geopolitical_Intelligence.md. Reads the curated event
registry (events.json), scores each active event by severity × supply
impact × confidence with a chokepoint-exposure amplifier, and aggregates
into a 0-100 geopolitical risk score. Every score is traceable to its
events and every event to its sources.

Usage:
    python src/intelligence/geopolitical/engine.py

Publishes:
    data/geopolitical_risk.json
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.base import Engine, classify, load_artifact
from src.intelligence.geopolitical import severity_rubric, strait_status

EVENTS_PATH = Path(__file__).resolve().parent / "events.json"

# Share of global seaborne oil trade transiting each chokepoint. Used to
# amplify events that sit on critical flow paths (doc 019, impact scoring).
CHOKEPOINT_FLOW_SHARE = {
    "strait_of_hormuz": 0.25,
    "strait_of_malacca": 0.22,
    "suez_canal": 0.09,
    "bab_el_mandeb": 0.09,
    "danish_straits": 0.04,
    "turkish_straits": 0.03,
    "panama_canal": 0.02,
}

RISK_LEVELS = (
    (20, "low"),
    (40, "elevated"),
    (60, "high"),
    (80, "severe"),
    (101, "critical"),
)

# Only these statuses contribute to the live score; resolved events stay in
# the registry as history but score zero.
SCORING_STATUSES = {"active", "monitoring"}
MONITORING_DISCOUNT = 0.5   # monitoring events count at half weight


# --- dated-instrument verification -------------------------------------------
#
# On 2026-08-21 this platform published a five-day countdown to the expiry of
# OFAC General License X. The licence had been REVOKED on 2026-07-07, six weeks
# before the date being counted down to. Nothing in the registry caught it,
# because the registry had no way to express the difference between
#
#     "this instrument expires on DATE"        (a plan, from its issuance doc)
#     "this instrument still existed on DATE"  (an observation)
#
# An event may now carry an `instrument` block recording which external legal
# artefact it hinges on and when that artefact was last CONFIRMED to still be
# in force. The checks below refuse to let a stale or dead instrument sit
# quietly underneath a high severity.
INSTRUMENT_VERIFY_DAYS = 7
INSTRUMENT_STATUSES = {"in_force", "revoked", "expired", "superseded", "unknown"}
DEAD_STATUSES = {"revoked", "expired", "superseded"}
# Categories whose scores usually rest on a dated external artefact.
INSTRUMENT_EXPECTED_CATEGORIES = {"sanctions", "diplomatic_negotiation"}


def _check_instrument(ev: dict[str, Any], today: date) -> list[str]:
    """Warnings about the external instrument an event's premise rests on."""
    out: list[str] = []
    inst = ev.get("instrument")

    if inst is None:
        if ev.get("category") in INSTRUMENT_EXPECTED_CATEGORIES:
            out.append(
                f"Event {ev['id']} is a {ev['category']} event with no "
                f"`instrument` block — nothing records whether the licence, "
                f"waiver or agreement it rests on still exists. This is the "
                f"exact gap that produced the 2026-08-21 GL X correction."
            )
        return out

    name = inst.get("name", "unnamed instrument")
    status = inst.get("status", "unknown")
    if status not in INSTRUMENT_STATUSES:
        out.append(f"Event {ev['id']}: instrument status {status!r} is not one "
                   f"of {sorted(INSTRUMENT_STATUSES)}.")

    verified = inst.get("last_verified")
    if not verified:
        out.append(f"Event {ev['id']}: {name} has never been verified — "
                   f"`last_verified` is missing.")
    else:
        age = (today - date.fromisoformat(verified)).days
        if age > INSTRUMENT_VERIFY_DAYS:
            out.append(
                f"Event {ev['id']}: {name} last CONFIRMED in force {age} days "
                f"ago (limit {INSTRUMENT_VERIFY_DAYS}). Re-verify before any "
                f"dated claim about it is published."
            )

    expiry = inst.get("stated_expiry")
    if expiry and status == "in_force":
        if date.fromisoformat(expiry) < today:
            out.append(
                f"Event {ev['id']}: {name} is marked in_force but its stated "
                f"expiry {expiry} has passed — either it lapsed and the status "
                f"is wrong, or it was extended and that is unrecorded."
            )

    if status in DEAD_STATUSES and ev.get("severity", 0) >= 7:
        out.append(
            f"Event {ev['id']}: {name} is {status} but severity is "
            f"{ev['severity']}. A dead instrument should not carry a "
            f"countdown-sized severity; check the score is pricing the "
            f"ongoing regime and not an event that already happened."
        )
    return out


def _measurement_gap(measured_as_of, newest_evidence) -> int | None:
    """Days by which the newest EVIDENCE outruns the newest MEASUREMENT."""
    from datetime import date as _d
    # newest_sourced is a DICT of per-event and per-chokepoint dates with an
    # "overall" key, not a date string. The first version passed the dict
    # straight to fromisoformat, which raised, returned None, and silently
    # disabled the very warning this exists to raise — while the score read
    # 17.7 "low" during an active escalation.
    if isinstance(newest_evidence, dict):
        newest_evidence = newest_evidence.get("overall")
    try:
        m = _d.fromisoformat(str(measured_as_of)[:10])
        e = _d.fromisoformat(str(newest_evidence)[:10])
    except (TypeError, ValueError):
        return None
    return max(0, (e - m).days)


GAP_WARN_DAYS = 7


def gap_note(geo: dict | None) -> str | None:
    """ONE sentence for the measurement-behind-evidence condition.

    Used by the terminal's caveat box, the geo panel, the overall view and
    the geo view, so the screen cannot say it four different ways — or, as
    happened, say it in one place and contradict it one line above. The
    caveat box used to print "Newest sourced geopolitical evidence is 36
    days old" directly above a warning that evidence was dated today: the
    36 was the age of the OLDEST MEASUREMENT, mislabelled as the newest
    evidence.
    """
    if not geo:
        return None
    data = geo.get("data", geo)
    gap = data.get("measurement_vs_evidence_gap_days")
    if not gap or gap < GAP_WARN_DAYS:
        return None
    measured = data.get("as_of")
    newest = (data.get("newest_sourced") or {})
    evidence = newest.get("overall") if isinstance(newest, dict) else newest
    return (f"GEOPOLITICAL RISK IS A FLOOR, NOT A READING. It is computed "
            f"from measurements dated {measured}; the registry holds "
            f"evidence dated {evidence}, {gap} days newer. Age decay is "
            f"cutting the old measurements, so this number can FALL while "
            f"the situation worsens. Only a new measurement fixes it.")


def _risk_level(score: float) -> str:
    return classify(score, RISK_LEVELS)


def _inventory_surprise_z() -> float | None:
    """Latest weekly inventory surprise z, or None if unavailable.

    Positive = more crude arrived than expected, i.e. evidence that a claimed
    supply disruption is not reaching the tanks.
    """
    art = load_artifact("inventory_surprise_summary", require_success=True)
    if not art:
        return None
    latest = art["data"].get("latest") or {}
    z = latest.get("surprise_z")
    return float(z) if z is not None else None


class GeopoliticalIntelligenceEngine(Engine):
    name = "geopolitical_intelligence"
    version = "1.1"
    output_name = "geopolitical_risk"

    def __init__(self, events_path: Path = EVENTS_PATH) -> None:
        self.events_path = events_path

    def validate_input(self, inputs: dict[str, Any]) -> None:
        if not self.events_path.exists():
            raise ValueError(f"Event registry not found: {self.events_path}")

    def execute(
        self, inputs: dict[str, Any], warnings: list[str]
    ) -> tuple[dict[str, Any], list[str]]:
        registry = json.loads(self.events_path.read_text())
        events = registry.get("events", [])
        if not events:
            raise ValueError("Event registry is empty.")

        today = date.today()
        contributions: list[dict[str, Any]] = []
        evidence: list[str] = []
        survival = 1.0   # soft-OR aggregation: risk = 1 - Π(1 - eventScore)

        # Realized-impact inputs. A chokepoint event's CLAIMED supply impact is
        # damped toward what is physically happening: how much shipping
        # capacity actually flows, cross-checked against whether the barrels
        # are really going missing (inventory surprise). Without this the
        # score tracks rhetoric — the July 2026 failure mode where Hormuz sat
        # at 100/100 while crude inventories built.
        surprise_z = _inventory_surprise_z()
        damping: dict[str, dict[str, Any]] = {}
        # Registry-level switch. "rubric_v1": events are scored ONLY by the
        # evidence-based rubric (severity_rubric.py); hand-set severity is
        # ignored and events without a scoreable rubric contribute 0.
        rubric_mode = registry.get("scoring") == "rubric_v1"
        unscored: list[dict[str, Any]] = []

        for ev in events:
            if ev.get("status") not in SCORING_STATUSES:
                continue
            if rubric_mode:
                # Defect 6: instrument staleness only WARNS for events that
                # actually move the score. For unscored events (contribute 0)
                # the notes ride along on the unscored entry instead.
                inst_notes = _check_instrument(ev, today)
                rub = ev.get("rubric")
                if rub is None:
                    unscored.append({"id": ev["id"], "status": ev["status"],
                                     "reason": ev.get("rubric_exempt") or
                                               "no rubric inputs (legacy hand-set "
                                               "severity is not used)",
                                     "legacy_severity": ev.get("severity"),
                                     "chokepoint": ev.get("chokepoint"),
                                     # Deliberate ONLY if the registry says so in
                                     # writing. A missing rubric with no stated
                                     # exemption is an unfilled gap, and silently
                                     # calling that "by design" is how a gap becomes
                                     # invisible.
                                     "deliberate": bool(ev.get("rubric_exempt")),
                                     "instrument_notes": inst_notes})
                    continue
                try:
                    r = severity_rubric.score_event(rub, today)
                except severity_rubric.RubricError as exc:
                    warnings.append(f"Event {ev['id']}: rubric invalid — {exc}; unscored.")
                    unscored.append({"id": ev["id"], "status": ev["status"],
                                     "reason": f"rubric invalid: {exc}",
                                     "legacy_severity": ev.get("severity"),
                                     "chokepoint": ev.get("chokepoint"),
                                     "deliberate": False,  # malformed, not intended
                                     "instrument_notes": inst_notes})
                    continue
                if not r["scored"]:
                    unscored.append({"id": ev["id"], "status": ev["status"],
                                     "reason": r["reason"],
                                     "legacy_severity": ev.get("severity"),
                                     "chokepoint": ev.get("chokepoint"),
                                     "stale_as_of": r.get("as_of"),
                                     # A rubric can decline to score for two very
                                     # different reasons. Aged-out or unsourced
                                     # evidence is a FAILURE to measure something we
                                     # meant to measure. An ambiguous direction or an
                                     # out-of-scope category is a recorded JUDGEMENT.
                                     # Only the former should suppress a directional
                                     # claim; treating both alike leaves the warning
                                     # permanently lit, which teaches the reader to
                                     # ignore it.
                                     "deliberate": not (
                                         "older than" in r["reason"]
                                         or "no sourced kbd" in r["reason"]),
                                     "instrument_notes": inst_notes})
                    continue
                warnings.extend(inst_notes)
                score = r["score"]
                if ev["status"] == "monitoring":
                    score *= MONITORING_DISCOUNT
                if r["override"]:
                    warnings.append(
                        f"Event {ev['id']}: severity OVERRIDDEN to {r['severity']} "
                        f"(computed {r['computed_severity']}) by {r['override']['by']} "
                        f"on {r['override']['at']}: {r['override']['reason']}")
                age = (today - date.fromisoformat(r["as_of"])).days
                survival *= 1.0 - score
                contributions.append({
                    "id": ev["id"], "category": ev["category"],
                    "status": ev["status"], "chokepoint": ev.get("chokepoint"),
                    "event_score": round(score, 3),
                    "claimed_score": round(score, 3), "realized_damping": 1.0,
                    "severity": r["severity"],
                    "computed_severity": r["computed_severity"],
                    "oil_supply_impact": None,
                    "confidence": r["confidence"],
                    "last_update": ev["last_update"],
                    "days_since_update": age,      # age of the MEASUREMENT
                    "rubric_as_of": r["as_of"],
                    "last_sourced": r["newest_input"],
                    "severity_last_assessed": r["as_of"],
                    "rubric": {k: r[k] for k in (
                        "volume_kbd", "net_kbd", "level", "multipliers", "trend",
                        "trend_change", "estimate_range_kbd", "penalties",
                        "override", "steps")},
                    "instrument": ev.get("instrument"),
                    "summary": ev["description"][:200],
                })
                evidence.extend(ev["sources"])
                continue
            if not ev.get("sources"):
                warnings.append(f"Event {ev['id']} has no sources — skipped "
                                f"(unverified data must not drive scores).")
                continue

            base = (ev["severity"] / 10) * (ev["oil_supply_impact"] / 10)
            base *= float(ev.get("confidence", 1.0))
            if ev.get("status") == "monitoring":
                base *= MONITORING_DISCOUNT

            chokepoint = ev.get("chokepoint")
            amplifier = 1.0 + CHOKEPOINT_FLOW_SHARE.get(chokepoint or "", 0.0)
            claimed = min(base * amplifier, 1.0)

            # Damp chokepoint-exposed events by realized shipping conditions.
            # Non-chokepoint events (e.g. the broader conflict) are unaffected:
            # capacity data says nothing about them.
            if chokepoint:
                if chokepoint not in damping:
                    # status lives in the SAME registry the events came from —
                    # one source of truth, and testable against a temp registry
                    obs = strait_status.latest_status(
                        chokepoint, path=self.events_path)
                    factor, detail = strait_status.realized_impact_factor(
                        obs, surprise_z)
                    damping[chokepoint] = {"factor": factor, **detail}
                    if obs is None:
                        warnings.append(
                            f"No shipping-status observation for {chokepoint} "
                            f"— scoring its claimed impact undamped. Ingest "
                            f"one with: oil geo strait <file.json>")
                    else:
                        stale = (today - date.fromisoformat(
                            obs["observed_date"])).days
                        if stale > 3:
                            warnings.append(
                                f"{chokepoint} shipping status is {stale} days "
                                f"old ({obs['observed_date']}) — refresh it.")
                    if factor < 0.85:
                        warnings.append(
                            f"{chokepoint} claimed impact damped to "
                            f"{factor:.0%} of headline severity by realized "
                            f"conditions (capacity "
                            f"{detail['capacity_factor']:.2f} × inventory "
                            f"{detail['inventory_factor']:.2f}).")
                score = claimed * damping[chokepoint]["factor"]
            else:
                score = claimed

            warnings.extend(_check_instrument(ev, today))

            staleness = (today - date.fromisoformat(ev["last_update"])).days
            if staleness > 7:
                warnings.append(
                    f"Event {ev['id']} last updated {staleness} days ago — "
                    f"registry may need a refresh."
                )

            sev_date = ev.get("severity_last_assessed")
            if sev_date:
                sev_age = (today - date.fromisoformat(sev_date)).days
                if sev_age > 10 and sev_date < ev["last_update"]:
                    warnings.append(
                        f"Event {ev['id']}: status confirmed {ev['last_update']} but "
                        f"severity last assessed {sev_date} ({sev_age} days ago) — "
                        f"owner re-score pending; as_of reflects status, not severity."
                    )

            survival *= 1.0 - score
            contributions.append({
                "id": ev["id"],
                "category": ev["category"],
                "status": ev["status"],
                "chokepoint": chokepoint,
                "event_score": round(score, 3),
                "claimed_score": round(claimed, 3),
                "realized_damping": round(
                    damping[chokepoint]["factor"], 3) if chokepoint else 1.0,
                "severity": ev["severity"],
                "oil_supply_impact": ev["oil_supply_impact"],
                "confidence": ev["confidence"],
                "last_update": ev["last_update"],
                "days_since_update": staleness,
                "last_sourced": max((r["published"] for r in
                                     ev.get("source_refs", [])
                                     if r.get("published")), default=None),
                "severity_last_assessed": ev.get("severity_last_assessed"),
                "instrument": ev.get("instrument"),
                "summary": ev["description"][:200],
            })
            evidence.extend(ev["sources"])

        failed = [u for u in unscored if not u.get("deliberate")]
        deliberate = [u for u in unscored if u.get("deliberate")]
        if not contributions:
            raise ValueError("No scoreable (active/monitoring, sourced) events."
                             + (f" Unscored: {[u['id'] for u in unscored]}"
                                if unscored else ""))
        if rubric_mode and failed:
            warnings.append(
                f"{len(failed)} active/monitoring event(s) UNSCORED — FAILED to score "
                f"(contribute 0): " + "; ".join(f"{u['id']} ({u['reason']})"
                                                 for u in failed))

        risk_score = round(100 * (1.0 - survival), 1)
        contributions.sort(key=lambda c: c["event_score"], reverse=True)

        affected = sorted({
            c["chokepoint"] for c in contributions
            if c["chokepoint"] and c["status"] == "active"
        })

        # DEFECT FIX: an event the rubric cannot score contributes nothing to
        # risk_score, which makes "we could not measure this" render exactly
        # like "this is not happening". A severity-10 chokepoint closure whose
        # evidence aged out by a single day used to leave the board reading
        # 5.6/100 LOW, chokepoints_disrupted [], share_at_risk 0%. The score
        # itself is left alone (changing the gate would silently re-rate every
        # historical run); what changes is that the unmeasured exposure is now
        # reported beside it and cannot be mistaken for safety.
        unmeasured_chokepoints = sorted({
            u["chokepoint"] for u in failed
            if u.get("chokepoint") and u["status"] == "active"
        })
        unmeasured_share = round(
            sum(CHOKEPOINT_FLOW_SHARE.get(c, 0.0) for c in unmeasured_chokepoints), 2
        )
        unmeasured_severity_max = max(
            (u["legacy_severity"] for u in failed
             if isinstance(u.get("legacy_severity"), (int, float))),
            default=None,
        )
        measurement_complete = not failed

        data = {
            "risk_score": risk_score,
            "risk_level": _risk_level(risk_score),
            # False whenever any active/monitoring event could not be scored.
            # Downstream MUST NOT read risk_score as a complete picture when
            # this is False.
            "measurement_complete": measurement_complete,
            "unmeasured_event_count": len(failed),
            # Out of scope on purpose (LNG not crude, diplomatic catalyst, a
            # direction the registry records as ambiguous). Reported so they stay
            # visible, excluded from the alarm so the alarm keeps meaning something.
            "excluded_by_design_count": len(deliberate),
            "excluded_by_design": [
                {"id": u["id"], "reason": u["reason"]} for u in deliberate
            ],
            "unmeasured_chokepoints": unmeasured_chokepoints,
            "unmeasured_seaborne_trade_share": unmeasured_share,
            "unmeasured_severity_max": unmeasured_severity_max,
            "risk_level_qualified": (
                _risk_level(risk_score) if measurement_complete else
                f"{_risk_level(risk_score)} as scored — "
                f"{len(failed)} event(s) could not be measured"
            ),
            # as_of is the EVIDENCE date: the newest last_update among the
            # scored events. It used to be the run date, which made a 98-day
            # old registry look fresh in every downstream as_of column.
            "as_of": (max(c["rubric_as_of"] for c in contributions)
                      if rubric_mode else
                      max(c["last_update"] for c in contributions)),
            "scoring": "rubric_v1" if rubric_mode else "legacy_severity",
            # rubric mode: the age of the OLDEST measurement among scored
            # events (conservative). Legacy: freshest event (historical rule).
            "staleness_days": (max(c["days_since_update"] for c in contributions)
                               if rubric_mode else
                               min(c["days_since_update"] for c in contributions)),
            "unscored_events": unscored,
            "rubric_scale": severity_rubric.scale_note() if rubric_mode else None,
            "run_date": today.isoformat(),
            # newest DATED source (source_refs.published) across events and
            # chokepoint observations; None for entries that predate the
            # source_refs schema.
            "newest_sourced": strait_status.newest_sourced(registry),
            # MEASUREMENT vs NEWS. as_of is the newest MEASUREMENT the rubric
            # scored from; newest_sourced is the newest DATED EVIDENCE in the
            # registry. When evidence runs ahead of measurement, this score is
            # describing an older world than the one the registry knows about.
            #
            # On 2027-01-02 that gap was 13 days and pointed the wrong way at
            # the worst possible moment: US-Israeli strikes on Iran had
            # resumed and explosions were reported in Bandar Abbas, Iran's
            # main port on the Strait of Hormuz — while the newest capacity
            # measurement was Kpler's of 2026-12-20. The score went DOWN,
            # because age decay cut a stale reading and nothing had
            # re-measured the strait. A risk engine that falls during an
            # escalation is worse than one that is merely late.
            "measurement_vs_evidence_gap_days": _measurement_gap(
                (max(c["rubric_as_of"] for c in contributions)
                 if rubric_mode else
                 max(c["last_update"] for c in contributions)),
                strait_status.newest_sourced(registry)),
            "direction_for_prices": (
                "bullish" if risk_score >= 40
                else "unknown" if (
                    unmeasured_chokepoints
                    or (unmeasured_severity_max or 0) >= 7
                )
                else "neutral"
            ),
            "active_events": sum(1 for c in contributions if c["status"] == "active"),
            "monitoring_events": sum(1 for c in contributions if c["status"] == "monitoring"),
            "chokepoints_disrupted": affected,
            "seaborne_trade_share_at_risk": round(
                sum(CHOKEPOINT_FLOW_SHARE[c] for c in affected), 2
            ),
            "realized_impact": damping,
            "contributions": contributions,
        }

        gap = data["measurement_vs_evidence_gap_days"]
        if gap and gap >= 7:
            warnings.append(
                f"MEASUREMENT IS {gap} DAYS BEHIND THE EVIDENCE. This score is "
                f"computed from measurements dated {data['as_of']}, while the "
                f"registry holds sourced evidence dated "
                f"{(data['newest_sourced'] or {}).get('overall')}. "
                f"Age decay is CUTTING the older "
                f"measurement, so this number can FALL while the situation "
                f"worsens. Treat it as a floor, not a reading. The fix is a "
                f"new measurement — a fresh chokepoint capacity observation — "
                f"not a fresh headline."
            )
        return data, sorted(set(evidence))

    def verify_output(self, data: dict[str, Any]) -> None:
        super().verify_output(data)
        if not 0 <= data["risk_score"] <= 100:
            raise ValueError(f"risk_score out of bounds: {data['risk_score']}")


def main() -> None:
    result = GeopoliticalIntelligenceEngine().run()
    if not result.ok:
        raise SystemExit(f"Engine failed: {result.error}")

    d = result.data
    print("Geopolitical Intelligence — Risk Assessment")
    print("=" * 55)
    print(f"  Risk score:   {d['risk_score']}/100  ({d['risk_level'].upper()})")
    print(f"  Price bias:   {d['direction_for_prices']}")
    print(f"  Chokepoints disrupted: {', '.join(d['chokepoints_disrupted']) or 'none'}")
    print(f"  Seaborne trade share at risk: {d['seaborne_trade_share_at_risk']:.0%}")

    # "Could not measure" must never read as "nothing happening".
    if not d.get("measurement_complete", True):
        print()
        print(f"  !! MEASUREMENT INCOMPLETE — {d['unmeasured_event_count']} "
              f"active/monitoring event(s) could not be scored and contribute 0.")
        if d.get("unmeasured_chokepoints"):
            print(f"     Chokepoints NOT measured: "
                  f"{', '.join(d['unmeasured_chokepoints'])}")
            print(f"     Their share of seaborne oil trade: "
                  f"{d['unmeasured_seaborne_trade_share']:.0%} "
                  f"(this is unmeasured exposure, NOT measured safety)")
        if d.get("unmeasured_severity_max") is not None:
            print(f"     Highest hand-set severity among them: "
                  f"{d['unmeasured_severity_max']}/10")
        print(f"     Read the score as: {d['risk_level_qualified']}")
    for cp, r in (d.get("realized_impact") or {}).items():
        print(f"\n  Realized conditions — {cp}:")
        print(f"    capacity {r['capacity_percent']}% ({r['status_label']}, "
              f"{r['change_from_previous']}, seen {r['observed_date']})"
              if r["capacity_percent"] is not None else
              f"    no shipping observation — claim undamped")
        print(f"    inventory surprise z {r['inventory_surprise_z']} → "
              f"factor {r['inventory_factor']}")
        print(f"    claimed impact damped to {r['combined_factor']:.0%}")
    print(f"\n  Contributing events ({len(d['contributions'])}):")
    for c in d["contributions"]:
        damp = (f"  (claimed {c['claimed_score']:.2f} × "
                f"{c['realized_damping']:.2f})"
                if c["realized_damping"] < 1.0 else "")
        print(f"    [{c['event_score']:.2f}] {c['id']} "
              f"({c['category']}, {c['status']}, updated {c['last_update']})"
              f"{damp}")
    for w in result.warnings:
        print(f"  ⚠ {w}")
    print(f"\n  Published → data/geopolitical_risk.json")


if __name__ == "__main__":
    main()
