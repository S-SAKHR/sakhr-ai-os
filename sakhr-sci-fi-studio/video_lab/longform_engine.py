"""Hybrid long-form shot planning, checkpoint/resume, and CPU synthetic plate engine."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from enum import Enum
from pathlib import Path

from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field

from core.contracts import AssetRecord, Modality, SceneDatabase, ShotType, utc_now
from creative_studio.continuity import ContinuityManifest, ContinuityShotAnchor
from memory.repository import StudioRepository, compute_sha256
from video_lab.router import ModelRouter, ModelRoutingRequest
from video_lab.worker_packet import GPUWorkerPacket, WorkerShotTask


class ShotExecutionStrategy(str, Enum):
    """Supported shot rendering strategies in the hybrid long-form engine."""

    KEYFRAME_TO_VIDEO = "keyframe_to_video"
    PROGRESSIVE_CONTINUATION = "progressive_continuation"
    MOTION_PAN_ZOOM_PLATE = "motion_pan_zoom_plate"


class PlannedShot(BaseModel):
    """Single shot entry in a decomposed long-form execution plan."""

    model_config = ConfigDict(extra="forbid")

    shot_id: str
    scene_id: str
    global_index: int
    environment_id: str
    strategy: ShotExecutionStrategy
    target_modality: Modality
    routed_model_id: str
    license_tag: str
    visual_prompt: str
    duration_seconds: float = Field(..., gt=0.0)
    prev_shot_last_frame: str | None = None
    expected_last_frame_path: str
    status: str = Field(default="pending", pattern="^(pending|completed|failed)$")
    keyframe_path: str | None = None
    clip_path: str | None = None
    sha256_hash: str | None = None


class ShotExecutionPlan(BaseModel):
    """Ordered multi-scene shot execution plan with checkpoint tracking."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    total_duration_seconds: float
    shots: list[PlannedShot] = Field(default_factory=list)


