"""Slice 1 tests: Repository factory routing, mocked PostgreSQL + pgvector DDL, and parity."""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import pytest

from core.config import StudioSettings
from core.contracts import (
    CharacterSpec,
    EnvironmentSpec,
    ProductionJobStatus,
    ProjectManifest,
    ResearchDossier,
    SceneDatabase,
    SceneSpec,
    ShotSpec,
    ShotType,
)
from memory.factory import create_studio_repository
from memory.postgres_migrations import apply_studio_postgres_migrations
from memory.postgres_repository import PostgresStudioRepository
from memory.repository import StudioRepository


class _FakeCursor:
    def __init__(self, state: dict) -> None:
        self.state = state
        self._rows: list = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql: str, params=None) -> None:
        self.state["queries"].append((sql, params))
        norm = " ".join(sql.split())
        if "SELECT version FROM schema_migrations" in norm:
            self._rows = [(v,) for v in sorted(self.state["migrations"])]
        elif norm.startswith("INSERT INTO schema_migrations"):
            self.state["migrations"].add(params[0])
        elif norm.startswith("INSERT INTO jobs"):
            self.state["jobs"][params[0]] = params[4]
        elif norm.startswith("SELECT status_json FROM jobs WHERE job_id"):
            val = self.state["jobs"].get(params[0])
            self._rows = [(val,)] if val is not None else []
        elif norm.startswith("INSERT INTO projects"):
            self.state["projects"][params[0]] = {"title": params[2], "scene_db_json": params[8]}
        elif norm.startswith("SELECT scene_db_json FROM projects WHERE project_id"):
            proj = self.state["projects"].get(params[0])
            self._rows = [(proj["scene_db_json"],)] if proj else []
        elif "FROM projects" in norm and "embedding <=>" in norm:
            self._rows = [
                (pid, data["title"], 0.9875)
                for pid, data in self.state["projects"].items()
            ][: params[2]]
        else:
            self._rows = []

    def fetchall(self) -> list:
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _FakeConnection:
    def __init__(self, state: dict) -> None:
        self.state = state
        self.commits = 0

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.state)

    def commit(self) -> None:
        self.commits += 1


class _FakePool:
    def __init__(self) -> None:
        self.state = {"migrations": set(), "queries": [], "jobs": {}, "projects": {}}

    @contextmanager
    def connection(self):
        yield _FakeConnection(self.state)


def test_studio_factory_routes_sqlite_and_postgres(tmp_path: Path) -> None:
    sqlite_cfg = StudioSettings(storage_dir=tmp_path / "sqlite_s", storage_backend="sqlite")
    repo = create_studio_repository(sqlite_cfg)
    assert isinstance(repo, StudioRepository)

    bad_pg = StudioSettings(storage_dir=tmp_path / "pg_s", storage_backend="postgres", postgres_dsn=None)
    with pytest.raises(ValueError, match="STUDIO_POSTGRES_DSN"):
        create_studio_repository(bad_pg)

    pool = _FakePool()
    pg_cfg = StudioSettings(storage_dir=tmp_path / "pg_ok", storage_backend="postgres")
    pg_repo = create_studio_repository(pg_cfg, postgres_pool=pool)
    assert isinstance(pg_repo, PostgresStudioRepository)

    # Verify pgvector extension, HNSW index, and idempotent re-run
    ddl_sql = "\n".join(sql for sql, _ in pool.state["queries"])
    assert "CREATE EXTENSION IF NOT EXISTS vector" in ddl_sql
    assert "vector(1536)" in ddl_sql
    assert "USING hnsw (embedding vector_cosine_ops)" in ddl_sql

    with pool.connection() as conn:
        assert apply_studio_postgres_migrations(conn) == 0


def test_studio_postgres_parameterized_queries_and_similarity_search(tmp_path: Path) -> None:
    pool = _FakePool()
    repo = PostgresStudioRepository(storage_dir=tmp_path / "pg_repo", pool=pool)

    job = ProductionJobStatus(job_id="job_pg_1", idempotency_key="idem-pg-001")
    repo.save_job(job)
    loaded = repo.get_job("job_pg_1")
    assert loaded is not None
    assert loaded.job_id == "job_pg_1"

    scene_db = SceneDatabase(
        manifest=ProjectManifest(
            project_id="proj_pg_1",
            title="PgVector Station",
            logline="An orbital station archives vector memories across time.",
            visual_style="Crisp brutalist lighting",
            themes=["memory", "orbit"],
        ),
        research=ResearchDossier(
            core_premise="Vectorized narrative continuity across orbital stations.",
            scientific_anchors=["Orbital telemetry"],
            visual_references=["Slate steel walls"],
        ),
        characters=[
            CharacterSpec(
                character_id="c1",
                name="Nadia",
                role="protagonist",
                archetype="Engineer",
                visual_description="Thermal flight suit with copper patches.",
                voice_profile="Calm",
                motivations=["Preserve logs"],
            )
        ],
        environments=[
            EnvironmentSpec(
                environment_id="e1",
                name="Deck A",
                setting_type="orbital",
                era_or_tech_level="2080s",
                atmosphere="Humid",
                lighting_palette="Amber",
                key_landmarks=["Viewport"],
                audio_ambience="Low hum",
            )
        ],
        scenes=[
            SceneSpec(
                scene_id="s1",
                scene_number=1,
                title="Opening",
                environment_id="e1",
                summary="Nadia checks the archive drive.",
                dramatic_beat="Discovery",
                screenplay_text="INT. DECK A - NIGHT\nNadia checks the vector archive.",
                estimated_duration_seconds=10.0,
                shots=[
                    ShotSpec(
                        shot_id="sh1",
                        shot_number=1,
                        shot_type=ShotType.WIDE,
                        camera_movement="Static",
                        duration_seconds=10.0,
                        visual_prompt="Wide frame of Deck A telemetry bay.",
                        character_ids=["c1"],
                    )
                ],
            )
        ],
    )
    out = repo.save_scene_database(scene_db)
    assert out.exists()
    assert repo.get_scene_database("proj_pg_1") is not None

    repo.upsert_entity_embedding(entity_type="project", entity_id="proj_pg_1", embedding=[0.1, 0.2, 0.3])
    hits = repo.search_similar_entities([0.1, 0.2, 0.3], entity_type="project", limit=3)
    assert len(hits) == 1
    assert hits[0]["entity_id"] == "proj_pg_1"

    # Also verify SQLite cosine similarity fallback
    sqlite_repo = StudioRepository(tmp_path / "sqlite_sim")
    sqlite_repo.save_scene_database(scene_db)
    sqlite_repo.upsert_entity_embedding(entity_type="project", entity_id="proj_pg_1", embedding=[1.0, 0.0, 0.0])
    s_hits = sqlite_repo.search_similar_entities([1.0, 0.0, 0.0], entity_type="project", limit=2)
    assert s_hits[0]["entity_id"] == "proj_pg_1"
    assert s_hits[0]["similarity"] == pytest.approx(1.0)
