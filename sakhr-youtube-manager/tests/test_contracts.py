"""Unit tests for sakhr-youtube-manager contracts and YouTube sandbox guardrails."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from core.contracts import (
    ApprovalRequest,
    ApprovalStatus,
    ContentStrategyBrief,
    JobState,
    ProductionJobRequest,
    ProductionJobStatus,
    TargetFormat,
    TrendReport,
    TrendSignal,
)
from youtube_api.sandbox_adapter import (
    LivePublishingDisabledError,
    YouTubeDraftPackage,
    YouTubeSandboxAdapter,
)


def test_manager_contracts_validate_and_forbid_extra() -> None:
    req = ProductionJobRequest(
        idempotency_key="ym-contract-001",
        project_title="Relay Zero",
        prompt="A deep-space relay technician hears her own voice from 20 years ahead.",
    )
    assert req.require_human_approval is True

    with pytest.raises(ValidationError):
        ProductionJobRequest(
            idempotency_key="ym-contract-002",
            project_title="Relay Zero",
            prompt="A deep-space relay technician hears her own voice from 20 years ahead.",
            unknown_key=True,  # type: ignore[call-arg]
        )

    now = datetime.now(timezone.utc)
    status = ProductionJobStatus(
        job_id="job_123",
        idempotency_key="ym-contract-001",
        state=JobState.QUEUED,
        current_stage="queued",
        attempt_count=0,
        max_attempts=3,
        requires_approval=True,
        created_at=now,
        updated_at=now,
    )
    assert status.state == JobState.QUEUED


def test_trend_and_strategy_contracts() -> None:
    signal = TrendSignal(
        topic="Orbital relay hard sci-fi",
        demand_score=0.91,
        competition_level="low",
        hook_angles=["Real light-lag tension"],
        rationale="Strong retention in speculative science niches.",
    )
    report = TrendReport(seed_domain="hard sci-fi", signals=[signal])
    assert report.signals[0].demand_score == 0.91

    brief = ContentStrategyBrief(
        working_title="Light Lag Protocol",
        target_format=TargetFormat.SHORT_FILM,
        target_duration_seconds=90,
        audience_hook="Fourteen minutes between every word.",
        thumbnail_concept="Astronaut visor reflecting red telemetry.",
        studio_prompt="Write a 90-second hard sci-fi short about light-lag telemetry.",
        tags=["scifi", "hard-scifi"],
    )
    assert brief.requires_human_approval is True


def test_youtube_sandbox_blocks_live_publishing() -> None:
    draft = YouTubeDraftPackage(
        title="Light Lag Protocol",
        description="A hard sci-fi short film about orbital telemetry.",
        tags=["scifi"],
    )
    safe = YouTubeSandboxAdapter(live_publish_enabled=False)
    res = safe.prepare_draft(draft)
    assert res["published"] is False
    assert res["mode"] == "sandbox_dry_run"

    unsafe = YouTubeSandboxAdapter(live_publish_enabled=True)
    with pytest.raises(LivePublishingDisabledError):
        unsafe.prepare_draft(draft)

    approval = ApprovalRequest(
        job_id="strat_1",
        stage="dispatch",
        requested_action="Dispatch job",
        reason="Human gate",
    )
    assert approval.status == ApprovalStatus.PENDING
