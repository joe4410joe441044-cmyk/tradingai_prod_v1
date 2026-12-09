"""Tests for the Development Command read-only foundation."""

import pytest

from backend.development_command import registry
from backend.development_command.api import router


def test_load_registry_has_required_sections():
    data = registry.load_registry()
    assert data["schemaVersion"] == "tradingai-development-command-registry/v1"
    assert isinstance(data["workstreams"], list)
    assert isinstance(data["integrations"], list)
    assert "knowledgeHub" in data
    assert "chatgptBridge" in data


def test_registry_production_not_claimed():
    data = registry.load_registry()
    # Production state must not be falsely claimed as verified.
    assert data.get("productionVerified") is False
    for w in data["workstreams"]:
        assert "productionStatus" in w


def test_build_overview_read_only():
    ov = registry.build_overview()
    assert ov["mode"] == "READ_ONLY"
    assert ov["counts"]["workstreams"] >= 1
    assert ov["counts"]["integrations"] >= 1
    assert ov["productionVerified"] is False
    assert set(ov["git"]) >= {"worktreeHead", "branch", "dirty"}


def test_api_router_is_read_only():
    methods = {m for r in router.routes for m in r.methods}
    # No mutation verbs allowed on this surface.
    assert not (methods & {"POST", "PUT", "PATCH", "DELETE"})


def test_overview_includes_evidence_and_timestamps():
    ov = registry.build_overview()
    assert "generatedAt" in ov
    # Every workstream carries a lastVerified timestamp and evidence provenance.
    for w in ov["workstreams"]:
        assert w.get("lastVerified")
    for i in ov["integrations"]:
        assert i.get("evidence")
        assert i.get("lastVerified")
