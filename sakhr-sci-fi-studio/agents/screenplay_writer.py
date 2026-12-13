"""ScreenplayWriterAgent: expands scene outlines into formatted screenplay beats."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.base import StudioAgent
from core.contracts import CharacterSpec, EnvironmentSpec
from core.llm import ScreenplayDraft


@dataclass(frozen=True)
class ScreenplayInput:
    """Input bundle for ScreenplayWriterAgent."""

    outline: dict[str, str]
    characters: list[CharacterSpec]
    environments: list[EnvironmentSpec]
    scene_duration_seconds: float


class ScreenplayWriterAgent(StudioAgent[ScreenplayInput, ScreenplayDraft]):
    """Generates scene-level screenplay text and pacing metadata."""

    name = "ScreenplayWriterAgent"

    async def run(self, payload: ScreenplayInput, **kwargs: Any) -> ScreenplayDraft:
        system_prompt = (
            "You are ScreenplayWriterAgent. Write crisp, cinematic sci-fi screenplay dialogue "
            "and action lines matching the provided outline and character voices."
        )
        user_prompt = (
            f"Scene {payload.outline['scene_number']}: {payload.outline['title']} "
            f"in {payload.outline['environment_id']}. Summary: {payload.outline['summary']}"
        )
        return await self.llm.generate_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_model=ScreenplayDraft,
            context={
                "outline": payload.outline,
                "scene_duration_seconds": payload.scene_duration_seconds,
                "characters": [c.model_dump() for c in payload.characters],
                "environments": [e.model_dump() for e in payload.environments],
            },
        )
