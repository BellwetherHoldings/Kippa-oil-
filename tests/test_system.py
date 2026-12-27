"""Tests for the doc-level engine registry and the engines added last."""

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import importlib

from src.engines.base import Engine
from src.engines.registry import (
    EXECUTION_ORDER,
    REGISTRY,
    EngineRegistryEngine,
)


# ---------------------------------------------------------------------------
# Registry: all 22 docs, importable, lifecycle-compliant
# ---------------------------------------------------------------------------

def test_the_registry_covers_every_architecture_document():
    """Derived from the docs on disk, not a literal range.

    This asserted range(1, 23) — exactly 001..022 — so a 23rd document could
    not make it fail, and a document with no engine could not either. That is
    how docs/023 Macroeconomic was absent for months while its engine ran and
    fed 12.95% of the composite.
    """
    from pathlib import Path as _P
    docs_dir = _P(__file__).resolve().parents[1] / "docs"
    on_disk = sorted(f.name[:3] for f in docs_dir.glob("[0-9][0-9][0-9]_*.md"))
    registered = sorted(e["doc"] for e in REGISTRY)
    assert registered == on_disk, (
        f"registry and docs/ disagree — only in docs: "
        f"{sorted(set(on_disk) - set(registered))}; only in registry: "
        f"{sorted(set(registered) - set(on_disk))}")


def test_every_registered_engine_is_importable_and_compliant():
    for entry in REGISTRY:
        module = importlib.import_module(entry["module"])
        cls = getattr(module, entry["cls"])
        assert issubclass(cls, Engine), entry["cls"]
        assert cls.output_name == entry["artifact"], entry["cls"]


def test_execution_order_is_a_permutation_of_the_registry():
    assert sorted(EXECUTION_ORDER) == sorted(e["doc"] for e in REGISTRY)


def test_dependencies_precede_consumers():
    order = {doc: i for i, doc in enumerate(EXECUTION_ORDER)}
    assert order["004"] < order["006"]      # data quality before scoring
    assert order["006"] < order["007"]      # composite before risk
    assert order["007"] < order["009"]      # risk before strategy
    assert order["001"] == len(order) - 1   # invariants audit runs last


def test_registry_engine_reports_full_coverage():
    result = EngineRegistryEngine().run()
    assert result.ok
    # Derived, not a literal. "22/22" could never fail: a doc with no engine
    # was simply absent from REGISTRY, so numerator and denominator fell
    # together and the count stayed green. That is how docs/023 Macroeconomic
    # went missing while its engine shipped and fed the composite.
    from src.engines.registry import REGISTRY
    n = len(REGISTRY)
    assert result.data["docs_covered"] == f"{n}/{n}"
    assert n >= 23, "an engine registration was dropped"
    assert any(r["doc"] == "023" for r in REGISTRY), (
        "the macroeconomic engine must be registered; it feeds the composite")
    assert all(r["lifecycle_compliant"] for r in result.data["engines"])


# ---------------------------------------------------------------------------
# Doc-level engines (offline behaviors)
# ---------------------------------------------------------------------------

def test_repo_architecture_engine_passes_on_this_repo():
    from src.monitoring.repo_architecture import RepoArchitectureEngine
    result = RepoArchitectureEngine().run()
    assert result.ok
    assert result.data["compliant"], result.data["issues"]
    from src.monitoring.repo_architecture import EXPECTED_DOCS
    assert result.data["architecture_documents"] == \
        f"{EXPECTED_DOCS}/{EXPECTED_DOCS}"


def test_roadmap_engine_validates_statuses(tmp_path, monkeypatch):
    import src.engines.strategy.roadmap as roadmap_mod
    bad = tmp_path / "roadmap.json"
    bad.write_text('{"items": [{"id": "x", "title": "x", '
                   '"status": "someday"}]}')
    monkeypatch.setattr(roadmap_mod, "ROADMAP_PATH", bad)
    result = roadmap_mod.RoadmapEngine().run()
    assert not result.ok
    assert "Invalid statuses" in result.error


def test_roadmap_blocked_items_name_their_blocker():
    import json
    items = json.loads(
        (REPO_ROOT / "config" / "roadmap.json").read_text())["items"]
    for i in items:
        if i["status"] == "blocked":
            assert i.get("unblocked_by"), f"{i['id']} blocked without cause"


def test_cli_status_counts_real_commands():
    from src.cli.oil import COMMANDS
    from src.cli.status import CLIStatusEngine
    result = CLIStatusEngine().run()
    assert result.ok
    assert result.data["commands"] == len(COMMANDS)


def test_api_status_reads_route_table(monkeypatch):
    monkeypatch.setenv("PLATFORM_API_KEYS", "k1")
    from src.api.app import RESOURCES
    from src.api.status import APIStatusEngine
    result = APIStatusEngine().run()
    assert result.ok
    assert result.data["resources_served"] == len(RESOURCES)
    assert "/api/v1/health" in result.data["routes"]


def test_every_registered_artifact_is_api_reachable():
    from src.api.app import RESOURCES
    served = set(RESOURCES.values())
    for entry in REGISTRY:
        assert entry["artifact"] in served, (
            f"doc {entry['doc']} artifact '{entry['artifact']}' "
            f"is not exposed by the API")


def test_deployment_readiness_gates(monkeypatch):
    from src.deployment.engine import DeploymentReadinessEngine
    result = DeploymentReadinessEngine().run()
    assert result.ok
    gate_names = {g["gate"] for g in result.data["gates"]}
    assert {"security_audit", "data_tier_writable",
            "config/environments.json"} <= gate_names
