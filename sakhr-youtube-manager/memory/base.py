"""Abstract repository interface for sakhr-youtube-manager (SQLite now, PostgreSQL later)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from core.contracts import (
    AnalyticsSnapshot,
    ApprovalRequest,
    ChannelRecord,
    ContentStrategyBrief,
    OAuthTokenRecord,
    PublishingRecord,
    QuotaBucketState,
    StrategyRecommendation,
    TrendReport,
)


class AbstractManagerRepository(ABC):
    """Durable persistence boundary for YouTube manager intelligence, ops, and analytics."""

    @abstractmethod
    def save_trend_report(self, report: TrendReport) -> Path:
        """Persist a TrendReport and return exported artifact path."""

    @abstractmethod
    def list_trend_reports(self) -> list[TrendReport]:
        """List generated trend reports ordered newest first."""

    @abstractmethod
    def save_strategy(self, brief: ContentStrategyBrief) -> Path:
        """Persist a ContentStrategyBrief and return exported artifact path."""

    @abstractmethod
    def get_strategy(self, strategy_id: str) -> ContentStrategyBrief | None:
        """Load a ContentStrategyBrief by strategy_id."""

    @abstractmethod
    def save_approval(self, approval: ApprovalRequest) -> Path:
        """Persist an ApprovalRequest and return exported artifact path."""

    @abstractmethod
    def get_approval(self, approval_id: str) -> ApprovalRequest | None:
        """Load an ApprovalRequest by approval_id."""

    @abstractmethod
    def save_channel(self, channel: ChannelRecord) -> ChannelRecord:
        """Persist connected YouTube channel metadata."""

    @abstractmethod
    def get_channel(self, channel_id: str) -> ChannelRecord | None:
        """Load connected channel metadata."""

    @abstractmethod
    def save_oauth_tokens(self, token_record: OAuthTokenRecord) -> None:
        """Persist encrypted OAuth tokens for a channel."""

    @abstractmethod
    def get_oauth_tokens(self, channel_id: str) -> OAuthTokenRecord | None:
        """Load encrypted OAuth token record for a channel."""

    @abstractmethod
    def get_quota_bucket(self, usage_date: str, bucket_name: str) -> QuotaBucketState | None:
        """Read daily quota ledger bucket."""

    @abstractmethod
    def upsert_quota_bucket(self, bucket: QuotaBucketState) -> QuotaBucketState:
        """Create or update a daily quota ledger bucket."""

    @abstractmethod
    def save_publishing_record(self, record: PublishingRecord) -> PublishingRecord:
        """Persist a publishing or staging record."""

    @abstractmethod
    def get_publishing_record(self, record_id: str) -> PublishingRecord | None:
        """Fetch a publishing record by ID."""

    @abstractmethod
    def list_publishing_records(self, channel_id: str) -> list[PublishingRecord]:
        """List publishing records for a channel."""

    @abstractmethod
    def save_analytics_snapshot(self, snapshot: AnalyticsSnapshot) -> AnalyticsSnapshot:
        """Persist an analytics snapshot."""

    @abstractmethod
    def list_analytics_snapshots(self, channel_id: str) -> list[AnalyticsSnapshot]:
        """List analytics snapshots for a channel."""

    @abstractmethod
    def save_strategy_recommendation(self, rec: StrategyRecommendation) -> StrategyRecommendation:
        """Persist a learning recommendation."""

    @abstractmethod
    def get_latest_recommendation(self, channel_id: str) -> StrategyRecommendation | None:
        """Retrieve the latest strategy recommendation for a channel."""

    @abstractmethod
    def list_channels(self) -> list[ChannelRecord]:
        """List all connected YouTube channels."""

    @abstractmethod
    def list_strategies(self) -> list[ContentStrategyBrief]:
        """List generated strategy briefs ordered newest first."""

    @abstractmethod
    def list_quota_buckets(self, usage_date: str) -> list[QuotaBucketState]:
        """List quota buckets for a given UTC date."""

    @abstractmethod
    def list_strategy_recommendations(self, channel_id: str) -> list[StrategyRecommendation]:
        """List strategy recommendations strictly scoped to channel_id."""

    @abstractmethod
    def upsert_strategy_embedding(
        self,
        *,
        strategy_id: str,
        embedding: list[float],
    ) -> None:
        """Persist 1536-dim embedding vector for a strategy brief."""

    @abstractmethod
    def search_similar_strategies(
        self,
        embedding: list[float],
        *,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Return nearest strategies ordered by cosine similarity."""
