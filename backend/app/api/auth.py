"""Регистрация и вход в личный кабинет через серверную сессию."""

from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from ipaddress import ip_address
from math import ceil
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy.exc import IntegrityError
from starlette.types import Message

from app.config import get_settings
from app.db import new_session
from app.services.accounts import (
    SESSION_COOKIE,
    SESSION_SECONDS,
    authenticate,
    create_session,
    load_session_username,
    make_account,
    revoke_session,
)

ATTEMPT_WINDOW_SECONDS = 5 * 60
MAX_ATTEMPT_KEYS = 4096
MAX_BODY_BYTES = 4096
_attempt_lock = Lock()
_attempt_window = -1
_attempts: OrderedDict[tuple[str, str], int] = OrderedDict()
_password_slots = BoundedSemaphore(4)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    password: SecretStr = Field(min_length=6, max_length=128)

    @field_validator("username", mode="before")
    @classmethod
    def strip_username(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        return value.lower()

    @field_validator("password", mode="before")
    @classmethod
    def check_password_encoding(cls, value: Any) -> Any:
        if isinstance(value, str):
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError("Пароль содержит недопустимый символ.") from None
        return value


class RegistrationCredentials(Credentials):
    password: SecretStr = Field(min_length=6, max_length=64)


class AccountResponse(BaseModel):
    username: str


def _error(status: int, code: str, message: str, retry_after: int | None = None) -> HTTPException:
    headers = {"Cache-Control": "no-store"}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return HTTPException(
        status_code=status,
        detail={"code": code, "message": message, "field": None},
        headers=headers,
    )


class AuthRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()

        async def handle_auth(request: Request) -> Response:
            if request.method != "POST":
                return await handle(request)

            # Cross-origin browser requests cannot set this header without a CORS preflight.
            if request.headers.get("x-rzt-auth") != "1":
                raise _error(403, "AUTH_REQUEST_REJECTED", "Запрос авторизации отклонён.")
            try:
                length = int(request.headers.get("content-length", "0"))
            except ValueError:
                raise _error(400, "AUTH_REQUEST_REJECTED", "Некорректный запрос.") from None
            if length > MAX_BODY_BYTES:
                raise _error(413, "AUTH_BODY_TOO_LARGE", "Запрос авторизации слишком большой.")

            received = 0

            async def receive() -> Message:
                nonlocal received
                message = await request.receive()
                received += len(message.get("body", b""))
                if received > MAX_BODY_BYTES:
                    raise _error(413, "AUTH_BODY_TOO_LARGE", "Запрос авторизации слишком большой.")
                return message

            return await handle(Request(request.scope, receive))

        return handle_auth


router = APIRouter(prefix="/auth", tags=["auth"], route_class=AuthRoute)


def _limit_attempts(request: Request, username: str) -> None:
    global _attempt_window
    if request.client is None:
        return
    try:
        address = ip_address(request.client.host)
    except ValueError:
        return
    # A private proxy peer may represent every user. Apply persistent limits only to resolved IPs.
    if not (address.is_global or address.is_loopback):
        return
    key = (str(address), username)
    now = monotonic()
    window = int(now // ATTEMPT_WINDOW_SECONDS)
    with _attempt_lock:
        if window != _attempt_window:
            _attempts.clear()
            _attempt_window = window
        count = _attempts.get(key, 0)
        if count >= 12:
            raise _error(
                429,
                "AUTH_RATE_LIMITED",
                "Слишком много попыток. Повторите позже.",
                ceil(ATTEMPT_WINDOW_SECONDS - now % ATTEMPT_WINDOW_SECONDS),
            )
        _attempts[key] = count + 1
        _attempts.move_to_end(key)
        if len(_attempts) > MAX_ATTEMPT_KEYS:
            _attempts.popitem(last=False)


@contextmanager
def _password_slot() -> Iterator[None]:
    if not _password_slots.acquire(blocking=False):
        raise _error(429, "AUTH_RATE_LIMITED", "Слишком много попыток. Повторите позже.", 1)
    try:
        yield
    finally:
        _password_slots.release()


def _set_session_cookie(response: Response, token: str) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_SECONDS,
        httponly=True,
        secure=get_settings().session_cookie_secure,
        samesite="strict",
    )


@router.post("/register", status_code=201)
def register(
    payload: RegistrationCredentials, request: Request, response: Response
) -> AccountResponse:
    _limit_attempts(request, payload.username)
    with _password_slot():
        account = make_account(payload.username, payload.password.get_secret_value())
    with new_session() as db:
        db.add(account)
        try:
            db.flush()
        except IntegrityError as error:
            raise _error(409, "USERNAME_TAKEN", "Этот логин уже занят.") from error
        token = create_session(db, account.id, request.cookies.get(SESSION_COOKIE))
        db.commit()
    _set_session_cookie(response, token)
    return AccountResponse(username=payload.username)


@router.post("/login")
def login(payload: Credentials, request: Request, response: Response) -> AccountResponse:
    _limit_attempts(request, payload.username)
    with new_session() as db:
        with _password_slot():
            account = authenticate(db, payload.username, payload.password.get_secret_value())
        if account is None:
            raise _error(401, "INVALID_CREDENTIALS", "Неверный логин или пароль.")
        token = create_session(db, account.id, request.cookies.get(SESSION_COOKIE))
        db.commit()
    _set_session_cookie(response, token)
    return AccountResponse(username=payload.username)


def require_account(request: Request) -> str:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with new_session() as db:
            username = load_session_username(db, token)
        if username is not None:
            return username
    raise _error(401, "AUTH_REQUIRED", "Войдите в аккаунт.")


@router.get("/session")
def session(request: Request, response: Response) -> AccountResponse:
    username = require_account(request)
    response.headers["Cache-Control"] = "no-store"
    return AccountResponse(username=username)


@router.post("/logout")
def logout(request: Request, response: Response) -> dict[str, bool]:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with new_session() as db:
            revoke_session(db, token)
            db.commit()
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(
        SESSION_COOKIE,
        httponly=True,
        secure=get_settings().session_cookie_secure,
        samesite="strict",
    )
    return {"ok": True}
