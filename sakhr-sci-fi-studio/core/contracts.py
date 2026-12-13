"""Typed Pydantic contracts for sakhr-sci-fi-studio (Schema v1.0.0)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1.0.0"


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    """Generate a prefixed deterministic-format identifier."""
    return f"{prefix}_{uuid4().hex[:12]}"


class JobState(str, Enum):
    """Deterministic orchestrator lifecycle states."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ApprovalStatus(str, Enum):
    """Decision state for human-in-the-loop approval gates."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class TargetFormat(str, Enum):
    """Supported production output formats."""

    YOUTUBE_SHORT = "youtube_short"
    SHORT_FILM = "short_film"
    EPISODIC_PILOT = "episodic_pilot"
    EXPLAINER = "explainer"


class ShotType(str, Enum):
    """Standard cinematic shot framing types."""

    ESTABLISHING = "establishing"
    WIDE = "wide"
    MEDIUM = "medium"
    CLOSE_UP = "close_up"
    TRACKING = "tracking"
    POV = "pov"


class Modality(str, Enum):
    """Supported AI model modalities across Milestone 1 and Milestone 2."""

    TEXT = "text"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    KEYFRAME_IMAGE = "keyframe_image"
    VIDEO_T2V = "video_t2v"
    VIDEO_I2V = "video_i2v"
    PROGRESSIVE_VIDEO = "progressive_video"
    TTS_VOICE = "tts_voice"
    MUSIC_SFX = "music_sfx"
    POST_ASSEMBLY = "post_assembly"


class QuotaMetadata(BaseModel):
    """Explicit rate-limit, budget, and quota metadata for a model entry."""

    model_config = ConfigDict(extra="forbid")

    free_tier_available: bool
    cost_tier: str = Field(..., min_length=1, description="e.g. 'free-local', 'free-tier', 'paid'")
    requests_per_minute: int | None = Field(default=None, ge=0)
    daily_request_limit: int | None = Field(default=None, ge=0)
    notes: str = Field(..., min_length=1)


class ModelEntry(BaseModel):
    """Explicit registry entry for an AI model or deterministic fallback."""

    model_config = ConfigDict(extra="forbid")

    model_id: str = Field(..., min_length=2)
    provider: str = Field(..., min_length=2)
    display_name: str = Field(..., min_length=2)
    modality: Modality
    license: str = Field(..., min_length=2)
    license_notes: str = Field(..., min_length=1)
    commercial_allowed: bool = True
    vram_required_gb: float = Field(default=0.0, ge=0.0)
    requires_gpu_worker: bool = False
    quota: QuotaMetadata
    local_capable: bool = False
    enabled_in_milestone_1: bool = False
    enabled_in_milestone_2: bool = False
    requires_api_key_env: str | None = None
    capabilities: list[str] = Field(default_factory=list)


class ProjectManifest(BaseModel):
    """Top-level manifest describing a sci-fi production project."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    project_id: str = Field(default_factory=lambda: new_id("proj"))
    title: str = Field(..., min_length=2, max_length=140)
    logline: str = Field(..., min_length=10, max_length=600)
    genre: str = Field(default="sci-fi", min_length=2, max_length=60)
    target_format: TargetFormat = TargetFormat.SHORT_FILM
    target_duration_seconds: int = Field(default=90, ge=15, le=3600)
    visual_style: str = Field(..., min_length=3, max_length=300)
    themes: list[str] = Field(default_factory=list, min_length=1)
    created_at: datetime = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CharacterSpec(BaseModel):
    """Consistent character bible specification for narrative continuity."""

    model_config = ConfigDict(extra="forbid")

    character_id: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    role: str = Field(..., min_length=2, max_length=60)
    archetype: str = Field(..., min_length=2, max_length=100)
    visual_description: str = Field(..., min_length=10, max_length=600)
    voice_profile: str = Field(..., min_length=3, max_length=250)
    motivations: list[str] = Field(default_factory=list, min_length=1)
    constraints: list[str] = Field(default_factory=list)


class EnvironmentSpec(BaseModel):
    """World/location specification for visual and atmospheric continuity."""

    model_config = ConfigDict(extra="forbid")

    environment_id: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=120)
    setting_type: str = Field(..., min_length=2, max_length=80)
    era_or_tech_level: str = Field(..., min_length=2, max_length=120)
    atmosphere: str = Field(..., min_length=5, max_length=400)
    lighting_palette: str = Field(..., min_length=3, max_length=200)
    key_landmarks: list[str] = Field(default_factory=list, min_length=1)
    audio_ambience: str = Field(..., min_length=3, max_length=250)


