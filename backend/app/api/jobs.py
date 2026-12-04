"""B2: состояние задания и защищённая выдача готового MP4."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, Response

from app.api.auth import require_account
from app.schemas.jobs import JobResponse
from app.services.renders import get_result_path, get_result_subtitles, load_job
from app.services.sessions import require_session

router = APIRouter(tags=["jobs"], dependencies=[Depends(require_account)])


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(job_id: UUID, request: Request) -> JobResponse:
    return load_job(job_id, require_session(request))


@router.get("/jobs/{job_id}/video", response_class=FileResponse)
def get_video(job_id: UUID, request: Request, download: bool = False) -> FileResponse:
    path = get_result_path(job_id, require_session(request))
    return FileResponse(
        path=path,
        media_type="video/mp4",
        filename=path.name,
        content_disposition_type="attachment" if download else "inline",
    )


@router.get("/jobs/{job_id}/subtitles", response_class=Response)
def get_subtitles(job_id: UUID, request: Request) -> Response:
    return Response(
        get_result_subtitles(job_id, require_session(request)),
        media_type="text/x-ssa",
        headers={"Content-Disposition": 'attachment; filename="subtitles.ass"'},
    )
