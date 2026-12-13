"""Image, Voice, and Video provider adapter contracts with honest readiness probing."""

from __future__ import annotations

import httpx

from core.providers.base import (
    BaseAIProviderAdapter,
    ProviderHealthResult,
    ProviderModality,
    ProviderStatus,
)


class HuggingFaceImageAdapter(BaseAIProviderAdapter):
    """Hugging Face Inference API adapter for keyframe image synthesis."""

    provider_id = "hf-inference-image"
    display_name = "Hugging Face Image Inference (FLUX.1)"
    modality = ProviderModality.IMAGE
    env_vars_required = ["HF_API_TOKEN"]

    def __init__(
        self,
        api_token: str | None,
        model: str = "black-forest-labs/FLUX.1-schnell",
    ) -> None:
        self.api_token = (api_token or "").strip() or None
        self.model = model

    def is_configured(self) -> bool:
        return bool(self.api_token)

    def status(self) -> ProviderStatus:
        return ProviderStatus.LIVE if self.is_configured() else ProviderStatus.CREDENTIALS_REQUIRED

    def model_name(self) -> str | None:
        return self.model

    async def _probe_remote(
        self,
        base: ProviderHealthResult,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ProviderHealthResult:
        try:
            async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
                resp = await client.get(
                    "https://huggingface.co/api/whoami-v2",
                    headers={"Authorization": f"Bearer {self.api_token}"},
                )
            if resp.status_code < 400:
                return base.model_copy(
                    update={"reachable": True, "detail": f"Hugging Face token verified (HTTP {resp.status_code})."}
                )
            return base.model_copy(
                update={"reachable": False, "detail": f"Hugging Face probe failed (HTTP {resp.status_code})."}
            )
        except Exception as exc:
            return base.model_copy(
                update={"reachable": False, "detail": f"Hugging Face unreachable: {exc}"}
            )


class ExternalTTSVoiceAdapter(BaseAIProviderAdapter):
    """Commercial TTS (ElevenLabs) or external GPU voice worker adapter."""

    provider_id = "tts-voice"
    display_name = "Neural Voice TTS (ElevenLabs / GPU Worker)"
    modality = ProviderModality.VOICE
    env_vars_required = ["ELEVENLABS_API_KEY", "EXTERNAL_GPU_WORKER_URL"]

    def __init__(self, elevenlabs_api_key: str | None, worker_url: str | None) -> None:
        self.elevenlabs_api_key = (elevenlabs_api_key or "").strip() or None
        self.worker_url = (worker_url or "").strip().rstrip("/") or None

    def is_configured(self) -> bool:
        return bool(self.elevenlabs_api_key or self.worker_url)

    def status(self) -> ProviderStatus:
        if self.elevenlabs_api_key or self.worker_url:
            return ProviderStatus.LIVE
        return ProviderStatus.CREDENTIALS_REQUIRED

    def model_name(self) -> str | None:
        return "eleven_multilingual_v2" if self.elevenlabs_api_key else "xtts-v2-worker"

    async def _probe_remote(
        self,
        base: ProviderHealthResult,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ProviderHealthResult:
        try:
            async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
                if self.elevenlabs_api_key:
                    resp = await client.get(
                        "https://api.elevenlabs.io/v1/user",
                        headers={"xi-api-key": self.elevenlabs_api_key},
                    )
                else:
                    resp = await client.get(f"{self.worker_url}/health")
            if resp.status_code < 400:
                return base.model_copy(
                    update={"reachable": True, "detail": f"Voice provider reachable (HTTP {resp.status_code})."}
                )
            return base.model_copy(
                update={"reachable": False, "detail": f"Voice provider probe returned HTTP {resp.status_code}."}
            )
        except Exception as exc:
            return base.model_copy(
                update={"reachable": False, "detail": f"Voice provider unreachable: {exc}"}
            )


class ExternalGPUVideoAdapter(BaseAIProviderAdapter):
    """External GPU Video Worker adapter (Wan 2.2 / FramePack / LTX-2.5)."""

    provider_id = "external-gpu-video"
    display_name = "External GPU Video Worker (Wan 2.2 / FramePack)"
    modality = ProviderModality.VIDEO
    env_vars_required = ["EXTERNAL_GPU_WORKER_URL"]

    def __init__(self, worker_url: str | None) -> None:
        self.worker_url = (worker_url or "").strip().rstrip("/") or None

    def is_configured(self) -> bool:
        return bool(self.worker_url)

    def status(self) -> ProviderStatus:
        return ProviderStatus.LIVE if self.is_configured() else ProviderStatus.EXTERNAL_GPU_REQUIRED

    def model_name(self) -> str | None:
        return "wan-2.2"

    async def _probe_remote(
        self,
        base: ProviderHealthResult,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ProviderHealthResult:
        try:
            async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
                resp = await client.get(f"{self.worker_url}/health")
            if resp.status_code < 400:
                return base.model_copy(
                    update={"reachable": True, "detail": f"External GPU worker healthy (HTTP {resp.status_code})."}
                )
            return base.model_copy(
                update={"reachable": False, "detail": f"GPU worker returned HTTP {resp.status_code}."}
            )
        except Exception as exc:
            return base.model_copy(
                update={"reachable": False, "detail": f"GPU worker unreachable: {exc}"}
            )
