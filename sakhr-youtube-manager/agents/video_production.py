"""VideoProductionAgent: requests multi-scene bundles and stages them in YouTubeSandboxAdapter."""

from __future__ import annotations

from dataclasses import dataclass

from core.contracts import (
    ApprovalRequest,
    ContentStrategyBrief,
    JobState,
    ProductionBundleStatus,
)
from memory.repository import ManagerRepository
from production_client.client import AsyncProductionClient
from youtube_api.sandbox_adapter import YouTubeDraftPackage, YouTubeSandboxAdapter


@dataclass(frozen=True)
class VideoProductionResult:
    """Combined studio bundle status and sandbox-staged YouTube package."""

    bundle_status: ProductionBundleStatus
    staged_sandbox: dict[str, object]


class VideoProductionAgent:
    """Coordinates studio bundle generation, progress tracking, and sandbox approval staging."""

    name = "VideoProductionAgent"

    def __init__(
        self,
        client: AsyncProductionClient,
        sandbox_adapter: YouTubeSandboxAdapter,
        repository: ManagerRepository | None = None,
    ) -> None:
        self.client = client
        self.sandbox_adapter = sandbox_adapter
        self.repository = repository

    async def produce_and_stage(
        self,
        strategy: ContentStrategyBrief,
        approval: ApprovalRequest | None,
        *,
        idempotency_key: str | None = None,
        require_studio_approval: bool = True,
        commercial_required: bool = True,
    ) -> VideoProductionResult:
        """Request video + SRT + thumbnail bundle from studio and stage in AWAITING_APPROVAL."""
        bundle_status = await self.client.submit_strategy_bundle(
            strategy=strategy,
            approval=approval,
            idempotency_key=idempotency_key,
            require_studio_approval=require_studio_approval,
            commercial_required=commercial_required,
        )
        # Refresh status via GET to verify shot/assembly progress tracking
        tracked = await self.client.get_bundle_status(bundle_status.bundle_job_id)

        draft = YouTubeDraftPackage(
            title=strategy.working_title[:100],
            description=(
                f"{strategy.audience_hook}\n\n"
                f"Produced by SAKHR Sci-Fi Studio (project={tracked.project_id})."
            ),
            tags=strategy.tags,
            privacy_status="private",
            dry_run_only=True,
            bundle_job_id=tracked.bundle_job_id,
            video_path=tracked.video_asset.file_path if tracked.video_asset else None,
            subtitle_path=tracked.subtitle_asset.file_path if tracked.subtitle_asset else None,
            thumbnail_path=tracked.thumbnail_asset.file_path if tracked.thumbnail_asset else None,
            approval_state=JobState.AWAITING_APPROVAL,
        )
        staged = self.sandbox_adapter.stage_for_approval(draft)

        if self.repository is not None:
            self.repository.save_dispatch_record(
                dispatch_id=draft.draft_id,
                strategy_id=strategy.strategy_id,
                studio_bundle_job_id=tracked.bundle_job_id,
                idempotency_key=tracked.idempotency_key,
                state=tracked.state.value,
                payload=staged,
            )

        return VideoProductionResult(bundle_status=tracked, staged_sandbox=staged)
