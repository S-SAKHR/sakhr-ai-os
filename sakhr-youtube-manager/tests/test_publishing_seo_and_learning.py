"""Tests for SEOAgent, SchedulingAgent, PublishingAgent gate, and PerformanceLearningAgent."""

from datetime import timedelta
from pathlib import Path

import pytest

from agents.content_strategist import ContentStrategistAgent, StrategyInput
from agents.growth_strategist import GrowthStrategistAgent
from agents.publishing import ApprovalPolicyError, PublishingAgent
from agents.scheduling import SchedulingAgent
from agents.seo import SEOAgent
from core.contracts import (
    AnalyticsSnapshot,
    ApprovalDecision,
    ChannelRecord,
    ContentStrategyBrief,
    ProductionBundleStatus,
    ShotProgressSummary,
    TargetFormat,
    TrendReport,
    TrendSignal,
    utc_now,
)
from core.llm import MockLLMProvider
from memory.repository import ManagerRepository
from youtube_api.client import SandboxYouTubeClient, YouTubeOperationForbiddenError
from youtube_api.quotas import QuotaTracker


def _sample_strategy() -> ContentStrategyBrief:
    return ContentStrategyBrief(
        working_title="A" * 120,  # Forces SEOAgent <=100 char truncation
        target_format=TargetFormat.SHORT_FILM,
        target_duration_seconds=60,
        audience_hook="Fourteen minutes of light-lag silence.",
        thumbnail_concept="Amber telemetry screen in dark visor.",
        studio_prompt="Write a grounded orbital telemetry sci-fi thriller short film.",
        tags=["Sci-Fi", "Orbital", "sci-fi"],
    )


async def test_seo_scheduling_and_publishing_approval_policy_gate(tmp_path: Path) -> None:
    repo = ManagerRepository(tmp_path / "storage")
    repo.save_channel(
        ChannelRecord(channel_id="UC_PUB_1", title="SAKHR Studio", handle="@sakhr")
    )
    client = SandboxYouTubeClient(repository=repo, quota_tracker=QuotaTracker(repo))
    pub_agent = PublishingAgent(repository=repo, youtube_client=client)

    seo = SEOAgent().generate(
        strategy=_sample_strategy(),
        scene_database={
            "manifest": {"title": "Orbit Nine: Signal Beyond Decay", "logline": "Deep space echo.", "themes": ["orbit", "echo"]},
            "scenes": [
                {"scene_number": 1, "title": "Opening Pulse", "estimated_duration_seconds": 20},
                {"scene_number": 2, "title": "EVA Alignment", "estimated_duration_seconds": 25},
            ],
        },
    )
    assert len(seo.title) <= 100
    assert "00:00 Opening Pulse" in seo.description
    assert "00:20 EVA Alignment" in seo.description
    assert seo.tags == ["sci-fi", "orbital", "orbit", "echo"]

    # Conflict-free slot allocation
    scheduler = SchedulingAgent(repository=repo, min_spacing_hours=24)
    slot1 = scheduler.allocate_slot("UC_PUB_1")
    assert slot1.privacy_status == "private"

    now = utc_now()
    bundle = ProductionBundleStatus(
        bundle_job_id="bundle_01",
        idempotency_key="idem-pub-01",
        state="COMPLETED",
        current_stage="completed",
        shot_progress=ShotProgressSummary(total_shots=6, completed_shots=6),
        qa_passed=True,
        created_at=now,
        updated_at=now,
    )
    video_file = tmp_path / "final.mp4"
    video_file.write_bytes(b"mp4-content-bytes")

    # Prepare scheduled release (privacy forced to 'private' + publishAt set)
    record, approval = pub_agent.prepare_publish(
        channel_id="UC_PUB_1",
        bundle=bundle,
        strategy=_sample_strategy(),
        desired_privacy="public",
        schedule_publish=True,
    )
    assert record.privacy_status == "private"
    assert record.scheduled_publish_at is not None

    # Executing BEFORE human approval must fail
    with pytest.raises(ApprovalPolicyError, match="not APPROVED"):
        await pub_agent.execute_publish(record_id=record.id, video_path=video_file)

    # Expired approval must fail even if approved
    pub_agent.record_approval(
        approval.approval_id,
        ApprovalDecision(approved=True, reviewer="lead_producer"),
        expires_at=utc_now() - timedelta(minutes=1),
    )
    with pytest.raises(ApprovalPolicyError, match="expired"):
        await pub_agent.execute_publish(record_id=record.id, video_path=video_file)

    # Valid non-expired human approval succeeds
    pub_agent.record_approval(
        approval.approval_id,
        ApprovalDecision(approved=True, reviewer="lead_producer", decision_notes="Cleared"),
        expires_at=utc_now() + timedelta(hours=12),
    )
    updated, upload = await pub_agent.execute_publish(record_id=record.id, video_path=video_file)
    assert updated.status == "SCHEDULED"
    assert upload.youtube_video_id.startswith("sbx_")

    # Subsequent slot allocation avoids collision with existing scheduled slot
    slot2 = scheduler.allocate_slot("UC_PUB_1")
    assert abs((slot2.scheduled_publish_at - updated.scheduled_publish_at).total_seconds()) >= 24 * 3600

    # Delete is blocked unconditionally
    with pytest.raises(YouTubeOperationForbiddenError):
        await pub_agent.delete_video("UC_PUB_1", upload.youtube_video_id)


