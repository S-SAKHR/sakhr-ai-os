"""Async GPU Worker Packet export/import for external free GPU notebooks (Colab/Kaggle)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from core.contracts import SCHEMA_VERSION, new_id, utc_now
from memory.repository import atomic_write_text, compute_sha256


class WorkerShotTask(BaseModel):
    """Single shot rendering instruction serialized for an external GPU worker."""

    model_config = ConfigDict(extra="forbid")

    shot_id: str
    scene_id: str
    strategy: str
    target_model_id: str
    visual_prompt: str
    duration_seconds: float = Field(..., gt=0.0)
    seed: int = Field(default=42, ge=0)
    reference_image_relpath: str | None = None
    prev_shot_last_frame_relpath: str | None = None


class GPUWorkerPacket(BaseModel):
    """Self-contained export packet for dispatching shots to external Colab/Kaggle GPUs."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    packet_id: str = Field(default_factory=lambda: new_id("gpupkt"))
    project_id: str
    job_id: str
    target_model_id: str
    license_tag: str
    commercial_required: bool = True
    tasks: list[WorkerShotTask] = Field(..., min_length=1)
    reference_checksums: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class WorkerClipArtifact(BaseModel):
    """Clip output returned by an external GPU worker with SHA-256 verification."""

    model_config = ConfigDict(extra="forbid")

    shot_id: str
    clip_relpath: str
    last_frame_relpath: str | None = None
    sha256_hash: str = Field(..., min_length=64, max_length=64)
    duration_seconds: float = Field(..., gt=0.0)
    model_id: str
    license_tag: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class GPUWorkerResultPacket(BaseModel):
    """Completed result bundle imported back from an external GPU worker."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    packet_id: str
    project_id: str
    worker_runtime: str = Field(default="external-notebook", min_length=2)
    artifacts: list[WorkerClipArtifact] = Field(..., min_length=1)
    completed_at: datetime = Field(default_factory=utc_now)


class WorkerPacketIntegrityError(ValueError):
    """Raised when an imported GPUWorkerResultPacket fails checksum or ID validation."""


def export_worker_packet(packet: GPUWorkerPacket, export_dir: Path | str) -> Path:
    """Serialize a GPUWorkerPacket atomically into an export directory."""
    target_dir = Path(export_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / f"{packet.packet_id}.worker_packet.json"
    atomic_write_text(out_path, json.dumps(packet.model_dump(mode="json"), indent=2))
    return out_path


def load_worker_packet(packet_path: Path | str) -> GPUWorkerPacket:
    """Load and validate an exported GPUWorkerPacket JSON file."""
    return GPUWorkerPacket.model_validate_json(Path(packet_path).read_text(encoding="utf-8"))


def export_worker_result(result: GPUWorkerResultPacket, result_path: Path | str) -> Path:
    """Atomically write a GPUWorkerResultPacket JSON manifest."""
    path = Path(result_path)
    atomic_write_text(path, json.dumps(result.model_dump(mode="json"), indent=2))
    return path


def import_worker_result(
    expected_packet: GPUWorkerPacket,
    result_path: Path | str,
    artifacts_root: Path | str,
) -> GPUWorkerResultPacket:
    """Import and verify SHA-256 checksums + shot coverage for a worker result packet."""
    result = GPUWorkerResultPacket.model_validate_json(Path(result_path).read_text(encoding="utf-8"))
    if result.packet_id != expected_packet.packet_id:
        raise WorkerPacketIntegrityError(
            f"Packet ID mismatch: expected {expected_packet.packet_id}, got {result.packet_id}"
        )
    if result.project_id != expected_packet.project_id:
        raise WorkerPacketIntegrityError(
            f"Project ID mismatch: expected {expected_packet.project_id}, got {result.project_id}"
        )

    root = Path(artifacts_root)
    expected_shots = {task.shot_id for task in expected_packet.tasks}
    seen_shots: set[str] = set()

    for artifact in result.artifacts:
        if expected_packet.commercial_required and "non-commercial" in artifact.license_tag.lower():
            raise WorkerPacketIntegrityError(
                f"Artifact for shot '{artifact.shot_id}' carries non-commercial license '{artifact.license_tag}'."
            )
        clip_path = root / artifact.clip_relpath
        if not clip_path.exists():
            raise WorkerPacketIntegrityError(f"Missing clip file: {clip_path}")
        actual_hash = compute_sha256(clip_path)
        if actual_hash != artifact.sha256_hash:
            raise WorkerPacketIntegrityError(
                f"SHA-256 mismatch for {artifact.clip_relpath}: expected {artifact.sha256_hash}, got {actual_hash}"
            )
        seen_shots.add(artifact.shot_id)

    missing = expected_shots - seen_shots
    if missing:
        raise WorkerPacketIntegrityError(f"Result packet missing shots: {sorted(missing)}")

    return result
