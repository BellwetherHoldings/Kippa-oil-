"""Trade plan: NO TRADE gating, stop-aware sizing from journal room, events."""
from __future__ import annotations

import copy
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.engines.strategy import event_calendar as ec  # noqa: E402
from src.engines.strategy import trade_plan as tp  # noqa: E402

CAL = {"blackout_policy": {"WPSR": {"minutes_before": 30, "minutes_after": 30},
                           "OPEC+": {"whole_day": True},
                           "FOMC": {"minutes_before": 30, "minutes_after": 60, "time_et": "14:00",
                                    "time_status": "unverified"}},
       "events": [{"kind": "OPEC+", "date": "2026-11-29", "title": "OPEC+", "source": "s"},
                  {"kind": "FOMC", "date": "2026-12-09", "title": "FOMC", "source": "s"},
                  {"kind": "FOMC", "date": "2027-01-27", "title": "FOMC", "source": "s"}]}

ROWS = [{"fraction": f, "contracts": n} for f, n in ((0.25, 1), (0.33, 2), (0.5, 3))]
READOUT = {
    "status": "fresh", "generated_local": "2026-11-30T07:00:00-06:00",
    "staleness": {"stale": False, "reasons": []},
    "composite": {"composite": 0.35, "label": "bullish", "raw_gate": "long",
                  "gate_threshold": 0.2, "gate": "long"},
    "wti": {"cl_front": {"close": 80.0, "date": "2026-11-27", "source": "test"}},
    "sizing": {"usd_per_unit": 100.0, "market_stats": {"atr14": 2.0},
               "accounts": {k: {"rows": ROWS} for k in tp.ACCOUNTS}},
    "calendar": {"wpsr": {"date": "2026-12-02", "source": "eia"}, "steo": {}},
}


ON = {"use_kippa_direction_for_entries": True}


def test_default_policy_keeps_kippa_direction_context_only():
    p = tp.build_plan(copy.deepcopy(READOUT), None, cal=CAL,
                      policy={"use_kippa_direction_for_entries": False})
    assert p["decision"] == "NO TRADE"
    assert any("CONTEXT ONLY by owner policy" in r for r in p["reasons"])
    assert tp.load_policy()["use_kippa_direction_for_entries"] is False   # shipped default


def test_fresh_long_gives_idea_with_atr_stop_and_sizes():
    p = tp.build_plan(copy.deepcopy(READOUT), None, cal=CAL, policy=ON)
    assert p["decision"].startswith("TRADE IDEA")
    assert p["idea"]["stop_at_reference"] == 76.0           # 80 - 2*2.0
    dh = next(r for r in p["sizing"] if r["account"] == "ETF_DH_100K")
    # stop $400 + $3.88 = 403.88; 0.25*3500/403.88 = 2; gap engine caps at 1
    assert dh["contracts"] == 1 and dh["caps"]["risk_budget"] == 2
    assert "NO EDGE" in p["edge_verdict"] or "edge" in p["edge_verdict"].lower()
    assert any("journal.py add" in c for c in p["checklist"])


def test_stale_means_no_trade_even_with_direction():
    r = copy.deepcopy(READOUT)
    r["status"], r["staleness"] = "stale", {"stale": True, "reasons": ["market_sentiment 11d old"]}
    p = tp.build_plan(r, None, cal=CAL)
    assert p["decision"] == "NO TRADE" and "idea" not in p
    assert any("STALE" in x for x in p["reasons"])


def test_neutral_means_no_trade():
    r = copy.deepcopy(READOUT)
    r["composite"].update(composite=0.1, raw_gate="flat", label="neutral")
    p = tp.build_plan(r, None, cal=CAL)
    assert p["decision"] == "NO TRADE"
    assert any("gate" in x for x in p["reasons"])
    assert any("scratch" in x for x in p["requirements"])


def test_journal_headroom_shrinks_size_never_the_stop():
    js = {"ETF_DH_100K": {"room_to_floor": 3000.0, "dll_headroom_today": 300.0,
                          "as_of_session": "2026-11-30", "flags": [],
                          "weekly_trade": {"done_this_week": True}}}
    p = tp.build_plan(copy.deepcopy(READOUT), js, cal=CAL, policy=ON)
    dh = next(r for r in p["sizing"] if r["account"] == "ETF_DH_100K")
    assert dh["contracts"] == 0                    # $404 stop > 0.9*$300
    assert "NOT shrunk" in dh["note"]
    assert p["risk_reference"]["stop_points"] == 4.0


def test_all_zero_contracts_turns_into_no_trade():
    r = copy.deepcopy(READOUT)
    r["sizing"]["market_stats"]["atr14"] = 40.0    # $8,000 stop
    p = tp.build_plan(r, None, cal=CAL, policy=ON)
    assert p["decision"] == "NO TRADE"
    assert any("0 contracts" in x for x in p["reasons"])


def test_event_calendar_windows_and_unknowns():
    v = ec.upcoming({"wpsr": {"date": "2026-12-02", "source": "eia"}}, date(2026, 11, 28), 7, CAL)
    kinds = [e["kind"] for e in v["events"]]
    assert kinds == ["OPEC+", "WPSR"]              # FOMC 12-09 outside 7 days
    w = next(e for e in v["events"] if e["kind"] == "WPSR")
    assert w["blackout"] == "09:00–10:00 CT"       # 10:30 ET +-30 min, in CT
    assert next(e for e in v["events"] if e["kind"] == "OPEC+")["blackout"] == "whole day"
    assert any("STEO" in u for u in v["unknown"])  # never guessed
    v2 = ec.upcoming({}, date(2027, 1, 25), 7, CAL)
    assert any("no sourced events past" in u for u in v2["unknown"])


def test_markdown_renders():
    md = tp.to_markdown(tp.build_plan(copy.deepcopy(READOUT), None, cal=CAL, policy=ON))
    assert "## Checklist" in md and "Manual only" in md


def test_brief_one_command(monkeypatch, tmp_path):
    from src.cli import brief, plan as pcli, readout
    r = copy.deepcopy(READOUT)
    r.update(header="FRESH", exit_code=0)
    monkeypatch.setattr(readout, "build", lambda **kw: r)
    monkeypatch.setattr(readout, "to_markdown", lambda x: "READOUT\n")
    monkeypatch.setattr(pcli, "journal_status", lambda *a, **k: None)
    monkeypatch.setattr(brief, "DATA", tmp_path)
    monkeypatch.setattr(tp.event_calendar, "load", lambda *a, **k: CAL)
    monkeypatch.setattr(tp, "load_policy", lambda *a, **k: ON)
    out = tmp_path / "brief.md"
    code = brief.main(["--no-refresh", "--out-md", str(out)])
    assert code == 0
    text = out.read_text()
    assert "TRADE IDEA" in text and "No journal yet" in text and "READOUT" in text
