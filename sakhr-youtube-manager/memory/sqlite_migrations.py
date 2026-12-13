"""Versioned SQLite schema migrations for sakhr-youtube-manager."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

MigrationFn = Callable[[sqlite3.Connection], None]


def _migration_001_manager_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS trend_reports (
            report_id TEXT PRIMARY KEY,
            seed_domain TEXT NOT NULL,
            report_json TEXT NOT NULL,
            generated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS strategies (
            strategy_id TEXT PRIMARY KEY,
            working_title TEXT NOT NULL,
            target_format TEXT NOT NULL,
            brief_json TEXT NOT NULL,
            generated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS approvals (
            approval_id TEXT PRIMARY KEY,
            job_id TEXT NOT NULL,
            stage TEXT NOT NULL,
            status TEXT NOT NULL,
            reviewer TEXT,
            approval_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            decided_at TEXT
        );

        CREATE TABLE IF NOT EXISTS agent_runs (
            run_id TEXT PRIMARY KEY,
            agent_name TEXT NOT NULL,
            stage TEXT NOT NULL,
            status TEXT NOT NULL,
            summary TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS production_dispatches (
            dispatch_id TEXT PRIMARY KEY,
            strategy_id TEXT NOT NULL,
            studio_bundle_job_id TEXT NOT NULL,
            idempotency_key TEXT NOT NULL UNIQUE,
            state TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )


def _migration_002_milestone3_youtube_ops(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS channels (
            channel_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            handle TEXT NOT NULL,
            default_privacy TEXT NOT NULL,
            live_publish_allowed INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS oauth_tokens (
            channel_id TEXT PRIMARY KEY,
            encrypted_access_token TEXT NOT NULL,
            encrypted_refresh_token TEXT NOT NULL,
            scopes_json TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (channel_id) REFERENCES channels(channel_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS quota_ledger (
            usage_date TEXT NOT NULL,
            bucket_name TEXT NOT NULL,
            units_used INTEGER NOT NULL DEFAULT 0,
            daily_limit INTEGER NOT NULL,
            PRIMARY KEY (usage_date, bucket_name)
        );

        CREATE TABLE IF NOT EXISTS publishing_records (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            bundle_id TEXT NOT NULL,
            youtube_video_id TEXT,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            tags_json TEXT NOT NULL,
            privacy_status TEXT NOT NULL,
            scheduled_publish_at TEXT,
            approval_id TEXT,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (channel_id) REFERENCES channels(channel_id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_publishing_channel ON publishing_records(channel_id, created_at);

        CREATE TABLE IF NOT EXISTS analytics_snapshots (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            youtube_video_id TEXT NOT NULL,
            snapshot_date TEXT NOT NULL,
            views INTEGER NOT NULL,
            watch_time_minutes REAL NOT NULL,
            average_view_duration_sec REAL NOT NULL,
            impressions INTEGER,
            ctr REAL,
            likes INTEGER NOT NULL,
            comments_count INTEGER NOT NULL,
            is_external_competitor INTEGER NOT NULL DEFAULT 0,
            unavailable_metrics_json TEXT NOT NULL DEFAULT '[]'
        );
        CREATE INDEX IF NOT EXISTS idx_analytics_channel_video
            ON analytics_snapshots(channel_id, youtube_video_id, snapshot_date);

        CREATE TABLE IF NOT EXISTS strategy_recommendations (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            cycle_label TEXT NOT NULL,
            findings_json TEXT NOT NULL,
            proposed_adjustments_json TEXT NOT NULL,
            confidence_note TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_recommendations_channel
            ON strategy_recommendations(channel_id, created_at);
        """
    )


def _migration_003_hot_indexes_and_embeddings(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        ALTER TABLE strategies ADD COLUMN embedding_json TEXT;
        CREATE INDEX IF NOT EXISTS idx_publishing_status_created
            ON publishing_records(channel_id, status, created_at);
        CREATE INDEX IF NOT EXISTS idx_quota_ledger_date ON quota_ledger(usage_date);
        CREATE INDEX IF NOT EXISTS idx_approvals_job_status ON approvals(job_id, status);
        """
    )


MIGRATIONS: list[tuple[int, str, MigrationFn]] = [
    (1, "001_initial_manager_schema", _migration_001_manager_schema),
    (2, "002_milestone3_youtube_ops", _migration_002_milestone3_youtube_ops),
    (3, "003_hot_indexes_and_embeddings", _migration_003_hot_indexes_and_embeddings),
]


def apply_manager_migrations(conn: sqlite3.Connection) -> int:
    """Apply pending SQLite migrations idempotently."""
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    applied = {
        row[0]
        for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    count = 0
    for version, name, fn in MIGRATIONS:
        if version in applied:
            continue
        fn(conn)
        conn.execute(
            "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
            (version, name),
        )
        count += 1
    conn.commit()
    return count
