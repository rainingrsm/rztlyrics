"""B1: проекты и сохранение черновика; до реализации все операции возвращают 501."""

from uuid import UUID

from fastapi import APIRouter, Request, Response

from app.errors import not_implemented
from app.schemas.projects import LyricsUpdate, ProjectResponse
from app.services.projects import create_project as create_project_record
from app.services.projects import load_project
from app.services.sessions import get_or_create_session, require_session

router = APIRouter(tags=["projects"])


@router.post("/projects", response_model=ProjectResponse, status_code=201)
def create_project(request: Request, response: Response) -> ProjectResponse:
    """Create an owned project and issue its anonymous session cookie when needed."""
    owner_session_hash = get_or_create_session(request, response)
    return create_project_record(owner_session_hash)


@router.get("/projects/{project_id}", response_model=ProjectResponse)
def get_project(project_id: UUID, request: Request) -> ProjectResponse:
    """Load a project only for the browser session that created it."""
    owner_session_hash = require_session(request)
    return load_project(project_id, owner_session_hash)


@router.put("/projects/{project_id}/lyrics", response_model=ProjectResponse)
def save_lyrics(project_id: UUID, payload: LyricsUpdate) -> ProjectResponse:
    """TODO B1-03: атомарно сохранить draft и revision; проверить восстановление после F5."""
    not_implemented("B1", "сохранение строк и таймингов")
