"""
Evidence-based severity rubric (v1): a deterministic score for geopolitical
supply events, computed from dated, sourced inputs.

Why: the legacy registry carried hand-set `severity` x `oil_supply_impact`
numbers (last set 2026-08). Nobody could say where an 8 or a 10 came from.
This rubric replaces that with a function a reviewer can re-run by hand.

    severity = 10 x min(1, net_kbd / SCALE_KBD) x duration x enforcement x trend
    net_kbd  = volume_at_risk_kbd - offsets_kbd         (never below 0)
    score    = severity / 10 x confidence               (used by the geo engine)

Inputs (all in the event's `rubric.inputs` block; every present value carries
`refs`, a list of source_refs with url / published / publisher / claim):

  volume_at_risk   REQUIRED. kbd of crude/total-oil supply currently removed
                   from the world market by this event. Missing -> UNSCORED.
  volume_alternatives  other sourced estimates of the same loss. If the
                   primary and any alternative differ by more than 2x the
                   confidence is cut (CONFLICT_PENALTY) and the range shown.
  prior_volume     an earlier estimate on the SAME definition -> trend.
  duration         class: days | weeks | months | open_ended | unknown.
  enforcement      active: true | false | null (attacks or enforcement
                   actions within ENFORCEMENT_WINDOW_DAYS of scoring).
  offsets          mode: embedded (the volume measure already nets bypass /
                   workarounds; cite it) | kbd (subtract value_kbd) | unknown.
  crude_direction  supply_loss (scored) | ambiguous (UNSCORED for a crude
                   signal; e.g. refinery outages that free crude for export).

Unknown inputs never get a made-up value. A required unknown leaves the event
unscored; an optional unknown uses the neutral multiplier below AND lowers
the confidence by the listed penalty. Inputs older than MAX_INPUT_AGE_DAYS
are treated as unknown.

Calibration constant (owner may change; it is a model choice, not a market
fact): SCALE_KBD = 10,900 kbd = EIA's assessed PEAK Middle East crude
production shut-in of this conflict (May 2026), EIA STEO released
2026-11-10. Severity 10 therefore means "as large as the worst point of
this war so far".

Manual override: `rubric.override = {severity, by, at, reason}` replaces
the computed severity (confidence stays computed). Every override must also
be appended to `rubric.override_log` (append-only audit trail). The readout
shows both the computed and the override value.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from src.intelligence.geopolitical import strait_status as ss

RUBRIC_VERSION = 1
SCALE_KBD = 10_900.0
SCALE_SOURCE = {
    "url": "https://www.eia.gov/outlooks/steo/report/global_oil.php",
    "published": "2026-11-10",
    "publisher": "U.S. EIA, Short-Term Energy Outlook (Nov 2026)",
    "claim": "Crude oil production shut-ins in the Middle East averaged 2.5 million b/d "
             "in October, down from 10.9 million b/d at the peak in May.",
}

DURATION_MULT = {"days": 0.4, "weeks": 0.7, "months": 0.9, "open_ended": 1.0}
DURATION_UNKNOWN = (0.7, 0.80)          # (multiplier, confidence factor)
ENFORCEMENT_MULT = {True: 1.0, False: 0.75}
ENFORCEMENT_UNKNOWN = (0.875, 0.85)
TREND_MULT = {"worsening": 1.1, "stable": 1.0, "improving": 0.9}
TREND_UNKNOWN = (1.0, 0.90)
TREND_BAND = 0.10                        # +-10 % change in kbd at risk
OFFSETS_UNKNOWN_CONF = 0.85
CONFLICT_RATIO = 2.0
CONFLICT_PENALTY = 0.70
APPROXIMATE_PENALTY = 0.90               # volume derived from "about / roughly"
MAX_INPUT_AGE_DAYS = 30
ENFORCEMENT_WINDOW_DAYS = 14
CRUDE_DIRECTIONS = ("supply_loss", "ambiguous")


class RubricError(ValueError):
    pass


def _refs_ok(block: dict[str, Any], name: str, today: date) -> None:
    try:
        ss.validate_source_refs(block.get("refs"), today=today)
    except ss.StatusValidationError as exc:
        raise RubricError(f"{name}: {exc}") from None


def _fresh(as_of: str | None, today: date) -> bool:
    if not as_of:
        return False
    return (today - date.fromisoformat(as_of)).days <= MAX_INPUT_AGE_DAYS


def validate_rubric(rub: dict[str, Any], today: date | None = None) -> None:
    """Structural validation: every present value must be sourced; overrides
    must be audited."""
    today = today or date.today()
    if rub.get("version") != RUBRIC_VERSION:
        raise RubricError(f"rubric.version must be {RUBRIC_VERSION}")
    inp = rub.get("inputs") or {}
    cd = inp.get("crude_direction", {}).get("value")
    if cd not in CRUDE_DIRECTIONS:
        raise RubricError(f"crude_direction.value must be one of {CRUDE_DIRECTIONS}")
    _refs_ok(inp["crude_direction"], "crude_direction", today)
    for key in ("volume_at_risk", "prior_volume"):
        b = inp.get(key)
        if b is None or b.get("value_kbd") is None:
            continue
        if float(b["value_kbd"]) < 0:
            raise RubricError(f"{key}.value_kbd must be >= 0")
        if not b.get("as_of"):
            raise RubricError(f"{key}.as_of is required")
        _refs_ok(b, key, today)
    for i, b in enumerate(inp.get("volume_alternatives") or []):
        _refs_ok(b, f"volume_alternatives[{i}]", today)
    d = inp.get("duration") or {}
    if d.get("class", "unknown") not in (*DURATION_MULT, "unknown"):
        raise RubricError("duration.class invalid")
    if d.get("class", "unknown") != "unknown":
        _refs_ok(d, "duration", today)
    e = inp.get("enforcement") or {}
    if e.get("active") is not None:
        _refs_ok(e, "enforcement", today)
        if e["active"] and not e.get("last_incident"):
            raise RubricError("enforcement.active=true needs last_incident")
    o = inp.get("offsets") or {}
    if o.get("mode", "unknown") not in ("embedded", "kbd", "unknown"):
        raise RubricError("offsets.mode invalid")
    if o.get("mode") in ("embedded", "kbd"):
        _refs_ok(o, "offsets", today)
    ov = rub.get("override")
    if ov is not None:
        for f in ("severity", "by", "at", "reason"):
            if ov.get(f) in (None, ""):
                raise RubricError(f"override.{f} is required")
        if not 0 <= float(ov["severity"]) <= 10:
            raise RubricError("override.severity must be 0-10")
        log = rub.get("override_log") or []
        if not any(x.get("at") == ov["at"] and x.get("severity") == ov["severity"]
                   for x in log):
            raise RubricError("override must also be recorded in override_log")


def score_event(rub: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """Compute severity, confidence and a step-by-step explanation.

    Returns {"scored": False, "reason": ...} when the event cannot be scored.
    """
    today = today or date.today()
    validate_rubric(rub, today)
    inp = rub["inputs"]
    steps: list[str] = []
    conf = 1.0
    penalties: list[str] = []

    if inp["crude_direction"]["value"] != "supply_loss":
        return {"scored": False, "reason": "crude_direction is ambiguous — not "
                "scored for a crude signal (see crude_direction.basis)",
                "steps": steps, "as_of": None}

    vol = inp.get("volume_at_risk") or {}
    if vol.get("value_kbd") is None:
        return {"scored": False, "reason": "volume_at_risk unknown (no sourced kbd)",
                "steps": steps, "as_of": None}
    if not _fresh(vol.get("as_of"), today):
        return {"scored": False, "reason": f"volume_at_risk as_of {vol.get('as_of')} is "
                f"older than {MAX_INPUT_AGE_DAYS} days", "steps": steps, "as_of": vol.get("as_of")}
    v = float(vol["value_kbd"])
    steps.append(f"volume at risk = {v:,.0f} kbd"
                 + (f" [{vol['derivation']}]" if vol.get("derivation") else ""))
    if vol.get("approximate"):
        conf *= APPROXIMATE_PENALTY
        penalties.append(f"approximate volume x{APPROXIMATE_PENALTY}")

    # offsets
    o = inp.get("offsets") or {"mode": "unknown"}
    off = 0.0
    if o.get("mode") == "kbd":
        off = float(o["value_kbd"])
        steps.append(f"offsets = {off:,.0f} kbd subtracted")
    elif o.get("mode") == "embedded":
        steps.append("offsets embedded in the volume measure (no subtraction)")
    else:
        conf *= OFFSETS_UNKNOWN_CONF
        penalties.append(f"offsets unknown x{OFFSETS_UNKNOWN_CONF}")
        steps.append("offsets unknown -> 0 subtracted")
    net = max(0.0, v - off)
    level = min(1.0, net / SCALE_KBD)
    steps.append(f"level = min(1, {net:,.0f} / {SCALE_KBD:,.0f}) = {level:.3f}")

    # conflict between estimates
    alts = [a for a in (inp.get("volume_alternatives") or [])
            if a.get("value_kbd") is not None]
    rng = None
    if alts:
        vals = [v] + [float(a["value_kbd"]) for a in alts]
        rng = (min(vals), max(vals))
        lo, hi = rng
        if lo == 0 or hi / lo > CONFLICT_RATIO:
            conf *= CONFLICT_PENALTY
            penalties.append(f"estimates disagree >{CONFLICT_RATIO:.0f}x "
                             f"({lo:,.0f}-{hi:,.0f} kbd) x{CONFLICT_PENALTY}")

    # duration
    d = inp.get("duration") or {}
    dc = d.get("class", "unknown")
    if dc == "unknown" or not _fresh(max((r["published"] for r in d.get("refs", [])),
                                         default=None), today):
        dm, cf = DURATION_UNKNOWN
        conf *= cf
        penalties.append(f"duration unknown x{cf}")
        dc = "unknown"
    else:
        dm = DURATION_MULT[dc]
    steps.append(f"duration {dc} -> x{dm}")

    # enforcement
    e = inp.get("enforcement") or {}
    act = e.get("active")
    if act is True and (today - date.fromisoformat(e["last_incident"])).days > ENFORCEMENT_WINDOW_DAYS:
        act = False
        steps.append(f"last incident {e['last_incident']} older than "
                     f"{ENFORCEMENT_WINDOW_DAYS}d -> treated inactive")
    if act is None:
        em, cf = ENFORCEMENT_UNKNOWN
        conf *= cf
        penalties.append(f"enforcement unknown x{cf}")
    else:
        em = ENFORCEMENT_MULT[bool(act)]
    steps.append(f"enforcement {'unknown' if act is None else ('active' if act else 'inactive')} -> x{em}")

    # trend
    p = inp.get("prior_volume") or {}
    if p.get("value_kbd") is None or not _fresh(p.get("as_of"), today):
        tm, cf = TREND_UNKNOWN
        conf *= cf
        penalties.append(f"trend unknown x{cf}")
        trend, chg = "unknown", None
    else:
        pv = float(p["value_kbd"])
        if pv == 0:
            chg = None
            trend = "worsening" if v > 0 else "stable"
        else:
            chg = (v - pv) / pv
            trend = ("worsening" if chg >= TREND_BAND else
                     "improving" if chg <= -TREND_BAND else "stable")
        tm = TREND_MULT[trend]
    steps.append(f"trend {trend}" + (f" ({chg:+.1%} vs {p.get('as_of')})" if chg is not None else
                                     (f" (prior {p.get('value_kbd')} kbd on {p.get('as_of')})"
                                      if trend != "unknown" else "")) + f" -> x{tm}")

    computed = round(min(10.0, 10.0 * level * dm * em * tm), 2)
    steps.append(f"severity = 10 x {level:.3f} x {dm} x {em} x {tm} = {computed}")
    conf = round(conf, 3)
    steps.append(f"confidence = {conf}"
                 + (f" [{'; '.join(penalties)}]" if penalties else " [no penalties]"))

    out: dict[str, Any] = {
        "scored": True, "rubric_version": RUBRIC_VERSION,
        "computed_severity": computed, "severity": computed,
        "confidence": conf, "penalties": penalties,
        "volume_kbd": v, "net_kbd": net, "level": round(level, 4),
        "multipliers": {"duration": dm, "enforcement": em, "trend": tm},
        "trend": trend, "trend_change": None if chg is None else round(chg, 4),
        "estimate_range_kbd": rng, "as_of": vol["as_of"],
        "newest_input": max([vol["as_of"]] + [r["published"] for b in inp.values()
                             if isinstance(b, dict) for r in b.get("refs", [])]),
        "override": None, "steps": steps,
    }
    ov = rub.get("override")
    if ov is not None:
        out["severity"] = float(ov["severity"])
        out["override"] = {k: ov[k] for k in ("severity", "by", "at", "reason")}
        steps.append(f"OVERRIDE by {ov['by']} at {ov['at']}: severity {computed} -> "
                     f"{ov['severity']} ({ov['reason']})")
    out["score"] = round(out["severity"] / 10.0 * conf, 4)
    return out


def scale_note() -> str:
    return (f"SCALE_KBD {SCALE_KBD:,.0f} kbd = {SCALE_SOURCE['publisher']}, "
            f"{SCALE_SOURCE['published']}: peak ME shut-in (May 2026)")
