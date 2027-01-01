import httpx
import pytest
from config import settings
from services.ats_service import ats_service
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, MagicMock
from main import app
from database import get_db

client = TestClient(app)

@pytest.fixture
def settings_client():
    mock_db = AsyncMock()
    mock_res = MagicMock()
    mock_res.scalars.return_value.first.return_value = None
    mock_db.execute.return_value = mock_res

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_get_settings(settings_client, monkeypatch):
    monkeypatch.setattr(settings, "github_pat", "   ")
    monkeypatch.setattr(settings, "gemini_api_key", "synthetic-test-key")
    monkeypatch.setattr(ats_service, "_load_companies", lambda: [
        {"name": "Example", "ats": "greenhouse", "board_token": "example"},
        {"name": "Other", "ats": "ashby", "board_token": "other"},
    ])
    response = settings_client.get("/api/settings")
    assert response.status_code == 200
    data = response.json()
    assert len(data["target_roles"]) > 0
    assert data["n8n_status"]["connected"] is None
    assert data["n8n_status"]["active_workflows"] is None
    assert data["sync_schedule"]["nightly_github_sync"]["cron"] == "0 2 * * *"
    assert all(item["enabled"] is None for item in data["sync_schedule"].values())
    assert data["job_board_names"] == ["Example", "Other"]
    assert data["github_pat_set"] is False
    assert data["gemini_key_set"] is True
    assert "synthetic-test-key" not in response.text


def test_no_configured_boards_is_distinct_from_unreadable_registry(settings_client, monkeypatch):
    monkeypatch.setattr(ats_service, "_load_companies", lambda: [])
    assert settings_client.get("/api/settings").json()["job_board_names"] == []

    def unavailable():
        raise OSError("registry missing")

    monkeypatch.setattr(ats_service, "_load_companies", unavailable)
    response = settings_client.get("/api/settings")
    assert response.status_code == 200
    assert response.json()["job_board_names"] is None


def test_reset_system_data():
    mock_db = AsyncMock()
    mock_del_res = MagicMock()
    mock_del_res.rowcount = 5
    mock_db.execute.return_value = mock_del_res

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        response = client.post("/api/settings/reset", json={"target": "scores"})
        assert response.status_code == 200
        data = response.json()
        assert data["reset_target"] == "scores"
        assert "career_score_snapshots" in data["cleared_records"]
    finally:
        app.dependency_overrides.clear()

@pytest.mark.parametrize(("status", "body", "expected"), [
    (200, {"status": "ok"}, True),
    (200, {"status": "error"}, False),
    (302, {}, False),
    (401, {}, False),
    (404, {}, False),
    (503, {}, False),
])
def test_n8n_health_never_claims_workflow_activation(monkeypatch, status, body, expected):
    async def probe(self, url):
        assert url.endswith("/healthz")
        return httpx.Response(status, json=body)

    monkeypatch.setattr(httpx.AsyncClient, "get", probe)
    response = client.get("/api/settings/n8n-status")
    assert response.status_code == 200
    data = response.json()
    assert data["connected"] is expected
    assert "webhook_url" in data
    assert data["active_workflows"] is None


def test_n8n_unavailable_does_not_claim_activation():
    # The suite's offline HTTP transport raises ConnectError.
    response = client.get("/api/settings/n8n-status")
    assert response.status_code == 200
    assert response.json()["connected"] is False
    assert response.json()["active_workflows"] is None
