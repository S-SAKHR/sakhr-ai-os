"""Unified HS256 JWT / Bearer operator authentication, PBKDF2 password hashing, and middleware."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

PUBLIC_PATH_PREFIXES = (
    "/health",
    "/api/v1/health",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/favicon.ico",
    "/console",
    "/api/v1/auth/bootstrap",
    "/api/v1/auth/login",
    "/api/v1/system/capabilities",
)

_WEAK_SECRET_SUBSTRINGS = (
    "changeme",
    "replace-with",
    "default",
    "dev-secret",
    "dev_secret",
    "supersecret",
    "secret-key",
    "password",
    "123456",
    "test-secret",
)


class OperatorPrincipal(BaseModel):
    """Authenticated (or local dev) operator context attached to request.state.operator."""

    model_config = ConfigDict(extra="forbid")

    operator_id: str
    role: str = "operator"
    auth_mode: str = "jwt"
    issued_at: datetime | None = None
    expires_at: datetime | None = None


class TokenValidationError(ValueError):
    """Raised when a bearer token is malformed, expired, or has an invalid signature."""


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def hash_password(password: str, *, iterations: int = 210_000) -> str:
    """Hash an operator password using PBKDF2-HMAC-SHA256 with a 16-byte random salt."""
    if not password:
        raise ValueError("Password cannot be empty.")
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${_b64url_encode(salt)}${_b64url_encode(dk)}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    if not password or not stored_hash:
        return False
    parts = stored_hash.strip().split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iterations = int(parts[1])
        salt = _b64url_decode(parts[2])
        expected = _b64url_decode(parts[3])
    except Exception:
        return False
    if iterations < 10_000:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(candidate, expected)


def is_weak_jwt_secret(secret: str | None) -> bool:
    """Return True if the JWT secret is missing, short, low-entropy, or a known default."""
    if not secret:
        return True
    cleaned = secret.strip()
    if len(cleaned) < 32:
        return True
    if len(set(cleaned)) < 8:
        return True
    low = cleaned.lower()
    return any(marker in low for marker in _WEAK_SECRET_SUBSTRINGS)


_DEV_PROCESS_SECRET = secrets.token_urlsafe(32)


def resolve_jwt_secret(configured_secret: str | None, env: str) -> str:
    """Validate JWT secret strictly in production; allow ephemeral dev secret in non-prod."""
    if env.lower() == "production":
        if is_weak_jwt_secret(configured_secret):
            raise RuntimeError(
                "JWT_SECRET / SAKHR_JWT_SECRET must be >= 32 high-entropy characters "
                "and non-default when ENVIRONMENT=production."
            )
        return configured_secret.strip()  # type: ignore[union-attr]

    if configured_secret and len(configured_secret.strip()) >= 16:
        return configured_secret.strip()
    return _DEV_PROCESS_SECRET


def issue_operator_jwt(
    *,
    operator_id: str,
    secret: str,
    role: str = "operator",
    ttl_seconds: int = 86400,
) -> tuple[str, datetime]:
    """Sign a standard HS256 JWT for an operator."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(seconds=ttl_seconds)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": operator_id,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    encoded_header = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    encoded_payload = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{encoded_header}.{encoded_payload}.{_b64url_encode(sig)}", exp


def verify_operator_jwt(token: str, secret: str) -> OperatorPrincipal:
    """Verify an HS256 JWT signature and expiration."""
    parts = token.split(".")
    if len(parts) != 3:
        raise TokenValidationError("Malformed JWT token.")

    encoded_header, encoded_payload, encoded_sig = parts
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        provided_sig = _b64url_decode(encoded_sig)
        header = json.loads(_b64url_decode(encoded_header))
        payload = json.loads(_b64url_decode(encoded_payload))
    except Exception as exc:
        raise TokenValidationError("Unable to decode JWT segments.") from exc

    if header.get("alg") != "HS256":
        raise TokenValidationError("Unsupported JWT algorithm.")
    if not hmac.compare_digest(expected_sig, provided_sig):
        raise TokenValidationError("Invalid JWT signature.")

    exp_ts = payload.get("exp")
    if exp_ts is None:
        raise TokenValidationError("JWT missing 'exp' claim.")
    now_ts = int(datetime.now(timezone.utc).timestamp())
    if int(exp_ts) < now_ts:
        raise TokenValidationError("JWT token has expired.")

    sub = str(payload.get("sub") or "").strip()
    if not sub:
        raise TokenValidationError("JWT missing 'sub' claim.")

    iat_ts = payload.get("iat")
    return OperatorPrincipal(
        operator_id=sub,
        role=str(payload.get("role") or "operator"),
        auth_mode="jwt",
        issued_at=datetime.fromtimestamp(int(iat_ts), tz=timezone.utc) if iat_ts else None,
        expires_at=datetime.fromtimestamp(int(exp_ts), tz=timezone.utc),
    )


def _is_public_path(path: str) -> bool:
    if path == "/":
        return True
    return any(path == prefix or path.startswith(prefix + "/") for prefix in PUBLIC_PATH_PREFIXES)


def attach_operator_auth_middleware(app: Any, *, require_auth: bool, jwt_secret: str) -> None:
    """Attach unified bearer JWT verification middleware to a FastAPI app."""

    @app.middleware("http")
    async def operator_auth_middleware(request: Request, call_next: Any):
        if request.method == "OPTIONS":
            return await call_next(request)

        auth_header = request.headers.get("Authorization")
        if auth_header:
            if not auth_header.lower().startswith("bearer "):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Authorization header must use Bearer scheme."},
                    headers={"WWW-Authenticate": "Bearer"},
                )
            token = auth_header.split(" ", 1)[1].strip()
            try:
                request.state.operator = verify_operator_jwt(token, jwt_secret)
            except TokenValidationError as exc:
                return JSONResponse(
                    status_code=401,
                    content={"detail": str(exc)},
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return await call_next(request)

        if require_auth and not _is_public_path(request.url.path):
            return JSONResponse(
                status_code=401,
                content={"detail": "Operator bearer token required."},
                headers={"WWW-Authenticate": "Bearer"},
            )

        request.state.operator = OperatorPrincipal(
            operator_id="local_dev_operator",
            role="operator",
            auth_mode="dev_bypass",
        )
        return await call_next(request)
