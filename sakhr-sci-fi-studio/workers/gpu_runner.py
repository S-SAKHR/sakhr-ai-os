"""Portable external GPU worker harness (library + CLI) for Colab/Kaggle notebooks."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field

from core.contracts import AssetRecord
from core.models_registry import HardwareRequirementError, LicensePolicyError, ModelRegistry
from memory.base import AbstractStudioRepository
from memory.repository import atomic_write_text, compute_sha256
from video_lab.worker_packet import (
    GPUWorkerPacket,
    GPUWorkerResultPacket,
    WorkerClipArtifact,
    WorkerPacketIntegrityError,
    WorkerShotTask,
    export_worker_result,
    import_worker_result,
    load_worker_packet,
)

SUPPORTED_DIFFUSERS_MODELS: dict[str, dict[str, Any]] = {
    "wan-2.2": {"min_vram_gb": 24.0, "pipeline_hint": "WanPipeline", "supports_cpu_offload": True},
    "hunyuanvideo-1.5": {"min_vram_gb": 24.0, "pipeline_hint": "HunyuanVideoPipeline", "supports_cpu_offload": True},
    "framepack": {"min_vram_gb": 12.0, "pipeline_hint": "FramePackPipeline", "supports_cpu_offload": True},
    "flux-1-schnell": {"min_vram_gb": 12.0, "pipeline_hint": "FluxPipeline", "supports_cpu_offload": True},
}


class WorkerPreflightError(RuntimeError):
    """Raised when pre-flight SHA-256 or commercial license checks fail."""


class WorkerAdapter(ABC):
    """Pluggable shot execution backend for GPUWorkerExecutor."""

    runtime_name: str = "abstract"

    @abstractmethod
    def render_task(
        self,
        *,
        packet: GPUWorkerPacket,
        task: WorkerShotTask,
        output_dir: Path,
    ) -> WorkerClipArtifact:
        """Render a single WorkerShotTask and return a SHA-256-verified artifact."""


class DryRunCPUAdapter(WorkerAdapter):
    """Deterministic CPU-safe synthetic plate/clip adapter for offline verification."""

    runtime_name = "dry-run-cpu"

    def __init__(self, ffmpeg_bin: str | None = None) -> None:
        self.ffmpeg_bin = ffmpeg_bin if ffmpeg_bin is not None else shutil.which("ffmpeg")

    def render_task(
        self,
        *,
        packet: GPUWorkerPacket,
        task: WorkerShotTask,
        output_dir: Path,
    ) -> WorkerClipArtifact:
        clips_dir = output_dir / "clips"
        frames_dir = output_dir / "frames"
        clips_dir.mkdir(parents=True, exist_ok=True)
        frames_dir.mkdir(parents=True, exist_ok=True)

        frame_path = frames_dir / f"{task.scene_id}_{task.shot_id}_dryrun.png"
        last_frame_path = frames_dir / f"{task.scene_id}_{task.shot_id}_last_frame.png"
        self._draw_plate(frame_path, packet, task, phase=0)
        self._draw_plate(last_frame_path, packet, task, phase=1)

        clip_rel = f"clips/{task.scene_id}_{task.shot_id}.mp4"
        clip_path = output_dir / clip_rel
        if self.ffmpeg_bin:
            cmd = [
                self.ffmpeg_bin,
                "-y",
                "-loop",
                "1",
                "-i",
                str(frame_path),
                "-t",
                f"{min(2.0, task.duration_seconds):.3f}",
                "-r",
                "12",
                "-vf",
                "scale=320:180,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                str(clip_path),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                raise RuntimeError(f"DryRun ffmpeg encode failed: {proc.stderr}")
        else:
            clip_rel = f"frames/{task.scene_id}_{task.shot_id}_dryrun.png"
            clip_path = frame_path

        return WorkerClipArtifact(
            shot_id=task.shot_id,
            clip_relpath=clip_rel,
            last_frame_relpath=f"frames/{task.scene_id}_{task.shot_id}_last_frame.png",
            sha256_hash=compute_sha256(clip_path),
            duration_seconds=task.duration_seconds,
            model_id=task.target_model_id,
            license_tag=packet.license_tag,
            metadata={"mode": "dry-run", "seed": task.seed},
        )

    @staticmethod
    def _draw_plate(
        out_path: Path,
        packet: GPUWorkerPacket,
        task: WorkerShotTask,
        *,
        phase: int,
    ) -> None:
        img = Image.new("RGB", (320, 180), color=(12, 18, 32))
        draw = ImageDraw.Draw(img)
        cx = 90 + (task.seed % 60) + (phase * 20)
        draw.ellipse([cx - 24, 60, cx + 24, 108], fill=(45, 90, 145), outline=(240, 180, 80), width=2)
        draw.text((12, 12), f"GPU DRY-RUN | {task.shot_id}", fill=(240, 195, 95))
        draw.text((12, 32), f"MODEL: {task.target_model_id}", fill=(175, 225, 255))
        draw.text((12, 150), f"PKT: {packet.packet_id}", fill=(140, 210, 175))
        img.save(out_path, format="PNG")


class DiffusersAdapterConfig(BaseModel):
    """Memory & offload configuration for external GPU diffusers execution."""

    model_config = ConfigDict(extra="forbid")

    available_vram_gb: float = Field(default=16.0, ge=0.0)
    enable_model_cpu_offload: bool = True
    enable_vae_tiling: bool = True
    torch_dtype: str = Field(default="float16", pattern="^(float16|bfloat16)$")


class DiffusersAdapter(WorkerAdapter):
    """Lazy-imported diffusers scaffold for wan-2.2, hunyuanvideo-1.5, framepack, flux-1-schnell."""

    runtime_name = "diffusers-gpu"

    def __init__(self, config: DiffusersAdapterConfig | None = None) -> None:
        self.config = config or DiffusersAdapterConfig()

    def validate_model_hardware(self, model_id: str) -> dict[str, Any]:
        spec = SUPPORTED_DIFFUSERS_MODELS.get(model_id)
        if spec is None:
            raise ValueError(
                f"Model '{model_id}' is not in SUPPORTED_DIFFUSERS_MODELS: {sorted(SUPPORTED_DIFFUSERS_MODELS)}"
            )
        min_vram = float(spec["min_vram_gb"])
        effective_budget = self.config.available_vram_gb + (
            8.0 if self.config.enable_model_cpu_offload else 0.0
        )
        if effective_budget < min_vram:
            raise HardwareRequirementError(
                f"Model '{model_id}' requires >= {min_vram} GB VRAM (effective budget with offload={effective_budget} GB)."
            )
        return spec

    def render_task(
        self,
        *,
        packet: GPUWorkerPacket,
        task: WorkerShotTask,
        output_dir: Path,
    ) -> WorkerClipArtifact:
        spec = self.validate_model_hardware(task.target_model_id)
        try:
            import diffusers  # type: ignore[import-not-found]
            import torch  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                f"DiffusersAdapter requires 'torch' and 'diffusers' on a CUDA GPU host to execute "
                f"{spec['pipeline_hint']} for '{task.target_model_id}'."
            ) from exc

        if not torch.cuda.is_available():
            raise HardwareRequirementError(
                "CUDA GPU device not detected. Use '--mode dry-run' on CPU hosts."
            )
        raise NotImplementedError(
            f"Live diffusers execution scaffold ready for {diffusers.__name__}/{spec['pipeline_hint']}; "
            "bind model weights directory in Colab/Kaggle notebook before invoking."
        )


class GPUWorkerExecutor:
    """Executes GPUWorkerPacket with preflight checks, checkpointing, and atomic manifest output."""

    def __init__(
        self,
        *,
        adapter: WorkerAdapter | None = None,
        registry: ModelRegistry | None = None,
    ) -> None:
        self.adapter = adapter or DryRunCPUAdapter()
        self.registry = registry or ModelRegistry()

    def preflight_validate(
        self,
        packet: GPUWorkerPacket,
        input_root: Path | None = None,
    ) -> None:
        """Enforce commercial license gate and reference SHA-256 checksums before execution."""
        entry = self.registry.get(packet.target_model_id)
        if entry is not None and packet.commercial_required and not entry.commercial_allowed:
            raise LicensePolicyError(
                f"Packet target model '{packet.target_model_id}' ({entry.license}) "
                "is blocked when commercial_required=True."
            )
        if packet.commercial_required and "non-commercial" in packet.license_tag.lower():
            raise WorkerPreflightError(
                f"Packet license_tag '{packet.license_tag}' violates commercial_required=True."
            )

        for task in packet.tasks:
            task_entry = self.registry.get(task.target_model_id)
            if task_entry is not None and packet.commercial_required and not task_entry.commercial_allowed:
                raise LicensePolicyError(
                    f"Task '{task.shot_id}' model '{task.target_model_id}' ({task_entry.license}) "
                    "is blocked when commercial_required=True."
                )

        if input_root is not None:
            for rel_path, expected_hash in packet.reference_checksums.items():
                resolved = (input_root / rel_path).resolve()
                if not resolved.exists():
                    raise WorkerPreflightError(f"Missing pre-flight reference file: {resolved}")
                actual_hash = compute_sha256(resolved)
                if actual_hash != expected_hash:
                    raise WorkerPreflightError(
                        f"Pre-flight SHA-256 mismatch for '{rel_path}': expected {expected_hash}, got {actual_hash}"
                    )

    def execute(
        self,
        packet: GPUWorkerPacket,
        output_dir: Path | str,
        *,
        input_root: Path | None = None,
    ) -> tuple[GPUWorkerResultPacket, Path]:
        """Execute all tasks with checkpoint resume and write atomic GPUWorkerResultPacket."""
        self.preflight_validate(packet, input_root=input_root)

        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        ckpt_path = out_dir / f"{packet.packet_id}.worker_checkpoint.json"
        completed: dict[str, WorkerClipArtifact] = {}
        if ckpt_path.exists():
            raw_ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
            for shot_id, art_data in raw_ckpt.items():
                art = WorkerClipArtifact.model_validate(art_data)
                if (out_dir / art.clip_relpath).exists():
                    completed[shot_id] = art

        artifacts: list[WorkerClipArtifact] = []
        for task in packet.tasks:
            if task.shot_id in completed:
                artifacts.append(completed[task.shot_id])
                continue
            artifact = self.adapter.render_task(
                packet=packet,
                task=task,
                output_dir=out_dir,
            )
            completed[task.shot_id] = artifact
            artifacts.append(artifact)
            atomic_write_text(
                ckpt_path,
                json.dumps({k: v.model_dump(mode="json") for k, v in completed.items()}, indent=2),
            )

        result = GPUWorkerResultPacket(
            packet_id=packet.packet_id,
            project_id=packet.project_id,
            worker_runtime=self.adapter.runtime_name,
            artifacts=artifacts,
        )
        result_path = out_dir / f"{packet.packet_id}.worker_result.json"
        export_worker_result(result, result_path)
        return result, result_path


def import_worker_result_into_repository(
    *,
    expected_packet: GPUWorkerPacket,
    result_path: Path | str,
    artifacts_root: Path | str,
    repository: AbstractStudioRepository,
) -> GPUWorkerResultPacket:
    """Verify worker result checksums/licenses and register all clips in StudioRepository."""
    verified = import_worker_result(
        expected_packet=expected_packet,
        result_path=result_path,
        artifacts_root=artifacts_root,
    )
    root = Path(artifacts_root)
    task_scene_map = {t.shot_id: t.scene_id for t in expected_packet.tasks}
    for art in verified.artifacts:
        clip_path = (root / art.clip_relpath).resolve()
        repository.register_asset(
            AssetRecord(
                project_id=verified.project_id,
                scene_id=task_scene_map.get(art.shot_id),
                shot_id=art.shot_id,
                asset_type="gpu_worker_clip",
                file_path=str(clip_path),
                sha256_hash=art.sha256_hash,
                duration_seconds=art.duration_seconds,
                license_tag=art.license_tag,
                model_id=art.model_id,
                metadata={"worker_runtime": verified.worker_runtime, **art.metadata},
            )
        )
    return verified


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Execute a SAKHR GPUWorkerPacket in dry-run or diffusers mode."
    )
    parser.add_argument("--packet", required=True, help="Path to *.worker_packet.json")
    parser.add_argument("--output-dir", required=True, help="Output directory for clips and result JSON")
    parser.add_argument("--input-root", default=None, help="Optional root directory for reference_checksums")
    parser.add_argument(
        "--mode",
        choices=["dry-run", "diffusers"],
        default="dry-run",
        help="Execution adapter mode",
    )
    parser.add_argument("--vram-gb", type=float, default=16.0, help="Available GPU VRAM for diffusers mode")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    packet = load_worker_packet(args.packet)
    adapter: WorkerAdapter
    if args.mode == "dry-run":
        adapter = DryRunCPUAdapter()
    else:
        adapter = DiffusersAdapter(DiffusersAdapterConfig(available_vram_gb=args.vram_gb))

    executor = GPUWorkerExecutor(adapter=adapter)
    input_root = Path(args.input_root) if args.input_root else None
    result, result_path = executor.execute(packet, args.output_dir, input_root=input_root)
    print(json.dumps({"packet_id": result.packet_id, "result_path": str(result_path), "artifacts": len(result.artifacts)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
