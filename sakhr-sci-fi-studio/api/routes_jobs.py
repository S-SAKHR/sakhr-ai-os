"""Production job orchestration and approval endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request

from core.contracts import ApprovalDecision, ProductionJobRequest, ProductionJobStatus
from core.orchestrator import (
    InvalidStateTransitionError,
    JobNotFoundError,
    PermissionDeniedError,
)

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.post("", response_model=ProductionJobStatus, status_code=202)
async def submit_production_job(
    payload: ProductionJobRequest,
    request: Request,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ProductionJobStatus:
    """Submit a production job idempotently and advance through initial orchestrator gates."""
    if idempotency_key_header and idempotency_key_header != payload.idempotency_key:
        raise HTTPException(
            status_code=400,
            detail="Idempotency-Key header does not match payload idempotency_key.",
        )

    orchestrator = request.app.state.orchestrator
    try:
        queued = orchestrator.submit_job(payload)
        return await orchestrator.execute_job(queued.job_id)
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("", response_model=list[ProductionJobStatus])
async def list_production_jobs(request: Request) -> list[ProductionJobStatus]:
    """List all tracked production jobs."""
    return request.app.state.repository.list_jobs()


@router.get("/{job_id}", response_model=ProductionJobStatus)
async def get_production_job(job_id: str, request: Request) -> ProductionJobStatus:
    """Retrieve the current status of a production job."""
    orchestrator = request.app.state.orchestrator
    try:
        return orchestrator.get_job(job_id)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{job_id}/approve", response_model=ProductionJobStatus)
async def decide_job_approval(
    job_id: str,
    decision: ApprovalDecision,
    request: Request,
) -> ProductionJobStatus:
    """Approve or reject a job waiting at a human approval gate."""
    orchestrator = request.app.state.orchestrator
    try:
        return await orchestrator.resolve_approval(job_id, decision)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
