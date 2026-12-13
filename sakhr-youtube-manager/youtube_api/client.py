"""Quota-aware YouTube API client protocol with Sandbox and opt-in Google implementations."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field

from core.contracts import AnalyticsSnapshot, ChannelRecord
from memory.repository import ManagerRepository
from youtube_api.oauth import YouTubeOAuthManager
from youtube_api.quotas import QuotaTracker


class YouTubeOperationForbiddenError(PermissionError):
    """Raised whenever a prohibited operation (such as videos.delete) is attempted."""


class LiveModeDisabledError(RuntimeError):
    """Raised if GoogleYouTubeClient is invoked while YOUTUBE_LIVE_MODE is false."""


class UploadResult(BaseModel):
    """Structured outcome from resumable video upload."""

    model_config = ConfigDict(extra="forbid")

    youtube_video_id: str
    channel_id: str
    privacy_status: str
    scheduled_publish_at: datetime | None = None
    chunks_uploaded: int = Field(..., ge=1)
    bytes_uploaded: int = Field(..., ge=1)
    mode: str


class YouTubeClientProtocol(Protocol):
    """Common contract shared by SandboxYouTubeClient and GoogleYouTubeClient."""

    async def get_channel_profile(self, channel_id: str) -> ChannelRecord:
        """Inspect connected channel profile."""

    async def resumable_upload_video(
        self,
        *,
        channel_id: str,
        video_path: Path | str,
        title: str,
        description: str,
        tags: list[str],
        privacy_status: str,
        publish_at: datetime | None = None,
        chunk_size_bytes: int = 262_144,
    ) -> UploadResult:
        """Upload video via chunked resumable protocol."""

    async def update_video_metadata(
        self,
        *,
        channel_id: str,
        youtube_video_id: str,
        title: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
        privacy_status: str | None = None,
        publish_at: datetime | None = None,
    ) -> dict[str, Any]:
        """Update video metadata or schedule."""

    async def fetch_video_analytics(
        self,
        *,
        channel_id: str,
        youtube_video_id: str,
        snapshot_date: str,
        is_external_competitor: bool = False,
    ) -> AnalyticsSnapshot:
        """Fetch analytics metrics for a video."""

    async def delete_video(self, channel_id: str, youtube_video_id: str) -> None:
        """Permanently blocked in Milestones 1-3 for safety."""


def _validate_upload_constraints(
    video_path: Path,
    privacy_status: str,
    publish_at: datetime | None,
) -> int:
    if not video_path.exists() or video_path.stat().st_size <= 0:
        raise FileNotFoundError(f"Video file missing or empty: '{video_path}'.")
    if publish_at is not None and privacy_status != "private":
        raise ValueError("YouTube requires privacy_status='private' when scheduled publishAt is set.")
    return video_path.stat().st_size


class SandboxYouTubeClient:
    """Deterministic offline YouTube simulator (default safe client)."""

    def __init__(
        self,
        *,
        repository: ManagerRepository,
        quota_tracker: QuotaTracker,
    ) -> None:
        self.repository = repository
        self.quota_tracker = quota_tracker
        self._videos: dict[str, dict[str, Any]] = {}

    async def get_channel_profile(self, channel_id: str) -> ChannelRecord:
        self.quota_tracker.consume("channels.list", channel_id=channel_id)
        channel = self.repository.get_channel(channel_id)
        if channel is None:
            raise KeyError(f"Channel '{channel_id}' is not connected.")
        return channel

    async def resumable_upload_video(
        self,
        *,
        channel_id: str,
        video_path: Path | str,
        title: str,
        description: str,
        tags: list[str],
        privacy_status: str,
        publish_at: datetime | None = None,
        chunk_size_bytes: int = 262_144,
    ) -> UploadResult:
        path = Path(video_path)
        size = _validate_upload_constraints(path, privacy_status, publish_at)
        self.quota_tracker.consume("videos.insert", channel_id=channel_id)

        chunks = 0
        with path.open("rb") as handle:
            while handle.read(chunk_size_bytes):
                chunks += 1

        digest = hashlib.sha256(f"{channel_id}:{title}:{path.name}".encode("utf-8")).hexdigest()[:11]
        video_id = f"sbx_{digest}"
        self._videos[video_id] = {
            "youtube_video_id": video_id,
            "channel_id": channel_id,
            "title": title,
            "description": description,
            "tags": list(tags),
            "privacy_status": privacy_status,
            "publish_at": publish_at.isoformat() if publish_at else None,
            "bytes_uploaded": size,
            "chunks_uploaded": chunks,
        }
        return UploadResult(
            youtube_video_id=video_id,
            channel_id=channel_id,
            privacy_status=privacy_status,
            scheduled_publish_at=publish_at,
            chunks_uploaded=chunks,
            bytes_uploaded=size,
            mode="sandbox",
        )

    async def update_video_metadata(
        self,
        *,
        channel_id: str,
        youtube_video_id: str,
        title: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
        privacy_status: str | None = None,
        publish_at: datetime | None = None,
    ) -> dict[str, Any]:
        self.quota_tracker.consume("videos.update", channel_id=channel_id)
        if youtube_video_id not in self._videos:
            raise KeyError(f"Sandbox video '{youtube_video_id}' not found.")
        record = self._videos[youtube_video_id]
        if record["channel_id"] != channel_id:
            raise YouTubeOperationForbiddenError(
                f"Channel '{channel_id}' cannot mutate video '{youtube_video_id}' owned by another channel."
            )
        if publish_at is not None and (privacy_status or record["privacy_status"]) != "private":
            raise ValueError("YouTube requires privacy_status='private' when setting publishAt.")
        if title is not None:
            record["title"] = title
        if description is not None:
            record["description"] = description
        if tags is not None:
            record["tags"] = list(tags)
        if privacy_status is not None:
            record["privacy_status"] = privacy_status
        if publish_at is not None:
            record["publish_at"] = publish_at.isoformat()
        return dict(record)

    async def fetch_video_analytics(
        self,
        *,
        channel_id: str,
        youtube_video_id: str,
        snapshot_date: str,
        is_external_competitor: bool = False,
    ) -> AnalyticsSnapshot:
        self.quota_tracker.consume("analytics.query", channel_id=channel_id)
        seed = int(hashlib.sha256(youtube_video_id.encode("utf-8")).hexdigest()[:6], 16)
        views = 450 + (seed % 1800)
        avg_dur = round(28.0 + (seed % 35), 2)
        watch_time = round((views * avg_dur) / 60.0, 2)
        if is_external_competitor:
            return AnalyticsSnapshot(
                channel_id=channel_id,
                youtube_video_id=youtube_video_id,
                snapshot_date=snapshot_date,
                views=views,
                watch_time_minutes=0.0,
                average_view_duration_sec=0.0,
                impressions=None,
                ctr=None,
                likes=max(10, views // 20),
                comments_count=max(2, views // 90),
                is_external_competitor=True,
                unavailable_metrics=[
                    "impressions",
                    "ctr",
                    "watch_time_minutes",
                    "average_view_duration_sec",
                    "audience_retention_curve",
                ],
            )
        return AnalyticsSnapshot(
            channel_id=channel_id,
            youtube_video_id=youtube_video_id,
            snapshot_date=snapshot_date,
            views=views,
            watch_time_minutes=watch_time,
            average_view_duration_sec=avg_dur,
            impressions=views * 12,
            ctr=round(4.5 + (seed % 35) / 10.0, 2),
            likes=max(15, views // 15),
            comments_count=max(3, views // 75),
            is_external_competitor=False,
            unavailable_metrics=[],
        )

    async def delete_video(self, channel_id: str, youtube_video_id: str) -> None:
        raise YouTubeOperationForbiddenError(
            "videos.delete is strictly prohibited by SAKHR safety policy."
        )


class GoogleYouTubeClient:
    """Opt-in live YouTube Data API v3 & Analytics adapter (disabled unless live_mode=True)."""

    DATA_API_BASE = "https://www.googleapis.com/youtube/v3"
    UPLOAD_API_BASE = "https://www.googleapis.com/upload/youtube/v3"
    ANALYTICS_API_BASE = "https://youtubeanalytics.googleapis.com/v2"

    def __init__(
        self,
        *,
        oauth_manager: YouTubeOAuthManager,
        quota_tracker: QuotaTracker,
        live_mode: bool = False,
        timeout: float = 30.0,
    ) -> None:
        self.oauth_manager = oauth_manager
        self.quota_tracker = quota_tracker
        self.live_mode = live_mode
        self.timeout = timeout

    def _require_live_mode(self) -> None:
        if not self.live_mode:
            raise LiveModeDisabledError(
                "GoogleYouTubeClient is blocked when YOUTUBE_LIVE_MODE is false."
            )

    async def get_channel_profile(self, channel_id: str) -> ChannelRecord:
        self._require_live_mode()
        token = await self.oauth_manager.get_valid_access_token(channel_id)
        self.quota_tracker.consume("channels.list")
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(
                f"{self.DATA_API_BASE}/channels",
                params={"part": "snippet", "id": channel_id},
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            items = resp.json().get("items", [])
        if not items:
            raise KeyError(f"YouTube channel '{channel_id}' not returned by channels.list.")
        snippet = items[0]["snippet"]
        return ChannelRecord(
            channel_id=channel_id,
            title=snippet.get("title", channel_id),
            handle=snippet.get("customUrl", f"@{channel_id}"),
            live_publish_allowed=True,
        )

    async def resumable_upload_video(
        self,
        *,
        channel_id: str,
        video_path: Path | str,
        title: str,
        description: str,
        tags: list[str],
        privacy_status: str,
        publish_at: datetime | None = None,
        chunk_size_bytes: int = 1_048_576,
    ) -> UploadResult:
        self._require_live_mode()
        path = Path(video_path)
        size = _validate_upload_constraints(path, privacy_status, publish_at)
        token = await self.oauth_manager.get_valid_access_token(channel_id)
        self.quota_tracker.consume("videos.insert")

        status_body: dict[str, Any] = {"privacyStatus": privacy_status}
        if publish_at is not None:
            status_body["publishAt"] = publish_at.isoformat()
        metadata = {
            "snippet": {"title": title, "description": description, "tags": tags},
            "status": status_body,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            init_resp = await client.post(
                f"{self.UPLOAD_API_BASE}/videos",
                params={"uploadType": "resumable", "part": "snippet,status"},
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Upload-Content-Length": str(size),
                    "X-Upload-Content-Type": "video/mp4",
                    "Content-Type": "application/json; charset=UTF-8",
                },
                content=json.dumps(metadata),
            )
            init_resp.raise_for_status()
            upload_url = init_resp.headers["Location"]

            chunks = 0
            offset = 0
            video_id = ""
            with path.open("rb") as handle:
                while True:
                    chunk = handle.read(chunk_size_bytes)
                    if not chunk:
                        break
                    chunks += 1
                    end = offset + len(chunk) - 1
                    put_resp = await client.put(
                        upload_url,
                        headers={
                            "Content-Range": f"bytes {offset}-{end}/{size}",
                            "Content-Type": "video/mp4",
                        },
                        content=chunk,
                    )
                    offset += len(chunk)
                    if put_resp.status_code in {200, 201}:
                        video_id = put_resp.json()["id"]

        return UploadResult(
            youtube_video_id=video_id,
            channel_id=channel_id,
            privacy_status=privacy_status,
            scheduled_publish_at=publish_at,
            chunks_uploaded=chunks,
            bytes_uploaded=size,
            mode="google_live",
        )

    async def update_video_metadata(
        self,
        *,
        channel_id: str,
        youtube_video_id: str,
        title: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
        privacy_status: str | None = None,
        publish_at: datetime | None = None,
    ) -> dict[str, Any]:
        self._require_live_mode()
        token = await self.oauth_manager.get_valid_access_token(channel_id)
        self.quota_tracker.consume("videos.update")
        body: dict[str, Any] = {"id": youtube_video_id}
        if any(v is not None for v in (title, description, tags)):
            body["snippet"] = {
                k: v
                for k, v in {"title": title, "description": description, "tags": tags}.items()
                if v is not None
            }
        if privacy_status is not None or publish_at is not None:
            status_obj: dict[str, Any] = {}
            if privacy_status is not None:
                status_obj["privacyStatus"] = privacy_status
            if publish_at is not None:
                status_obj["publishAt"] = publish_at.isoformat()
            body["status"] = status_obj
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.put(
                f"{self.DATA_API_BASE}/videos",
                params={"part": ",".join(k for k in ("snippet", "status") if k in body)},
                headers={"Authorization": f"Bearer {token}"},
                json=body,
            )
            resp.raise_for_status()
            return resp.json()

    async def fetch_video_analytics(
        self,
        *,
        channel_id: str,
        youtube_video_id: str,
        snapshot_date: str,
        is_external_competitor: bool = False,
    ) -> AnalyticsSnapshot:
        self._require_live_mode()
        if is_external_competitor:
            raise YouTubeOperationForbiddenError(
                "YouTube Analytics API cannot query internal metrics for external competitor channels."
            )
        token = await self.oauth_manager.get_valid_access_token(channel_id)
        self.quota_tracker.consume("analytics.query", channel_id=channel_id)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(
                f"{self.ANALYTICS_API_BASE}/reports",
                params={
                    "ids": f"channel=={channel_id}",
                    "startDate": snapshot_date,
                    "endDate": snapshot_date,
                    "metrics": "views,estimatedMinutesWatched,averageViewDuration,likes,comments",
                    "filters": f"video=={youtube_video_id}",
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            rows = resp.json().get("rows", [])
        row = rows[0] if rows else [0, 0.0, 0.0, 0, 0]
        return AnalyticsSnapshot(
            channel_id=channel_id,
            youtube_video_id=youtube_video_id,
            snapshot_date=snapshot_date,
            views=int(row[0]),
            watch_time_minutes=float(row[1]),
            average_view_duration_sec=float(row[2]),
            likes=int(row[3]),
            comments_count=int(row[4]),
        )

    async def delete_video(self, channel_id: str, youtube_video_id: str) -> None:
        raise YouTubeOperationForbiddenError(
            "videos.delete is strictly prohibited by SAKHR safety policy."
        )
