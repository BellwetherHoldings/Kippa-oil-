"""Readout JSON contract, --diff-previous and sourced-evidence display."""
import json
from datetime import date

from src.cli import readout as ro


def _prev(score=-0.05, label="neutral", inv=0.10, inv_asof="2026-11-20"):
    return {"at": "2026-11-21T12:00:00+00:00", "trigger": "readout",
            "composite": score, "label": label, "wti": 70.0,
            "components": {
                "inventory_surprise": {"signal": inv, "as_of": inv_asof,
                                       "confidence": 0.9, "effective_weight": 0.2},
                "price_momentum": {"signal": 0.0, "as_of": "2026-11-20",
                                   "confidence": 1.0, "effective_weight": 0.08}}}


def _comp(score=0.25, label="bullish", inv=-0.20, inv_asof="2026-11-27"):
    return {"composite_score": score, "label": label, "components": [
        {"component": "inventory_surprise", "signal": inv, "as_of": inv_asof,
         "confidence": 0.9, "effective_weight": 0.2},
        {"component": "price_momentum", "signal": 0.0, "as_of": "2026-11-20",
         "confidence": 1.0, "effective_weight": 0.08}]}


def test_diff_reports_composite_gate_and_component_changes():
    d = ro.diff_previous(_prev(), _comp(), cl_close=72.5)
    assert d["available"]
    assert d["composite"] == {"from": -0.05, "to": 0.25, "delta": 0.3}
    assert d["raw_gate"] == {"from": "flat", "to": "long"}
    assert d["label"] == {"from": "neutral", "to": "bullish"}
    assert d["wti"]["delta"] == 2.5
    inv = d["components"]["inventory_surprise"]
    assert inv["signal"]["delta"] == -0.3
    assert inv["as_of"] == {"from": "2026-11-20", "to": "2026-11-27"}
    assert "price_momentum" not in d["components"]   # unchanged -> omitted


def test_diff_added_removed_components():
    prev = _prev()
    prev["components"]["old_one"] = {"signal": 0.1}
    d = ro.diff_previous(prev, _comp())
    assert d["components"]["old_one"] == {"change": "removed"}
    assert "wti" not in d                              # no current close -> no wti diff


def test_diff_unavailable_without_previous_row_or_composite():
    assert ro.diff_previous(None, _comp())["available"] is False
    assert ro.diff_previous(_prev(), None)["available"] is False


def test_diff_markdown_section(monkeypatch, tmp_path):
    monkeypatch.setattr(ro, "SIGNAL_LOG", tmp_path / "none.jsonl")
    r = ro.build(do_refresh=False)
    r["diff"] = ro.diff_previous(_prev(), _comp())
    md = ro.to_markdown(r)
    assert "Changes since the previous signal_log row" in md
    assert "| inventory_surprise | signal | 0.1 | -0.2 |" in md
    assert "raw gate flat → long" in md
    assert "Newest dated source in the geo registry" in md


def test_error_path_writes_contract(tmp_path, monkeypatch):
    def boom(**_):
        raise RuntimeError("synthetic failure")
    monkeypatch.setattr(ro, "build", boom)
    out = tmp_path / "r.json"
    code = ro.main(["--no-refresh", "--out-json", str(out), "--out-md", str(tmp_path / "r.md")])
    assert code == ro.EXIT_ERROR == 1
    j = json.loads(out.read_text())
    assert j["status"] == "error" and j["exit_code"] == 1
    assert j["schema_version"] == ro.SCHEMA_VERSION


def test_sourced_evidence_from_live_registry():
    se = ro.sourced_evidence(date(2026, 11, 28))
    assert se["newest_sourced_date"] is not None
    hz = next(c for c in se["chokepoints"] if c["chokepoint"] == "strait_of_hormuz")
    assert hz["dated_source"] is True
    for e in se["events"]:
        # severity date is tracked separately and never newer than the sourced date
        if e["last_sourced"] and e["severity_last_assessed"]:
            assert e["severity_last_assessed"] <= e["last_sourced"]


def test_build_contract_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(ro, "SIGNAL_LOG", tmp_path / "none.jsonl")
    r = ro.build(do_refresh=False, diff=True)
    for k in ("schema_version", "status", "exit_code", "header", "staleness",
              "sourced_evidence", "diff", "composite", "sizing", "calendar"):
        assert k in r
    assert r["status"] in ("fresh", "stale")
    assert r["exit_code"] == (ro.EXIT_STALE if r["status"] == "stale" else ro.EXIT_FRESH)
    assert r["diff"]["available"] is False
