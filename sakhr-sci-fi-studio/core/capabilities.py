"""Real-time system capability probe reporting LIVE, CREDENTIALS_REQUIRED, or EXTERNAL_GPU_REQUIRED."""

from __future__ import annotations

import shutil
from enum import Enum

from pydantic import BaseModel, ConfigDict

from core.config import StudioSettings
from core.providers.base import ProviderHealthResult
from core.providers.registry import AIProviderRegistry


class CapabilityStatus(str, Enum):
    """Honest runtime readiness state for each OS capability."""

    LIVE = "LIVE"
    CREDENTIALS_REQUIRED = "CREDENTIALS_REQUIRED"
    EXTERNAL_GPU_REQUIRED = "EXTERNAL_GPU_REQUIRED"


class CapabilityItem(BaseModel):
    """Status descriptor for a single integration or compute capability."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    category: str
    status: CapabilityStatus
    provider: str
    detail: str
    env_vars_required: list[str] = []


class CapabilitiesSummary(BaseModel):
    """Aggregate counts across capability states."""

    model_config = ConfigDict(extra="forbid")

    live: int
    credentials_required: int
    external_gpu_required: int


class SystemCapabilitiesResponse(BaseModel):
    """Structured readiness payload returned by GET /api/v1/system/capabilities."""

    model_config = ConfigDict(extra="forbid")

    service: str
    environment: str
    auth_required: bool
    storage_backend: str
    cloud_storage_configured: bool
    summary: CapabilitiesSummary
    capabilities: list[CapabilityItem]
    providers: list[ProviderHealthResult] = []


def evaluate_studio_capabilities(
    settings: StudioSettings,
    *,
    cloud_storage_configured: bool,
    provider_registry: AIProviderRegistry | None = None,
) -> SystemCapabilitiesResponse:
    """Compute honest live readiness status for all sakhr-sci-fi-studio integrations."""
    registry = provider_registry or AIProviderRegistry(settings)
    has_llm_key = bool(
        (settings.openai_api_key and settings.llm_provider.lower() != "mock")
        or settings.gemini_api_key
        or settings.groq_api_key
        or settings.openrouter_api_key
    )
    has_postgres = bool(settings.postgres_dsn)
    has_ffmpeg = shutil.which("ffmpeg") is not None
    has_gpu_worker = bool(settings.external_gpu_worker_url)
    has_hf_image = bool(settings.hf_api_token)
    has_tts = bool(settings.elevenlabs_api_key or settings.external_gpu_worker_url)

    items = [
        CapabilityItem(
            id="llm_narrative",
            name="Live AI Narrative & Screenplay LLM",
            category="ai_text",
            status=CapabilityStatus.LIVE if has_llm_key else CapabilityStatus.CREDENTIALS_REQUIRED,
            provider=settings.llm_provider if has_llm_key else "mock-deterministic",
            detail=(
                "Live LLM API key detected for narrative synthesis."
                if has_llm_key
                else "No live LLM API key configured (deterministic MockLLMProvider active for structural testing)."
            ),
            env_vars_required=["OPENAI_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"],
        ),
        CapabilityItem(
            id="database_primary",
            name="Primary Persistence Repository",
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
                "PostgreSQL DSN configured for cloud vector persistence."
                if has_postgres
                else "STUDIO_POSTGRES_DSN not set; running with local SQLite fallback."
            ),
            env_vars_required=["STUDIO_POSTGRES_DSN", "STORAGE_BACKEND"],
        ),
        CapabilityItem(
            id="object_storage",
            name="Cloud Object Storage (Cloudflare R2 / AWS S3)",
            category="storage",
            status=CapabilityStatus.LIVE if cloud_storage_configured else CapabilityStatus.CREDENTIALS_REQUIRED,
            provider="s3/r2" if cloud_storage_configured else "local-fallback",
            detail=(
                f"Cloud bucket '{settings.s3_bucket}' configured with presigned URLs."
                if cloud_storage_configured
                else "S3/R2 credentials missing; using local media object fallback."
            ),
            env_vars_required=["S3_BUCKET", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "S3_ENDPOINT_URL"],
        ),
        CapabilityItem(
            id="ffmpeg_post_production",
            name="FFmpeg Post-Production Mux & QA",
            category="media",
            status=CapabilityStatus.LIVE if has_ffmpeg else CapabilityStatus.CREDENTIALS_REQUIRED,
            provider="ffmpeg",
            detail=(
                "System ffmpeg binary available for video assembly, audio muxing, and thumbnail extraction."
                if has_ffmpeg
                else "ffmpeg binary not found in container PATH."
            ),
            env_vars_required=[],
        ),
        CapabilityItem(
            id="research_discovery",
            name="Public arXiv & RSS Research Discovery",
            category="intelligence",
            status=CapabilityStatus.LIVE,
            provider="arxiv+rss-http",
            detail="Public unauthenticated arXiv Atom API and RSS feed fetchers enabled.",
            env_vars_required=[],
        ),
        CapabilityItem(
            id="gpu_image_flux",
            name="FLUX.1 [schnell] Keyframe Diffusion",
            category="gpu_compute",
            status=(
                CapabilityStatus.LIVE
                if (has_gpu_worker or has_hf_image)
                else CapabilityStatus.EXTERNAL_GPU_REQUIRED
            ),
            provider="hf-inference-image" if has_hf_image else "external-gpu-worker",
            detail=(
                "Hugging Face Inference or external GPU worker configured for keyframe diffusion."
                if (has_gpu_worker or has_hf_image)
                else "Requires HF_API_TOKEN or >=12GB VRAM GPU worker (export GPUWorkerPacket for Colab/Kaggle)."
            ),
            env_vars_required=["HF_API_TOKEN", "EXTERNAL_GPU_WORKER_URL"],
        ),
        CapabilityItem(
            id="gpu_video_diffusion",
            name="Wan 2.2 / FramePack / LTX-2.5 Video Generation",
            category="gpu_compute",
            status=CapabilityStatus.LIVE if has_gpu_worker else CapabilityStatus.EXTERNAL_GPU_REQUIRED,
            provider="external-gpu-worker",
            detail=(
                "External GPU worker endpoint configured."
                if has_gpu_worker
                else "Requires >=16-24GB VRAM GPU worker; CPU synthetic motion plates active locally."
            ),
            env_vars_required=["EXTERNAL_GPU_WORKER_URL"],
        ),
        CapabilityItem(
            id="gpu_voice_xtts",
            name="Neural Voice Synthesis (ElevenLabs / XTTS-v2)",
            category="gpu_compute",
            status=(
                CapabilityStatus.LIVE
                if has_tts
                else CapabilityStatus.CREDENTIALS_REQUIRED
            ),
            provider="elevenlabs" if settings.elevenlabs_api_key else "external-tts-worker",
            detail=(
                "Neural TTS provider configured."
                if has_tts
                else "Requires ELEVENLABS_API_KEY or EXTERNAL_GPU_WORKER_URL; local sine synth active."
            ),
            env_vars_required=["ELEVENLABS_API_KEY", "EXTERNAL_GPU_WORKER_URL"],
        ),
    ]

    summary = CapabilitiesSummary(
        live=sum(1 for i in items if i.status == CapabilityStatus.LIVE),
        credentials_required=sum(1 for i in items if i.status == CapabilityStatus.CREDENTIALS_REQUIRED),
        external_gpu_required=sum(1 for i in items if i.status == CapabilityStatus.EXTERNAL_GPU_REQUIRED),
    )

    return SystemCapabilitiesResponse(
        service="sakhr-sci-fi-studio",
        environment=settings.env,
        auth_required=settings.effective_require_auth,
        storage_backend=settings.storage_backend,
        cloud_storage_configured=cloud_storage_configured,
        summary=summary,
        capabilities=items,
        providers=registry.list_providers(),
    )
