"""JWT access authentication with rotating, in-memory refresh sessions.

Demo credentials are configured with ATLAS_AUTH_USERNAME/PASSWORD.
Access tokens are short-lived JWTs. Refresh tokens are opaque random values;
only their SHA-256 hashes are retained by this single-process API.
"""

import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass
from typing import Annotated, Any

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field


@dataclass(frozen=True, slots=True)
class AuthConfig:
    username: str
    password: str
    secret: str
    access_minutes: int
    refresh_days: int

    @classmethod
    def from_env(cls) -> "AuthConfig":
        secret = os.getenv(
            "ATLAS_JWT_SECRET", "local-development-only-change-this-secret"
        )
        if len(secret) < 32:
            raise ValueError("ATLAS_JWT_SECRET must contain at least 32 characters")
        return cls(
            username=os.getenv("ATLAS_AUTH_USERNAME", "atlas"),
            password=os.getenv("ATLAS_AUTH_PASSWORD", "atlas-demo-password"),
            secret=secret,
            access_minutes=max(1, int(os.getenv("ATLAS_ACCESS_TOKEN_MINUTES", "10"))),
            refresh_days=max(1, int(os.getenv("ATLAS_REFRESH_TOKEN_DAYS", "7"))),
        )


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    refresh_token: str = Field(min_length=20, max_length=512)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_expires_in: int
    username: str


class CurrentUser(BaseModel):
    username: str
    session_id: str


router = APIRouter(prefix="/auth", tags=["authentication"])
bearer_scheme = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]


def unauthorized(detail: str = "Authentication required or token expired.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_refresh_token(session_id: str) -> str:
    # session id allows O(1) lookup; the secret part is high entropy and never stored.
    return f"{session_id}.{secrets.token_urlsafe(48)}"


def _create_access_token(config: AuthConfig, session_id: str, now: int) -> str:
    expires_at = now + config.access_minutes * 60
    return jwt.encode(
        {"sub": config.username, "jti": session_id, "iat": now, "exp": expires_at},
        config.secret,
        algorithm="HS256",
    )


def _token_response(
    config: AuthConfig,
    username: str,
    session_id: str,
    refresh_token: str,
    now: int,
    refresh_expires_at: int,
) -> TokenResponse:
    return TokenResponse(
        access_token=_create_access_token(config, session_id, now),
        refresh_token=refresh_token,
        expires_in=config.access_minutes * 60,
        refresh_expires_in=max(0, refresh_expires_at - now),
        username=username,
    )


async def get_current_user(request: Request, credentials: Credentials) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized()
    config: AuthConfig = request.app.state.auth_config
    try:
        payload: dict[str, Any] = jwt.decode(
            credentials.credentials,
            config.secret,
            algorithms=["HS256"],
            options={"require": ["exp", "iat", "sub", "jti"]},
        )
    except jwt.InvalidTokenError as exc:
        raise unauthorized() from exc

    username, session_id = payload.get("sub"), payload.get("jti")
    if not isinstance(username, str) or not isinstance(session_id, str):
        raise unauthorized()

    async with request.app.state.auth_lock:
        session = request.app.state.auth_sessions.get(session_id)
        if (
            session is None
            or session["username"] != username
            or session["expires_at"] <= int(time.time())
        ):
            raise unauthorized()
    return CurrentUser(username=username, session_id=session_id)


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request) -> TokenResponse:
    config: AuthConfig = request.app.state.auth_config
    if not (
        hmac.compare_digest(body.username, config.username)
        and hmac.compare_digest(body.password, config.password)
    ):
        raise unauthorized("Invalid username or password.")

    now = int(time.time())
    session_id = secrets.token_urlsafe(24)
    refresh_token = _new_refresh_token(session_id)
    refresh_expires_at = now + config.refresh_days * 24 * 60 * 60
    async with request.app.state.auth_lock:
        request.app.state.auth_sessions[session_id] = {
            "username": config.username,
            "expires_at": refresh_expires_at,
            "refresh_token_hash": _hash_refresh_token(refresh_token),
            "used_refresh_token_hashes": set(),
        }
    return _token_response(
        config, config.username, session_id, refresh_token, now, refresh_expires_at
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest, request: Request) -> TokenResponse:
    """Rotate the refresh token and issue a new short-lived access JWT."""
    config: AuthConfig = request.app.state.auth_config
    try:
        session_id, _secret = body.refresh_token.split(".", 1)
    except ValueError as exc:
        raise unauthorized("Invalid refresh token.") from exc

    presented_hash = _hash_refresh_token(body.refresh_token)
    now = int(time.time())
    async with request.app.state.auth_lock:
        session = request.app.state.auth_sessions.get(session_id)
        if session is None or session["expires_at"] <= now:
            request.app.state.auth_sessions.pop(session_id, None)
            raise unauthorized("Refresh session expired. Please sign in again.")

        if hmac.compare_digest(session["refresh_token_hash"], presented_hash):
            old_hash = session["refresh_token_hash"]
            new_refresh_token = _new_refresh_token(session_id)
            session["used_refresh_token_hashes"].add(old_hash)
            session["refresh_token_hash"] = _hash_refresh_token(new_refresh_token)
            # Sliding refresh expiry: active users receive another full refresh window.
            refresh_expires_at = now + config.refresh_days * 24 * 60 * 60
            session["expires_at"] = refresh_expires_at
            username = session["username"]
        elif presented_hash in session["used_refresh_token_hashes"]:
            # Reuse of a rotated token indicates replay; revoke the whole session.
            request.app.state.auth_sessions.pop(session_id, None)
            raise unauthorized("Refresh token reuse detected. Please sign in again.")
        else:
            raise unauthorized("Invalid refresh token.")

    return _token_response(
        config, username, session_id, new_refresh_token, now, refresh_expires_at
    )


@router.get("/me", response_model=CurrentUser)
async def me(user: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> None:
    async with request.app.state.auth_lock:
        request.app.state.auth_sessions.pop(user.session_id, None)
