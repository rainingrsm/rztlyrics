"""Пароли и серверные сессии аккаунтов."""

from hashlib import pbkdf2_hmac, sha256
from secrets import compare_digest, token_hex, token_urlsafe
from time import time

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.accounts import AccountRecord, AccountSessionRecord

SESSION_COOKIE = "rzt_account"
SESSION_SECONDS = 7 * 24 * 60 * 60
PASSWORD_ITERATIONS = 600_000


def hash_password(password: str, salt: str) -> str:
    return pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PASSWORD_ITERATIONS).hex()


def make_account(username: str, password: str) -> AccountRecord:
    salt = token_hex(16)
    return AccountRecord(
        username=username,
        password_salt=salt,
        password_hash=hash_password(password, salt),
    )


def authenticate(db: Session, username: str, password: str) -> AccountRecord | None:
    account = db.scalar(select(AccountRecord).where(AccountRecord.username == username))
    # Run the same password derivation when a username does not exist.
    salt = account.password_salt if account else "0" * 32
    expected_hash = account.password_hash if account else "0" * 64
    return account if compare_digest(hash_password(password, salt), expected_hash) else None


def _token_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def revoke_session(db: Session, token: str | None) -> None:
    if token:
        db.execute(
            delete(AccountSessionRecord).where(
                AccountSessionRecord.token_hash == _token_hash(token)
            )
        )


def create_session(db: Session, account_id: int, previous_token: str | None) -> str:
    now = int(time())
    revoke_session(db, previous_token)
    db.execute(delete(AccountSessionRecord).where(AccountSessionRecord.expires_at <= now))
    token = token_urlsafe(32)
    db.add(
        AccountSessionRecord(
            token_hash=_token_hash(token), account_id=account_id, expires_at=now + SESSION_SECONDS
        )
    )
    return token


def load_session_username(db: Session, token: str) -> str | None:
    return db.scalar(
        select(AccountRecord.username)
        .join(AccountSessionRecord)
        .where(
            AccountSessionRecord.token_hash == _token_hash(token),
            AccountSessionRecord.expires_at > int(time()),
        )
    )
