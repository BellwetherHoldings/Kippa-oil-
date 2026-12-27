"""The historical record must accumulate, survive, and not lie about itself.

Roadmap item `artifact-history`. It exists because of a measured failure: on
2026-12-27 a geopolitical feature could not be added to the price forecast,
having 21 distinct days and 3 distinct values to estimate from. The engines had
been publishing a headline every run for months and nothing kept it.

The two properties that make or break this:

  IT MUST SURVIVE THE CONTAINER. data/*.csv is gitignored, and this repo runs
  in ephemeral containers. Left ignored, the file would be rebuilt from zero
  every session and the feature would do nothing at all. A narrow .gitignore
  exception covers this one file.

  IT MUST KEEP BOTH TIMESTAMPS. `captured_at` is when the platform knew the
  value; `as_of` is when the thing was measured. Only the first may condition
  a forecast. Collapsing them is the lookahead error that produced a false
  inventory edge of -0.13 in this repository.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

import src.data.artifact_history as ah

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------- it must survive the repo

def test_the_history_file_is_not_gitignored():
    """Without this the whole feature is inert."""
    import subprocess
    r = subprocess.run(
        ["git", "check-ignore", "-q", "data/artifact_history.csv"],
        cwd=ROOT, capture_output=True)
    assert r.returncode != 0, (
        "data/artifact_history.csv is ignored; it would be rebuilt from zero "
        "every container and never accumulate")


def test_the_exception_is_narrow():
    """Other CSVs are caches that can be refetched; they stay ignored."""
    import subprocess
    for f in ("data/wti_prices.csv", "data/cftc_positioning.csv",
              "data/feature_panel.csv"):
        r = subprocess.run(["git", "check-ignore", "-q", f],
                           cwd=ROOT, capture_output=True)
        assert r.returncode == 0, f"{f} should still be ignored"


# ------------------------------------------------------- both timestamps

def test_both_timestamps_are_stored():
    assert "captured_at" in ah.FIELDS and "as_of" in ah.FIELDS


def test_a_measurement_is_never_dated_after_it_was_known():
    """as_of <= captured_at always. A violation means a measurement date was
    invented, or the two columns were swapped."""
    p = ROOT / "data" / "artifact_history.csv"
    if not p.exists():
        pytest.skip("no history yet")
    with p.open(newline="") as fh:
        for r in csv.DictReader(fh):
            if r["as_of"]:
                assert r["as_of"][:10] <= r["captured_at"][:10], r


def test_an_unknown_measurement_date_is_left_blank_not_guessed():
    """Seeded geopolitical rows whose log entry carried no evidence date have
    an empty as_of. Blank is the honest value; captured_at would be a lie."""
    p = ROOT / "data" / "artifact_history.csv"
    if not p.exists():
        pytest.skip("no history yet")
    with p.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        assert r["as_of"] == "" or len(r["as_of"]) >= 10, r


# ------------------------------------------------------------ de-duplication

def test_repeated_capture_in_one_day_does_not_duplicate(tmp_path, monkeypatch):
    """The terminal refreshes every 30 minutes. 48 identical rows a day is
    noise, not history."""
    monkeypatch.setattr(ah, "DATA_DIR", tmp_path)
    monkeypatch.setattr(ah, "HISTORY_CSV", tmp_path / "artifact_history.csv")
    (tmp_path / "composite_signal.json").write_text(json.dumps(
        {"status": "success",
         "data": {"as_of": "2026-12-27", "composite_score": -0.125}}))
    first = ah.capture(now="2026-12-27T09:00:00+00:00")
    second = ah.capture(now="2026-12-27T09:30:00+00:00")
    third = ah.capture(now="2026-12-27T23:00:00+00:00")
    assert first["rows_added"] == 1
    assert second["rows_added"] == 0 and third["rows_added"] == 0


def test_a_changed_value_on_the_same_day_is_kept(tmp_path, monkeypatch):
    """De-duplication must not swallow a real move."""
    monkeypatch.setattr(ah, "DATA_DIR", tmp_path)
    monkeypatch.setattr(ah, "HISTORY_CSV", tmp_path / "artifact_history.csv")
    art = tmp_path / "composite_signal.json"
    art.write_text(json.dumps({"status": "success", "data": {
        "as_of": "2026-12-27", "composite_score": -0.125}}))
    ah.capture(now="2026-12-27T09:00:00+00:00")
    art.write_text(json.dumps({"status": "success", "data": {
        "as_of": "2026-12-27", "composite_score": -0.200}}))
    assert ah.capture(now="2026-12-27T15:00:00+00:00")["rows_added"] == 1


def test_a_failed_engine_is_not_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(ah, "DATA_DIR", tmp_path)
    monkeypatch.setattr(ah, "HISTORY_CSV", tmp_path / "artifact_history.csv")
    (tmp_path / "composite_signal.json").write_text(json.dumps(
        {"status": "failed", "data": {"as_of": "2026-12-27",
                                      "composite_score": -0.125}}))
    assert ah.capture(now="2026-12-27T09:00:00+00:00")["rows_added"] == 0


# ------------------------------------------- it must never break a workflow

def test_capture_cannot_raise_on_a_write_failure(tmp_path, monkeypatch):
    """Losing a day of history is small. Failing the run that produced the
    day's signal is not. The docstring promises this; it must hold."""
    monkeypatch.setattr(ah, "DATA_DIR", tmp_path)
    monkeypatch.setattr(ah, "HISTORY_CSV", tmp_path / "artifact_history.csv")
    (tmp_path / "composite_signal.json").write_text(json.dumps(
        {"status": "success",
         "data": {"as_of": "2026-12-27", "composite_score": -0.1}}))
    monkeypatch.setattr(ah, "_write", lambda rows: (_ for _ in ()).throw(
        OSError("no space left on device")))
    out = ah.capture(now="2026-12-27T09:00:00+00:00")
    assert out["rows_added"] == 0 and "no space left" in out["write_error"]


