"""B1: upload and serve audio; file type is determined from its contents."""

from uuid import UUID

from fastapi import APIRouter, Request, UploadFile
from fastapi.responses import FileResponse

from app.schemas.projects import ProjectResponse
from app.services.audio import get_audio_path, store_audio
from app.services.projects import load_project
from app.services.sessions import require_session

router = APIRouter(tags=["audio"])


@router.post("/projects/{project_id}/audio", response_model=ProjectResponse)
async def upload_audio(project_id: UUID, request: Request, file: UploadFile) -> ProjectResponse:
    """Stream, validate, and attach audio to the current session's project."""
    owner_session_hash = require_session(request)
    await store_audio(project_id, file, owner_session_hash)
    return load_project(project_id, owner_session_hash)


@router.get("/projects/{project_id}/audio", response_class=FileResponse)
def get_audio(project_id: UUID, request: Request) -> FileResponse:
    """Serve stored audio only after checking the anonymous project owner."""
    path = get_audio_path(project_id, require_session(request))
    media_type = "audio/mpeg" if path.suffix == ".mp3" else "audio/wav"
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Accept-Ranges": "bytes", "Cache-Control": "private, no-store"},
    )
