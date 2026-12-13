"""Audio pipeline: AudioDirectorAgent, VoiceAgent, MusicComposerAgent, and TTS adapters."""

from __future__ import annotations

import math
import struct
import wave
from abc import ABC, abstractmethod
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from core.contracts import AssetRecord, Modality, SceneDatabase
from memory.repository import StudioRepository, compute_sha256
from video_lab.router import ModelRouter, ModelRoutingRequest

SAMPLE_RATE = 16000


class SubtitleCue(BaseModel):
    """Timecode-aligned subtitle cue derived from shot dialogue/narration."""

    model_config = ConfigDict(extra="forbid")

    index: int = Field(..., ge=1)
    scene_id: str
    shot_id: str
    start_seconds: float = Field(..., ge=0.0)
    end_seconds: float = Field(..., gt=0.0)
    text: str


class AudioTimelineSlot(BaseModel):
    """Timecode slot mapping a shot to its voice segment."""

    model_config = ConfigDict(extra="forbid")

    shot_id: str
    scene_id: str
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    spoken_text: str
    speaker_hint: str


class AudioProductionBundle(BaseModel):
    """Output bundle containing timecode-aligned voice/music WAV stems and SRT cues."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    total_duration_seconds: float
    voice_stem_path: str
    music_stem_path: str
    voice_model_id: str
    voice_license_tag: str
    music_model_id: str
    music_license_tag: str
    slots: list[AudioTimelineSlot] = Field(default_factory=list)
    subtitle_cues: list[SubtitleCue] = Field(default_factory=list)


class TTSProviderAdapter(ABC):
    """Pluggable adapter interface for voice synthesis engines."""

    model_id: str = "abstract"

    @abstractmethod
    def synthesize_pcm_frames(
        self,
        text: str,
        duration_seconds: float,
        sample_rate: int = SAMPLE_RATE,
        pitch_hz: float = 210.0,
    ) -> bytes:
        """Return signed 16-bit mono PCM bytes for the exact requested duration."""


class DeterministicSineTTSAdapter(TTSProviderAdapter):
    """Pure-stdlib deterministic formant/tone voice stem adapter for offline CI/dev."""

    model_id = "sakhr-sine-narration-v1"

    def synthesize_pcm_frames(
        self,
        text: str,
        duration_seconds: float,
        sample_rate: int = SAMPLE_RATE,
        pitch_hz: float = 210.0,
    ) -> bytes:
        total_samples = max(1, int(round(duration_seconds * sample_rate)))
        has_speech = bool(text.strip())
        if not has_speech:
            return b"\x00\x00" * total_samples

        frames = bytearray()
        # Deterministic cadence modulation based on text length
        syllable_rate = 3.5 + (len(text) % 5) * 0.4
        for idx in range(total_samples):
            t = idx / sample_rate
            envelope = 0.5 * (1.0 - math.cos(2.0 * math.pi * min(1.0, t / 0.08)))
            cadence = 0.55 + 0.45 * math.sin(2.0 * math.pi * syllable_rate * t)
            sample = (
                0.28 * math.sin(2.0 * math.pi * pitch_hz * t)
                + 0.12 * math.sin(2.0 * math.pi * (pitch_hz * 1.5) * t)
            ) * envelope * cadence
            int_val = max(-32767, min(32767, int(sample * 32767)))
            frames.extend(struct.pack("<h", int_val))
        return bytes(frames)


def _write_wav(path: Path, pcm_bytes: bytes, sample_rate: int = SAMPLE_RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)


class AudioDirectorAgent:
    """Computes exact timecode-aligned voice slots and subtitle cues from SceneDatabase."""

    name = "AudioDirectorAgent"

    def build_timeline(self, scene_db: SceneDatabase) -> tuple[list[AudioTimelineSlot], list[SubtitleCue], float]:
        slots: list[AudioTimelineSlot] = []
        cues: list[SubtitleCue] = []
        cursor = 0.0
        cue_index = 1

        for scene in sorted(scene_db.scenes, key=lambda s: s.scene_number):
            for shot in sorted(scene.shots, key=lambda sh: sh.shot_number):
                start = round(cursor, 3)
                end = round(cursor + shot.duration_seconds, 3)
                spoken = (shot.dialogue_or_narration or "").strip()
                speaker = shot.character_ids[0] if shot.character_ids else "narrator"
                slots.append(
                    AudioTimelineSlot(
                        shot_id=shot.shot_id,
                        scene_id=scene.scene_id,
                        start_seconds=start,
                        end_seconds=end,
                        duration_seconds=shot.duration_seconds,
                        spoken_text=spoken,
                        speaker_hint=speaker,
                    )
                )
                subtitle_text = spoken or f"[{scene.title}: {shot.shot_type.value}]"
                cues.append(
                    SubtitleCue(
                        index=cue_index,
                        scene_id=scene.scene_id,
                        shot_id=shot.shot_id,
                        start_seconds=start,
                        end_seconds=end,
                        text=subtitle_text,
                    )
                )
                cue_index += 1
                cursor = end

        return slots, cues, round(cursor, 3)


class VoiceAgent:
    """Generates timecode-aligned narration/dialogue WAV stem via license-checked adapter."""

    name = "VoiceAgent"

    def __init__(
        self,
        router: ModelRouter,
        adapter: TTSProviderAdapter | None = None,
    ) -> None:
        self.router = router
        self.adapter = adapter or DeterministicSineTTSAdapter()

    def synthesize_stem(
        self,
        slots: list[AudioTimelineSlot],
        out_path: Path,
        *,
        preferred_model_id: str | None = None,
        commercial_required: bool = True,
        available_vram_gb: float = 0.0,
    ) -> tuple[str, str]:
        decision = self.router.route(
            ModelRoutingRequest(
                modality=Modality.TTS_VOICE,
                preferred_model_id=preferred_model_id,
                commercial_required=commercial_required,
                available_vram_gb=available_vram_gb,
            ),
            record_usage=True,
        )
        pcm_chunks: list[bytes] = []
        for idx, slot in enumerate(slots):
            pitch = 190.0 + (idx % 4) * 25.0
            pcm_chunks.append(
                self.adapter.synthesize_pcm_frames(
                    text=slot.spoken_text,
                    duration_seconds=slot.duration_seconds,
                    sample_rate=SAMPLE_RATE,
                    pitch_hz=pitch,
                )
            )
        _write_wav(out_path, b"".join(pcm_chunks), sample_rate=SAMPLE_RATE)
        return decision.selected_model.model_id, decision.selected_model.license


class MusicComposerAgent:
    """Generates an ambient sci-fi music/SFX bed WAV stem aligned to total duration."""

    name = "MusicComposerAgent"

    def __init__(self, router: ModelRouter) -> None:
        self.router = router

    def compose_ambient_stem(
        self,
        total_duration_seconds: float,
        out_path: Path,
        *,
        commercial_required: bool = True,
    ) -> tuple[str, str]:
        decision = self.router.route(
            ModelRoutingRequest(
                modality=Modality.MUSIC_SFX,
                commercial_required=commercial_required,
                available_vram_gb=0.0,
            ),
            record_usage=True,
        )
        total_samples = max(1, int(round(total_duration_seconds * SAMPLE_RATE)))
        frames = bytearray()
        for idx in range(total_samples):
            t = idx / SAMPLE_RATE
            drone = (
                0.14 * math.sin(2.0 * math.pi * 65.41 * t)
                + 0.08 * math.sin(2.0 * math.pi * 98.00 * t)
                + 0.04 * math.sin(2.0 * math.pi * 130.81 * t)
            )
            shimmer = 0.75 + 0.25 * math.sin(2.0 * math.pi * 0.25 * t)
            int_val = max(-32767, min(32767, int(drone * shimmer * 32767)))
            frames.extend(struct.pack("<h", int_val))
        _write_wav(out_path, bytes(frames), sample_rate=SAMPLE_RATE)
        return decision.selected_model.model_id, decision.selected_model.license


class AudioPipeline:
    """Coordinates AudioDirectorAgent, VoiceAgent, and MusicComposerAgent."""

    def __init__(
        self,
        router: ModelRouter,
        repository: StudioRepository | None = None,
        tts_adapter: TTSProviderAdapter | None = None,
    ) -> None:
        self.repository = repository
        self.director = AudioDirectorAgent()
        self.voice_agent = VoiceAgent(router=router, adapter=tts_adapter)
        self.music_agent = MusicComposerAgent(router=router)

    def generate_audio_bundle(
        self,
        scene_db: SceneDatabase,
        audio_dir: Path | str,
        *,
        preferred_voice_model_id: str | None = None,
        commercial_required: bool = True,
    ) -> AudioProductionBundle:
        target_dir = Path(audio_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        slots, cues, total_duration = self.director.build_timeline(scene_db)

        voice_path = target_dir / "voice_stem.wav"
        music_path = target_dir / "music_stem.wav"

        voice_model_id, voice_license = self.voice_agent.synthesize_stem(
            slots=slots,
            out_path=voice_path,
            preferred_model_id=preferred_voice_model_id,
            commercial_required=commercial_required,
        )
        music_model_id, music_license = self.music_agent.compose_ambient_stem(
            total_duration_seconds=total_duration,
            out_path=music_path,
            commercial_required=commercial_required,
        )

        if self.repository is not None:
            self.repository.register_asset(
                AssetRecord(
                    project_id=scene_db.manifest.project_id,
                    asset_type="voice_stem",
                    file_path=str(voice_path),
                    sha256_hash=compute_sha256(voice_path),
                    duration_seconds=total_duration,
                    license_tag=voice_license,
                    model_id=voice_model_id,
                )
            )
            self.repository.register_asset(
                AssetRecord(
                    project_id=scene_db.manifest.project_id,
                    asset_type="music_stem",
                    file_path=str(music_path),
                    sha256_hash=compute_sha256(music_path),
                    duration_seconds=total_duration,
                    license_tag=music_license,
                    model_id=music_model_id,
                )
            )

        return AudioProductionBundle(
            project_id=scene_db.manifest.project_id,
            total_duration_seconds=total_duration,
            voice_stem_path=str(voice_path),
            music_stem_path=str(music_path),
            voice_model_id=voice_model_id,
            voice_license_tag=voice_license,
            music_model_id=music_model_id,
            music_license_tag=music_license,
            slots=slots,
            subtitle_cues=cues,
        )
