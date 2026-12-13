"""OAuth 2.0 manager with least-privilege scopes, CSRF state, and encrypted TokenVault."""

from __future__ import annotations

import logging
import secrets
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, ConfigDict, Field

from core.contracts import ChannelRecord, OAuthTokenRecord, utc_now
from core.logging import get_logger, log_event
from core.security import TokenVault
from memory.repository import ManagerRepository

CANONICAL_SCOPE_MAP: dict[str, str] = {
    "youtube.readonly": "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.readonly": "https://www.googleapis.com/auth/youtube.readonly",
    "youtube.upload": "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.upload": "https://www.googleapis.com/auth/youtube.upload",
    "yt-analytics.readonly": "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly": "https://www.googleapis.com/auth/yt-analytics.readonly",
}

DEFAULT_LEAST_PRIVILEGE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


class OAuthSecurityError(PermissionError):
    """Raised when OAuth scopes, CSRF state, or callback exchange fail security policy."""


class OAuthTokenResponse(BaseModel):
    """Normalized OAuth token response returned by a token exchanger."""

    model_config = ConfigDict(extra="forbid")

    access_token: str = Field(..., min_length=4)
    refresh_token: str | None = None
    expires_in_seconds: int = Field(default=3600, ge=60)
    scopes: list[str] = Field(default_factory=list)


TokenExchanger = Callable[[str, str], Awaitable[OAuthTokenResponse]]
TokenRefresher = Callable[[str], Awaitable[OAuthTokenResponse]]


