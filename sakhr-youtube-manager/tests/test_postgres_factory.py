"""Slice 1 tests: Manager repository factory, mocked Postgres + pgvector DDL, and search."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest

from core.config import ManagerSettings
from core.contracts import ChannelRecord, ContentStrategyBrief, TargetFormat
from memory.factory import create_manager_repository
from memory.postgres_migrations import apply_manager_postgres_migrations
from memory.postgres_repository import PostgresManagerRepository
from memory.repository import ManagerRepository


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
        elif norm.startswith("INSERT INTO channels"):
            self.state["channels"][params[0]] = params
        elif norm.startswith("SELECT channel_id"):
            row = self.state["channels"].get(params[0])
            self._rows = [row] if row else []
        elif norm.startswith("INSERT INTO strategies"):
            self.state["strategies"][params[0]] = {"title": params[1], "brief_json": params[3]}
        elif "FROM strategies" in norm and "embedding <=>" in norm:
            self._rows = [
                (sid, data["title"], 0.991)
                for sid, data in self.state["strategies"].items()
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

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.state)

    def commit(self) -> None:
        return None


class _FakePool:
    def __init__(self) -> None:
        self.state = {"migrations": set(), "queries": [], "channels": {}, "strategies": {}}

    @contextmanager
    def connection(self):
        yield _FakeConnection(self.state)


def test_manager_factory_routes_sqlite_and_postgres(tmp_path: Path) -> None:
    sqlite_cfg = ManagerSettings(storage_dir=tmp_path / "sqlite_m", storage_backend="sqlite")
    assert isinstance(create_manager_repository(sqlite_cfg), ManagerRepository)

    bad_pg = ManagerSettings(storage_dir=tmp_path / "pg_m", storage_backend="postgres", postgres_dsn=None)
    with pytest.raises(ValueError, match="YM_POSTGRES_DSN"):
        create_manager_repository(bad_pg)

    pool = _FakePool()
    pg_cfg = ManagerSettings(storage_dir=tmp_path / "pg_m_ok", storage_backend="postgres")
    pg_repo = create_manager_repository(pg_cfg, postgres_pool=pool)
    assert isinstance(pg_repo, PostgresManagerRepository)

    ddl_sql = "\n".join(sql for sql, _ in pool.state["queries"])
    assert "CREATE EXTENSION IF NOT EXISTS vector" in ddl_sql
    assert "vector(1536)" in ddl_sql
    assert "USING hnsw (embedding vector_cosine_ops)" in ddl_sql

    with pool.connection() as conn:
        assert apply_manager_postgres_migrations(conn) == 0


def test_manager_postgres_and_sqlite_similarity_search(tmp_path: Path) -> None:
    pool = _FakePool()
    pg_repo = PostgresManagerRepository(storage_dir=tmp_path / "pg_m_repo", pool=pool)
    ch = ChannelRecord(channel_id="UC_PG_1", title="PG Channel", handle="@pgchan")
    pg_repo.save_channel(ch)
    loaded = pg_repo.get_channel("UC_PG_1")
    assert loaded is not None and loaded.title == "PG Channel"

    brief = ContentStrategyBrief(
        strategy_id="strat_pg_1",
        working_title="Vector Orbit",
        target_format=TargetFormat.SHORT_FILM,
        target_duration_seconds=60,
        audience_hook="Why signal delays break mission control.",
        thumbnail_concept="Amber telemetry screen.",
        studio_prompt="Create a grounded hard sci-fi narrative about telemetry echoes.",
        tags=["sci-fi"],
    )
    pg_repo.save_strategy(brief)
    pg_repo.upsert_strategy_embedding(strategy_id="strat_pg_1", embedding=[0.5, 0.5])
    hits = pg_repo.search_similar_strategies([0.5, 0.5], limit=3)
    assert len(hits) == 1
    assert hits[0]["strategy_id"] == "strat_pg_1"

    sqlite_repo = ManagerRepository(tmp_path / "sqlite_m_sim")
    sqlite_repo.save_strategy(brief)
    sqlite_repo.upsert_strategy_embedding(strategy_id="strat_pg_1", embedding=[0.0, 1.0])
    s_hits = sqlite_repo.search_similar_strategies([0.0, 1.0], limit=2)
    assert s_hits[0]["strategy_id"] == "strat_pg_1"
    assert s_hits[0]["similarity"] == pytest.approx(1.0)
