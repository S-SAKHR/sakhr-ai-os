"""Post-production VideoEditingAgent: SRT subtitles, FFmpeg assembly, audio mux, and thumbnails."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from audio_lab.pipeline import AudioProductionBundle, SubtitleCue
from core.contracts import AssetRecord, Modality, ProducedAssetInfo
from memory.repository import StudioRepository, compute_sha256
from video_lab.longform_engine import ShotExecutionPlan
from video_lab.router import ModelRouter, ModelRoutingRequest


class PostProductionError(RuntimeError):
    """Base error for post-production assembly failures."""


class FFmpegUnavailableError(PostProductionError):
    """Raised with clear diagnostics when the ffmpeg binary is not available."""


class AssemblyOutput(BaseModel):
    """Produced post-production media bundle before/after QA."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    expected_duration_seconds: float
    video_path: str
    subtitle_path: str
    thumbnail_path: str
    video_asset: ProducedAssetInfo
    subtitle_asset: ProducedAssetInfo
    thumbnail_asset: ProducedAssetInfo
    ffmpeg_cmd_summary: list[str] = Field(default_factory=list)


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds as SubRip timestamp HH:MM:SS,mmm."""
    total_ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def render_srt(cues: list[SubtitleCue]) -> str:
    """Serialize SubtitleCue entries into standard SRT subtitle text."""
    blocks: list[str] = []
    for cue in cues:
        start_ts = format_srt_timestamp(cue.start_seconds)
        end_ts = format_srt_timestamp(cue.end_seconds)
        blocks.append(f"{cue.index}\n{start_ts} --> {end_ts}\n{cue.text.strip()}\n")
    return "\n".join(blocks)


class VideoEditingAgent:
    """Assembles multi-scene clips, muxes audio stems, attaches SRT, and extracts thumbnail."""

    name = "VideoEditingAgent"

    def __init__(
        self,
        router: ModelRouter,
        repository: StudioRepository | None = None,
        ffmpeg_bin: str | None = None,
    ) -> None:
        self.router = router
        self.repository = repository
        self.ffmpeg_bin = ffmpeg_bin if ffmpeg_bin is not None else shutil.which("ffmpeg")

    def assemble(
        self,
        plan: ShotExecutionPlan,
        audio_bundle: AudioProductionBundle,
        output_dir: Path | str,
        *,
        commercial_required: bool = True,
    ) -> AssemblyOutput:
        if not self.ffmpeg_bin:
            raise FFmpegUnavailableError(
                "FFmpeg binary not found on PATH. Install 'ffmpeg' (e.g. apt install ffmpeg) "
                "to enable multi-scene MP4 assembly, audio muxing, and thumbnail extraction."
            )

        decision = self.router.route(
            ModelRoutingRequest(
                modality=Modality.POST_ASSEMBLY,
                commercial_required=commercial_required,
                available_vram_gb=0.0,
            ),
            record_usage=True,
        )
        license_tag = decision.selected_model.license
        model_id = decision.selected_model.model_id

        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        srt_path = out_dir / "subtitles.srt"
        srt_path.write_text(render_srt(audio_bundle.subtitle_cues), encoding="utf-8")

        concat_list_path = out_dir / "concat_list.txt"
        clip_lines: list[str] = []
        for shot in plan.shots:
            if not shot.clip_path or not Path(shot.clip_path).exists():
                raise PostProductionError(f"Missing rendered clip for shot '{shot.shot_id}'.")
            escaped = str(Path(shot.clip_path).resolve()).replace("'", "'\\''")
            clip_lines.append(f"file '{escaped}'")
        concat_list_path.write_text("\n".join(clip_lines) + "\n", encoding="utf-8")

        concat_video = out_dir / "video_only.mp4"
        final_video = out_dir / "final_assembly.mp4"
        thumbnail_path = out_dir / "thumbnail.png"

        concat_cmd = [
            self.ffmpeg_bin,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list_path),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            str(concat_video),
        ]
        self._run_ffmpeg(concat_cmd, "concatenate shot clips")

        mux_cmd = [
            self.ffmpeg_bin,
            "-y",
            "-i",
            str(concat_video),
            "-i",
            audio_bundle.voice_stem_path,
            "-i",
            audio_bundle.music_stem_path,
            "-i",
            str(srt_path),
            "-filter_complex",
            "[1:a]volume=1.0[v];[2:a]volume=0.35[m];[v][m]amix=inputs=2:duration=longest:dropout_transition=0[aout]",
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-map",
            "3:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-c:s",
            "mov_text",
            "-shortest",
            str(final_video),
        ]
        self._run_ffmpeg(mux_cmd, "mux video, dual audio stems, and SRT subtitle stream")

        thumb_seek = min(1.0, max(0.1, plan.total_duration_seconds / 4.0))
        thumb_cmd = [
            self.ffmpeg_bin,
            "-y",
            "-ss",
            f"{thumb_seek:.2f}",
            "-i",
            str(final_video),
            "-vframes",
            "1",
            str(thumbnail_path),
        ]
        self._run_ffmpeg(thumb_cmd, "extract representative thumbnail")

        video_hash = compute_sha256(final_video)
        srt_hash = compute_sha256(srt_path)
        thumb_hash = compute_sha256(thumbnail_path)

        video_info = self._record_asset(
            project_id=plan.project_id,
            asset_type="final_video",
            file_path=final_video,
            sha256_hash=video_hash,
            duration_seconds=plan.total_duration_seconds,
            license_tag=license_tag,
            model_id=model_id,
        )
        srt_info = self._record_asset(
            project_id=plan.project_id,
            asset_type="subtitle_srt",
            file_path=srt_path,
            sha256_hash=srt_hash,
            duration_seconds=plan.total_duration_seconds,
            license_tag="Internal-MIT-Compatible",
            model_id="sakhr-audio-director",
        )
        thumb_info = self._record_asset(
            project_id=plan.project_id,
            asset_type="thumbnail_image",
            file_path=thumbnail_path,
            sha256_hash=thumb_hash,
            duration_seconds=None,
            license_tag=license_tag,
            model_id=model_id,
        )

        return AssemblyOutput(
            project_id=plan.project_id,
            expected_duration_seconds=plan.total_duration_seconds,
            video_path=str(final_video),
            subtitle_path=str(srt_path),
            thumbnail_path=str(thumbnail_path),
            video_asset=video_info,
            subtitle_asset=srt_info,
            thumbnail_asset=thumb_info,
            ffmpeg_cmd_summary=["concat", "amix+mov_text_mux", "thumbnail_extract"],
        )

    def _record_asset(
        self,
        *,
        project_id: str,
        asset_type: str,
        file_path: Path,
        sha256_hash: str,
        duration_seconds: float | None,
        license_tag: str,
        model_id: str,
    ) -> ProducedAssetInfo:
        record = AssetRecord(
            project_id=project_id,
            asset_type=asset_type,
            file_path=str(file_path),
            sha256_hash=sha256_hash,
            duration_seconds=duration_seconds,
            license_tag=license_tag,
            model_id=model_id,
        )
        if self.repository is not None:
            self.repository.register_asset(record)
        return ProducedAssetInfo(
            asset_id=record.asset_id,
            asset_type=record.asset_type,
            file_path=record.file_path,
            sha256_hash=record.sha256_hash,
            duration_seconds=record.duration_seconds,
            license_tag=record.license_tag,
        )

    @staticmethod
    def _run_ffmpeg(cmd: list[str], step_label: str) -> None:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise PostProductionError(f"FFmpeg failed to {step_label}: {proc.stderr}")
