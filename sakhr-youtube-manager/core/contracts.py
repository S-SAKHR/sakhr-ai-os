"""Documented cross-service and manager contracts for sakhr-youtube-manager (Schema v1.0.0)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.0.0"


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    """Generate a prefixed identifier."""
    return f"{prefix}_{uuid4().hex[:12]}"


class JobState(str, Enum):
    """Studio orchestrator lifecycle states as documented in the HTTP contract."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ApprovalStatus(str, Enum):
    """Human-in-the-loop approval status."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class TargetFormat(str, Enum):
    """Supported production output formats."""

    YOUTUBE_SHORT = "youtube_short"
    SHORT_FILM = "short_film"
    EPISODIC_PILOT = "episodic_pilot"
    EXPLAINER = "explainer"


class ApprovalRequest(BaseModel):
    """Human-in-the-loop approval gate contract."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str = Field(default_factory=lambda: new_id("appr"))
    job_id: str = Field(..., min_length=3)
    stage: str = Field(..., min_length=2, max_length=80)
    requested_action: str = Field(..., min_length=3, max_length=300)
    reason: str = Field(..., min_length=5, max_length=500)
    requested_by: str = Field(default="sakhr-youtube-manager", min_length=2, max_length=80)
    status: ApprovalStatus = ApprovalStatus.PENDING
    reviewer: str | None = None
    decision_notes: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    decided_at: datetime | None = None
    expires_at: datetime | None = None


class ApprovalDecision(BaseModel):
    """Payload to approve or reject a pending approval gate."""

    model_config = ConfigDict(extra="forbid")

    approved: bool
    reviewer: str = Field(..., min_length=2, max_length=80)
    decision_notes: str = Field(default="", max_length=500)


class ProductionJobRequest(BaseModel):
    """Contract sent to sakhr-sci-fi-studio POST /api/v1/jobs."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    idempotency_key: str = Field(..., min_length=8, max_length=128)
    project_title: str = Field(..., min_length=2, max_length=140)
    prompt: str = Field(..., min_length=10, max_length=3000)
    target_format: TargetFormat = TargetFormat.SHORT_FILM
    target_duration_seconds: int = Field(default=90, ge=15, le=3600)
    requested_by: str = Field(default="sakhr-youtube-manager", min_length=2, max_length=100)
    require_human_approval: bool = True
    pre_approved_by: str | None = Field(default=None, max_length=100)
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class JobStateTransition(BaseModel):
    """Studio job transition audit entry."""

    model_config = ConfigDict(extra="forbid")

    from_state: JobState | None
    to_state: JobState
    stage: str
    reason: str
    timestamp: datetime


class ProductionJobStatus(BaseModel):
    """Response contract returned by sakhr-sci-fi-studio job endpoints."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    job_id: str
    idempotency_key: str
    project_id: str | None = None
    state: JobState
    current_stage: str
    attempt_count: int = Field(..., ge=0)
    max_attempts: int = Field(..., ge=1)
    requires_approval: bool
    pending_approval: ApprovalRequest | None = None
    error_message: str | None = None
    scene_database_path: str | None = None
    history: list[JobStateTransition] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class TrendSignal(BaseModel):
    """Sci-fi YouTube niche trend item surfaced by TrendHunterAgent."""

    model_config = ConfigDict(extra="forbid")

    trend_id: str = Field(default_factory=lambda: new_id("trend"))
    topic: str = Field(..., min_length=3, max_length=160)
    niche: str = Field(default="hard-sci-fi", min_length=2, max_length=80)
    demand_score: float = Field(..., ge=0.0, le=1.0)
    competition_level: str = Field(..., pattern="^(low|medium|high)$")
    hook_angles: list[str] = Field(..., min_length=1)
    rationale: str = Field(..., min_length=10, max_length=500)


class TrendReport(BaseModel):
    """Structured output of TrendHunterAgent."""

    model_config = ConfigDict(extra="forbid")

    report_id: str = Field(default_factory=lambda: new_id("trep"))
    seed_domain: str = Field(..., min_length=2, max_length=120)
    signals: list[TrendSignal] = Field(..., min_length=1)
    generated_at: datetime = Field(default_factory=utc_now)


class ContentStrategyBrief(BaseModel):
    """Actionable YouTube content strategy & studio production prompt."""

    model_config = ConfigDict(extra="forbid")

    strategy_id: str = Field(default_factory=lambda: new_id("strat"))
    working_title: str = Field(..., min_length=3, max_length=140)
    target_format: TargetFormat
    target_duration_seconds: int = Field(..., ge=15, le=3600)
    audience_hook: str = Field(..., min_length=10, max_length=400)
    thumbnail_concept: str = Field(..., min_length=10, max_length=400)
    studio_prompt: str = Field(..., min_length=20, max_length=3000)
    tags: list[str] = Field(default_factory=list, min_length=1)
    requires_human_approval: bool = True
    generated_at: datetime = Field(default_factory=utc_now)


class ProducedAssetInfo(BaseModel):
    """Asset metadata returned by sakhr-sci-fi-studio production bundle endpoints."""

    model_config = ConfigDict(extra="forbid")

    asset_id: str
    asset_type: str
    file_path: str
    sha256_hash: str
    duration_seconds: float | None = None
    license_tag: str


