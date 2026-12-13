"""Operator Review Console routes and static entrypoints for sakhr-sci-fi-studio."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from agents.eng_agent import CodePatchProposal, PatchApprovalError
from core.contracts import ApprovalDecision, ApprovalRequest, JobState
from core.sandbox_guard import SandboxViolationError
from creative_studio.continuity import VisualReferenceManager

router = APIRouter(tags=["console"])

CONSOLE_DIR = Path(__file__).resolve().parents[1] / "frontend" / "console"

_ALLOWED_MEDIA_TYPES: dict[str, str] = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".m4v": "video/mp4",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".srt": "text/plain; charset=utf-8",
    ".vtt": "text/vtt; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


@router.get("/console", include_in_schema=False)
async def studio_console_page() -> FileResponse:
    """Serve the zero-build mobile-first Studio Operator Console."""
    return FileResponse(CONSOLE_DIR / "index.html", media_type="text/html")


@router.get("/api/v1/console/summary")
async def get_studio_console_summary(request: Request) -> dict[str, Any]:
    """Return aggregated studio state for Projects, Continuity, Models, Bundles, and QA Approvals."""
    repo = request.app.state.repository
    registry = request.app.state.model_registry
    ref_mgr = VisualReferenceManager(repo.storage_dir / "anchors")

    projects_out: list[dict[str, Any]] = []
    for db in repo.list_scene_databases():
        continuity = ref_mgr.build_continuity_manifest(db)
        projects_out.append(
            {
                "project_id": db.manifest.project_id,
                "title": db.manifest.title,
                "logline": db.manifest.logline,
                "target_format": db.manifest.target_format.value,
                "target_duration_seconds": db.manifest.target_duration_seconds,
                "characters": [c.model_dump(mode="json") for c in db.characters],
                "environments": [e.model_dump(mode="json") for e in db.environments],
                "scenes": [s.model_dump(mode="json") for s in db.scenes],
                "research": db.research.model_dump(mode="json"),
                "continuity_anchors": [a.model_dump(mode="json") for a in continuity.shot_anchors],
                "continuity_refs": {
                    "character_bibles": [
                        b.model_dump(mode="json")
                        for b in continuity.character_bible.entries.values()
                    ],
                    "environment_bibles": [
                        b.model_dump(mode="json")
                        for b in continuity.environment_bible.entries.values()
                    ],
                    "shot_anchors": [a.model_dump(mode="json") for a in continuity.shot_anchors],
                },
                "assets": [
                    a.model_dump(mode="json")
                    for a in repo.list_assets(db.manifest.project_id)
                ],
            }
        )

    jobs = repo.list_jobs()
    bundles = repo.list_bundle_jobs()

    approval_queue: list[dict[str, Any]] = []
    for job in jobs:
        if job.state == JobState.AWAITING_APPROVAL and job.pending_approval is not None:
            approval_queue.append(
                {
                    "kind": "job",
                    "target_id": job.job_id,
                    "approve_url": f"/api/v1/jobs/{job.job_id}/approve",
                    "approval": job.pending_approval.model_dump(mode="json"),
                    "stage": job.current_stage,
                }
            )
    for bundle in bundles:
        if bundle.state == JobState.AWAITING_APPROVAL and bundle.pending_approval is not None:
            approval_queue.append(
                {
                    "kind": "bundle",
                    "target_id": bundle.bundle_job_id,
                    "approve_url": f"/api/v1/production/bundles/{bundle.bundle_job_id}/approve",
                    "approval": bundle.pending_approval.model_dump(mode="json"),
                    "stage": bundle.current_stage,
                    "qa_passed": bundle.qa_passed,
                }
            )

    quota_usage = [q.model_dump(mode="json") for q in repo.list_model_quota_usage()]
    models = [m.model_dump(mode="json") for m in registry.list_models()]
    patch_proposals: list[dict[str, Any]] = []
    if hasattr(repo, "list_patch_proposals"):
        for row in repo.list_patch_proposals():
            try:
                patch_proposals.append(CodePatchProposal.model_validate_json(row["proposal_json"]).model_dump(mode="json"))
            except Exception:
                continue

    return {
        "service": "sakhr-sci-fi-studio",
        "projects": projects_out,
        "models": models,
        "model_quota_usage": quota_usage,
        "jobs": [j.model_dump(mode="json") for j in jobs],
        "bundles": [b.model_dump(mode="json") for b in bundles],
        "approval_queue": approval_queue,
        "patch_proposals": patch_proposals,
    }


@router.get("/api/v1/assets/{asset_id}/content")
async def stream_asset_content(asset_id: str, request: Request) -> FileResponse:
    """Stream a produced studio asset with strict canonical path containment inside assets_dir."""
    if not asset_id or "/" in asset_id or "\\" in asset_id or asset_id in {".", ".."}:
        raise HTTPException(status_code=400, detail="Invalid asset_id.")

    repo = request.app.state.repository
    asset = repo.get_asset(asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail=f"Asset '{asset_id}' not found.")

    output_root = Path(repo.assets_dir).resolve()
    raw_path = Path(asset.file_path)
    resolved = (
        raw_path.resolve()
        if raw_path.is_absolute()
        else (output_root / raw_path).resolve()
    )
    try:
        resolved.relative_to(output_root)
    except ValueError as exc:
        raise HTTPException(
            status_code=403,
            detail="Asset path outside studio output directory rejected.",
        ) from exc

    media_type = _ALLOWED_MEDIA_TYPES.get(resolved.suffix.lower())
    if media_type is None:
        raise HTTPException(
            status_code=403,
            detail=f"Asset file type '{resolved.suffix}' is not allow-listed for streaming.",
        )

    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail=f"Asset file missing on disk for '{asset_id}'.")

    return FileResponse(path=resolved, media_type=media_type, filename=resolved.name)


@router.get("/api/v1/console/eng/files")
async def list_eng_files(
    request: Request,
    rel_dir: str = Query(default="."),
) -> dict[str, Any]:
    """List allow-listed repository files via SandboxGuard."""
    eng_agent = request.app.state.eng_agent
    try:
        files = eng_agent.inspect_repo(rel_dir)
    except SandboxViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"rel_dir": rel_dir, "files": files}


@router.get("/api/v1/console/eng/file")
async def read_eng_file(
    request: Request,
    path: str = Query(..., min_length=1),
) -> dict[str, Any]:
    """Read an allow-listed repository source file via SandboxGuard."""
    eng_agent = request.app.state.eng_agent
    try:
        content = eng_agent.read_source(path)
    except SandboxViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"path": path, "content": content}


@router.get("/api/v1/console/eng/proposals")
async def list_eng_proposals(request: Request) -> list[dict[str, Any]]:
    """List persisted code patch proposals."""
    repo = request.app.state.repository
    if not hasattr(repo, "list_patch_proposals"):
        return []
    out: list[dict[str, Any]] = []
    for row in repo.list_patch_proposals():
        try:
            out.append(CodePatchProposal.model_validate_json(row["proposal_json"]).model_dump(mode="json"))
        except Exception:
            continue
    return out


@router.post("/api/v1/console/eng/proposals/{proposal_id}/decide", response_model=ApprovalRequest)
async def decide_eng_proposal(
    proposal_id: str,
    decision: ApprovalDecision,
    request: Request,
) -> ApprovalRequest:
    """Record human approval or rejection for a code patch proposal (never auto-applies)."""
    eng_agent = request.app.state.eng_agent
    try:
        return eng_agent.record_patch_approval(proposal_id, decision)
    except PatchApprovalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
