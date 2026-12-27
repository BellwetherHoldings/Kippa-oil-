"""Nothing may average across a composite-weights boundary.

On 2026-12-27 inventory_surprise moved from 26% to 13%. Recording that
boundary was not enough: data/signal_log.jsonl held 339 rows of one statistic
and then rows of another, and load_rows() handed back all of them. Any hit
rate, IC or P&L computed over that mixture describes a signal that never
existed.

So the shared reader REFUSES to pool. The guard lives at the choke point every
consumer already went through, rather than in each consumer — a rule each
caller has to remember is a rule that gets forgotten.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.engines.backtesting.signal_log import (MixedWeightRegimes, load_rows,
                                                load_rows_by_regime,
                                                latest_regime_rows,
                                                weight_regimes)

ROOT = Path(__file__).resolve().parents[1]


def _rows(*versions: str):
    return [{"at": f"2026-12-{10+i}T00:00:00+00:00", "composite": 0.1,
             "wti": 80.0, "weights_source": v}
            for i, v in enumerate(versions)]


# ------------------------------------------------------- the guard itself

def test_pooling_two_regimes_raises(monkeypatch, tmp_path):
    import src.engines.backtesting.signal_log as slog
    log = tmp_path / "signal_log.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in
                             _rows("config/weights.json v3",
                                   "config/weights.json v4")))
    monkeypatch.setattr(slog, "SIGNAL_LOG", log)
    with pytest.raises(MixedWeightRegimes) as e:
        slog.load_rows()
    msg = str(e.value)
    assert "v3" in msg and "v4" in msg
    assert "no signal that ever existed" in msg
    assert "load_rows_by_regime()" in msg, (
        "the error must name the correct alternative, not just refuse")


def test_a_single_regime_is_not_blocked(monkeypatch, tmp_path):
    """The guard protects against MIXING, not against a one-regime log. The
    first version conflated those and starved every caller."""
    import src.engines.backtesting.signal_log as slog
    log = tmp_path / "signal_log.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in
                             _rows("config/weights.json v4",
                                   "config/weights.json v4")))
    monkeypatch.setattr(slog, "SIGNAL_LOG", log)
    assert len(slog.load_rows()) == 2


def test_an_unlabelled_log_is_not_blocked(monkeypatch, tmp_path):
    """Rows predating version labelling are one regime, not a mixture."""
    import src.engines.backtesting.signal_log as slog
    log = tmp_path / "signal_log.jsonl"
    log.write_text(json.dumps({"at": "2026-01-01T00:00:00+00:00",
                               "composite": 0.1, "wti": 80.0}))
    monkeypatch.setattr(slog, "SIGNAL_LOG", log)
    assert len(slog.load_rows()) == 1
    ver, rows = slog.latest_regime_rows()
    assert ver == "<unrecorded>" and len(rows) == 1


def test_inspection_is_still_possible_but_must_be_asked_for(monkeypatch, tmp_path):
    import src.engines.backtesting.signal_log as slog
    log = tmp_path / "signal_log.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in
                             _rows("config/weights.json v3",
                                   "config/weights.json v4")))
    monkeypatch.setattr(slog, "SIGNAL_LOG", log)
    assert len(slog.load_rows(allow_mixed_weights=True)) == 2


# ------------------------------------------------- the correct alternatives

def test_rows_can_be_analysed_per_regime():
    grouped = load_rows_by_regime()
    assert grouped
    for ver, rows in grouped.items():
        assert all(str(r.get("weights_source") or "<unrecorded>") == ver
                   for r in rows)


def test_the_current_regime_is_the_default_for_statistics():
    from src.engines.scoring.composite_signal import _load_weights
    _, current = _load_weights()
    ver, rows = latest_regime_rows()
    assert ver == str(current), (
        "a performance statistic must describe the signal as it exists NOW")
    assert all(r.get("weights_source") == ver for r in rows)


def test_an_empty_current_regime_returns_nothing_not_the_previous_one(
        monkeypatch, tmp_path):
    """Returning the previous regime's rows would be the whole defect in one
    line: they do not describe the signal as it exists now."""
    import src.engines.backtesting.signal_log as slog
    log = tmp_path / "signal_log.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in
                             _rows("config/weights.json v2",
                                   "config/weights.json v3")))
    monkeypatch.setattr(slog, "SIGNAL_LOG", log)
    import src.engines.scoring.composite_signal as cs
    monkeypatch.setattr(cs, "_load_weights",
                        lambda: ({}, "config/weights.json v9"))
    ver, rows = slog.latest_regime_rows()
    assert ver == "config/weights.json v9" and rows == []


# --------------------------------------------- the consumer was corrected

def test_the_sim_ledger_uses_the_current_regime_only():
    src = (ROOT / "src" / "engines" / "backtesting" / "sim_ledger.py").read_text()
    assert "latest_regime_rows()" in src
    assert "rows = [r for r in load_rows()" not in src, (
        "the sim ledger is pooling again")


def test_every_live_row_carries_a_weights_source():
    """The mechanism the guard depends on. A row without one cannot be placed
    in a regime, so it must not become the normal case."""
    log = ROOT / "data" / "signal_log.jsonl"
    if not log.exists():
        pytest.skip("signal log absent")
    rows = [json.loads(l) for l in log.read_text().splitlines() if l.strip()]
    unlabelled = [r for r in rows if not r.get("weights_source")]
    assert not unlabelled, f"{len(unlabelled)} logged rows have no weights_source"


def test_the_regime_counts_are_reportable():
    log = ROOT / "data" / "signal_log.jsonl"
    if not log.exists():
        pytest.skip("signal log absent")
    rows = load_rows(allow_mixed_weights=True)
    regimes = weight_regimes(rows)
    assert sum(regimes.values()) == len(rows)


def test_signal_capture_is_a_workflow_step():
    """Without it, nothing feeds the signal log under the current weighting
    and sim_ledger fails forever. The capture lived only in the watch LOOP,
    which nothing runs — the mirror of the failure the runner's own comment
    records: 'a signal log that is captured but never simulated tells you
    nothing.'"""
    import json as _json
    from src.engines.automation.runner import STEPS
    assert "capture_signal" in STEPS
    wf = _json.loads((ROOT / "config" / "workflows.json").read_text())["workflows"]
    for name in ("watch_cycle", "daily_validation"):
        steps = wf[name]["steps"]
        assert "capture_signal" in steps, f"{name} never captures a signal row"
    dv = wf["daily_validation"]["steps"]
    assert dv.index("capture_signal") < dv.index("sim_ledger"), (
        "capture must precede the simulation that consumes it")


