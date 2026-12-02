"""B1-02 tests for owned audio uploads, storage cleanup, and byte ranges."""

import asyncio
import io
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import get_engine, new_session
from app.main import app
from app.models.entities import ProjectRecord
from app.services import audio
from renderer import ffmpeg
from renderer.ffmpeg import MediaInfo, MediaProbeError


@pytest.fixture
def project_client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    get_settings.cache_clear()
    get_engine.cache_clear()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "head")
    try:
        with TestClient(app, base_url="http://testserver") as client:
            yield client
    finally:
        get_engine().dispose()
        get_engine.cache_clear()
        get_settings.cache_clear()


@pytest.fixture
def valid_probe(monkeypatch):
    monkeypatch.setattr(
        ffmpeg,
        "probe_media",
        lambda path: MediaInfo(5_000, "pcm_s16le", None, None, None, "wav"),
    )


def wav_bytes(seconds: int = 5) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio_file:
        audio_file.setnchannels(1)
        audio_file.setsampwidth(2)
        audio_file.setframerate(8_000)
        audio_file.writeframes(b"\0\0" * 8_000 * seconds)
    return buffer.getvalue()


def create_project(client: TestClient) -> tuple[str, str]:
    response = client.post("/api/v1/projects")
    assert response.status_code == 201
    return response.json()["id"], client.cookies["rzt_session"]


def test_upload_stores_audio_and_returns_contract_url(project_client, valid_probe):
    project_id, _ = create_project(project_client)

    response = project_client.post(
        f"/api/v1/projects/{project_id}/audio",
        files={"file": ("../../outside.wav", wav_bytes(), "application/octet-stream")},
    )

    assert response.status_code == 200
    assert response.json()["audio_url"] == f"/api/v1/projects/{project_id}/audio"
    assert response.json()["duration_ms"] == 5_000
    served = project_client.get(response.json()["audio_url"])
    assert served.status_code == 200
    with new_session() as session:
        record = session.get(ProjectRecord, project_id)
        audio_path = Path(record.audio_path)
        assert record.duration_ms == 5_000
    assert audio_path.name == "audio.wav"
    assert audio_path.parent.name == project_id
    assert audio_path.read_bytes() == wav_bytes()
    assert not (Path(get_settings().data_dir) / "outside.wav").exists()


def test_rejects_upload_without_session_and_foreign_session(project_client, valid_probe):
    project_id, _ = create_project(project_client)
    audio_url = f"/api/v1/projects/{project_id}/audio"
    with TestClient(app, base_url="http://testserver") as other:
        assert other.post(audio_url, files={"file": ("a.wav", wav_bytes())}).status_code == 404
        assert other.get(audio_url).status_code == 404


def test_service_closes_upload_when_project_does_not_exist(project_client):
    upload = UploadFile(filename="track.wav", file=io.BytesIO(b"audio"))

    with pytest.raises(HTTPException) as error:
        asyncio.run(audio.store_audio(uuid4(), upload, "owner-hash"))

    assert error.value.status_code == 404
    assert upload.file.closed


def test_database_commit_failure_removes_final_and_temporary_files(
    project_client, valid_probe, monkeypatch
):
    project_id, token = create_project(project_client)
    owner_hash = sha256(token.encode("utf-8")).hexdigest()
    real_new_session = audio.new_session
    call_count = 0

    @contextmanager
    def failing_commit_session():
        with real_new_session() as session:
            original_commit = session.commit
            session.commit = lambda: (_ for _ in ()).throw(RuntimeError("database commit failed"))
            try:
                yield session
            finally:
                session.commit = original_commit

    def new_session():
        nonlocal call_count
        call_count += 1
        return failing_commit_session() if call_count == 2 else real_new_session()

    monkeypatch.setattr(audio, "new_session", new_session)
    upload = UploadFile(filename="track.wav", file=io.BytesIO(wav_bytes()))

    with pytest.raises(RuntimeError, match="database commit failed"):
        asyncio.run(audio.store_audio(UUID(project_id), upload, owner_hash))

    project_dir = Path(get_settings().data_dir) / "projects" / project_id
    assert not project_dir.exists() or list(project_dir.iterdir()) == []
    with new_session() as session:
        assert session.get(ProjectRecord, project_id).audio_path is None


def test_rejects_repeat_upload_and_preserves_original(project_client, valid_probe):
    project_id, _ = create_project(project_client)
    url = f"/api/v1/projects/{project_id}/audio"
    first = project_client.post(url, files={"file": ("one.wav", wav_bytes())})
    second = project_client.post(url, files={"file": ("two.wav", wav_bytes())})

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "AUDIO_ALREADY_UPLOADED"
    assert project_client.get(url).content == wav_bytes()


@pytest.mark.parametrize(
    ("payload", "status", "error_code"),
    [
        (b"", 415, "INVALID_AUDIO"),
        (b"not audio", 415, "INVALID_AUDIO"),
    ],
)
def test_rejects_empty_or_unreadable_audio(
    project_client, monkeypatch, payload, status, error_code
):
    monkeypatch.setattr(
        audio,
        "validate_audio",
        lambda path: (_ for _ in ()).throw(MediaProbeError("FFprobe не смог прочитать файл")),
    )
    project_id, _ = create_project(project_client)

    response = project_client.post(
        f"/api/v1/projects/{project_id}/audio", files={"file": ("bad.bin", payload)}
    )

    assert response.status_code == status
    assert response.json()["error"]["code"] == error_code
    assert (
        list((Path(get_settings().data_dir) / "projects" / project_id).glob(".upload-*.tmp")) == []
    )


