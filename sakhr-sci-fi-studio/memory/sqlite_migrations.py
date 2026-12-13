"""Versioned SQLite schema migrations for sakhr-sci-fi-studio."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

MigrationFn = Callable[[sqlite3.Connection], None]


def _migration_001_initial_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS projects (
            project_id TEXT PRIMARY KEY,
            schema_version TEXT NOT NULL,
            title TEXT NOT NULL,
            logline TEXT NOT NULL,
            target_format TEXT NOT NULL,
            target_duration_seconds INTEGER NOT NULL,
            manifest_json TEXT NOT NULL,
            research_json TEXT NOT NULL,
            scene_db_json TEXT NOT NULL,
            embedding_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS characters (
            character_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            name TEXT NOT NULL,
            role TEXT NOT NULL,
            spec_json TEXT NOT NULL,
            embedding_json TEXT,
            PRIMARY KEY (project_id, character_id),
            FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS environments (
            environment_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            name TEXT NOT NULL,
            setting_type TEXT NOT NULL,
            spec_json TEXT NOT NULL,
            embedding_json TEXT,
            PRIMARY KEY (project_id, environment_id),
            FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS scenes (
            scene_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            scene_number INTEGER NOT NULL,
            environment_id TEXT NOT NULL,
            title TEXT NOT NULL,
            spec_json TEXT NOT NULL,
            PRIMARY KEY (project_id, scene_id),
            FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS shots (
            shot_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            scene_id TEXT NOT NULL,
            shot_number INTEGER NOT NULL,
            shot_type TEXT NOT NULL,
            duration_seconds REAL NOT NULL,
            spec_json TEXT NOT NULL,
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
            duration_seconds REAL,
            license_tag TEXT NOT NULL,
            model_id TEXT,
            metadata_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_assets_project ON assets(project_id, asset_type);

        CREATE TABLE IF NOT EXISTS jobs (
            job_id TEXT PRIMARY KEY,
            idempotency_key TEXT NOT NULL UNIQUE,
            project_id TEXT,
            state TEXT NOT NULL,
            status_json TEXT NOT NULL,
            request_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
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
        CREATE INDEX IF NOT EXISTS idx_approvals_job ON approvals(job_id);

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
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_agent_runs_project ON agent_runs(project_id);

        CREATE TABLE IF NOT EXISTS model_quota_usage (
            model_id TEXT NOT NULL,
            usage_date TEXT NOT NULL,
            request_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (model_id, usage_date)
        );

        CREATE TABLE IF NOT EXISTS bundle_jobs (
            bundle_job_id TEXT PRIMARY KEY,
            idempotency_key TEXT NOT NULL UNIQUE,
            project_id TEXT,
            state TEXT NOT NULL,
            status_json TEXT NOT NULL,
            request_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )


def _migration_002_hot_indexes_and_proposals(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_jobs_state_created ON jobs(state, created_at);
        CREATE INDEX IF NOT EXISTS idx_bundle_jobs_state_created ON bundle_jobs(state, created_at);
        CREATE INDEX IF NOT EXISTS idx_approvals_status_created ON approvals(status, created_at);
        CREATE INDEX IF NOT EXISTS idx_quota_usage_date ON model_quota_usage(usage_date);

        CREATE TABLE IF NOT EXISTS code_patch_proposals (
            proposal_id TEXT PRIMARY KEY,
            target_path TEXT NOT NULL,
            proposal_hash TEXT NOT NULL,
            approval_id TEXT,
            status TEXT NOT NULL,
            proposal_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_proposals_status ON code_patch_proposals(status, created_at);
        """
    )


MIGRATIONS: list[tuple[int, str, MigrationFn]] = [
    (1, "001_initial_studio_schema", _migration_001_initial_schema),
    (2, "002_hot_indexes_and_proposals", _migration_002_hot_indexes_and_proposals),
]


def apply_studio_migrations(conn: sqlite3.Connection) -> int:
    """Apply all pending SQLite schema migrations safely and idempotently."""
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
    applied_count = 0
    for version, name, migration_fn in MIGRATIONS:
        if version in applied:
            continue
        migration_fn(conn)
        conn.execute(
            "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
            (version, name),
        )
        applied_count += 1
    conn.commit()
    return applied_count


def apply_studio_os_extensions(conn: sqlite3.Connection) -> None:
    """Apply idempotent SQLite tables for Cloud OS Media Library, Design, Research, and Workflows."""
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS media_assets (
            asset_id TEXT PRIMARY KEY,
            project_id TEXT,
            title TEXT NOT NULL,
            folder TEXT NOT NULL DEFAULT 'general',
            tags_json TEXT NOT NULL DEFAULT '[]',
            media_type TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            storage_provider TEXT NOT NULL DEFAULT 'local',
            storage_key TEXT NOT NULL,
            size_bytes INTEGER NOT NULL DEFAULT 0,
            sha256_hash TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_media_assets_folder_type ON media_assets(folder, media_type);
        CREATE INDEX IF NOT EXISTS idx_media_assets_created ON media_assets(created_at DESC);

        CREATE TABLE IF NOT EXISTS design_profiles (
            profile_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            theme_mode TEXT NOT NULL,
            profile_json TEXT NOT NULL,
            updated_by TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS research_items (
            item_id TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            external_id TEXT NOT NULL,
            title TEXT NOT NULL,
            summary TEXT NOT NULL,
            url TEXT NOT NULL,
            item_json TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            UNIQUE(source, external_id)
        );
        CREATE INDEX IF NOT EXISTS idx_research_fetched ON research_items(fetched_at DESC);

        CREATE TABLE IF NOT EXISTS workflow_definitions (
            workflow_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            definition_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_workflows_updated ON workflow_definitions(updated_at DESC);

        CREATE TABLE IF NOT EXISTS workflow_runs (
            run_id TEXT PRIMARY KEY,
            workflow_id TEXT NOT NULL,
            status TEXT NOT NULL,
            run_json TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            FOREIGN KEY (workflow_id) REFERENCES workflow_definitions(workflow_id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_workflow_runs_wf_started ON workflow_runs(workflow_id, started_at DESC);

        CREATE TABLE IF NOT EXISTS workflow_step_logs (
            log_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            workflow_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            status TEXT NOT NULL,
            log_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_workflow_step_logs_run ON workflow_step_logs(run_id, created_at ASC);

        CREATE TABLE IF NOT EXISTS operator_users (
            username TEXT PRIMARY KEY,
            role TEXT NOT NULL DEFAULT 'operator',
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.commit()
