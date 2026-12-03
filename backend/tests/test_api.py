"""Проверяют только работающий каркас; успешный рендер эти тесты не подтверждают."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import get_settings
from app.db import get_engine, new_session
from app.main import app
from app.models.entities import ProjectRecord, RenderJobRecord
from app.schemas.projects import LyricsUpdate
from app.services import alignment as alignment_service
from app.services import projects as project_service
from app.services.sessions import SESSION_COOKIE, SESSION_MAX_AGE
from renderer.models import LyricLine, WordTiming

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


def test_lyrics_endpoint_requires_anonymous_session() -> None:
    response = client.put(
        "/api/v1/projects/00000000-0000-0000-0000-000000000001/lyrics",
        json={"lines": []},
    )
    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Project not found"


def _create_project(client: TestClient) -> str:
    response = client.post("/api/v1/projects")
    assert response.status_code == 201
    return response.json()["id"]


def test_render_and_job_use_project_owner_session_after_login(project_client):
    project_id = _create_project(project_client)
    render_url = f"/api/v1/projects/{project_id}/renders"
    job_id = str(uuid4())
    with new_session() as session:
        session.add(RenderJobRecord(id=job_id, project_id=project_id, status="queued", snapshot={}))
        session.commit()
    job_url = f"/api/v1/jobs/{job_id}"

    assert project_client.post(render_url).status_code == 401
    assert project_client.get(job_url).status_code == 401

    response = project_client.post(
        "/api/v1/auth/register",
        headers={"X-RZT-Auth": "1"},
        json={"username": "render-smoke", "password": "test-password"},
    )
    assert response.status_code == 201
    assert project_client.post(render_url).status_code == 422  # Audio is required.
    assert project_client.get(job_url).status_code == 200

    project_client.cookies.set(SESSION_COOKIE, "A" * 43, domain="testserver.local")
    assert project_client.post(render_url).status_code == 404
    assert project_client.get(job_url).status_code == 404


def test_result_downloads_video_and_full_subtitle_lines(project_client):
    project_id = _create_project(project_client)
    job_id = str(uuid4())
    video_path = get_settings().data_dir / "result.mp4"
    video_path.write_bytes(b"test video")
    snapshot = {
        "style": "brat",
        "duration_ms": 5000,
        "lines": [
            {
                "id": "l1",
                "text": "Первая строка\nс продолжением, которое не помещается по ширине кадра",
                "start_ms": 100,
                "end_ms": 1000,
            },
            {
                "id": "l2",
                "text": "Новая строка!",
                "word_timings": [
                    {"start_ms": 1200, "end_ms": 1500},
                    {"start_ms": 1800, "end_ms": 2100},
                ],
            },
        ],
    }
    with new_session() as session:
        session.add(
            RenderJobRecord(
                id=job_id,
                project_id=project_id,
                status="succeeded",
                output_path=str(video_path),
                snapshot=snapshot,
            )
        )
        session.commit()
    url = f"/api/v1/jobs/{job_id}"
    assert project_client.get(f"{url}/subtitles").status_code == 401
    response = project_client.post(
        "/api/v1/auth/register",
        headers={"X-RZT-Auth": "1"},
        json={"username": "download-test", "password": "test-password"},
    )
    assert response.status_code == 201

    video = project_client.get(f"{url}/video?download=1")
    assert video.status_code == 200
    assert video.headers["content-disposition"] == 'attachment; filename="result.mp4"'
    assert video.content == b"test video"
    ass = project_client.get(f"{url}/subtitles")
    assert ass.status_code == 200
    assert ass.headers["content-disposition"] == 'attachment; filename="subtitles.ass"'
    assert [row for row in ass.text.splitlines() if row.startswith("Dialogue:")] == [
        "Dialogue: 0,0:00:00.10,0:00:01.00,Default,,0,0,0,,"
        "Первая строка с продолжением, которое не помещается по ширине кадра",
        "Dialogue: 0,0:00:01.20,0:00:02.10,Default,,0,0,0,,Новая строка!",
    ]

    project_client.cookies.set(SESSION_COOKIE, "A" * 43, domain="testserver.local")
    assert project_client.get(f"{url}/subtitles").status_code == 404


def test_auto_timings_suggests_without_saving(project_client, monkeypatch):
    project_id = _create_project(project_client)
    project_url = f"/api/v1/projects/{project_id}"
    audio = get_settings().data_dir / "projects" / project_id / "audio.wav"
    audio.parent.mkdir(parents=True)
    audio.touch()
    with new_session() as session:
        project = session.get(ProjectRecord, project_id)
        project.audio_path = str(audio)
        project.duration_ms = 5000
        session.commit()

    payload = {"lines": [{"id": "draft", "text": "Мой текст"}]}

    def align(path, texts, model_path):
        assert path == audio
        assert texts == ["Мой текст"]
        assert model_path == get_settings().gigaam_model_dir
        return (
            LyricLine("inferred", texts[0], 200, 520, (WordTiming(200, 320), WordTiming(400, 520))),
        )

    monkeypatch.setattr(alignment_service, "align_lyrics", align)
    result = project_client.post(f"{project_url}/lyrics/auto-timings", json=payload)
    assert result.status_code == 200
    assert result.json() == {
        "lines": [
            {
                "id": "draft",
                "text": "Мой текст",
                "start_ms": 200,
                "end_ms": 520,
                "word_timings": [
                    {"start_ms": 200, "end_ms": 320},
                    {"start_ms": 400, "end_ms": 520},
                ],
            }
        ]
    }
    assert project_client.get(project_url).json()["lines"] == []
    with TestClient(app, base_url="https://testserver") as other:
        _create_project(other)
        assert other.post(f"{project_url}/lyrics/auto-timings", json=payload).status_code == 404

    def mismatch(*_):
        raise alignment_service.LyricsAudioMismatch()

    monkeypatch.setattr(alignment_service, "align_lyrics", mismatch)
    result = project_client.post(f"{project_url}/lyrics/auto-timings", json=payload)
    assert result.status_code == 422
    assert result.json()["error"] == {
        "code": "LYRICS_AUDIO_MISMATCH",
        "message": "Текст не совпадает с аудио",
    }
    assert project_client.get(project_url).json()["lines"] == []


def test_save_draft_and_reload_preserves_order_nulls_and_zero(project_client):
    project_id = _create_project(project_client)
    draft = {
        "style": "brat",
        "lines": [
            {
                "id": "line/first",
                "text": 'Кириллица "кавычки" / слеш',
                "start_ms": 0,
                "end_ms": None,
                "word_timings": None,
            },
            {
                "id": "line-second",
                "text": "два слова",
                "start_ms": None,
                "end_ms": None,
                "word_timings": [
                    {"start_ms": 0, "end_ms": 100},
                    {"start_ms": None, "end_ms": None},
                ],
            },
        ],
    }

    saved = project_client.put(f"/api/v1/projects/{project_id}/lyrics", json=draft)
    restored = project_client.get(f"/api/v1/projects/{project_id}")

    assert saved.status_code == 200
    assert saved.json()["revision"] == 1
    assert saved.json()["lines"] == draft["lines"]
    assert restored.status_code == 200
    assert restored.json() == saved.json()


def test_empty_draft_is_saved_and_advances_revision(project_client):
    project_id = _create_project(project_client)

    first = project_client.put(
        f"/api/v1/projects/{project_id}/lyrics", json={"style": "brat", "lines": []}
    )
    second = project_client.put(
        f"/api/v1/projects/{project_id}/lyrics", json={"style": "brat", "lines": []}
    )

    assert first.status_code == second.status_code == 200
    assert first.json()["lines"] == []
    assert first.json()["revision"] == 1
    assert second.json()["revision"] == 2


def test_foreign_session_cannot_save_draft(project_client):
    project_id = _create_project(project_client)
    with TestClient(app, base_url="https://testserver") as other:
        assert other.post("/api/v1/projects").status_code == 201
        response = other.put(
            f"/api/v1/projects/{project_id}/lyrics",
            json={"style": "brat", "lines": []},
        )

    assert response.status_code == 404
    assert project_client.get(f"/api/v1/projects/{project_id}").json()["revision"] == 0


def test_save_allows_overlapping_intervals_until_render_validation(project_client):
    project_id = _create_project(project_client)
    with new_session() as session:
        project = session.get(ProjectRecord, project_id)
        project.duration_ms = 5_000
        session.commit()

    response = project_client.put(
        f"/api/v1/projects/{project_id}/lyrics",
        json={
            "style": "brat",
            "lines": [
                {"id": "one", "text": "Первая", "start_ms": 0, "end_ms": 500},
                {"id": "two", "text": "Вторая", "start_ms": 400, "end_ms": 900},
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["revision"] == 1


@pytest.mark.parametrize(
    "line",
    [
        {"id": "edge", "text": "Граница", "start_ms": 4_900, "end_ms": 5_000},
        {
            "id": "word-edge",
            "text": "два слова",
            "word_timings": [
                {"start_ms": 4_800, "end_ms": 4_900},
                {"start_ms": 4_900, "end_ms": 5_000},
            ],
        },
    ],
)
def test_save_accepts_time_exactly_at_audio_end(project_client, line):
    project_id = _create_project(project_client)
    with new_session() as session:
        project = session.get(ProjectRecord, project_id)
        project.duration_ms = 5_000
        session.commit()

    response = project_client.put(
        f"/api/v1/projects/{project_id}/lyrics", json={"style": "brat", "lines": [line]}
    )

    assert response.status_code == 200
    assert response.json()["revision"] == 1


@pytest.mark.parametrize(
    ("line", "field"),
    [
        (
            {"id": "line", "text": "Текст", "start_ms": 4_900, "end_ms": 5_001},
            "lines[0].end_ms",
        ),
        (
            {
                "id": "words",
                "text": "два слова",
                "word_timings": [
                    {"start_ms": 0, "end_ms": 100},
                    {"start_ms": 100, "end_ms": 5_001},
                ],
            },
            "lines[0].word_timings[1].end_ms",
        ),
    ],
)
def test_save_rejects_line_or_word_time_after_audio_duration(project_client, line, field):
    project_id = _create_project(project_client)
    with new_session() as session:
        project = session.get(ProjectRecord, project_id)
        project.duration_ms = 5_000
        session.commit()

    response = project_client.put(
        f"/api/v1/projects/{project_id}/lyrics",
        json={"style": "brat", "lines": [line]},
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "INVALID_TIMING"
    assert error["field"] == field
    assert project_client.get(f"/api/v1/projects/{project_id}").json()["revision"] == 0


def test_failed_draft_commit_keeps_previous_draft(project_client, monkeypatch):
    project_id = _create_project(project_client)
    url = f"/api/v1/projects/{project_id}/lyrics"
    original = {
        "style": "brat",
        "lines": [
            {
                "id": "saved",
                "text": "Исходный текст",
                "start_ms": 0,
                "end_ms": 100,
                "word_timings": None,
            }
        ],
    }
    assert project_client.put(url, json=original).status_code == 200
    real_new_session = project_service.new_session

    @contextmanager
    def failing_commit_session():
        with real_new_session() as session:
            original_commit = session.commit
            session.commit = lambda: (_ for _ in ()).throw(RuntimeError("database commit failed"))
            try:
                yield session
            finally:
                session.commit = original_commit

    monkeypatch.setattr(project_service, "new_session", failing_commit_session)
    with new_session() as session:
        owner_hash = session.get(ProjectRecord, project_id).owner_session_hash

    with pytest.raises(RuntimeError, match="database commit failed"):
        project_service.save_draft(
            project_id=UUID(project_id),
            owner_session_hash=owner_hash,
            draft=LyricsUpdate(
                lines=[{"id": "replacement", "text": "Новый текст", "start_ms": 0, "end_ms": 100}]
            ),
        )

    restored = project_client.get(f"/api/v1/projects/{project_id}")
    assert restored.status_code == 200
    assert restored.json()["revision"] == 1
    assert restored.json()["lines"] == original["lines"]


def test_save_draft_does_not_change_existing_render_snapshot(project_client):
    project_id = _create_project(project_client)
    with new_session() as session:
        project = session.get(ProjectRecord, project_id)
        project.duration_ms = 5_000
        job_id = str(uuid4())
        snapshot = {"revision": 0, "lines": [{"id": "snapshot-line", "text": "Снимок"}]}
        session.add(
            RenderJobRecord(
                id=job_id,
                project_id=project_id,
                status="succeeded",
                snapshot=snapshot,
            )
        )
        project.latest_job_id = job_id
        session.commit()

    response = project_client.put(
        f"/api/v1/projects/{project_id}/lyrics",
        json={
            "style": "brat",
            "lines": [{"id": "new", "text": "Новый текст", "start_ms": 0, "end_ms": 100}],
        },
    )

    assert response.status_code == 200
    with new_session() as session:
        job = session.get(RenderJobRecord, job_id)
        assert job.snapshot == snapshot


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
