"""Regulatory risk: the chance a dated instrument is no longer what we think.

Roadmap item `regulatory-risk-source`. Regulatory was the last of nine risk
categories with no data behind it, so `overall_risk_score` simply omitted it —
meaning a real regulatory risk read here as no risk at all. That is the
unmeasured-reads-as-fine pattern, and it was the only instance left after the
sweep of 2026-12-27.

WHAT THIS DOES NOT DO. It does not score "regulation" in the abstract, and it
does not forecast what a government will decide. Neither is available from any
source this platform has, and inventing a number for either would be worse
than the gap it filled. What IS available, and what actually bit this
platform, is narrower and real:

    A dated regulatory instrument — a licence, waiver, quota decision or trade
    measure — can lapse, be revoked, or be superseded WITHOUT THIS PLATFORM
    NOTICING, and every analysis resting on it then rests on a fiction.

That is measurable from the registry's own `instrument` blocks, which exist
precisely because of this failure. One of them says so outright:

    "The gap between stated_expiry 2026-08-21 and actual_end 2026-07-07 is the
     error this field exists to prevent. I published the first date as a live
     countdown for five days."

OFAC Iran General License X ended 45 DAYS EARLIER than its stated expiry. So
the base rate of this failure in this registry is 1 in 3 — and n=3 is far too
small to be a rate. It is quoted here because it is the only direct evidence
available, not because three observations establish anything, and the output
says so in its own basis string.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
REGISTRY = _HERE / "events.json"
QUOTAS = _HERE / "opec_quotas.json"

# An instrument re-verified within this window is treated as current. Beyond
# it, confidence in its stated status decays — the same shape as the evidence
# decay in severity_rubric, for the same reason: a status does not stop being
# true overnight, it stops being KNOWN to be true.
VERIFIED_FRESH_DAYS = 30
VERIFIED_STALE_DAYS = 120       # beyond this, the status is assumed unknown


def _age(iso: str | None, today: date) -> int | None:
    if not iso:
        return None
    try:
        return (today - date.fromisoformat(iso)).days
    except ValueError:
        return None


def _instruments(today: date) -> list[dict[str, Any]]:
    try:
        reg = json.loads(REGISTRY.read_text())
    except Exception:                                      # noqa: BLE001
        return []
    out = []
    for ev in reg.get("events", []):
        inst = ev.get("instrument")
        if not inst:
            continue
        age = _age(inst.get("last_verified"), today)
        se, ae = inst.get("stated_expiry"), inst.get("actual_end")
        ended_early = bool(se and ae and ae < se)
        out.append({
            "event": ev["id"],
            "kind": inst.get("kind"),
            "name": inst.get("name"),
            "status": inst.get("status"),
            "last_verified": inst.get("last_verified"),
            "verification_age_days": age,
            "open_ended": inst.get("stated_expiry") is None
                          and inst.get("status") == "in_force",
            "ended_early": ended_early,
            "days_early": ((date.fromisoformat(se) - date.fromisoformat(ae)).days
                           if ended_early else None),
            "status_is_current": age is not None and age <= VERIFIED_FRESH_DAYS,
            "status_unknown": age is None or age >= VERIFIED_STALE_DAYS,
        })
    return out


def _quota_state(today: date) -> dict[str, Any]:
    try:
        q = json.loads(QUOTAS.read_text())
    except Exception:                                      # noqa: BLE001
        return {"available": False}
    age = _age(q.get("last_confirmed"), today)
    return {
        "available": True,
        "applies_to_month": q.get("applies_to_month"),
        "last_confirmed": q.get("last_confirmed"),
        "confirmation_age_days": age,
        "stale": age is not None and age >= VERIFIED_STALE_DAYS,
    }


def assess(today: date | None = None) -> dict[str, Any] | None:
    """A risk assessment for the `regulatory` category, or None if there is
    nothing to assess. Returning None matters: a category with no data must
    stay absent and be DECLARED absent, not appear as a confident zero."""
    today = today or date.today()
    insts = _instruments(today)
    quota = _quota_state(today)
    if not insts and not quota.get("available"):
        return None

    in_force = [i for i in insts if i["status"] == "in_force"]
    unknown = [i for i in insts if i["status_unknown"]]
    open_ended = [i for i in insts if i["open_ended"]]
    early = [i for i in insts if i["ended_early"]]
    oldest = max((i["verification_age_days"] or 0) for i in insts) if insts else 0

    # PROBABILITY: the share of tracked instruments whose stated status is no
    # longer verified. This is a coverage measure, not a forecast of
    # regulatory action — it says how much of what we assert is unchecked.
    denom = len(insts) + (1 if quota.get("available") else 0)
    unverified = len(unknown) + (1 if quota.get("stale") else 0)
    prob = (unverified / denom) if denom else 0.0

    # IMPACT. The first version set this to 0.7 on the presence of an
    # open-ended instrument, giving probability 1.0 x impact 0.7 = 70 and
    # making regulatory the platform's TOP risk, above an active chokepoint
    # closure. That was wrong, and the error was semantic: UNVERIFIED IS NOT
    # WRONG. Probability above is a coverage measure — what share of our
    # assertions are unchecked — while the other eight categories pass an
    # event probability. Multiplying coverage by raw materiality treats
    # "unchecked" as "certainly broken".
    #
    # So impact is the CONDITIONAL expected cost: the chance an unverified
    # status is actually wrong, times how much rests on it. Both terms are
    # stated rather than blended into one number.
    materiality = 0.7 if open_ended else 0.6 if in_force else 0.4
    # The only direct evidence for the first term is this registry's own
    # record: 1 of 3 tracked instruments ended earlier than its stated expiry.
    # n=3 establishes nothing; it is used because inventing a different number
    # would be worse, and it is labelled everywhere it appears.
    p_wrong_given_unverified = (len(early) / len(insts)) if insts else 0.33
    # Rounded HERE, before the score is computed from it. Computing the score
    # from the unrounded value published a score that could not be reproduced
    # from the published probability and impact (23.3 against 23.0). A reader
    # checking the arithmetic must find that it ties out.
    impact = round(materiality * p_wrong_given_unverified, 2)

    basis_bits = [
        f"{denom} dated regulatory instrument(s) tracked "
        f"({len(insts)} in the event registry, "
        f"{'OPEC quota file' if quota.get('available') else 'no quota file'})",
        f"{unverified} of them have a status no longer verified "
        f"(oldest re-verification {oldest}d ago, stale threshold "
        f"{VERIFIED_STALE_DAYS}d)",
    ]
    if open_ended:
        basis_bits.append(
            f"{len(open_ended)} is open-ended and in force, so it has no "
            f"expiry to anchor on and re-verification is the only guard")
    if early:
        e = early[0]
        basis_bits.append(
            f"PRECEDENT IN THIS REGISTRY: {e['name']} ended {e['days_early']} "
            f"days EARLIER than its stated expiry. 1 of {len(insts)} tracked "
            f"instruments has already done this — far too few to be a rate, "
            f"and quoted only because it is the sole direct evidence")

    return {
        "category": "regulatory",
        "probability": round(min(1.0, prob), 2),
        "impact": impact,
        "score": round(100 * round(min(1.0, prob), 2) * impact, 1),
        "probability_semantics": (
            "COVERAGE, not an event forecast: the share of tracked regulatory "
            "instruments whose stated status is no longer verified. The other "
            "eight categories pass an event probability, so this one is not "
            "directly comparable and is documented here rather than silently "
            "mixed in."),
        "impact_derivation": {
            "materiality": round(materiality, 2),
            "p_status_wrong_given_unverified": round(p_wrong_given_unverified, 3),
            "basis": (f"{len(early)} of {len(insts)} tracked instruments ended "
                      f"earlier than their stated expiry. n={len(insts)} "
                      f"establishes no rate; this is the only direct evidence "
                      f"available and must not be read as one."),
            "impact": impact,
        },
        "basis": "; ".join(basis_bits) + ".",
        "mitigation": (
            "Re-verify each instrument against its issuing source and update "
            "`last_verified`. Never publish a countdown to `stated_expiry` "
            "without confirming the instrument survived to reach it — that is "
            "the error the instrument block was added to prevent."
        ),
        "instruments": insts,
        "opec_quota": quota,
        "measurement": (
            "This measures how much of what the platform asserts about "
            "regulatory instruments is currently unverified. It does NOT "
            "forecast regulatory action, and no source available here would "
            "support that."
        ),
    }


def main() -> None:
    a = assess()
    if a is None:
        print("No regulatory instruments tracked — category remains uncovered.")
        return
    print("Regulatory risk")
    print("=" * 60)
    print(f"  score {a['score']}/100  "
          f"(probability {a['probability']} x impact {a['impact']})")
    print(f"\n  {a['basis']}\n")
    for i in a["instruments"]:
        flag = "UNVERIFIED" if i["status_unknown"] else "current"
        extra = " OPEN-ENDED" if i["open_ended"] else ""
        print(f"  [{flag:<10}]{extra} {i['event']}")
        print(f"      {i['kind']} — {i['status']}, last verified "
              f"{i['last_verified']} ({i['verification_age_days']}d ago)")
    q = a["opec_quota"]
    if q.get("available"):
        print(f"  [{'UNVERIFIED' if q['stale'] else 'current':<10}] OPEC quotas "
              f"({q['applies_to_month']}), confirmed {q['last_confirmed']} "
              f"({q['confirmation_age_days']}d ago)")
    print(f"\n  → {a['mitigation']}")


if __name__ == "__main__":
    main()
