"""Shared pytest fixtures for sakhr-sci-fi-studio."""

from pathlib import Path

import pytest

from core.config import StudioSettings


@pytest.fixture
def studio_settings(tmp_path: Path) -> StudioSettings:
    """Isolated StudioSettings pointing to a temporary storage directory."""
    return StudioSettings(
        storage_dir=tmp_path / "studio_storage",
        llm_provider="mock",
        retry_base_delay_seconds=0.01,
        max_job_attempts=3,
    )
