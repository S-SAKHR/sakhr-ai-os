"""Agents package for sakhr-youtube-manager."""

from agents.analytics import AnalyticsAgent
from agents.base import ManagerAgent
from agents.content_strategist import ContentStrategistAgent, StrategyInput
from agents.growth_strategist import GrowthStrategistAgent
from agents.publishing import ApprovalPolicyError, ApprovalPolicyGate, ChannelIsolationError, PublishingAgent
from agents.scheduling import ScheduleSlot, SchedulingAgent
from agents.seo import ChapterMarker, SEOAgent, SEOMetadataPackage
from agents.trend_hunter import TrendHunterAgent
from agents.video_production import VideoProductionAgent, VideoProductionResult
from agents.youtube_manager import (
    CompletedCycleOutput,
    PreparedCycleOutput,
    YouTubeManagerAgent,
)

__all__ = [
    "AnalyticsAgent",
    "ApprovalPolicyError",
    "ApprovalPolicyGate",
    "ChannelIsolationError",
    "ChapterMarker",
    "CompletedCycleOutput",
    "ContentStrategistAgent",
    "GrowthStrategistAgent",
    "ManagerAgent",
    "PreparedCycleOutput",
    "PublishingAgent",
    "SEOMetadataPackage",
    "SEOAgent",
    "ScheduleSlot",
    "SchedulingAgent",
    "StrategyInput",
    "TrendHunterAgent",
    "VideoProductionAgent",
    "VideoProductionResult",
    "YouTubeManagerAgent",
]
