"""PostgreSQL + pgvector ManagerRepository with lazy driver imports and pooling."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol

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
from memory.base import AbstractManagerRepository
from memory.postgres_migrations import apply_manager_postgres_migrations
from memory.repository import atomic_write_text


class ConnectionPoolProtocol(Protocol):
    """Minimal connection-pool contract compatible with psycopg_pool.ConnectionPool."""

    def connection(self) -> Any:
        """Context manager yielding a DB-API connection."""


class LazyPsycopgPool:
    """Lazily imports psycopg_pool so SQLite-only runs never require Postgres drivers."""

    def __init__(self, dsn: str, min_size: int = 1, max_size: int = 5) -> None:
        try:
            from psycopg_pool import ConnectionPool  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL backend requires 'psycopg[binary]' and 'psycopg_pool' installed."
            ) from exc
        self._pool = ConnectionPool(conninfo=dsn, min_size=min_size, max_size=max_size)

    @contextmanager
    def connection(self) -> Iterator[Any]:
        with self._pool.connection() as conn:
            yield conn


def _vector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(f"{float(v):.8f}" for v in embedding) + "]"


class PostgresManagerRepository(AbstractManagerRepository):
    """PostgreSQL + pgvector implementation of AbstractManagerRepository."""

    def __init__(
        self,
        *,
        dsn: str | None = None,
        storage_dir: Path | str = "./storage",
        pool: ConnectionPoolProtocol | None = None,
        min_pool_size: int = 1,
        max_pool_size: int = 5,
        auto_migrate: bool = True,
    ) -> None:
        if pool is not None:
            self.pool = pool
        elif dsn:
            self.pool = LazyPsycopgPool(dsn, min_size=min_pool_size, max_size=max_pool_size)
        else:
            raise ValueError("PostgresManagerRepository requires either 'dsn' or an explicit 'pool'.")

        self.storage_dir = Path(storage_dir)
        self.trends_dir = self.storage_dir / "trends"
        self.strategies_dir = self.storage_dir / "strategies"
        self.approvals_dir = self.storage_dir / "approvals"
        for d in (self.storage_dir, self.trends_dir, self.strategies_dir, self.approvals_dir):
            d.mkdir(parents=True, exist_ok=True)

        if auto_migrate:
            with self.pool.connection() as conn:
                apply_manager_postgres_migrations(conn)

    @staticmethod
    def _decode_json_val(raw: Any) -> str:
        return raw if isinstance(raw, str) else json.dumps(raw)

    def save_trend_report(self, report: TrendReport) -> Path:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO trend_reports (report_id, seed_domain, report_json, generated_at)
                    VALUES (%s, %s, %s::jsonb, %s)
                    ON CONFLICT (report_id) DO UPDATE SET report_json = EXCLUDED.report_json;
                    """,
                    (report.report_id, report.seed_domain, report.model_dump_json(), report.generated_at),
                )
            conn.commit()
        path = self.trends_dir / f"{report.report_id}.json"
        atomic_write_text(path, report.model_dump_json(indent=2))
        return path

    def list_trend_reports(self) -> list[TrendReport]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT report_json FROM trend_reports ORDER BY generated_at DESC;")
                rows = cur.fetchall()
        return [TrendReport.model_validate_json(self._decode_json_val(r[0])) for r in rows]

    def save_strategy(self, brief: ContentStrategyBrief) -> Path:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO strategies (
                        strategy_id, working_title, target_format, brief_json, generated_at
                    ) VALUES (%s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (strategy_id) DO UPDATE SET brief_json = EXCLUDED.brief_json;
                    """,
                    (
                        brief.strategy_id,
                        brief.working_title,
                        brief.target_format.value,
                        brief.model_dump_json(),
                        brief.generated_at,
                    ),
                )
            conn.commit()
        path = self.strategies_dir / f"{brief.strategy_id}.json"
        atomic_write_text(path, brief.model_dump_json(indent=2))
        return path

    def get_strategy(self, strategy_id: str) -> ContentStrategyBrief | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT brief_json FROM strategies WHERE strategy_id = %s;", (strategy_id,))
                row = cur.fetchone()
        return ContentStrategyBrief.model_validate_json(self._decode_json_val(row[0])) if row else None

    def list_strategies(self) -> list[ContentStrategyBrief]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT brief_json FROM strategies ORDER BY generated_at DESC;")
                rows = cur.fetchall()
        return [ContentStrategyBrief.model_validate_json(self._decode_json_val(r[0])) for r in rows]

    def save_approval(self, approval: ApprovalRequest) -> Path:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO approvals (
                        approval_id, job_id, stage, status, reviewer,
                        approval_json, created_at, decided_at
                    ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (approval_id) DO UPDATE SET
                        status = EXCLUDED.status,
                        reviewer = EXCLUDED.reviewer,
                        approval_json = EXCLUDED.approval_json,
                        decided_at = EXCLUDED.decided_at;
                    """,
                    (
                        approval.approval_id,
                        approval.job_id,
                        approval.stage,
                        approval.status.value,
                        approval.reviewer,
                        approval.model_dump_json(),
                        approval.created_at,
                        approval.decided_at,
                    ),
                )
            conn.commit()
        path = self.approvals_dir / f"{approval.approval_id}.json"
        atomic_write_text(path, approval.model_dump_json(indent=2))
        return path

    def get_approval(self, approval_id: str) -> ApprovalRequest | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT approval_json FROM approvals WHERE approval_id = %s;", (approval_id,))
                row = cur.fetchone()
        return ApprovalRequest.model_validate_json(self._decode_json_val(row[0])) if row else None

    def save_channel(self, channel: ChannelRecord) -> ChannelRecord:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO channels (
                        channel_id, title, handle, default_privacy,
                        live_publish_allowed, status, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (channel_id) DO UPDATE SET
                        title = EXCLUDED.title,
                        handle = EXCLUDED.handle,
                        default_privacy = EXCLUDED.default_privacy,
                        live_publish_allowed = EXCLUDED.live_publish_allowed,
                        status = EXCLUDED.status;
                    """,
                    (
                        channel.channel_id,
                        channel.title,
                        channel.handle,
                        channel.default_privacy,
                        channel.live_publish_allowed,
                        channel.status,
                        channel.created_at,
                    ),
                )
            conn.commit()
        return channel

    def get_channel(self, channel_id: str) -> ChannelRecord | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT channel_id, title, handle, default_privacy, live_publish_allowed, status, created_at FROM channels WHERE channel_id = %s;",
                    (channel_id,),
                )
                row = cur.fetchone()
        if not row:
            return None
        return ChannelRecord(
            channel_id=row[0],
            title=row[1],
            handle=row[2],
            default_privacy=row[3],
            live_publish_allowed=bool(row[4]),
            status=row[5],
            created_at=row[6],
        )

    def list_channels(self) -> list[ChannelRecord]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT channel_id, title, handle, default_privacy, live_publish_allowed, status, created_at FROM channels ORDER BY created_at DESC;"
                )
                rows = cur.fetchall()
        return [
            ChannelRecord(
                channel_id=r[0],
                title=r[1],
                handle=r[2],
                default_privacy=r[3],
                live_publish_allowed=bool(r[4]),
                status=r[5],
                created_at=r[6],
            )
            for r in rows
        ]

    def save_oauth_tokens(self, token_record: OAuthTokenRecord) -> None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO oauth_tokens (
                        channel_id, encrypted_access_token, encrypted_refresh_token,
                        scopes_json, expires_at, updated_at
                    ) VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (channel_id) DO UPDATE SET
                        encrypted_access_token = EXCLUDED.encrypted_access_token,
                        encrypted_refresh_token = EXCLUDED.encrypted_refresh_token,
                        scopes_json = EXCLUDED.scopes_json,
                        expires_at = EXCLUDED.expires_at,
                        updated_at = EXCLUDED.updated_at;
                    """,
                    (
                        token_record.channel_id,
                        token_record.encrypted_access_token,
                        token_record.encrypted_refresh_token,
                        json.dumps(token_record.scopes),
                        token_record.expires_at,
                        token_record.updated_at,
                    ),
                )
            conn.commit()

    def get_oauth_tokens(self, channel_id: str) -> OAuthTokenRecord | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT channel_id, encrypted_access_token, encrypted_refresh_token, scopes_json, expires_at, updated_at FROM oauth_tokens WHERE channel_id = %s;",
                    (channel_id,),
                )
                row = cur.fetchone()
        if not row:
            return None
        return OAuthTokenRecord(
            channel_id=row[0],
            encrypted_access_token=row[1],
            encrypted_refresh_token=row[2],
            scopes=row[3] if isinstance(row[3], list) else json.loads(row[3]),
            expires_at=row[4],
            updated_at=row[5],
        )

    def get_quota_bucket(self, usage_date: str, bucket_name: str) -> QuotaBucketState | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT usage_date, bucket_name, units_used, daily_limit FROM quota_ledger WHERE usage_date = %s AND bucket_name = %s;",
                    (usage_date, bucket_name),
                )
                row = cur.fetchone()
        if not row:
            return None
        return QuotaBucketState(
            usage_date=row[0],
            bucket_name=row[1],
            units_used=int(row[2]),
            daily_limit=int(row[3]),
        )

    def list_quota_buckets(self, usage_date: str) -> list[QuotaBucketState]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT usage_date, bucket_name, units_used, daily_limit FROM quota_ledger WHERE usage_date = %s ORDER BY bucket_name ASC;",
                    (usage_date,),
                )
                rows = cur.fetchall()
        return [
            QuotaBucketState(
                usage_date=r[0],
                bucket_name=r[1],
                units_used=int(r[2]),
                daily_limit=int(r[3]),
            )
            for r in rows
        ]

    def upsert_quota_bucket(self, bucket: QuotaBucketState) -> QuotaBucketState:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO quota_ledger (usage_date, bucket_name, units_used, daily_limit)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (usage_date, bucket_name) DO UPDATE SET
                        units_used = EXCLUDED.units_used,
                        daily_limit = EXCLUDED.daily_limit;
                    """,
                    (bucket.usage_date, bucket.bucket_name, bucket.units_used, bucket.daily_limit),
                )
            conn.commit()
        return bucket

    def save_publishing_record(self, record: PublishingRecord) -> PublishingRecord:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO publishing_records (
                        id, channel_id, bundle_id, youtube_video_id, title,
                        description, tags_json, privacy_status, scheduled_publish_at,
                        approval_id, status, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        youtube_video_id = EXCLUDED.youtube_video_id,
                        title = EXCLUDED.title,
                        description = EXCLUDED.description,
                        tags_json = EXCLUDED.tags_json,
                        privacy_status = EXCLUDED.privacy_status,
                        scheduled_publish_at = EXCLUDED.scheduled_publish_at,
                        approval_id = EXCLUDED.approval_id,
                        status = EXCLUDED.status;
                    """,
                    (
                        record.id,
                        record.channel_id,
                        record.bundle_id,
                        record.youtube_video_id,
                        record.title,
                        record.description,
                        json.dumps(record.tags),
                        record.privacy_status,
                        record.scheduled_publish_at,
                        record.approval_id,
                        record.status,
                        record.created_at,
                    ),
                )
            conn.commit()
        return record

    @staticmethod
    def _row_to_pub(r: Any) -> PublishingRecord:
        return PublishingRecord(
            id=r[0],
            channel_id=r[1],
            bundle_id=r[2],
            youtube_video_id=r[3],
            title=r[4],
            description=r[5],
            tags=r[6] if isinstance(r[6], list) else json.loads(r[6]),
            privacy_status=r[7],
            scheduled_publish_at=r[8],
            approval_id=r[9],
            status=r[10],
            created_at=r[11],
        )

    def get_publishing_record(self, record_id: str) -> PublishingRecord | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, channel_id, bundle_id, youtube_video_id, title,
                           description, tags_json, privacy_status, scheduled_publish_at,
                           approval_id, status, created_at
                    FROM publishing_records WHERE id = %s;
                    """,
                    (record_id,),
                )
                row = cur.fetchone()
        return self._row_to_pub(row) if row else None

    def list_publishing_records(self, channel_id: str) -> list[PublishingRecord]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, channel_id, bundle_id, youtube_video_id, title,
                           description, tags_json, privacy_status, scheduled_publish_at,
                           approval_id, status, created_at
                    FROM publishing_records WHERE channel_id = %s ORDER BY created_at DESC;
                    """,
                    (channel_id,),
                )
                rows = cur.fetchall()
        return [self._row_to_pub(r) for r in rows]

    def save_analytics_snapshot(self, snapshot: AnalyticsSnapshot) -> AnalyticsSnapshot:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO analytics_snapshots (
                        id, channel_id, youtube_video_id, snapshot_date, views,
                        watch_time_minutes, average_view_duration_sec, impressions,
                        ctr, likes, comments_count, is_external_competitor, unavailable_metrics_json
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (id) DO UPDATE SET
                        views = EXCLUDED.views,
                        watch_time_minutes = EXCLUDED.watch_time_minutes,
                        average_view_duration_sec = EXCLUDED.average_view_duration_sec,
                        impressions = EXCLUDED.impressions,
                        ctr = EXCLUDED.ctr,
                        likes = EXCLUDED.likes,
                        comments_count = EXCLUDED.comments_count,
                        unavailable_metrics_json = EXCLUDED.unavailable_metrics_json;
                    """,
                    (
                        snapshot.id,
                        snapshot.channel_id,
                        snapshot.youtube_video_id,
                        snapshot.snapshot_date,
                        snapshot.views,
                        snapshot.watch_time_minutes,
                        snapshot.average_view_duration_sec,
                        snapshot.impressions,
                        snapshot.ctr,
                        snapshot.likes,
                        snapshot.comments_count,
                        snapshot.is_external_competitor,
                        json.dumps(snapshot.unavailable_metrics),
                    ),
                )
            conn.commit()
        return snapshot

    def list_analytics_snapshots(self, channel_id: str) -> list[AnalyticsSnapshot]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, channel_id, youtube_video_id, snapshot_date, views,
                           watch_time_minutes, average_view_duration_sec, impressions,
                           ctr, likes, comments_count, is_external_competitor, unavailable_metrics_json
                    FROM analytics_snapshots WHERE channel_id = %s ORDER BY snapshot_date ASC;
                    """,
                    (channel_id,),
                )
                rows = cur.fetchall()
        return [
            AnalyticsSnapshot(
                id=r[0],
                channel_id=r[1],
                youtube_video_id=r[2],
                snapshot_date=r[3],
                views=int(r[4]),
                watch_time_minutes=float(r[5]),
                average_view_duration_sec=float(r[6]),
                impressions=int(r[7]) if r[7] is not None else None,
                ctr=float(r[8]) if r[8] is not None else None,
                likes=int(r[9]),
                comments_count=int(r[10]),
                is_external_competitor=bool(r[11]),
                unavailable_metrics=r[12] if isinstance(r[12], list) else json.loads(r[12]),
            )
            for r in rows
        ]

    def save_strategy_recommendation(self, rec: StrategyRecommendation) -> StrategyRecommendation:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO strategy_recommendations (
                        id, channel_id, cycle_label, findings_json,
                        proposed_adjustments_json, confidence_note, created_at
                    ) VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s, %s);
                    """,
                    (
                        rec.id,
                        rec.channel_id,
                        rec.cycle_label,
                        json.dumps(rec.findings),
                        json.dumps(rec.proposed_adjustments),
                        rec.confidence_note,
                        rec.created_at,
                    ),
                )
            conn.commit()
        return rec

    def get_latest_recommendation(self, channel_id: str) -> StrategyRecommendation | None:
        recs = self.list_strategy_recommendations(channel_id)
        return recs[0] if recs else None

    def list_strategy_recommendations(self, channel_id: str) -> list[StrategyRecommendation]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, channel_id, cycle_label, findings_json,
                           proposed_adjustments_json, confidence_note, created_at
                    FROM strategy_recommendations
                    WHERE channel_id = %s
                    ORDER BY created_at DESC;
                    """,
                    (channel_id,),
                )
                rows = cur.fetchall()
        return [
            StrategyRecommendation(
                id=r[0],
                channel_id=r[1],
                cycle_label=r[2],
                findings=r[3] if isinstance(r[3], dict) else json.loads(r[3]),
                proposed_adjustments=r[4] if isinstance(r[4], dict) else json.loads(r[4]),
                confidence_note=r[5],
                created_at=r[6],
            )
            for r in rows
        ]

    def upsert_strategy_embedding(self, *, strategy_id: str, embedding: list[float]) -> None:
        vec = _vector_literal(embedding)
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE strategies SET embedding = %s::vector WHERE strategy_id = %s;",
                    (vec, strategy_id),
                )
            conn.commit()

    def search_similar_strategies(
        self,
        embedding: list[float],
        *,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        vec = _vector_literal(embedding)
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT strategy_id, working_title, 1 - (embedding <=> %s::vector) AS similarity
                    FROM strategies
                    WHERE embedding IS NOT NULL
                    ORDER BY embedding <=> %s::vector ASC
                    LIMIT %s;
                    """,
                    (vec, vec, limit),
                )
                rows = cur.fetchall()
        return [
            {"strategy_id": r[0], "working_title": r[1], "similarity": float(r[2])}
            for r in rows
        ]
