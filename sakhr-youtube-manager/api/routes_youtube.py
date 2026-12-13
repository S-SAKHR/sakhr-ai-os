"""YouTube OAuth, approval-gated publishing, analytics, learning, and quota API routes."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from agents.publishing import ApprovalPolicyError, ChannelIsolationError
from core.contracts import (
    AnalyticsSnapshot,
    ApprovalDecision,
    ApprovalRequest,
    ChannelRecord,
    ProductionBundleStatus,
    PublishingRecord,
    QuotaBucketState,
    ShotProgressSummary,
    StrategyRecommendation,
    utc_now,
)
from youtube_api.client import YouTubeOperationForbiddenError
from youtube_api.oauth import OAuthSecurityError
from youtube_api.quotas import QuotaExceededError

router = APIRouter(prefix="/api/v1/youtube", tags=["youtube"])


class ConnectStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_hint: str = Field(default="primary", min_length=1, max_length=80)
    scopes: list[str] | None = None


class ConnectStartResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authorization_url: str
    state: str


class ConnectCallbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., min_length=3)
    state: str = Field(..., min_length=8)
    channel_id: str = Field(..., min_length=3)
    channel_title: str = Field(..., min_length=1, max_length=160)
    handle: str = Field(..., min_length=2, max_length=100)
    live_publish_allowed: bool = False


class PreparePublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_id: str
    strategy_id: str
    bundle_id: str
    desired_privacy: str = Field(default="private", pattern="^(private|unlisted|public)$")
    schedule_publish: bool = False
    requested_publish_at: datetime | None = None
    scene_database: dict[str, Any] | None = None


class PreparePublishResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    publishing_record: PublishingRecord
    approval_request: ApprovalRequest


class ExecutePublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    video_path: str = Field(..., min_length=1)
    channel_id: str | None = None
    decision: ApprovalDecision | None = None
    allow_private_draft_without_approval: bool = False


class ExecutePublishResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    publishing_record: PublishingRecord
    youtube_video_id: str
    mode: str


class AnalyticsIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_id: str
    youtube_video_id: str
    snapshot_date: str | None = None
    is_external_competitor: bool = False


class LearningAnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_id: str
    cycle_label: str = "weekly_cycle"
    video_metadata: dict[str, dict[str, Any]] | None = None


class ChannelOverviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: ChannelRecord
    publishing_records: list[PublishingRecord]
    analytics_snapshots: list[AnalyticsSnapshot]
    latest_recommendation: StrategyRecommendation | None = None
    quotas: list[QuotaBucketState]


@router.post("/channels/connect/start", response_model=ConnectStartResponse)
async def connect_channel_start(
    payload: ConnectStartRequest,
    request: Request,
) -> ConnectStartResponse:
    oauth = request.app.state.oauth_manager
    try:
        url, state = oauth.generate_authorization_url(
            channel_hint=payload.channel_hint,
            scopes=payload.scopes,
        )
        return ConnectStartResponse(authorization_url=url, state=state)
    except OAuthSecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/channels/connect/callback", response_model=ChannelRecord, status_code=201)
async def connect_channel_callback(
    payload: ConnectCallbackRequest,
    request: Request,
) -> ChannelRecord:
    oauth = request.app.state.oauth_manager
    try:
        return await oauth.handle_callback(
            code=payload.code,
            state=payload.state,
            channel_id=payload.channel_id,
            channel_title=payload.channel_title,
            handle=payload.handle,
            live_publish_allowed=payload.live_publish_allowed,
        )
    except OAuthSecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/publish/prepare", response_model=PreparePublishResponse, status_code=201)
async def prepare_publish(
    payload: PreparePublishRequest,
    request: Request,
) -> PreparePublishResponse:
    repo = request.app.state.repository
    publishing = request.app.state.publishing_agent

    strategy = repo.get_strategy(payload.strategy_id)
    if strategy is None:
        raise HTTPException(status_code=404, detail=f"Strategy '{payload.strategy_id}' not found.")

    now = utc_now()
    stub_bundle = ProductionBundleStatus(
        bundle_job_id=payload.bundle_id,
        idempotency_key=f"prep-{payload.bundle_id}",
        state="COMPLETED",
        current_stage="completed",
        shot_progress=ShotProgressSummary(total_shots=0, completed_shots=0),
        qa_passed=True,
        created_at=now,
        updated_at=now,
    )
    try:
        record, approval = publishing.prepare_publish(
            channel_id=payload.channel_id,
            bundle=stub_bundle,
            strategy=strategy,
            scene_database=payload.scene_database,
            desired_privacy=payload.desired_privacy,
            schedule_publish=payload.schedule_publish,
            requested_publish_at=payload.requested_publish_at,
        )
        return PreparePublishResponse(publishing_record=record, approval_request=approval)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/publish/{record_id}/execute", response_model=ExecutePublishResponse)
async def execute_publish(
    record_id: str,
    payload: ExecutePublishRequest,
    request: Request,
    x_channel_id: str | None = Header(default=None, alias="X-Channel-ID"),
) -> ExecutePublishResponse:
    repo = request.app.state.repository
    publishing = request.app.state.publishing_agent
    record = repo.get_publishing_record(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"PublishingRecord '{record_id}' not found.")

    scoped_channel_id = payload.channel_id or x_channel_id
    try:
        if scoped_channel_id and record.channel_id != scoped_channel_id:
            raise ChannelIsolationError(
                f"Channel '{scoped_channel_id}' cannot mutate PublishingRecord '{record_id}'."
            )
        if payload.decision is not None and record.approval_id is not None:
            publishing.record_approval(
                record.approval_id,
                payload.decision,
                channel_id=scoped_channel_id,
            )

        updated, upload = await publishing.execute_publish(
            record_id=record_id,
            video_path=payload.video_path,
            channel_id=scoped_channel_id,
            allow_private_draft_without_approval=payload.allow_private_draft_without_approval,
        )
        return ExecutePublishResponse(
            publishing_record=updated,
            youtube_video_id=upload.youtube_video_id,
            mode=upload.mode,
        )
    except (ApprovalPolicyError, ChannelIsolationError, YouTubeOperationForbiddenError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except QuotaExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/channels/{channel_id}/records/{record_id}", response_model=PublishingRecord)
async def get_channel_publishing_record(
    channel_id: str,
    record_id: str,
    request: Request,
) -> PublishingRecord:
    repo = request.app.state.repository
    record = repo.get_publishing_record(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"PublishingRecord '{record_id}' not found.")
    if record.channel_id != channel_id:
        raise HTTPException(
            status_code=403,
            detail=f"Channel '{channel_id}' cannot read PublishingRecord '{record_id}'.",
        )
    return record


@router.post("/channels/{channel_id}/publish/{record_id}/execute", response_model=ExecutePublishResponse)
async def execute_channel_publish(
    channel_id: str,
    record_id: str,
    payload: ExecutePublishRequest,
    request: Request,
) -> ExecutePublishResponse:
    scoped_payload = payload.model_copy(update={"channel_id": channel_id})
    return await execute_publish(record_id=record_id, payload=scoped_payload, request=request, x_channel_id=channel_id)


@router.post("/analytics/ingest", response_model=AnalyticsSnapshot, status_code=201)
async def ingest_analytics(
    payload: AnalyticsIngestRequest,
    request: Request,
) -> AnalyticsSnapshot:
    analytics = request.app.state.analytics_agent
    try:
        return await analytics.ingest_video_snapshot(
            channel_id=payload.channel_id,
            youtube_video_id=payload.youtube_video_id,
            snapshot_date=payload.snapshot_date,
            is_external_competitor=payload.is_external_competitor,
        )
    except QuotaExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc


@router.post("/learning/analyze", response_model=StrategyRecommendation, status_code=201)
async def analyze_learning(
    payload: LearningAnalyzeRequest,
    request: Request,
) -> StrategyRecommendation:
    growth = request.app.state.growth_strategist
    return growth.generate_recommendations(
        channel_id=payload.channel_id,
        cycle_label=payload.cycle_label,
        video_metadata=payload.video_metadata,
    )


@router.get("/quotas", response_model=list[QuotaBucketState])
async def get_quotas(
    request: Request,
    usage_date: str | None = Query(default=None),
    channel_id: str | None = Query(default=None),
) -> list[QuotaBucketState]:
    quota_tracker = request.app.state.quota_tracker
    return quota_tracker.snapshot(usage_date=usage_date, channel_id=channel_id)


@router.get("/channels/{channel_id}/quotas", response_model=list[QuotaBucketState])
async def get_channel_quotas(
    channel_id: str,
    request: Request,
    usage_date: str | None = Query(default=None),
) -> list[QuotaBucketState]:
    quota_tracker = request.app.state.quota_tracker
    return quota_tracker.snapshot(usage_date=usage_date, channel_id=channel_id)


@router.get("/channels/{channel_id}/overview", response_model=ChannelOverviewResponse)
async def get_channel_overview(
    channel_id: str,
    request: Request,
) -> ChannelOverviewResponse:
    repo = request.app.state.repository
    quota_tracker = request.app.state.quota_tracker
    channel = repo.get_channel(channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail=f"Channel '{channel_id}' not found.")

    return ChannelOverviewResponse(
        channel=channel,
        publishing_records=repo.list_publishing_records(channel_id),
        analytics_snapshots=repo.list_analytics_snapshots(channel_id),
        latest_recommendation=repo.get_latest_recommendation(channel_id),
        quotas=quota_tracker.snapshot(channel_id=channel_id),
    )
