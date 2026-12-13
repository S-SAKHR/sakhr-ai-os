"""StoryArchitectAgent: constructs manifest, characters, environments, and scene outlines."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.base import StudioAgent
from core.contracts import ResearchDossier, TargetFormat
from core.llm import StoryArchitectureDraft


@dataclass(frozen=True)
class StoryArchitectInput:
    """Input bundle for StoryArchitectAgent."""

    prompt: str
    project_title: str
    research: ResearchDossier
    target_format: TargetFormat = TargetFormat.SHORT_FILM
    target_duration_seconds: int = 90


class StoryArchitectAgent(StudioAgent[StoryArchitectInput, StoryArchitectureDraft]):
    """Builds multi-scene story architecture with consistent character/environment IDs."""

    name = "StoryArchitectAgent"

    async def run(self, payload: StoryArchitectInput, **kwargs: Any) -> StoryArchitectureDraft:
        system_prompt = (
            "You are StoryArchitectAgent. Create a coherent sci-fi ProjectManifest, CharacterSpec "
            "list, EnvironmentSpec list, and ordered multi-scene outlines."
        )
        user_prompt = (
            f"Title: {payload.project_title}\n"
            f"Prompt: {payload.prompt}\n"
            f"Premise: {payload.research.core_premise}"
        )
        return await self.llm.generate_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_model=StoryArchitectureDraft,
            context={
                "project_title": payload.project_title,
                "target_format": payload.target_format.value,
                "target_duration_seconds": payload.target_duration_seconds,
                "research": payload.research.model_dump(),
            },
        )
