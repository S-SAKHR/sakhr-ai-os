"""Operator JWT authentication login, bootstrap, and profile inspection routes."""

from __future__ import annotations

import hmac
from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from core.auth import (
    OperatorPrincipal,
    hash_password,
    issue_operator_jwt,
    verify_password,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class AuthLoginRequest(BaseModel):
    """Credentialed operator login payload."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(..., min_length=2, max_length=80)
    password: str = Field(..., min_length=1, max_length=256)


class AuthBootstrapRequest(BaseModel):
    """Safe local dev bootstrap or header-authenticated production bootstrap request."""

    model_config = ConfigDict(extra="forbid")

    operator_id: str = Field(default="studio_operator", min_length=2, max_length=80)
    role: str = Field(default="operator", pattern="^(operator|admin|viewer)$")
    bootstrap_secret: str | None = None


class AuthTokenResponse(BaseModel):
    """Issued HS256 bearer token response."""

    model_config = ConfigDict(extra="forbid")

    access_token: str
    token_type: str = "bearer"
    operator_id: str
    role: str
    expires_at: datetime
    auth_mode: str


@router.post("/login", response_model=AuthTokenResponse)
async def login_operator(
    payload: AuthLoginRequest,
    request: Request,
) -> AuthTokenResponse:
    """Authenticate an operator using PBKDF2-verified credentials from env or DB."""
    cfg = request.app.state.settings
    jwt_secret = request.app.state.jwt_secret
    repo = getattr(request.app.state, "repository", None)

    username = payload.username.strip()
    authenticated_role: str | None = None

    # 1. Check DB operator_users if repository supports it
    if repo is not None and hasattr(repo, "get_operator_user"):
        user_rec = repo.get_operator_user(username)
        if user_rec is not None and verify_password(payload.password, user_rec["password_hash"]):
            authenticated_role = str(user_rec.get("role") or "operator")

    # 2. Check environment-configured operator credentials
    if authenticated_role is None and hmac.compare_digest(username, cfg.operator_username.strip()):
        configured_hash = (cfg.operator_password_hash or "").strip()
        if configured_hash:
            if verify_password(payload.password, configured_hash):
                authenticated_role = "admin"
        elif cfg.operator_password:
            derived_hash = hash_password(cfg.operator_password, iterations=20_000)
            if verify_password(payload.password, derived_hash):
                authenticated_role = "admin"

    if authenticated_role is None:
        raise HTTPException(status_code=401, detail="Invalid operator credentials.")

    token, exp = issue_operator_jwt(
        operator_id=username,
        secret=jwt_secret,
        role=authenticated_role,
        ttl_seconds=cfg.jwt_ttl_seconds,
    )
    return AuthTokenResponse(
        access_token=token,
        operator_id=username,
        role=authenticated_role,
        expires_at=exp,
        auth_mode="login_pbkdf2",
    )


@router.post("/bootstrap", response_model=AuthTokenResponse)
async def bootstrap_operator_token(
    payload: AuthBootstrapRequest,
    request: Request,
    x_bootstrap_secret: str | None = Header(default=None, alias="X-Bootstrap-Secret"),
) -> AuthTokenResponse:
    """Issue a signed HS256 JWT in dev mode, or in production ONLY with X-Bootstrap-Secret."""
    cfg = request.app.state.settings
    jwt_secret = request.app.state.jwt_secret

    if cfg.env.lower() == "production":
        expected = (cfg.auth_bootstrap_secret or "").strip()
        provided = (x_bootstrap_secret or "").strip()
        if not expected or not provided or not hmac.compare_digest(expected, provided):
            raise HTTPException(
                status_code=403,
                detail="Bootstrap is disabled in production without a valid X-Bootstrap-Secret header.",
            )

    token, exp = issue_operator_jwt(
        operator_id=payload.operator_id.strip(),
        secret=jwt_secret,
        role=payload.role,
        ttl_seconds=cfg.jwt_ttl_seconds,
    )
    return AuthTokenResponse(
        access_token=token,
        operator_id=payload.operator_id.strip(),
        role=payload.role,
        expires_at=exp,
        auth_mode="bootstrap",
    )


@router.get("/me", response_model=OperatorPrincipal)
async def get_current_operator(request: Request) -> OperatorPrincipal:
    """Return the active operator identity from bearer JWT or dev bypass context."""
    operator = getattr(request.app.state, "default_operator", None)
    return getattr(request.state, "operator", operator) or OperatorPrincipal(
        operator_id="local_dev_operator",
        role="operator",
        auth_mode="dev_bypass",
    )
