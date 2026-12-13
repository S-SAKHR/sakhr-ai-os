"""Automated QualityAssuranceAgent using ffprobe, Pillow frame checks, and approval gating."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat
from pydantic import BaseModel, ConfigDict, Field

from core.contracts import JobState
from memory.repository import compute_sha256
from post_production.assembler import AssemblyOutput


class QACheckResult(BaseModel):
    """Outcome of a single automated QA check."""

    model_config = ConfigDict(extra="forbid")

    name: str
    passed: bool
    detail: str


class QAReport(BaseModel):
    """Complete QA evaluation plus human-approval release gate status."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    passed: bool
    release_state: JobState
    actual_duration_seconds: float | None = None
    checks: list[QACheckResult] = Field(default_factory=list)
    probe_metadata: dict[str, Any] = Field(default_factory=dict)


class QualityAssuranceAgent:
    """Runs stream, duration, visual variance, checksum, and approval-gate checks."""

    name = "QualityAssuranceAgent"

    def __init__(self, ffprobe_bin: str | None = None) -> None:
        self.ffprobe_bin = ffprobe_bin if ffprobe_bin is not None else shutil.which("ffprobe")

    def inspect(
        self,
        assembly: AssemblyOutput,
        *,
        duration_tolerance_seconds: float = 1.5,
        commercial_required: bool = True,
        require_human_approval: bool = True,
    ) -> QAReport:
        checks: list[QACheckResult] = []
        probe_data: dict[str, Any] = {}
        actual_duration: float | None = None

        video_path = Path(assembly.video_path)
        srt_path = Path(assembly.subtitle_path)
        thumb_path = Path(assembly.thumbnail_path)

        # 1. Non-empty file existence check
        missing_or_empty = [
            str(p) for p in (video_path, srt_path, thumb_path)
            if not p.exists() or p.stat().st_size == 0
        ]
        checks.append(
            QACheckResult(
                name="files_non_empty",
                passed=len(missing_or_empty) == 0,
                detail="All output artifacts exist and are non-empty."
                if not missing_or_empty
                else f"Missing or empty files: {missing_or_empty}",
            )
        )

        # 2. Stream validity & duration tolerance via ffprobe
        if not self.ffprobe_bin:
            checks.append(
                QACheckResult(
                    name="ffprobe_streams",
                    passed=False,
                    detail="ffprobe binary unavailable; cannot verify media streams.",
                )
            )
            checks.append(
                QACheckResult(
                    name="duration_tolerance",
                    passed=False,
                    detail="ffprobe unavailable to measure duration.",
                )
            )
        elif video_path.exists() and video_path.stat().st_size > 0:
            probe = self._run_ffprobe(self.ffprobe_bin, video_path)
            if probe is None:
                checks.append(
                    QACheckResult(
                        name="ffprobe_streams",
                        passed=False,
                        detail=f"ffprobe failed to parse '{video_path}'.",
                    )
                )
                checks.append(
                    QACheckResult(
                        name="duration_tolerance",
                        passed=False,
                        detail="Cannot measure duration on invalid container.",
                    )
                )
            else:
                probe_data = probe
                streams = probe.get("streams", [])
                codec_types = {s.get("codec_type") for s in streams}
                has_video = "video" in codec_types
                has_audio = "audio" in codec_types
                has_subs = "subtitle" in codec_types or (srt_path.exists() and srt_path.stat().st_size > 0)
                checks.append(
                    QACheckResult(
                        name="ffprobe_streams",
                        passed=has_video and has_audio and has_subs,
                        detail=f"Detected streams: {sorted(c for c in codec_types if c)}",
                    )
                )

                raw_dur = probe.get("format", {}).get("duration")
                if raw_dur is not None:
                    actual_duration = float(raw_dur)
                    delta = abs(actual_duration - assembly.expected_duration_seconds)
                    checks.append(
                        QACheckResult(
                            name="duration_tolerance",
                            passed=delta <= duration_tolerance_seconds,
                            detail=(
                                f"actual={actual_duration:.2f}s vs expected="
                                f"{assembly.expected_duration_seconds:.2f}s (delta={delta:.2f}s)"
                            ),
                        )
                    )
                else:
                    checks.append(
                        QACheckResult(
                            name="duration_tolerance",
                            passed=False,
                            detail="Duration missing from ffprobe format metadata.",
                        )
                    )
        else:
            checks.append(
                QACheckResult(
                    name="ffprobe_streams",
                    passed=False,
                    detail="Video file missing or empty; skipped ffprobe.",
                )
            )
            checks.append(
                QACheckResult(
                    name="duration_tolerance",
                    passed=False,
                    detail="Video file missing or empty.",
                )
            )

        # 3. Frame presence & non-blank pixel variance via Pillow
        frame_ok = False
        frame_detail = "Thumbnail missing or unreadable."
        if thumb_path.exists() and thumb_path.stat().st_size > 0:
            try:
                with Image.open(thumb_path) as img:
                    rgb = img.convert("RGB")
                    stat = ImageStat.Stat(rgb)
                    max_std = max(stat.stddev)
                    frame_ok = rgb.width > 0 and rgb.height > 0 and max_std > 1.0
                    frame_detail = f"size={rgb.width}x{rgb.height}, max_channel_stddev={max_std:.2f}"
            except Exception as exc:
                frame_detail = f"Pillow decode error: {exc}"
        checks.append(
            QACheckResult(name="frame_visual_variance", passed=frame_ok, detail=frame_detail)
        )

        # 4. SHA-256 checksum & license check
        checksum_ok = (
            video_path.exists()
            and compute_sha256(video_path) == assembly.video_asset.sha256_hash
            and srt_path.exists()
            and compute_sha256(srt_path) == assembly.subtitle_asset.sha256_hash
            and thumb_path.exists()
            and compute_sha256(thumb_path) == assembly.thumbnail_asset.sha256_hash
        )
        license_ok = not (
            commercial_required and "non-commercial" in assembly.video_asset.license_tag.lower()
        )
        checks.append(
            QACheckResult(
                name="checksum_and_license",
                passed=checksum_ok and license_ok,
                detail=f"checksum_ok={checksum_ok}, license_ok={license_ok}",
            )
        )

        all_passed = all(c.passed for c in checks)
        if not all_passed:
            release_state = JobState.FAILED
        elif require_human_approval:
            release_state = JobState.AWAITING_APPROVAL
        else:
            release_state = JobState.COMPLETED

        return QAReport(
            project_id=assembly.project_id,
            passed=all_passed,
            release_state=release_state,
            actual_duration_seconds=actual_duration,
            checks=checks,
            probe_metadata=probe_data,
        )

    @staticmethod
    def _run_ffprobe(ffprobe_bin: str, media_path: Path) -> dict[str, Any] | None:
        cmd = [
            ffprobe_bin,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(media_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            return None
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError:
            return None
