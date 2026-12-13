"""Abstract repository interface for durable persistence (SQLite or PostgreSQL + pgvector)."""

from __future__ import annotations

from abc import ABC, abstractmethod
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


class AbstractStudioRepository(ABC):
    """Storage abstraction separating domain logic from SQLite/PostgreSQL backend details."""

    @abstractmethod
    def save_job(
        self,
        status: ProductionJobStatus,
        request: ProductionJobRequest | None = None,
    ) -> None:
        """Persist a production job status and optional request payload."""

    @abstractmethod
    def get_job(self, job_id: str) -> ProductionJobStatus | None:
        """Retrieve a production job status by job_id."""

    @abstractmethod
    def get_job_by_idempotency_key(self, idempotency_key: str) -> ProductionJobStatus | None:
        """Retrieve a production job status by idempotency_key."""

    @abstractmethod
    def get_job_request(self, job_id: str) -> ProductionJobRequest | None:
        """Retrieve the original job request payload."""

    @abstractmethod
    def list_jobs(self) -> list[ProductionJobStatus]:
        """List all tracked jobs ordered newest first."""

    @abstractmethod
    def save_scene_database(self, scene_db: SceneDatabase) -> Path:
        """Persist a SceneDatabase across normalized entities and JSON export."""

    @abstractmethod
    def get_scene_database(self, project_id: str) -> SceneDatabase | None:
        """Reconstruct or load a SceneDatabase by project_id."""

    @abstractmethod
    def list_scene_databases(self) -> list[SceneDatabase]:
        """List all stored SceneDatabase projects ordered newest first."""

    @abstractmethod
    def register_asset(self, asset: AssetRecord) -> AssetRecord:
        """Persist a produced or reference asset record."""

    @abstractmethod
    def get_asset(self, asset_id: str) -> AssetRecord | None:
        """Retrieve a single asset record by asset_id."""

    @abstractmethod
    def list_assets(
        self,
        project_id: str,
        asset_type: str | None = None,
    ) -> list[AssetRecord]:
        """List assets belonging to a project."""

    @abstractmethod
    def record_agent_run(self, run: AgentRunRecord) -> AgentRunRecord:
        """Persist an agent execution audit record."""

    @abstractmethod
    def list_agent_runs(self, project_id: str | None = None) -> list[AgentRunRecord]:
        """List recorded agent runs, optionally filtered by project_id."""

    @abstractmethod
    def increment_model_quota(
        self,
        model_id: str,
        usage_date: str,
        count: int = 1,
    ) -> ModelQuotaUsageRecord:
        """Increment and return quota usage for a model on a UTC date."""

    @abstractmethod
    def get_model_quota_usage(self, model_id: str, usage_date: str) -> int:
        """Return total request count recorded for a model on a UTC date."""

    @abstractmethod
    def list_model_quota_usage(self, usage_date: str | None = None) -> list[ModelQuotaUsageRecord]:
        """List recorded model quota usage entries."""

    @abstractmethod
    def save_approval(self, approval: ApprovalRequest) -> None:
        """Persist an approval record independently or alongside a job."""

    @abstractmethod
    def get_approval(self, approval_id: str) -> ApprovalRequest | None:
        """Fetch an approval record by approval_id."""

    @abstractmethod
    def list_approvals(self, job_id: str | None = None) -> list[ApprovalRequest]:
        """List approval records, optionally filtered by job_id."""

    @abstractmethod
    def save_bundle_job(
        self,
        status: ProductionBundleStatus,
        request: ProductionBundleRequest | None = None,
    ) -> None:
        """Persist a Milestone 2 production bundle status and optional request."""

    @abstractmethod
    def get_bundle_job(self, bundle_job_id: str) -> ProductionBundleStatus | None:
        """Retrieve a production bundle status by bundle_job_id."""

    @abstractmethod
    def get_bundle_job_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> ProductionBundleStatus | None:
        """Retrieve a production bundle status by idempotency_key."""

    @abstractmethod
    def list_bundle_jobs(self) -> list[ProductionBundleStatus]:
        """List all tracked production bundle jobs ordered newest first."""

    @abstractmethod
    def upsert_entity_embedding(
        self,
        *,
        entity_type: str,
        entity_id: str,
        embedding: list[float],
        project_id: str | None = None,
    ) -> None:
        """Store a 1536-dim vector embedding for semantic retrieval."""

    @abstractmethod
    def search_similar_entities(
        self,
        embedding: list[float],
        *,
        entity_type: str = "project",
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Return nearest entities ordered by cosine similarity."""

    # --- Cloud OS Extensions (Media Library, Design Studio, Research, Workflows) ---

    @abstractmethod
    def save_media_item(self, item: MediaLibraryItem) -> MediaLibraryItem:
        """Create or update a media library item."""

    @abstractmethod
    def get_media_item(self, asset_id: str) -> MediaLibraryItem | None:
        """Retrieve a media library item by asset_id."""

    @abstractmethod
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
        """Search and filter media library items."""

    @abstractmethod
    def delete_media_item(self, asset_id: str) -> bool:
        """Delete a media library item by asset_id."""

    @abstractmethod
    def list_media_folders(self) -> list[MediaFolderSummary]:
        """Return folder names and item counts."""

    @abstractmethod
    def save_design_profile(self, profile: DesignProfile) -> DesignProfile:
        """Persist a DesignProfile."""

    @abstractmethod
    def get_design_profile(self, profile_id: str = "default") -> DesignProfile | None:
        """Retrieve a persisted DesignProfile."""

    @abstractmethod
    def save_research_items(self, items: list[ResearchItem]) -> list[ResearchItem]:
        """Upsert discovered research items by (source, external_id)."""

    @abstractmethod
    def list_research_items(
        self,
        *,
        source: str | None = None,
        q: str | None = None,
        limit: int = 50,
    ) -> list[ResearchItem]:
        """List discovered research items newest first."""

    @abstractmethod
    def save_workflow(self, workflow: WorkflowDefinition) -> WorkflowDefinition:
        """Create or update a WorkflowDefinition."""

    @abstractmethod
    def get_workflow(self, workflow_id: str) -> WorkflowDefinition | None:
        """Retrieve a WorkflowDefinition."""

    @abstractmethod
    def list_workflows(self) -> list[WorkflowDefinition]:
        """List all WorkflowDefinitions ordered newest first."""

    @abstractmethod
    def delete_workflow(self, workflow_id: str) -> bool:
        """Delete a WorkflowDefinition and cascading runs."""

    @abstractmethod
    def save_workflow_run(self, run: WorkflowRunRecord) -> WorkflowRunRecord:
        """Create or update a WorkflowRunRecord."""

    @abstractmethod
    def get_workflow_run(self, run_id: str) -> WorkflowRunRecord | None:
        """Retrieve a WorkflowRunRecord."""

    @abstractmethod
    def list_workflow_runs(self, workflow_id: str | None = None) -> list[WorkflowRunRecord]:
        """List WorkflowRunRecords ordered newest first."""

    @abstractmethod
    def append_workflow_step_log(self, log: WorkflowStepLog) -> WorkflowStepLog:
        """Persist a node-level workflow step execution log."""

    @abstractmethod
    def list_workflow_step_logs(self, run_id: str) -> list[WorkflowStepLog]:
        """List step execution logs for a workflow run ordered oldest first."""

    @abstractmethod
    def get_research_item(self, item_id: str) -> ResearchItem | None:
        """Retrieve a single research item by item_id."""

    @abstractmethod
    def save_operator_user(self, *, username: str, password_hash: str, role: str = "operator") -> None:
        """Persist an operator user credential record."""

    @abstractmethod
    def get_operator_user(self, username: str) -> dict[str, Any] | None:
        """Retrieve an operator user credential record."""
