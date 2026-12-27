"""Flow-balance twin of Gulf crude egress. Not a physical simulation.

Roadmap item `digital-twin`, listed as "supply chain digital twin
simulations". A real twin needs pipeline hydraulics, refinery configurations,
tanker scheduling and berth limits. None of that is available here, and
inventing it would produce a model that looks authoritative and knows nothing.

What IS available is a small, fully sourced network, and it answers a question
the platform currently cannot: GIVEN A CHOKEPOINT'S CAPACITY, HOW MUCH GULF
CRUDE CAN STILL REACH OPEN WATER, AND WHAT BINDS FIRST?

The structure is what makes it worth building. Two chokepoints sit in
DIFFERENT POSITIONS:

    direct transit     -> Hormuz                      -> open water
    ADCOP / Fujairah   -> (bypasses Hormuz entirely)  -> open water
    Petroline / Yanbu  -> bypasses Hormuz -> BAB EL-MANDEB -> open water

The third route is the point. It escapes Hormuz only to meet a second
chokepoint, which the registry noted in August — "the East-West pipeline doing
its job, but Yanbu barrels exit via Bab el-Mandeb, now under Houthi blockade".
Any model treating Petroline as a clean bypass overstates egress, and that is
precisely the error a capacity-only sum makes.

EVERY CAPACITY IS SOURCED. A route with no sourced capacity reports None and
is excluded from the total rather than being assigned a plausible number. The
difference matters: a guessed capacity in a bottleneck model does not add
uncertainty, it changes the answer.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG = _REPO_ROOT / "config" / "supply_network.json"


def network() -> dict[str, Any]:
    return json.loads(CONFIG.read_text())


def _route_capacity(route: dict[str, Any],
                    chokepoints: dict[str, float]) -> dict[str, Any]:
    """Throughput of one route, limited by its own capacity AND by every
    chokepoint it traverses — the minimum, not the sum."""
    nameplate = route.get("capacity_kbd")
    traversed = [n for n in route["path"] if n in chokepoints]
    limits: list[dict[str, Any]] = []
    if nameplate is not None:
        limits.append({"constraint": "route nameplate", "kbd": float(nameplate)})
    for cp in traversed:
        limits.append({"constraint": f"chokepoint {cp}", "kbd": chokepoints[cp]})
    if not limits:
        return {"throughput_kbd": None, "binding": None,
                "reason": route.get("capacity_source", "no sourced capacity"),
                "traverses": traversed}
    binding = min(limits, key=lambda d: d["kbd"])
    return {"throughput_kbd": round(binding["kbd"], 1),
            "binding": binding["constraint"],
            "limits": limits, "traverses": traversed}


def simulate(hormuz_percent: float | None = None,
             bab_percent: float | None = None) -> dict[str, Any]:
    """Egress under given chokepoint capacities, as a percentage of baseline.

    Defaults to the latest sourced readings rather than to 100%: a twin whose
    default state is "everything fine" invites being read as a forecast of
    fine.
    """
    net = network()
    cps = net["chokepoints"]
    pct = {
        "strait_of_hormuz": (hormuz_percent if hormuz_percent is not None
                             else cps["strait_of_hormuz"]["current_percent"]),
        "bab_el_mandeb": (bab_percent if bab_percent is not None
                          else cps["bab_el_mandeb"]["current_percent"]),
    }
    # Chokepoint throughput in kbd = baseline * capacity%
    cp_kbd = {k: cps[k]["baseline_kbd"] * pct[k] / 100.0 for k in pct}

    routes: dict[str, Any] = {}
    total = 0.0
    unknown: list[str] = []
    for name, r in net["routes"].items():
        res = _route_capacity(r, cp_kbd)
        res["label"] = r["label"]
        res["bypasses"] = r.get("bypasses", [])
        routes[name] = res
        if res["throughput_kbd"] is None:
            unknown.append(name)
        else:
            total += res["throughput_kbd"]

    baseline_total = sum(cps[k]["baseline_kbd"] for k in pct)
    source_cap = net["nodes"]["gulf_production"]["capacity_kbd"]
    capped = min(total, source_cap)

    return {
        "inputs": {"hormuz_percent": pct["strait_of_hormuz"],
                   "bab_el_mandeb_percent": pct["bab_el_mandeb"],
                   "used_latest_sourced": hormuz_percent is None
                                          and bab_percent is None},
        "chokepoint_throughput_kbd": {k: round(v, 1) for k, v in cp_kbd.items()},
        "routes": routes,
        "egress_kbd": round(capped, 1),
        "egress_uncapped_kbd": round(total, 1),
        "source_node_cap_kbd": source_cap,
        "capped_by_source": capped < total,
        "routes_with_no_sourced_capacity": unknown,
        "total_is_incomplete": bool(unknown),
        "binding_constraints": sorted({r["binding"] for r in routes.values()
                                       if r.get("binding")}),
        "double_chokepoint_routes": [
            n for n, r in net["routes"].items()
            if len([x for x in r["path"] if x in cps]) > 1
            or (r.get("bypasses") and
                any(x in cps for x in r["path"]))
        ],
        "caveats": net["_known_limits"],
        "feeds_the_composite": False,
    }


def stress(levels: tuple[int, ...] = (100, 75, 54, 25, 0)) -> list[dict[str, Any]]:
    """Egress as Hormuz degrades, holding Bab el-Mandeb at its sourced level."""
    out = []
    for lv in levels:
        s = simulate(hormuz_percent=lv)
        out.append({
            "hormuz_percent": lv,
            "egress_kbd": s["egress_kbd"],
            "binding": s["binding_constraints"],
            "petroline_kbd": s["routes"]["petroline_yanbu"]["throughput_kbd"],
            "adcop_kbd": s["routes"]["adcop_fujairah"]["throughput_kbd"],
        })
    return out


def main() -> None:
    s = simulate()
    print("Gulf egress — flow balance (NOT a physical simulation)")
    print("=" * 64)
    i = s["inputs"]
    print(f"  Hormuz {i['hormuz_percent']}%   Bab el-Mandeb "
          f"{i['bab_el_mandeb_percent']}%"
          f"{'   (latest sourced readings)' if i['used_latest_sourced'] else ''}\n")
    for name, r in s["routes"].items():
        if r["throughput_kbd"] is None:
            print(f"  {r['label'][:46]:<46}  unknown — {r['reason'][:40]}")
        else:
            print(f"  {r['label'][:46]:<46} {r['throughput_kbd']:>8,.0f} kbd"
                  f"   bound by {r['binding']}")
    print(f"\n  Egress total: {s['egress_kbd']:,.0f} kbd"
          + ("  (capped by the source node)" if s["capped_by_source"] else ""))
    if s["total_is_incomplete"]:
        print(f"  INCOMPLETE: {', '.join(s['routes_with_no_sourced_capacity'])} "
              f"have no sourced capacity and are excluded, so this total is a "
              f"FLOOR.")
    print("\n  As Hormuz degrades (Bab el-Mandeb held at its sourced level):")
    print(f"    {'hormuz':>7} {'egress':>10}   binding")
    for row in stress():
        print(f"    {row['hormuz_percent']:>6}% {row['egress_kbd']:>9,.0f}   "
              f"{', '.join(row['binding'])}")
    print(f"\n  Feeds the composite: {s['feeds_the_composite']}")


if __name__ == "__main__":
    main()
