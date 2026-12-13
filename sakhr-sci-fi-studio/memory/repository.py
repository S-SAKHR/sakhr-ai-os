"""Durable SQLite repository for Scene Databases, assets, jobs, quota, and approvals."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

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
from memory.sqlite_migrations import apply_studio_migrations, apply_studio_os_extensions


def compute_sha256(file_path: Path | str) -> str:
    """Compute hex SHA-256 checksum for a file on disk using 64 KB streaming chunks."""
    digest = hashlib.sha256()
    with Path(file_path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


class StudioRepository(AbstractStudioRepository):
    """SQLite-backed studio repository with JSON export compatibility."""

    def __init__(self, storage_dir: Path | str, db_path: Path | str | None = None) -> None:
        self.storage_dir = Path(storage_dir)
        self.jobs_dir = self.storage_dir / "jobs"
        self.scenes_dir = self.storage_dir / "scenes"
        self.assets_dir = self.storage_dir / "assets"
        for directory in (self.storage_dir, self.jobs_dir, self.scenes_dir, self.assets_dir):
            directory.mkdir(parents=True, exist_ok=True)

        self.db_path = Path(db_path) if db_path is not None else (self.storage_dir / "studio.db")
        self._init_database()
        self.migrate_legacy_json()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_database(self) -> None:
        with self._connect() as conn:
            apply_studio_migrations(conn)
            apply_studio_os_extensions(conn)

    def get_schema_version(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
            return int(row[0]) if row else 0

    def migrate_legacy_json(self) -> int:
        """Import any legacy M1 JSON job/scene files if not already stored in SQLite."""
        imported = 0
        for path in sorted(self.jobs_dir.glob("*.json")):
            if path.name.endswith(".request.json"):
                continue
            status = ProductionJobStatus.model_validate_json(path.read_text(encoding="utf-8"))
            if self.get_job(status.job_id) is None:
                req_path = self.jobs_dir / f"{status.job_id}.request.json"
                req = (
                    ProductionJobRequest.model_validate_json(req_path.read_text(encoding="utf-8"))
                    if req_path.exists()
                    else None
                )
                self.save_job(status, request=req)
                imported += 1

        for path in sorted(self.scenes_dir.glob("*.scene_db.json")):
            scene_db = SceneDatabase.model_validate_json(path.read_text(encoding="utf-8"))
            if self.get_scene_database(scene_db.manifest.project_id) is None:
                self._persist_scene_db_rows(scene_db)
                imported += 1
        return imported

    def save_job(
        self,
        status: ProductionJobStatus,
        request: ProductionJobRequest | None = None,
    ) -> None:
        status_json = status.model_dump_json()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT request_json FROM jobs WHERE job_id = ?",
                (status.job_id,),
            ).fetchone()
            request_json = (
                request.model_dump_json()
                if request is not None
                else (existing["request_json"] if existing else None)
            )
            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, idempotency_key, project_id, state,
                    status_json, request_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    project_id = excluded.project_id,
                    state = excluded.state,
                    status_json = excluded.status_json,
                    request_json = COALESCE(excluded.request_json, jobs.request_json),
                    updated_at = excluded.updated_at
                """,
                (
                    status.job_id,
                    status.idempotency_key,
                    status.project_id,
                    status.state.value,
                    status_json,
                    request_json,
                    status.created_at.isoformat(),
                    status.updated_at.isoformat(),
                ),
            )
            if status.pending_approval is not None:
                self._upsert_approval(conn, status.pending_approval)
            conn.commit()

    def _upsert_approval(self, conn: sqlite3.Connection, approval: ApprovalRequest) -> None:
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

    def get_job(self, job_id: str) -> ProductionJobStatus | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status_json FROM jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            if row is None:
                return None
            return ProductionJobStatus.model_validate_json(row["status_json"])

    def get_job_by_idempotency_key(self, idempotency_key: str) -> ProductionJobStatus | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status_json FROM jobs WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if row is None:
                return None
            return ProductionJobStatus.model_validate_json(row["status_json"])

    def get_job_request(self, job_id: str) -> ProductionJobRequest | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT request_json FROM jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            if row is None or not row["request_json"]:
                return None
            return ProductionJobRequest.model_validate_json(row["request_json"])

    def list_jobs(self) -> list[ProductionJobStatus]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status_json FROM jobs ORDER BY created_at DESC"
            ).fetchall()
            return [ProductionJobStatus.model_validate_json(r["status_json"]) for r in rows]

    def _persist_scene_db_rows(self, scene_db: SceneDatabase) -> None:
        manifest = scene_db.manifest
        now_iso = utc_now().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO projects (
                    project_id, schema_version, title, logline, target_format,
                    target_duration_seconds, manifest_json, research_json,
                    scene_db_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    title = excluded.title,
                    logline = excluded.logline,
                    manifest_json = excluded.manifest_json,
                    research_json = excluded.research_json,
                    scene_db_json = excluded.scene_db_json,
                    updated_at = excluded.updated_at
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
                    manifest.created_at.isoformat(),
                    now_iso,
                ),
            )
            conn.execute("DELETE FROM shots WHERE project_id = ?", (manifest.project_id,))
            conn.execute("DELETE FROM scenes WHERE project_id = ?", (manifest.project_id,))
            conn.execute("DELETE FROM characters WHERE project_id = ?", (manifest.project_id,))
            conn.execute("DELETE FROM environments WHERE project_id = ?", (manifest.project_id,))

            for char in scene_db.characters:
                conn.execute(
                    """
                    INSERT INTO characters (character_id, project_id, name, role, spec_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (char.character_id, manifest.project_id, char.name, char.role, char.model_dump_json()),
                )

            for env in scene_db.environments:
                conn.execute(
                    """
                    INSERT INTO environments (environment_id, project_id, name, setting_type, spec_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        env.environment_id,
                        manifest.project_id,
                        env.name,
                        env.setting_type,
                        env.model_dump_json(),
                    ),
                )

            for scene in scene_db.scenes:
                conn.execute(
                    """
                    INSERT INTO scenes (scene_id, project_id, scene_number, environment_id, title, spec_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        scene.scene_id,
                        manifest.project_id,
                        scene.scene_number,
                        scene.environment_id,
                        scene.title,
                        scene.model_dump_json(),
                    ),
                )
                for shot in scene.shots:
                    conn.execute(
                        """
                        INSERT INTO shots (
                            shot_id, project_id, scene_id, shot_number,
                            shot_type, duration_seconds, spec_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            shot.shot_id,
                            manifest.project_id,
                            scene.scene_id,
                            shot.shot_number,
                            shot.shot_type.value,
                            shot.duration_seconds,
                            shot.model_dump_json(),
                        ),
                    )
            conn.commit()

    def save_scene_database(self, scene_db: SceneDatabase) -> Path:
        self._persist_scene_db_rows(scene_db)
        out_path = self.scenes_dir / f"{scene_db.manifest.project_id}.scene_db.json"
        atomic_write_text(out_path, json.dumps(scene_db.model_dump(mode="json"), indent=2))
        return out_path

    def get_scene_database(self, project_id: str) -> SceneDatabase | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT scene_db_json FROM projects WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            if row is None:
                return None
            return SceneDatabase.model_validate_json(row["scene_db_json"])

    def list_approvals(self, job_id: str | None = None) -> list[ApprovalRequest]:
        with self._connect() as conn:
            if job_id is not None:
                rows = conn.execute(
                    "SELECT approval_json FROM approvals WHERE job_id = ? ORDER BY created_at DESC",
                    (job_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT approval_json FROM approvals ORDER BY created_at DESC"
                ).fetchall()
            return [ApprovalRequest.model_validate_json(r["approval_json"]) for r in rows]

    def register_asset(self, asset: AssetRecord) -> AssetRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO assets (
                    asset_id, project_id, scene_id, shot_id, asset_type,
                    file_path, sha256_hash, duration_seconds, license_tag,
                    model_id, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(asset_id) DO UPDATE SET
                    file_path = excluded.file_path,
                    sha256_hash = excluded.sha256_hash,
                    duration_seconds = excluded.duration_seconds,
                    license_tag = excluded.license_tag,
                    model_id = excluded.model_id,
                    metadata_json = excluded.metadata_json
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
                    asset.created_at.isoformat(),
                ),
            )
            conn.commit()
        return asset

    def get_asset(self, asset_id: str) -> AssetRecord | None:
        with self._connect() as conn:
            r = conn.execute(
                "SELECT * FROM assets WHERE asset_id = ?",
                (asset_id,),
            ).fetchone()
            if r is None:
                return None
            return AssetRecord(
                asset_id=r["asset_id"],
                project_id=r["project_id"],
                scene_id=r["scene_id"],
                shot_id=r["shot_id"],
                asset_type=r["asset_type"],
                file_path=r["file_path"],
                sha256_hash=r["sha256_hash"],
                duration_seconds=r["duration_seconds"],
                license_tag=r["license_tag"],
                model_id=r["model_id"],
                metadata=json.loads(r["metadata_json"]),
                created_at=r["created_at"],
            )

    def list_assets(
        self,
        project_id: str,
        asset_type: str | None = None,
    ) -> list[AssetRecord]:
        with self._connect() as conn:
            if asset_type is not None:
                rows = conn.execute(
                    "SELECT * FROM assets WHERE project_id = ? AND asset_type = ? ORDER BY created_at ASC",
                    (project_id, asset_type),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM assets WHERE project_id = ? ORDER BY created_at ASC",
                    (project_id,),
                ).fetchall()
            return [
                AssetRecord(
                    asset_id=r["asset_id"],
                    project_id=r["project_id"],
                    scene_id=r["scene_id"],
                    shot_id=r["shot_id"],
                    asset_type=r["asset_type"],
                    file_path=r["file_path"],
                    sha256_hash=r["sha256_hash"],
                    duration_seconds=r["duration_seconds"],
                    license_tag=r["license_tag"],
                    model_id=r["model_id"],
                    metadata=json.loads(r["metadata_json"]),
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def record_agent_run(self, run: AgentRunRecord) -> AgentRunRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs (
                    run_id, job_id, project_id, agent_name, stage,
                    status, model_id, duration_ms, summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    run.created_at.isoformat(),
                ),
            )
            conn.commit()
        return run

    def list_agent_runs(self, project_id: str | None = None) -> list[AgentRunRecord]:
        with self._connect() as conn:
            if project_id is not None:
                rows = conn.execute(
                    "SELECT * FROM agent_runs WHERE project_id = ? ORDER BY created_at ASC",
                    (project_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_runs ORDER BY created_at ASC"
                ).fetchall()
            return [
                AgentRunRecord(
                    run_id=r["run_id"],
                    job_id=r["job_id"],
                    project_id=r["project_id"],
                    agent_name=r["agent_name"],
                    stage=r["stage"],
                    status=r["status"],
                    model_id=r["model_id"],
                    duration_ms=r["duration_ms"],
                    summary=r["summary"],
                    created_at=r["created_at"],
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
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO model_quota_usage (model_id, usage_date, request_count, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(model_id, usage_date) DO UPDATE SET
                    request_count = model_quota_usage.request_count + excluded.request_count,
                    updated_at = excluded.updated_at
                """,
                (model_id, usage_date, count, now.isoformat()),
            )
            row = conn.execute(
                "SELECT request_count, updated_at FROM model_quota_usage WHERE model_id = ? AND usage_date = ?",
                (model_id, usage_date),
            ).fetchone()
            conn.commit()
        return ModelQuotaUsageRecord(
            model_id=model_id,
            usage_date=usage_date,
            request_count=int(row["request_count"]),
            updated_at=row["updated_at"],
        )

    def get_model_quota_usage(self, model_id: str, usage_date: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT request_count FROM model_quota_usage WHERE model_id = ? AND usage_date = ?",
                (model_id, usage_date),
            ).fetchone()
            return int(row["request_count"]) if row else 0

    def save_bundle_job(
        self,
        status: ProductionBundleStatus,
        request: ProductionBundleRequest | None = None,
    ) -> None:
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT request_json FROM bundle_jobs WHERE bundle_job_id = ?",
                (status.bundle_job_id,),
            ).fetchone()
            request_json = (
                request.model_dump_json()
                if request is not None
                else (existing["request_json"] if existing else None)
            )
            conn.execute(
                """
                INSERT INTO bundle_jobs (
                    bundle_job_id, idempotency_key, project_id, state,
                    status_json, request_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(bundle_job_id) DO UPDATE SET
                    project_id = excluded.project_id,
                    state = excluded.state,
                    status_json = excluded.status_json,
                    request_json = COALESCE(excluded.request_json, bundle_jobs.request_json),
                    updated_at = excluded.updated_at
                """,
                (
                    status.bundle_job_id,
                    status.idempotency_key,
                    status.project_id,
                    status.state.value,
                    status.model_dump_json(),
                    request_json,
                    status.created_at.isoformat(),
                    status.updated_at.isoformat(),
                ),
            )
            if status.pending_approval is not None:
                self._upsert_approval(conn, status.pending_approval)
            conn.commit()

    def get_bundle_job(self, bundle_job_id: str) -> ProductionBundleStatus | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status_json FROM bundle_jobs WHERE bundle_job_id = ?",
                (bundle_job_id,),
            ).fetchone()
            if row is None:
                return None
            return ProductionBundleStatus.model_validate_json(row["status_json"])

    def get_bundle_job_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> ProductionBundleStatus | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status_json FROM bundle_jobs WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if row is None:
                return None
            return ProductionBundleStatus.model_validate_json(row["status_json"])

    def get_bundle_job_request(self, bundle_job_id: str) -> ProductionBundleRequest | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT request_json FROM bundle_jobs WHERE bundle_job_id = ?",
                (bundle_job_id,),
            ).fetchone()
            if row is None or not row["request_json"]:
                return None
            return ProductionBundleRequest.model_validate_json(row["request_json"])

    def list_scene_databases(self) -> list[SceneDatabase]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT scene_db_json FROM projects ORDER BY created_at DESC"
            ).fetchall()
            return [SceneDatabase.model_validate_json(r["scene_db_json"]) for r in rows]

    def list_bundle_jobs(self) -> list[ProductionBundleStatus]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status_json FROM bundle_jobs ORDER BY created_at DESC"
            ).fetchall()
            return [ProductionBundleStatus.model_validate_json(r["status_json"]) for r in rows]

    def list_model_quota_usage(self, usage_date: str | None = None) -> list[ModelQuotaUsageRecord]:
        with self._connect() as conn:
            if usage_date is not None:
                rows = conn.execute(
                    "SELECT * FROM model_quota_usage WHERE usage_date = ? ORDER BY model_id ASC",
                    (usage_date,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM model_quota_usage ORDER BY usage_date DESC, model_id ASC"
                ).fetchall()
            return [
                ModelQuotaUsageRecord(
                    model_id=r["model_id"],
                    usage_date=r["usage_date"],
                    request_count=int(r["request_count"]),
                    updated_at=r["updated_at"],
                )
                for r in rows
            ]

    def save_approval(self, approval: ApprovalRequest) -> None:
        with self._connect() as conn:
            self._upsert_approval(conn, approval)
            conn.commit()

    def get_approval(self, approval_id: str) -> ApprovalRequest | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT approval_json FROM approvals WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
            return ApprovalRequest.model_validate_json(row["approval_json"]) if row else None

    def upsert_entity_embedding(
        self,
        *,
        entity_type: str,
        entity_id: str,
        embedding: list[float],
        project_id: str | None = None,
    ) -> None:
        emb_json = json.dumps(embedding)
        with self._connect() as conn:
            if entity_type == "project":
                conn.execute(
                    "UPDATE projects SET embedding_json = ? WHERE project_id = ?",
                    (emb_json, entity_id),
                )
            elif entity_type == "character":
                conn.execute(
                    "UPDATE characters SET embedding_json = ? WHERE character_id = ? AND (? IS NULL OR project_id = ?)",
                    (emb_json, entity_id, project_id, project_id),
                )
            elif entity_type == "environment":
                conn.execute(
                    "UPDATE environments SET embedding_json = ? WHERE environment_id = ? AND (? IS NULL OR project_id = ?)",
                    (emb_json, entity_id, project_id, project_id),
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
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {id_col} AS eid, {label_col} AS label, embedding_json FROM {table} WHERE embedding_json IS NOT NULL"
            ).fetchall()
        scored = []
        for r in rows:
            sim = _cosine_similarity(embedding, json.loads(r["embedding_json"]))
            scored.append({"entity_id": r["eid"], "label": r["label"], "similarity": round(sim, 6)})
        scored.sort(key=lambda item: item["similarity"], reverse=True)
        return scored[:limit]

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
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO code_patch_proposals (
                    proposal_id, target_path, proposal_hash, approval_id,
                    status, proposal_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(proposal_id) DO UPDATE SET
                    approval_id = excluded.approval_id,
                    status = excluded.status,
                    proposal_json = excluded.proposal_json
                """,
                (proposal_id, target_path, proposal_hash, approval_id, status, proposal_json, created_at),
            )
            conn.commit()

    def get_patch_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM code_patch_proposals WHERE proposal_id = ?",
                (proposal_id,),
            ).fetchone()
            return dict(row) if row else None

    def list_patch_proposals(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM code_patch_proposals ORDER BY created_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Cloud OS Extensions ---

    def _row_to_media_item(self, row: sqlite3.Row) -> MediaLibraryItem:
        return MediaLibraryItem(
            asset_id=row["asset_id"],
            project_id=row["project_id"],
            title=row["title"],
            folder=row["folder"],
            tags=json.loads(row["tags_json"]),
            media_type=row["media_type"],
            mime_type=row["mime_type"],
            storage_provider=row["storage_provider"],
            storage_key=row["storage_key"],
            size_bytes=row["size_bytes"],
            sha256_hash=row["sha256_hash"],
            metadata=json.loads(row["metadata_json"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def save_media_item(self, item: MediaLibraryItem) -> MediaLibraryItem:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO media_assets (
                    asset_id, project_id, title, folder, tags_json, media_type,
                    mime_type, storage_provider, storage_key, size_bytes,
                    sha256_hash, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(asset_id) DO UPDATE SET
                    title = excluded.title,
                    folder = excluded.folder,
                    tags_json = excluded.tags_json,
                    metadata_json = excluded.metadata_json,
                    updated_at = excluded.updated_at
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
                    item.created_at.isoformat(),
                    item.updated_at.isoformat(),
                ),
            )
            conn.commit()
        return item

    def get_media_item(self, asset_id: str) -> MediaLibraryItem | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM media_assets WHERE asset_id = ?", (asset_id,)).fetchone()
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
            clauses.append("folder = ?")
            params.append(folder)
        if media_type:
            clauses.append("media_type = ?")
            params.append(media_type)
        if q:
            clauses.append("(LOWER(title) LIKE ? OR LOWER(tags_json) LIKE ?)")
            like = f"%{q.strip().lower()}%"
            params.extend([like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM media_assets {where} ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        items = [self._row_to_media_item(r) for r in rows]
        if tag:
            norm_tag = tag.strip().lower()
            items = [i for i in items if any(t.lower() == norm_tag for t in i.tags)]
        return items

    def delete_media_item(self, asset_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM media_assets WHERE asset_id = ?", (asset_id,))
            conn.commit()
            return cur.rowcount > 0

    def list_media_folders(self) -> list[MediaFolderSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT folder, COUNT(*) AS cnt FROM media_assets GROUP BY folder ORDER BY folder ASC"
            ).fetchall()
        return [MediaFolderSummary(folder=r["folder"], item_count=int(r["cnt"])) for r in rows]

    def save_design_profile(self, profile: DesignProfile) -> DesignProfile:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO design_profiles (
                    profile_id, name, theme_mode, profile_json, updated_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_id) DO UPDATE SET
                    name = excluded.name,
                    theme_mode = excluded.theme_mode,
                    profile_json = excluded.profile_json,
                    updated_by = excluded.updated_by,
                    updated_at = excluded.updated_at
                """,
                (
                    profile.profile_id,
                    profile.name,
                    profile.theme_mode,
                    profile.model_dump_json(),
                    profile.updated_by,
                    profile.updated_at.isoformat(),
                ),
            )
            conn.commit()
        return profile

    def get_design_profile(self, profile_id: str = "default") -> DesignProfile | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT profile_json FROM design_profiles WHERE profile_id = ?",
                (profile_id,),
            ).fetchone()
            return DesignProfile.model_validate_json(row["profile_json"]) if row else None

    def save_research_items(self, items: list[ResearchItem]) -> list[ResearchItem]:
        with self._connect() as conn:
            for item in items:
                conn.execute(
                    """
                    INSERT INTO research_items (
                        item_id, source, external_id, title, summary, url, item_json, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source, external_id) DO UPDATE SET
                        title = excluded.title,
                        summary = excluded.summary,
                        url = excluded.url,
                        item_json = excluded.item_json,
                        fetched_at = excluded.fetched_at
                    """,
                    (
                        item.item_id,
                        item.source,
                        item.external_id,
                        item.title,
                        item.summary,
                        item.url,
                        item.model_dump_json(),
                        item.fetched_at.isoformat(),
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
            clauses.append("source = ?")
            params.append(source)
        if q:
            clauses.append("(LOWER(title) LIKE ? OR LOWER(summary) LIKE ?)")
            like = f"%{q.strip().lower()}%"
            params.extend([like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT item_json FROM research_items {where} ORDER BY fetched_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [ResearchItem.model_validate_json(r["item_json"]) for r in rows]

    def save_workflow(self, workflow: WorkflowDefinition) -> WorkflowDefinition:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_definitions (
                    workflow_id, name, definition_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(workflow_id) DO UPDATE SET
                    name = excluded.name,
                    definition_json = excluded.definition_json,
                    updated_at = excluded.updated_at
                """,
                (
                    workflow.workflow_id,
                    workflow.name,
                    workflow.model_dump_json(),
                    workflow.created_at.isoformat(),
                    workflow.updated_at.isoformat(),
                ),
            )
            conn.commit()
        return workflow

    def get_workflow(self, workflow_id: str) -> WorkflowDefinition | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT definition_json FROM workflow_definitions WHERE workflow_id = ?",
                (workflow_id,),
            ).fetchone()
            return WorkflowDefinition.model_validate_json(row["definition_json"]) if row else None

    def list_workflows(self) -> list[WorkflowDefinition]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT definition_json FROM workflow_definitions ORDER BY updated_at DESC"
            ).fetchall()
        return [WorkflowDefinition.model_validate_json(r["definition_json"]) for r in rows]

    def delete_workflow(self, workflow_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM workflow_definitions WHERE workflow_id = ?",
                (workflow_id,),
            )
            conn.commit()
            return cur.rowcount > 0

    def save_workflow_run(self, run: WorkflowRunRecord) -> WorkflowRunRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_runs (
                    run_id, workflow_id, status, run_json, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    run_json = excluded.run_json,
                    finished_at = excluded.finished_at
                """,
                (
                    run.run_id,
                    run.workflow_id,
                    run.status,
                    run.model_dump_json(),
                    run.started_at.isoformat(),
                    run.finished_at.isoformat() if run.finished_at else None,
                ),
            )
            conn.commit()
        return run

    def get_workflow_run(self, run_id: str) -> WorkflowRunRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT run_json FROM workflow_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            return WorkflowRunRecord.model_validate_json(row["run_json"]) if row else None

    def list_workflow_runs(self, workflow_id: str | None = None) -> list[WorkflowRunRecord]:
        with self._connect() as conn:
            if workflow_id:
                rows = conn.execute(
                    "SELECT run_json FROM workflow_runs WHERE workflow_id = ? ORDER BY started_at DESC",
                    (workflow_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT run_json FROM workflow_runs ORDER BY started_at DESC"
                ).fetchall()
        return [WorkflowRunRecord.model_validate_json(r["run_json"]) for r in rows]

    def append_workflow_step_log(self, log: WorkflowStepLog) -> WorkflowStepLog:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_step_logs (
                    log_id, run_id, workflow_id, node_id, status, log_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    log.log_id,
                    log.run_id,
                    log.workflow_id,
                    log.node_id,
                    log.status,
                    log.model_dump_json(),
                    log.created_at.isoformat(),
                ),
            )
            conn.commit()
        return log

    def list_workflow_step_logs(self, run_id: str) -> list[WorkflowStepLog]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT log_json FROM workflow_step_logs WHERE run_id = ? ORDER BY created_at ASC",
                (run_id,),
            ).fetchall()
        return [WorkflowStepLog.model_validate_json(r["log_json"]) for r in rows]

    def get_research_item(self, item_id: str) -> ResearchItem | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT item_json FROM research_items WHERE item_id = ?",
                (item_id,),
            ).fetchone()
        return ResearchItem.model_validate_json(row["item_json"]) if row else None

    def save_operator_user(self, *, username: str, password_hash: str, role: str = "operator") -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO operator_users (username, role, password_hash, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(username) DO UPDATE SET
                    role = excluded.role,
                    password_hash = excluded.password_hash
                """,
                (username, role, password_hash, utc_now().isoformat()),
            )
            conn.commit()

    def get_operator_user(self, username: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT username, role, password_hash, created_at FROM operator_users WHERE username = ?",
                (username,),
            ).fetchone()
        return dict(row) if row else None
