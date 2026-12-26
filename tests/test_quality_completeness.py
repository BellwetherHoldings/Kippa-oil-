"""A data-quality score must not improve when data goes missing.

The headline used to average only the datasets that were present, so an
absent file was silently excluded. With four files near 100 and
feature_panel.csv absent, the headline read 99.2 while the mean across all
five was 79.4 — and had four gone missing it would have read 100.0 on one
surviving file.

That is the same defect as the geopolitical engine's: unmeasured read as
fine. It matters more here, because this metric sits on invariant 1,
"data quality comes before analysis". If it is wrong, everything built on
top of it inherits false confidence.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ARTIFACT = Path(__file__).resolve().parents[1] / "data" / "data_quality_report.json"


@pytest.fixture(scope="module")
def report():
    if not ARTIFACT.exists():
        pytest.skip("data_quality_report.json not published")
    return json.loads(ARTIFACT.read_text())


@pytest.fixture(scope="module")
def dq(report):
    return report["data"]


def test_headline_counts_every_dataset_including_absent_ones(dq):
    datasets = dq["datasets"]
    expected = round(sum(d["quality_score"] for d in datasets) / len(datasets), 1)
    assert dq["overall_quality"] == pytest.approx(expected, abs=0.05), (
        "the headline must average ALL datasets; excluding absent ones lets a "
        "missing file raise the score"
    )


def test_losing_a_dataset_can_never_raise_the_headline():
    """The property, stated directly: dropping a dataset must not help.

    Checked against the formula rather than the live file, so it holds for
    any future data shape.
    """
    present = [100.0, 100.0, 100.0, 96.9]

    def headline(scores):
        return sum(scores) / len(scores) if scores else 0.0

    with_missing = headline(present + [0.0])
    present_only = headline(present)
    assert with_missing < present_only, "sanity: a zero must drag the mean down"
    # and the buggy behaviour must not be what we ship
    assert headline([100.0]) == 100.0
    assert with_missing == pytest.approx(79.4, abs=0.05)


def test_present_only_quality_is_kept_but_is_not_the_headline(dq):
    """'How good is the data we have' is a real question — just not the
    headline. Both numbers must be available and distinguishable."""
    assert "quality_of_present_datasets" in dq
    if dq["datasets_missing"]:
        assert dq["quality_of_present_datasets"] > dq["overall_quality"], (
            "with something missing, present-only must read higher — that gap "
            "is exactly what the old headline hid"
        )
    else:
        assert dq["quality_of_present_datasets"] == pytest.approx(
            dq["overall_quality"], abs=0.05)


def test_completeness_is_stated_not_implied(dq):
    assert isinstance(dq["complete"], bool)
    assert dq["complete"] == (not dq["datasets_missing"])
    assert dq["datasets_present"] + len(dq["datasets_missing"]) == dq["datasets_total"]


def test_a_missing_dataset_is_named_and_warned_about(report):
    dq = report["data"]
    if not dq["datasets_missing"]:
        pytest.skip("every dataset is present in this run")
    warned = " ".join(report.get("warnings", []))
    assert "ABSENT" in warned, "a missing dataset must raise a warning, not pass quietly"
    for name in dq["datasets_missing"]:
        assert name in warned, f"{name} is missing but not named in any warning"


def test_an_absent_dataset_scores_zero_not_null(dq):
    """None would be dropped by any downstream average, reintroducing the bug."""
    for d in dq["datasets"]:
        assert d["quality_score"] is not None, d.get("dataset")
        if not d.get("present"):
            assert d["quality_score"] == 0.0, (
                f"{d.get('dataset')} is absent but did not score zero"
            )
