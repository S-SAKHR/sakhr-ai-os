"""Base interfaces and honest capability status types for unified AI provider adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum

import httpx
from pydantic import BaseModel, ConfigDict


class ProviderStatus(str, Enum):
    """Honest runtime status for an AI provider adapter."""

    LIVE = "LIVE"
    CREDENTIALS_REQUIRED = "CREDENTIALS_REQUIRED"
    EXTERNAL_GPU_REQUIRED = "EXTERNAL_GPU_REQUIRED"
    DEV_MOCK = "DEV_MOCK"


class ProviderModality(str, Enum):
    TEXT = "text"
    IMAGE = "image"
    VOICE = "voice"
    VIDEO = "video"


class ProviderHealthResult(BaseModel):
    """Structured provider readiness & health check payload."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str
    display_name: str
    modality: ProviderModality
    status: ProviderStatus
    configured: bool
    reachable: bool | None = None
    model: str | None = None
    detail: str
    env_vars_required: list[str] = []


class ProviderCredentialsError(RuntimeError):
    """Raised when a live provider is invoked without required credentials."""


class BaseAIProviderAdapter(ABC):
    """Provider-independent adapter contract with honest health probing."""

    provider_id: str
    display_name: str
    modality: ProviderModality
    env_vars_required: list[str]

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True only when required credentials/endpoints are present."""

    @abstractmethod
    def status(self) -> ProviderStatus:
        """Return LIVE, CREDENTIALS_REQUIRED, EXTERNAL_GPU_REQUIRED, or DEV_MOCK."""

    @abstractmethod
    def model_name(self) -> str | None:
        """Return active model identifier if applicable."""

    def describe(self) -> ProviderHealthResult:
        """Return static configuration status without simulating a network probe."""
        st = self.status()
        configured = self.is_configured()
        if st == ProviderStatus.DEV_MOCK:
            detail = "Deterministic offline mock adapter (DEV_MOCK only; never live AI)."
        elif st == ProviderStatus.LIVE:
            detail = f"{self.display_name} credentials configured."
        elif st == ProviderStatus.EXTERNAL_GPU_REQUIRED:
            detail = f"{self.display_name} requires an external GPU worker endpoint."
        else:
            detail = f"{self.display_name} requires API credentials: {', '.join(self.env_vars_required)}."

        return ProviderHealthResult(
            provider_id=self.provider_id,
            display_name=self.display_name,
            modality=self.modality,
            status=st,
            configured=configured,
            reachable=None,
            model=self.model_name(),
            detail=detail,
            env_vars_required=list(self.env_vars_required),
        )

    async def check_health(
        self,
        *,
        probe_remote: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ProviderHealthResult:
        """Verify config and optionally run an honest remote health probe."""
        base = self.describe()
        if not self.is_configured():
            return base
        if not probe_remote:
            return base
        return await self._probe_remote(base, transport=transport)

    async def _probe_remote(
        self,
        base: ProviderHealthResult,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ProviderHealthResult:
        return base
