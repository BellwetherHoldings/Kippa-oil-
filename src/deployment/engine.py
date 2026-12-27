"""
Deployment Readiness Engine — doc 015's release gate as an artifact.

Checks the non-test release gates: required environment keys, security
audit, environment config integrity, and a writable data tier. The test
gate stays in `oil deploy check` (running pytest inside an engine that
pytest itself tests would recurse).

Publishes: data/deployment_readiness.json
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.engines.base import DATA_DIR, Engine, load_artifact
from src.security.audit import run_audit

load_dotenv(_REPO_ROOT / ".env")

# A missing key is only a failure if the capability it unlocks is actually
# unavailable. This used to be a flat presence check — bool(os.getenv(var)) —
# which marked deployment NOT READY over FRED_API_KEY while the macro engine
# was pulling all three indicators successfully through its keyless path and
# publishing fresh data every run. A gate that reports a working capability as
# broken trains you to ignore gates.
#
# But the inverse is the worse error, and it is the one this session has spent
# the day removing: a missing input reading as fine. So a fallback does not
# EXCUSE a gate here, it has to be PROVEN on each run. The proof is the
# dependent artifact: it must exist, have succeeded, be fresh, and — using the
# coverage fields added earlier today — show that every declared input actually
# arrived. If the keyless path quietly loses an indicator, weight_coverage
# drops below 1.0 and this gate fails again, as it should.
ENV_KEYS: dict[str, dict[str, Any]] = {
    "EIA_API_KEY": {
        "fallback": "keyless EIA v2 endpoint (src/data/eia_client.py)",
        "proves_it_works": "inventory_surprise",
        "max_staleness_days": 21,
    },
    "FRED_API_KEY": {
        "fallback": ("keyless fredgraph.csv "
                     "(src/intelligence/macroeconomic/engine.py)"),
        "proves_it_works": "macro_conditions",
        "max_staleness_days": 30,       # INDPRO is monthly
    },
    "PLATFORM_API_KEYS": {
        # No fallback by design. Without it the API serves nothing: every
        # request 503s. This gate must keep failing while that is true.
        "fallback": None,
        "proves_it_works": None,
        "max_staleness_days": None,
    },
}

REQUIRED_ENV = tuple(ENV_KEYS)        # kept: other modules import this name

# Capabilities the owner has declared OUT OF SCOPE. This is not the same thing
# as a passing gate and must never be confused with one.
#
#   FRED_API_KEY passes because the capability IS PRESENT — a keyless fallback
#   delivers all three indicators and is verified on every run.
#   PLATFORM_API_KEYS is OUT OF SCOPE because the capability is genuinely
#   ABSENT and not wanted: the owner's decision is that the terminal is the
#   product, so the HTTP API is not operated.
#
# An out-of-scope gate is still EVALUATED, still REPORTED, and still shows its
# real pass/fail state. It is only excluded from the readiness verdict, and the
# artifact says how many were excluded and why. Marking it "passed" would be a
# lie; hiding it would be worse.
#
# Scope is data-driven and reverses itself: if PLATFORM_API_KEYS is ever set,
# the capability exists again and the gate returns to counting. Nothing has to
# be edited to bring it back.
OUT_OF_SCOPE_GATES: dict[str, str] = {
    "env:PLATFORM_API_KEYS":
        "The HTTP API is not operated. The terminal is the platform's "
        "interface and reads published artifacts directly; the SDK's local "
        "transport needs no keys either. The API code and its tests remain, "
        "so switching it on is a matter of setting the key — at which point "
        "this gate counts again automatically.",
}


def _scope_of(gate_name: str, passed: bool) -> tuple[bool, str | None]:
    """(counts_toward_readiness, reason_if_not). Set keys are always in scope."""
    reason = OUT_OF_SCOPE_GATES.get(gate_name)
    if reason is None or passed:
        return True, None
    return False, reason


def _fallback_is_working(spec: dict[str, Any],
                         data_dir: Path) -> tuple[bool, str]:
    """Is the keyless path actually delivering, right now?"""
    name = spec.get("proves_it_works")
    if not name:
        return False, "no fallback exists"
    path = data_dir / f"{name}.json"
    if not path.exists():
        return False, f"{name}.json absent — fallback unproven"
    try:
        art = json.loads(path.read_text())
    except Exception as exc:                               # noqa: BLE001
        return False, f"{name}.json unreadable ({type(exc).__name__})"
    if art.get("status") != "success":
        return False, f"{name} last run did not succeed"
    d = art.get("data") or {}
    cov = d.get("weight_coverage")
    if cov is not None and cov < 1.0:
        missing = d.get("missing_indicators") or d.get("missing_metrics") or []
        return False, (f"{name} ran on {cov:.0%} of its declared inputs"
                       + (f" — missing {', '.join(missing)}" if missing else ""))
    stale = d.get("staleness_days")
    limit = spec.get("max_staleness_days")
    if stale is not None and limit is not None and stale > limit:
        return False, f"{name} data is {stale}d old (limit {limit}d)"
    return True, (f"{name} fresh ({stale}d) on all declared inputs via the "
                  f"keyless path")


class DeploymentReadinessEngine(Engine):
    name = "deployment_readiness"
    version = "1.0"
    output_name = "deployment_readiness"

    def execute(
        self, inputs: dict[str, Any], warnings: list[str]
    ) -> tuple[dict[str, Any], list[str]]:
        gates: list[dict[str, Any]] = []

        for var, spec in ENV_KEYS.items():
            if os.getenv(var):
                gates.append({"gate": f"env:{var}", "passed": True,
                              "via": "key configured"})
                continue
            working, why = _fallback_is_working(spec, DATA_DIR)
            gates.append({
                "gate": f"env:{var}",
                "passed": working,
                "via": "verified fallback" if working else "unavailable",
                "detail": why,
                "fallback": spec["fallback"],
            })
            if working:
                warnings.append(
                    f"{var} not set — running on the {spec['fallback']}. "
                    f"Verified this run: {why}. The keyed path offers better "
                    f"rate limits and an explicit error surface; at this "
                    f"platform's request volume neither is binding."
                )
            else:
                warnings.append(
                    f"{var} not set and no working fallback: {why}."
                )

        # reuse this cycle's published audit instead of re-scanning the
        # whole repo (SecurityEngine runs earlier in every workflow); fall
        # back to a live scan when the artifact is missing or >1h old
        from datetime import datetime, timezone
        sec = load_artifact("security_audit", data_dir=DATA_DIR,
                            require_success=True)
        audit_pass, audit_src = None, "live scan"
        if sec:
            age_s = (datetime.now(timezone.utc)
                     - datetime.fromisoformat(sec["finished_utc"])
                     ).total_seconds()
            if age_s < 3600:
                audit_pass = sec["data"]["status"] == "pass"
                audit_src = "published artifact"
        if audit_pass is None:
            audit_pass = run_audit()["status"] == "pass"
        gates.append({"gate": "security_audit", "passed": audit_pass,
                      "source": audit_src})

        env_cfg = _REPO_ROOT / "config" / "environments.json"
        cfg_ok = False
        if env_cfg.exists():
            cfg = json.loads(env_cfg.read_text()).get("environments", {})
            cfg_ok = {"development", "production"} <= set(cfg)
        gates.append({"gate": "config/environments.json", "passed": cfg_ok})

        gates.append({"gate": "data_tier_writable",
                      "passed": os.access(DATA_DIR, os.W_OK)})

        for g in gates:
            in_scope, why = _scope_of(g["gate"], g["passed"])
            g["counts_toward_readiness"] = in_scope
            if not in_scope:
                g["out_of_scope_reason"] = why

        failed = [g["gate"] for g in gates
                  if not g["passed"] and g["counts_toward_readiness"]]
        excluded = [g["gate"] for g in gates
                    if not g["counts_toward_readiness"]]
        for g in failed:
            warnings.append(f"gate failed: {g}")
        for g in excluded:
            # Visible, and never phrased as a pass.
            warnings.append(
                f"gate OUT OF SCOPE (failing, not counted): {g} — "
                f"{OUT_OF_SCOPE_GATES[g].split('.')[0]}.")

        data = {
            "ready": not failed,
            "as_of": date.today().isoformat(),
            "gates": gates,
            "gates_total": len(gates),
            "gates_counted": sum(1 for g in gates
                                 if g["counts_toward_readiness"]),
            "gates_out_of_scope": excluded,
            "gates_failed": failed,
            "readiness_is_conditional_on_scope": bool(excluded),
            "test_gate": "run `oil deploy check` for the pytest gate "
                         "(kept out of this engine to avoid recursion)",
        }
        return data, [f"{len(gates)} release gates evaluated"]


def main() -> None:
    result = DeploymentReadinessEngine().run()
    if not result.ok:
        raise SystemExit(f"Engine failed: {result.error}")
    d = result.data
    counted = [g for g in d["gates"] if g.get("counts_toward_readiness", True)]
    print(f"Deployment (doc 015): "
          f"{'✓ READY' if d['ready'] else '✗ NOT READY'} — "
          f"{sum(g['passed'] for g in counted)}/{len(counted)} gates in scope")
    # Printed as FAILING, never folded into the count. "READY - 5/6" alongside
    # a green verdict was the first version of this line and it was
    # self-contradictory.
    for g in d["gates"]:
        if not g.get("counts_toward_readiness", True):
            state = "passing" if g["passed"] else "FAILING"
            print(f"  out of scope ({state}, not counted): {g['gate']}")
            print(f"      {g.get('out_of_scope_reason', '')[:100]}")
    print("  Published → data/deployment_readiness.json")


if __name__ == "__main__":
    main()
