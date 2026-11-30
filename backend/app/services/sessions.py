"""B1: анонимная сессия без регистрации. Не доверять UUID проекта как авторизации."""

import hashlib
import secrets

from fastapi import HTTPException, Request, Response

SESSION_COOKIE = "rzt_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 дней


def _hash_session(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def get_or_create_session(request: Request, response: Response) -> str:
    """Вернуть hash cookie; при её отсутствии создать новую сессию."""
    token = request.cookies.get(SESSION_COOKIE)

    if not token:
        token = secrets.token_urlsafe(32)
        response.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            max_age=SESSION_MAX_AGE,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
        )

    return _hash_session(token)


def require_session(request: Request) -> str:
    """Вернуть hash существующей cookie; не создавать сессию для GET."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=404, detail="Project not found")

    return _hash_session(token)
