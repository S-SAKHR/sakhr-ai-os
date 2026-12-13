"""Repository factory driven by STORAGE_BACKEND=sqlite|postgres."""

from __future__ import annotations

from typing import Any

from core.config import StudioSettings
from memory.base import AbstractStudioRepository
from memory.postgres_repository import PostgresStudioRepository
from memory.repository import StudioRepository


def create_studio_repository(
    settings: StudioSettings,
    *,
    postgres_pool: Any | None = None,
    auto_migrate: bool = True,
) -> AbstractStudioRepository:
    """Instantiate configured durable storage backend (SQLite default)."""
    backend = settings.storage_backend.strip().lower()
    if backend == "sqlite":
        return StudioRepository(settings.storage_dir)
    if backend in {"postgres", "postgresql"}:
        if postgres_pool is None and not settings.postgres_dsn:
            raise ValueError(
                "STORAGE_BACKEND=postgres requires STUDIO_POSTGRES_DSN or an explicit connection pool."
            )
        return PostgresStudioRepository(
            dsn=settings.postgres_dsn,
            storage_dir=settings.storage_dir,
            pool=postgres_pool,
            min_pool_size=settings.postgres_min_pool_size,
            max_pool_size=settings.postgres_max_pool_size,
            auto_migrate=auto_migrate,
        )
    raise ValueError(f"Unsupported STORAGE_BACKEND '{settings.storage_backend}'. Use 'sqlite' or 'postgres'.")
