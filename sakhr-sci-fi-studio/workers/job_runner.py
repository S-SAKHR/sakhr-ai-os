"""Job runner connecting ProductionOrchestrator to CreativePipeline."""

from __future__ import annotations

from core.contracts import ProductionJobRequest, ProductionJobStatus
from core.orchestrator import ExecutionResult, JobHandler
from creative_studio.pipeline import CreativePipeline


def build_creative_job_handler(pipeline: CreativePipeline) -> JobHandler:
    """Create an async orchestrator handler that executes CreativePipeline."""

    async def _handle(
        request: ProductionJobRequest,
        _status: ProductionJobStatus,
    ) -> ExecutionResult:
        result = await pipeline.generate_scene_database(
            prompt=request.prompt,
            project_title=request.project_title,
            target_format=request.target_format,
            target_duration_seconds=request.target_duration_seconds,
        )
        return ExecutionResult(
            project_id=result.scene_database.manifest.project_id,
            scene_database_path=str(result.output_path),
        )

    return _handle
