"""B2: запуск фоновой генерации по сохранённому снимку проекта."""

from hashlib import sha256
from uuid import UUID

from fastapi import APIRouter, Cookie, HTTPException

from app.schemas.jobs import RenderAccepted
from app.services.accounts import SESSION_COOKIE
from app.services.renders import enqueue_render

router = APIRouter(tags=["renders"])


@router.post(
    "/projects/{project_id}/renders",
    response_model=RenderAccepted,
    status_code=202,
)
def start_render(
    project_id: UUID,
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> RenderAccepted:
    """Проверить сессию и поставить рендер в очередь."""
    if not session_token:
        raise HTTPException(status_code=401, detail="Требуется авторизация")

    owner_session_hash = sha256(session_token.encode()).hexdigest()
    return enqueue_render(project_id, owner_session_hash)
