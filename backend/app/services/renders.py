"""B2: согласование SQLite и Redis; ошибки очереди не должны оставлять вечный queued."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException
from redis import Redis
from rq import Queue
from rq.exceptions import NoSuchJobError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import new_session
from app.models.entities import LyricLineRecord, ProjectRecord, RenderJobRecord
from app.schemas.jobs import ErrorDetail, JobResponse, RenderAccepted
from app.schemas.projects import LyricsUpdate, validate_render_ready
from renderer.ass import build_ass
from renderer.models import LyricLine, RenderSpec, WordTiming


def spec_from_snapshot(snapshot: dict[str, Any]) -> RenderSpec:
    return RenderSpec(
        style=snapshot["style"],
        duration_ms=snapshot["duration_ms"],
        lines=tuple(
            LyricLine(
                id=line["id"],
                text=line["text"],
                start_ms=line.get("start_ms"),
                end_ms=line.get("end_ms"),
                word_timings=(
                    tuple(
                        WordTiming(start_ms=word.get("start_ms"), end_ms=word.get("end_ms"))
                        for word in line["word_timings"]
                    )
                    if line.get("word_timings") is not None
                    else None
                ),
            )
            for line in snapshot["lines"]
        ),
    )


def _enqueue_rq_job(job_id: UUID) -> None:
    """Поставить существующее задание SQLite в очередь RQ."""
    from app.tasks.render_job import run_render_job

    connection = Redis.from_url(get_settings().redis_url)
    queue = Queue("renders", connection=connection, default_timeout=300)

    queue.enqueue_call(
        run_render_job,
        args=(str(job_id),),
        job_id=str(job_id),
        timeout=300,
    )


def enqueue_render(project_id: UUID, owner_session_hash: str) -> RenderAccepted:
    with new_session() as db:
        project = db.scalar(
            select(ProjectRecord).where(
                ProjectRecord.id == str(project_id),
                ProjectRecord.owner_session_hash == owner_session_hash,
            )
        )
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")

        if not project.audio_path or project.duration_ms is None:
            raise HTTPException(
                status_code=422,
                detail="Для рендера нужен загруженный аудиофайл",
            )

        lines = list(
            db.scalars(
                select(LyricLineRecord)
                .where(LyricLineRecord.project_id == project.id)
                .order_by(LyricLineRecord.position)
            )
        )

        draft = LyricsUpdate(
            style=project.style,
            lines=[
                {
                    "id": line.id,
                    "text": line.text,
                    "start_ms": line.start_ms,
                    "end_ms": line.end_ms,
                    "word_timings": line.word_timings,
                }
                for line in lines
            ],
        )
        validate_render_ready(draft, project.duration_ms)

        job_id = uuid4()
        snapshot = {
            "project_id": project.id,
            "style": project.style,
            "duration_ms": project.duration_ms,
            "audio_path": project.audio_path,
            "revision": project.revision,
            "lines": [
                {
                    "id": line.id,
                    "text": line.text,
                    "start_ms": line.start_ms,
                    "end_ms": line.end_ms,
                    "word_timings": line.word_timings,
                }
                for line in lines
            ],
        }

        job = RenderJobRecord(
            id=str(job_id),
            project_id=project.id,
            status="queued",
            snapshot=snapshot,
        )
        db.add(job)
        project.latest_job_id = str(job_id)

        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="Для проекта уже выполняется рендер",
            ) from exc

        try:
            _enqueue_rq_job(job_id)
        except Exception as enqueue_exc:
            try:
                # Redis мог принять задачу, хотя подтверждение потерялось.
                if _rq_job_exists(job_id):
                    return RenderAccepted(job_id=job_id)
            except Exception:
                # Не удалось выяснить, принял ли Redis задачу.
                # Оставляем queued: reconcile проверит её позднее.
                raise HTTPException(
                    status_code=503,
                    detail="Не удалось подтвердить постановку задания в очередь",
                ) from enqueue_exc

            with new_session() as db:
                failed_job = db.get(RenderJobRecord, str(job_id))
                if failed_job is not None and failed_job.status == "queued":
                    failed_job.status = "failed"
                    failed_job.error_code = "QUEUE_UNAVAILABLE"
                    failed_job.error_message = "Не удалось поставить задание в очередь."
                    failed_job.finished_at = datetime.now(timezone.utc)
                    db.commit()

            raise HTTPException(
                status_code=503,
                detail="Очередь рендера временно недоступна",
            ) from enqueue_exc

    return RenderAccepted(job_id=job_id)


def _owned_job(db: Session, job_id: UUID, owner_session_hash: str) -> RenderJobRecord:
    job = db.get(RenderJobRecord, str(job_id))
    if job is None:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    project = db.get(ProjectRecord, job.project_id)
    if project is None or project.owner_session_hash != owner_session_hash:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    return job


def load_job(job_id: UUID, owner_session_hash: str) -> JobResponse:
    with new_session() as db:
        job = _owned_job(db, job_id, owner_session_hash)

        error = None
        if job.status == "failed":
            error = ErrorDetail(
                code=job.error_code or "RENDER_FAILED",
                message=job.error_message or "Не удалось создать видео.",
            )

        return JobResponse(
            id=job.id,
            project_id=job.project_id,
            status=job.status,
            video_url=(f"/api/v1/jobs/{job.id}/video" if job.status == "succeeded" else None),
            error=error,
        )


def get_result_path(job_id: UUID, owner_session_hash: str) -> Path:
    """Вернуть MP4 только владельцу завершённого задания."""
    settings = get_settings()

    with new_session() as db:
        job = _owned_job(db, job_id, owner_session_hash)

        if job.status != "succeeded" or not job.output_path:
            raise HTTPException(status_code=409, detail="Видео ещё не готово")

        data_dir = settings.data_dir.resolve()
        result_path = Path(job.output_path).resolve()

        # Не разрешаем отдавать файлы за пределами DATA_DIR.
        if (
            result_path == data_dir
            or data_dir not in result_path.parents
            or result_path.suffix.lower() != ".mp4"
            or not result_path.is_file()
        ):
            raise HTTPException(status_code=404, detail="Видео не найдено")

        return result_path


def get_result_subtitles(job_id: UUID, owner_session_hash: str) -> str:
    with new_session() as db:
        job = _owned_job(db, job_id, owner_session_hash)
        if job.status != "succeeded":
            raise HTTPException(status_code=409, detail="Субтитры ещё не готовы")
        snapshot = job.snapshot

    try:
        return build_ass(spec_from_snapshot(snapshot), line_timings_only=True)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Субтитры не найдены") from exc


def reconcile_interrupted_jobs() -> int:
    """Пометить потерянные queued/running задания; не судить только по возрасту."""
    settings = get_settings()
    connection = Redis.from_url(settings.redis_url)
    queue = Queue("renders", connection=connection, default_timeout=300)

    # Если Redis недоступен, исключение намеренно пробрасывается:
    # нельзя безопасно объявлять задания потерянными.
    connection.ping()

    with new_session() as db:
        jobs = list(
            db.scalars(
                select(RenderJobRecord).where(RenderJobRecord.status.in_(("queued", "running")))
            )
        )

        recovered = 0
        for job in jobs:
            try:
                rq_job = queue.fetch_job(job.id)
            except NoSuchJobError:
                rq_job = None

            if rq_job is not None:
                rq_status = rq_job.get_status(refresh=True)
                if str(rq_status) in ("queued", "started"):
                    continue

            job.status = "failed"
            job.error_code = "WORKER_INTERRUPTED"
            job.error_message = "Задание прервано и не было восстановлено."
            job.finished_at = datetime.now(timezone.utc)
            recovered += 1

        if recovered:
            db.commit()

        return recovered


def _rq_job_exists(job_id: UUID) -> bool:
    connection = Redis.from_url(get_settings().redis_url)
    queue = Queue("renders", connection=connection, default_timeout=300)

    try:
        return queue.fetch_job(str(job_id)) is not None
    except NoSuchJobError:
        return False
