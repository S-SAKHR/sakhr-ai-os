"""Pydantic v2 contracts for SAKHR OS Media Library, Design Studio, Research, and Workflows."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from core.contracts import new_id, utc_now


class MediaType(str, Enum):
    VIDEO = "video"
    IMAGE = "image"
    AUDIO = "audio"
    SUBTITLE = "subtitle"
    DOCUMENT = "document"


class MediaLibraryItem(BaseModel):
    """Persisted media library asset metadata linked to cloud or local object storage."""

    model_config = ConfigDict(extra="forbid")

    asset_id: str = Field(default_factory=lambda: new_id("med"))
    project_id: str | None = None
    title: str = Field(..., min_length=1, max_length=200)
    folder: str = Field(default="general", min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list)
    media_type: MediaType = MediaType.VIDEO
    mime_type: str = Field(default="application/octet-stream", min_length=3, max_length=120)
    storage_provider: str = Field(default="local")
    storage_key: str = Field(..., min_length=1)
    size_bytes: int = Field(default=0, ge=0)
    sha256_hash: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class MediaLibraryCreateRequest(BaseModel):
    """JSON request to register or inline-store a media item."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=200)
    project_id: str | None = None
    folder: str = Field(default="general", min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list)
    media_type: MediaType = MediaType.DOCUMENT
    mime_type: str = Field(default="text/plain", min_length=3, max_length=120)
    filename: str | None = None
    inline_text: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class MediaLibraryUpdateRequest(BaseModel):
    """Partial metadata update for a media library item."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    folder: str | None = Field(default=None, min_length=1, max_length=80)
    tags: list[str] | None = None
    metadata: dict[str, Any] | None = None


class MediaPreviewResponse(BaseModel):
    """Presigned or local preview URL descriptor."""

    model_config = ConfigDict(extra="forbid")

    asset_id: str
    preview_url: str
    storage_provider: str
    cloud_status: str
    expires_in_seconds: int


class MediaFolderSummary(BaseModel):
    """Folder aggregation item for Media Library sidebar."""

    model_config = ConfigDict(extra="forbid")

    folder: str
    item_count: int


class DesignTokens(BaseModel):
    """Hybrid Design System tokens persisted for ThemeProvider and DesignStudioPanel."""

    model_config = ConfigDict(extra="forbid")

    color_scheme: str = Field(default="dark", pattern="^(dark|light)$")
    bg_canvas: str = "#070b14"
    bg_surface: str = "#0d1424"
    bg_elevated: str = "#131d33"
    accent_primary: str = "#38bdf8"
    accent_secondary: str = "#8b5cf6"
    accent_emerald: str = "#10b981"
    accent_amber: str = "#f59e0b"
    accent_magenta: str = "#ec4899"
    text_primary: str = "#f1f5f9"
    text_muted: str = "#94a3b8"
    border_radius_px: int = Field(default=12, ge=0, le=32)
    glow_intensity: float = Field(default=0.65, ge=0.0, le=1.0)
    surface_opacity: float = Field(default=0.88, ge=0.4, le=1.0)
    glass_blur_px: int = Field(default=16, ge=0, le=40)
    density: str = Field(default="comfortable", pattern="^(compact|comfortable|spacious)$")
    font_scale: float = Field(default=1.0, ge=0.85, le=1.25)
    reduced_motion: bool = False


class DesignProfile(BaseModel):
    """Persisted Design Studio profile for the SAKHR Web OS."""

    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(default="default", min_length=1, max_length=64)
    name: str = Field(default="SAKHR Hybrid Midnight", min_length=1, max_length=120)
    theme_mode: str = Field(
        default="command-midnight",
        pattern="^(command-midnight|studio-obsidian|youtube-cobalt|aurora-graph)$",
    )
    tokens: DesignTokens = Field(default_factory=DesignTokens)
    updated_by: str = Field(default="local_dev_operator", min_length=1, max_length=100)
    updated_at: datetime = Field(default_factory=utc_now)


class DesignProfileUpdateRequest(BaseModel):
    """Payload to update and persist the active DesignProfile."""

    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(default="default", min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    theme_mode: str = Field(
        ...,
        pattern="^(command-midnight|studio-obsidian|youtube-cobalt|aurora-graph)$",
    )
    tokens: DesignTokens
    updated_by: str | None = None


class ResearchItem(BaseModel):
    """Discovered scientific paper or RSS intelligence item."""

    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(default_factory=lambda: new_id("res"))
    source: str = Field(..., pattern="^(arxiv|rss)$")
    external_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    summary: str = ""
    url: str = Field(..., min_length=1)
    authors: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    published_at: str | None = None
    fetched_at: datetime = Field(default_factory=utc_now)


class ArxivDiscoverRequest(BaseModel):
    """Request to query the live public arXiv Atom API."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=2, max_length=200)
    max_results: int = Field(default=6, ge=1, le=25)


