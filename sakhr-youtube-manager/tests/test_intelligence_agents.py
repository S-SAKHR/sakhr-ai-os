"""Tests for TrendHunterAgent, ContentStrategistAgent, and IntelligencePipeline."""

from pathlib import Path

from agents.content_strategist import ContentStrategistAgent, StrategyInput
from agents.trend_hunter import TrendHunterAgent
from core.contracts import ApprovalDecision, ApprovalStatus, TargetFormat
from core.llm import MockLLMProvider
from intelligence.pipeline import IntelligencePipeline
from memory.repository import ManagerRepository


async def test_intelligence_agents_and_pipeline(tmp_path: Path) -> None:
    llm = MockLLMProvider()
    trend_hunter = TrendHunterAgent(llm)
    strategist = ContentStrategistAgent(llm)

    report = await trend_hunter.run("hard sci-fi orbital mysteries")
    assert len(report.signals) >= 1

    brief = await strategist.run(
        StrategyInput(
            trend_report=report,
            target_format=TargetFormat.SHORT_FILM,
            target_duration_seconds=90,
        )
    )
    assert brief.requires_human_approval is True
    assert len(brief.studio_prompt) >= 20

    repo = ManagerRepository(tmp_path / "manager_storage")
    pipeline = IntelligencePipeline(llm=llm, repository=repo)
    pkg = await pipeline.generate_strategy_package("deep space AI anomalies")
    assert pkg.approval_gate.status == ApprovalStatus.PENDING
    assert repo.get_strategy(pkg.strategy.strategy_id) is not None

    approved = pipeline.record_approval_decision(
        pkg.approval_gate.approval_id,
        ApprovalDecision(approved=True, reviewer="channel_owner", decision_notes="Approved for M1"),
    )
    assert approved.status == ApprovalStatus.APPROVED
    assert approved.reviewer == "channel_owner"
