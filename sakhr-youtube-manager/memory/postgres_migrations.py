"""Idempotent PostgreSQL + pgvector schema migrations for sakhr-youtube-manager."""

from __future__ import annotations

from typing import Any

PG_MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "001_initial_manager_pgvector_schema",
        """
        CREATE EXTENSION IF NOT EXISTS vector;

        CREATE TABLE IF NOT EXISTS trend_reports (
            report_id TEXT PRIMARY KEY,
            seed_domain TEXT NOT NULL,
            report_json JSONB NOT NULL,
            generated_at TIMESTAMPTZ NOT NULL
        );

        CREATE TABLE IF NOT EXISTS strategies (
            strategy_id TEXT PRIMARY KEY,
            working_title TEXT NOT NULL,
            target_format TEXT NOT NULL,
            brief_json JSONB NOT NULL,
            embedding vector(1536),
            generated_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pg_strategies_generated ON strategies(generated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_pg_strategies_embedding_hnsw
            ON strategies USING hnsw (embedding vector_cosine_ops);

        CREATE TABLE IF NOT EXISTS approvals (
            approval_id TEXT PRIMARY KEY,
            job_id TEXT NOT NULL,
            stage TEXT NOT NULL,
            status TEXT NOT NULL,
            reviewer TEXT,
            approval_json JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            decided_at TIMESTAMPTZ
        );
        CREATE INDEX IF NOT EXISTS idx_pg_ym_approvals_job_status ON approvals(job_id, status);

        CREATE TABLE IF NOT EXISTS agent_runs (
            run_id TEXT PRIMARY KEY,
            agent_name TEXT NOT NULL,
            stage TEXT NOT NULL,
            status TEXT NOT NULL,
            summary TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL
        );

        CREATE TABLE IF NOT EXISTS production_dispatches (
            dispatch_id TEXT PRIMARY KEY,
            strategy_id TEXT NOT NULL,
            studio_bundle_job_id TEXT NOT NULL,
            idempotency_key TEXT NOT NULL UNIQUE,
            state TEXT NOT NULL,
            payload_json JSONB NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        );

        CREATE TABLE IF NOT EXISTS channels (
            channel_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            handle TEXT NOT NULL,
            default_privacy TEXT NOT NULL,
            live_publish_allowed BOOLEAN NOT NULL DEFAULT FALSE,
            status TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL
        );

        CREATE TABLE IF NOT EXISTS oauth_tokens (
            channel_id TEXT PRIMARY KEY REFERENCES channels(channel_id) ON DELETE CASCADE,
            encrypted_access_token TEXT NOT NULL,
            encrypted_refresh_token TEXT NOT NULL,
            scopes_json JSONB NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quota_ledger (
            usage_date TEXT NOT NULL,
            bucket_name TEXT NOT NULL,
            units_used INTEGER NOT NULL DEFAULT 0,
            daily_limit INTEGER NOT NULL,
            PRIMARY KEY (usage_date, bucket_name)
        );
        CREATE INDEX IF NOT EXISTS idx_pg_ym_quota_date ON quota_ledger(usage_date);

        CREATE TABLE IF NOT EXISTS publishing_records (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL REFERENCES channels(channel_id) ON DELETE CASCADE,
            bundle_id TEXT NOT NULL,
            youtube_video_id TEXT,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            tags_json JSONB NOT NULL,
            privacy_status TEXT NOT NULL,
            scheduled_publish_at TIMESTAMPTZ,
            approval_id TEXT,
            status TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pg_ym_pub_channel_status_created
            ON publishing_records(channel_id, status, created_at DESC);

        CREATE TABLE IF NOT EXISTS analytics_snapshots (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            youtube_video_id TEXT NOT NULL,
            snapshot_date TEXT NOT NULL,
            views INTEGER NOT NULL,
            watch_time_minutes DOUBLE PRECISION NOT NULL,
            average_view_duration_sec DOUBLE PRECISION NOT NULL,
            impressions INTEGER,
            ctr DOUBLE PRECISION,
            likes INTEGER NOT NULL,
            comments_count INTEGER NOT NULL,
            is_external_competitor BOOLEAN NOT NULL DEFAULT FALSE,
            unavailable_metrics_json JSONB NOT NULL DEFAULT '[]'::jsonb
        );
        CREATE INDEX IF NOT EXISTS idx_pg_ym_analytics_channel_video
            ON analytics_snapshots(channel_id, youtube_video_id, snapshot_date);

        CREATE TABLE IF NOT EXISTS strategy_recommendations (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            cycle_label TEXT NOT NULL,
            findings_json JSONB NOT NULL,
            proposed_adjustments_json JSONB NOT NULL,
            confidence_note TEXT NOT NULL,
            embedding vector(1536),
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pg_ym_recs_channel_created
            ON strategy_recommendations(channel_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_pg_ym_recs_embedding_hnsw
            ON strategy_recommendations USING hnsw (embedding vector_cosine_ops);
        """,
    ),
]


def apply_manager_postgres_migrations(conn: Any) -> int:
    """Apply PostgreSQL + pgvector DDL migrations idempotently."""
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute("SELECT version FROM schema_migrations;")
        applied = {int(row[0]) for row in cur.fetchall()}

        count = 0
        for version, name, ddl in PG_MIGRATIONS:
            if version in applied:
                continue
            cur.execute(ddl)
            cur.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (%s, %s);",
                (version, name),
            )
            count += 1
    conn.commit()
    return count
