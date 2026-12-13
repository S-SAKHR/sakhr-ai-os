"""Unit tests for typed Pydantic contracts and ModelRegistry."""

import pytest
from pydantic import ValidationError

from core.contracts import (
    ApprovalRequest,
    ApprovalStatus,
    CharacterSpec,
    EnvironmentSpec,
    JobState,
    Modality,
    ModelEntry,
    ProductionJobRequest,
    ProductionJobStatus,
    ProjectManifest,
    QuotaMetadata,
    ResearchDossier,
    SceneDatabase,
    SceneSpec,
    ShotSpec,
    ShotType,
)
from core.models_registry import ModelRegistry


def _sample_scene_db(
    *,
    scene_env_id: str = "env_1",
    shot_char_ids: list[str] | None = None,
) -> SceneDatabase:
    return SceneDatabase(
        manifest=ProjectManifest(
            title="Orbit Nine",
            logline="A lone technician decodes an impossible telemetry pulse in high orbit.",
            visual_style="Brutalist retro-futurist realism",
            themes=["isolation", "signal"],
        ),
        research=ResearchDossier(
            core_premise="Orbital telemetry anomaly reveals deterministic prime-number echoes.",
            scientific_anchors=["14-minute light-lag communications"],
            visual_references=["Sodium instrument glow on aluminum consoles"],
        ),
        characters=[
            CharacterSpec(
                character_id="char_1",
                name="Nadia",
                role="protagonist",
                archetype="Telemetry Engineer",
                visual_description="Flight suit with copper instrumentation patches.",
                voice_profile="Calm and concise",
                motivations=["Decode the signal"],
            )
        ],
        environments=[
            EnvironmentSpec(
                environment_id="env_1",
                name="Relay Deck",
                setting_type="orbital_interior",
                era_or_tech_level="2080s aerospace",
                atmosphere="Recycled cool air",
                lighting_palette="Slate shadows and amber LEDs",
                key_landmarks=["Armored viewport"],
                audio_ambience="Low fan hum",
            )
        ],
        scenes=[
            SceneSpec(
                scene_id="scene_1",
                scene_number=1,
                title="First Echo",
                environment_id=scene_env_id,
                summary="Nadia spots the repeating prime burst on the waterfall display.",
                dramatic_beat="Inciting discovery",
                screenplay_text="INT. RELAY DECK - NIGHT\nNadia leans toward the amber CRT.",
                estimated_duration_seconds=30.0,
                shots=[
                    ShotSpec(
                        shot_id="shot_1",
                        shot_number=1,
                        shot_type=ShotType.CLOSE_UP,
                        camera_movement="Static hold",
                        duration_seconds=10.0,
                        visual_prompt="Amber waveform reflecting in Nadia's visor.",
                        character_ids=shot_char_ids if shot_char_ids is not None else ["char_1"],
                    )
                ],
            )
        ],
    )


def test_scene_database_valid_and_referential_integrity() -> None:
    db = _sample_scene_db()
    assert db.manifest.title == "Orbit Nine"
    assert db.scenes[0].shots[0].shot_type == ShotType.CLOSE_UP


def test_scene_database_rejects_unknown_environment_and_character() -> None:
    with pytest.raises(ValidationError, match="unknown environment_id"):
        _sample_scene_db(scene_env_id="env_missing")

    with pytest.raises(ValidationError, match="unknown character_id"):
        _sample_scene_db(shot_char_ids=["char_missing"])


def test_contracts_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ProductionJobRequest(
            idempotency_key="idem-12345678",
            project_title="Signal",
            prompt="A deep-space technician detects an impossible signal.",
            unexpected_field="nope",  # type: ignore[call-arg]
        )

    status = ProductionJobStatus(idempotency_key="idem-12345678")
    assert status.state == JobState.QUEUED

    approval = ApprovalRequest(
        job_id=status.job_id,
        stage="pre_production",
        requested_action="Run blueprint",
        reason="Verify prompt safety and scope",
    )
    assert approval.status == ApprovalStatus.PENDING


def test_model_registry_explicit_metadata_and_m1_guardrails() -> None:
    registry = ModelRegistry()
    enabled = registry.list_models(enabled_only=True)
    assert len(enabled) == 1
    assert enabled[0].model_id == "sakhr-deterministic-mock-v1"
    assert enabled[0].quota.free_tier_available is True

    video_models = registry.list_models(modality=Modality.VIDEO)
    assert all(not m.enabled_in_milestone_1 for m in video_models)

    custom = ModelEntry(
        model_id="custom-local-test",
        provider="local",
        display_name="Custom Local Test",
        modality=Modality.TEXT,
        license="Apache-2.0",
        license_notes="Verified Apache-2.0 local weight.",
        quota=QuotaMetadata(
            free_tier_available=True,
            cost_tier="free-local",
            notes="Local CPU test entry",
        ),
        local_capable=True,
        enabled_in_milestone_1=False,
    )
    registry.register(custom)
    assert registry.get("custom-local-test") is not None
