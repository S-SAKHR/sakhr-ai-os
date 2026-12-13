"""Strictly channel-isolated Operator Review Console routes for sakhr-youtube-manager."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from agents.publishing import ApprovalPolicyError, ChannelIsolationError
from core.contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    ContentStrategyBrief,
    ProductionBundleStatus,
    PublishingRecord,
    TargetFormat,
    utc_now,
)
from production_client.exceptions import HumanApprovalRequiredError, StudioApiError
from youtube_api.client import YouTubeOperationForbiddenError
from youtube_api.quotas import QuotaExceededError

router = APIRouter(tags=["console"])

CONSOLE_DIR = Path(__file__).resolve().parents[1] / "frontend" / "console"


@router.get("/console", include_in_schema=False)
async def youtube_console_page() -> FileResponse:
    """Serve the zero-build mobile-first YouTube Manager Operator Console."""
    return FileResponse(CONSOLE_DIR / "index.html", media_type="text/html")


@router.get("/api/v1/console/overview")
async def get_youtube_console_overview(
    request: Request,
    channel_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return channel-scoped console overview (Channel A cannot read Channel B's data)."""
    repo = request.app.state.repository
    quota_tracker = request.app.state.quota_tracker
    channels = repo.list_channels()

    active_channel = None
    if channel_id is not None:
        active_channel = repo.get_channel(channel_id)
        if active_channel is None:
            raise HTTPException(status_code=404, detail=f"Channel '{channel_id}' not found.")
    elif channels:
        active_channel = channels[0]

    channel_summaries = [
        {"channel_id": c.channel_id, "title": c.title, "handle": c.handle}
        for c in channels
    ]

    if active_channel is None:
        return {
            "service": "sakhr-youtube-manager",
            "channels": [],
            "active_channel": None,
            "publishing_records": [],
            "pending_approvals": [],
            "analytics_snapshots": [],
            "recommendations": [],
            "quotas": [q.model_dump(mode="json") for q in quota_tracker.snapshot()],
            "strategies": [s.model_dump(mode="json") for s in repo.list_strategies()],
            "trend_reports": [t.model_dump(mode="json") for t in repo.list_trend_reports()],
        }

    cid = active_channel.channel_id
    pub_records = repo.list_publishing_records(cid)
    pending_approvals: list[dict[str, Any]] = []
    for rec in pub_records:
        if rec.approval_id:
            appr = repo.get_approval(rec.approval_id)
            if appr is not None and appr.status == ApprovalStatus.PENDING:
                dispatch = (
                    repo.get_dispatch_by_job_id(rec.bundle_id)
                    if hasattr(repo, "get_dispatch_by_job_id")
                    else None
                )
                staged_video_path = None
                if isinstance(dispatch, dict) and isinstance(dispatch.get("draft"), dict):
                    staged_video_path = dispatch["draft"].get("video_path")
                pending_approvals.append(
                    {
                        "record_id": rec.id,
                        "bundle_id": rec.bundle_id,
                        "channel_id": cid,
                        "title": rec.title,
                        "privacy_status": rec.privacy_status,
                        "scheduled_publish_at": (
                            rec.scheduled_publish_at.isoformat()
                            if rec.scheduled_publish_at
                            else None
                        ),
                        "video_path": staged_video_path,
                        "approval": appr.model_dump(mode="json"),
                    }
                )

    return {
        "service": "sakhr-youtube-manager",
        "channels": channel_summaries,
        "active_channel": active_channel.model_dump(mode="json"),
        "publishing_records": [r.model_dump(mode="json") for r in pub_records],
        "pending_approvals": pending_approvals,
        "analytics_snapshots": [
            s.model_dump(mode="json") for s in repo.list_analytics_snapshots(cid)
        ],
        "recommendations": [
            rec.model_dump(mode="json") for rec in repo.list_strategy_recommendations(cid)
        ],
        "quotas": [q.model_dump(mode="json") for q in quota_tracker.snapshot(channel_id=cid)],
        "strategies": [s.model_dump(mode="json") for s in repo.list_strategies()],
        "trend_reports": [t.model_dump(mode="json") for t in repo.list_trend_reports()],
    }


