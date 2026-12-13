"""Unified AIProviderRegistry selecting live adapters or explicit DEV_MOCK fallback."""

from __future__ import annotations

import httpx

from core.config import StudioSettings
from core.providers.base import (
    BaseAIProviderAdapter,
    ProviderCredentialsError,
    ProviderHealthResult,
)
from core.providers.media_adapters import (
    ExternalGPUVideoAdapter,
    ExternalTTSVoiceAdapter,
    HuggingFaceImageAdapter,
)
from core.providers.text_adapters import (
    GeminiAdapter,
    GroqAdapter,
    MockDevAdapter,
    OpenAICompatibleAdapter,
    OpenRouterAdapter,
    TextLLMAdapter,
)


class AIProviderRegistry:
    """Central provider registry managing text, image, voice, and video adapters."""

    def __init__(self, settings: StudioSettings) -> None:
        self.settings = settings
        self._adapters: dict[str, BaseAIProviderAdapter] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        s = self.settings
        adapters: list[BaseAIProviderAdapter] = [
            GeminiAdapter(api_key=s.gemini_api_key, model=s.gemini_model),
            GroqAdapter(api_key=s.groq_api_key, model=s.groq_model),
            OpenRouterAdapter(api_key=s.openrouter_api_key, model=s.openrouter_model),
            OpenAICompatibleAdapter(
                api_key=s.openai_api_key,
                base_url=s.openai_base_url,
                model=s.openai_model,
            ),
            MockDevAdapter(),
            HuggingFaceImageAdapter(api_token=s.hf_api_token),
            ExternalTTSVoiceAdapter(
                elevenlabs_api_key=s.elevenlabs_api_key,
                worker_url=s.external_gpu_worker_url,
            ),
            ExternalGPUVideoAdapter(worker_url=s.external_gpu_worker_url),
        ]
        for adapter in adapters:
            self._adapters[adapter.provider_id] = adapter

    def get(self, provider_id: str) -> BaseAIProviderAdapter | None:
        return self._adapters.get(provider_id)

    def list_providers(self) -> list[ProviderHealthResult]:
        return [adapter.describe() for adapter in self._adapters.values()]

    def has_any_live_text_provider(self) -> bool:
        return any(
            isinstance(a, TextLLMAdapter) and a.is_configured()
            for a in self._adapters.values()
        )

    def resolve_text_adapter(self, *, strict: bool = False) -> TextLLMAdapter:
        """Resolve configured text LLM adapter or explicit MockDevAdapter (unless strict=True)."""
        pref = self.settings.llm_provider.strip().lower()
        alias_map = {
            "openai": "openai-compatible",
            "openai-compatible": "openai-compatible",
            "gemini": "gemini",
            "groq": "groq",
            "openrouter": "openrouter",
            "mock": "mock-dev",
            "mock-dev": "mock-dev",
        }
        target_id = alias_map.get(pref)
        if target_id and target_id != "mock-dev":
            adapter = self._adapters.get(target_id)
            if isinstance(adapter, TextLLMAdapter):
                if adapter.is_configured():
                    return adapter
                if strict:
                    raise ProviderCredentialsError(
                        f"Configured provider '{target_id}' is missing credentials: "
                        f"{', '.join(adapter.env_vars_required)}."
                    )

        if pref == "auto":
            for candidate_id in ("gemini", "groq", "openrouter", "openai-compatible"):
                candidate = self._adapters.get(candidate_id)
                if isinstance(candidate, TextLLMAdapter) and candidate.is_configured():
                    return candidate
            if strict:
                raise ProviderCredentialsError("No live text LLM credentials configured for 'auto'.")

        if strict and pref not in {"mock", "mock-dev"}:
            raise ProviderCredentialsError(f"Unsupported or unconfigured text provider '{pref}'.")

        mock = self._adapters["mock-dev"]
        assert isinstance(mock, TextLLMAdapter)
        return mock

    async def check_provider_health(
        self,
        provider_id: str,
        *,
        probe_remote: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ProviderHealthResult:
        adapter = self._adapters.get(provider_id)
        if adapter is None:
            raise KeyError(f"Unknown provider_id '{provider_id}'.")
        return await adapter.check_health(probe_remote=probe_remote, transport=transport)
