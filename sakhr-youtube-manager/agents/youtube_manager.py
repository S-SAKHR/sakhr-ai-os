"""YouTubeManagerAgent: end-to-end channel cycle coordinator."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from agents.analytics import AnalyticsAgent
from agents.growth_strategist import GrowthStrategistAgent
from agents.publishing import PublishingAgent
from core.contracts import (
    AnalyticsSnapshot,
    ApprovalDecision,
    ApprovalRequest,
    ContentStrategyBrief,
    ProductionBundleStatus,
    PublishingRecord,
    StrategyRecommendation,
    TargetFormat,
)
from intelligence.pipeline import IntelligencePipeline, StrategyPackage
from memory.repository import ManagerRepository
from production_client.client import AsyncProductionClient
from youtube_api.client import UploadResult


@dataclass(frozen=True)
class PreparedCycleOutput:
    """Intermediate cycle state paused at the human publishing approval gate."""

    strategy_package: StrategyPackage
    bundle_status: ProductionBundleStatus
    publishing_record: PublishingRecord
    publish_approval: ApprovalRequest


@dataclass(frozen=True)
class CompletedCycleOutput:
    """Completed cycle output including upload, analytics, and next-cycle recommendation."""

    publishing_record: PublishingRecord
    upload_result: UploadResult
    analytics_snapshot: AnalyticsSnapshot
    recommendation: StrategyRecommendation


class YouTubeManagerAgent:
    """Coordinates Intelligence -> Studio Bundle -> SEO/Schedule -> Gate -> Publish -> Learning."""

    name = "YouTubeManagerAgent"

    def __init__(
        self,
        *,
        repository: ManagerRepository,
        intelligence_pipeline: IntelligencePipeline,
        production_client: AsyncProductionClient,
        publishing_agent: PublishingAgent,
        analytics_agent: AnalyticsAgent,
        growth_strategist: GrowthStrategistAgent,
    ) -> None:
        self.repository = repository
        self.intelligence_pipeline = intelligence_pipeline
        self.production_client = production_client
        self.publishing_agent = publishing_agent
        self.analytics_agent = analytics_agent
        self.growth_strategist = growth_strategist

    async def prepare_channel_release(
        self,
        *,
        channel_id: str,
        seed_domain: str,
        dispatch_reviewer: str,
        target_format: TargetFormat = TargetFormat.SHORT_FILM,
        target_duration_seconds: int = 18,
        desired_privacy: str = "private",
        schedule_publish: bool = False,
        requested_publish_at: datetime | None = None,
    ) -> PreparedCycleOutput:
        """Run trend->strategy, request studio video bundle, and stage publish awaiting approval."""
        pkg = await self.intelligence_pipeline.generate_strategy_package(
            seed_domain=seed_domain,
            target_format=target_format,
            target_duration_seconds=target_duration_seconds,
            channel_id=channel_id,
        )
        dispatch_approval = self.intelligence_pipeline.record_approval_decision(
            pkg.approval_gate.approval_id,
            ApprovalDecision(
                approved=True,
                reviewer=dispatch_reviewer,
                decision_notes="Approved for studio production bundle.",
            ),
        )

        bundle = await self.production_client.submit_strategy_bundle(
            strategy=pkg.strategy,
            approval=dispatch_approval,
            require_studio_approval=False,
            commercial_required=True,
        )
        scene_db: dict[str, Any] | None = None
        if bundle.project_id:
            scene_db = await self.production_client.get_scene_database(bundle.project_id)

        pub_record, pub_approval = self.publishing_agent.prepare_publish(
            channel_id=channel_id,
            bundle=bundle,
            strategy=pkg.strategy,
            scene_database=scene_db,
            desired_privacy=desired_privacy,
            schedule_publish=schedule_publish,
            requested_publish_at=requested_publish_at,
        )
        return PreparedCycleOutput(
            strategy_package=pkg,
            bundle_status=bundle,
            publishing_record=pub_record,
            publish_approval=pub_approval,
        )

    async def finalize_and_learn(
        self,
        *,
        prepared: PreparedCycleOutput,
        publish_decision: ApprovalDecision,
        snapshot_date: str | None = None,
        cycle_label: str = "cycle_next",
    ) -> CompletedCycleOutput:
        """Approve/execute upload, ingest analytics snapshot, and produce next-cycle weights."""
        self.publishing_agent.record_approval(
            prepared.publish_approval.approval_id,
            publish_decision,
        )
        if not prepared.bundle_status.video_asset:
            raise RuntimeError("Studio bundle missing video_asset for upload.")

        record, upload = await self.publishing_agent.execute_publish(
            record_id=prepared.publishing_record.id,
            video_path=prepared.bundle_status.video_asset.file_path,
        )
        if not upload.youtube_video_id:
            raise RuntimeError("Upload did not return a youtube_video_id.")

        snap = await self.analytics_agent.ingest_video_snapshot(
            channel_id=record.channel_id,
            youtube_video_id=upload.youtube_video_id,
            snapshot_date=snapshot_date,
        )
        strategy: ContentStrategyBrief = prepared.strategy_package.strategy
        rec = self.growth_strategist.generate_recommendations(
            channel_id=record.channel_id,
            cycle_label=cycle_label,
            video_metadata={
                upload.youtube_video_id: {
                    "topic_niche": strategy.tags[1] if len(strategy.tags) > 1 else "hard-sci-fi-short-film",
                    "target_format": strategy.target_format.value,
                    "hook_style": "telemetry_mystery",
                    "duration_seconds": strategy.target_duration_seconds,
                }
            },
        )
        return CompletedCycleOutput(
            publishing_record=record,
            upload_result=upload,
            analytics_snapshot=snap,
            recommendation=rec,
        )
