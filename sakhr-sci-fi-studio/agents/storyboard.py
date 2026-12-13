"""StoryboardAgent: breaks a scene screenplay into typed ShotSpec entries."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.base import StudioAgent
from core.contracts import CharacterSpec, SceneSpec
from core.llm import ScreenplayDraft, StoryboardDraft


@dataclass(frozen=True)
class StoryboardInput:
    """Input bundle for StoryboardAgent."""

    screenplay: ScreenplayDraft
    characters: list[CharacterSpec]


class StoryboardAgent(StudioAgent[StoryboardInput, SceneSpec]):
    """Converts a ScreenplayDraft into a validated SceneSpec with shots."""

    name = "StoryboardAgent"

    async def run(self, payload: StoryboardInput, **kwargs: Any) -> SceneSpec:
        system_prompt = (
            "You are StoryboardAgent. Decompose the screenplay scene into camera shots with "
            "framing, movement, duration, visual prompts, and valid character_ids."
        )
        user_prompt = (
            f"Storyboard scene '{payload.screenplay.title}':\n"
            f"{payload.screenplay.screenplay_text}"
        )
        draft = await self.llm.generate_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_model=StoryboardDraft,
            context={
                "screenplay": payload.screenplay,
                "characters": [c.model_dump() for c in payload.characters],
            },
        )
        return SceneSpec(
            scene_id=payload.screenplay.scene_id,
            scene_number=payload.screenplay.scene_number,
            title=payload.screenplay.title,
            environment_id=payload.screenplay.environment_id,
            summary=payload.screenplay.summary,
            dramatic_beat=payload.screenplay.dramatic_beat,
            screenplay_text=payload.screenplay.screenplay_text,
            shots=draft.shots,
            estimated_duration_seconds=payload.screenplay.estimated_duration_seconds,
        )
