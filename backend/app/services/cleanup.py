"""Очистка устаревших данных приложения."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from app.config import get_settings
from app.db import new_session
from app.models.entities import LyricLineRecord, ProjectRecord, RenderJobRecord

ACTIVE_STATUSES = {"queued", "running"}


def _safe_data_path(raw_path: str | None, data_dir: Path) -> Path | None:
    """Вернуть путь только если он находится внутри DATA_DIR."""
    if not raw_path:
        return None

    path = Path(raw_path)
    if not path.is_absolute():
        path = data_dir / path

    try:
        resolved = path.resolve()
        resolved.relative_to(data_dir.resolve())
    except (OSError, ValueError):
        return None

    return resolved


def cleanup_expired_projects(
    retention_hours: int = 24,
    *,
    dry_run: bool = False,
) -> int:
    """Удалить устаревшие проекты и их файлы; вернуть число проектов.

    Не удаляет проекты с активными render-задачами.
    При dry_run=True только считает подходящие проекты.
    """
    if retention_hours < 0:
        raise ValueError("retention_hours must be non-negative")

    data_dir = get_settings().data_dir.resolve()
    cutoff = datetime.now(timezone.utc) - timedelta(hours=retention_hours)
    removed = 0

    with new_session() as session:
        projects = session.scalars(
            select(ProjectRecord).where(ProjectRecord.updated_at < cutoff)
        ).all()

        for project in projects:
            jobs = session.scalars(
                select(RenderJobRecord).where(
                    RenderJobRecord.project_id == project.id
                )
            ).all()

            if any(job.status in ACTIVE_STATUSES for job in jobs):
                continue

            paths = [
                _safe_data_path(project.audio_path, data_dir),
                *(
                    _safe_data_path(job.output_path, data_dir)
                    for job in jobs
                ),
            ]

            if dry_run:
                removed += 1
                continue

            # Удаляем записи проекта и связанные строки/задачи.
            session.execute(
                LyricLineRecord.__table__.delete().where(
                    LyricLineRecord.project_id == project.id
                )
            )
            session.execute(
                RenderJobRecord.__table__.delete().where(
                    RenderJobRecord.project_id == project.id
                )
            )
            session.delete(project)
            session.flush()

            # Удаляем только файлы, проверенные на принадлежность DATA_DIR.
            for path in paths:
                if path is not None and path.is_file():
                    path.unlink()

            removed += 1

        if not dry_run:
            session.commit()

    return removed
