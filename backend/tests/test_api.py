"""Проверяют только работающий каркас; успешный рендер эти тесты не подтверждают."""

from hashlib import sha256
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import get_settings
from app.db import get_engine, new_session
from app.main import app
from app.models.entities import ProjectRecord
from app.services.sessions import SESSION_COOKIE, SESSION_MAX_AGE

client = TestClient(app)


@pytest.fixture
def project_client(tmp_path, monkeypatch):
    """Use a migrated temporary database for project API behavior tests."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    get_settings.cache_clear()
    get_engine.cache_clear()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "head")
    try:
        with TestClient(app, base_url="https://testserver") as test_client:
            yield test_client
    finally:
        get_engine().dispose()
        get_engine.cache_clear()
        get_settings.cache_clear()


def test_health_is_explicitly_scaffold() -> None:
    assert client.get("/api/v1/health").json() == {"status": "ok", "stage": "scaffold"}


def test_business_endpoint_never_fakes_success() -> None:
    response = client.put(
        "/api/v1/projects/00000000-0000-0000-0000-000000000001/lyrics",
        json={"lines": []},
    )
    assert response.status_code == 501
    assert response.json()["error"]["code"] == "NOT_IMPLEMENTED"


def test_create_and_load_project_with_anonymous_session(project_client):
    created = project_client.post("/api/v1/projects")

    assert created.status_code == 201
    assert created.json() == {
        "id": created.json()["id"],
        "style": "brat",
        "duration_ms": None,
        "audio_url": None,
        "lines": [],
        "latest_job_id": None,
        "revision": 0,
    }
    token = project_client.cookies[SESSION_COOKIE]
    assert len(token) == 43
    assert set(token) <= set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
    cookie_parts = {part.strip() for part in created.headers["set-cookie"].split(";")}
    assert {"HttpOnly", "Path=/", "SameSite=lax", "Secure"}.issubset(cookie_parts)
    assert f"Max-Age={SESSION_MAX_AGE}" in cookie_parts

    with new_session() as db:
        project = db.scalars(select(ProjectRecord)).one()
        assert project.owner_session_hash == sha256(token.encode("utf-8")).hexdigest()
        assert token not in created.text
        assert project.audio_path is None
        assert project.duration_ms is None

    loaded = project_client.get(f"/api/v1/projects/{created.json()['id']}")
    assert loaded.status_code == 200
    assert loaded.json() == created.json()


def test_project_is_hidden_from_other_or_missing_session(project_client):
    created = project_client.post("/api/v1/projects")
    project_id = created.json()["id"]

    with TestClient(app, base_url="https://testserver") as other:
        foreign = other.get(f"/api/v1/projects/{project_id}")
    assert foreign.status_code == 404
    assert foreign.json()["error"]["message"] == "Project not found"

    with TestClient(app, base_url="https://testserver") as no_session:
        absent = no_session.get(f"/api/v1/projects/{project_id}")
    assert absent.status_code == 404
    assert absent.json()["error"]["message"] == "Project not found"


def test_project_creation_rotates_malformed_session_cookie(project_client):
    project_client.cookies.set(SESSION_COOKIE, "not-a-token", domain="testserver.local", path="/")

    created = project_client.post("/api/v1/projects")

    assert created.status_code == 201
    new_token = project_client.cookies[SESSION_COOKIE]
    assert new_token != "not-a-token"
    assert len(new_token) == 43

    with TestClient(app, base_url="https://testserver") as malformed:
        malformed.cookies.set(SESSION_COOKIE, "not-a-token")
        inaccessible = malformed.get(f"/api/v1/projects/{created.json()['id']}")
    assert inaccessible.status_code == 404


def test_project_cookie_secure_can_be_disabled(project_client, monkeypatch):
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    get_settings.cache_clear()

    with TestClient(app, base_url="https://testserver") as insecure_cookie_client:
        created = insecure_cookie_client.post("/api/v1/projects")

    assert created.status_code == 201
    cookie_parts = {part.strip() for part in created.headers["set-cookie"].split(";")}
    assert "Secure" not in cookie_parts
    assert f"Max-Age={SESSION_MAX_AGE}" in cookie_parts


def test_validation_has_common_error_envelope() -> None:
    response = client.put("/api/v1/projects/not-a-uuid/lyrics", json={"lines": []})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_line_error_field_matches_frontend_contract() -> None:
    response = client.put(
        "/api/v1/projects/00000000-0000-0000-0000-000000000001/lyrics",
        json={"lines": [{"id": "one", "text": "Текст", "start_ms": -1, "end_ms": 1000}]},
    )
    assert response.status_code == 422
    assert response.json()["error"]["field"] == "lines[0].start_ms"


def test_contract_exposes_expected_routes() -> None:
    response = client.get("/api/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/v1/projects/{project_id}/renders" in paths
    assert "/api/v1/jobs/{job_id}/video" in paths
