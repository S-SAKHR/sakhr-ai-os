"""Milestone 2 production bundle endpoints (video + SRT + thumbnail + QA gate)."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from core.contracts import (
    ApprovalDecision,
    ProductionBundleRequest,
    ProductionBundleStatus,
)
from core.orchestrator import (
    InvalidStateTransitionError,
    JobNotFoundError,
    PermissionDeniedError,
)
from video_lab.longform_engine import LongformVideoEngine
from video_lab.worker_packet import GPUWorkerPacket, export_worker_packet

router = APIRouter(prefix="/api/v1/production/bundles", tags=["production-bundles"])


@router.post("", response_model=ProductionBundleStatus, status_code=202)
async def submit_production_bundle(
    payload: ProductionBundleRequest,
    request: Request,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ProductionBundleStatus:
    """Execute Milestone 2 video + audio + SRT + thumbnail + QA bundle pipeline."""
    if idempotency_key_header and idempotency_key_header != payload.idempotency_key:
        raise HTTPException(
            status_code=400,
            detail="Idempotency-Key header does not match payload idempotency_key.",
        )

    service = request.app.state.bundle_service
    try:
        return await service.submit_and_produce(payload)
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/{bundle_job_id}", response_model=ProductionBundleStatus)
async def get_production_bundle(
    bundle_job_id: str,
    request: Request,
) -> ProductionBundleStatus:
    """Retrieve Milestone 2 production bundle status and QA report."""
    service = request.app.state.bundle_service
    try:
        return service.get_bundle(bundle_job_id)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{bundle_job_id}/approve", response_model=ProductionBundleStatus)
async def approve_production_bundle(
    bundle_job_id: str,
    decision: ApprovalDecision,
    request: Request,
) -> ProductionBundleStatus:
    """Approve or reject a QA-verified production bundle awaiting human sign-off."""
    service = request.app.state.bundle_service
    try:
        return service.approve_bundle(bundle_job_id, decision)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class WorkerPacketExportResponse(BaseModel):
    """Exported GPU worker packet payload and output path."""

    model_config = ConfigDict(extra="forbid")

    output_path: str
    packet: GPUWorkerPacket


@router.post("/{bundle_job_id}/worker-packet", response_model=WorkerPacketExportResponse)
async def export_bundle_worker_packet(
    bundle_job_id: str,
    request: Request,
) -> WorkerPacketExportResponse:
    """Build and export a GPUWorkerPacket JSON for external Colab/Kaggle GPU execution."""
    service = request.app.state.bundle_service
    repo = request.app.state.repository
    registry = request.app.state.model_registry
    try:
        bundle = service.get_bundle(bundle_job_id)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not bundle.project_id:
        raise HTTPException(status_code=409, detail="Bundle does not have an associated project_id yet.")

    scene_db = repo.get_scene_database(bundle.project_id)
    if scene_db is None:
        raise HTTPException(status_code=404, detail=f"SceneDatabase '{bundle.project_id}' not found.")

    req = repo.get_bundle_job_request(bundle_job_id) if hasattr(repo, "get_bundle_job_request") else None
    commercial_required = req.commercial_required if req is not None else True

    continuity = service.reference_manager.build_continuity_manifest(scene_db)
    plan = service.video_engine.plan_shots(
        scene_db=scene_db,
        continuity=continuity,
        commercial_required=commercial_required,
        available_vram_gb=0.0,
    )
    target_model = registry.get("wan-2.2")
    model_id = target_model.model_id if target_model else "wan-2.2"
    license_tag = target_model.license if target_model else "Apache-2.0"

    packet = LongformVideoEngine.build_worker_packet(
        plan,
        job_id=bundle.bundle_job_id,
        target_model_id=model_id,
        license_tag=license_tag,
        commercial_required=commercial_required,
    )
    out_path = export_worker_packet(packet, repo.storage_dir / "worker_packets")
    return WorkerPacketExportResponse(output_path=str(out_path), packet=packet)
