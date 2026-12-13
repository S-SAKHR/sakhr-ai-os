"""AnalyticsAgent: ingests owned & competitor snapshots while flagging unavailable metrics."""

from __future__ import annotations

from datetime import datetime, timezone

from core.contracts import AnalyticsSnapshot
from memory.repository import ManagerRepository
from youtube_api.client import YouTubeClientProtocol

EXTERNAL_UNAVAILABLE_METRICS = [
    "impressions",
    "ctr",
    "watch_time_minutes",
    "average_view_duration_sec",
    "audience_retention_curve",
]


class AnalyticsAgent:
    """Ingests YouTube analytics snapshots into SQLite with honest competitor caveats."""

    name = "AnalyticsAgent"

    def __init__(
        self,
        *,
        repository: ManagerRepository,
        youtube_client: YouTubeClientProtocol,
    ) -> None:
        self.repository = repository
        self.youtube_client = youtube_client

    async def ingest_video_snapshot(
        self,
        *,
        channel_id: str,
        youtube_video_id: str,
        snapshot_date: str | None = None,
        is_external_competitor: bool = False,
    ) -> AnalyticsSnapshot:
        """Fetch and persist an analytics snapshot for a video."""
        date_str = snapshot_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        snap = await self.youtube_client.fetch_video_analytics(
            channel_id=channel_id,
            youtube_video_id=youtube_video_id,
            snapshot_date=date_str,
            is_external_competitor=is_external_competitor,
        )
        return self.repository.save_analytics_snapshot(snap)

    def record_external_snapshot(
        self,
        snapshot: AnalyticsSnapshot,
    ) -> AnalyticsSnapshot:
        """Persist an externally observed snapshot, enforcing unavailable-metric flags for competitors."""
        if snapshot.is_external_competitor:
            missing = set(snapshot.unavailable_metrics) | set(EXTERNAL_UNAVAILABLE_METRICS)
            snapshot.unavailable_metrics = sorted(missing)
            snapshot.impressions = None
            snapshot.ctr = None
            snapshot.watch_time_minutes = 0.0
            snapshot.average_view_duration_sec = 0.0
        return self.repository.save_analytics_snapshot(snapshot)