@router.post("/api/v1/console/channels/{channel_id}/approvals/{approval_id}", response_model=ApprovalRequest)
async def decide_channel_approval(
    channel_id: str,
    approval_id: str,
    decision: ApprovalDecision,
    request: Request,
) -> ApprovalRequest:
    """Approve or reject a publishing approval strictly scoped to channel_id."""
    publishing = request.app.state.publishing_agent
    try:
        return publishing.record_approval(
            approval_id,
            decision,
            channel_id=channel_id,
        )
    except ChannelIsolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class ConsoleProduceAndStageRequest(BaseModel):
    """Console payload to produce a Studio bundle from a strategy card or manual brief and stage publish."""

    model_config = ConfigDict(extra="forbid")

    strategy_id: str | None = None
    manual_title: str | None = Field(default=None, min_length=3, max_length=140)
    manual_prompt: str | None = Field(default=None, min_length=20, max_length=3000)
    target_format: TargetFormat = TargetFormat.SHORT_FILM
    target_duration_seconds: int = Field(default=24, ge=15, le=3600)
    desired_privacy: str = Field(default="private", pattern="^(private|unlisted|public)$")
    schedule_publish: bool = False
    requested_publish_at: datetime | None = None
    commercial_required: bool = True
    reviewer: str = Field(default="channel_operator", min_length=2, max_length=80)


class ConsoleProduceAndStageResponse(BaseModel):
    """Combined Studio bundle + YouTube SEO/Schedule staging response."""

    model_config = ConfigDict(extra="forbid")

    bundle_status: ProductionBundleStatus
    staged_sandbox: dict[str, Any]
    publishing_record: PublishingRecord
    approval_request: ApprovalRequest


class ConsoleApproveExecuteRequest(BaseModel):
    """Console payload to approve and execute sandbox/client upload for a staged record."""

    model_config = ConfigDict(extra="forbid")

    reviewer: str = Field(..., min_length=2, max_length=80)
    decision_notes: str = Field(default="Approved and executed via Console", max_length=500)
    video_path: str | None = None


class ConsoleApproveExecuteResponse(BaseModel):
    """Result of atomic approve + sandbox/client upload execution."""

    model_config = ConfigDict(extra="forbid")

    publishing_record: PublishingRecord
    youtube_video_id: str
    mode: str


