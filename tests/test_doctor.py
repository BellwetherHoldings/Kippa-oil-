"""`oil system doctor` exists because the same question kept being unanswerable.

A terminal kept showing warnings from code that had already been fixed, and
from the outside every cause looks identical: the pull landed in a different
folder, the running server still holds the code it loaded at startup, the
data fetch is failing, or the artifact on disk is simply old. Several rounds
of guessing followed. This command answers all of them at once.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run() -> str:
    r = subprocess.run([sys.executable, "src/cli/oil.py", "system", "doctor"],
                       cwd=ROOT, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-500:]
    return r.stdout


def test_it_runs_and_covers_every_cause_of_a_stale_screen():
    out = _run()
    for section in ("Which copy of the code is this?",
                    "Which composite weights?",
                    "Is a terminal server running?",
                    "Data files",
                    "What the screen is reading right now"):
        assert section in out, f"missing section: {section}"


def test_it_names_the_folder_branch_and_commit():
    """The 'you pulled in a different directory' case."""
    out = _run()
    assert str(ROOT) in out
    assert "branch" in out and "commit" in out


def test_it_warns_that_a_running_server_does_not_see_a_pull():
    """Python loads the code once at startup; this caught people out."""
    src = (ROOT / "src" / "cli" / "doctor.py").read_text()
    assert "DOES NOT PICK UP A git pull" in src


def test_it_detects_an_artifact_produced_by_older_weights():
    """The screen reads the published artifact, so stale code leaves a stale
    result on screen long after the code is fixed."""
    src = (ROOT / "src" / "cli" / "doctor.py").read_text()
    assert "MISMATCH" in src and "weights_source" in src


def test_it_lists_the_gitignored_data_files_individually():
    out = _run()
    for name in ("wti_prices.csv", "crude_inventories.csv",
                 "inventory_surprise.csv"):
        assert name in out


def test_it_only_reads():
    """A diagnostic that changes state cannot be trusted to describe it.

    Checked against the parsed source, not a substring sweep: the first
    version of this test flagged subprocess.run (how it reads git) and the
    words "git pull" in its own help text. Both were false alarms, and a
    test that cries wolf gets deleted rather than fixed.
    """
    import ast
    tree = ast.parse((ROOT / "src" / "cli" / "doctor.py").read_text())

    # Only names that can change state. "get"/"post" are NOT here: they match
    # dict.get on every JSON read, and network access is covered precisely by
    # the import check below instead.
    WRITES = {"write_text", "write_bytes", "unlink", "mkdir", "rmdir",
              "publish", "urlopen"}
    offenders = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
        if name not in WRITES:
            continue
        # subprocess.run is how it reads git; str.replace is not a file move
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) \
                and f.value.id in {"subprocess", "sys"}:
            continue
        offenders.append(name)
    assert not offenders, f"doctor performs state-changing calls: {offenders}"

    # and it must not import anything that fetches
    imported = {n.names[0].name.split(".")[0]
                for n in ast.walk(tree)
                if isinstance(n, (ast.Import, ast.ImportFrom)) and n.names}
    assert "requests" not in imported and "urllib" not in imported


def test_it_is_registered_in_the_cli():
    src = (ROOT / "src" / "cli" / "oil.py").read_text()
    assert '("system", "doctor")' in src


def test_update_detects_a_failed_pull_instead_of_announcing_success():
    """`git pull` prints "Updating a..b" to STDOUT and then aborts to STDERR.
    Reading stdout alone made this command report a successful update while
    the checkout stayed on the old commit and the old weights — the exact
    failure it exists to fix, reported as a success."""
    src = (ROOT / "src" / "cli" / "doctor.py").read_text()
    assert "returncode" in src
    assert "PULL FAILED" in src
    assert "raise SystemExit(1)" in src, "a failed update must exit non-zero"


def test_update_only_discards_runtime_data_and_says_so():
    """signal_log.jsonl and artifact_history.csv are regenerated within
    minutes. Anything else is the user's work and must not be touched."""
    src = (ROOT / "src" / "cli" / "doctor.py").read_text()
    assert 'runtime = ["data/signal_log.jsonl", "data/artifact_history.csv"]' in src
    assert "will be DISCARDED" in src
    assert "not runtime data files, so they were not" in src


def test_update_warns_that_a_running_server_needs_restarting():
    src = (ROOT / "src" / "cli" / "doctor.py").read_text()
    assert "does not reload" in src and "CODE CHANGED" in src


def test_update_is_registered():
    src = (ROOT / "src" / "cli" / "oil.py").read_text()
    assert '("system", "update")' in src


def test_signal_run_derives_its_inputs_before_judging_their_quality():
    """On a first clean run data quality reported 59.3/100 on a perfectly
    healthy fetch, because inventory_surprise.csv and feature_panel.csv are
    DERIVED from the raw pulls and had not been built yet when the quality
    check looked. It corrected itself on the second run, which is why it was
    invisible on a machine that had already run once."""
    src = (ROOT / "src" / "cli" / "oil.py").read_text()
    assert "_derive_inputs()" in src
    i_derive = src.index("_derive_inputs()     #")
    i_quality = src.index("_data_quality()      #")
    assert i_derive < i_quality, "quality is judged before the data is built"


def test_the_feature_panel_is_actually_written_not_just_computed():
    """build_weekly_panel() RETURNS the frame and only writes the CSV under
    its own __main__, so calling it left the file missing and scored 0.0."""
    src = (ROOT / "src" / "cli" / "oil.py").read_text()
    assert 'panel.to_csv(DATA_DIR / "feature_panel.csv"' in src


def test_system_run_also_derives_the_feature_panel():
    """`signal run` built it; `system run` did not, so a machine where it had
    never been written scored the Data Layer 78.7/100 and blamed a file that
    nothing in that path creates. Two entry points disagreeing about what a
    complete run is — the same shape as the other ordering defects."""
    src = (ROOT / "src" / "engines" / "registry.py").read_text()
    assert "_ensure_derived_inputs()" in src
    i_derive = src.index("    _ensure_derived_inputs()")
    i_def = src.index("def run_full_system")
    assert i_derive > i_def, "derivation must be inside run_full_system"
    assert "if panel.exists():" in src, (
        "it must only fill gaps, never overwrite a good panel")
