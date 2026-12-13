"""Tests for Milestone 1 creative vertical slice and SceneDatabase output."""

from pathlib import Path

from core.contracts import SceneDatabase, TargetFormat
from core.llm import MockLLMProvider
from creative_studio.pipeline import CreativePipeline
from memory.repository import StudioRepository


async def test_creative_pipeline_generates_validated_scene_database(tmp_path: Path) -> None:
    repo = StudioRepository(tmp_path / "storage")
    pipeline = CreativePipeline(llm=MockLLMProvider(), repository=repo)

    output = await pipeline.generate_scene_database(
        prompt="A deep-space relay engineer intercepts a prime-number distress echo from Titan orbit.",
        project_title="Titan Echoes",
        target_format=TargetFormat.SHORT_FILM,
        target_duration_seconds=90,
    )

    db = output.scene_database
    assert db.manifest.title == "Titan Echoes"
    assert len(db.characters) >= 2
    assert len(db.environments) >= 2
    assert len(db.scenes) == 3
    assert all(len(scene.shots) >= 2 for scene in db.scenes)
    assert output.output_path.exists()

    # Reload JSON directly from disk and validate through Pydantic
    reloaded = SceneDatabase.model_validate_json(output.output_path.read_text(encoding="utf-8"))
    assert reloaded.manifest.project_id == db.manifest.project_id
    assert repo.get_scene_database(db.manifest.project_id) is not None
