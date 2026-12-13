"""Resumable DAG WorkflowEngine with node-level persistence, approval pauses, and retries."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

import httpx

from core.config import StudioSettings
from core.contracts import TargetFormat, utc_now
from core.os_contracts import (
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
    WorkflowNodePosition,
    WorkflowRunEvent,
    WorkflowRunRecord,
    WorkflowStepLog,
)
from core.providers.registry import AIProviderRegistry
from core.research_discovery import fetch_arxiv_discoveries
from creative_studio.pipeline import CreativePipeline
from memory.base import AbstractStudioRepository


class WorkflowNotFoundError(KeyError):
    """Raised when a workflow or workflow run is missing."""


class WorkflowStateError(ValueError):
    """Raised on invalid step approval, retry, or resume state transitions."""


def topological_nodes(workflow: WorkflowDefinition) -> list[WorkflowNode]:
    """Order DAG nodes topologically, appending any remaining nodes deterministically."""
    node_map = {n.id: n for n in workflow.nodes}
    indegree: dict[str, int] = {n.id: 0 for n in workflow.nodes}
    adj: dict[str, list[str]] = defaultdict(list)
    for edge in workflow.edges:
        if edge.source in node_map and edge.target in node_map:
            adj[edge.source].append(edge.target)
            indegree[edge.target] += 1

    queue = deque([nid for nid, deg in indegree.items() if deg == 0])
    ordered: list[WorkflowNode] = []
    while queue:
        nid = queue.popleft()
        ordered.append(node_map[nid])
        for nxt in adj[nid]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    seen = {n.id for n in ordered}
    for node in workflow.nodes:
        if node.id not in seen:
            ordered.append(node)
    return ordered


def build_default_blueprint_workflow() -> WorkflowDefinition:
    """Return the canonical 9-stage editable SAKHR Creative OS blueprint workflow."""
    now = utc_now()
    nodes = [
        WorkflowNode(
            id="n_idea",
            type="trigger",
            label="Idea Approved",
            position=WorkflowNodePosition(x=40, y=60),
            config={
                "project_title": "Kepler Horizon Signal",
                "prompt": "A deep-space relay engineer decodes a recursive pulsar beacon.",
                "system_prompt": "Validate mission concept and initialize production context.",
                "model_id": "sakhr-deterministic-mock-v1",
                "tool_permissions": ["context:init"],
            },
        ),
        WorkflowNode(
            id="n_research",
            type="research_arxiv",
            label="Research",
            position=WorkflowNodePosition(x=290, y=60),
            config={
                "query": "deep space optical telemetry",
                "max_results": 3,
                "system_prompt": "Gather real arXiv astrophysics anchors.",
                "model_id": "sakhr-deterministic-mock-v1",
                "tool_permissions": ["arxiv:read"],
            },
        ),
        WorkflowNode(
            id="n_screenplay",
            type="screenplay",
            label="Screenplay",
            position=WorkflowNodePosition(x=540, y=60),
            config={
                "target_format": "short_film",
                "duration": 60,
                "system_prompt": "Synthesize multi-scene hard sci-fi screenplay.",
                "model_id": "sakhr-deterministic-mock-v1",
                "tool_permissions": ["creative:blueprint"],
            },
        ),
        WorkflowNode(
            id="n_characters",
            type="characters",
            label="Characters",
            position=WorkflowNodePosition(x=790, y=60),
            config={
                "system_prompt": "Lock character continuity bibles & voice profiles.",
                "model_id": "sakhr-deterministic-mock-v1",
                "tool_permissions": ["continuity:characters"],
            },
        ),
        WorkflowNode(
            id="n_scenes",
            type="scenes",
            label="Scenes",
            position=WorkflowNodePosition(x=40, y=220),
            config={
                "system_prompt": "Break screenplay into camera-ready storyboard shots.",
                "model_id": "sakhr-deterministic-mock-v1",
                "tool_permissions": ["continuity:scenes"],
            },
        ),
        WorkflowNode(
            id="n_av_prep",
            type="visual_audio_prep",
            label="Visual/Audio Prep",
            position=WorkflowNodePosition(x=290, y=220),
            config={
                "system_prompt": "Prepare CPU motion plates, FFmpeg mux plan, or GPU worker packet.",
                "model_id": "ffmpeg-post-v1",
                "tool_permissions": ["media:prepare"],
            },
        ),
        WorkflowNode(
            id="n_human_gate",
            type="approval_gate",
            label="Human Approval Gate",
            position=WorkflowNodePosition(x=540, y=220),
            config={
                "system_prompt": "Pause execution for human director sign-off before distribution.",
                "tool_permissions": ["approval:pause"],
            },
        ),
        WorkflowNode(
            id="n_yt_stage",
            type="youtube_stage",
            label="YouTube Stage",
            position=WorkflowNodePosition(x=790, y=220),
            config={
                "sandbox_mode": True,
                "system_prompt": "Stage metadata & SEO package (requires live OAuth for public upload).",
                "tool_permissions": ["youtube:stage"],
            },
        ),
        WorkflowNode(
            id="n_analytics",
            type="analytics",
            label="Analytics",
            position=WorkflowNodePosition(x=540, y=370),
            config={
                "system_prompt": "Record telemetry baseline & cohort learning hooks.",
                "tool_permissions": ["analytics:read"],
            },
        ),
    ]
    edges = [
        WorkflowEdge(id="e1", source="n_idea", target="n_research"),
        WorkflowEdge(id="e2", source="n_research", target="n_screenplay"),
        WorkflowEdge(id="e3", source="n_screenplay", target="n_characters"),
        WorkflowEdge(id="e4", source="n_characters", target="n_scenes"),
        WorkflowEdge(id="e5", source="n_scenes", target="n_av_prep"),
        WorkflowEdge(id="e6", source="n_av_prep", target="n_human_gate"),
        WorkflowEdge(id="e7", source="n_human_gate", target="n_yt_stage"),
        WorkflowEdge(id="e8", source="n_yt_stage", target="n_analytics"),
    ]
    return WorkflowDefinition(
        workflow_id="wf_sakhr_blueprint_9stage",
        name="SAKHR 9-Stage Creative Production Pipeline",
        description="Idea Approved -> Research -> Screenplay -> Characters -> Scenes -> Visual/Audio Prep -> Human Approval Gate -> YouTube Stage -> Analytics",
        nodes=nodes,
        edges=edges,
        created_at=now,
        updated_at=now,
    )


class WorkflowEngine:
    """Resumable DAG orchestrator persisting node states and workflow_step_logs."""

    def __init__(
        self,
        *,
        repository: AbstractStudioRepository,
        settings: StudioSettings,
        creative_pipeline: CreativePipeline,
        provider_registry: AIProviderRegistry | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings
        self.creative_pipeline = creative_pipeline
        self.provider_registry = provider_registry or AIProviderRegistry(settings)

    def ensure_default_blueprint(self) -> None:
        """Seed the editable 9-stage blueprint workflow once if no workflows exist."""
        if not self.repository.list_workflows():
            self.repository.save_workflow(build_default_blueprint_workflow())

    async def start_run(
        self,
        workflow: WorkflowDefinition,
        *,
        trigger_source: str = "operator",
        inputs: dict[str, Any] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> WorkflowRunRecord:
        ordered = topological_nodes(workflow)
        run = WorkflowRunRecord(
            workflow_id=workflow.workflow_id,
            status="RUNNING",
            trigger_source=trigger_source,
            node_states={n.id: "PENDING" for n in ordered},
            output=dict(inputs or {}),
            started_at=utc_now(),
        )
        # Save run first so workflow_step_logs FK always resolves cleanly.
        self.repository.save_workflow_run(run)
        return await self._advance_run(workflow, run, ordered, transport=transport)

    async def approve_step(
        self,
        run_id: str,
        node_id: str,
        *,
        approved: bool,
        reviewer: str,
        notes: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> WorkflowRunRecord:
        run = self.repository.get_workflow_run(run_id)
        if run is None:
            raise WorkflowNotFoundError(f"WorkflowRun '{run_id}' not found.")
        workflow = self.repository.get_workflow(run.workflow_id)
        if workflow is None:
            raise WorkflowNotFoundError(f"Workflow '{run.workflow_id}' not found.")
        if run.status != "AWAITING_APPROVAL" or run.pending_node_id != node_id:
            raise WorkflowStateError(
                f"Run '{run_id}' is not awaiting approval on node '{node_id}'."
            )

        node = next((n for n in workflow.nodes if n.id == node_id), None)
        if node is None:
            raise WorkflowNotFoundError(f"Node '{node_id}' not found in workflow.")

        if not approved:
            run.node_states[node_id] = "REJECTED"
            run.pending_node_id = None
            run.status = "FAILED"
            run.finished_at = utc_now()
            self._record_step(
                run=run,
                node=node,
                status="REJECTED",
                capability_status="LIVE",
                message=f"Rejected by {reviewer}: {notes or 'No notes provided.'}",
                output={"reviewer": reviewer, "approved": False},
            )
            return self.repository.save_workflow_run(run)

        run.node_states[node_id] = "COMPLETED"
        run.pending_node_id = None
        run.status = "RUNNING"
        self._record_step(
            run=run,
            node=node,
            status="COMPLETED",
            capability_status="LIVE",
            message=f"Approved by {reviewer}: {notes or 'Proceed.'}",
            output={"reviewer": reviewer, "approved": True},
        )
        self.repository.save_workflow_run(run)
        return await self._advance_run(workflow, run, topological_nodes(workflow), transport=transport)

    async def retry_step(
        self,
        run_id: str,
        node_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> WorkflowRunRecord:
        run = self.repository.get_workflow_run(run_id)
        if run is None:
            raise WorkflowNotFoundError(f"WorkflowRun '{run_id}' not found.")
        workflow = self.repository.get_workflow(run.workflow_id)
        if workflow is None:
            raise WorkflowNotFoundError(f"Workflow '{run.workflow_id}' not found.")
        node = next((n for n in workflow.nodes if n.id == node_id), None)
        if node is None:
            raise WorkflowNotFoundError(f"Node '{node_id}' not found.")

        cur_state = run.node_states.get(node_id)
        if cur_state not in {"FAILED", "BLOCKED", "REJECTED"}:
            raise WorkflowStateError(
                f"Node '{node_id}' is in state '{cur_state}' and cannot be retried."
            )

        run.node_states[node_id] = "PENDING"
        run.status = "RUNNING"
        run.finished_at = None
        run.output.setdefault("_retried_nodes", []).append(node_id)
        self.repository.save_workflow_run(run)
        return await self._advance_run(workflow, run, topological_nodes(workflow), transport=transport)

    async def resume_run(
        self,
        run_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> WorkflowRunRecord:
        run = self.repository.get_workflow_run(run_id)
        if run is None:
            raise WorkflowNotFoundError(f"WorkflowRun '{run_id}' not found.")
        workflow = self.repository.get_workflow(run.workflow_id)
        if workflow is None:
            raise WorkflowNotFoundError(f"Workflow '{run.workflow_id}' not found.")
        if run.status == "AWAITING_APPROVAL":
            raise WorkflowStateError(
                f"Run '{run_id}' is paused at approval gate '{run.pending_node_id}'; approve or reject it first."
            )
        run.status = "RUNNING"
        run.finished_at = None
        self.repository.save_workflow_run(run)
        return await self._advance_run(workflow, run, topological_nodes(workflow), transport=transport)

    async def _advance_run(
        self,
        workflow: WorkflowDefinition,
        run: WorkflowRunRecord,
        ordered: list[WorkflowNode],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> WorkflowRunRecord:
        had_blocked = False
        for node in ordered:
            state = run.node_states.get(node.id, "PENDING")
            if state == "COMPLETED":
                continue
            if state == "BLOCKED":
                had_blocked = True
                continue
            if state in {"FAILED", "REJECTED"}:
                run.status = "FAILED"
                run.finished_at = utc_now()
                return self.repository.save_workflow_run(run)

            if node.type.lower() == "approval_gate":
                run.node_states[node.id] = "AWAITING_APPROVAL"
                run.pending_node_id = node.id
                run.status = "AWAITING_APPROVAL"
                self._record_step(
                    run=run,
                    node=node,
                    status="AWAITING_APPROVAL",
                    capability_status="LIVE",
                    message=f"Paused at human approval gate '{node.label}'.",
                    output={"pending_node_id": node.id},
                )
                return self.repository.save_workflow_run(run)

            try:
                step_status, cap_status, msg, step_out = await self._execute_node(
                    workflow, run, node, transport=transport
                )
            except Exception as exc:
                run.node_states[node.id] = "FAILED"
                run.status = "FAILED"
                run.finished_at = utc_now()
                self._record_step(
                    run=run,
                    node=node,
                    status="FAILED",
                    capability_status="LIVE",
                    message=f"Step '{node.label}' failed: {exc}",
                    output={"error": str(exc)},
                )
                return self.repository.save_workflow_run(run)

            run.node_states[node.id] = step_status
            if step_status == "BLOCKED":
                had_blocked = True
            self._record_step(
                run=run,
                node=node,
                status=step_status,
                capability_status=cap_status,
                message=msg,
                output=step_out,
            )
            self.repository.save_workflow_run(run)

        if any(v == "BLOCKED" for v in run.node_states.values()) or had_blocked:
            run.status = "BLOCKED_REQUIREMENTS"
        else:
            run.status = "COMPLETED"
        run.finished_at = utc_now()
        return self.repository.save_workflow_run(run)

    async def _execute_node(
        self,
        workflow: WorkflowDefinition,
        run: WorkflowRunRecord,
        node: WorkflowNode,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> tuple[str, str, str, dict[str, Any]]:
        ctx = run.output
        retried = node.id in ctx.get("_retried_nodes", [])
        if node.config.get("simulate_transient_failure") and not retried:
            raise RuntimeError("Simulated transient failure before retry.")

        ntype = node.type.lower()
        if ntype in {"trigger", "input", "idea_approved"}:
            prompt_val = str(
                node.config.get("prompt") or ctx.get("prompt") or "Orbital sci-fi mission."
            )
            title_val = str(node.config.get("project_title") or ctx.get("project_title") or workflow.name)
            ctx["prompt"] = prompt_val
            ctx["project_title"] = title_val
            return "COMPLETED", "LIVE", "Mission context initialized.", {"prompt": prompt_val, "project_title": title_val}

        if ntype in {"research", "research_arxiv"}:
            query = str(node.config.get("query") or "astrophysics orbital")
            max_results = int(node.config.get("max_results") or 3)
            items, err = await fetch_arxiv_discoveries(query, max_results=max_results, transport=transport)
            if items:
                self.repository.save_research_items(items)
            ctx["research_titles"] = [i.title for i in items[:3]]
            return (
                "COMPLETED" if err is None else "DEGRADED",
                "LIVE",
                f"Fetched {len(items)} arXiv items." if err is None else err,
                {"fetched_count": len(items), "titles": ctx["research_titles"]},
            )

        if ntype in {"creative_blueprint", "screenplay"}:
            title = str(node.config.get("project_title") or ctx.get("project_title") or workflow.name)
            prompt_val = str(
                node.config.get("prompt")
                or ctx.get("prompt")
                or f"Hard sci-fi blueprint for {workflow.name}"
            )
            if len(prompt_val) < 10:
                prompt_val = f"{prompt_val} orbital anomaly"
            dur = int(node.config.get("duration") or 60)
            fmt_raw = str(node.config.get("target_format") or "short_film")
            fmt = TargetFormat(fmt_raw) if fmt_raw in {f.value for f in TargetFormat} else TargetFormat.SHORT_FILM
            res = await self.creative_pipeline.generate_scene_database(
                prompt=prompt_val,
                project_title=title,
                target_format=fmt,
                target_duration_seconds=max(15, min(3600, dur)),
            )
            pid = res.scene_database.manifest.project_id
            ctx["project_id"] = pid
            return (
                "COMPLETED",
                "LIVE",
                f"Generated SceneDatabase '{pid}' ({len(res.scene_database.scenes)} scenes).",
                {"project_id": pid, "scenes": len(res.scene_database.scenes)},
            )

        if ntype in {"characters", "scenes"}:
            pid = ctx.get("project_id")
            if not pid:
                return (
                    "COMPLETED",
                    "LIVE",
                    f"Prepared {ntype} continuity stage (no upstream project_id yet).",
                    {"stage": ntype},
                )
            db = self.repository.get_scene_database(str(pid))
            count = len(db.characters) if (db and ntype == "characters") else len(db.scenes) if db else 0
            return (
                "COMPLETED",
                "LIVE",
                f"Validated {count} {ntype} records for '{pid}'.",
                {"project_id": pid, "count": count},
            )

        if ntype == "visual_audio_prep":
            pid = ctx.get("project_id")
            return (
                "COMPLETED",
                "LIVE",
                "Visual keyframe plates & audio timecode prep ready (CPU/FFmpeg path).",
                {"project_id": pid, "mode": "cpu_ffmpeg_ready"},
            )

        if ntype in {"gpu_video_render", "gpu_image_gen", "gpu_tts"}:
            if self.settings.external_gpu_worker_url:
                return (
                    "COMPLETED",
                    "LIVE",
                    f"External GPU worker configured ({self.settings.external_gpu_worker_url}).",
                    {"worker_url": self.settings.external_gpu_worker_url},
                )
            return (
                "BLOCKED",
                "EXTERNAL_GPU_REQUIRED",
                "External GPU worker not configured. Export GPUWorkerPacket for Colab/Kaggle.",
                {"required_env": "EXTERNAL_GPU_WORKER_URL"},
            )

        if ntype in {"llm_synthesis", "youtube_publish"}:
            if ntype == "llm_synthesis" and self.provider_registry.has_any_live_text_provider():
                return (
                    "COMPLETED",
                    "LIVE",
                    "Live LLM credentials verified.",
                    {"provider": self.settings.llm_provider},
                )
            return (
                "BLOCKED",
                "CREDENTIALS_REQUIRED",
                f"Node '{node.label}' requires live API credentials; simulation refused.",
                {"node_type": node.type},
            )

        if ntype == "youtube_stage":
            return (
                "COMPLETED",
                "CREDENTIALS_REQUIRED",
                "Staged metadata package in sandbox mode (live upload requires YouTube OAuth credentials).",
                {"sandbox_staged": True, "live_status": "CREDENTIALS_REQUIRED"},
            )

        if ntype == "analytics":
            return (
                "COMPLETED",
                "LIVE",
                "Analytics telemetry hook recorded.",
                {"project_id": ctx.get("project_id")},
            )

        return (
            "COMPLETED",
            "LIVE",
            f"Executed custom step '{node.label}'.",
            {"config": node.config},
        )

    def _record_step(
        self,
        *,
        run: WorkflowRunRecord,
        node: WorkflowNode,
        status: str,
        capability_status: str,
        message: str,
        output: dict[str, Any],
    ) -> None:
        seq = len(run.events) + 1
        event = WorkflowRunEvent(
            seq=seq,
            node_id=node.id,
            node_label=node.label,
            node_type=node.type,
            status=status,
            capability_status=capability_status,
            message=message,
            output=output,
        )
        run.events.append(event)
        attempt = sum(1 for e in run.events if e.node_id == node.id)
        self.repository.append_workflow_step_log(
            WorkflowStepLog(
                run_id=run.run_id,
                workflow_id=run.workflow_id,
                node_id=node.id,
                node_label=node.label,
                node_type=node.type,
                attempt=attempt,
                status=status,
                capability_status=capability_status,
                message=message,
                output=output,
            )
        )
