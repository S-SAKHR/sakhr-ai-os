"""Authenticated symmetric encryption vault for OAuth tokens and log redaction."""

from __future__ import annotations

import re
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

SENSITIVE_KEY_NAMES = frozenset(
    {
        "access_token",
        "refresh_token",
        "encrypted_access_token",
        "encrypted_refresh_token",
        "client_secret",
        "youtube_client_secret",
        "token_vault_key",
        "authorization",
        "api_key",
        "openai_api_key",
        "secret",
    }
)

_TOKEN_VALUE_PATTERNS = (
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"\bya29\.[A-Za-z0-9\-_]+\b"),
    re.compile(r"\b1//[A-Za-z0-9\-_]+\b"),
    re.compile(r"\bgAAAA[A-Za-z0-9\-_=]+\b"),
)


class TokenVaultError(RuntimeError):
    """Raised when token encryption, decryption, or vault key validation fails."""


def redact_sensitive_text(value: str) -> str:
    """Scrub known OAuth / bearer / Fernet token patterns from log text."""
    scrubbed = value
    scrubbed = _TOKEN_VALUE_PATTERNS[0].sub(r"\1[REDACTED]", scrubbed)
    for pattern in _TOKEN_VALUE_PATTERNS[1:]:
        scrubbed = pattern.sub("[REDACTED]", scrubbed)
    return scrubbed


def redact_sensitive_fields(payload: Any) -> Any:
    """Recursively redact sensitive keys and token substrings in structured logs."""
    if isinstance(payload, dict):
        sanitized: dict[str, Any] = {}
        for k, v in payload.items():
            key_lower = str(k).lower()
            if key_lower in SENSITIVE_KEY_NAMES or "token" in key_lower or "secret" in key_lower:
                sanitized[k] = "[REDACTED]" if v is not None else None
            else:
                sanitized[k] = redact_sensitive_fields(v)
        return sanitized
    if isinstance(payload, list):
        return [redact_sensitive_fields(item) for item in payload]
    if isinstance(payload, str):
        return redact_sensitive_text(payload)
    return payload


class TokenVault:
    """Authenticated Fernet (AES-128-CBC + HMAC-SHA256) vault for OAuth tokens at rest."""

    def __init__(self, key: str | bytes | None = None) -> None:
        if key is None:
            raw_key = Fernet.generate_key()
        elif isinstance(key, str):
            raw_key = key.encode("utf-8")
        else:
            raw_key = key

        try:
            self._fernet = Fernet(raw_key)
        except Exception as exc:
            raise TokenVaultError(
                "Invalid TokenVault key. Provide a URL-safe base64 32-byte Fernet key."
            ) from exc
        self._key_bytes = raw_key

    @staticmethod
    def generate_key() -> str:
        """Generate a fresh URL-safe base64 Fernet key string."""
        return Fernet.generate_key().decode("utf-8")

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a plaintext OAuth token into an authenticated ciphertext string."""
        if not plaintext:
            raise TokenVaultError("Cannot encrypt an empty token.")
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt and authenticate a stored ciphertext token."""
        if not ciphertext:
            raise TokenVaultError("Cannot decrypt an empty ciphertext.")
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise TokenVaultError("Failed to decrypt token: invalid key or tampered ciphertext.") from exc