class LongformCheckpoint(BaseModel):
    """Persisted checkpoint allowing resume from the next pending shot."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    completed_shots: dict[str, PlannedShot] = Field(default_factory=dict)
    updated_at: str = Field(default_factory=lambda: utc_now().isoformat())


class LongformVideoEngine:
    """Decomposes SceneDatabase into mixed shot strategies with checkpoint/resume."""

    def __init__(
        self,
        router: ModelRouter,
        repository: StudioRepository | None = None,
        ffmpeg_bin: str | None = None,
    ) -> None:
        self.router = router
        self.repository = repository
        self.ffmpeg_bin = ffmpeg_bin if ffmpeg_bin is not None else shutil.which("ffmpeg")

    def plan_shots(
        self,
        scene_db: SceneDatabase,
        continuity: ContinuityManifest,
        *,
        commercial_required: bool = True,
        available_vram_gb: float = 0.0,
    ) -> ShotExecutionPlan:
        """Create a deterministic mixed-strategy execution plan across all scenes."""
        shot_lookup = {
            (scene.scene_id, shot.shot_id): shot
            for scene in scene_db.scenes
            for shot in scene.shots
        }
        planned: list[PlannedShot] = []
        prev_env_id: str | None = None
        total_duration = 0.0

        for anchor in continuity.shot_anchors:
            shot = shot_lookup[(anchor.scene_id, anchor.shot_id)]
            strategy, modality = self._select_strategy(
                shot_type=shot.shot_type,
                anchor=anchor,
                prev_env_id=prev_env_id,
            )
            decision = self.router.route(
                ModelRoutingRequest(
                    modality=modality,
                    commercial_required=commercial_required,
                    available_vram_gb=available_vram_gb,
                ),
                record_usage=True,
            )
            planned.append(
                PlannedShot(
                    shot_id=shot.shot_id,
                    scene_id=anchor.scene_id,
                    global_index=anchor.global_index,
                    environment_id=anchor.environment_id,
                    strategy=strategy,
                    target_modality=modality,
                    routed_model_id=decision.selected_model.model_id,
                    license_tag=decision.selected_model.license,
                    visual_prompt=(
                        f"{shot.visual_prompt} | Env: {anchor.canonical_environment_ref.canonical_prompt}"
                    ),
                    duration_seconds=shot.duration_seconds,
                    prev_shot_last_frame=anchor.prev_shot_last_frame,
                    expected_last_frame_path=anchor.expected_last_frame_path,
                )
            )
            prev_env_id = anchor.environment_id
            total_duration += shot.duration_seconds

        return ShotExecutionPlan(
            project_id=scene_db.manifest.project_id,
            total_duration_seconds=round(total_duration, 3),
            shots=planned,
        )

    @staticmethod
    def _select_strategy(
        shot_type: ShotType,
        anchor: ContinuityShotAnchor,
        prev_env_id: str | None,
    ) -> tuple[ShotExecutionStrategy, Modality]:
        if anchor.global_index == 0:
            return ShotExecutionStrategy.MOTION_PAN_ZOOM_PLATE, Modality.VIDEO_T2V
        if prev_env_id == anchor.environment_id and anchor.prev_shot_last_frame is not None:
            return ShotExecutionStrategy.PROGRESSIVE_CONTINUATION, Modality.PROGRESSIVE_VIDEO
        if shot_type == ShotType.POV:
            return ShotExecutionStrategy.MOTION_PAN_ZOOM_PLATE, Modality.VIDEO_T2V
        return ShotExecutionStrategy.KEYFRAME_TO_VIDEO, Modality.VIDEO_I2V

    def execute_plan(
        self,
        plan: ShotExecutionPlan,
        work_dir: Path | str,
        *,
        stop_after_shots: int | None = None,
        width: int = 640,
        height: int = 360,
        fps: int = 12,
    ) -> ShotExecutionPlan:
        """Render planned shots on CPU with checkpoint/resume support."""
        target_dir = Path(work_dir)
        clips_dir = target_dir / "clips"
        frames_dir = target_dir / "frames"
        clips_dir.mkdir(parents=True, exist_ok=True)
        frames_dir.mkdir(parents=True, exist_ok=True)

        checkpoint_path = target_dir / "checkpoint.json"
        checkpoint = (
            LongformCheckpoint.model_validate_json(checkpoint_path.read_text(encoding="utf-8"))
            if checkpoint_path.exists()
            else LongformCheckpoint(project_id=plan.project_id)
        )

        newly_rendered = 0
        for idx, shot in enumerate(plan.shots):
            if shot.shot_id in checkpoint.completed_shots:
                cached = checkpoint.completed_shots[shot.shot_id]
                if cached.clip_path and Path(cached.clip_path).exists():
                    plan.shots[idx] = cached
                    continue

            if stop_after_shots is not None and newly_rendered >= stop_after_shots:
                break

            keyframe_path = frames_dir / f"{shot.scene_id}_{shot.shot_id}_keyframe.png"
            last_frame_path = Path(shot.expected_last_frame_path)
            last_frame_path.parent.mkdir(parents=True, exist_ok=True)

            self._render_synthetic_plate(
                out_path=keyframe_path,
                shot=shot,
                phase=0.0,
                width=width,
                height=height,
            )
            self._render_synthetic_plate(
                out_path=last_frame_path,
                shot=shot,
                phase=1.0,
                width=width,
                height=height,
            )

            clip_path = clips_dir / f"{shot.global_index:03d}_{shot.scene_id}_{shot.shot_id}.mp4"
            if self.ffmpeg_bin:
                self._render_mp4_from_plate(
                    ffmpeg_bin=self.ffmpeg_bin,
                    image_path=keyframe_path,
                    out_clip=clip_path,
                    duration_seconds=shot.duration_seconds,
                    fps=fps,
                    strategy=shot.strategy,
                )
                digest = compute_sha256(clip_path)
                recorded_clip_path = str(clip_path)
            else:
                # Graceful diagnostic fallback when ffmpeg is absent: preserve synthetic frame bundle
                digest = compute_sha256(keyframe_path)
                recorded_clip_path = str(keyframe_path)

            shot.keyframe_path = str(keyframe_path)
            shot.clip_path = recorded_clip_path
            shot.sha256_hash = digest
            shot.status = "completed"

            if self.repository is not None:
                self.repository.register_asset(
                    AssetRecord(
                        project_id=plan.project_id,
                        scene_id=shot.scene_id,
                        shot_id=shot.shot_id,
                        asset_type="shot_clip" if self.ffmpeg_bin else "shot_keyframe_plate",
                        file_path=recorded_clip_path,
                        sha256_hash=digest,
                        duration_seconds=shot.duration_seconds,
                        license_tag=shot.license_tag,
                        model_id=shot.routed_model_id,
                        metadata={"strategy": shot.strategy.value},
                    )
                )

            checkpoint.completed_shots[shot.shot_id] = shot
            checkpoint.updated_at = utc_now().isoformat()
            checkpoint_path.write_text(
                json.dumps(checkpoint.model_dump(mode="json"), indent=2),
                encoding="utf-8",
            )
            newly_rendered += 1

        return plan

    @staticmethod
    def _render_synthetic_plate(
        *,
        out_path: Path,
        shot: PlannedShot,
        phase: float,
        width: int,
        height: int,
    ) -> None:
        """Draw a deterministic sci-fi test plate with visual variance and telemetry HUD."""
        img = Image.new("RGB", (width, height), color=(10, 16, 28))
        draw = ImageDraw.Draw(img)

        # Deterministic horizon gradient & orbital arc
        for y in range(0, height, 4):
            tone = int(14 + 28 * (y / height))
            draw.line([(0, y), (width, y)], fill=(tone, tone + 8, tone + 24), width=4)

        shift = int(phase * 48) + (shot.global_index * 23)
        for i in range(18):
            sx = (i * 73 + shift) % width
            sy = (i * 41 + shot.global_index * 17) % (height // 2)
            draw.ellipse([sx, sy, sx + 3, sy + 3], fill=(220, 235, 255))

        # Orbital planet & solar ring
        cx = 160 + (shift % 140)
        cy = height // 2
        draw.ellipse([cx - 55, cy - 55, cx + 55, cy + 55], fill=(38, 72, 118), outline=(235, 168, 68), width=3)
        draw.arc([cx - 95, cy - 22, cx + 95, cy + 22], start=10, end=170, fill=(245, 190, 90), width=2)

        # Telemetry HUD box
        draw.rectangle([16, 16, width - 16, height - 16], outline=(70, 140, 180), width=2)
        draw.text((28, 28), f"SAKHR M2 | {shot.scene_id.upper()} / {shot.shot_id.upper()}", fill=(245, 198, 92))
        draw.text((28, 52), f"STRATEGY: {shot.strategy.value}", fill=(170, 225, 255))
        draw.text((28, 74), f"MODEL: {shot.routed_model_id}", fill=(170, 225, 255))
        if shot.prev_shot_last_frame:
            draw.text((28, height - 42), "CONTINUITY: LINKED prev_shot_last_frame", fill=(120, 240, 165))
        else:
            draw.text((28, height - 42), "CONTINUITY: OPENING ANCHOR", fill=(200, 210, 230))

        img.save(out_path, format="PNG")

    @staticmethod
    def _render_mp4_from_plate(
        *,
        ffmpeg_bin: str,
        image_path: Path,
        out_clip: Path,
        duration_seconds: float,
        fps: int,
        strategy: ShotExecutionStrategy,
    ) -> None:
        """Encode a deterministic short MP4 clip from a synthetic plate using FFmpeg."""
        vf = "scale=640:360,format=yuv420p"
        if strategy == ShotExecutionStrategy.MOTION_PAN_ZOOM_PLATE:
            vf = "scale=720:405,crop=640:360:x='min(80,t*12)':y='22',format=yuv420p"
        elif strategy == ShotExecutionStrategy.PROGRESSIVE_CONTINUATION:
            vf = "scale=640:360,fade=t=in:st=0:d=0.25,format=yuv420p"

        cmd = [
            ffmpeg_bin,
            "-y",
            "-loop",
            "1",
            "-i",
            str(image_path),
            "-t",
            f"{duration_seconds:.3f}",
            "-r",
            str(fps),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            str(out_clip),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg shot render failed for {out_clip}: {proc.stderr}")

    @staticmethod
    def build_worker_packet(
        plan: ShotExecutionPlan,
        job_id: str,
        target_model_id: str = "wan-2.2",
        license_tag: str = "Apache-2.0",
        commercial_required: bool = True,
    ) -> GPUWorkerPacket:
        """Export a ShotExecutionPlan into an async GPUWorkerPacket for Colab/Kaggle."""
        tasks = [
            WorkerShotTask(
                shot_id=shot.shot_id,
                scene_id=shot.scene_id,
                strategy=shot.strategy.value,
                target_model_id=target_model_id,
                visual_prompt=shot.visual_prompt,
                duration_seconds=shot.duration_seconds,
                seed=1000 + shot.global_index,
                reference_image_relpath=shot.keyframe_path,
                prev_shot_last_frame_relpath=shot.prev_shot_last_frame,
            )
            for shot in plan.shots
        ]
        return GPUWorkerPacket(
            project_id=plan.project_id,
            job_id=job_id,
            target_model_id=target_model_id,
            license_tag=license_tag,
            commercial_required=commercial_required,
            tasks=tasks,
        )
