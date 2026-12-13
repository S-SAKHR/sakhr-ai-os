"""GrowthStrategistAgent: converts SQLite publishing/analytics into strategy recommendations."""

from __future__ import annotations

from typing import Any

from core.contracts import StrategyRecommendation
from learning.cohort_analyzer import PerformanceLearningAgent
from memory.repository import ManagerRepository


class GrowthStrategistAgent:
    """Runs cohort learning over channel snapshots and persists StrategyRecommendation."""

    name = "GrowthStrategistAgent"

    def __init__(
        self,
        *,
        repository: ManagerRepository,
        learning_agent: PerformanceLearningAgent | None = None,
    ) -> None:
        self.repository = repository
        self.learning_agent = learning_agent or PerformanceLearningAgent()

    def generate_recommendations(
        self,
        *,
        channel_id: str,
        cycle_label: str = "weekly_cycle",
        video_metadata: dict[str, dict[str, Any]] | None = None,
    ) -> StrategyRecommendation:
        snapshots = self.repository.list_analytics_snapshots(channel_id)
        records = self.repository.list_publishing_records(channel_id)

        merged_meta: dict[str, dict[str, Any]] = {}
        for pub in records:
            if pub.youtube_video_id:
                merged_meta[pub.youtube_video_id] = {
                    "topic_niche": pub.tags[0] if pub.tags else "hard-sci-fi-short-film",
                    "target_format": "short_film",
                    "hook_style": "telemetry_mystery",
                    "duration_seconds": 60,
                }
        if video_metadata:
            for vid, meta in video_metadata.items():
                merged_meta.setdefault(vid, {}).update(meta)

        cohort_records = self.learning_agent.build_cohort_records(
            snapshots=snapshots,
            video_metadata=merged_meta,
        )
        recommendation = self.learning_agent.analyze(
            channel_id=channel_id,
            cycle_label=cycle_label,
            records=cohort_records,
        )
        return self.repository.save_strategy_recommendation(recommendation)
