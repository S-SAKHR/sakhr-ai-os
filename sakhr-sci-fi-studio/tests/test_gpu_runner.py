"""Slice 2 tests: GPUWorkerExecutor library + CLI, pre-flight license/SHA-256, and repo import."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from core.models_registry import HardwareRequirementError, LicensePolicyError
from memory.repository import StudioRepository, compute_sha256
from video_lab.worker_packet import (
    GPUWorkerPacket,
    WorkerPacketIntegrityError,
    WorkerShotTask,
    export_worker_packet,
)
from workers.gpu_runner import (
    DiffusersAdapter,
    DiffusersAdapterConfig,
    DryRunCPUAdapter,
    GPUWorkerExecutor,
    WorkerPreflightError,
    import_worker_result_into_repository,
)


def _sample_packet(
    *,
    model_id: str = "wan-2.2",
    license_tag: str = "Apache-2.0",
    commercial_required: bool = True,
    ref_checksums: dict[str, str] | None = None,
) -> GPUWorkerPacket:
    return GPUWorkerPacket(
        project_id="proj_gpu_slice2",
        job_id="job_gpu_slice2",
        target_model_id=model_id,
        license_tag=license_tag,
        commercial_required=commercial_required,
        reference_checksums=ref_checksums or {},
        tasks=[
            WorkerShotTask(
                shot_id="shot_01",
                scene_id="scene_01",
                strategy="motion_pan_zoom_plate",
                target_model_id=model_id,
                visual_prompt="Orbital dish scanning deep-space anomaly.",
                duration_seconds=1.5,
                seed=42,
            ),
            WorkerShotTask(
                shot_id="shot_02",
                scene_id="scene_01",
                strategy="progressive_continuation",
                target_model_id=model_id,
                visual_prompt="Close-up telemetry display illuminating visor.",
                duration_seconds=1.5,
                seed=43,
            ),
        ],
    )


def test_gpu_executor_preflight_license_and_checksum_gates(tmp_path: Path) -> None:
    executor = GPUWorkerExecutor(adapter=DryRunCPUAdapter())

    # HunyuanVideo non-commercial blocked when commercial_required=True
    nc_packet = _sample_packet(
        model_id="hunyuanvideo-1.5",
        license_tag="Tencent-Hunyuan-Community-License",
        commercial_required=True,
    )
    with pytest.raises(LicensePolicyError, match="blocked"):
        executor.preflight_validate(nc_packet)

    # Reference checksum mismatch rejected pre-flight
    ref_file = tmp_path / "inputs" / "ref.png"
    ref_file.parent.mkdir(parents=True)
    ref_file.write_bytes(b"canonical-reference-bytes")
    bad_ref_pkt = _sample_packet(ref_checksums={"ref.png": "0" * 64})
    with pytest.raises(WorkerPreflightError, match="SHA-256 mismatch"):
        executor.preflight_validate(bad_ref_pkt, input_root=ref_file.parent)

    good_ref_pkt = _sample_packet(ref_checksums={"ref.png": compute_sha256(ref_file)})
    executor.preflight_validate(good_ref_pkt, input_root=ref_file.parent)


def test_diffusers_adapter_vram_check() -> None:
    low_vram = DiffusersAdapter(
        DiffusersAdapterConfig(available_vram_gb=8.0, enable_model_cpu_offload=False)
    )
    with pytest.raises(HardwareRequirementError, match="24.0 GB VRAM"):
        low_vram.validate_model_hardware("wan-2.2")

    ok_vram = DiffusersAdapter(
        DiffusersAdapterConfig(available_vram_gb=16.0, enable_model_cpu_offload=True)
    )
    spec = ok_vram.validate_model_hardware("wan-2.2")
    assert spec["pipeline_hint"] == "WanPipeline"


def test_gpu_runner_cli_dry_run_and_repo_reimport_round_trip(tmp_path: Path) -> None:
    repo = StudioRepository(tmp_path / "studio_storage")
    pkt = _sample_packet()
    pkt_path = export_worker_packet(pkt, tmp_path / "export")
    out_dir = tmp_path / "worker_out"

    studio_root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "workers.gpu_runner",
            "--packet",
            str(pkt_path),
            "--output-dir",
            str(out_dir),
            "--mode",
            "dry-run",
        ],
        cwd=str(studio_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"CLI failed: {proc.stderr}"
    cli_out = json.loads(proc.stdout.strip())
    result_path = Path(cli_out["result_path"])
    assert result_path.exists()
    assert (out_dir / f"{pkt.packet_id}.worker_checkpoint.json").exists()

    imported = import_worker_result_into_repository(
        expected_packet=pkt,
        result_path=result_path,
        artifacts_root=out_dir,
        repository=repo,
    )
    assert len(imported.artifacts) == 2
    stored_assets = repo.list_assets(pkt.project_id, asset_type="gpu_worker_clip")
    assert len(stored_assets) == 2

    # Tampering with output clip triggers SHA-256 rejection on import
    tampered_clip = out_dir / imported.artifacts[0].clip_relpath
    tampered_clip.write_bytes(b"tampered-bytes")
    with pytest.raises(WorkerPacketIntegrityError, match="SHA-256 mismatch"):
        import_worker_result_into_repository(
            expected_packet=pkt,
            result_path=result_path,
            artifacts_root=out_dir,
            repository=repo,
        )
