"""Intelligence and approval gate endpoints for sakhr-youtube-manager."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from core.contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ContentStrategyBrief,
    TargetFormat,
    TrendReport,
)

router = APIRouter(prefix="/api/v1/strategy", tags=["strategy"])


class StrategyGenerateRequest(BaseModel):
    """Input payload for generating a trend-backed YouTube strategy brief."""

    model_config = ConfigDict(extra="forbid")

    seed_domain: str = Field(..., min_length=3, max_length=160)
    target_format: TargetFormat = TargetFormat.SHORT_FILM
    target_duration_seconds: int = Field(default=90, ge=15, le=3600)


class StrategyGenerateResponse(BaseModel):
    """Combined trend report, strategy brief, and pending approval gate."""

    model_config = ConfigDict(extra="forbid")

    trend_report: TrendReport
    strategy: ContentStrategyBrief
    approval_gate: ApprovalRequest


@router.post("/generate", response_model=StrategyGenerateResponse, status_code=201)
async def generate_strategy(
    payload: StrategyGenerateRequest,
    request: Request,
) -> StrategyGenerateResponse:
    """Run TrendHunterAgent + ContentStrategistAgent and create an approval gate."""
    pipeline = request.app.state.intelligence_pipeline
    pkg = await pipeline.generate_strategy_package(
        seed_domain=payload.seed_domain,
        target_format=payload.target_format,
        target_duration_seconds=payload.target_duration_seconds,
    )
    return StrategyGenerateResponse(
        trend_report=pkg.trend_report,
        strategy=pkg.strategy,
        approval_gate=pkg.approval_gate,
    )


@router.post("/approvals/{approval_id}", response_model=ApprovalRequest)
async def decide_strategy_approval(
    approval_id: str,
    decision: ApprovalDecision,
    request: Request,
) -> ApprovalRequest:
    """Approve or reject a strategy dispatch gate."""
    pipeline = request.app.state.intelligence_pipeline
    try:
        return pipeline.record_approval_decision(approval_id, decision)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
