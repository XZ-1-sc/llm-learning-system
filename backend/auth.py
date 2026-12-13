import hmac
import os
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID, uuid4

import jwt
import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr

from backend.database import get_connection


router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False)
hasher = PasswordHasher()
dummy_hash = hasher.hash(secrets.token_urlsafe(32))
ISSUER = "llm-learning-system"
LOGIN_LIMIT = 10


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    password: SecretStr = Field(min_length=12, max_length=128)


class UserRead(BaseModel):
    id: UUID
    username: str


class TokenRead(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ActiveSession(BaseModel):
    user: UserRead
    token_id: UUID
    expires_at: datetime


def signing_key() -> str:
    key = os.getenv("JWT_SECRET", "").strip()
    if len(key.encode("utf-8")) < 32:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return key


@contextmanager
def auth_connection() -> Iterator[psycopg.Connection]:
    try:
        with get_connection() as connection:
            yield connection
    except (psycopg.Error, OSError, KeyError) as error:
        raise HTTPException(status_code=503, detail="Authentication storage is unavailable") from error


@router.post("/register", status_code=201)
def register(credentials: Credentials) -> UserRead:
    signing_key()
    username = credentials.username.lower()
    password = credentials.password.get_secret_value()
    if not password.strip():
        raise HTTPException(status_code=422, detail="Password cannot be blank")
    password_hash = hasher.hash(password)
    with auth_connection() as connection:
        row = connection.execute(
            """
            INSERT INTO users (username, password_hash) VALUES (%s, %s)
            ON CONFLICT (username) DO NOTHING RETURNING id
            """,
            (username, password_hash),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=409, detail="Username already taken")
    return UserRead(id=row[0], username=username)


def check_login_limit(connection: psycopg.Connection, request: Request, key: str) -> None:
    host = request.client.host if request.client else "unknown"
    source_hash = hmac.digest(key.encode(), f"login-limit:{host}".encode(), "sha256")
    connection.execute("DELETE FROM login_rate_limits WHERE reset_at <= CURRENT_TIMESTAMP")
    attempts, remaining = connection.execute(
        """
        INSERT INTO login_rate_limits (source_hash, attempts, reset_at)
        VALUES (%s, 1, CURRENT_TIMESTAMP + INTERVAL '60 seconds')
        ON CONFLICT (source_hash) DO UPDATE SET attempts = login_rate_limits.attempts + 1
        RETURNING attempts, CEIL(EXTRACT(EPOCH FROM reset_at - CURRENT_TIMESTAMP))::integer
        """,
        (source_hash,),
    ).fetchone()
    if attempts > LOGIN_LIMIT:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts",
            headers={"Retry-After": str(remaining)},
        )


@router.post("/login", responses={429: {"description": "Too many login attempts"}})
def login(credentials: Credentials, request: Request, response: Response) -> TokenRead:
    key = signing_key()
    with auth_connection() as connection:
        check_login_limit(connection, request, key)
        row = connection.execute(
            "SELECT id, password_hash FROM users WHERE username = %s",
            (credentials.username.lower(),),
        ).fetchone()
    try:
        hasher.verify(row[1] if row else dummy_hash, credentials.password.get_secret_value())
    except VerifyMismatchError:
        row = None
    if row is None:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": str(row[0]),
            "jti": str(uuid4()),
            "iss": ISSUER,
            "iat": now,
            "exp": now + timedelta(minutes=30),
        },
        key,
        algorithm="HS256",
    )
    response.headers["Cache-Control"] = "no-store"
    return TokenRead(access_token=token)


def current_session(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> ActiveSession:
    unauthorized = HTTPException(
        status_code=401, detail="Invalid or missing access token", headers={"WWW-Authenticate": "Bearer"}
    )
    if credentials is None:
        raise unauthorized
    try:
        claims = jwt.decode(
            credentials.credentials, signing_key(), algorithms=["HS256"],
            issuer=ISSUER, options={"require": ["sub", "jti", "iat", "exp"]},
        )
        user_id = UUID(claims["sub"])
        token_id = UUID(claims["jti"])
        expires_at = datetime.fromtimestamp(claims["exp"], tz=timezone.utc)
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError, OSError):
        raise unauthorized from None
    with auth_connection() as connection:
        row = connection.execute(
            """
            SELECT username FROM users
            WHERE id = %s AND NOT EXISTS (
                SELECT 1 FROM revoked_tokens WHERE token_id = %s
            )
            """,
            (user_id, token_id),
        ).fetchone()
    if row is None:
        raise unauthorized
    return ActiveSession(
        user=UserRead(id=user_id, username=row[0]), token_id=token_id, expires_at=expires_at
    )


CurrentSession = Annotated[ActiveSession, Depends(current_session)]


@router.post("/logout", status_code=204)
def logout(session: CurrentSession) -> Response:
    with auth_connection() as connection:
        connection.execute("DELETE FROM revoked_tokens WHERE expires_at <= CURRENT_TIMESTAMP")
        connection.execute(
            """
            INSERT INTO revoked_tokens (token_id, expires_at) VALUES (%s, %s)
            ON CONFLICT (token_id) DO NOTHING
            """,
            (session.token_id, session.expires_at),
        )
    return Response(status_code=204)


def current_user(session: CurrentSession) -> UserRead:
    return session.user


CurrentUser = Annotated[UserRead, Depends(current_user)]


@router.get("/me")
def read_current_user(user: CurrentUser) -> UserRead:
    return user
