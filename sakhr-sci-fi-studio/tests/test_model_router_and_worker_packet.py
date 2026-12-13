"""Tests for ModelRouter license/VRAM/quota enforcement and GPUWorkerPacket round-trip."""

from pathlib import Path

import pytest

from core.contracts import Modality, ModelEntry, QuotaMetadata
from core.models_registry import HardwareRequirementError, LicensePolicyError, ModelRegistry
from memory.repository import StudioRepository, compute_sha256
from video_lab.router import ModelRouter, ModelRoutingRequest, RoutingError
from video_lab.worker_packet import (
    GPUWorkerPacket,
    GPUWorkerResultPacket,
    WorkerClipArtifact,
    WorkerPacketIntegrityError,
    WorkerShotTask,
    export_worker_packet,
    export_worker_result,
    import_worker_result,
    load_worker_packet,
)


def test_registry_enforces_explicit_license_and_vram_checks() -> None:
    registry = ModelRegistry()

    # Non-commercial XTTS-v2 blocked when commercial_required=True
    with pytest.raises(LicensePolicyError, match="CPML-Non-Commercial"):
        registry.check_license_and_hardware("xtts-v2", commercial_required=True, allow_gpu_worker_offload=True)

    # Commercial-allowed Wan 2.2 blocked locally when available_vram_gb=0 without worker offload
    with pytest.raises(HardwareRequirementError, match="24.0 GB VRAM"):
        registry.check_license_and_hardware("wan-2.2", commercial_required=True, available_vram_gb=0.0)

    # Allowed when GPU worker offload is explicitly enabled
    entry = registry.check_license_and_hardware(
        "wan-2.2", commercial_required=True, available_vram_gb=0.0, allow_gpu_worker_offload=True
    )
    assert entry.model_id == "wan-2.2"


def test_model_router_license_vram_and_quota_fallback(tmp_path: Path) -> None:
    repo = StudioRepository(tmp_path / "storage")
    registry = ModelRegistry()
    router = ModelRouter(registry=registry, repository=repo)

    # Requesting XTTS-v2 with commercial_required=True rejects XTTS-v2 and falls back to CPU-safe sine TTS
    tts_decision = router.route(
        ModelRoutingRequest(
            modality=Modality.TTS_VOICE,
            preferred_model_id="xtts-v2",
            commercial_required=True,
            available_vram_gb=0.0,
        )
    )
    assert tts_decision.used_fallback is True
    assert tts_decision.selected_model.model_id == "sakhr-sine-narration-v1"
    assert "CPML-Non-Commercial" in tts_decision.rejected_reasons["xtts-v2"]

    # Requesting Wan 2.2 on CPU host falls back to sakhr-motion-plate-t2v-v1
    t2v_decision = router.route(
        ModelRoutingRequest(
            modality=Modality.VIDEO_T2V,
            preferred_model_id="wan-2.2",
            commercial_required=True,
            available_vram_gb=0.0,
        )
    )
    assert t2v_decision.used_fallback is True
    assert t2v_decision.selected_model.model_id == "sakhr-motion-plate-t2v-v1"

    # Quota exhaustion triggers fallback to unlimited CPU model
    registry.register(
        ModelEntry(
            model_id="limited-cpu-t2v",
            provider="local-limited",
            display_name="Quota-Limited T2V",
            modality=Modality.VIDEO_T2V,
            license="Apache-2.0",
            license_notes="Test quota-limited local entry.",
            commercial_allowed=True,
            vram_required_gb=0.0,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="free-local",
                daily_request_limit=1,
                notes="1 request/day test cap",
            ),
            local_capable=True,
            enabled_in_milestone_2=True,
        )
    )
    first = router.route(
        ModelRoutingRequest(
            modality=Modality.VIDEO_T2V,
            preferred_model_id="limited-cpu-t2v",
            usage_date="2026-12-10",
        )
    )
    assert first.selected_model.model_id == "limited-cpu-t2v"

    second = router.route(
        ModelRoutingRequest(
            modality=Modality.VIDEO_T2V,
            preferred_model_id="limited-cpu-t2v",
            usage_date="2026-12-10",
        )
    )
    assert second.used_fallback is True
    assert second.selected_model.model_id == "sakhr-motion-plate-t2v-v1"
    assert "Daily quota exhausted" in second.rejected_reasons["limited-cpu-t2v"]

    # Impossible constraint raises RoutingError cleanly
    with pytest.raises(RoutingError):
        router.route(
            ModelRoutingRequest(
                modality=Modality.VIDEO,
                commercial_required=True,
                available_vram_gb=0.0,
            )
        )


def test_gpu_worker_packet_export_import_round_trip(tmp_path: Path) -> None:
    packet = GPUWorkerPacket(
        project_id="proj_gpu_01",
        job_id="job_gpu_01",
        target_model_id="wan-2.2",
        license_tag="Apache-2.0",
        commercial_required=True,
        tasks=[
            WorkerShotTask(
                shot_id="shot_01",
                scene_id="scene_01",
                strategy="video_t2v",
                target_model_id="wan-2.2",
                visual_prompt="Orbital dish rotating across solar terminator.",
                duration_seconds=3.0,
            )
        ],
    )
    pkt_path = export_worker_packet(packet, tmp_path / "export")
    reloaded_pkt = load_worker_packet(pkt_path)
    assert reloaded_pkt.packet_id == packet.packet_id

    artifacts_root = tmp_path / "worker_outputs"
    artifacts_root.mkdir()
    clip_file = artifacts_root / "shot_01.mp4"
    clip_file.write_bytes(b"simulated-remote-gpu-clip-bytes")
    digest = compute_sha256(clip_file)

    result_pkt = GPUWorkerResultPacket(
        packet_id=packet.packet_id,
        project_id=packet.project_id,
        worker_runtime="colab-t4-notebook",
        artifacts=[
            WorkerClipArtifact(
                shot_id="shot_01",
                clip_relpath="shot_01.mp4",
                sha256_hash=digest,
                duration_seconds=3.0,
                model_id="wan-2.2",
                license_tag="Apache-2.0",
            )
        ],
    )
    result_path = export_worker_result(result_pkt, tmp_path / "export" / "result.json")
    imported = import_worker_result(reloaded_pkt, result_path, artifacts_root)
    assert imported.artifacts[0].sha256_hash == digest

    # Tampered file fails SHA-256 verification
    clip_file.write_bytes(b"corrupted-bytes")
    with pytest.raises(WorkerPacketIntegrityError, match="SHA-256 mismatch"):
        import_worker_result(reloaded_pkt, result_path, artifacts_root)
