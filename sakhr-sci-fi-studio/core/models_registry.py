"""Explicit Model Registry with license, VRAM hardware, and quota metadata."""

from __future__ import annotations

from core.contracts import Modality, ModelEntry, QuotaMetadata


class LicensePolicyError(PermissionError):
    """Raised when a model violates commercial or explicit license policy."""


class HardwareRequirementError(RuntimeError):
    """Raised when local hardware lacks required VRAM or GPU worker offload."""


class ModelRegistry:
    """Catalog of AI models and deterministic local engines with explicit metadata."""

    def __init__(self, entries: list[ModelEntry] | None = None) -> None:
        default_entries = entries if entries is not None else _default_entries()
        self._entries: dict[str, ModelEntry] = {entry.model_id: entry for entry in default_entries}

    def list_models(
        self,
        modality: Modality | None = None,
        enabled_only: bool = False,
        enabled_in_m2_only: bool = False,
        commercial_only: bool = False,
        max_vram_gb: float | None = None,
    ) -> list[ModelEntry]:
        """Filter registered models by modality, milestone enablement, license, and VRAM."""
        results = list(self._entries.values())
        if modality is not None:
            results = [m for m in results if m.modality == modality]
        if enabled_only:
            results = [m for m in results if m.enabled_in_milestone_1]
        if enabled_in_m2_only:
            results = [m for m in results if m.enabled_in_milestone_2]
        if commercial_only:
            results = [m for m in results if m.commercial_allowed]
        if max_vram_gb is not None:
            results = [m for m in results if m.vram_required_gb <= max_vram_gb]
        return results

    def get(self, model_id: str) -> ModelEntry | None:
        """Retrieve a single model entry by its identifier."""
        return self._entries.get(model_id)

    def register(self, entry: ModelEntry) -> None:
        """Register or update a model entry explicitly."""
        self._entries[entry.model_id] = entry

    def check_license_and_hardware(
        self,
        model_id: str,
        *,
        commercial_required: bool = True,
        available_vram_gb: float = 0.0,
        allow_gpu_worker_offload: bool = False,
    ) -> ModelEntry:
        """Enforce explicit license and VRAM checks before selecting a model."""
        entry = self.get(model_id)
        if entry is None:
            raise KeyError(f"Unknown model_id '{model_id}'.")
        if commercial_required and not entry.commercial_allowed:
            raise LicensePolicyError(
                f"Model '{model_id}' ({entry.license}) is blocked when commercial_required=True: "
                f"{entry.license_notes}"
            )
        if entry.vram_required_gb > available_vram_gb and not allow_gpu_worker_offload:
            raise HardwareRequirementError(
                f"Model '{model_id}' requires {entry.vram_required_gb} GB VRAM, "
                f"exceeding available {available_vram_gb} GB without GPU worker offload."
            )
        return entry