class ShotSpec(BaseModel):
    """Atomic storyboard shot unit inside a scene."""

    model_config = ConfigDict(extra="forbid")

    shot_id: str = Field(..., min_length=2, max_length=64)
    shot_number: int = Field(..., ge=1)
    shot_type: ShotType
    camera_movement: str = Field(..., min_length=2, max_length=120)
    duration_seconds: float = Field(..., gt=0.5, le=120.0)
    visual_prompt: str = Field(..., min_length=10, max_length=800)
    dialogue_or_narration: str = Field(default="", max_length=800)
    character_ids: list[str] = Field(default_factory=list)
    audio_cues: list[str] = Field(default_factory=list)


class SceneSpec(BaseModel):
    """Structured scene containing screenplay beats and storyboard shots."""

    model_config = ConfigDict(extra="forbid")

    scene_id: str = Field(..., min_length=2, max_length=64)
    scene_number: int = Field(..., ge=1)
    title: str = Field(..., min_length=2, max_length=140)
    environment_id: str = Field(..., min_length=2, max_length=64)
    summary: str = Field(..., min_length=10, max_length=600)
    dramatic_beat: str = Field(..., min_length=3, max_length=200)
    screenplay_text: str = Field(..., min_length=20, max_length=6000)
    shots: list[ShotSpec] = Field(..., min_length=1)
    estimated_duration_seconds: float = Field(..., gt=0.0)

    @model_validator(mode="after")
    def _validate_shot_numbers(self) -> SceneSpec:
        numbers = [shot.shot_number for shot in self.shots]
        if len(numbers) != len(set(numbers)):
            raise ValueError("Shot numbers within a scene must be unique.")
        return self


class ResearchDossier(BaseModel):
    """Structured worldbuilding & scientific plausibility brief from ResearchAgent."""

    model_config = ConfigDict(extra="forbid")

    core_premise: str = Field(..., min_length=10, max_length=1000)
    scientific_anchors: list[str] = Field(..., min_length=1)
    visual_references: list[str] = Field(..., min_length=1)
    narrative_risks: list[str] = Field(default_factory=list)


class SceneDatabase(BaseModel):
    """Validated multi-scene movie blueprint and Scene Database output."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    manifest: ProjectManifest
    research: ResearchDossier
    characters: list[CharacterSpec] = Field(..., min_length=1)
    environments: list[EnvironmentSpec] = Field(..., min_length=1)
    scenes: list[SceneSpec] = Field(..., min_length=1)
    generated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _validate_referential_integrity(self) -> SceneDatabase:
        env_ids = {env.environment_id for env in self.environments}
        char_ids = {char.character_id for char in self.characters}
        scene_nums: set[int] = set()

        for scene in self.scenes:
            if scene.scene_number in scene_nums:
                raise ValueError(f"Duplicate scene_number: {scene.scene_number}")
            scene_nums.add(scene.scene_number)
            if scene.environment_id not in env_ids:
                raise ValueError(
                    f"Scene {scene.scene_id} references unknown environment_id '{scene.environment_id}'"
                )
            for shot in scene.shots:
                for cid in shot.character_ids:
                    if cid not in char_ids:
                        raise ValueError(
                            f"Shot {shot.shot_id} references unknown character_id '{cid}'"
                        )
        return self


class ApprovalRequest(BaseModel):
    """Human-in-the-loop approval record required before sensitive actions."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str = Field(default_factory=lambda: new_id("appr"))
    job_id: str = Field(..., min_length=3)
    stage: str = Field(..., min_length=2, max_length=80)
    requested_action: str = Field(..., min_length=3, max_length=300)
    reason: str = Field(..., min_length=5, max_length=500)
    requested_by: str = Field(default="orchestrator", min_length=2, max_length=80)
    status: ApprovalStatus = ApprovalStatus.PENDING
    reviewer: str | None = None
    decision_notes: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    decided_at: datetime | None = None
    expires_at: datetime | None = None


class ApprovalDecision(BaseModel):
    """Payload to approve or reject a pending approval gate."""

    model_config = ConfigDict(extra="forbid")

    approved: bool
    reviewer: str = Field(..., min_length=2, max_length=80)
    decision_notes: str = Field(default="", max_length=500)


