"""Milestone 2 end-to-end production bundle runner (Story -> Continuity -> Video -> Audio -> Post -> QA)."""

from __future__ import annotations

import time
from pathlib import Path

from audio_lab.pipeline import AudioPipeline
from core.contracts import (
    AgentRunRecord,
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    JobState,
    ProductionBundleRequest,
    ProductionBundleStatus,
    ShotProgressSummary,
    utc_now,
)
from core.models_registry import ModelRegistry
from core.orchestrator import (
    InvalidStateTransitionError,
    JobNotFoundError,
    PermissionPolicy,
)
from creative_studio.continuity import VisualReferenceManager
from creative_studio.pipeline import CreativePipeline
from memory.repository import StudioRepository
from post_production.assembler import VideoEditingAgent
from post_production.qa import QualityAssuranceAgent
from video_lab.longform_engine import LongformVideoEngine
from video_lab.router import ModelRouter


class ProductionBundleService:
    """Executes the Milestone 2 hybrid multi-scene video + audio + SRT + QA pipeline."""

    def __init__(
        self,
        *,
        repository: StudioRepository,
        creative_pipeline: CreativePipeline,
        model_registry: ModelRegistry,
        permission_policy: PermissionPolicy | None = None,
    ) -> None:
        self.repository = repository
        self.creative_pipeline = creative_pipeline
        self.model_registry = model_registry
        self.router = ModelRouter(registry=model_registry, repository=repository)
        self.permission_policy = permission_policy or PermissionPolicy()
        self.reference_manager = VisualReferenceManager(repository.storage_dir / "anchors")
        self.video_engine = LongformVideoEngine(router=self.router, repository=repository)
        self.audio_pipeline = AudioPipeline(router=self.router, repository=repository)
        self.editing_agent = VideoEditingAgent(router=self.router, repository=repository)
        self.qa_agent = QualityAssuranceAgent()

    def _log_run(
        self,
        *,
        job_id: str,
        project_id: str | None,
        agent_name: str,
        stage: str,
        status: str,
        started_at: float,
        summary: str = "",
        model_id: str | None = None,
    ) -> None:
        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        self.repository.record_agent_run(
            AgentRunRecord(
                job_id=job_id,
                project_id=project_id,
                agent_name=agent_name,
                stage=stage,
                status=status,
                model_id=model_id,
                duration_ms=elapsed_ms,
                summary=summary[:600],
            )
        )

    async def submit_and_produce(self, request: ProductionBundleRequest) -> ProductionBundleStatus:
        """Idempotently generate a multi-scene video + SRT + thumbnail bundle up to QA gate."""
        self.permission_policy.check_submit(request.requested_by)

        existing = self.repository.get_bundle_job_by_idempotency_key(request.idempotency_key)
        if existing is not None:
            return existing

        requires_approval = request.require_human_approval and not bool(request.pre_approved_by)
        if request.pre_approved_by:
            self.permission_policy.check_approve(request.pre_approved_by)

        status = ProductionBundleStatus(
            idempotency_key=request.idempotency_key,
            state=JobState.RUNNING,
            current_stage="creative_blueprint",
        )
        self.repository.save_bundle_job(status, request=request)

        try:
            # 1. Creative blueprint + SceneDatabase
            t0 = time.monotonic()
            blueprint = await self.creative_pipeline.generate_scene_database(
                prompt=request.prompt,
                project_title=request.project_title,
                target_format=request.target_format,
                target_duration_seconds=request.target_duration_seconds,
            )
            scene_db = blueprint.scene_database
            project_id = scene_db.manifest.project_id
            status.project_id = project_id
            status.scene_database_path = str(blueprint.output_path)
            self._log_run(
                job_id=status.bundle_job_id,
                project_id=project_id,
                agent_name="CreativePipeline",
                stage="creative_blueprint",
                status="completed",
                started_at=t0,
                summary=f"Generated {len(scene_db.scenes)} scenes",
            )

            # 2. Continuity Bibles & Shot Frame Anchors
            t1 = time.monotonic()
            continuity = self.reference_manager.build_continuity_manifest(scene_db)
            issues = self.reference_manager.validate_continuity(continuity)
            if issues:
                raise RuntimeError(f"Continuity validation failed: {issues}")
            self._log_run(
                job_id=status.bundle_job_id,
                project_id=project_id,
                agent_name="VisualReferenceManager",
                stage="continuity",
                status="completed",
                started_at=t1,
                summary=f"Linked {len(continuity.shot_anchors)} shot anchors",
            )

            # 3. Hybrid Long-form Shot Plan + CPU Render
            status.current_stage = "video_generation"
            self.repository.save_bundle_job(status)
            t2 = time.monotonic()
            plan = self.video_engine.plan_shots(
                scene_db=scene_db,
                continuity=continuity,
                commercial_required=request.commercial_required,
                available_vram_gb=request.available_vram_gb,
            )
            work_dir = Path(self.repository.assets_dir) / project_id
            executed_plan = self.video_engine.execute_plan(plan, work_dir=work_dir / "video")

            strategy_counts: dict[str, int] = {}
            completed_count = 0
            failed_count = 0
            for shot in executed_plan.shots:
                strategy_counts[shot.strategy.value] = strategy_counts.get(shot.strategy.value, 0) + 1
                if shot.status == "completed":
                    completed_count += 1
                else:
                    failed_count += 1
            status.shot_progress = ShotProgressSummary(
                total_shots=len(executed_plan.shots),
                completed_shots=completed_count,
                failed_shots=failed_count,
                strategy_breakdown=strategy_counts,
            )
            self._log_run(
                job_id=status.bundle_job_id,
                project_id=project_id,
                agent_name="LongformVideoEngine",
                stage="video_generation",
                status="completed",
                started_at=t2,
                summary=f"Rendered {completed_count}/{len(executed_plan.shots)} shots",
            )

            # 4. Audio Director + Voice + Music Stems
            status.current_stage = "audio_synthesis"
            self.repository.save_bundle_job(status)
            t3 = time.monotonic()
            audio_bundle = self.audio_pipeline.generate_audio_bundle(
                scene_db=scene_db,
                audio_dir=work_dir / "audio",
                commercial_required=request.commercial_required,
            )
            self._log_run(
                job_id=status.bundle_job_id,
                project_id=project_id,
                agent_name="AudioPipeline",
                stage="audio_synthesis",
                status="completed",
                started_at=t3,
                model_id=audio_bundle.voice_model_id,
                summary=f"Generated {len(audio_bundle.subtitle_cues)} audio slots",
            )

            # 5. Post-Production Assembly
            status.current_stage = "post_production"
            self.repository.save_bundle_job(status)
            t4 = time.monotonic()
            assembly = self.editing_agent.assemble(
                plan=executed_plan,
                audio_bundle=audio_bundle,
                output_dir=work_dir / "final",
                commercial_required=request.commercial_required,
            )
            status.video_asset = assembly.video_asset
            status.subtitle_asset = assembly.subtitle_asset
            status.thumbnail_asset = assembly.thumbnail_asset
            self._log_run(
                job_id=status.bundle_job_id,
                project_id=project_id,
                agent_name="VideoEditingAgent",
                stage="post_production",
                status="completed",
                started_at=t4,
                summary="Assembled MP4, SRT, and thumbnail",
            )

            # 6. Automated Quality Assurance + Human Approval Gate
            status.current_stage = "quality_assurance"
            t5 = time.monotonic()
            qa_report = self.qa_agent.inspect(
                assembly,
                commercial_required=request.commercial_required,
                require_human_approval=requires_approval,
            )
            status.qa_passed = qa_report.passed
            status.qa_report = qa_report.model_dump(mode="json")
            self._log_run(
                job_id=status.bundle_job_id,
                project_id=project_id,
                agent_name="QualityAssuranceAgent",
                stage="quality_assurance",
                status="completed" if qa_report.passed else "failed",
                started_at=t5,
                summary=f"QA passed={qa_report.passed}",
            )

            if not qa_report.passed:
                status.state = JobState.FAILED
                status.current_stage = "qa_failed"
                status.error_message = "One or more QA checks failed."
            elif requires_approval:
                status.state = JobState.AWAITING_APPROVAL
                status.current_stage = "awaiting_approval"
                status.pending_approval = ApprovalRequest(
                    job_id=status.bundle_job_id,
                    stage="post_production_release",
                    requested_action=f"Release assembled video bundle for '{request.project_title}'",
                    reason="Automated QA passed; human sign-off required before final export release.",
                    requested_by=request.requested_by,
                )
            else:
                status.state = JobState.COMPLETED
                status.current_stage = "completed"

            status.updated_at = utc_now()
            self.repository.save_bundle_job(status)
            return status

        except Exception as exc:
            status.state = JobState.FAILED
            status.current_stage = "failed"
            status.error_message = str(exc)
            status.updated_at = utc_now()
            self.repository.save_bundle_job(status)
            return status

    def get_bundle(self, bundle_job_id: str) -> ProductionBundleStatus:
        status = self.repository.get_bundle_job(bundle_job_id)
        if status is None:
            raise JobNotFoundError(f"Bundle job '{bundle_job_id}' not found.")
        return status

    def approve_bundle(
        self,
        bundle_job_id: str,
        decision: ApprovalDecision,
    ) -> ProductionBundleStatus:
        self.permission_policy.check_approve(decision.reviewer)
        status = self.get_bundle(bundle_job_id)
        if status.state != JobState.AWAITING_APPROVAL or status.pending_approval is None:
            raise InvalidStateTransitionError(
                f"Bundle job '{bundle_job_id}' is not awaiting approval (state={status.state.value})."
            )

        approval = status.pending_approval
        approval.reviewer = decision.reviewer
        approval.decision_notes = decision.decision_notes
        approval.decided_at = utc_now()
        if decision.approved:
            approval.status = ApprovalStatus.APPROVED
            status.state = JobState.COMPLETED
            status.current_stage = "completed"
        else:
            approval.status = ApprovalStatus.REJECTED
            status.state = JobState.FAILED
            status.current_stage = "approval_rejected"
            status.error_message = f"Rejected by {decision.reviewer}: {decision.decision_notes}"

        status.updated_at = utc_now()
        self.repository.save_bundle_job(status)
        return status