def _default_entries() -> list[ModelEntry]:
    """Return conservative Milestone 1 & 2 registry entries with verified explicit metadata."""
    return [
        # --- Milestone 1 & 2 Deterministic CPU-Safe Local Engines ---
        ModelEntry(
            model_id="sakhr-deterministic-mock-v1",
            provider="sakhr-local",
            display_name="SAKHR Deterministic Mock Text Provider",
            modality=Modality.TEXT,
            license="Internal-MIT-Compatible",
            license_notes="Local offline deterministic template/rule generator; zero external dependencies.",
            commercial_allowed=True,
            vram_required_gb=0.0,
            requires_gpu_worker=False,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="free-local",
                requests_per_minute=None,
                daily_request_limit=None,
                notes="Unlimited offline local execution for testing and development.",
            ),
            local_capable=True,
            enabled_in_milestone_1=True,
            enabled_in_milestone_2=True,
            requires_api_key_env=None,
            capabilities=["research_brief", "story_architecture", "screenplay", "storyboard"],
        ),
        ModelEntry(
            model_id="sakhr-synthetic-plate-v1",
            provider="sakhr-local",
            display_name="SAKHR CPU Synthetic Keyframe Plate Generator",
            modality=Modality.KEYFRAME_IMAGE,
            license="Internal-MIT-Compatible",
            license_notes="Deterministic Pillow-based CPU keyframe plate renderer for offline validation.",
            commercial_allowed=True,
            vram_required_gb=0.0,
            requires_gpu_worker=False,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="free-local",
                requests_per_minute=None,
                daily_request_limit=None,
                notes="CPU-safe local keyframe plate synthesis.",
            ),
            local_capable=True,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=True,
            capabilities=["keyframe_plate", "continuity_anchor_frame"],
        ),
        ModelEntry(
            model_id="sakhr-motion-plate-t2v-v1",
            provider="sakhr-local",
            display_name="SAKHR CPU Motion Pan/Zoom T2V Plate Engine",
            modality=Modality.VIDEO_T2V,
            license="Internal-MIT-Compatible",
            license_notes="CPU-safe synthetic frame + FFmpeg motion plate generator; commercial-safe.",
            commercial_allowed=True,
            vram_required_gb=0.0,
            requires_gpu_worker=False,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="free-local",
                requests_per_minute=None,
                daily_request_limit=None,
                notes="Deterministic CPU fallback when GPU T2V workers are offline.",
            ),
            local_capable=True,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=True,
            capabilities=["motion_pan_zoom_plate"],
        ),
        ModelEntry(
            model_id="sakhr-motion-plate-i2v-v1",
            provider="sakhr-local",
            display_name="SAKHR CPU Keyframe-to-Video Motion Plate Engine",
            modality=Modality.VIDEO_I2V,
            license="Internal-MIT-Compatible",
            license_notes="CPU-safe keyframe animation fallback; commercial-safe.",
            commercial_allowed=True,
            vram_required_gb=0.0,
            requires_gpu_worker=False,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="free-local",
                requests_per_minute=None,
                daily_request_limit=None,
                notes="Deterministic CPU fallback for keyframe_to_video shot strategy.",
            ),
            local_capable=True,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=True,
            capabilities=["keyframe_to_video"],
        ),
        ModelEntry(
            model_id="sakhr-progressive-plate-v1",
            provider="sakhr-local",
            display_name="SAKHR CPU Progressive Continuation Plate Engine",
            modality=Modality.PROGRESSIVE_VIDEO,
            license="Internal-MIT-Compatible",
            license_notes="CPU-safe progressive frame continuation using prev_shot_last_frame anchor.",
            commercial_allowed=True,
            vram_required_gb=0.0,
            requires_gpu_worker=False,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="free-local",
                requests_per_minute=None,
                daily_request_limit=None,
                notes="Deterministic CPU fallback for progressive_continuation shot strategy.",
            ),
            local_capable=True,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=True,
            capabilities=["progressive_continuation"],
        ),
        ModelEntry(
            model_id="sakhr-sine-narration-v1",
            provider="sakhr-local",
            display_name="SAKHR Deterministic Sine/Formant Narration Synth",
            modality=Modality.TTS_VOICE,
            license="Internal-MIT-Compatible",
            license_notes="Pure Python stdlib wave/math deterministic voice stem placeholder for offline QA.",
            commercial_allowed=True,
            vram_required_gb=0.0,
            requires_gpu_worker=False,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="free-local",
                requests_per_minute=None,
                daily_request_limit=None,
                notes="CPU-only deterministic WAV stem generator.",
            ),
            local_capable=True,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=True,
            capabilities=["timecode_wav_stem"],
        ),
        ModelEntry(
            model_id="sakhr-synth-ambient-v1",
            provider="sakhr-local",
            display_name="SAKHR Deterministic Sci-Fi Ambient Bed Synth",
            modality=Modality.MUSIC_SFX,
            license="Internal-MIT-Compatible",
            license_notes="Pure Python stdlib wave/math harmonic ambient drone synthesizer.",
            commercial_allowed=True,
            vram_required_gb=0.0,
            requires_gpu_worker=False,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="free-local",
                requests_per_minute=None,
                daily_request_limit=None,
                notes="CPU-only deterministic ambient audio bed.",
            ),
            local_capable=True,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=True,
            capabilities=["ambient_drone", "sfx_bed"],
        ),
        ModelEntry(
            model_id="ffmpeg-post-v1",
            provider="system-binary",
            display_name="FFmpeg Local Post-Production Assembler",
            modality=Modality.POST_ASSEMBLY,
            license="LGPL-2.1-or-GPL-System-Build",
            license_notes="Invokes local system ffmpeg/ffprobe binary; verify system build license flags.",
            commercial_allowed=True,
            vram_required_gb=0.0,
            requires_gpu_worker=False,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="free-local",
                requests_per_minute=None,
                daily_request_limit=None,
                notes="CPU-only local muxing, concatenation, subtitles, and thumbnail extraction.",
            ),
            local_capable=True,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=True,
            capabilities=["concat", "mux_audio", "srt_subtitles", "thumbnail_extract"],
        ),
        # --- Opt-in External Text & Disabled-by-Default GPU/Cloud Descriptors ---
        ModelEntry(
            model_id="external-openai-compatible-text",
            provider="openai-compatible",
            display_name="External OpenAI-Compatible Text Endpoint (Opt-In)",
            modality=Modality.TEXT,
            license="Provider-Specific-Terms",
            license_notes="Requires user-supplied API key; verify model license and billing terms.",
            commercial_allowed=True,
            vram_required_gb=0.0,
            requires_gpu_worker=False,
            quota=QuotaMetadata(
                free_tier_available=False,
                cost_tier="user-configured",
                requests_per_minute=None,
                daily_request_limit=None,
                notes="Quota depends on user's configured external provider account.",
            ),
            local_capable=False,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=False,
            requires_api_key_env="OPENAI_API_KEY",
            capabilities=["text_generation", "structured_json"],
        ),
        ModelEntry(
            model_id="video-diffusion-deferred-m2",
            provider="deferred",
            display_name="Legacy Deferred Video Diffusion Descriptor",
            modality=Modality.VIDEO,
            license="Unassigned-Verify-Before-Adoption",
            license_notes="Placeholder descriptor; specific GPU models live under video_t2v/video_i2v.",
            commercial_allowed=False,
            vram_required_gb=24.0,
            requires_gpu_worker=True,
            quota=QuotaMetadata(
                free_tier_available=False,
                cost_tier="deferred-gpu",
                requests_per_minute=0,
                daily_request_limit=0,
                notes="Disabled locally; requires external GPU worker.",
            ),
            local_capable=False,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=False,
            capabilities=[],
        ),
        ModelEntry(
            model_id="flux-1-schnell",
            provider="external-gpu-worker",
            display_name="FLUX.1 [schnell] (Disabled Local / GPU Worker Only)",
            modality=Modality.KEYFRAME_IMAGE,
            license="Apache-2.0",
            license_notes="Apache-2.0 per Black Forest Labs model card; verify weights source before download.",
            commercial_allowed=True,
            vram_required_gb=12.0,
            requires_gpu_worker=True,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="external-free-gpu-notebook",
                requests_per_minute=5,
                daily_request_limit=50,
                notes="Disabled on ARM64 CPU host; dispatch via GPUWorkerPacket to Colab/Kaggle.",
            ),
            local_capable=False,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=False,
            capabilities=["keyframe_image"],
        ),
        ModelEntry(
            model_id="wan-2.2",
            provider="external-gpu-worker",
            display_name="Wan 2.2 (Disabled Local / GPU Worker Only)",
            modality=Modality.VIDEO_T2V,
            license="Apache-2.0",
            license_notes="Verify exact Wan 2.2 checkpoint license card before commercial deployment.",
            commercial_allowed=True,
            vram_required_gb=24.0,
            requires_gpu_worker=True,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="external-free-gpu-notebook",
                requests_per_minute=2,
                daily_request_limit=20,
                notes="Disabled on ARM64 CPU host; requires >=24GB GPU worker.",
            ),
            local_capable=False,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=False,
            capabilities=["video_t2v"],
        ),
        ModelEntry(
            model_id="hunyuanvideo-1.5",
            provider="external-gpu-worker",
            display_name="HunyuanVideo 1.5 (Disabled Local / GPU Worker Only)",
            modality=Modality.VIDEO_T2V,
            license="Tencent-Hunyuan-Community-License",
            license_notes="Subject to Tencent Hunyuan Community License territorial/MAU restrictions; verify before commercial use.",
            commercial_allowed=False,
            vram_required_gb=24.0,
            requires_gpu_worker=True,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="external-free-gpu-notebook",
                requests_per_minute=2,
                daily_request_limit=20,
                notes="Disabled locally; blocked when commercial_required=True unless cleared by legal review.",
            ),
            local_capable=False,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=False,
            capabilities=["video_t2v"],
        ),
        ModelEntry(
            model_id="ltx-2.5",
            provider="external-gpu-worker",
            display_name="LTX-2.5 (Disabled Local / GPU Worker Only)",
            modality=Modality.VIDEO_I2V,
            license="Lightricks-LTX-Model-License-Verify",
            license_notes="Check exact Lightricks LTX-2.5 release license terms for commercial revenue thresholds.",
            commercial_allowed=False,
            vram_required_gb=16.0,
            requires_gpu_worker=True,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="external-free-gpu-notebook",
                requests_per_minute=3,
                daily_request_limit=30,
                notes="Disabled on CPU host; dispatch via GPUWorkerPacket when worker available.",
            ),
            local_capable=False,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=False,
            capabilities=["video_i2v"],
        ),
        ModelEntry(
            model_id="framepack",
            provider="external-gpu-worker",
            display_name="FramePack (Disabled Local / GPU Worker Only)",
            modality=Modality.PROGRESSIVE_VIDEO,
            license="Apache-2.0",
            license_notes="Apache-2.0 repository code; verify underlying base diffusion weights license separately.",
            commercial_allowed=True,
            vram_required_gb=12.0,
            requires_gpu_worker=True,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="external-free-gpu-notebook",
                requests_per_minute=3,
                daily_request_limit=30,
                notes="Disabled locally; intended for progressive shot continuation on GPU workers.",
            ),
            local_capable=False,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=False,
            capabilities=["progressive_video"],
        ),
        ModelEntry(
            model_id="xtts-v2",
            provider="external-tts-worker",
            display_name="Coqui XTTS-v2 (Non-Commercial CPML)",
            modality=Modality.TTS_VOICE,
            license="CPML-Non-Commercial",
            license_notes="Coqui Public Model License (CPML) prohibits commercial use without a separate commercial license.",
            commercial_allowed=False,
            vram_required_gb=4.0,
            requires_gpu_worker=True,
            quota=QuotaMetadata(
                free_tier_available=True,
                cost_tier="non-commercial-weights",
                requests_per_minute=10,
                daily_request_limit=100,
                notes="Blocked automatically when commercial_required=True; requires GPU/worker runtime.",
            ),
            local_capable=False,
            enabled_in_milestone_1=False,
            enabled_in_milestone_2=False,
            capabilities=["tts_voice"],
        ),
    ]
