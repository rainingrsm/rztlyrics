from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.api import auth
from app.config import get_settings
from app.db import get_engine, new_session
from app.main import app
from app.models.accounts import AccountRecord, AccountSessionRecord
from app.services.accounts import SESSION_COOKIE, SESSION_SECONDS, make_account

AUTH = "/api/v1/auth"
HEADERS = {"X-RZT-Auth": "1"}
PASSWORD = "  test case password  "
CLIENT_IP = "93.184.216.35"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    get_settings.cache_clear()
    get_engine.cache_clear()
    auth._attempts.clear()
    try:
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        command.upgrade(config, "head")
        with TestClient(
            app, base_url="https://testserver", client=(CLIENT_IP, 50000)
        ) as test_client:
            yield test_client
    finally:
        get_engine().dispose()
        get_engine.cache_clear()
        get_settings.cache_clear()


def test_account_cookie_rotation_and_logout(client):
    assert client.get(f"{AUTH}/session").status_code == 401
    response = client.post(
        f"{AUTH}/register",
        json={"username": "  Mix.Studio  ", "password": PASSWORD},
        headers=HEADERS,
    )
    assert response.status_code == 201
    assert response.json() == {"username": "mix.studio"}
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"]
    assert {"HttpOnly", "Path=/", "SameSite=strict", "Secure"}.issubset(
        part.strip() for part in cookie.split(";")
    )
    assert f"Max-Age={SESSION_SECONDS}" in cookie
    token = client.cookies[SESSION_COOKIE]

    with new_session() as db:
        account = db.scalars(select(AccountRecord)).one()
        session = db.scalars(select(AccountSessionRecord)).one()
        assert account.password_hash != PASSWORD
        assert len(account.password_salt) == 32
        assert sha256(token.encode()).hexdigest() == session.token_hash

    response = client.get(f"{AUTH}/session")
    assert response.json() == {"username": "mix.studio"}
    assert response.headers["cache-control"] == "no-store"
    login = client.post(
        f"{AUTH}/login", json={"username": "MIX.STUDIO", "password": PASSWORD}, headers=HEADERS
    )
    assert login.status_code == 200
    assert login.json() == {"username": "mix.studio"}
    assert client.cookies[SESSION_COOKIE] != token

    with TestClient(app, base_url="https://testserver") as other:
        other.cookies.set(SESSION_COOKIE, token)
        assert other.get(f"{AUTH}/session").status_code == 401
        other.cookies.set(SESSION_COOKIE, client.cookies[SESSION_COOKIE])
        assert other.get(f"{AUTH}/session").status_code == 200
        assert client.post(f"{AUTH}/logout", headers=HEADERS).json() == {"ok": True}
        assert other.get(f"{AUTH}/session").status_code == 401
    assert client.get(f"{AUTH}/session").status_code == 401


def test_invalid_login_and_duplicate_registration(client):
    valid = {"username": "Studio", "password": PASSWORD}
    response = client.post(f"{AUTH}/register", json=valid, headers=HEADERS)
    assert response.status_code == 201
    duplicate = client.post(f"{AUTH}/register", json=valid, headers=HEADERS)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "USERNAME_TAKEN"
    wrong = client.post(
        f"{AUTH}/login", json=valid | {"password": PASSWORD.strip()}, headers=HEADERS
    )
    unknown = client.post(f"{AUTH}/login", json=valid | {"username": "Unknown"}, headers=HEADERS)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert "set-cookie" not in wrong.headers


@pytest.mark.parametrize(
    ("field", "value"), [("username", "другое"), ("password", "short"), ("password", "a" * 65)]
)
def test_validation_rejects_invalid_fields(client, field, value):
    payload = {"username": "studio", "password": PASSWORD} | {field: value}
    response = client.post(f"{AUTH}/register", json=payload, headers=HEADERS)
    assert response.status_code == 422
    assert response.json()["error"]["field"] == field
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize("length", [6, 64])
def test_registration_and_login_at_password_length_limits(client, length):
    payload = {"username": "studio", "password": "🙂" * length}
    assert client.post(f"{AUTH}/register", json=payload, headers=HEADERS).status_code == 201
    assert client.post(f"{AUTH}/login", json=payload, headers=HEADERS).status_code == 200


