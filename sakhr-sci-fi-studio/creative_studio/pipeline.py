"""Creative vertical slice pipeline producing validated SceneDatabase artifacts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from agents.research import ResearchAgent
from agents.screenplay_writer import ScreenplayInput, ScreenplayWriterAgent
from agents.story_architect import StoryArchitectAgent, StoryArchitectInput
from agents.storyboard import StoryboardAgent, StoryboardInput
from core.contracts import SceneDatabase, SceneSpec, TargetFormat
from core.llm import LLMProvider
from memory.repository import StudioRepository


@dataclass(frozen=True)
class BlueprintOutput:
    """Result bundle returned by CreativePipeline."""

    scene_database: SceneDatabase
    output_path: Path


class CreativePipeline:
    """Coordinates Research -> StoryArchitect -> Screenplay -> Storyboard agents."""

    def __init__(self, llm: LLMProvider, repository: StudioRepository) -> None:
        self.repository = repository
        self.research_agent = ResearchAgent(llm)
        self.story_architect = StoryArchitectAgent(llm)
        self.screenplay_writer = ScreenplayWriterAgent(llm)
        self.storyboard_agent = StoryboardAgent(llm)

    async def generate_scene_database(
        self,
        prompt: str,
        project_title: str,
        target_format: TargetFormat = TargetFormat.SHORT_FILM,
        target_duration_seconds: int = 90,
    ) -> BlueprintOutput:
        """Execute all four creative agents and persist a validated SceneDatabase."""
        research = await self.research_agent.run(prompt)
        architecture = await self.story_architect.run(
            StoryArchitectInput(
                prompt=prompt,
                project_title=project_title,
                research=research,
                target_format=target_format,
                target_duration_seconds=target_duration_seconds,
            )
        )

        num_scenes = max(1, len(architecture.scene_outlines))
        per_scene_duration = round(target_duration_seconds / num_scenes, 1)

        scenes: list[SceneSpec] = []
        for outline in architecture.scene_outlines:
            screenplay = await self.screenplay_writer.run(
                ScreenplayInput(
                    outline=outline,
                    characters=architecture.characters,
                    environments=architecture.environments,
                    scene_duration_seconds=per_scene_duration,
                )
            )
            scene_spec = await self.storyboard_agent.run(
                StoryboardInput(
                    screenplay=screenplay,
                    characters=architecture.characters,
                )
            )
            scenes.append(scene_spec)

        scene_db = SceneDatabase(
            manifest=architecture.manifest,
            research=research,
            characters=architecture.characters,
            environments=architecture.environments,
            scenes=scenes,
        )
        output_path = self.repository.save_scene_database(scene_db)
        return BlueprintOutput(scene_database=scene_db, output_path=output_path)
