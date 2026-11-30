
"""B2: согласование SQLite и Redis; ошибки очереди не должны оставлять вечный queued."""

from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from redis import Redis
from rq import Queue

from app.config import get_settings
from app.db import new_session
from app.models.entities import ProjectRecord, RenderJobRecord
from app.schemas.jobs import ErrorDetail, JobResponse, RenderAccepted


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
    """TODO B2-02: проверить сессию/draft, сохранить неизменяемый snapshot, enqueue job_id.

    UNIQUE partial index защищает от двух active jobs. При конфликте 409; Redis недоступен
    -> записать failed и вернуть 503. Согласовать повтор/идемпотентность с B1 и F2.
    Приёмка: двойной клик, правка draft во время рендера, отключённый Redis.
    """
    raise NotImplementedError("B2-02: enqueue_render")


def load_job(job_id: UUID, owner_session_hash: str) -> JobResponse:
    with new_session() as db:
        job = db.get(RenderJobRecord, job_id)

        if job is None:
            raise HTTPException(status_code=404, detail="Задание не найдено")

        project = db.get(ProjectRecord, job.project_id)

        if project is None or project.owner_session_hash != owner_session_hash:
            raise HTTPException(status_code=404, detail="Задание не найдено")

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
            video_url=(
                f"/api/v1/jobs/{job.id}/video"
                if job.status == "succeeded"
                else None
            ),
            error=error,
        )

def get_result_path(job_id: UUID, owner_session_hash: str) -> Path:
    """TODO B2-03: вернуть проверенный MP4 своего succeeded job внутри DATA_DIR.

    Неизвестная/чужая задача -> 404; неготовый результат -> 409; путь не включать в DTO.
    Маршрут использует FileResponse для Range и attachment, без открытия каталога /data.
    """
    raise NotImplementedError("B2-03: get_result_path")


def reconcile_interrupted_jobs() -> int:
    """TODO B2-04: найти потерянные running/queued по RQ+heartbeat, пометить failed, вернуть count.

    Не объявлять живую задачу потерянной по одному возрасту; после restart доступен повтор.
    """
    raise NotImplementedError("B2-04: reconcile_interrupted_jobs")
