"""PostgreSQL + pgvector StudioRepository with lazy driver imports and connection pooling."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol

from core.contracts import (
    AgentRunRecord,
    ApprovalRequest,
    AssetRecord,
    ModelQuotaUsageRecord,
    ProductionBundleRequest,
    ProductionBundleStatus,
    ProductionJobRequest,
    ProductionJobStatus,
    SceneDatabase,
    utc_now,
)
from core.os_contracts import (
    DesignProfile,
    MediaFolderSummary,
    MediaLibraryItem,
    ResearchItem,
    WorkflowDefinition,
    WorkflowRunRecord,
    WorkflowStepLog,
)
from memory.base import AbstractStudioRepository
from memory.postgres_migrations import (
    apply_studio_postgres_migrations,
    apply_studio_postgres_os_extensions,
)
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


class PostgresStudioRepository(AbstractStudioRepository):
    """PostgreSQL + pgvector implementation of AbstractStudioRepository."""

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
            raise ValueError("PostgresStudioRepository requires either 'dsn' or an explicit 'pool'.")

        self.storage_dir = Path(storage_dir)
        self.scenes_dir = self.storage_dir / "scenes"
        self.assets_dir = self.storage_dir / "assets"
        self.scenes_dir.mkdir(parents=True, exist_ok=True)
        self.assets_dir.mkdir(parents=True, exist_ok=True)

        if auto_migrate:
            with self.pool.connection() as conn:
                apply_studio_postgres_migrations(conn)
                apply_studio_postgres_os_extensions(conn)

    def save_job(
        self,
        status: ProductionJobStatus,
        request: ProductionJobRequest | None = None,
    ) -> None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO jobs (
                        job_id, idempotency_key, project_id, state,
                        status_json, request_json, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
                    ON CONFLICT (job_id) DO UPDATE SET
                        project_id = EXCLUDED.project_id,
                        state = EXCLUDED.state,
                        status_json = EXCLUDED.status_json,
                        request_json = COALESCE(EXCLUDED.request_json, jobs.request_json),
                        updated_at = EXCLUDED.updated_at;
                    """,
                    (
                        status.job_id,
                        status.idempotency_key,
                        status.project_id,
                        status.state.value,
                        status.model_dump_json(),
                        request.model_dump_json() if request is not None else None,
                        status.created_at,
                        status.updated_at,
                    ),
                )
                if status.pending_approval is not None:
                    self._upsert_approval_cur(cur, status.pending_approval)
            conn.commit()

    @staticmethod
    def _upsert_approval_cur(cur: Any, approval: ApprovalRequest) -> None:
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

    @staticmethod
    def _decode_json_val(raw: Any) -> str:
        return raw if isinstance(raw, str) else json.dumps(raw)

    def get_job(self, job_id: str) -> ProductionJobStatus | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status_json FROM jobs WHERE job_id = %s;", (job_id,))
                row = cur.fetchone()
        return ProductionJobStatus.model_validate_json(self._decode_json_val(row[0])) if row else None

    def get_job_by_idempotency_key(self, idempotency_key: str) -> ProductionJobStatus | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status_json FROM jobs WHERE idempotency_key = %s;",
                    (idempotency_key,),
                )
                row = cur.fetchone()
        return ProductionJobStatus.model_validate_json(self._decode_json_val(row[0])) if row else None

    def get_job_request(self, job_id: str) -> ProductionJobRequest | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT request_json FROM jobs WHERE job_id = %s;", (job_id,))
                row = cur.fetchone()
        if not row or row[0] is None:
            return None
        return ProductionJobRequest.model_validate_json(self._decode_json_val(row[0]))

    def list_jobs(self) -> list[ProductionJobStatus]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status_json FROM jobs ORDER BY created_at DESC;")
                rows = cur.fetchall()
        return [ProductionJobStatus.model_validate_json(self._decode_json_val(r[0])) for r in rows]

    def save_scene_database(self, scene_db: SceneDatabase) -> Path:
        manifest = scene_db.manifest
        now = utc_now()
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO projects (
                        project_id, schema_version, title, logline, target_format,
                        target_duration_seconds, manifest_json, research_json,
                        scene_db_json, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s)
                    ON CONFLICT (project_id) DO UPDATE SET
                        title = EXCLUDED.title,
                        logline = EXCLUDED.logline,
                        manifest_json = EXCLUDED.manifest_json,
                        research_json = EXCLUDED.research_json,
                        scene_db_json = EXCLUDED.scene_db_json,
                        updated_at = EXCLUDED.updated_at;
                    """,
                    (
                        manifest.project_id,
                        scene_db.schema_version,
                        manifest.title,
                        manifest.logline,
                        manifest.target_format.value,
                        manifest.target_duration_seconds,
                        manifest.model_dump_json(),
                        scene_db.research.model_dump_json(),
                        scene_db.model_dump_json(),
                        manifest.created_at,
                        now,
                    ),
                )
                cur.execute("DELETE FROM shots WHERE project_id = %s;", (manifest.project_id,))
                cur.execute("DELETE FROM scenes WHERE project_id = %s;", (manifest.project_id,))
                cur.execute("DELETE FROM characters WHERE project_id = %s;", (manifest.project_id,))
                cur.execute("DELETE FROM environments WHERE project_id = %s;", (manifest.project_id,))

                for char in scene_db.characters:
                    cur.execute(
                        """
                        INSERT INTO characters (character_id, project_id, name, role, spec_json)
                        VALUES (%s, %s, %s, %s, %s::jsonb);
                        """,
                        (char.character_id, manifest.project_id, char.name, char.role, char.model_dump_json()),
                    )
                for env in scene_db.environments:
                    cur.execute(
                        """
                        INSERT INTO environments (environment_id, project_id, name, setting_type, spec_json)
                        VALUES (%s, %s, %s, %s, %s::jsonb);
                        """,
                        (env.environment_id, manifest.project_id, env.name, env.setting_type, env.model_dump_json()),
                    )
                for scene in scene_db.scenes:
                    cur.execute(
                        """
                        INSERT INTO scenes (scene_id, project_id, scene_number, environment_id, title, spec_json)
                        VALUES (%s, %s, %s, %s, %s, %s::jsonb);
                        """,
                        (scene.scene_id, manifest.project_id, scene.scene_number, scene.environment_id, scene.title, scene.model_dump_json()),
                    )
                    for shot in scene.shots:
                        cur.execute(
                            """
                            INSERT INTO shots (
                                shot_id, project_id, scene_id, shot_number,
                                shot_type, duration_seconds, spec_json
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb);
                            """,
                            (shot.shot_id, manifest.project_id, scene.scene_id, shot.shot_number, shot.shot_type.value, shot.duration_seconds, shot.model_dump_json()),
                        )
            conn.commit()
        out_path = self.scenes_dir / f"{manifest.project_id}.scene_db.json"
        atomic_write_text(out_path, json.dumps(scene_db.model_dump(mode="json"), indent=2))
        return out_path

    def get_scene_database(self, project_id: str) -> SceneDatabase | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT scene_db_json FROM projects WHERE project_id = %s;", (project_id,))
                row = cur.fetchone()
        return SceneDatabase.model_validate_json(self._decode_json_val(row[0])) if row else None

    def list_scene_databases(self) -> list[SceneDatabase]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT scene_db_json FROM projects ORDER BY created_at DESC;")
                rows = cur.fetchall()
        return [SceneDatabase.model_validate_json(self._decode_json_val(r[0])) for r in rows]

    def register_asset(self, asset: AssetRecord) -> AssetRecord:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO assets (
                        asset_id, project_id, scene_id, shot_id, asset_type,
                        file_path, sha256_hash, duration_seconds, license_tag,
                        model_id, metadata_json, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (asset_id) DO UPDATE SET
                        file_path = EXCLUDED.file_path,
                        sha256_hash = EXCLUDED.sha256_hash,
                        duration_seconds = EXCLUDED.duration_seconds,
                        license_tag = EXCLUDED.license_tag,
                        model_id = EXCLUDED.model_id,
                        metadata_json = EXCLUDED.metadata_json;
                    """,
                    (
                        asset.asset_id,
                        asset.project_id,
                        asset.scene_id,
                        asset.shot_id,
                        asset.asset_type,
                        asset.file_path,
                        asset.sha256_hash,
                        asset.duration_seconds,
                        asset.license_tag,
                        asset.model_id,
                        json.dumps(asset.metadata),
                        asset.created_at,
                    ),
                )
            conn.commit()
        return asset

    def get_asset(self, asset_id: str) -> AssetRecord | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT asset_id, project_id, scene_id, shot_id, asset_type,
                           file_path, sha256_hash, duration_seconds, license_tag,
                           model_id, metadata_json, created_at
                    FROM assets WHERE asset_id = %s;
                    """,
                    (asset_id,),
                )
                r = cur.fetchone()
        if not r:
            return None
        return AssetRecord(
            asset_id=r[0],
            project_id=r[1],
            scene_id=r[2],
            shot_id=r[3],
            asset_type=r[4],
            file_path=r[5],
            sha256_hash=r[6],
            duration_seconds=r[7],
            license_tag=r[8],
            model_id=r[9],
            metadata=r[10] if isinstance(r[10], dict) else json.loads(r[10]),
            created_at=r[11],
        )

    def list_assets(self, project_id: str, asset_type: str | None = None) -> list[AssetRecord]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                if asset_type is not None:
                    cur.execute(
                        """
                        SELECT asset_id, project_id, scene_id, shot_id, asset_type,
                               file_path, sha256_hash, duration_seconds, license_tag,
                               model_id, metadata_json, created_at
                        FROM assets WHERE project_id = %s AND asset_type = %s ORDER BY created_at ASC;
                        """,
                        (project_id, asset_type),
                    )
                else:
                    cur.execute(
                        """
                        SELECT asset_id, project_id, scene_id, shot_id, asset_type,
                               file_path, sha256_hash, duration_seconds, license_tag,
                               model_id, metadata_json, created_at
                        FROM assets WHERE project_id = %s ORDER BY created_at ASC;
                        """,
                        (project_id,),
                    )
                rows = cur.fetchall()
        return [
            AssetRecord(
                asset_id=r[0],
                project_id=r[1],
                scene_id=r[2],
                shot_id=r[3],
                asset_type=r[4],
                file_path=r[5],
                sha256_hash=r[6],
                duration_seconds=r[7],
                license_tag=r[8],
                model_id=r[9],
                metadata=r[10] if isinstance(r[10], dict) else json.loads(r[10]),
                created_at=r[11],
            )
            for r in rows
        ]

    def record_agent_run(self, run: AgentRunRecord) -> AgentRunRecord:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO agent_runs (
                        run_id, job_id, project_id, agent_name, stage,
                        status, model_id, duration_ms, summary, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        run.run_id,
                        run.job_id,
                        run.project_id,
                        run.agent_name,
                        run.stage,
                        run.status,
                        run.model_id,
                        run.duration_ms,
                        run.summary,
                        run.created_at,
                    ),
                )
            conn.commit()
        return run

    def list_agent_runs(self, project_id: str | None = None) -> list[AgentRunRecord]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                if project_id is not None:
                    cur.execute(
                        """
                        SELECT run_id, job_id, project_id, agent_name, stage,
                               status, model_id, duration_ms, summary, created_at
                        FROM agent_runs WHERE project_id = %s ORDER BY created_at ASC;
                        """,
                        (project_id,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT run_id, job_id, project_id, agent_name, stage,
                               status, model_id, duration_ms, summary, created_at
                        FROM agent_runs ORDER BY created_at ASC;
                        """
                    )
                rows = cur.fetchall()
        return [
            AgentRunRecord(
                run_id=r[0],
                job_id=r[1],
                project_id=r[2],
                agent_name=r[3],
                stage=r[4],
                status=r[5],
                model_id=r[6],
                duration_ms=int(r[7]),
                summary=r[8],
                created_at=r[9],
            )
            for r in rows
        ]

    def increment_model_quota(
        self,
        model_id: str,
        usage_date: str,
        count: int = 1,
    ) -> ModelQuotaUsageRecord:
        now = utc_now()
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO model_quota_usage (model_id, usage_date, request_count, updated_at)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (model_id, usage_date) DO UPDATE SET
                        request_count = model_quota_usage.request_count + EXCLUDED.request_count,
                        updated_at = EXCLUDED.updated_at
                    RETURNING request_count, updated_at;
                    """,
                    (model_id, usage_date, count, now),
                )
                row = cur.fetchone()
            conn.commit()
        return ModelQuotaUsageRecord(
            model_id=model_id,
            usage_date=usage_date,
            request_count=int(row[0]),
            updated_at=row[1],
        )

    def get_model_quota_usage(self, model_id: str, usage_date: str) -> int:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT request_count FROM model_quota_usage WHERE model_id = %s AND usage_date = %s;",
                    (model_id, usage_date),
                )
                row = cur.fetchone()
        return int(row[0]) if row else 0

    def list_model_quota_usage(self, usage_date: str | None = None) -> list[ModelQuotaUsageRecord]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                if usage_date is not None:
                    cur.execute(
                        "SELECT model_id, usage_date, request_count, updated_at FROM model_quota_usage WHERE usage_date = %s ORDER BY model_id ASC;",
                        (usage_date,),
                    )
                else:
                    cur.execute(
                        "SELECT model_id, usage_date, request_count, updated_at FROM model_quota_usage ORDER BY usage_date DESC, model_id ASC;"
                    )
                rows = cur.fetchall()
        return [
            ModelQuotaUsageRecord(
                model_id=r[0],
                usage_date=r[1],
                request_count=int(r[2]),
                updated_at=r[3],
            )
            for r in rows
        ]

    def save_approval(self, approval: ApprovalRequest) -> None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                self._upsert_approval_cur(cur, approval)
            conn.commit()

    def get_approval(self, approval_id: str) -> ApprovalRequest | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT approval_json FROM approvals WHERE approval_id = %s;", (approval_id,))
                row = cur.fetchone()
        return ApprovalRequest.model_validate_json(self._decode_json_val(row[0])) if row else None

    def list_approvals(self, job_id: str | None = None) -> list[ApprovalRequest]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                if job_id is not None:
                    cur.execute(
                        "SELECT approval_json FROM approvals WHERE job_id = %s ORDER BY created_at DESC;",
                        (job_id,),
                    )
                else:
                    cur.execute("SELECT approval_json FROM approvals ORDER BY created_at DESC;")
                rows = cur.fetchall()
        return [ApprovalRequest.model_validate_json(self._decode_json_val(r[0])) for r in rows]

    def save_bundle_job(
        self,
        status: ProductionBundleStatus,
        request: ProductionBundleRequest | None = None,
    ) -> None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO bundle_jobs (
                        bundle_job_id, idempotency_key, project_id, state,
                        status_json, request_json, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
                    ON CONFLICT (bundle_job_id) DO UPDATE SET
                        project_id = EXCLUDED.project_id,
                        state = EXCLUDED.state,
                        status_json = EXCLUDED.status_json,
                        request_json = COALESCE(EXCLUDED.request_json, bundle_jobs.request_json),
                        updated_at = EXCLUDED.updated_at;
                    """,
                    (
                        status.bundle_job_id,
                        status.idempotency_key,
                        status.project_id,
                        status.state.value,
                        status.model_dump_json(),
                        request.model_dump_json() if request is not None else None,
                        status.created_at,
                        status.updated_at,
                    ),
                )
                if status.pending_approval is not None:
                    self._upsert_approval_cur(cur, status.pending_approval)
            conn.commit()

    def get_bundle_job(self, bundle_job_id: str) -> ProductionBundleStatus | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status_json FROM bundle_jobs WHERE bundle_job_id = %s;",
                    (bundle_job_id,),
                )
                row = cur.fetchone()
        return ProductionBundleStatus.model_validate_json(self._decode_json_val(row[0])) if row else None

    def get_bundle_job_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> ProductionBundleStatus | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status_json FROM bundle_jobs WHERE idempotency_key = %s;",
                    (idempotency_key,),
                )
                row = cur.fetchone()
        return ProductionBundleStatus.model_validate_json(self._decode_json_val(row[0])) if row else None

    def list_bundle_jobs(self) -> list[ProductionBundleStatus]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status_json FROM bundle_jobs ORDER BY created_at DESC;")
                rows = cur.fetchall()
        return [ProductionBundleStatus.model_validate_json(self._decode_json_val(r[0])) for r in rows]

    def upsert_entity_embedding(
        self,
        *,
        entity_type: str,
        entity_id: str,
        embedding: list[float],
        project_id: str | None = None,
    ) -> None:
        vec = _vector_literal(embedding)
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                if entity_type == "project":
                    cur.execute(
                        "UPDATE projects SET embedding = %s::vector WHERE project_id = %s;",
                        (vec, entity_id),
                    )
                elif entity_type == "character":
                    cur.execute(
                        "UPDATE characters SET embedding = %s::vector WHERE character_id = %s AND (%s IS NULL OR project_id = %s);",
                        (vec, entity_id, project_id, project_id),
                    )
                elif entity_type == "environment":
                    cur.execute(
                        "UPDATE environments SET embedding = %s::vector WHERE environment_id = %s AND (%s IS NULL OR project_id = %s);",
                        (vec, entity_id, project_id, project_id),
                    )
                else:
                    raise ValueError(f"Unsupported entity_type '{entity_type}'.")
            conn.commit()

    def search_similar_entities(
        self,
        embedding: list[float],
        *,
        entity_type: str = "project",
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        table_cfg = {
            "project": ("projects", "project_id", "title"),
            "character": ("characters", "character_id", "name"),
            "environment": ("environments", "environment_id", "name"),
        }
        if entity_type not in table_cfg:
            raise ValueError(f"Unsupported entity_type '{entity_type}'.")
        table, id_col, label_col = table_cfg[entity_type]
        vec = _vector_literal(embedding)
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT {id_col}, {label_col}, 1 - (embedding <=> %s::vector) AS similarity
                    FROM {table}
                    WHERE embedding IS NOT NULL
                    ORDER BY embedding <=> %s::vector ASC
                    LIMIT %s;
                    """,
                    (vec, vec, limit),
                )
                rows = cur.fetchall()
        return [
            {"entity_id": r[0], "label": r[1], "similarity": float(r[2])}
            for r in rows
        ]

    def save_patch_proposal(
        self,
        *,
        proposal_id: str,
        target_path: str,
        proposal_hash: str,
        approval_id: str | None,
        status: str,
        proposal_json: str,
        created_at: str,
    ) -> None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO code_patch_proposals (
                        proposal_id, target_path, proposal_hash, approval_id,
                        status, proposal_json, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (proposal_id) DO UPDATE SET
                        approval_id = EXCLUDED.approval_id,
                        status = EXCLUDED.status,
                        proposal_json = EXCLUDED.proposal_json;
                    """,
                    (proposal_id, target_path, proposal_hash, approval_id, status, proposal_json, created_at),
                )
            conn.commit()

    def get_patch_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT proposal_id, target_path, proposal_hash, approval_id, status, proposal_json, created_at FROM code_patch_proposals WHERE proposal_id = %s;",
                    (proposal_id,),
                )
                row = cur.fetchone()
        if not row:
            return None
        return {
            "proposal_id": row[0],
            "target_path": row[1],
            "proposal_hash": row[2],
            "approval_id": row[3],
            "status": row[4],
            "proposal_json": self._decode_json_val(row[5]),
            "created_at": str(row[6]),
        }

    def list_patch_proposals(self) -> list[dict[str, Any]]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT proposal_id, target_path, proposal_hash, approval_id, status, proposal_json, created_at FROM code_patch_proposals ORDER BY created_at DESC;"
                )
                rows = cur.fetchall()
        return [
            {
                "proposal_id": r[0],
                "target_path": r[1],
                "proposal_hash": r[2],
                "approval_id": r[3],
                "status": r[4],
                "proposal_json": self._decode_json_val(r[5]),
                "created_at": str(r[6]),
            }
            for r in rows
        ]

    # --- Cloud OS Extensions ---

    def _row_to_media_item(self, r: Any) -> MediaLibraryItem:
        return MediaLibraryItem(
            asset_id=r[0],
            project_id=r[1],
            title=r[2],
            folder=r[3],
            tags=json.loads(self._decode_json_val(r[4])),
            media_type=r[5],
            mime_type=r[6],
            storage_provider=r[7],
            storage_key=r[8],
            size_bytes=int(r[9]),
            sha256_hash=r[10],
            metadata=json.loads(self._decode_json_val(r[11])),
            created_at=r[12],
            updated_at=r[13],
        )

    def save_media_item(self, item: MediaLibraryItem) -> MediaLibraryItem:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO media_assets (
                        asset_id, project_id, title, folder, tags_json, media_type,
                        mime_type, storage_provider, storage_key, size_bytes,
                        sha256_hash, metadata_json, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (asset_id) DO UPDATE SET
                        title = EXCLUDED.title,
                        folder = EXCLUDED.folder,
                        tags_json = EXCLUDED.tags_json,
                        metadata_json = EXCLUDED.metadata_json,
                        updated_at = EXCLUDED.updated_at;
                    """,
                    (
                        item.asset_id,
                        item.project_id,
                        item.title,
                        item.folder,
                        json.dumps(item.tags),
                        item.media_type.value,
                        item.mime_type,
                        item.storage_provider,
                        item.storage_key,
                        item.size_bytes,
                        item.sha256_hash,
                        json.dumps(item.metadata),
                        item.created_at,
                        item.updated_at,
                    ),
                )
            conn.commit()
        return item

    def get_media_item(self, asset_id: str) -> MediaLibraryItem | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT asset_id, project_id, title, folder, tags_json, media_type,
                           mime_type, storage_provider, storage_key, size_bytes,
                           sha256_hash, metadata_json, created_at, updated_at
                    FROM media_assets WHERE asset_id = %s;
                    """,
                    (asset_id,),
                )
                row = cur.fetchone()
        return self._row_to_media_item(row) if row else None

    def list_media_items(
        self,
        *,
        q: str | None = None,
        folder: str | None = None,
        media_type: str | None = None,
        tag: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MediaLibraryItem]:
        clauses: list[str] = []
        params: list[Any] = []
        if folder:
            clauses.append("folder = %s")
            params.append(folder)
        if media_type:
            clauses.append("media_type = %s")
            params.append(media_type)
        if q:
            clauses.append("(LOWER(title) LIKE %s OR LOWER(tags_json::text) LIKE %s)")
            like = f"%{q.strip().lower()}%"
            params.extend([like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT asset_id, project_id, title, folder, tags_json, media_type, "
            "mime_type, storage_provider, storage_key, size_bytes, sha256_hash, "
            f"metadata_json, created_at, updated_at FROM media_assets {where} "
            "ORDER BY created_at DESC LIMIT %s OFFSET %s;"
        )
        params.extend([limit, offset])
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, tuple(params))
                rows = cur.fetchall()
        items = [self._row_to_media_item(r) for r in rows]
        if tag:
            norm_tag = tag.strip().lower()
            items = [i for i in items if any(t.lower() == norm_tag for t in i.tags)]
        return items

    def delete_media_item(self, asset_id: str) -> bool:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM media_assets WHERE asset_id = %s;", (asset_id,))
                deleted = cur.rowcount > 0
            conn.commit()
        return deleted

    def list_media_folders(self) -> list[MediaFolderSummary]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT folder, COUNT(*) FROM media_assets GROUP BY folder ORDER BY folder ASC;")
                rows = cur.fetchall()
        return [MediaFolderSummary(folder=r[0], item_count=int(r[1])) for r in rows]

    def save_design_profile(self, profile: DesignProfile) -> DesignProfile:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO design_profiles (
                        profile_id, name, theme_mode, profile_json, updated_by, updated_at
                    ) VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (profile_id) DO UPDATE SET
                        name = EXCLUDED.name,
                        theme_mode = EXCLUDED.theme_mode,
                        profile_json = EXCLUDED.profile_json,
                        updated_by = EXCLUDED.updated_by,
                        updated_at = EXCLUDED.updated_at;
                    """,
                    (
                        profile.profile_id,
                        profile.name,
                        profile.theme_mode,
                        profile.model_dump_json(),
                        profile.updated_by,
                        profile.updated_at,
                    ),
                )
            conn.commit()
        return profile

    def get_design_profile(self, profile_id: str = "default") -> DesignProfile | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT profile_json FROM design_profiles WHERE profile_id = %s;", (profile_id,))
                row = cur.fetchone()
        return DesignProfile.model_validate_json(self._decode_json_val(row[0])) if row else None

    def save_research_items(self, items: list[ResearchItem]) -> list[ResearchItem]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                for item in items:
                    cur.execute(
                        """
                        INSERT INTO research_items (
                            item_id, source, external_id, title, summary, url, item_json, fetched_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                        ON CONFLICT (source, external_id) DO UPDATE SET
                            title = EXCLUDED.title,
                            summary = EXCLUDED.summary,
                            url = EXCLUDED.url,
                            item_json = EXCLUDED.item_json,
                            fetched_at = EXCLUDED.fetched_at;
                        """,
                        (
                            item.item_id,
                            item.source,
                            item.external_id,
                            item.title,
                            item.summary,
                            item.url,
                            item.model_dump_json(),
                            item.fetched_at,
                        ),
                    )
            conn.commit()
        return items

    def list_research_items(
        self,
        *,
        source: str | None = None,
        q: str | None = None,
        limit: int = 50,
    ) -> list[ResearchItem]:
        clauses: list[str] = []
        params: list[Any] = []
        if source:
            clauses.append("source = %s")
            params.append(source)
        if q:
            clauses.append("(LOWER(title) LIKE %s OR LOWER(summary) LIKE %s)")
            like = f"%{q.strip().lower()}%"
            params.extend([like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT item_json FROM research_items {where} ORDER BY fetched_at DESC LIMIT %s;"
        params.append(limit)
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, tuple(params))
                rows = cur.fetchall()
        return [ResearchItem.model_validate_json(self._decode_json_val(r[0])) for r in rows]

    def save_workflow(self, workflow: WorkflowDefinition) -> WorkflowDefinition:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO workflow_definitions (
                        workflow_id, name, definition_json, created_at, updated_at
                    ) VALUES (%s, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (workflow_id) DO UPDATE SET
                        name = EXCLUDED.name,
                        definition_json = EXCLUDED.definition_json,
                        updated_at = EXCLUDED.updated_at;
                    """,
                    (
                        workflow.workflow_id,
                        workflow.name,
                        workflow.model_dump_json(),
                        workflow.created_at,
                        workflow.updated_at,
                    ),
                )
            conn.commit()
        return workflow

    def get_workflow(self, workflow_id: str) -> WorkflowDefinition | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT definition_json FROM workflow_definitions WHERE workflow_id = %s;",
                    (workflow_id,),
                )
                row = cur.fetchone()
        return WorkflowDefinition.model_validate_json(self._decode_json_val(row[0])) if row else None

    def list_workflows(self) -> list[WorkflowDefinition]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT definition_json FROM workflow_definitions ORDER BY updated_at DESC;")
                rows = cur.fetchall()
        return [WorkflowDefinition.model_validate_json(self._decode_json_val(r[0])) for r in rows]

    def delete_workflow(self, workflow_id: str) -> bool:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM workflow_definitions WHERE workflow_id = %s;", (workflow_id,))
                deleted = cur.rowcount > 0
            conn.commit()
        return deleted

    def save_workflow_run(self, run: WorkflowRunRecord) -> WorkflowRunRecord:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO workflow_runs (
                        run_id, workflow_id, status, run_json, started_at, finished_at
                    ) VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (run_id) DO UPDATE SET
                        status = EXCLUDED.status,
                        run_json = EXCLUDED.run_json,
                        finished_at = EXCLUDED.finished_at;
                    """,
                    (
                        run.run_id,
                        run.workflow_id,
                        run.status,
                        run.model_dump_json(),
                        run.started_at,
                        run.finished_at,
                    ),
                )
            conn.commit()
        return run

    def get_workflow_run(self, run_id: str) -> WorkflowRunRecord | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT run_json FROM workflow_runs WHERE run_id = %s;", (run_id,))
                row = cur.fetchone()
        return WorkflowRunRecord.model_validate_json(self._decode_json_val(row[0])) if row else None

    def list_workflow_runs(self, workflow_id: str | None = None) -> list[WorkflowRunRecord]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                if workflow_id:
                    cur.execute(
                        "SELECT run_json FROM workflow_runs WHERE workflow_id = %s ORDER BY started_at DESC;",
                        (workflow_id,),
                    )
                else:
                    cur.execute("SELECT run_json FROM workflow_runs ORDER BY started_at DESC;")
                rows = cur.fetchall()
        return [WorkflowRunRecord.model_validate_json(self._decode_json_val(r[0])) for r in rows]

    def append_workflow_step_log(self, log: WorkflowStepLog) -> WorkflowStepLog:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO workflow_step_logs (
                        log_id, run_id, workflow_id, node_id, status, log_json, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s);
                    """,
                    (
                        log.log_id,
                        log.run_id,
                        log.workflow_id,
                        log.node_id,
                        log.status,
                        log.model_dump_json(),
                        log.created_at,
                    ),
                )
            conn.commit()
        return log

    def list_workflow_step_logs(self, run_id: str) -> list[WorkflowStepLog]:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT log_json FROM workflow_step_logs WHERE run_id = %s ORDER BY created_at ASC;",
                    (run_id,),
                )
                rows = cur.fetchall()
        return [WorkflowStepLog.model_validate_json(self._decode_json_val(r[0])) for r in rows]

    def get_research_item(self, item_id: str) -> ResearchItem | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT item_json FROM research_items WHERE item_id = %s;", (item_id,))
                row = cur.fetchone()
        return ResearchItem.model_validate_json(self._decode_json_val(row[0])) if row else None

    def save_operator_user(self, *, username: str, password_hash: str, role: str = "operator") -> None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO operator_users (username, role, password_hash, created_at)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (username) DO UPDATE SET
                        role = EXCLUDED.role,
                        password_hash = EXCLUDED.password_hash;
                    """,
                    (username, role, password_hash, utc_now()),
                )
            conn.commit()

    def get_operator_user(self, username: str) -> dict[str, Any] | None:
        with self.pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT username, role, password_hash, created_at FROM operator_users WHERE username = %s;",
                    (username,),
                )
                row = cur.fetchone()
        if not row:
            return None
        return {
            "username": row[0],
            "role": row[1],
            "password_hash": row[2],
            "created_at": str(row[3]),
        }
