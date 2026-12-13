"""Real-time system capability probe for sakhr-youtube-manager."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict

from core.config import ManagerSettings


class CapabilityStatus(str, Enum):
    LIVE = "LIVE"
    CREDENTIALS_REQUIRED = "CREDENTIALS_REQUIRED"
    EXTERNAL_GPU_REQUIRED = "EXTERNAL_GPU_REQUIRED"


class CapabilityItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    category: str
    status: CapabilityStatus
    provider: str
    detail: str
    env_vars_required: list[str] = []


class CapabilitiesSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    live: int
    credentials_required: int
    external_gpu_required: int


class SystemCapabilitiesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service: str
    environment: str
    auth_required: bool
    storage_backend: str
    live_youtube_allowed: bool
    summary: CapabilitiesSummary
    capabilities: list[CapabilityItem]


def evaluate_manager_capabilities(settings: ManagerSettings) -> SystemCapabilitiesResponse:
    """Compute honest live readiness status for all sakhr-youtube-manager integrations."""
    has_llm_key = bool(
        (settings.openai_api_key and settings.llm_provider.lower() != "mock")
        or settings.gemini_api_key
        or settings.groq_api_key
    )
    has_postgres = bool(settings.postgres_dsn)
    has_oauth_creds = bool(settings.youtube_client_id and settings.youtube_client_secret)
    has_live_yt = bool(settings.is_live_youtube_allowed and has_oauth_creds)

    items = [
        CapabilityItem(
            id="llm_strategy",
            name="Live Trend & Strategy Intelligence LLM",
            category="ai_text",
            status=CapabilityStatus.LIVE if has_llm_key else CapabilityStatus.CREDENTIALS_REQUIRED,
            provider=settings.llm_provider if has_llm_key else "mock-deterministic",
            detail=(
                "Live LLM API key detected for trend & strategy generation."
                if has_llm_key
                else "No live LLM API key configured (deterministic MockLLMProvider active)."
            ),
            env_vars_required=["OPENAI_API_KEY", "YM_LLM_PROVIDER"],
        ),
        CapabilityItem(
            id="database_primary",
            name="Primary Manager Persistence",
            category="database",
            status=CapabilityStatus.LIVE,
            provider=settings.storage_backend,
            detail=f"Active repository backend: {settings.storage_backend}.",
            env_vars_required=[],
        ),
        CapabilityItem(
            id="postgres_pgvector",
            name="Cloud PostgreSQL + pgvector (Neon / Supabase)",
            category="database",
            status=CapabilityStatus.LIVE if has_postgres else CapabilityStatus.CREDENTIALS_REQUIRED,
            provider="postgres+pgvector" if has_postgres else "sqlite-local",
            detail=(
                "PostgreSQL DSN configured for cloud manager persistence."
                if has_postgres
                else "YM_POSTGRES_DSN not set; running with local SQLite fallback."
            ),
            env_vars_required=["YM_POSTGRES_DSN", "STORAGE_BACKEND"],
        ),
        CapabilityItem(
            id="youtube_oauth",
            name="Google YouTube Data API OAuth2",
            category="youtube",
            status=CapabilityStatus.LIVE if has_oauth_creds else CapabilityStatus.CREDENTIALS_REQUIRED,
            provider="google-oauth2" if has_oauth_creds else "sandbox-oauth",
            detail=(
                "YouTube OAuth Client ID and Secret configured."
                if has_oauth_creds
                else "YM_YOUTUBE_CLIENT_ID / YM_YOUTUBE_CLIENT_SECRET missing; Sandbox OAuth active."
            ),
            env_vars_required=["YM_YOUTUBE_CLIENT_ID", "YM_YOUTUBE_CLIENT_SECRET"],
        ),
        CapabilityItem(
            id="youtube_live_publish",
            name="Live Public YouTube Upload & Analytics",
            category="youtube",
            status=CapabilityStatus.LIVE if has_live_yt else CapabilityStatus.CREDENTIALS_REQUIRED,
            provider="google-youtube-v3" if has_live_yt else "sandbox-youtube-client",
            detail=(
                "Live YouTube publishing enabled with dual-flag guard and OAuth credentials."
                if has_live_yt
                else "Safe sandbox mode active; requires OAuth credentials plus YOUTUBE_LIVE_MODE=true & YM_YOUTUBE_LIVE_PUBLISH_ENABLED=true."
            ),
            env_vars_required=[
                "YM_YOUTUBE_CLIENT_ID",
                "YM_YOUTUBE_CLIENT_SECRET",
                "YOUTUBE_LIVE_MODE",
                "YM_YOUTUBE_LIVE_PUBLISH_ENABLED",
            ],
        ),
        CapabilityItem(
            id="studio_bridge",
            name="SAKHR Sci-Fi Studio HTTP Bridge",
            category="orchestration",
            status=CapabilityStatus.LIVE if settings.studio_base_url else CapabilityStatus.CREDENTIALS_REQUIRED,
            provider="http-contract-client",
            detail=f"Configured Studio bridge target: {settings.studio_base_url}.",
            env_vars_required=["YM_STUDIO_BASE_URL"],
        ),
    ]

    summary = CapabilitiesSummary(
        live=sum(1 for i in items if i.status == CapabilityStatus.LIVE),
        credentials_required=sum(1 for i in items if i.status == CapabilityStatus.CREDENTIALS_REQUIRED),
        external_gpu_required=sum(1 for i in items if i.status == CapabilityStatus.EXTERNAL_GPU_REQUIRED),
    )

    return SystemCapabilitiesResponse(
        service="sakhr-youtube-manager",
        environment=settings.env,
        auth_required=settings.effective_require_auth,
        storage_backend=settings.storage_backend,
        live_youtube_allowed=settings.is_live_youtube_allowed,
        summary=summary,
        capabilities=items,
    )
