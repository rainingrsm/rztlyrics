"""Проверяют только работающий каркас; успешный рендер эти тесты не подтверждают."""

from fastapi.testclient import TestClient

from app.main import app
from uuid import uuid4

from app.api import jobs as jobs_api
from app.api import renders as renders_api
from app.schemas.jobs import JobResponse, RenderAccepted
from app.services.accounts import SESSION_COOKIE
client = TestClient(app)


def test_health_is_explicitly_scaffold() -> None:
    assert client.get("/api/v1/health").json() == {"status": "ok", "stage": "scaffold"}


def test_business_endpoint_never_fakes_success() -> None:
    response = client.post("/api/v1/projects")
    assert response.status_code == 501
    assert response.json()["error"]["code"] == "NOT_IMPLEMENTED"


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

def test_start_render_requires_session() -> None:
    response = client.post(
        "/api/v1/projects/00000000-0000-0000-0000-000000000001/renders"
    )
    assert response.status_code == 401


def test_get_job_requires_session() -> None:
    response = client.get(
        "/api/v1/jobs/00000000-0000-0000-0000-000000000001"
    )
    assert response.status_code == 401


def test_get_video_requires_session() -> None:
    response = client.get(
        "/api/v1/jobs/00000000-0000-0000-0000-000000000001/video"
    )
    assert response.status_code == 401


def test_start_render_returns_202_and_job_id(monkeypatch) -> None:
    project_id = uuid4()
    job_id = uuid4()

    def fake_enqueue_render(received_project_id, owner_session_hash):
        assert received_project_id == project_id
        assert owner_session_hash
        return RenderAccepted(job_id=job_id)

    monkeypatch.setattr(renders_api, "enqueue_render", fake_enqueue_render)
    client.cookies.set(SESSION_COOKIE, "test-session")

    try:
        response = client.post(f"/api/v1/projects/{project_id}/renders")
    finally:
        client.cookies.delete(SESSION_COOKIE)

    assert response.status_code == 202
    assert response.json() == {"job_id": str(job_id), "status": "queued"}


def test_get_job_returns_job_status(monkeypatch) -> None:
    job_id = uuid4()
    project_id = uuid4()

    def fake_load_job(received_job_id, owner_session_hash):
        assert received_job_id == job_id
        assert owner_session_hash
        return JobResponse(
            id=job_id,
            project_id=project_id,
            status="running",
            video_url=None,
            error=None,
        )

    monkeypatch.setattr(jobs_api, "load_job", fake_load_job)
    client.cookies.set(SESSION_COOKIE, "test-session")

    try:
        response = client.get(f"/api/v1/jobs/{job_id}")
    finally:
        client.cookies.delete(SESSION_COOKIE)

    assert response.status_code == 200
    assert response.json() == {
        "id": str(job_id),
        "project_id": str(project_id),
        "status": "running",
        "video_url": None,
        "error": None,
    }
