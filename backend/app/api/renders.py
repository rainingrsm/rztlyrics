"""B2: запуск фоновой генерации по сохранённому снимку проекта."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.auth import require_account
from app.schemas.jobs import RenderAccepted
from app.services.renders import enqueue_render
from app.services.sessions import require_session

router = APIRouter(tags=["renders"], dependencies=[Depends(require_account)])


@router.post(
    "/projects/{project_id}/renders",
    response_model=RenderAccepted,
    status_code=202,
)
def start_render(project_id: UUID, request: Request) -> RenderAccepted:
    """Проверить сессию и поставить рендер в очередь."""
    return enqueue_render(project_id, require_session(request))
