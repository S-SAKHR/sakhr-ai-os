"""Tests for durable SQLite persistence, schema migrations, and legacy JSON import."""

import sqlite3
from pathlib import Path

from core.contracts import (
    AgentRunRecord,
    AssetRecord,
    ProductionJobRequest,
    ProductionJobStatus,
)
from core.llm import MockLLMProvider
from creative_studio.pipeline import CreativePipeline
from memory.repository import StudioRepository, compute_sha256
from memory.sqlite_migrations import apply_studio_migrations


async def test_sqlite_repository_persistence_and_migration_safety(tmp_path: Path) -> None:
    storage_dir = tmp_path / "studio_storage"
    repo = StudioRepository(storage_dir)
    assert repo.get_schema_version() == 2

    # Idempotent re-application of migrations performs 0 duplicate changes
    with sqlite3.connect(repo.db_path) as conn:
        assert apply_studio_migrations(conn) == 0

    pipeline = CreativePipeline(llm=MockLLMProvider(), repository=repo)
    blueprint = await pipeline.generate_scene_database(
        prompt="A derelict solar collector wakes up with a repeating telemetry cipher.",
        project_title="Solar Cipher",
    )
    project_id = blueprint.scene_database.manifest.project_id

    # Register asset + agent run + quota usage
    sample_file = storage_dir / "sample.bin"
    sample_file.write_bytes(b"sakhr-test-payload")
    asset = repo.register_asset(
        AssetRecord(
            project_id=project_id,
            scene_id="scene_01",
            shot_id="scene_01_shot_01",
            asset_type="shot_clip",
            file_path=str(sample_file),
            sha256_hash=compute_sha256(sample_file),
            duration_seconds=3.5,
            license_tag="Internal-MIT-Compatible",
            model_id="sakhr-motion-plate-t2v-v1",
        )
    )
    repo.record_agent_run(
        AgentRunRecord(
            project_id=project_id,
            agent_name="ResearchAgent",
            stage="creative_blueprint",
            status="completed",
            duration_ms=12,
            summary="Done",
        )
    )
    quota = repo.increment_model_quota("wan-2.2", "2026-12-10", count=2)
    assert quota.request_count == 2

    # Re-open fresh repository instance pointing at same SQLite file to verify durability
    reopened = StudioRepository(storage_dir)
    loaded_db = reopened.get_scene_database(project_id)
    assert loaded_db is not None
    assert loaded_db.manifest.title == "Solar Cipher"
    assert len(reopened.list_assets(project_id)) == 1
    assert reopened.list_assets(project_id)[0].asset_id == asset.asset_id
    assert len(reopened.list_agent_runs(project_id)) == 1
    assert reopened.get_model_quota_usage("wan-2.2", "2026-12-10") == 2


def test_sqlite_migrates_legacy_json_jobs(tmp_path: Path) -> None:
    storage_dir = tmp_path / "legacy_storage"
    jobs_dir = storage_dir / "jobs"
    jobs_dir.mkdir(parents=True)

    status = ProductionJobStatus(job_id="job_legacy01", idempotency_key="legacy-idem-01")
    req = ProductionJobRequest(
        idempotency_key="legacy-idem-01",
        project_title="Legacy Project",
        prompt="Legacy orbital signal prompt waiting for SQLite migration.",
    )
    (jobs_dir / "job_legacy01.json").write_text(status.model_dump_json(), encoding="utf-8")
    (jobs_dir / "job_legacy01.request.json").write_text(req.model_dump_json(), encoding="utf-8")

    repo = StudioRepository(storage_dir)
    loaded = repo.get_job("job_legacy01")
    assert loaded is not None
    assert loaded.idempotency_key == "legacy-idem-01"
    assert repo.get_job_request("job_legacy01") is not None
