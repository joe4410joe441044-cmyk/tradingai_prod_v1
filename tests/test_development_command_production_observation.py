from datetime import datetime, timedelta, timezone
import hashlib
import json

from backend.development_command import api, production_observation as po


def release_fixture(tmp_path):
    backend = tmp_path / "dc-backend" / "app"
    frontend = tmp_path / "dc-frontend" / "frontend-dist"
    module = backend / "backend/development_command/production_observation.py"
    asset = frontend / "assets/index-tested.js"
    for path in (module, asset):
        path.parent.mkdir(parents=True)
        path.write_bytes(b"fixture")
    (frontend / "index.html").write_text('<script src="/assets/index-tested.js"></script>')
    record = {
        "backend_commit": "a" * 40,
        "frontend_build_id": asset.name,
        "backend_observation_sha256": hashlib.sha256(module.read_bytes()).hexdigest(),
        "frontend_asset_sha256": hashlib.sha256(asset.read_bytes()).hexdigest(),
        "internal_path": "/private/credential",
    }
    (backend / "dc-production-observation.json").write_text(json.dumps(record))
    return backend, frontend, record


def test_overview_retains_registry_declaration_and_reports_deployment(tmp_path, monkeypatch):
    backend, frontend, _ = release_fixture(tmp_path)
    evidence = po.observe(backend, backend, frontend, "ACTIVE")
    monkeypatch.setattr(po, "production_observation", lambda: evidence)
    monkeypatch.setattr(api, "get_task_controller", lambda: type("Controller", (), {
        "store": type("Store", (), {"count_by_status": lambda self: {}})(),
    })())
    overview = api.overview()
    dc = overview["productionObservation"]["workstreams"][0]
    assert overview["productionVerified"] is False
    assert dc["declared_status"] == "NOT_DEPLOYED"
    assert dc["deployment_observation"] == {
        "status": "DEPLOYED", "backend": "DEPLOYED", "frontend": "DEPLOYED",
    }
    assert dc["runtime_observation"]["status"] == "HEALTHY"
    assert dc["verification_evidence"]["status"] == "PENDING"
    assert dc["operator_acceptance"]["status"] == "PENDING"
    assert "/private/credential" not in json.dumps(overview)
    assert str(tmp_path) not in json.dumps(overview)
    assert overview["knowledgeHub"]["store"] == "CONFIGURED"


def test_missing_frontend_does_not_erase_backend_evidence(tmp_path):
    backend, _, _ = release_fixture(tmp_path)
    observation = po.observe(backend, backend, tmp_path / "missing", "ACTIVE")
    dc = observation["workstreams"][0]
    assert dc["deployment_observation"] == {
        "status": "UNKNOWN", "backend": "DEPLOYED", "frontend": "UNKNOWN",
    }
    assert dc["verification_evidence"]["status"] == "UNKNOWN"


def test_inactive_release_does_not_claim_deployment(tmp_path):
    backend, frontend, _ = release_fixture(tmp_path)
    observation = po.observe(backend, tmp_path / "missing", frontend, "ACTIVE")
    dc = observation["workstreams"][0]
    assert dc["deployment_observation"]["status"] == "UNKNOWN"
    assert dc["runtime_observation"]["status"] == "UNKNOWN"
    assert dc["operator_acceptance"]["status"] == "NOT_PERFORMED"


def test_old_verification_is_stale_and_operator_acceptance_remains_pending(tmp_path):
    backend, frontend, record = release_fixture(tmp_path)
    record["api_verification"] = "PASS"
    record["last_verified_at"] = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    (backend / "dc-production-observation.json").write_text(json.dumps(record))
    dc = po.observe(backend, backend, frontend, "ACTIVE")["workstreams"][0]
    assert dc["verification_evidence"]["status"] == "PENDING"
    assert dc["verification_evidence"]["freshness"] == "STALE"
    assert dc["operator_acceptance"]["status"] == "PENDING"