class ProductionJobRequest(BaseModel):
    """Cross-service contract for submitting a sci-fi production job."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    idempotency_key: str = Field(..., min_length=8, max_length=128)
    project_title: str = Field(..., min_length=2, max_length=140)
    prompt: str = Field(..., min_length=10, max_length=3000)
    target_format: TargetFormat = TargetFormat.SHORT_FILM
    target_duration_seconds: int = Field(default=90, ge=15, le=3600)
    requested_by: str = Field(default="sakhr-youtube-manager", min_length=2, max_length=100)
    require_human_approval: bool = True
    pre_approved_by: str | None = Field(default=None, max_length=100)
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class JobStateTransition(BaseModel):
    """Audit trail entry for a deterministic orchestrator state change."""

    model_config = ConfigDict(extra="forbid")

    from_state: JobState | None
    to_state: JobState
    stage: str
    reason: str
    timestamp: datetime = Field(default_factory=utc_now)


class ProductionJobStatus(BaseModel):
    """Full status snapshot returned for a production job."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    job_id: str = Field(default_factory=lambda: new_id("job"))
    idempotency_key: str
    project_id: str | None = None
    state: JobState = JobState.QUEUED
    current_stage: str = "queued"
    attempt_count: int = Field(default=0, ge=0)
    max_attempts: int = Field(default=3, ge=1)
    requires_approval: bool = True
    pending_approval: ApprovalRequest | None = None
    error_message: str | None = None
    scene_database_path: str | None = None
    history: list[JobStateTransition] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class AssetRecord(BaseModel):
    """Tracked media or reference asset stored in SQLite with integrity metadata."""

    model_config = ConfigDict(extra="forbid")

    asset_id: str = Field(default_factory=lambda: new_id("asset"))
    project_id: str = Field(..., min_length=2)
    scene_id: str | None = None
    shot_id: str | None = None
    asset_type: str = Field(..., min_length=2, max_length=60)
    file_path: str = Field(..., min_length=1)
    sha256_hash: str = Field(..., min_length=64, max_length=64)
    duration_seconds: float | None = Field(default=None, ge=0.0)
    license_tag: str = Field(..., min_length=2, max_length=120)
    model_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class AgentRunRecord(BaseModel):
    """Execution audit log for an autonomous agent step."""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(default_factory=lambda: new_id("run"))
    job_id: str | None = None
    project_id: str | None = None
    agent_name: str = Field(..., min_length=2, max_length=100)
    stage: str = Field(..., min_length=2, max_length=80)
    status: str = Field(..., min_length=2, max_length=40)
    model_id: str | None = None
    duration_ms: int = Field(default=0, ge=0)
    summary: str = Field(default="", max_length=600)
    created_at: datetime = Field(default_factory=utc_now)


class ModelQuotaUsageRecord(BaseModel):
    """Tracked quota consumption entry per model and UTC date window."""

    model_config = ConfigDict(extra="forbid")

    model_id: str = Field(..., min_length=2)
    usage_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    request_count: int = Field(default=0, ge=0)
    updated_at: datetime = Field(default_factory=utc_now)


class ProducedAssetInfo(BaseModel):
    """Lightweight asset summary returned in cross-service production bundles."""

    model_config = ConfigDict(extra="forbid")

    asset_id: str
    asset_type: str
    file_path: str
    sha256_hash: str
    duration_seconds: float | None = None
    license_tag: str


class ShotProgressSummary(BaseModel):
    """Progress snapshot for shot planning & rendering inside a bundle."""

    model_config = ConfigDict(extra="forbid")

    total_shots: int = Field(..., ge=0)
    completed_shots: int = Field(..., ge=0)
    failed_shots: int = Field(default=0, ge=0)
    strategy_breakdown: dict[str, int] = Field(default_factory=dict)


class ProductionBundleRequest(BaseModel):
    """Milestone 2 cross-service request for a multi-scene video + SRT + thumbnail bundle."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    idempotency_key: str = Field(..., min_length=8, max_length=128)
    project_title: str = Field(..., min_length=2, max_length=140)
    prompt: str = Field(..., min_length=10, max_length=3000)
    target_format: TargetFormat = TargetFormat.SHORT_FILM
    target_duration_seconds: int = Field(default=24, ge=15, le=3600)
    commercial_required: bool = True
    available_vram_gb: float = Field(default=0.0, ge=0.0)
    requested_by: str = Field(default="sakhr-youtube-manager", min_length=2, max_length=100)
    require_human_approval: bool = True
    pre_approved_by: str | None = Field(default=None, max_length=100)
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProductionBundleStatus(BaseModel):
    """Cross-service status response for a Milestone 2 video bundle job."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    bundle_job_id: str = Field(default_factory=lambda: new_id("bundle"))
    idempotency_key: str
    project_id: str | None = None
    state: JobState = JobState.QUEUED
    current_stage: str = "queued"
    shot_progress: ShotProgressSummary = Field(
        default_factory=lambda: ShotProgressSummary(total_shots=0, completed_shots=0)
    )
    qa_passed: bool = False
    qa_report: dict[str, Any] = Field(default_factory=dict)
    video_asset: ProducedAssetInfo | None = None
    subtitle_asset: ProducedAssetInfo | None = None
    thumbnail_asset: ProducedAssetInfo | None = None
    scene_database_path: str | None = None
    pending_approval: ApprovalRequest | None = None
    error_message: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
