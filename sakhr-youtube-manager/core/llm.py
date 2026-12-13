"""Pluggable LLM provider interface for sakhr-youtube-manager."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel

from core.config import ManagerSettings
from core.contracts import (
    ContentStrategyBrief,
    TargetFormat,
    TrendReport,
    TrendSignal,
)

T = TypeVar("T", bound=BaseModel)


class LLMProvider(ABC):
    """Abstract interface for YouTube intelligence and strategy generation."""

    provider_name: str = "abstract"

    @abstractmethod
    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        """Generate a validated Pydantic model instance."""


class MockLLMProvider(LLMProvider):
    """Deterministic offline LLM fallback for $0 development and CI tests."""

    provider_name = "mock"

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        ctx = context or {}
        if response_model is TrendReport:
            return self._mock_trends(user_prompt, ctx)  # type: ignore[return-value]
        if response_model is ContentStrategyBrief:
            return self._mock_strategy(user_prompt, ctx)  # type: ignore[return-value]
        raise ValueError(f"MockLLMProvider does not support model: {response_model.__name__}")

    def _mock_trends(self, seed_domain: str, ctx: dict[str, Any]) -> TrendReport:
        clean_seed = seed_domain.strip() or "hard sci-fi orbital mysteries"
        return TrendReport(
            seed_domain=clean_seed,
            signals=[
                TrendSignal(
                    topic=f"Deep-space anomaly documentaries: {clean_seed[:60]}",
                    niche="hard-sci-fi-short-film",
                    demand_score=0.86,
                    competition_level="low",
                    hook_angles=[
                        "What a realistic 14-minute signal delay feels like during an orbital crisis",
                        "Hard physics meets claustrophobic retro-futurist control rooms",
                    ],
                    rationale=(
                        "High retention among science-curious viewers when grounded telemetry "
                        "replaces generic action tropes."
                    ),
                ),
                TrendSignal(
                    topic="AI diagnostic copilots facing irreversible mission cutoffs",
                    niche="speculative-ai-thriller",
                    demand_score=0.79,
                    competition_level="medium",
                    hook_angles=[
                        "When deterministic safety protocols collide with human intuition",
                    ],
                    rationale="Strong comment engagement around ethical autonomy dilemmas.",
                ),
            ],
        )

    def _mock_strategy(self, user_prompt: str, ctx: dict[str, Any]) -> ContentStrategyBrief:
        top_signal: TrendSignal = ctx["top_signal"]
        target_format = TargetFormat(ctx.get("target_format", TargetFormat.SHORT_FILM))
        target_duration = int(ctx.get("target_duration_seconds", 90))
        hook_guidance = ctx.get("hook_guidance")
        title = f"Signal Beyond Decay: {top_signal.topic[:48]}"
        hook = top_signal.hook_angles[0]
        if hook_guidance:
            hook = f"{hook} ({hook_guidance})"[:400]

        return ContentStrategyBrief(
            working_title=title,
            target_format=target_format,
            target_duration_seconds=target_duration,
            audience_hook=hook,
            thumbnail_concept=(
                "Split-frame visor reflection showing an amber warning waveform against an orbital horizon."
            ),
            studio_prompt=(
                f"Create a grounded hard sci-fi narrative inspired by '{top_signal.topic}'. "
                f"Hook: {hook}. Emphasize tactile spacecraft realism, "
                f"concise telemetry dialogue, and high visual contrast."
            ),
            tags=["sci-fi", top_signal.niche, "short-film", "orbital-mystery"],
            requires_human_approval=True,
        )


class OpenAICompatibleLLMProvider(LLMProvider):
    """Opt-in OpenAI-compatible JSON provider when API key is configured."""

    provider_name = "openai-compatible"

    def __init__(self, api_key: str, base_url: str, model: str, timeout: float = 30.0) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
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
        headers = {"Authorization": f"Bearer {self.api_key}"}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=headers,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return response_model.model_validate_json(content)


def build_llm_provider(settings: ManagerSettings) -> LLMProvider:
    """Select configured provider or fall back to deterministic MockLLMProvider."""
    if settings.llm_provider.lower() in {"openai", "openai-compatible"} and settings.openai_api_key:
        return OpenAICompatibleLLMProvider(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            model=settings.openai_model,
        )
    return MockLLMProvider()
