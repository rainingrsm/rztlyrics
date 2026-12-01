"""B1: хранение проектов. На каждом чтении проверяется владелец."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import delete, select

from app.db import new_session
from app.models.entities import LyricLineRecord, ProjectRecord
from app.schemas.projects import LyricsUpdate, ProjectResponse


def _to_response(project: ProjectRecord, lines: list[LyricLineRecord]) -> ProjectResponse:
    """Преобразовать записи БД в DTO, не раскрывая внутренний audio_path."""
    return ProjectResponse(
        id=UUID(project.id),
        style=project.style,
        duration_ms=project.duration_ms,
        audio_url=(f"/api/v1/projects/{project.id}/audio" if project.audio_path else None),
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
        latest_job_id=UUID(project.latest_job_id) if project.latest_job_id else None,
        revision=project.revision,
    )


def _get_owned_project(session, project_id: UUID, owner_session_hash: str) -> ProjectRecord:
    project = session.scalar(
        select(ProjectRecord).where(
            ProjectRecord.id == str(project_id),
            ProjectRecord.owner_session_hash == owner_session_hash,
        )
    )
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def create_project(owner_session_hash: str) -> ProjectResponse:
    project = ProjectRecord(
        id=str(uuid4()),
        owner_session_hash=owner_session_hash,
        style="brat",
        revision=0,
    )

    with new_session() as session:
        session.add(project)
        session.commit()
        session.refresh(project)
        return _to_response(project, [])


def load_project(project_id: UUID, owner_session_hash: str) -> ProjectResponse:
    with new_session() as session:
        project = _get_owned_project(session, project_id, owner_session_hash)
        lines = list(
            session.scalars(
                select(LyricLineRecord)
                .where(LyricLineRecord.project_id == project.id)
                .order_by(LyricLineRecord.position)
            )
        )
        return _to_response(project, lines)


def save_draft(
    project_id: UUID,
    owner_session_hash: str,
    draft: LyricsUpdate,
) -> ProjectResponse:
    with new_session() as session:
        project = _get_owned_project(session, project_id, owner_session_hash)

        # Сначала проверяем доступ и заменяем строки в одной транзакции.
        session.execute(delete(LyricLineRecord).where(LyricLineRecord.project_id == project.id))

        project.style = draft.style
        project.revision += 1
        project.updated_at = datetime.now(timezone.utc)

        for position, line in enumerate(draft.lines):
            session.add(
                LyricLineRecord(
                    project_id=project.id,
                    id=line.id,
                    position=position,
                    text=line.text,
                    start_ms=line.start_ms,
                    end_ms=line.end_ms,
                    word_timings=(
                        [word.model_dump() for word in line.word_timings]
                        if line.word_timings is not None
                        else None
                    ),
                )
            )

        session.commit()
        session.refresh(project)

        lines = list(
            session.scalars(
                select(LyricLineRecord)
                .where(LyricLineRecord.project_id == project.id)
                .order_by(LyricLineRecord.position)
            )
        )
        return _to_response(project, lines)
