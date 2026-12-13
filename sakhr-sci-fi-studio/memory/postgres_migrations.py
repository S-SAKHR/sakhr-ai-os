"""Idempotent PostgreSQL + pgvector schema migrations for sakhr-sci-fi-studio."""

from __future__ import annotations

from typing import Any

PG_MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "001_initial_studio_pgvector_schema",
        """
        CREATE EXTENSION IF NOT EXISTS vector;

        CREATE TABLE IF NOT EXISTS projects (
            project_id TEXT PRIMARY KEY,
            schema_version TEXT NOT NULL,
            title TEXT NOT NULL,
            logline TEXT NOT NULL,
            target_format TEXT NOT NULL,
            target_duration_seconds INTEGER NOT NULL,
            manifest_json JSONB NOT NULL,
            research_json JSONB NOT NULL,
            scene_db_json JSONB NOT NULL,
            embedding vector(1536),
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pg_projects_created ON projects(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_pg_projects_embedding_hnsw
            ON projects USING hnsw (embedding vector_cosine_ops);

        CREATE TABLE IF NOT EXISTS characters (
            character_id TEXT NOT NULL,
            project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            role TEXT NOT NULL,
            spec_json JSONB NOT NULL,
            embedding vector(1536),
            PRIMARY KEY (project_id, character_id)
        );
        CREATE INDEX IF NOT EXISTS idx_pg_characters_embedding_hnsw
            ON characters USING hnsw (embedding vector_cosine_ops);

        CREATE TABLE IF NOT EXISTS environments (
            environment_id TEXT NOT NULL,
            project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            setting_type TEXT NOT NULL,
            spec_json JSONB NOT NULL,
            embedding vector(1536),
            PRIMARY KEY (project_id, environment_id)
        );
        CREATE INDEX IF NOT EXISTS idx_pg_environments_embedding_hnsw
            ON environments USING hnsw (embedding vector_cosine_ops);

        CREATE TABLE IF NOT EXISTS scenes (
            scene_id TEXT NOT NULL,
            project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
            scene_number INTEGER NOT NULL,
            environment_id TEXT NOT NULL,
            title TEXT NOT NULL,
            spec_json JSONB NOT NULL,
            PRIMARY KEY (project_id, scene_id)
        );

        CREATE TABLE IF NOT EXISTS shots (
            shot_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            scene_id TEXT NOT NULL,
            shot_number INTEGER NOT NULL,
            shot_type TEXT NOT NULL,
            duration_seconds DOUBLE PRECISION NOT NULL,
            spec_json JSONB NOT NULL,
            PRIMARY KEY (project_id, shot_id),
            FOREIGN KEY (project_id, scene_id) REFERENCES scenes(project_id, scene_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS assets (
            asset_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            scene_id TEXT,
            shot_id TEXT,
            asset_type TEXT NOT NULL,
            file_path TEXT NOT NULL,
            sha256_hash TEXT NOT NULL,
            duration_seconds DOUBLE PRECISION,
            license_tag TEXT NOT NULL,
            model_id TEXT,
            metadata_json JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pg_assets_project ON assets(project_id, asset_type);

        CREATE TABLE IF NOT EXISTS jobs (
            job_id TEXT PRIMARY KEY,
            idempotency_key TEXT NOT NULL UNIQUE,
            project_id TEXT,
            state TEXT NOT NULL,
            status_json JSONB NOT NULL,
            request_json JSONB,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pg_jobs_state_created ON jobs(state, created_at DESC);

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
        CREATE INDEX IF NOT EXISTS idx_pg_approvals_job ON approvals(job_id);
        CREATE INDEX IF NOT EXISTS idx_pg_approvals_status_created ON approvals(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS agent_runs (
            run_id TEXT PRIMARY KEY,
            job_id TEXT,
            project_id TEXT,
            agent_name TEXT NOT NULL,
            stage TEXT NOT NULL,
            status TEXT NOT NULL,
            model_id TEXT,
            duration_ms INTEGER NOT NULL,
            summary TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pg_agent_runs_project ON agent_runs(project_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS model_quota_usage (
            model_id TEXT NOT NULL,
            usage_date TEXT NOT NULL,
            request_count INTEGER NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (model_id, usage_date)
        );
        CREATE INDEX IF NOT EXISTS idx_pg_model_quota_date ON model_quota_usage(usage_date);

        CREATE TABLE IF NOT EXISTS bundle_jobs (
            bundle_job_id TEXT PRIMARY KEY,
            idempotency_key TEXT NOT NULL UNIQUE,
            project_id TEXT,
            state TEXT NOT NULL,
            status_json JSONB NOT NULL,
            request_json JSONB,
            created_at TIMESTAMPTZ NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pg_bundle_jobs_state_created ON bundle_jobs(state, created_at DESC);

        CREATE TABLE IF NOT EXISTS code_patch_proposals (
            proposal_id TEXT PRIMARY KEY,
            target_path TEXT NOT NULL,
            proposal_hash TEXT NOT NULL,
            approval_id TEXT,
            status TEXT NOT NULL,
            proposal_json JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pg_proposals_status ON code_patch_proposals(status, created_at DESC);
        """,
    ),
]