def test_rejects_upload_over_size_limit(project_client, monkeypatch):
    monkeypatch.setattr(
        audio, "validate_audio", lambda path: pytest.fail("must stop at byte limit")
    )
    project_id, _ = create_project(project_client)

    response = project_client.post(
        f"/api/v1/projects/{project_id}/audio",
        files={"file": ("large.wav", b"x" * (audio.MAX_AUDIO_BYTES + 1))},
    )

    assert response.status_code == 413
    project_dir = Path(get_settings().data_dir) / "projects" / project_id
    assert not project_dir.exists() or list(project_dir.iterdir()) == []


def test_rejects_unsupported_container(project_client, monkeypatch):
    monkeypatch.setattr(
        ffmpeg,
        "probe_media",
        lambda path: MediaInfo(5_000, "aac", None, None, None, "flac"),
    )
    project_id, _ = create_project(project_client)

    response = project_client.post(
        f"/api/v1/projects/{project_id}/audio", files={"file": ("track.flac", b"audio")}
    )

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_AUDIO_FORMAT"


@pytest.mark.parametrize("duration", [4_999, 60_001])
def test_rejects_audio_outside_duration_limits(project_client, monkeypatch, duration):
    monkeypatch.setattr(
        ffmpeg,
        "probe_media",
        lambda path: MediaInfo(duration, "mp3", None, None, None, "mp3"),
    )
    project_id, _ = create_project(project_client)

    response = project_client.post(
        f"/api/v1/projects/{project_id}/audio", files={"file": ("too-long.mp3", b"audio")}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_DURATION"
    with new_session() as session:
        assert session.get(ProjectRecord, project_id).audio_path is None


@pytest.mark.parametrize("duration", [5_000, 60_000])
def test_accepts_duration_limits_inclusive(project_client, monkeypatch, duration):
    monkeypatch.setattr(
        ffmpeg,
        "probe_media",
        lambda path: MediaInfo(duration, "pcm_s16le", None, None, None, "wav"),
    )
    project_id, _ = create_project(project_client)

    response = project_client.post(
        f"/api/v1/projects/{project_id}/audio", files={"file": ("at-limit.wav", b"audio")}
    )

    assert response.status_code == 200
    assert response.json()["duration_ms"] == duration


def test_audio_get_supports_full_and_partial_responses(project_client, valid_probe):
    project_id, _ = create_project(project_client)
    url = f"/api/v1/projects/{project_id}/audio"
    data = wav_bytes()
    assert project_client.post(url, files={"file": ("track.wav", data)}).status_code == 200

    full = project_client.get(url)
    partial = project_client.get(url, headers={"Range": "bytes=0-99"})

    assert full.status_code == 200
    assert full.content == data
    assert partial.status_code == 206
    assert partial.content == data[:100]
    assert partial.headers["content-range"] == f"bytes 0-99/{len(data)}"


def test_get_audio_rejects_missing_file_and_path_outside_project(project_client):
    project_id, _ = create_project(project_client)
    url = f"/api/v1/projects/{project_id}/audio"
    assert project_client.get(url).status_code == 404
    with new_session() as session:
        record = session.get(ProjectRecord, project_id)
        record.audio_path = str(Path(get_settings().data_dir) / "secret.wav")
        session.commit()
    assert project_client.get(url).status_code == 404


def test_concurrent_uploads_only_store_one_file(project_client, monkeypatch):
    project_id, token = create_project(project_client)
    owner_hash = sha256(token.encode("utf-8")).hexdigest()
    barrier = threading.Barrier(2)

    def probe(_path):
        barrier.wait(timeout=5)
        container = "mp3" if _path.read_bytes() == b"mp3" else "wav"
        return MediaInfo(
            5_000, "mp3" if container == "mp3" else "pcm_s16le", None, None, None, container
        )

    monkeypatch.setattr(ffmpeg, "probe_media", probe)

    def upload(payload):
        file = UploadFile(filename="track", file=io.BytesIO(payload))
        try:
            return asyncio.run(audio.store_audio(UUID(project_id), file, owner_hash))
        except Exception as error:  # noqa: BLE001 - collect the expected HTTP conflict.
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(upload, [b"wav", b"mp3"]))

    assert sum(outcome == 5_000 for outcome in outcomes) == 1, repr(outcomes)
    conflicts = [outcome for outcome in outcomes if getattr(outcome, "status_code", None) == 409]
    assert len(conflicts) == 1, repr(outcomes)
    project_dir = Path(get_settings().data_dir) / "projects" / project_id
    assert len([path for path in project_dir.iterdir() if path.name.startswith("audio.")]) == 1
    assert not list(project_dir.glob(".upload-*.tmp"))
    assert not (project_dir / ".audio-upload.lock").exists()
