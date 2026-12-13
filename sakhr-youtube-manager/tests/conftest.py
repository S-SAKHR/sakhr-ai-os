"""Shared pytest fixtures for sakhr-youtube-manager."""

from pathlib import Path

import pytest

from core.config import ManagerSettings


@pytest.fixture
def manager_settings(tmp_path: Path) -> ManagerSettings:
    """Isolated ManagerSettings pointing to a temporary storage directory."""
    return ManagerSettings(
        storage_dir=tmp_path / "manager_storage",
        llm_provider="mock",
        studio_base_url="http://127.0.0.1:8001",
        youtube_live_publish_enabled=False,
    )
