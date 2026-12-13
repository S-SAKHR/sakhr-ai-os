"""Tests for TokenVault encryption, log redaction, and least-privilege YouTubeOAuthManager."""

import json
import logging
import sqlite3
from datetime import timedelta
from io import StringIO
from pathlib import Path

import pytest

from core.contracts import OAuthTokenRecord, utc_now
from core.logging import JsonFormatter, log_event
from core.security import TokenVault, TokenVaultError
from memory.repository import ManagerRepository
from youtube_api.oauth import (
    OAuthSecurityError,
    OAuthTokenResponse,
    YouTubeOAuthManager,
)


def _capture_logger(stream: StringIO) -> logging.Logger:
    logger = logging.getLogger(f"test.security.{id(stream)}")
    logger.handlers.clear()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


def test_token_vault_roundtrip_and_log_redaction() -> None:
    key = TokenVault.generate_key()
    vault = TokenVault(key)
    secret_token = "ya29.super-secret-oauth-access-token-xyz"
    ciphertext = vault.encrypt(secret_token)

    assert ciphertext != secret_token
    assert secret_token not in ciphertext
    assert vault.decrypt(ciphertext) == secret_token

    wrong_vault = TokenVault(TokenVault.generate_key())
    with pytest.raises(TokenVaultError):
        wrong_vault.decrypt(ciphertext)

    stream = StringIO()
    logger = _capture_logger(stream)
    log_event(
        logger,
        logging.INFO,
        "Auth check Bearer ya29.inline-secret-token",
        access_token=secret_token,
        refresh_token="1//refresh-secret",
        channel_id="UC_123",
    )
    output = stream.getvalue()
    parsed = json.loads(output.strip())
    assert secret_token not in output
    assert "1//refresh-secret" not in output
    assert "ya29.inline-secret-token" not in output
    assert parsed["access_token"] == "[REDACTED]"
    assert parsed["refresh_token"] == "[REDACTED]"
    assert parsed["channel_id"] == "UC_123"


async def test_oauth_least_privilege_encrypted_sqlite_and_refresh(tmp_path: Path) -> None:
    repo = ManagerRepository(tmp_path / "manager_storage")
    assert repo.get_schema_version() == 3

    vault = TokenVault(TokenVault.generate_key())
    stream = StringIO()
    oauth = YouTubeOAuthManager(
        repository=repo,
        vault=vault,
        live_mode=False,
        logger=_capture_logger(stream),
    )

    # Reject overly broad scopes
    with pytest.raises(OAuthSecurityError, match="least-privilege"):
        oauth.generate_authorization_url(scopes=["https://www.googleapis.com/auth/youtube.force-ssl"])

    auth_url, state = oauth.generate_authorization_url(
        channel_hint="sakhr_scifi",
        scopes=["youtube.readonly", "youtube.upload", "yt-analytics.readonly"],
    )
    assert "accounts.google.com" in auth_url
    assert state in auth_url

    # Reject invalid CSRF state
    with pytest.raises(OAuthSecurityError, match="CSRF state"):
        await oauth.handle_callback(
            code="auth-code-01",
            state="wrong-csrf-state",
            channel_id="UC_SAKHR_01",
            channel_title="SAKHR Sci-Fi",
            handle="@sakhrscifi",
        )

    plain_access = "ya29.plaintext-access-should-never-touch-disk"
    plain_refresh = "1//plaintext-refresh-should-never-touch-disk"

    async def mock_exchanger(_code: str, _uri: str) -> OAuthTokenResponse:
        return OAuthTokenResponse(
            access_token=plain_access,
            refresh_token=plain_refresh,
            expires_in_seconds=3600,
            scopes=["youtube.readonly", "youtube.upload"],
        )

    channel = await oauth.handle_callback(
        code="valid-code-123",
        state=state,
        channel_id="UC_SAKHR_01",
        channel_title="SAKHR Sci-Fi",
        handle="@sakhrscifi",
        exchanger=mock_exchanger,
    )
    assert channel.channel_id == "UC_SAKHR_01"
    assert channel.live_publish_allowed is False

    # Verify raw SQLite rows contain NO plaintext tokens
    with sqlite3.connect(repo.db_path) as conn:
        row = conn.execute(
            "SELECT encrypted_access_token, encrypted_refresh_token FROM oauth_tokens WHERE channel_id = ?",
            ("UC_SAKHR_01",),
        ).fetchone()
    assert row is not None
    assert plain_access not in row[0]
    assert plain_refresh not in row[1]
    assert vault.decrypt(row[0]) == plain_access
    assert vault.decrypt(row[1]) == plain_refresh

    # Verify structured logs redacted tokens
    assert plain_access not in stream.getvalue()
    assert plain_refresh not in stream.getvalue()

    # Force expiry and test automatic refresh + re-encryption
    stored = repo.get_oauth_tokens("UC_SAKHR_01")
    assert stored is not None
    repo.save_oauth_tokens(
        OAuthTokenRecord(
            channel_id=stored.channel_id,
            encrypted_access_token=stored.encrypted_access_token,
            encrypted_refresh_token=stored.encrypted_refresh_token,
            scopes=stored.scopes,
            expires_at=utc_now() - timedelta(minutes=5),
        )
    )

    async def mock_refresher(refresh_tok: str) -> OAuthTokenResponse:
        assert refresh_tok == plain_refresh
        return OAuthTokenResponse(
            access_token="ya29.refreshed-token-999",
            refresh_token=refresh_tok,
            expires_in_seconds=3600,
        )

    new_token = await oauth.get_valid_access_token("UC_SAKHR_01", refresher=mock_refresher)
    assert new_token == "ya29.refreshed-token-999"
