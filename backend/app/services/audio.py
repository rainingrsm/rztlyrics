"""B1: потоковое сохранение, проверка ffprobe и контролируемые сервером пути."""

import os
import tempfile
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException, UploadFile
from sqlalchemy import update

from app.config import get_settings
from app.db import new_session
from app.models.entities import ProjectRecord
from app.services.projects import _get_owned_project
from renderer.ffmpeg import AudioValidationError, MediaProbeError, validate_audio
from renderer.validation import MAX_AUDIO_BYTES, MAX_DURATION_MS, MIN_DURATION_MS

CHUNK_SIZE = 1024 * 1024


def _http_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status,
        detail={"code": code, "message": message, "field": "file"},
    )


async def store_audio(project_id: UUID, upload: UploadFile, owner_session_hash: str) -> int:
    """Stream an upload to a private temporary file, validate it, then store it once."""
    project_dir = get_settings().data_dir / "projects" / str(project_id)
    temp_path: Path | None = None
    final_path: Path | None = None
    lock_path: Path | None = None
    lock_fd: int | None = None
    owns_final = False
    committed = False
    try:
        with new_session() as session:
            project = _get_owned_project(session, project_id, owner_session_hash)
            if project.audio_path is not None:
                raise _http_error(409, "AUDIO_ALREADY_UPLOADED", "Для проекта аудио уже загружено")

        project_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".upload-", suffix=".tmp", dir=project_dir, delete=False
        ) as temp_file:
            temp_path = Path(temp_file.name)
            total = 0
            while chunk := await upload.read(CHUNK_SIZE):
                total += len(chunk)
                if total > MAX_AUDIO_BYTES:
                    raise _http_error(413, "FILE_TOO_LARGE", "Размер аудио превышает 20 MiB")
                temp_file.write(chunk)

        if total == 0:
            raise _http_error(415, "INVALID_AUDIO", "Аудиофайл пуст")

        try:
            media = validate_audio(temp_path)
        except AudioValidationError as error:
            if error.code == "file_too_large":
                raise _http_error(413, "FILE_TOO_LARGE", str(error)) from error
            if error.code == "invalid_duration":
                raise _http_error(422, "INVALID_DURATION", str(error)) from error
            if error.code == "unsupported_format":
                raise _http_error(415, "UNSUPPORTED_AUDIO_FORMAT", str(error)) from error
            raise _http_error(415, "INVALID_AUDIO", str(error)) from error
        except MediaProbeError as error:
            # Missing ffprobe is an installation problem; unreadable media is a client error.
            if "не найден" in str(error) or "Не удалось запустить" in str(error):
                raise _http_error(503, "AUDIO_VALIDATION_UNAVAILABLE", str(error)) from error
            if "длительност" in str(error).lower():
                raise _http_error(422, "INVALID_DURATION", str(error)) from error
            raise _http_error(415, "INVALID_AUDIO", str(error)) from error

        if not MIN_DURATION_MS <= media.duration_ms <= MAX_DURATION_MS:
            raise _http_error(422, "INVALID_DURATION", "Длительность должна быть от 5 до 60 секунд")
        suffix = ".mp3" if media.container_format == "mp3" else ".wav"
        final_path = project_dir / f"audio{suffix}"
        lock_path = project_dir / ".audio-upload.lock"

        try:
            # Serialize the short finalization step, including uploads with different formats.
            lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as error:
            raise _http_error(
                409, "AUDIO_ALREADY_UPLOADED", "Для проекта аудио уже загружается"
            ) from error

        try:
            # The lock makes this atomic rename safe across simultaneous WAV and MP3 uploads.
            if final_path.exists():
                raise _http_error(409, "AUDIO_ALREADY_UPLOADED", "Для проекта аудио уже загружено")
            os.rename(temp_path, final_path)
            temp_path = None
            owns_final = True
        except FileExistsError as error:
            raise _http_error(
                409, "AUDIO_ALREADY_UPLOADED", "Для проекта аудио уже загружено"
            ) from error

        with new_session() as session:
            result = session.execute(
                update(ProjectRecord)
                .where(
                    ProjectRecord.id == str(project_id),
                    ProjectRecord.owner_session_hash == owner_session_hash,
                    ProjectRecord.audio_path.is_(None),
                )
                .values(audio_path=str(final_path.resolve()), duration_ms=media.duration_ms)
            )
            if result.rowcount != 1:
                session.rollback()
                raise _http_error(409, "AUDIO_ALREADY_UPLOADED", "Для проекта аудио уже загружено")
            session.commit()
            committed = True
        return media.duration_ms
    except OSError as error:
        raise _http_error(500, "AUDIO_STORAGE_ERROR", "Не удалось сохранить аудиофайл") from error
    finally:
        try:
            await upload.close()
        finally:
            try:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)
            finally:
                try:
                    if owns_final and not committed and final_path is not None:
                        final_path.unlink(missing_ok=True)
                finally:
                    if lock_fd is not None:
                        try:
                            os.close(lock_fd)
                        finally:
                            if lock_path is not None:
                                lock_path.unlink(missing_ok=True)
                    if project_dir.exists() and not any(project_dir.iterdir()):
                        project_dir.rmdir()


def get_audio_path(project_id: UUID, owner_session_hash: str) -> Path:
    """Return only an existing audio file owned by the current anonymous session."""
    with new_session() as session:
        project = _get_owned_project(session, project_id, owner_session_hash)
        if project.audio_path is None:
            raise HTTPException(status_code=404, detail="Audio not found")
        stored_path = Path(project.audio_path).resolve()

    expected_dir = (get_settings().data_dir / "projects" / str(project_id)).resolve()
    if stored_path.parent != expected_dir or stored_path.name not in {"audio.mp3", "audio.wav"}:
        raise HTTPException(status_code=404, detail="Audio not found")
    if not stored_path.is_file():
        raise HTTPException(status_code=404, detail="Audio not found")
    return stored_path
