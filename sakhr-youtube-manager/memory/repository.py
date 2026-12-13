"""SQLite-backed repository for intelligence, encrypted tokens, quotas, publishing, and learning."""

from __future__ import annotations

import json
import math
import os
import sqlite3
import tempfile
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
    utc_now,
)
from memory.base import AbstractManagerRepository
from memory.sqlite_migrations import apply_manager_migrations


def atomic_write_text(target_path: Path | str, content: str, encoding: str = "utf-8") -> Path:
    """Atomically write text content via a same-directory temp file and os.replace."""
    path = Path(target_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return path


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class ManagerRepository(AbstractManagerRepository):
    """Stores YouTube manager artifacts, encrypted credentials, quotas, and analytics in SQLite."""

    def __init__(self, storage_dir: Path | str, db_path: Path | str | None = None) -> None:
        self.storage_dir = Path(storage_dir)
        self.trends_dir = self.storage_dir / "trends"
        self.strategies_dir = self.storage_dir / "strategies"
        self.approvals_dir = self.storage_dir / "approvals"
        for d in (self.storage_dir, self.trends_dir, self.strategies_dir, self.approvals_dir):
            d.mkdir(parents=True, exist_ok=True)

        self.db_path = Path(db_path) if db_path is not None else (self.storage_dir / "manager.db")
        with self._connect() as conn:
            apply_manager_migrations(conn)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def get_schema_version(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
            return int(row[0]) if row else 0

    def save_trend_report(self, report: TrendReport) -> Path:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO trend_reports (report_id, seed_domain, report_json, generated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(report_id) DO UPDATE SET report_json = excluded.report_json
                """,
                (
                    report.report_id,
                    report.seed_domain,
                    report.model_dump_json(),
                    report.generated_at.isoformat(),
                ),
            )
            conn.commit()
        path = self.trends_dir / f"{report.report_id}.json"
        path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        return path

    def list_trend_reports(self) -> list[TrendReport]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT report_json FROM trend_reports ORDER BY generated_at DESC"
            ).fetchall()
            return [TrendReport.model_validate_json(r["report_json"]) for r in rows]

    def save_strategy(self, brief: ContentStrategyBrief) -> Path:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO strategies (
                    strategy_id, working_title, target_format, brief_json, generated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(strategy_id) DO UPDATE SET brief_json = excluded.brief_json
                """,
                (
                    brief.strategy_id,
                    brief.working_title,
                    brief.target_format.value,
                    brief.model_dump_json(),
                    brief.generated_at.isoformat(),
                ),
            )
            conn.commit()
        path = self.strategies_dir / f"{brief.strategy_id}.json"
        path.write_text(brief.model_dump_json(indent=2), encoding="utf-8")
        return path

    def get_strategy(self, strategy_id: str) -> ContentStrategyBrief | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT brief_json FROM strategies WHERE strategy_id = ?",
                (strategy_id,),
            ).fetchone()
            if row is None:
                return None
            return ContentStrategyBrief.model_validate_json(row["brief_json"])

    def save_approval(self, approval: ApprovalRequest) -> Path:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approvals (
                    approval_id, job_id, stage, status, reviewer,
                    approval_json, created_at, decided_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(approval_id) DO UPDATE SET
                    status = excluded.status,
                    reviewer = excluded.reviewer,
                    approval_json = excluded.approval_json,
                    decided_at = excluded.decided_at
                """,
                (
                    approval.approval_id,
                    approval.job_id,
                    approval.stage,
                    approval.status.value,
                    approval.reviewer,
                    approval.model_dump_json(),
                    approval.created_at.isoformat(),
                    approval.decided_at.isoformat() if approval.decided_at else None,
                ),
            )
            conn.commit()
        path = self.approvals_dir / f"{approval.approval_id}.json"
        path.write_text(approval.model_dump_json(indent=2), encoding="utf-8")
        return path

    def get_approval(self, approval_id: str) -> ApprovalRequest | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT approval_json FROM approvals WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
            if row is None:
                return None
            return ApprovalRequest.model_validate_json(row["approval_json"])

    def save_dispatch_record(
        self,
        dispatch_id: str,
        strategy_id: str,
        studio_bundle_job_id: str,
        idempotency_key: str,
        state: str,
        payload: dict[str, Any],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO production_dispatches (
                    dispatch_id, strategy_id, studio_bundle_job_id,
                    idempotency_key, state, payload_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(dispatch_id) DO UPDATE SET
                    state = excluded.state,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    dispatch_id,
                    strategy_id,
                    studio_bundle_job_id,
                    idempotency_key,
                    state,
                    json.dumps(payload),
                    utc_now().isoformat(),
                ),
            )
            conn.commit()

    def get_dispatch_by_job_id(self, studio_bundle_job_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM production_dispatches WHERE studio_bundle_job_id = ?",
                (studio_bundle_job_id,),
            ).fetchone()
            return json.loads(row["payload_json"]) if row else None

    def save_channel(self, channel: ChannelRecord) -> ChannelRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO channels (
                    channel_id, title, handle, default_privacy,
                    live_publish_allowed, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    title = excluded.title,
                    handle = excluded.handle,
                    default_privacy = excluded.default_privacy,
                    live_publish_allowed = excluded.live_publish_allowed,
                    status = excluded.status
                """,
                (
                    channel.channel_id,
                    channel.title,
                    channel.handle,
                    channel.default_privacy,
                    1 if channel.live_publish_allowed else 0,
                    channel.status,
                    channel.created_at.isoformat(),
                ),
            )
            conn.commit()
        return channel

    def get_channel(self, channel_id: str) -> ChannelRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM channels WHERE channel_id = ?",
                (channel_id,),
            ).fetchone()
            if row is None:
                return None
            return ChannelRecord(
                channel_id=row["channel_id"],
                title=row["title"],
                handle=row["handle"],
                default_privacy=row["default_privacy"],
                live_publish_allowed=bool(row["live_publish_allowed"]),
                status=row["status"],
                created_at=row["created_at"],
            )

    def save_oauth_tokens(self, token_record: OAuthTokenRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO oauth_tokens (
                    channel_id, encrypted_access_token, encrypted_refresh_token,
                    scopes_json, expires_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    encrypted_access_token = excluded.encrypted_access_token,
                    encrypted_refresh_token = excluded.encrypted_refresh_token,
                    scopes_json = excluded.scopes_json,
                    expires_at = excluded.expires_at,
                    updated_at = excluded.updated_at
                """,
                (
                    token_record.channel_id,
                    token_record.encrypted_access_token,
                    token_record.encrypted_refresh_token,
                    json.dumps(token_record.scopes),
                    token_record.expires_at.isoformat(),
                    token_record.updated_at.isoformat(),
                ),
            )
            conn.commit()

    def get_oauth_tokens(self, channel_id: str) -> OAuthTokenRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM oauth_tokens WHERE channel_id = ?",
                (channel_id,),
            ).fetchone()
            if row is None:
                return None
            return OAuthTokenRecord(
                channel_id=row["channel_id"],
                encrypted_access_token=row["encrypted_access_token"],
                encrypted_refresh_token=row["encrypted_refresh_token"],
                scopes=json.loads(row["scopes_json"]),
                expires_at=row["expires_at"],
                updated_at=row["updated_at"],
            )

    def get_quota_bucket(self, usage_date: str, bucket_name: str) -> QuotaBucketState | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM quota_ledger WHERE usage_date = ? AND bucket_name = ?",
                (usage_date, bucket_name),
            ).fetchone()
            if row is None:
                return None
            return QuotaBucketState(
                usage_date=row["usage_date"],
                bucket_name=row["bucket_name"],
                units_used=int(row["units_used"]),
                daily_limit=int(row["daily_limit"]),
            )

    def list_quota_buckets(self, usage_date: str) -> list[QuotaBucketState]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM quota_ledger WHERE usage_date = ? ORDER BY bucket_name ASC",
                (usage_date,),
            ).fetchall()
            return [
                QuotaBucketState(
                    usage_date=r["usage_date"],
                    bucket_name=r["bucket_name"],
                    units_used=int(r["units_used"]),
                    daily_limit=int(r["daily_limit"]),
                )
                for r in rows
            ]

    def upsert_quota_bucket(self, bucket: QuotaBucketState) -> QuotaBucketState:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO quota_ledger (usage_date, bucket_name, units_used, daily_limit)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(usage_date, bucket_name) DO UPDATE SET
                    units_used = excluded.units_used,
                    daily_limit = excluded.daily_limit
                """,
                (bucket.usage_date, bucket.bucket_name, bucket.units_used, bucket.daily_limit),
            )
            conn.commit()
        return bucket

    def save_publishing_record(self, record: PublishingRecord) -> PublishingRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO publishing_records (
                    id, channel_id, bundle_id, youtube_video_id, title,
                    description, tags_json, privacy_status, scheduled_publish_at,
                    approval_id, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    youtube_video_id = excluded.youtube_video_id,
                    title = excluded.title,
                    description = excluded.description,
                    tags_json = excluded.tags_json,
                    privacy_status = excluded.privacy_status,
                    scheduled_publish_at = excluded.scheduled_publish_at,
                    approval_id = excluded.approval_id,
                    status = excluded.status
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
                    record.scheduled_publish_at.isoformat() if record.scheduled_publish_at else None,
                    record.approval_id,
                    record.status,
                    record.created_at.isoformat(),
                ),
            )
            conn.commit()
        return record

    def _row_to_publishing(self, row: sqlite3.Row) -> PublishingRecord:
        return PublishingRecord(
            id=row["id"],
            channel_id=row["channel_id"],
            bundle_id=row["bundle_id"],
            youtube_video_id=row["youtube_video_id"],
            title=row["title"],
            description=row["description"],
            tags=json.loads(row["tags_json"]),
            privacy_status=row["privacy_status"],
            scheduled_publish_at=row["scheduled_publish_at"],
            approval_id=row["approval_id"],
            status=row["status"],
            created_at=row["created_at"],
        )

    def get_publishing_record(self, record_id: str) -> PublishingRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM publishing_records WHERE id = ?",
                (record_id,),
            ).fetchone()
            return self._row_to_publishing(row) if row else None

    def list_publishing_records(self, channel_id: str) -> list[PublishingRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM publishing_records WHERE channel_id = ? ORDER BY created_at DESC",
                (channel_id,),
            ).fetchall()
            return [self._row_to_publishing(r) for r in rows]

    def save_analytics_snapshot(self, snapshot: AnalyticsSnapshot) -> AnalyticsSnapshot:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO analytics_snapshots (
                    id, channel_id, youtube_video_id, snapshot_date, views,
                    watch_time_minutes, average_view_duration_sec, impressions,
                    ctr, likes, comments_count, is_external_competitor, unavailable_metrics_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    views = excluded.views,
                    watch_time_minutes = excluded.watch_time_minutes,
                    average_view_duration_sec = excluded.average_view_duration_sec,
                    impressions = excluded.impressions,
                    ctr = excluded.ctr,
                    likes = excluded.likes,
                    comments_count = excluded.comments_count,
                    unavailable_metrics_json = excluded.unavailable_metrics_json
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
                    1 if snapshot.is_external_competitor else 0,
                    json.dumps(snapshot.unavailable_metrics),
                ),
            )
            conn.commit()
        return snapshot

    def list_analytics_snapshots(self, channel_id: str) -> list[AnalyticsSnapshot]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM analytics_snapshots WHERE channel_id = ? ORDER BY snapshot_date ASC",
                (channel_id,),
            ).fetchall()
            return [
                AnalyticsSnapshot(
                    id=r["id"],
                    channel_id=r["channel_id"],
                    youtube_video_id=r["youtube_video_id"],
                    snapshot_date=r["snapshot_date"],
                    views=int(r["views"]),
                    watch_time_minutes=float(r["watch_time_minutes"]),
                    average_view_duration_sec=float(r["average_view_duration_sec"]),
                    impressions=int(r["impressions"]) if r["impressions"] is not None else None,
                    ctr=float(r["ctr"]) if r["ctr"] is not None else None,
                    likes=int(r["likes"]),
                    comments_count=int(r["comments_count"]),
                    is_external_competitor=bool(r["is_external_competitor"]),
                    unavailable_metrics=json.loads(r["unavailable_metrics_json"]),
                )
                for r in rows
            ]

    def save_strategy_recommendation(self, rec: StrategyRecommendation) -> StrategyRecommendation:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO strategy_recommendations (
                    id, channel_id, cycle_label, findings_json,
                    proposed_adjustments_json, confidence_note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id,
                    rec.channel_id,
                    rec.cycle_label,
                    json.dumps(rec.findings),
                    json.dumps(rec.proposed_adjustments),
                    rec.confidence_note,
                    rec.created_at.isoformat(),
                ),
            )
            conn.commit()
        return rec

    def get_latest_recommendation(self, channel_id: str) -> StrategyRecommendation | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM strategy_recommendations
                WHERE channel_id = ?
                ORDER BY created_at DESC, rowid DESC
                LIMIT 1
                """,
                (channel_id,),
            ).fetchone()
            if row is None:
                return None
            return StrategyRecommendation(
                id=row["id"],
                channel_id=row["channel_id"],
                cycle_label=row["cycle_label"],
                findings=json.loads(row["findings_json"]),
                proposed_adjustments=json.loads(row["proposed_adjustments_json"]),
                confidence_note=row["confidence_note"],
                created_at=row["created_at"],
            )

    def list_channels(self) -> list[ChannelRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM channels ORDER BY created_at DESC"
            ).fetchall()
            return [
                ChannelRecord(
                    channel_id=r["channel_id"],
                    title=r["title"],
                    handle=r["handle"],
                    default_privacy=r["default_privacy"],
                    live_publish_allowed=bool(r["live_publish_allowed"]),
                    status=r["status"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def list_strategies(self) -> list[ContentStrategyBrief]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT brief_json FROM strategies ORDER BY generated_at DESC"
            ).fetchall()
            return [ContentStrategyBrief.model_validate_json(r["brief_json"]) for r in rows]

    def list_strategy_recommendations(self, channel_id: str) -> list[StrategyRecommendation]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM strategy_recommendations
                WHERE channel_id = ?
                ORDER BY created_at DESC, rowid DESC
                """,
                (channel_id,),
            ).fetchall()
            return [
                StrategyRecommendation(
                    id=r["id"],
                    channel_id=r["channel_id"],
                    cycle_label=r["cycle_label"],
                    findings=json.loads(r["findings_json"]),
                    proposed_adjustments=json.loads(r["proposed_adjustments_json"]),
                    confidence_note=r["confidence_note"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def upsert_strategy_embedding(
        self,
        *,
        strategy_id: str,
        embedding: list[float],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE strategies SET embedding_json = ? WHERE strategy_id = ?",
                (json.dumps(embedding), strategy_id),
            )
            conn.commit()

    def search_similar_strategies(
        self,
        embedding: list[float],
        *,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT strategy_id, working_title, embedding_json FROM strategies WHERE embedding_json IS NOT NULL"
            ).fetchall()
        scored = [
            {
                "strategy_id": r["strategy_id"],
                "working_title": r["working_title"],
                "similarity": round(_cosine_similarity(embedding, json.loads(r["embedding_json"])), 6),
            }
            for r in rows
        ]
        scored.sort(key=lambda item: item["similarity"], reverse=True)
        return scored[:limit]
