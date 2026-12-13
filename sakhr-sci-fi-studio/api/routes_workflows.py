"""Visual DAG WorkflowDefinition & Resumable WorkflowRun CRUD + SSE event streaming routes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from core.contracts import utc_now
from core.os_contracts import (
    WorkflowCreateRequest,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
    WorkflowNodePosition,
    WorkflowRunRecord,
    WorkflowRunTriggerRequest,
    WorkflowStepApprovalRequest,
    WorkflowStepLog,
    WorkflowUpdateRequest,
)
from core.workflow_engine import (
    WorkflowEngine,
    WorkflowNotFoundError,
    WorkflowStateError,
    build_default_blueprint_workflow,
)

router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])


def _build_engine(request: Request) -> WorkflowEngine:
    return WorkflowEngine(
        repository=request.app.state.repository,
        settings=request.app.state.settings,
        creative_pipeline=request.app.state.creative_pipeline,
        provider_registry=getattr(request.app.state, "provider_registry", None),
    )


def _starter_templates() -> list[dict[str, Any]]:
    blueprint = build_default_blueprint_workflow()
    return [
        {
            "template_id": "tpl_scifi_pipeline",
            "name": "Sci-Fi Short Film Blueprint & QA",
            "description": "Research -> Story Architect -> Storyboard -> GPU Packet / Local QA",
            "nodes": [
                WorkflowNode(
                    id="n_trigger",
                    type="trigger",
                    label="Mission Prompt Trigger",
                    position=WorkflowNodePosition(x=80, y=140),
                    config={"prompt": "Orbital relay station decodes an impossible pulsar signal."},
                ).model_dump(mode="json"),
                WorkflowNode(
                    id="n_blueprint",
                    type="creative_blueprint",
                    label="Story & SceneDB Generator",
                    position=WorkflowNodePosition(x=340, y=140),
                    config={"project_title": "Pulsar Echo", "target_format": "short_film", "duration": 60},
                ).model_dump(mode="json"),
                WorkflowNode(
                    id="n_gpu_render",
                    type="gpu_video_render",
                    label="Wan 2.2 Video Render",
                    position=WorkflowNodePosition(x=620, y=140),
                    config={"model_id": "wan-2.2", "commercial_required": True},
                ).model_dump(mode="json"),
            ],
            "edges": [
                WorkflowEdge(id="e1", source="n_trigger", target="n_blueprint").model_dump(mode="json"),
                WorkflowEdge(id="e2", source="n_blueprint", target="n_gpu_render").model_dump(mode="json"),
            ],
        },
        {
            "template_id": "tpl_sakhr_blueprint_9stage",
            "name": blueprint.name,
            "description": blueprint.description,
            "nodes": [n.model_dump(mode="json") for n in blueprint.nodes],
            "edges": [e.model_dump(mode="json") for e in blueprint.edges],
        },
    ]


@router.get("/templates")
async def list_workflow_templates() -> list[dict[str, Any]]:
    """Return built-in starter DAG templates for the visual Workflow IDE."""
    return _starter_templates()


@router.get("", response_model=list[WorkflowDefinition])
async def list_workflows(request: Request) -> list[WorkflowDefinition]:
    engine = _build_engine(request)
    engine.ensure_default_blueprint()
    return request.app.state.repository.list_workflows()


@router.post("", response_model=WorkflowDefinition, status_code=201)
async def create_workflow(
    payload: WorkflowCreateRequest,
    request: Request,
) -> WorkflowDefinition:
    now = utc_now()
    wf = WorkflowDefinition(
        name=payload.name,
        description=payload.description,
        nodes=payload.nodes,
        edges=payload.edges,
        created_at=now,
        updated_at=now,
    )
    return request.app.state.repository.save_workflow(wf)


@router.get("/runs/{run_id}", response_model=WorkflowRunRecord)
async def get_workflow_run(run_id: str, request: Request) -> WorkflowRunRecord:
    run = request.app.state.repository.get_workflow_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"WorkflowRun '{run_id}' not found.")
    return run


@router.get("/runs/{run_id}/logs", response_model=list[WorkflowStepLog])
async def list_workflow_run_logs(run_id: str, request: Request) -> list[WorkflowStepLog]:
    repo = request.app.state.repository
    if repo.get_workflow_run(run_id) is None:
        raise HTTPException(status_code=404, detail=f"WorkflowRun '{run_id}' not found.")
    return repo.list_workflow_step_logs(run_id)


@router.post("/runs/{run_id}/approve-step/{node_id}", response_model=WorkflowRunRecord)
async def approve_workflow_step(
    run_id: str,
    node_id: str,
    payload: WorkflowStepApprovalRequest,
    request: Request,
) -> WorkflowRunRecord:
    engine = _build_engine(request)
    transport = getattr(request.app.state, "research_http_transport", None)
    try:
        return await engine.approve_step(
            run_id,
            node_id,
            approved=payload.approved,
            reviewer=payload.reviewer,
            notes=payload.notes,
            transport=transport,
        )
    except WorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkflowStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/runs/{run_id}/retry-step/{node_id}", response_model=WorkflowRunRecord)
async def retry_workflow_step(
    run_id: str,
    node_id: str,
    request: Request,
) -> WorkflowRunRecord:
    engine = _build_engine(request)
    transport = getattr(request.app.state, "research_http_transport", None)
    try:
        return await engine.retry_step(run_id, node_id, transport=transport)
    except WorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkflowStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/runs/{run_id}/resume", response_model=WorkflowRunRecord)
async def resume_workflow_run(run_id: str, request: Request) -> WorkflowRunRecord:
    engine = _build_engine(request)
    transport = getattr(request.app.state, "research_http_transport", None)
    try:
        return await engine.resume_run(run_id, transport=transport)
    except WorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkflowStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/runs/{run_id}/events")
async def stream_workflow_run_events(run_id: str, request: Request) -> StreamingResponse:
    """Stream WorkflowRun events over Server-Sent Events (SSE)."""
    repo = request.app.state.repository
    run = repo.get_workflow_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"WorkflowRun '{run_id}' not found.")

    async def event_generator() -> AsyncIterator[str]:
        for ev in run.events:
            payload = ev.model_dump(mode="json")
            yield f"event: step\ndata: {json.dumps(payload)}\n\n"
            await asyncio.sleep(0.01)
        done_payload = {
            "run_id": run.run_id,
            "workflow_id": run.workflow_id,
            "status": run.status,
            "pending_node_id": run.pending_node_id,
            "event_count": len(run.events),
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        }
        yield f"event: done\ndata: {json.dumps(done_payload)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{workflow_id}", response_model=WorkflowDefinition)
async def get_workflow(workflow_id: str, request: Request) -> WorkflowDefinition:
    wf = request.app.state.repository.get_workflow(workflow_id)
    if wf is None:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
    return wf


@router.put("/{workflow_id}", response_model=WorkflowDefinition)
async def update_workflow(
    workflow_id: str,
    payload: WorkflowUpdateRequest,
    request: Request,
) -> WorkflowDefinition:
    repo = request.app.state.repository
    wf = repo.get_workflow(workflow_id)
    if wf is None:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
    updated = wf.model_copy(
        update={
            "name": payload.name if payload.name is not None else wf.name,
            "description": payload.description if payload.description is not None else wf.description,
            "nodes": payload.nodes if payload.nodes is not None else wf.nodes,
            "edges": payload.edges if payload.edges is not None else wf.edges,
            "updated_at": utc_now(),
        }
    )
    return repo.save_workflow(updated)


@router.delete("/{workflow_id}")
async def delete_workflow(workflow_id: str, request: Request) -> dict[str, object]:
    deleted = request.app.state.repository.delete_workflow(workflow_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
    return {"deleted": True, "workflow_id": workflow_id}


@router.get("/{workflow_id}/runs", response_model=list[WorkflowRunRecord])
async def list_workflow_runs(workflow_id: str, request: Request) -> list[WorkflowRunRecord]:
    repo = request.app.state.repository
    if repo.get_workflow(workflow_id) is None:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
    return repo.list_workflow_runs(workflow_id=workflow_id)


@router.post("/{workflow_id}/runs", response_model=WorkflowRunRecord, status_code=201)
async def execute_workflow(
    workflow_id: str,
    payload: WorkflowRunTriggerRequest,
    request: Request,
) -> WorkflowRunRecord:
    """Execute a WorkflowDefinition DAG with durable step logs & approval pauses."""
    repo = request.app.state.repository
    wf = repo.get_workflow(workflow_id)
    if wf is None:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")

    engine = _build_engine(request)
    transport = getattr(request.app.state, "research_http_transport", None)
    return await engine.start_run(
        wf,
        trigger_source=payload.trigger_source,
        inputs=payload.inputs,
        transport=transport,
    )