def apply_studio_postgres_migrations(conn: Any) -> int:
    """Apply PostgreSQL + pgvector DDL migrations idempotently via parameterized SQL."""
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

        applied_count = 0
        for version, name, ddl in PG_MIGRATIONS:
            if version in applied:
                continue
            cur.execute(ddl)
            cur.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (%s, %s);",
                (version, name),
            )
            applied_count += 1
    conn.commit()
    return applied_count


PG_OS_EXTENSION_DDL = """
CREATE TABLE IF NOT EXISTS media_assets (
    asset_id TEXT PRIMARY KEY,
    project_id TEXT,
    title TEXT NOT NULL,
    folder TEXT NOT NULL DEFAULT 'general',
    tags_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    media_type TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    storage_provider TEXT NOT NULL DEFAULT 'local',
    storage_key TEXT NOT NULL,
    size_bytes BIGINT NOT NULL DEFAULT 0,
    sha256_hash TEXT,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pg_media_assets_folder_type ON media_assets(folder, media_type);
CREATE INDEX IF NOT EXISTS idx_pg_media_assets_created ON media_assets(created_at DESC);

CREATE TABLE IF NOT EXISTS design_profiles (
    profile_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    theme_mode TEXT NOT NULL,
    profile_json JSONB NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS research_items (
    item_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    url TEXT NOT NULL,
    item_json JSONB NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL,
    UNIQUE(source, external_id)
);
CREATE INDEX IF NOT EXISTS idx_pg_research_fetched ON research_items(fetched_at DESC);

CREATE TABLE IF NOT EXISTS workflow_definitions (
    workflow_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    definition_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pg_workflows_updated ON workflow_definitions(updated_at DESC);

CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL REFERENCES workflow_definitions(workflow_id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    run_json JSONB NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_pg_workflow_runs_wf_started ON workflow_runs(workflow_id, started_at DESC);

CREATE TABLE IF NOT EXISTS workflow_step_logs (
    log_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES workflow_runs(run_id) ON DELETE CASCADE,
    workflow_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    status TEXT NOT NULL,
    log_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pg_workflow_step_logs_run ON workflow_step_logs(run_id, created_at ASC);

CREATE TABLE IF NOT EXISTS operator_users (
    username TEXT PRIMARY KEY,
    role TEXT NOT NULL DEFAULT 'operator',
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
"""


def apply_studio_postgres_os_extensions(conn: Any) -> None:
    """Apply idempotent PostgreSQL DDL for Cloud OS Media, Design, Research, and Workflows."""
    with conn.cursor() as cur:
        cur.execute(PG_OS_EXTENSION_DDL)
    conn.commit()
