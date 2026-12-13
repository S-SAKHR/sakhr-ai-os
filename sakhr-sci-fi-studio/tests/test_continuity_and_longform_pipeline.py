"""Tests for continuity bibles, long-form checkpoint/resume, audio, FFmpeg assembly, and QA."""

import shutil
from pathlib import Path

import pytest

from audio_lab.pipeline import AudioPipeline
from core.contracts import JobState, TargetFormat
from core.llm import MockLLMProvider
from core.models_registry import ModelRegistry
from creative_studio.continuity import VisualReferenceManager
from creative_studio.pipeline import CreativePipeline
from memory.repository import StudioRepository
from post_production.assembler import FFmpegUnavailableError, VideoEditingAgent, render_srt
from post_production.qa import QualityAssuranceAgent
from video_lab.longform_engine import LongformVideoEngine, ShotExecutionStrategy
from video_lab.router import ModelRouter


async def test_continuity_longform_checkpoint_audio_assembly_and_qa(tmp_path: Path) -> None:
    repo = StudioRepository(tmp_path / "studio_storage")
    router = ModelRouter(registry=ModelRegistry(), repository=repo)
    creative = CreativePipeline(llm=MockLLMProvider(), repository=repo)

    blueprint = await creative.generate_scene_database(
        prompt="An orbital relay technician decodes a repeating prime signal near Titan.",
        project_title="Titan Signal Short",
        target_format=TargetFormat.SHORT_FILM,
        target_duration_seconds=18,
    )
    scene_db = blueprint.scene_database
    project_id = scene_db.manifest.project_id

    # 1. Continuity Bibles & VisualReferenceManager
    ref_mgr = VisualReferenceManager(tmp_path / "studio_storage" / "anchors")
    continuity = ref_mgr.build_continuity_manifest(scene_db)
    assert len(continuity.character_bible.entries) == len(scene_db.characters)
    assert len(continuity.environment_bible.entries) == len(scene_db.environments)
    assert continuity.shot_anchors[0].prev_shot_last_frame is None
    assert continuity.shot_anchors[1].prev_shot_last_frame == continuity.shot_anchors[0].expected_last_frame_path
    assert ref_mgr.validate_continuity(continuity) == []

    # 2. Mixed Shot Strategies + Checkpoint/Resume
    engine = LongformVideoEngine(router=router, repository=repo)
    plan = engine.plan_shots(scene_db, continuity, commercial_required=True, available_vram_gb=0.0)
    strategies = {s.strategy for s in plan.shots}
    assert ShotExecutionStrategy.MOTION_PAN_ZOOM_PLATE in strategies
    assert ShotExecutionStrategy.PROGRESSIVE_CONTINUATION in strategies
    assert ShotExecutionStrategy.KEYFRAME_TO_VIDEO in strategies

    work_dir = tmp_path / "work" / project_id
    partial = engine.execute_plan(plan, work_dir=work_dir / "video", stop_after_shots=2)
    assert sum(1 for s in partial.shots if s.status == "completed") == 2

    resumed = engine.execute_plan(partial, work_dir=work_dir / "video")
    assert all(s.status == "completed" for s in resumed.shots)
    assert all(Path(s.expected_last_frame_path).exists() for s in resumed.shots)

    # 3. Audio Pipeline (Director + Voice + Music Stems + SRT Cues)
    audio_pipe = AudioPipeline(router=router, repository=repo)
    audio_bundle = audio_pipe.generate_audio_bundle(scene_db, audio_dir=work_dir / "audio")
    assert Path(audio_bundle.voice_stem_path).exists()
    assert Path(audio_bundle.music_stem_path).exists()
    assert len(audio_bundle.subtitle_cues) == len(resumed.shots)
    srt_text = render_srt(audio_bundle.subtitle_cues)
    assert "00:00:00,000 -->" in srt_text

    # 4. FFmpeg Assembly + QA Inspection (when ffmpeg/ffprobe present on host)
    assert shutil.which("ffmpeg") is not None
    editor = VideoEditingAgent(router=router, repository=repo)
    assembly = editor.assemble(resumed, audio_bundle, output_dir=work_dir / "final")
    assert Path(assembly.video_path).exists()
    assert Path(assembly.subtitle_path).exists()
    assert Path(assembly.thumbnail_path).exists()

    qa = QualityAssuranceAgent()
    report = qa.inspect(assembly, duration_tolerance_seconds=2.0, require_human_approval=True)
    assert report.passed is True, f"QA failed: {report.checks}"
    assert report.release_state == JobState.AWAITING_APPROVAL
    assert report.actual_duration_seconds is not None

    # 5. QA Failure Detection on corrupted/empty video file
    Path(assembly.video_path).write_bytes(b"")
    failed_report = qa.inspect(assembly, require_human_approval=True)
    assert failed_report.passed is False
    assert failed_report.release_state == JobState.FAILED


def test_missing_ffmpeg_raises_clear_diagnostic(tmp_path: Path) -> None:
    repo = StudioRepository(tmp_path / "storage")
    router = ModelRouter(registry=ModelRegistry(), repository=repo)
    editor = VideoEditingAgent(router=router, repository=repo, ffmpeg_bin="")
    with pytest.raises(FFmpegUnavailableError, match="FFmpeg binary not found"):
        # Minimal dummy args won't be reached before binary guard
        editor.assemble(
            plan=None,  # type: ignore[arg-type]
            audio_bundle=None,  # type: ignore[arg-type]
            output_dir=tmp_path / "out",
        )
