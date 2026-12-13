"""Tests for QuotaTracker enforcement and SandboxYouTubeClient / GoogleYouTubeClient safety."""

from datetime import timedelta
from pathlib import Path

import pytest

from core.contracts import ChannelRecord, utc_now
from core.security import TokenVault
from memory.repository import ManagerRepository
from youtube_api.client import (
    GoogleYouTubeClient,
    LiveModeDisabledError,
    SandboxYouTubeClient,
    YouTubeOperationForbiddenError,
)
from youtube_api.oauth import YouTubeOAuthManager
from youtube_api.quotas import QuotaExceededError, QuotaTracker


def test_quota_tracker_enforces_bucket_and_daily_limits(tmp_path: Path) -> None:
    repo = ManagerRepository(tmp_path / "storage")
    tracker = QuotaTracker(
        repository=repo,
        bucket_limits={
            "total_daily_units": 4_000,
            "videos.insert": 3_200,
            "search.list": 200,
        },
    )

    # 2 uploads = 3,200 units (at videos.insert cap)
    tracker.consume("videos.insert", usage_date="2026-12-10")
    tracker.consume("videos.insert", usage_date="2026-12-10")
    with pytest.raises(QuotaExceededError, match="videos.insert"):
        tracker.consume("videos.insert", usage_date="2026-12-10")

    # Remaining global budget is 800 units; search.list bucket cap is 200 units
    tracker.consume("search.list", usage_date="2026-12-10")
    tracker.consume("search.list", usage_date="2026-12-10")
    with pytest.raises(QuotaExceededError, match="search.list"):
        tracker.consume("search.list", usage_date="2026-12-10")


async def test_sandbox_resumable_upload_schedule_and_safety_blocks(tmp_path: Path) -> None:
    repo = ManagerRepository(tmp_path / "storage")
    repo.save_channel(
        ChannelRecord(
            channel_id="UC_SANDBOX_1",
            title="SAKHR Test Channel",
            handle="@sakhrtest",
        )
    )
    tracker = QuotaTracker(repository=repo)
    client = SandboxYouTubeClient(repository=repo, quota_tracker=tracker)

    profile = await client.get_channel_profile("UC_SANDBOX_1")
    assert profile.title == "SAKHR Test Channel"

    video_file = tmp_path / "chunked_sample.mp4"
    # 300 KB to force 2 chunks at 262,144 bytes
    video_file.write_bytes(b"0" * 300_000)

    publish_time = utc_now() + timedelta(days=2)
    # Scheduling with public privacy must fail
    with pytest.raises(ValueError, match="privacy_status='private'"):
        await client.resumable_upload_video(
            channel_id="UC_SANDBOX_1",
            video_path=video_file,
            title="Invalid Public Schedule",
            description="Testing schedule validation constraint.",
            tags=["scifi"],
            privacy_status="public",
            publish_at=publish_time,
        )

    upload = await client.resumable_upload_video(
        channel_id="UC_SANDBOX_1",
        video_path=video_file,
        title="Orbital Telemetry",
        description="Scheduled private upload simulation.",
        tags=["scifi", "orbital"],
        privacy_status="private",
        publish_at=publish_time,
        chunk_size_bytes=262_144,
    )
    assert upload.chunks_uploaded == 2
    assert upload.bytes_uploaded == 300_000
    assert upload.scheduled_publish_at == publish_time
    assert upload.mode == "sandbox"

    updated = await client.update_video_metadata(
        channel_id="UC_SANDBOX_1",
        youtube_video_id=upload.youtube_video_id,
        title="Orbital Telemetry (Director Cut)",
    )
    assert updated["title"] == "Orbital Telemetry (Director Cut)"

    # External competitor analytics explicitly flags unavailable internal metrics
    comp_snap = await client.fetch_video_analytics(
        channel_id="UC_COMPETITOR",
        youtube_video_id="ext_vid_1",
        snapshot_date="2026-12-10",
        is_external_competitor=True,
    )
    assert comp_snap.is_external_competitor is True
    assert comp_snap.ctr is None
    assert "audience_retention_curve" in comp_snap.unavailable_metrics

    # delete_video must always raise YouTubeOperationForbiddenError
    with pytest.raises(YouTubeOperationForbiddenError):
        await client.delete_video("UC_SANDBOX_1", upload.youtube_video_id)

    # GoogleYouTubeClient blocked when live_mode=False
    oauth = YouTubeOAuthManager(repository=repo, vault=TokenVault(), live_mode=False)
    google_client = GoogleYouTubeClient(
        oauth_manager=oauth,
        quota_tracker=tracker,
        live_mode=False,
    )
    with pytest.raises(LiveModeDisabledError):
        await google_client.get_channel_profile("UC_SANDBOX_1")
    with pytest.raises(YouTubeOperationForbiddenError):
        await google_client.delete_video("UC_SANDBOX_1", "vid_1")
