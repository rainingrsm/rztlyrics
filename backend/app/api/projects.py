"""B1: проекты и сохранение черновика с проверкой владельца."""

from hashlib import sha256
from uuid import UUID

from fastapi import APIRouter, Cookie, HTTPException

from app.schemas.projects import LyricsUpdate, ProjectResponse
from app.services.accounts import SESSION_COOKIE
from app.services.projects import create_project as create_project_service
from app.services.projects import load_project, save_draft

router = APIRouter(tags=["projects"])


def _owner_hash(session_token: str | None) -> str:
    if not session_token:
        raise HTTPException(status_code=401, detail="Требуется авторизация")
    return sha256(session_token.encode()).hexdigest()


@router.post("/projects", response_model=ProjectResponse, status_code=201)
def create_project(
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> ProjectResponse:
    owner_session_hash = _owner_hash(session_token)
    return create_project_service(owner_session_hash)


@router.get("/projects/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: UUID,
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> ProjectResponse:
    owner_session_hash = _owner_hash(session_token)
    return load_project(project_id, owner_session_hash)


@router.put("/projects/{project_id}/lyrics", response_model=ProjectResponse)
def save_lyrics(
    project_id: UUID,
    payload: LyricsUpdate,
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> ProjectResponse:
    owner_session_hash = _owner_hash(session_token)
    return save_draft(project_id, owner_session_hash, payload)