def test_the_workflow_step_is_registered_and_runs_last():
    from src.engines.automation.runner import STEPS
    assert "capture_history" in STEPS
    wf = json.loads((ROOT / "config" / "workflows.json").read_text())["workflows"]
    for name, spec in wf.items():
        if "capture_history" in spec["steps"]:
            assert spec["steps"][-1] == "capture_history", (
                f"{name}: capture must run last or it stores the previous "
                f"cycle's numbers")


def test_every_mapped_artifact_actually_exists():
    """A typo in the mapping silently drops a series forever."""
    missing = [s for s in ah.SERIES if not (ROOT / "data" / f"{s}.json").exists()]
    assert not missing, f"mapped but absent: {missing} — check the filenames"


# -------------------------------------------------------------- the view

def test_the_view_reports_the_shortfall_honestly():
    from src.api import views
    v = views.get("history")
    assert v is not None
    d = v.safe_detail()
    assert d.health == "ok", d.message
    joined = " ".join(d.notes)
    assert "not be usable for years" in joined or "more days" in joined, (
        "the view must state how far short the record is, not imply progress")
    # a series with one distinct value must be called out, not counted as data
    for m in d.metrics:
        if "1 distinct" in m.units:
            assert "carries no information" in m.context


def test_the_weights_version_is_recorded_alongside_the_composite():
    """The composite is a DIFFERENT STATISTIC either side of a weights change.
    Without the version in the series, a future modeller would pool v3 and v4
    rows into one undifferentiated history — exactly what this file exists to
    prevent, happening inside this file."""
    s = ah.summary()
    assert "composite_weights_version" in s, (
        "composite_score is being accumulated with no record of which weights "
        "produced it")
    cov = s["composite_weights_version"]
    assert cov["distinct_days"] >= s["composite_score"]["distinct_days"] - 1, (
        "the version series must cover the composite series, or part of the "
        "history cannot be segmented")


def test_the_version_is_read_from_the_log_not_assumed():
    """signal_log.jsonl records weights_source on every row, so the historical
    regime is read. Defaulting it to the current version would have labelled
    v3 rows as v4."""
    src = (ROOT / "src" / "data" / "artifact_history.py").read_text()
    assert '"weights_source": "composite_weights_version"' in src
    import csv
    p = ROOT / "data" / "artifact_history.csv"
    if not p.exists():
        pytest.skip("no history yet")
    with p.open(newline="") as fh:
        vals = {r["value"] for r in csv.DictReader(fh)
                if r["series"] == "composite_weights_version"}
    assert len(vals) >= 2, (
        f"only versions {vals} recorded; the v3->v4 boundary should be visible "
        f"in the history")
