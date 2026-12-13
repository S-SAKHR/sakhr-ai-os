"""Character, Environment, and Visual Reference continuity management."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from core.contracts import CharacterSpec, EnvironmentSpec, SceneDatabase


class CanonicalReferenceAsset(BaseModel):
    """Canonical visual anchor registered for a character or environment."""

    model_config = ConfigDict(extra="forbid")

    entity_id: str
    entity_kind: str = Field(..., pattern="^(character|environment)$")
    display_name: str
    canonical_prompt: str
    asset_id: str | None = None
    reference_image_path: str | None = None
    sha256_hash: str | None = None


class CharacterBible(BaseModel):
    """Canonical character continuity lookup across scenes and shots."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    entries: dict[str, CanonicalReferenceAsset] = Field(default_factory=dict)

    @classmethod
    def from_characters(
        cls,
        project_id: str,
        characters: list[CharacterSpec],
    ) -> CharacterBible:
        entries = {
            char.character_id: CanonicalReferenceAsset(
                entity_id=char.character_id,
                entity_kind="character",
                display_name=char.name,
                canonical_prompt=(
                    f"{char.name} ({char.archetype}): {char.visual_description}"
                ),
            )
            for char in characters
        }
        return cls(project_id=project_id, entries=entries)


class EnvironmentBible(BaseModel):
    """Canonical environment continuity lookup across scenes and shots."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    entries: dict[str, CanonicalReferenceAsset] = Field(default_factory=dict)

    @classmethod
    def from_environments(
        cls,
        project_id: str,
        environments: list[EnvironmentSpec],
    ) -> EnvironmentBible:
        entries = {
            env.environment_id: CanonicalReferenceAsset(
                entity_id=env.environment_id,
                entity_kind="environment",
                display_name=env.name,
                canonical_prompt=(
                    f"{env.name} ({env.setting_type}, {env.era_or_tech_level}): "
                    f"{env.atmosphere}; lighting: {env.lighting_palette}"
                ),
            )
            for env in environments
        }
        return cls(project_id=project_id, entries=entries)


class ContinuityShotAnchor(BaseModel):
    """Shot-level visual continuity binding including prev_shot_last_frame anchor."""

    model_config = ConfigDict(extra="forbid")

    global_index: int = Field(..., ge=0)
    scene_id: str
    scene_number: int = Field(..., ge=1)
    shot_id: str
    shot_number: int = Field(..., ge=1)
    environment_id: str
    character_ids: list[str] = Field(default_factory=list)
    canonical_environment_ref: CanonicalReferenceAsset
    canonical_character_refs: list[CanonicalReferenceAsset] = Field(default_factory=list)
    prev_shot_id: str | None = None
    prev_shot_last_frame: str | None = None
    expected_last_frame_path: str


class ContinuityManifest(BaseModel):
    """Complete ordered continuity plan linking bibles and shot frame anchors."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    character_bible: CharacterBible
    environment_bible: EnvironmentBible
    shot_anchors: list[ContinuityShotAnchor] = Field(default_factory=list)


class VisualReferenceManager:
    """Links CharacterBible, EnvironmentBible, and prev_shot_last_frame anchors."""

    def __init__(self, anchors_dir: Path | str) -> None:
        self.anchors_dir = Path(anchors_dir)
        self.anchors_dir.mkdir(parents=True, exist_ok=True)

    def build_continuity_manifest(
        self,
        scene_db: SceneDatabase,
        character_assets: dict[str, tuple[str, str, str]] | None = None,
        environment_assets: dict[str, tuple[str, str, str]] | None = None,
    ) -> ContinuityManifest:
        """Construct continuity bibles and ordered shot-to-shot frame anchors.

        Optional asset maps map entity_id -> (asset_id, file_path, sha256_hash).
        """
        project_id = scene_db.manifest.project_id
        char_bible = CharacterBible.from_characters(project_id, scene_db.characters)
        env_bible = EnvironmentBible.from_environments(project_id, scene_db.environments)

        if character_assets:
            for cid, (asset_id, path, digest) in character_assets.items():
                if cid in char_bible.entries:
                    char_bible.entries[cid].asset_id = asset_id
                    char_bible.entries[cid].reference_image_path = path
                    char_bible.entries[cid].sha256_hash = digest

        if environment_assets:
            for eid, (asset_id, path, digest) in environment_assets.items():
                if eid in env_bible.entries:
                    env_bible.entries[eid].asset_id = asset_id
                    env_bible.entries[eid].reference_image_path = path
                    env_bible.entries[eid].sha256_hash = digest

        project_anchor_dir = self.anchors_dir / project_id
        project_anchor_dir.mkdir(parents=True, exist_ok=True)

        anchors: list[ContinuityShotAnchor] = []
        ordered_scenes = sorted(scene_db.scenes, key=lambda s: s.scene_number)
        prev_shot_id: str | None = None
        prev_last_frame: str | None = None
        global_idx = 0

        for scene in ordered_scenes:
            env_ref = env_bible.entries[scene.environment_id]
            ordered_shots = sorted(scene.shots, key=lambda sh: sh.shot_number)
            for shot in ordered_shots:
                char_refs = [
                    char_bible.entries[cid]
                    for cid in shot.character_ids
                    if cid in char_bible.entries
                ]
                last_frame_path = str(
                    project_anchor_dir / f"{scene.scene_id}_{shot.shot_id}_last_frame.png"
                )
                anchors.append(
                    ContinuityShotAnchor(
                        global_index=global_idx,
                        scene_id=scene.scene_id,
                        scene_number=scene.scene_number,
                        shot_id=shot.shot_id,
                        shot_number=shot.shot_number,
                        environment_id=scene.environment_id,
                        character_ids=list(shot.character_ids),
                        canonical_environment_ref=env_ref,
                        canonical_character_refs=char_refs,
                        prev_shot_id=prev_shot_id,
                        prev_shot_last_frame=prev_last_frame,
                        expected_last_frame_path=last_frame_path,
                    )
                )
                prev_shot_id = shot.shot_id
                prev_last_frame = last_frame_path
                global_idx += 1

        return ContinuityManifest(
            project_id=project_id,
            character_bible=char_bible,
            environment_bible=env_bible,
            shot_anchors=anchors,
        )

    @staticmethod
    def validate_continuity(manifest: ContinuityManifest) -> list[str]:
        """Validate ordered continuity chain; returns list of issues (empty if valid)."""
        issues: list[str] = []
        seen_frames: set[str] = set()
        for idx, anchor in enumerate(manifest.shot_anchors):
            if anchor.global_index != idx:
                issues.append(f"Non-sequential global_index at {anchor.shot_id}: {anchor.global_index}")
            if idx == 0 and anchor.prev_shot_last_frame is not None:
                issues.append(f"First shot {anchor.shot_id} unexpectedly has prev_shot_last_frame")
            if idx > 0:
                if not anchor.prev_shot_id:
                    issues.append(f"Shot {anchor.shot_id} missing prev_shot_id")
                if anchor.prev_shot_last_frame not in seen_frames:
                    issues.append(
                        f"Shot {anchor.shot_id} prev_shot_last_frame '{anchor.prev_shot_last_frame}' "
                        "does not match any preceding shot's expected_last_frame_path"
                    )
            if anchor.environment_id not in manifest.environment_bible.entries:
                issues.append(f"Shot {anchor.shot_id} environment '{anchor.environment_id}' missing from bible")
            for cid in anchor.character_ids:
                if cid not in manifest.character_bible.entries:
                    issues.append(f"Shot {anchor.shot_id} character '{cid}' missing from bible")
            seen_frames.add(anchor.expected_last_frame_path)
        return issues