class YouTubeOAuthManager:
    """Manages least-privilege YouTube OAuth 2.0 flow and encrypted token persistence."""

    AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"

    def __init__(
        self,
        *,
        repository: ManagerRepository,
        vault: TokenVault,
        client_id: str | None = None,
        client_secret: str | None = None,
        redirect_uri: str = "http://127.0.0.1:8002/api/v1/youtube/channels/connect/callback",
        live_mode: bool = False,
        logger: logging.Logger | None = None,
    ) -> None:
        self.repository = repository
        self.vault = vault
        self.client_id = client_id or "sandbox-oauth-client"
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.live_mode = live_mode
        self.logger = logger or get_logger("sakhr.youtube.oauth")
        self._pending_states: dict[str, tuple[str, list[str], datetime]] = {}

    @staticmethod
    def validate_scopes(scopes: list[str] | None) -> list[str]:
        """Validate requested scopes against the strict least-privilege allowlist."""
        raw = scopes if scopes is not None else list(DEFAULT_LEAST_PRIVILEGE_SCOPES)
        if not raw:
            raise OAuthSecurityError("At least one least-privilege OAuth scope is required.")
        normalized: list[str] = []
        for scope in raw:
            canonical = CANONICAL_SCOPE_MAP.get(scope.strip())
            if canonical is None:
                raise OAuthSecurityError(
                    f"Scope '{scope}' violates least-privilege policy. Allowed: {sorted(set(CANONICAL_SCOPE_MAP.values()))}"
                )
            if canonical not in normalized:
                normalized.append(canonical)
        return normalized

    def generate_authorization_url(
        self,
        *,
        channel_hint: str = "primary",
        scopes: list[str] | None = None,
    ) -> tuple[str, str]:
        """Generate OAuth consent URL with a single-use CSRF state token."""
        validated_scopes = self.validate_scopes(scopes)
        state = secrets.token_urlsafe(24)
        self._pending_states[state] = (
            channel_hint,
            validated_scopes,
            utc_now() + timedelta(minutes=15),
        )
        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": " ".join(validated_scopes),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
        url = f"{self.AUTH_ENDPOINT}?{urlencode(params)}"
        log_event(
            self.logger,
            logging.INFO,
            "oauth_authorization_url_generated",
            channel_hint=channel_hint,
            scopes=validated_scopes,
        )
        return url, state

    async def handle_callback(
        self,
        *,
        code: str,
        state: str,
        channel_id: str,
        channel_title: str,
        handle: str,
        live_publish_allowed: bool = False,
        exchanger: TokenExchanger | None = None,
    ) -> ChannelRecord:
        """Verify CSRF state, exchange code, and store encrypted tokens in SQLite."""
        pending = self._pending_states.pop(state, None)
        if pending is None:
            raise OAuthSecurityError("Invalid or already-consumed OAuth CSRF state.")
        _hint, approved_scopes, state_expiry = pending
        if utc_now() > state_expiry:
            raise OAuthSecurityError("OAuth CSRF state expired.")
        if not code or len(code.strip()) < 3:
            raise OAuthSecurityError("Authorization code must not be empty.")

        token_exchanger = exchanger or self._default_exchanger
        token_resp = await token_exchanger(code, self.redirect_uri)
        granted_scopes = self.validate_scopes(token_resp.scopes or approved_scopes)
        refresh_token = token_resp.refresh_token or f"sandbox-refresh-{secrets.token_hex(12)}"

        channel = ChannelRecord(
            channel_id=channel_id,
            title=channel_title,
            handle=handle,
            default_privacy="private",
            live_publish_allowed=bool(live_publish_allowed and self.live_mode),
            status="connected",
        )
        self.repository.save_channel(channel)

        encrypted_access = self.vault.encrypt(token_resp.access_token)
        encrypted_refresh = self.vault.encrypt(refresh_token)
        expires_at = utc_now() + timedelta(seconds=token_resp.expires_in_seconds)

        self.repository.save_oauth_tokens(
            OAuthTokenRecord(
                channel_id=channel_id,
                encrypted_access_token=encrypted_access,
                encrypted_refresh_token=encrypted_refresh,
                scopes=granted_scopes,
                expires_at=expires_at,
            )
        )
        log_event(
            self.logger,
            logging.INFO,
            "oauth_channel_connected",
            channel_id=channel_id,
            scopes=granted_scopes,
            access_token=token_resp.access_token,
            refresh_token=refresh_token,
        )
        return channel

    async def get_valid_access_token(
        self,
        channel_id: str,
        *,
        refresher: TokenRefresher | None = None,
        refresh_margin_seconds: int = 60,
    ) -> str:
        """Decrypt access token, automatically refreshing and re-encrypting if expired."""
        record = self.repository.get_oauth_tokens(channel_id)
        if record is None:
            raise OAuthSecurityError(f"No OAuth tokens stored for channel '{channel_id}'.")

        now = utc_now()
        expires_at = (
            record.expires_at
            if record.expires_at.tzinfo is not None
            else record.expires_at.replace(tzinfo=timezone.utc)
        )
        if expires_at > now + timedelta(seconds=refresh_margin_seconds):
            return self.vault.decrypt(record.encrypted_access_token)

        plain_refresh = self.vault.decrypt(record.encrypted_refresh_token)
        token_refresher = refresher or self._default_refresher
        refreshed = await token_refresher(plain_refresh)
        new_refresh = refreshed.refresh_token or plain_refresh

        self.repository.save_oauth_tokens(
            OAuthTokenRecord(
                channel_id=channel_id,
                encrypted_access_token=self.vault.encrypt(refreshed.access_token),
                encrypted_refresh_token=self.vault.encrypt(new_refresh),
                scopes=record.scopes,
                expires_at=now + timedelta(seconds=refreshed.expires_in_seconds),
            )
        )
        log_event(
            self.logger,
            logging.INFO,
            "oauth_token_refreshed",
            channel_id=channel_id,
            access_token=refreshed.access_token,
        )
        return refreshed.access_token

    async def _default_exchanger(self, code: str, redirect_uri: str) -> OAuthTokenResponse:
        if not self.live_mode:
            return OAuthTokenResponse(
                access_token=f"sandbox-access-{secrets.token_hex(10)}",
                refresh_token=f"sandbox-refresh-{secrets.token_hex(12)}",
                expires_in_seconds=3600,
                scopes=list(DEFAULT_LEAST_PRIVILEGE_SCOPES),
            )
        if not self.client_secret:
            raise OAuthSecurityError("YM_YOUTUBE_CLIENT_SECRET is required when YOUTUBE_LIVE_MODE=true.")
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                self.TOKEN_ENDPOINT,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            resp.raise_for_status()
            data = resp.json()
        return OAuthTokenResponse(
            access_token=data["access_token"],
            refresh_token=data.get("refresh_token"),
            expires_in_seconds=int(data.get("expires_in", 3600)),
            scopes=str(data.get("scope", "")).split() or list(DEFAULT_LEAST_PRIVILEGE_SCOPES),
        )

    async def _default_refresher(self, refresh_token: str) -> OAuthTokenResponse:
        if not self.live_mode:
            return OAuthTokenResponse(
                access_token=f"sandbox-refreshed-{secrets.token_hex(10)}",
                refresh_token=refresh_token,
                expires_in_seconds=3600,
            )
        if not self.client_secret:
            raise OAuthSecurityError("YM_YOUTUBE_CLIENT_SECRET is required for live token refresh.")
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                self.TOKEN_ENDPOINT,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
            resp.raise_for_status()
            data = resp.json()
        return OAuthTokenResponse(
            access_token=data["access_token"],
            refresh_token=data.get("refresh_token") or refresh_token,
            expires_in_seconds=int(data.get("expires_in", 3600)),
        )
