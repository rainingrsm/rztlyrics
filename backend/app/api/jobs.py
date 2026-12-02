"""B2: состояние задания и защищённая выдача готового MP4."""

from hashlib import sha256
from uuid import UUID

from fastapi import APIRouter, Cookie, HTTPException
from fastapi.responses import FileResponse

from app.schemas.jobs import JobResponse
from app.services.accounts import SESSION_COOKIE
from app.services.renders import get_result_path, load_job

router = APIRouter(tags=["jobs"])


def _owner_hash(session_token: str | None) -> str:
    if not session_token:
        raise HTTPException(status_code=401, detail="Требуется авторизация")
    return sha256(session_token.encode()).hexdigest()


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(
    job_id: UUID,
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> JobResponse:
    return load_job(job_id, _owner_hash(session_token))


@router.get("/jobs/{job_id}/video", response_class=FileResponse)
def get_video(
    job_id: UUID,
    download: bool = False,
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> FileResponse:
    path = get_result_path(job_id, _owner_hash(session_token))
    return FileResponse(
        path=path,
        media_type="video/mp4",
        filename=path.name,
        content_disposition_type="attachment" if download else "inline",
    )
