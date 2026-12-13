"""Repository factory driven by STORAGE_BACKEND=sqlite|postgres."""

from __future__ import annotations

from typing import Any

from core.config import ManagerSettings
from memory.base import AbstractManagerRepository
from memory.postgres_repository import PostgresManagerRepository
from memory.repository import ManagerRepository


def create_manager_repository(
    settings: ManagerSettings,
    *,
    postgres_pool: Any | None = None,
    auto_migrate: bool = True,
) -> AbstractManagerRepository:
    """Instantiate configured durable storage backend (SQLite default)."""
    backend = settings.storage_backend.strip().lower()
    if backend == "sqlite":
        return ManagerRepository(settings.storage_dir)
    if backend in {"postgres", "postgresql"}:
        if postgres_pool is None and not settings.postgres_dsn:
            raise ValueError(
                "STORAGE_BACKEND=postgres requires YM_POSTGRES_DSN or an explicit connection pool."
            )
        return PostgresManagerRepository(
            dsn=settings.postgres_dsn,
            storage_dir=settings.storage_dir,
            pool=postgres_pool,
            min_pool_size=settings.postgres_min_pool_size,
            max_pool_size=settings.postgres_max_pool_size,
            auto_migrate=auto_migrate,
        )
    raise ValueError(f"Unsupported STORAGE_BACKEND '{settings.storage_backend}'. Use 'sqlite' or 'postgres'.")