def test_the_ledger_only_used_current_regime_rows():
    import json as _json
    p = ROOT / "data" / "sim_trades.json"
    if not p.exists():
        pytest.skip("sim ledger artifact absent")
    used = _json.loads(p.read_text())["data"]["signal_rows_used"]
    _, current = latest_regime_rows()
    assert used <= len(current), (
        f"the ledger used {used} rows but only {len(current)} exist under the "
        f"current weighting — it is reaching across the boundary")


# ---------------------------------------------------------------------------
# History must accumulate, not be replaced by the latest snapshot
# ---------------------------------------------------------------------------

def test_a_short_cftc_fetch_cannot_destroy_accumulated_history(tmp_path,
                                                               monkeypatch):
    """data/cftc_positioning.csv went from 156 weeks starting 2024-01-09 to 60
    starting 2025-09-02 — losing the most recent two months AND the oldest
    year — because the writer put one fetch straight over the file. Meanwhile
    market_sentiment.json still advertised 156 rows, so the loss was invisible
    from the artifact.

    Doc 001 invariant 6: historical information must remain preserved.
    """
    import pandas as pd
    import src.intelligence.market_sentiment.engine as ms

    csv = tmp_path / "cftc_positioning.csv"
    monkeypatch.setattr(ms, "HISTORY_CSV", csv)

    def frame(dates):
        return pd.DataFrame({
            "date": pd.to_datetime(dates),
            "net_noncomm": range(len(dates)),
            "net_pct_oi": [0.01] * len(dates),
            "open_interest_all": [1_000_000] * len(dates),
            "noncomm_positions_long_all": [10] * len(dates),
            "noncomm_positions_short_all": [5] * len(dates),
        })

    full = [f"2026-{m:02d}-01" for m in range(1, 13)]
    assert ms._write_history(frame(full)) == 12

    # a later run returns only three recent weeks
    short = ["2026-10-01", "2026-11-01", "2026-12-01"]
    rows = ms._write_history(frame(short))
    assert rows == 12, f"history shrank to {rows} — the old rows were lost"

    kept = pd.read_csv(csv)
    assert len(kept) == 12
    assert str(kept["date"].min())[:10] == "2026-01-01", (
        "the oldest row was dropped by a short fetch")


def test_an_unreadable_history_file_is_not_overwritten(tmp_path, monkeypatch):
    """A file we cannot parse is not a licence to delete it."""
    import pandas as pd
    import src.intelligence.market_sentiment.engine as ms
    csv = tmp_path / "cftc_positioning.csv"
    csv.write_text("this is not a csv\x00\x01")
    monkeypatch.setattr(ms, "HISTORY_CSV", csv)
    df = pd.DataFrame({
        "date": pd.to_datetime(["2026-12-01"]), "net_noncomm": [1],
        "net_pct_oi": [0.01], "open_interest_all": [1],
        "noncomm_positions_long_all": [1],
        "noncomm_positions_short_all": [1]})
    before = csv.read_bytes()
    assert ms._write_history(df) is None
    assert csv.read_bytes() == before, "an unparseable history file was clobbered"
