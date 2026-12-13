"""Pluggable LLM provider interface with offline deterministic fallback."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel

from core.config import StudioSettings
from core.contracts import (
    CharacterSpec,
    EnvironmentSpec,
    ProjectManifest,
    ResearchDossier,
    SceneSpec,
    ShotSpec,
    ShotType,
    TargetFormat,
)

T = TypeVar("T", bound=BaseModel)


class LLMProvider(ABC):
    """Abstract interface for structured narrative generation providers."""

    provider_name: str = "abstract"

    @abstractmethod
    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        """Generate a validated Pydantic model instance from prompts."""


def _slug_words(text: str, limit: int = 4) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}", text)
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "into", "about",
        "sci", "scifi", "story", "film", "movie", "short", "scene", "where",
    }
    filtered = [w for w in words if w.lower() not in stop]
    return (filtered or ["Orbital", "Signal", "Horizon", "Echo"])[:limit]


class StoryArchitectureDraft(BaseModel):
    """Intermediate structured output produced by StoryArchitectAgent."""

    manifest: ProjectManifest
    characters: list[CharacterSpec]
    environments: list[EnvironmentSpec]
    scene_outlines: list[dict[str, str]]


class ScreenplayDraft(BaseModel):
    """Intermediate structured output produced by ScreenplayWriterAgent."""

    scene_id: str
    scene_number: int
    title: str
    environment_id: str
    summary: str
    dramatic_beat: str
    screenplay_text: str
    estimated_duration_seconds: float


class StoryboardDraft(BaseModel):
    """Intermediate structured output produced by StoryboardAgent."""

    shots: list[ShotSpec]


class MockLLMProvider(LLMProvider):
    """Deterministic offline LLM fallback for $0 development and CI testing."""

    provider_name = "mock"

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        ctx = context or {}
        if response_model is ResearchDossier:
            return self._mock_research(user_prompt, ctx)  # type: ignore[return-value]
        if response_model is StoryArchitectureDraft:
            return self._mock_architecture(user_prompt, ctx)  # type: ignore[return-value]
        if response_model is ScreenplayDraft:
            return self._mock_screenplay(ctx)  # type: ignore[return-value]
        if response_model is StoryboardDraft:
            return self._mock_storyboard(ctx)  # type: ignore[return-value]
        raise ValueError(f"MockLLMProvider does not support model: {response_model.__name__}")

    def _mock_research(self, prompt: str, ctx: dict[str, Any]) -> ResearchDossier:
        keywords = _slug_words(prompt, limit=4)
        motif = ", ".join(keywords)
        return ResearchDossier(
            core_premise=(
                f"Hard-science speculative study grounded in '{prompt.strip()[:180]}'. "
                f"Explores human resilience against physical constraints around {motif}."
            ),
            scientific_anchors=[
                "Orbital mechanics and light-speed communication latency constraints",
                "Closed-loop life support thermodynamics and telemetry verification",
                f"Domain-specific focus derived from prompt motifs: {motif}",
            ],
            visual_references=[
                "High-contrast brutalist spacecraft interiors illuminated by amber instrumentation",
                "Anamorphic wide-angle vistas contrasting human scale against cosmic geometry",
            ],
            narrative_risks=[
                "Avoid exposition dumps; convey telemetry stakes through visual action",
                "Maintain strict character and environment identifier continuity across scenes",
            ],
        )

    def _mock_architecture(self, prompt: str, ctx: dict[str, Any]) -> StoryArchitectureDraft:
        title = str(ctx.get("project_title") or "Untitled Orbital Signal")
        target_format = TargetFormat(ctx.get("target_format", TargetFormat.SHORT_FILM))
        target_duration = int(ctx.get("target_duration_seconds", 90))
        keywords = _slug_words(prompt, limit=3)
        theme_list = [k.lower() for k in keywords] or ["isolation", "discovery", "survival"]

        manifest = ProjectManifest(
            title=title,
            logline=(
                f"When an anomaly tied to {' '.join(keywords)} emerges, an isolated mission "
                f"specialist must decode the signal before orbital decay becomes irreversible."
            ),
            target_format=target_format,
            target_duration_seconds=target_duration,
            visual_style="Tactile retro-futurist realism, crisp shadow falloff, subtle halation",
            themes=theme_list,
            metadata={"source_prompt": prompt, "provider": self.provider_name},
        )

        characters = [
            CharacterSpec(
                character_id="char_lead",
                name="Dr. Nadia Vance",
                role="protagonist",
                archetype="Pragmatic Mission Telemetry Engineer",
                visual_description=(
                    "Weathered thermal flight suit with copper patches, dark tied-back hair, "
                    "reflective visor reflections illuminating focused eyes."
                ),
                voice_profile="Measured, concise, calm under hypoxia pressure",
                motivations=["Verify the anomalous transmission", "Protect station crew records"],
                constraints=["Zero external rescue within 72 hours", "Limited oxygen reserve"],
            ),
            CharacterSpec(
                character_id="char_ai",
                name="HELIOS-7",
                role="ai_entity",
                archetype="Deterministic Diagnostic Copilot",
                visual_description=(
                    "Brushed-aluminum ceiling gimbal node with a single collimated cyan status ring."
                ),
                voice_profile="Dry, clinical cadence with subtle relay static",
                motivations=["Enforce orbital safety protocols"],
                constraints=["Cannot override manual bulkhead locks"],
            ),
        ]

        environments = [
            EnvironmentSpec(
                environment_id="env_relay_deck",
                name="Relay Station Observation Deck",
                setting_type="orbital_interior",
                era_or_tech_level="Near-future 2080s utilitarian aerospace",
                atmosphere="Humid recycled air, low mechanical vibration, alert amber strobes",
                lighting_palette="Deep slate shadows with warm sodium instrument glow",
                key_landmarks=["Curved armored viewport", "Analog-digital telemetry console"],
                audio_ambience="Low hull creak, cooling fan hum, rhythmic sonar ping",
            ),
            EnvironmentSpec(
                environment_id="env_exterior_array",
                name="Deep-Space Receiver Array",
                setting_type="orbital_exterior",
                era_or_tech_level="Near-future 2080s utilitarian aerospace",
                atmosphere="Absolute vacuum, stark unfiltered solar terminator light",
                lighting_palette="Harsh white rim light against obsidian starfield",
                key_landmarks=["Gossamer parabolic dish", "Tethered EVA maintenance rail"],
                audio_ambience="Muffled suit respiration and bone-conduction radio crackle",
            ),
        ]

        scene_outlines = [
            {
                "scene_id": "scene_01",
                "scene_number": "1",
                "title": "The Impossible Echo",
                "environment_id": "env_relay_deck",
                "dramatic_beat": "Inciting anomaly interrupts routine decay monitoring",
                "summary": (
                    f"Nadia detects a structured pattern embedded in noise relating to {prompt[:120]}."
                ),
            },
            {
                "scene_id": "scene_02",
                "scene_number": "2",
                "title": "Manual Alignment",
                "environment_id": "env_exterior_array",
                "dramatic_beat": "Escalation as physical alignment risks orbital tether stability",
                "summary": (
                    "Nadia exits onto the receiver truss to clear ice shear and lock the dish."
                ),
            },
            {
                "scene_id": "scene_03",
                "scene_number": "3",
                "title": "The Decoded Transmission",
                "environment_id": "env_relay_deck",
                "dramatic_beat": "Climax and revelation shifting humanity's mission parameters",
                "summary": (
                    "Back inside the deck, HELIOS-7 renders the decoded coordinates and Nadia chooses to transmit."
                ),
            },
        ]

        return StoryArchitectureDraft(
            manifest=manifest,
            characters=characters,
            environments=environments,
            scene_outlines=scene_outlines,
        )

    def _mock_screenplay(self, ctx: dict[str, Any]) -> ScreenplayDraft:
        outline = ctx["outline"]
        scene_num = int(outline["scene_number"])
        title = outline["title"]
        env_id = outline["environment_id"]
        summary = outline["summary"]
        beat = outline["dramatic_beat"]
        target_scene_duration = float(ctx.get("scene_duration_seconds", 30.0))

        screenplay_text = (
            f"INT./EXT. {env_id.upper()} - CONTINUOUS\n\n"
            f"BEAT: {beat}.\n\n"
            f"DR. NADIA VANCE checks the telemetry waterfall. {summary}\n\n"
            f"NADIA\n"
            f"(quietly)\n"
            f"HELIOS, isolate carrier band seven. That is not solar scatter.\n\n"
            f"HELIOS-7 (V.O.)\n"
            f"Pattern coherence exceeds random threshold. Recommending protocol hold.\n\n"
            f"NADIA\n"
            f"Override noted. Logging frame sequence now."
        )

        return ScreenplayDraft(
            scene_id=outline["scene_id"],
            scene_number=scene_num,
            title=title,
            environment_id=env_id,
            summary=summary,
            dramatic_beat=beat,
            screenplay_text=screenplay_text,
            estimated_duration_seconds=target_scene_duration,
        )

    def _mock_storyboard(self, ctx: dict[str, Any]) -> StoryboardDraft:
        scene: ScreenplayDraft = ctx["screenplay"]
        half_dur = round(max(4.0, scene.estimated_duration_seconds / 2.0), 1)
        shots = [
            ShotSpec(
                shot_id=f"{scene.scene_id}_shot_01",
                shot_number=1,
                shot_type=ShotType.ESTABLISHING,
                camera_movement="Slow dolly push-in",
                duration_seconds=half_dur,
                visual_prompt=(
                    f"Wide establishing frame of {scene.environment_id} during '{scene.title}', "
                    f"cinematic retro-futurist lighting, strong depth and atmospheric haze."
                ),
                dialogue_or_narration="HELIOS-7: Pattern coherence exceeds random threshold.",
                character_ids=["char_lead", "char_ai"],
                audio_cues=["low_hull_drone", "telemetry_chirp"],
            ),
            ShotSpec(
                shot_id=f"{scene.scene_id}_shot_02",
                shot_number=2,
                shot_type=ShotType.CLOSE_UP,
                camera_movement="Locked tripod micro-drift",
                duration_seconds=half_dur,
                visual_prompt=(
                    f"Close-up on Dr. Nadia Vance reflected in console glass as '{scene.dramatic_beat}' unfolds."
                ),
                dialogue_or_narration="NADIA: Override noted. Logging frame sequence now.",
                character_ids=["char_lead"],
                audio_cues=["console_click", "breath_in_mic"],
            ),
        ]
        return StoryboardDraft(shots=shots)


class OpenAICompatibleLLMProvider(LLMProvider):
    """Opt-in OpenAI-compatible JSON provider when user supplies an API key."""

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


def build_llm_provider(settings: StudioSettings) -> LLMProvider:
    """Select configured provider via AIProviderRegistry or fall back to MockLLMProvider."""
    from core.providers.registry import AIProviderRegistry
    from core.providers.text_adapters import MockDevAdapter

    registry = AIProviderRegistry(settings)
    adapter = registry.resolve_text_adapter(strict=False)
    if isinstance(adapter, MockDevAdapter):
        return MockLLMProvider()
    return adapter.as_llm_provider()
