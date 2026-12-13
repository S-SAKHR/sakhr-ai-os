"""Daily YouTube Data API quota ledger and per-channel/global bucket enforcement."""

from __future__ import annotations

from datetime import datetime, timezone

from core.contracts import QuotaBucketState
from memory.base import AbstractManagerRepository


class QuotaExceededError(RuntimeError):
    """Raised before executing an API call that would exceed a daily quota bucket."""


DEFAULT_DAILY_LIMITS: dict[str, int] = {
    "total_daily_units": 10_000,
    "videos.insert": 6_400,  # max 4 uploads/day at 1,600 units each
    "search.list": 1_000,    # max 10 search calls/day at 100 units each
    "videos.update": 500,    # 50 units each
    "channels.list": 100,    # 1 unit each
    "analytics.query": 500,  # YouTube Analytics daily guard
}

OPERATION_UNIT_COSTS: dict[str, int] = {
    "videos.insert": 1_600,
    "search.list": 100,
    "videos.update": 50,
    "channels.list": 1,
    "analytics.query": 1,
}


class QuotaTracker:
    """Tracks and enforces per-channel, per-operation, and global 10,000-unit daily quotas."""

    def __init__(
        self,
        repository: AbstractManagerRepository,
        bucket_limits: dict[str, int] | None = None,
    ) -> None:
        self.repository = repository
        self.bucket_limits = dict(DEFAULT_DAILY_LIMITS)
        if bucket_limits:
            self.bucket_limits.update(bucket_limits)

    @staticmethod
    def _date_key(usage_date: str | None) -> str:
        return usage_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")

    @staticmethod
    def channel_bucket_name(channel_id: str, bucket_name: str) -> str:
        return f"ch:{channel_id}:{bucket_name}"

    def _get_or_init_bucket(
        self,
        usage_date: str,
        bucket_name: str,
        limit_key: str | None = None,
    ) -> QuotaBucketState:
        existing = self.repository.get_quota_bucket(usage_date, bucket_name)
        if existing is not None:
            return existing
        limit = self.bucket_limits.get(limit_key or bucket_name, 1_000)
        return QuotaBucketState(
            usage_date=usage_date,
            bucket_name=bucket_name,
            units_used=0,
            daily_limit=limit,
        )

    def consume(
        self,
        operation: str,
        *,
        units: int | None = None,
        usage_date: str | None = None,
        channel_id: str | None = None,
    ) -> QuotaBucketState:
        """Check per-channel + global buckets before recording quota consumption."""
        date_key = self._date_key(usage_date)
        cost = units if units is not None else OPERATION_UNIT_COSTS.get(operation, 1)
        if cost < 0:
            raise ValueError("Quota cost must be non-negative.")

        op_bucket = self._get_or_init_bucket(date_key, operation)
        total_bucket = self._get_or_init_bucket(date_key, "total_daily_units")

        if op_bucket.units_used + cost > op_bucket.daily_limit:
            raise QuotaExceededError(
                f"Daily quota exceeded for '{operation}' on {date_key}: "
                f"{op_bucket.units_used} + {cost} > {op_bucket.daily_limit}."
            )
        if total_bucket.units_used + cost > total_bucket.daily_limit:
            raise QuotaExceededError(
                f"Global daily YouTube quota exceeded on {date_key}: "
                f"{total_bucket.units_used} + {cost} > {total_bucket.daily_limit}."
            )

        ch_op_bucket: QuotaBucketState | None = None
        ch_total_bucket: QuotaBucketState | None = None
        if channel_id:
            ch_op_name = self.channel_bucket_name(channel_id, operation)
            ch_total_name = self.channel_bucket_name(channel_id, "total_daily_units")
            ch_op_bucket = self._get_or_init_bucket(date_key, ch_op_name, limit_key=operation)
            ch_total_bucket = self._get_or_init_bucket(
                date_key, ch_total_name, limit_key="total_daily_units"
            )
            if ch_op_bucket.units_used + cost > ch_op_bucket.daily_limit:
                raise QuotaExceededError(
                    f"Channel '{channel_id}' daily quota exceeded for '{operation}' on {date_key}."
                )
            if ch_total_bucket.units_used + cost > ch_total_bucket.daily_limit:
                raise QuotaExceededError(
                    f"Channel '{channel_id}' total daily quota exceeded on {date_key}."
                )

        op_bucket.units_used += cost
        total_bucket.units_used += cost
        self.repository.upsert_quota_bucket(op_bucket)
        self.repository.upsert_quota_bucket(total_bucket)

        if ch_op_bucket is not None and ch_total_bucket is not None:
            ch_op_bucket.units_used += cost
            ch_total_bucket.units_used += cost
            self.repository.upsert_quota_bucket(ch_op_bucket)
            self.repository.upsert_quota_bucket(ch_total_bucket)

        return op_bucket

    def snapshot(
        self,
        usage_date: str | None = None,
        *,
        channel_id: str | None = None,
    ) -> list[QuotaBucketState]:
        """Return quota buckets for the date, strictly scoped to channel_id when provided."""
        date_key = self._date_key(usage_date)
        persisted = {b.bucket_name: b for b in self.repository.list_quota_buckets(date_key)}
        results: list[QuotaBucketState] = []
        for name, limit in self.bucket_limits.items():
            lookup_key = self.channel_bucket_name(channel_id, name) if channel_id else name
            bucket = persisted.get(lookup_key)
            if bucket is not None:
                results.append(
                    QuotaBucketState(
                        usage_date=bucket.usage_date,
                        bucket_name=name,
                        units_used=bucket.units_used,
                        daily_limit=bucket.daily_limit,
                    )
                )
            else:
                results.append(
                    QuotaBucketState(
                        usage_date=date_key,
                        bucket_name=name,
                        units_used=0,
                        daily_limit=limit,
                    )
                )
        return results
