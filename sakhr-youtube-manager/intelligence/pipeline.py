"""Intelligence pipeline turning seed topics into approval-gated strategy briefs."""

from __future__ import annotations

from dataclasses import dataclass

from agents.content_strategist import ContentStrategistAgent, StrategyInput
from agents.trend_hunter import TrendHunterAgent
from core.contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    ContentStrategyBrief,
    TargetFormat,
    TrendReport,
    utc_now,
)
from core.llm import LLMProvider
from memory.repository import ManagerRepository


@dataclass(frozen=True)
class StrategyPackage:
    """Combined intelligence output plus pending human-approval gate."""

    trend_report: TrendReport
    strategy: ContentStrategyBrief
    approval_gate: ApprovalRequest


class IntelligencePipeline:
    """Runs TrendHunterAgent -> ContentStrategistAgent and creates an approval gate."""

    def __init__(self, llm: LLMProvider, repository: ManagerRepository) -> None:
        self.repository = repository
        self.trend_hunter = TrendHunterAgent(llm)
        self.content_strategist = ContentStrategistAgent(llm)

    async def generate_strategy_package(
        self,
        seed_domain: str,
        target_format: TargetFormat = TargetFormat.SHORT_FILM,
        target_duration_seconds: int = 90,
        channel_id: str | None = None,
    ) -> StrategyPackage:
        trend_report = await self.trend_hunter.run(seed_domain)
        self.repository.save_trend_report(trend_report)

        priority_weights: dict | None = None
        if channel_id:
            rec = self.repository.get_latest_recommendation(channel_id)
            if rec is not None:
                priority_weights = rec.proposed_adjustments

        strategy = await self.content_strategist.run(
            StrategyInput(
                trend_report=trend_report,
                target_format=target_format,
                target_duration_seconds=target_duration_seconds,
                priority_weights=priority_weights,
            )
        )
        self.repository.save_strategy(strategy)

        approval = ApprovalRequest(
            job_id=strategy.strategy_id,
            stage="youtube_strategy_dispatch",
            requested_action=f"Dispatch production job '{strategy.working_title}' to studio",
            reason="Human approval required before dispatching production job to sakhr-sci-fi-studio.",
            requested_by="sakhr-youtube-manager",
        )
        self.repository.save_approval(approval)
        return StrategyPackage(
            trend_report=trend_report,
            strategy=strategy,
            approval_gate=approval,
        )

    def record_approval_decision(
        self,
        approval_id: str,
        decision: ApprovalDecision,
    ) -> ApprovalRequest:
        approval = self.repository.get_approval(approval_id)
        if approval is None:
            raise KeyError(f"Approval '{approval_id}' not found.")
        approval.reviewer = decision.reviewer
        approval.decision_notes = decision.decision_notes
        approval.decided_at = utc_now()
        approval.status = ApprovalStatus.APPROVED if decision.approved else ApprovalStatus.REJECTED
        self.repository.save_approval(approval)
        return approval
