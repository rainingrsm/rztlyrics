"""B1: owned projects and session-protected draft persistence."""

from uuid import UUID

from fastapi import APIRouter, Request, Response

from app.schemas.projects import AutoTimingsResponse, LyricsUpdate, ProjectResponse
from app.services.alignment import suggest_timings
from app.services.projects import create_project as create_project_record
from app.services.projects import load_project, save_draft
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
def save_lyrics(project_id: UUID, request: Request, payload: LyricsUpdate) -> ProjectResponse:
    """Save the current session's draft and return it only after the database commit."""
    owner_session_hash = require_session(request)
    return save_draft(project_id, owner_session_hash, payload)


@router.post("/projects/{project_id}/lyrics/auto-timings", response_model=AutoTimingsResponse)
def auto_timings(project_id: UUID, request: Request, payload: LyricsUpdate) -> AutoTimingsResponse:
    """Suggest timings for the submitted text in the current owner's project."""
    return suggest_timings(project_id, require_session(request), payload)