class ShotProgressSummary(BaseModel):
    """Shot generation progress snapshot returned inside ProductionBundleStatus."""

    model_config = ConfigDict(extra="forbid")

    total_shots: int = Field(..., ge=0)
    completed_shots: int = Field(..., ge=0)
    failed_shots: int = Field(default=0, ge=0)
    strategy_breakdown: dict[str, int] = Field(default_factory=dict)


class ProductionBundleRequest(BaseModel):
    """Milestone 2 cross-service request for video + SRT + thumbnail asset bundle."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    idempotency_key: str = Field(..., min_length=8, max_length=128)
    project_title: str = Field(..., min_length=2, max_length=140)
    prompt: str = Field(..., min_length=10, max_length=3000)
    target_format: TargetFormat = TargetFormat.SHORT_FILM
    target_duration_seconds: int = Field(default=24, ge=15, le=3600)
    commercial_required: bool = True
    available_vram_gb: float = Field(default=0.0, ge=0.0)
    requested_by: str = Field(default="sakhr-youtube-manager", min_length=2, max_length=100)
    require_human_approval: bool = True
    pre_approved_by: str | None = Field(default=None, max_length=100)
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProductionBundleStatus(BaseModel):
    """Milestone 2 status snapshot returned by sakhr-sci-fi-studio bundle endpoints."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    bundle_job_id: str
    idempotency_key: str
    project_id: str | None = None
    state: JobState
    current_stage: str
    shot_progress: ShotProgressSummary
    qa_passed: bool = False
    qa_report: dict[str, Any] = Field(default_factory=dict)
    video_asset: ProducedAssetInfo | None = None
    subtitle_asset: ProducedAssetInfo | None = None
    thumbnail_asset: ProducedAssetInfo | None = None
    scene_database_path: str | None = None
    pending_approval: ApprovalRequest | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class ChannelRecord(BaseModel):
    """Connected YouTube channel metadata persisted in SQLite."""

    model_config = ConfigDict(extra="forbid")

    channel_id: str = Field(..., min_length=3)
    title: str = Field(..., min_length=1, max_length=160)
    handle: str = Field(..., min_length=2, max_length=100)
    default_privacy: str = Field(default="private", pattern="^(private|unlisted|public)$")
    live_publish_allowed: bool = False
    status: str = Field(default="connected", min_length=2, max_length=40)
    created_at: datetime = Field(default_factory=utc_now)


class OAuthTokenRecord(BaseModel):
    """Encrypted OAuth token row stored at rest (ciphertext only)."""

    model_config = ConfigDict(extra="forbid")

    channel_id: str
    encrypted_access_token: str
    encrypted_refresh_token: str
    scopes: list[str] = Field(default_factory=list)
    expires_at: datetime
    updated_at: datetime = Field(default_factory=utc_now)


class QuotaBucketState(BaseModel):
    """Daily YouTube Data API quota ledger entry."""

    model_config = ConfigDict(extra="forbid")

    usage_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    bucket_name: str = Field(..., min_length=2)
    units_used: int = Field(default=0, ge=0)
    daily_limit: int = Field(..., ge=1)


class PublishingRecord(BaseModel):
    """Tracked publishing or staging record in SQLite."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: new_id("pub"))
    channel_id: str
    bundle_id: str
    youtube_video_id: str | None = None
    title: str = Field(..., min_length=3, max_length=100)
    description: str = Field(..., min_length=10, max_length=5000)
    tags: list[str] = Field(default_factory=list)
    privacy_status: str = Field(default="private", pattern="^(private|unlisted|public)$")
    scheduled_publish_at: datetime | None = None
    approval_id: str | None = None
    status: str = Field(default="AWAITING_APPROVAL")
    created_at: datetime = Field(default_factory=utc_now)


class AnalyticsSnapshot(BaseModel):
    """Per-video YouTube analytics observation stored in SQLite."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: new_id("snap"))
    channel_id: str
    youtube_video_id: str
    snapshot_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    views: int = Field(default=0, ge=0)
    watch_time_minutes: float = Field(default=0.0, ge=0.0)
    average_view_duration_sec: float = Field(default=0.0, ge=0.0)
    impressions: int | None = Field(default=None, ge=0)
    ctr: float | None = Field(default=None, ge=0.0, le=100.0)
    likes: int = Field(default=0, ge=0)
    comments_count: int = Field(default=0, ge=0)
    is_external_competitor: bool = False
    unavailable_metrics: list[str] = Field(default_factory=list)


class StrategyRecommendation(BaseModel):
    """Evidence-based strategy update from PerformanceLearningAgent."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: new_id("rec"))
    channel_id: str
    cycle_label: str = Field(..., min_length=2, max_length=80)
    findings: dict[str, Any] = Field(default_factory=dict)
    proposed_adjustments: dict[str, Any] = Field(default_factory=dict)
    confidence_note: str = Field(..., min_length=10, max_length=600)
    created_at: datetime = Field(default_factory=utc_now)