async def test_multiweek_learning_loop_updates_content_strategist_weights(tmp_path: Path) -> None:
    repo = ManagerRepository(tmp_path / "storage")
    channel_id = "UC_LEARN_1"
    repo.save_channel(ChannelRecord(channel_id=channel_id, title="SAKHR Learn", handle="@learn"))

    # Seed multi-week historical snapshots across two niches:
    # 'hard-sci-fi-short-film' averages ~350 views (60s), while 'speculative-ai-thriller' averages ~1,400 views (30s youtube_short)
    historical = [
        ("vid_w1_a", "2026-11-10", 320, 4.2, 22.0, "hard-sci-fi-short-film", "short_film", "slow_burn", 90),
        ("vid_w2_a", "2026-11-17", 380, 4.5, 25.0, "hard-sci-fi-short-film", "short_film", "slow_burn", 90),
        ("vid_w2_b", "2026-11-20", 1350, 8.9, 26.0, "speculative-ai-thriller", "youtube_short", "dilemma_hook", 30),
        ("vid_w3_b", "2026-11-27", 1450, 9.4, 27.0, "speculative-ai-thriller", "youtube_short", "dilemma_hook", 30),
        ("vid_w4_b", "2026-12-04", 1400, 9.1, 26.5, "speculative-ai-thriller", "youtube_short", "dilemma_hook", 30),
    ]
    video_meta = {}
    for vid, dt, views, ctr, avd, niche, fmt, hook, dur in historical:
        repo.save_analytics_snapshot(
            AnalyticsSnapshot(
                channel_id=channel_id,
                youtube_video_id=vid,
                snapshot_date=dt,
                views=views,
                watch_time_minutes=round(views * avd / 60.0, 2),
                average_view_duration_sec=avd,
                impressions=views * 10,
                ctr=ctr,
                likes=views // 12,
                comments_count=views // 60,
            )
        )
        video_meta[vid] = {
            "topic_niche": niche,
            "target_format": fmt,
            "hook_style": hook,
            "duration_seconds": dur,
        }

    growth = GrowthStrategistAgent(repository=repo)
    rec = growth.generate_recommendations(
        channel_id=channel_id,
        cycle_label="week_4_review",
        video_metadata=video_meta,
    )
    assert rec.findings["sample_size"] == 5
    assert "no guaranteed future" in rec.confidence_note.lower()
    weights = rec.proposed_adjustments["topic_weights"]
    assert weights["speculative-ai-thriller"] > weights["hard-sci-fi-short-film"]
    assert rec.proposed_adjustments["preferred_format"] == "youtube_short"
    assert rec.proposed_adjustments["recommended_duration_seconds"] == 30

    # Feed recommendation weights into ContentStrategistAgent:
    # Even though hard-sci-fi-short-film has slightly higher raw demand_score (0.86 vs 0.79),
    # empirical priority_weights shift selection to speculative-ai-thriller!
    trend_report = TrendReport(
        seed_domain="orbital ai",
        signals=[
            TrendSignal(
                topic="Orbital mystery",
                niche="hard-sci-fi-short-film",
                demand_score=0.86,
                competition_level="low",
                hook_angles=["Light-lag suspense"],
                rationale="Baseline high interest.",
            ),
            TrendSignal(
                topic="AI copilot override dilemma",
                niche="speculative-ai-thriller",
                demand_score=0.79,
                competition_level="medium",
                hook_angles=["Deterministic protocol clash"],
                rationale="Strong engagement.",
            ),
        ],
    )
    strategist = ContentStrategistAgent(MockLLMProvider())
    updated_brief = await strategist.run(
        StrategyInput(
            trend_report=trend_report,
            priority_weights=rec.proposed_adjustments,
        )
    )
    assert "AI copilot override dilemma" in updated_brief.working_title
    assert updated_brief.target_format == TargetFormat.YOUTUBE_SHORT
    assert updated_brief.target_duration_seconds == 30
