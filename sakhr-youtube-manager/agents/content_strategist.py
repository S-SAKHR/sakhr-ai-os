"""ContentStrategistAgent: converts trend signals + empirical weights into strategy briefs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.base import ManagerAgent
from core.contracts import ContentStrategyBrief, TargetFormat, TrendReport, TrendSignal


@dataclass(frozen=True)
class StrategyInput:
    """Input bundle for ContentStrategistAgent."""

    trend_report: TrendReport
    target_format: TargetFormat = TargetFormat.SHORT_FILM
    target_duration_seconds: int = 90
    priority_weights: dict[str, Any] | None = None


class ContentStrategistAgent(ManagerAgent[StrategyInput, ContentStrategyBrief]):
    """Synthesizes a TrendReport into an approval-gated ContentStrategyBrief."""

    name = "ContentStrategistAgent"

    @staticmethod
    def _select_weighted_signal(
        signals: list[TrendSignal],
        priority_weights: dict[str, Any] | None,
    ) -> TrendSignal:
        topic_weights = (priority_weights or {}).get("topic_weights", {})
        return max(
            signals,
            key=lambda s: s.demand_score * float(topic_weights.get(s.niche, 1.0)),
        )

    async def run(self, payload: StrategyInput, **kwargs: Any) -> ContentStrategyBrief:
        weights = payload.priority_weights or {}
        top_signal = self._select_weighted_signal(payload.trend_report.signals, weights)

        target_format = payload.target_format
        if weights.get("preferred_format"):
            try:
                target_format = TargetFormat(weights["preferred_format"])
            except ValueError:
                pass

        target_duration = payload.target_duration_seconds
        if weights.get("recommended_duration_seconds"):
            target_duration = max(15, min(3600, int(weights["recommended_duration_seconds"])))

        system_prompt = (
            "You are ContentStrategistAgent. Turn the highest-potential sci-fi trend signal "
            "into a cohesive YouTube packaging concept and production prompt for sakhr-sci-fi-studio."
        )
        user_prompt = (
            f"Seed domain: {payload.trend_report.seed_domain}\n"
            f"Top signal: {top_signal.topic} (niche={top_signal.niche}, demand={top_signal.demand_score})"
        )
        return await self.llm.generate_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_model=ContentStrategyBrief,
            context={
                "top_signal": top_signal,
                "target_format": target_format.value,
                "target_duration_seconds": target_duration,
                "hook_guidance": weights.get("hook_guidance"),
            },
        )
