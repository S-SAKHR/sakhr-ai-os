"""Real text/reasoning/creative LLM adapters + explicit DEV_MOCK fallback."""

from __future__ import annotations

import json
from abc import abstractmethod
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel

from core.llm import LLMProvider, MockLLMProvider
from core.providers.base import (
    BaseAIProviderAdapter,
    ProviderCredentialsError,
    ProviderHealthResult,
    ProviderModality,
    ProviderStatus,
)

T = TypeVar("T", bound=BaseModel)


class TextLLMAdapter(BaseAIProviderAdapter):
    """Abstract text adapter bridging AIProviderRegistry and LLMProvider."""

    modality = ProviderModality.TEXT

    @abstractmethod
    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        """Generate a validated Pydantic model from prompts."""

    def as_llm_provider(self) -> LLMProvider:
        adapter = self

        class _AdapterLLMBridge(LLMProvider):
            provider_name = adapter.provider_id

            async def generate_structured(
                self,
                system_prompt: str,
                user_prompt: str,
                response_model: type[T],
                context: dict[str, Any] | None = None,
            ) -> T:
                return await adapter.generate_structured(
                    system_prompt, user_prompt, response_model, context=context
                )

        return _AdapterLLMBridge()


class _OpenAIChatAdapter(TextLLMAdapter):
    """Shared implementation for OpenAI-compatible chat completion providers."""

    def __init__(
        self,
        *,
        provider_id: str,
        display_name: str,
        api_key: str | None,
        base_url: str,
        model: str,
        env_vars_required: list[str],
        extra_headers: dict[str, str] | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.provider_id = provider_id
        self.display_name = display_name
        self.api_key = (api_key or "").strip() or None
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.env_vars_required = env_vars_required
        self.extra_headers = extra_headers or {}
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def status(self) -> ProviderStatus:
        return ProviderStatus.LIVE if self.is_configured() else ProviderStatus.CREDENTIALS_REQUIRED

    def model_name(self) -> str | None:
        return self.model

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        if not self.api_key:
            raise ProviderCredentialsError(
                f"{self.display_name} requires {', '.join(self.env_vars_required)}."
            )
        schema_hint = json.dumps(response_model.model_json_schema())
        payload = {
            "model": self.model,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": f"{system_prompt}\nReturn valid JSON matching schema: {schema_hint}",
                },
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {"Authorization": f"Bearer {self.api_key}", **self.extra_headers}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=headers,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return response_model.model_validate_json(content)

    async def _probe_remote(
        self,
        base: ProviderHealthResult,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ProviderHealthResult:
        headers = {"Authorization": f"Bearer {self.api_key}", **self.extra_headers}
        try:
            async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
                resp = await client.get(f"{self.base_url}/models", headers=headers)
            if resp.status_code < 400:
                return base.model_copy(
                    update={"reachable": True, "detail": f"{self.display_name} live probe succeeded (HTTP {resp.status_code})."}
                )
            return base.model_copy(
                update={
                    "reachable": False,
                    "detail": f"{self.display_name} probe failed with HTTP {resp.status_code}.",
                }
            )
        except Exception as exc:
            return base.model_copy(
                update={"reachable": False, "detail": f"{self.display_name} unreachable: {exc}"}
            )


class OpenAICompatibleAdapter(_OpenAIChatAdapter):
    def __init__(self, api_key: str | None, base_url: str, model: str) -> None:
        super().__init__(
            provider_id="openai-compatible",
            display_name="OpenAI-Compatible LLM",
            api_key=api_key,
            base_url=base_url,
            model=model,
            env_vars_required=["OPENAI_API_KEY"],
        )


class GroqAdapter(_OpenAIChatAdapter):
    def __init__(self, api_key: str | None, model: str = "llama-3.3-70b-versatile") -> None:
        super().__init__(
            provider_id="groq",
            display_name="Groq Fast Inference LLM",
            api_key=api_key,
            base_url="https://api.groq.com/openai/v1",
            model=model,
            env_vars_required=["GROQ_API_KEY"],
        )


class OpenRouterAdapter(_OpenAIChatAdapter):
    def __init__(
        self,
        api_key: str | None,
        model: str = "meta-llama/llama-3.3-70b-instruct:free",
    ) -> None:
        super().__init__(
            provider_id="openrouter",
            display_name="OpenRouter Multi-Model LLM",
            api_key=api_key,
            base_url="https://openrouter.ai/api/v1",
            model=model,
            env_vars_required=["OPENROUTER_API_KEY"],
            extra_headers={"X-Title": "SAKHR Creative OS"},
        )


class GeminiAdapter(TextLLMAdapter):
    """Google Gemini REST API adapter (GEMINI_API_KEY)."""

    provider_id = "gemini"
    display_name = "Google Gemini LLM"
    env_vars_required = ["GEMINI_API_KEY"]

    def __init__(
        self,
        api_key: str | None,
        model: str = "gemini-2.0-flash",
        timeout: float = 30.0,
    ) -> None:
        self.api_key = (api_key or "").strip() or None
        self.model = model
        self.timeout = timeout
        self.base_url = "https://generativelanguage.googleapis.com/v1beta"

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def status(self) -> ProviderStatus:
        return ProviderStatus.LIVE if self.is_configured() else ProviderStatus.CREDENTIALS_REQUIRED

    def model_name(self) -> str | None:
        return self.model

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        if not self.api_key:
            raise ProviderCredentialsError("GeminiAdapter requires GEMINI_API_KEY.")
        schema_hint = json.dumps(response_model.model_json_schema())
        payload = {
            "systemInstruction": {
                "parts": [{"text": f"{system_prompt}\nReturn valid JSON matching schema: {schema_hint}"}]
            },
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        url = f"{self.base_url}/models/{self.model}:generateContent?key={self.api_key}"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return response_model.model_validate_json(text)

    async def _probe_remote(
        self,
        base: ProviderHealthResult,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ProviderHealthResult:
        url = f"{self.base_url}/models?key={self.api_key}"
        try:
            async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
                resp = await client.get(url)
            if resp.status_code < 400:
                return base.model_copy(
                    update={"reachable": True, "detail": f"Google Gemini live probe succeeded (HTTP {resp.status_code})."}
                )
            return base.model_copy(
                update={"reachable": False, "detail": f"Gemini probe failed with HTTP {resp.status_code}."}
            )
        except Exception as exc:
            return base.model_copy(
                update={"reachable": False, "detail": f"Gemini unreachable: {exc}"}
            )


class MockDevAdapter(TextLLMAdapter):
    """Explicit offline deterministic mock adapter (strictly tagged DEV_MOCK)."""

    provider_id = "mock-dev"
    display_name = "SAKHR Deterministic Mock (DEV_MOCK)"
    env_vars_required: list[str] = []

    def __init__(self) -> None:
        self._mock = MockLLMProvider()

    def is_configured(self) -> bool:
        return False

    def status(self) -> ProviderStatus:
        return ProviderStatus.DEV_MOCK

    def model_name(self) -> str | None:
        return "sakhr-deterministic-mock-v1"

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        return await self._mock.generate_structured(
            system_prompt, user_prompt, response_model, context=context
        )