def test_login_accepts_legacy_password_longer_than_registration_limit(client):
    password = "a" * 128
    with new_session() as db:
        db.add(make_account("studio", password))
        db.commit()

    payload = {"username": "studio", "password": password}
    assert client.post(f"{AUTH}/login", json=payload, headers=HEADERS).status_code == 200


def test_password_with_lone_surrogate_is_rejected(client):
    response = client.post(
        f"{AUTH}/register",
        content=rb'{"username":"studio","password":"abcdefghijklmnop\ud800"}',
        headers=HEADERS | {"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["field"] == "password"
    assert "abcdefghijklmnop" not in response.text


@pytest.mark.parametrize("streamed", [False, True])
def test_rejects_oversized_body_before_parsing(client, streamed):
    body = b" " * (auth.MAX_BODY_BYTES + 1)
    response = client.post(
        f"{AUTH}/login",
        content=iter([body[:2000], body[2000:]]) if streamed else body,
        headers=HEADERS | {"Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "AUTH_BODY_TOO_LARGE"


@pytest.mark.parametrize("route", ["register", "login", "logout"])
def test_mutations_require_custom_header(client, route):
    response = client.post(f"{AUTH}/{route}", json={"username": "studio", "password": PASSWORD})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "AUTH_REQUEST_REJECTED"


def test_expired_session_is_rejected(client):
    credentials = {"username": "studio", "password": PASSWORD}
    assert client.post(f"{AUTH}/register", json=credentials, headers=HEADERS).status_code == 201
    with new_session() as db:
        db.execute(update(AccountSessionRecord).values(expires_at=0))
        db.commit()
    assert client.get(f"{AUTH}/session").status_code == 401


def test_attempt_limit_has_retry_after(client, monkeypatch):
    monkeypatch.setattr(auth, "monotonic", lambda: 600)
    monkeypatch.setattr(auth, "authenticate", lambda *_args: None)
    payload = {"username": "studio", "password": PASSWORD}
    for _ in range(12):
        assert client.post(f"{AUTH}/login", json=payload, headers=HEADERS).status_code == 401
    limited = client.post(
        f"{AUTH}/login", json=payload, headers=HEADERS | {"X-Forwarded-For": "93.184.216.36"}
    )
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "300"
    assert limited.json()["error"]["code"] == "AUTH_RATE_LIMITED"
    with TestClient(app, base_url="https://testserver", client=("93.184.216.36", 50000)) as other:
        response = other.post(f"{AUTH}/login", json=payload, headers=HEADERS)
        assert response.status_code == 401
    response = client.post(f"{AUTH}/login", json=payload | {"username": "other"}, headers=HEADERS)
    assert response.status_code == 401
    monkeypatch.setattr(auth, "monotonic", lambda: 900)
    assert client.post(f"{AUTH}/login", json=payload, headers=HEADERS).status_code == 401


def test_unresolved_proxy_peer_is_not_a_shared_lockout(client, monkeypatch):
    monkeypatch.setattr(auth, "authenticate", lambda *_args: None)
    with TestClient(app, base_url="https://testserver", client=("172.20.0.2", 50000)) as proxy:
        payload = {"username": "studio", "password": PASSWORD}
        for _ in range(13):
            response = proxy.post(f"{AUTH}/login", json=payload, headers=HEADERS)
            assert response.status_code == 401
    assert not auth._attempts


def test_password_slots_recover_after_saturation(client, monkeypatch):
    monkeypatch.setattr(auth, "authenticate", lambda *_args: None)
    payload = {"username": "studio", "password": PASSWORD}
    with ExitStack() as stack:
        for _ in range(4):
            stack.enter_context(auth._password_slot())
        limited = client.post(f"{AUTH}/login", json=payload, headers=HEADERS)
        assert limited.status_code == 429
        assert limited.headers["retry-after"] == "1"
    assert client.post(f"{AUTH}/login", json=payload, headers=HEADERS).status_code == 401
