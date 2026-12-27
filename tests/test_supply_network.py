"""A flow-balance twin whose numbers are all sourced, or absent.

Roadmap item `digital-twin`. A real twin needs pipeline hydraulics, refinery
configurations, tanker scheduling and berth limits — none of which exist here.
Inventing them would produce a model that looks authoritative and knows
nothing, which in a bottleneck model is not "more uncertainty", it is a
different answer.

THE STRUCTURAL POINT. Two chokepoints sit in different positions:

    direct transit     -> Hormuz                      -> open water
    ADCOP / Fujairah   -> (bypasses Hormuz entirely)  -> open water
    Petroline / Yanbu  -> bypasses Hormuz -> BAB EL-MANDEB -> open water

The third escapes one chokepoint only to meet another. The registry noted this
in August — "the East-West pipeline doing its job, but Yanbu barrels exit via
Bab el-Mandeb, now under Houthi blockade" — and any model that sums bypass
capacities instead of taking minima along each path overstates egress. That is
the specific error these tests exist to prevent.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.intelligence.supply_chain.network import network, simulate, stress

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------- every number is sourced

def test_every_capacity_carries_a_source():
    net = network()
    for name, cp in net["chokepoints"].items():
        assert cp.get("source"), f"chokepoint {name} has no source"
        assert cp.get("as_of"), f"chokepoint {name} has no date"
    for name, r in net["routes"].items():
        assert r.get("capacity_source"), f"route {name} has no capacity source"
        if r.get("capacity_kbd") is not None:
            assert r.get("as_of"), f"route {name} has a capacity but no date"


def test_the_config_declares_what_it_cannot_model():
    net = network()
    # Both fields are the declaration: _schema says what kind of model this is
    # not, _known_limits says where the numbers fall short. Checking only one
    # made this fail on a limitation that WAS declared, in the other.
    declared = (net["_schema"] + " " + " ".join(net["_known_limits"])).lower()
    for missing in ("hydraulics", "tanker scheduling", "refinery",
                    "storage", "nameplate"):
        assert missing in declared, f"the config does not declare: {missing}"
    assert "NOT a physical simulation" in net["_schema"]


def test_a_route_with_no_sourced_capacity_is_excluded_not_guessed():
    """hormuz_transit has no independent capacity — the strait's throughput IS
    the chokepoint measure, so a separate figure would double-count."""
    net = network()
    assert net["routes"]["hormuz_transit"]["capacity_kbd"] is None
    assert "double-count" in net["routes"]["hormuz_transit"]["capacity_source"]


def test_an_unsourced_route_makes_the_total_a_declared_floor(monkeypatch):
    import src.intelligence.supply_chain.network as nw
    net = network()
    net["routes"]["adcop_fujairah"]["capacity_kbd"] = None
    net["routes"]["adcop_fujairah"].pop("capacity_source", None)
    net["routes"]["adcop_fujairah"]["capacity_source"] = "unknown"
    net["routes"]["adcop_fujairah"]["path"] = ["gulf_production", "open_water"]
    monkeypatch.setattr(nw, "network", lambda: net)
    s = nw.simulate()
    assert "adcop_fujairah" in s["routes_with_no_sourced_capacity"]
    assert s["total_is_incomplete"] is True
    assert s["routes"]["adcop_fujairah"]["throughput_kbd"] is None


# ----------------------------------------- minima along a path, never sums

def test_petroline_is_limited_by_the_second_chokepoint():
    """The error this model exists to avoid: treating Petroline as a clean
    bypass. Its 4,000 kbd nameplate must be cut down by Bab el-Mandeb."""
    s = simulate()
    r = s["routes"]["petroline_yanbu"]
    assert "bab_el_mandeb" in r["traverses"]
    assert r["binding"] == "chokepoint bab_el_mandeb"
    assert r["throughput_kbd"] < network()["routes"]["petroline_yanbu"]["capacity_kbd"]


def test_closing_bab_el_mandeb_closes_the_yanbu_escape():
    """If the Red Sea shuts, the East-West pipeline stops being an escape at
    all — the fact the registry recorded in August."""
    s = simulate(hormuz_percent=54, bab_percent=0)
    assert s["routes"]["petroline_yanbu"]["throughput_kbd"] == 0.0
    both_open = simulate(hormuz_percent=54, bab_percent=82)
    assert s["egress_kbd"] < both_open["egress_kbd"]


def test_adcop_truly_bypasses_hormuz():
    """It must NOT fall when Hormuz does; that is what makes it a bypass."""
    closed = simulate(hormuz_percent=0)
    open_ = simulate(hormuz_percent=100)
    assert (closed["routes"]["adcop_fujairah"]["throughput_kbd"]
            == open_["routes"]["adcop_fujairah"]["throughput_kbd"])


def test_egress_never_rises_as_a_chokepoint_closes():
    rows = stress(tuple(range(100, -1, -10)))
    vals = [r["egress_kbd"] for r in rows]
    assert all(b <= a + 1e-9 for a, b in zip(vals, vals[1:])), vals


def test_a_full_closure_still_leaves_the_sourced_bypasses():
    """The question the platform could not previously answer."""
    s = simulate(hormuz_percent=0)
    assert s["egress_kbd"] > 0
    assert s["routes"]["hormuz_transit"]["throughput_kbd"] == 0.0
    assert s["egress_kbd"] == pytest.approx(
        s["routes"]["adcop_fujairah"]["throughput_kbd"]
        + s["routes"]["petroline_yanbu"]["throughput_kbd"], abs=1.0)


def test_egress_cannot_exceed_the_source_node():
    s = simulate(hormuz_percent=100, bab_percent=100)
    assert s["egress_kbd"] <= network()["nodes"]["gulf_production"]["capacity_kbd"]
    assert s["capped_by_source"] is True


# ------------------------------------------------------------- defaults

def test_it_defaults_to_the_sourced_state_not_to_everything_fine():
    """A twin whose default is 100% invites being read as a forecast of fine."""
    s = simulate()
    assert s["inputs"]["used_latest_sourced"] is True
    net = network()
    assert s["inputs"]["hormuz_percent"] == \
        net["chokepoints"]["strait_of_hormuz"]["current_percent"]


def test_the_bab_el_mandeb_contradiction_is_carried_not_blended():
    """Transit says 82%, volume says 189%. The model uses the conservative
    transit measure and the config records both."""
    cp = network()["chokepoints"]["bab_el_mandeb"]
    assert cp["current_percent"] == 82
    assert "189%" in cp["note"] and "disagree" in cp["note"]


def test_it_does_not_feed_the_composite():
    assert simulate()["feeds_the_composite"] is False
    comp = (ROOT / "src" / "engines" / "scoring" / "composite_signal.py").read_text()
    assert "supply_chain.network" not in comp