@router.post(
    "/api/v1/console/channels/{channel_id}/produce-and-stage",
    response_model=ConsoleProduceAndStageResponse,
    status_code=201,
)
async def console_produce_and_stage(
    channel_id: str,
    payload: ConsoleProduceAndStageRequest,
    request: Request,
) -> ConsoleProduceAndStageResponse:
    """Produce a video bundle via Studio ProductionClient, prepare SEO + Schedule, and queue for approval."""
    repo = request.app.state.repository
    video_agent = request.app.state.video_production_agent
    prod_client = request.app.state.production_client
    publishing = request.app.state.publishing_agent

    if repo.get_channel(channel_id) is None:
        raise HTTPException(status_code=404, detail=f"Channel '{channel_id}' not found.")

    if not payload.reviewer or payload.reviewer in {"anonymous", "bot", "auto"}:
        raise HTTPException(status_code=403, detail="Reviewer must be a verified human operator.")

    strategy: ContentStrategyBrief | None = None
    if payload.strategy_id:
        strategy = repo.get_strategy(payload.strategy_id)
        if strategy is None:
            raise HTTPException(status_code=404, detail=f"Strategy '{payload.strategy_id}' not found.")
    elif payload.manual_title and payload.manual_prompt:
        strategy = ContentStrategyBrief(
            working_title=payload.manual_title,
            target_format=payload.target_format,
            target_duration_seconds=payload.target_duration_seconds,
            audience_hook=f"Explore {payload.manual_title}: a hard sci-fi telemetry chronicle.",
            thumbnail_concept=f"High-contrast orbital silhouette for {payload.manual_title}.",
            studio_prompt=payload.manual_prompt,
            tags=["sci-fi", payload.target_format.value, "sakhr-studio"],
            requires_human_approval=True,
        )
        repo.save_strategy(strategy)
    else:
        raise HTTPException(
            status_code=400,
            detail="Provide either 'strategy_id' or both 'manual_title' and 'manual_prompt'.",
        )

    dispatch_approval = ApprovalRequest(
        job_id=strategy.strategy_id,
        stage="youtube_strategy_dispatch",
        requested_action=f"Dispatch production job '{strategy.working_title}' to studio",
        reason="Approved by console operator for studio production bundle.",
        requested_by="sakhr-youtube-manager",
        status=ApprovalStatus.APPROVED,
        reviewer=payload.reviewer,
        decision_notes="Approved via Console Produce & Stage",
        decided_at=utc_now(),
    )
    repo.save_approval(dispatch_approval)

    try:
        prod_result = await video_agent.produce_and_stage(
            strategy=strategy,
            approval=dispatch_approval,
            require_studio_approval=False,
            commercial_required=payload.commercial_required,
        )
    except HumanApprovalRequiredError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except StudioApiError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Studio service unavailable ({prod_client.base_url}): {type(exc).__name__}: {exc}",
        ) from exc

    scene_db: dict[str, Any] | None = None
    if prod_result.bundle_status.project_id:
        try:
            scene_db = await prod_client.get_scene_database(prod_result.bundle_status.project_id)
        except (StudioApiError, httpx.HTTPError):
            scene_db = None

    try:
        pub_record, pub_approval = publishing.prepare_publish(
            channel_id=channel_id,
            bundle=prod_result.bundle_status,
            strategy=strategy,
            scene_database=scene_db,
            desired_privacy=payload.desired_privacy,
            schedule_publish=payload.schedule_publish,
            requested_publish_at=payload.requested_publish_at,
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return ConsoleProduceAndStageResponse(
        bundle_status=prod_result.bundle_status,
        staged_sandbox=prod_result.staged_sandbox,
        publishing_record=pub_record,
        approval_request=pub_approval,
    )


@router.post(
    "/api/v1/console/channels/{channel_id}/publish/{record_id}/approve-and-execute",
    response_model=ConsoleApproveExecuteResponse,
)
async def console_approve_and_execute(
    channel_id: str,
    record_id: str,
    payload: ConsoleApproveExecuteRequest,
    request: Request,
) -> ConsoleApproveExecuteResponse:
    """Approve a channel-scoped PublishingRecord and execute Sandbox/Client upload."""
    repo = request.app.state.repository
    publishing = request.app.state.publishing_agent
    record = repo.get_publishing_record(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"PublishingRecord '{record_id}' not found.")
    if record.channel_id != channel_id:
        raise HTTPException(
            status_code=403,
            detail=f"Channel '{channel_id}' cannot mutate PublishingRecord '{record_id}'.",
        )

    video_path = (payload.video_path or "").strip()
    if not video_path and hasattr(repo, "get_dispatch_by_job_id"):
        dispatch = repo.get_dispatch_by_job_id(record.bundle_id)
        if isinstance(dispatch, dict) and isinstance(dispatch.get("draft"), dict):
            video_path = str(dispatch["draft"].get("video_path") or "").strip()

    if not video_path:
        raise HTTPException(
            status_code=400,
            detail="No video_path available for this bundle. Provide a local video_path or produce a bundle via Studio first.",
        )

    try:
        if record.approval_id is not None:
            publishing.record_approval(
                record.approval_id,
                ApprovalDecision(
                    approved=True,
                    reviewer=payload.reviewer,
                    decision_notes=payload.decision_notes,
                ),
                channel_id=channel_id,
            )
        updated, upload = await publishing.execute_publish(
            record_id=record_id,
            video_path=video_path,
            channel_id=channel_id,
        )
        return ConsoleApproveExecuteResponse(
            publishing_record=updated,
            youtube_video_id=upload.youtube_video_id,
            mode=upload.mode,
        )
    except (ApprovalPolicyError, ChannelIsolationError, YouTubeOperationForbiddenError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except QuotaExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
