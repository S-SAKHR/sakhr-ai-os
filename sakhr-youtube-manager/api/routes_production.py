"""Approval-gated production dispatch & video bundle endpoints for sakhr-youtube-manager."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from core.contracts import ProductionBundleStatus, ProductionJobStatus
from production_client.exceptions import HumanApprovalRequiredError, StudioApiError

router = APIRouter(prefix="/api/v1/production", tags=["production"])


class DispatchStrategyRequest(BaseModel):
    """Request to dispatch an approved strategy to sakhr-sci-fi-studio."""

    model_config = ConfigDict(extra="forbid")

    strategy_id: str = Field(..., min_length=3)
    approval_id: str = Field(..., min_length=3)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)
    require_studio_approval: bool = True
    commercial_required: bool = True


class VideoBundleDispatchResponse(BaseModel):
    """Combined studio bundle status and sandbox-staged YouTube package."""

    model_config = ConfigDict(extra="forbid")

    bundle_status: ProductionBundleStatus
    staged_sandbox: dict[str, object]


def _load_strategy_and_approval(request: Request, strategy_id: str, approval_id: str):
    repository = request.app.state.repository
    strategy = repository.get_strategy(strategy_id)
    if strategy is None:
        raise HTTPException(status_code=404, detail=f"Strategy '{strategy_id}' not found.")
    approval = repository.get_approval(approval_id)
    if approval is None:
        raise HTTPException(status_code=404, detail=f"Approval '{approval_id}' not found.")
    return strategy, approval


@router.post("/dispatch", response_model=ProductionJobStatus, status_code=202)
async def dispatch_to_studio(
    payload: DispatchStrategyRequest,
    request: Request,
) -> ProductionJobStatus:
    """Dispatch an approved strategy brief to sakhr-sci-fi-studio."""
    strategy, approval = _load_strategy_and_approval(
        request, payload.strategy_id, payload.approval_id
    )
    client = request.app.state.production_client

    try:
        return await client.submit_strategy(
            strategy=strategy,
            approval=approval,
            idempotency_key=payload.idempotency_key,
            require_studio_approval=payload.require_studio_approval,
        )
    except HumanApprovalRequiredError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except StudioApiError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/video-bundle", response_model=VideoBundleDispatchResponse, status_code=202)
async def request_video_bundle(
    payload: DispatchStrategyRequest,
    request: Request,
) -> VideoBundleDispatchResponse:
    """Request a multi-scene video + SRT + thumbnail bundle and stage in YouTubeSandboxAdapter."""
    strategy, approval = _load_strategy_and_approval(
        request, payload.strategy_id, payload.approval_id
    )
    agent = request.app.state.video_production_agent
    try:
        res = await agent.produce_and_stage(
            strategy=strategy,
            approval=approval,
            idempotency_key=payload.idempotency_key,
            require_studio_approval=payload.require_studio_approval,
            commercial_required=payload.commercial_required,
        )
        return VideoBundleDispatchResponse(
            bundle_status=res.bundle_status,
            staged_sandbox=res.staged_sandbox,
        )
    except HumanApprovalRequiredError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except StudioApiError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/video-bundle/{bundle_job_id}", response_model=ProductionBundleStatus)
async def track_video_bundle(
    bundle_job_id: str,
    request: Request,
) -> ProductionBundleStatus:
    """Track shot and assembly progress for a studio video bundle."""
    client = request.app.state.production_client
    try:
        return await client.get_bundle_status(bundle_job_id)
    except StudioApiError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