class RssDiscoverRequest(BaseModel):
    """Request to fetch a public RSS/Atom feed."""

    model_config = ConfigDict(extra="forbid")

    feed_url: str = Field(..., min_length=10, max_length=500)
    max_results: int = Field(default=8, ge=1, le=25)


class ResearchDiscoverResponse(BaseModel):
    """Honest discovery response reporting live fetch status and errors if upstream fails."""

    model_config = ConfigDict(extra="forbid")

    source: str
    fetch_status: str
    fetched_count: int
    items: list[ResearchItem]
    error_detail: str | None = None


class WorkflowNodePosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float


class WorkflowNode(BaseModel):
    """Node inside the visual DAG Workflow Editor."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1, max_length=80)
    type: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=120)
    position: WorkflowNodePosition
    config: dict[str, Any] = Field(default_factory=dict)


class WorkflowEdge(BaseModel):
    """Directed edge between workflow DAG nodes."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1, max_length=80)
    source: str = Field(..., min_length=1, max_length=80)
    target: str = Field(..., min_length=1, max_length=80)
    source_handle: str | None = None
    target_handle: str | None = None


class WorkflowDefinition(BaseModel):
    """Persisted visual DAG workflow definition."""

    model_config = ConfigDict(extra="forbid")

    workflow_id: str = Field(default_factory=lambda: new_id("wf"))
    name: str = Field(..., min_length=2, max_length=160)
    description: str = Field(default="", max_length=600)
    nodes: list[WorkflowNode] = Field(default_factory=list)
    edges: list[WorkflowEdge] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class WorkflowCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=160)
    description: str = Field(default="", max_length=600)
    nodes: list[WorkflowNode] = Field(default_factory=list)
    edges: list[WorkflowEdge] = Field(default_factory=list)


class WorkflowUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=600)
    nodes: list[WorkflowNode] | None = None
    edges: list[WorkflowEdge] | None = None


class WorkflowRunEvent(BaseModel):
    """Single execution step event emitted during a workflow run and streamed via SSE."""

    model_config = ConfigDict(extra="forbid")

    seq: int
    node_id: str
    node_label: str
    node_type: str
    status: str
    capability_status: str = "LIVE"
    message: str
    output: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)


class WorkflowRunRecord(BaseModel):
    """Persisted workflow execution trace."""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(default_factory=lambda: new_id("wfrun"))
    workflow_id: str
    status: str = Field(default="COMPLETED")
    trigger_source: str = Field(default="operator")
    pending_node_id: str | None = None
    node_states: dict[str, str] = Field(default_factory=dict)
    events: list[WorkflowRunEvent] = Field(default_factory=list)
    output: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime = Field(default_factory=utc_now)
    finished_at: datetime | None = None


class WorkflowStepLog(BaseModel):
    """Durable node-level execution log row stored in workflow_step_logs."""

    model_config = ConfigDict(extra="forbid")

    log_id: str = Field(default_factory=lambda: new_id("wflog"))
    run_id: str
    workflow_id: str
    node_id: str
    node_label: str
    node_type: str
    attempt: int = 1
    status: str
    capability_status: str = "LIVE"
    message: str
    output: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class WorkflowStepApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved: bool = True
    reviewer: str = Field(default="operator", min_length=2, max_length=80)
    notes: str = Field(default="", max_length=500)


class WorkflowRunTriggerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trigger_source: str = Field(default="operator", min_length=1, max_length=80)
    inputs: dict[str, Any] = Field(default_factory=dict)


class ResearchTagsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tags: list[str] = Field(default_factory=list)


class ResearchToProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_title: str | None = Field(default=None, min_length=2, max_length=140)
    target_duration_seconds: int = Field(default=60, ge=15, le=3600)
