"""Creative blueprint and Scene Database endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from core.contracts import SceneDatabase, TargetFormat, utc_now

router = APIRouter(prefix="/api/v1/creative", tags=["creative"])


class SceneUpdateRequest(BaseModel):
    """Inline screenplay & scene metadata update payload."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=160)
    summary: str | None = Field(default=None, min_length=1, max_length=2000)
    dramatic_beat: str | None = Field(default=None, min_length=1, max_length=500)
    screenplay_text: str | None = Field(default=None, min_length=1, max_length=20000)


class ShotReorderRequest(BaseModel):
    """Ordered list of shot_ids within a scene."""

    model_config = ConfigDict(extra="forbid")

    shot_ids: list[str] = Field(..., min_length=1)


class BlueprintGenerateRequest(BaseModel):
    """Input payload for direct Milestone 1 blueprint generation."""

    model_config = ConfigDict(extra="forbid")

    project_title: str = Field(..., min_length=2, max_length=140)
    prompt: str = Field(..., min_length=10, max_length=3000)
    target_format: TargetFormat = TargetFormat.SHORT_FILM
    target_duration_seconds: int = Field(default=90, ge=15, le=3600)


class BlueprintGenerateResponse(BaseModel):
    """Response containing the generated SceneDatabase and storage path."""

    model_config = ConfigDict(extra="forbid")

    output_path: str
    scene_database: SceneDatabase


@router.post("/blueprints", response_model=BlueprintGenerateResponse, status_code=201)
async def generate_blueprint(
    payload: BlueprintGenerateRequest,
    request: Request,
) -> BlueprintGenerateResponse:
    """Generate and persist a multi-scene movie blueprint & Scene Database."""
    pipeline = request.app.state.creative_pipeline
    output = await pipeline.generate_scene_database(
        prompt=payload.prompt,
        project_title=payload.project_title,
        target_format=payload.target_format,
        target_duration_seconds=payload.target_duration_seconds,
    )
    return BlueprintGenerateResponse(
        output_path=str(output.output_path),
        scene_database=output.scene_database,
    )


@router.get("/projects/{project_id}/scene-db", response_model=SceneDatabase)
async def get_scene_database(project_id: str, request: Request) -> SceneDatabase:
    """Retrieve a persisted SceneDatabase by project ID."""
    repository = request.app.state.repository
    scene_db = repository.get_scene_database(project_id)
    if scene_db is None:
        raise HTTPException(status_code=404, detail=f"SceneDatabase '{project_id}' not found")
    return scene_db


@router.put("/projects/{project_id}/scenes/{scene_id}", response_model=SceneDatabase)
async def update_scene_inline(
    project_id: str,
    scene_id: str,
    payload: SceneUpdateRequest,
    request: Request,
) -> SceneDatabase:
    """Persist inline screenplay, title, beat, or summary edits for a scene."""
    repo = request.app.state.repository
    scene_db = repo.get_scene_database(project_id)
    if scene_db is None:
        raise HTTPException(status_code=404, detail=f"SceneDatabase '{project_id}' not found")

    updated_scenes = []
    found = False
    for sc in scene_db.scenes:
        if sc.scene_id == scene_id:
            found = True
            updated_scenes.append(
                sc.model_copy(
                    update={
                        "title": payload.title if payload.title is not None else sc.title,
                        "summary": payload.summary if payload.summary is not None else sc.summary,
                        "dramatic_beat": payload.dramatic_beat if payload.dramatic_beat is not None else sc.dramatic_beat,
                        "screenplay_text": payload.screenplay_text if payload.screenplay_text is not None else sc.screenplay_text,
                    }
                )
            )
        else:
            updated_scenes.append(sc)
    if not found:
        raise HTTPException(status_code=404, detail=f"Scene '{scene_id}' not found")

    updated_db = scene_db.model_copy(
        update={
            "scenes": updated_scenes,
            "manifest": scene_db.manifest.model_copy(update={"updated_at": utc_now()}),
        }
    )
    repo.save_scene_database(updated_db)
    return updated_db


@router.put("/projects/{project_id}/scenes/{scene_id}/shots/reorder", response_model=SceneDatabase)
async def reorder_scene_shots(
    project_id: str,
    scene_id: str,
    payload: ShotReorderRequest,
    request: Request,
) -> SceneDatabase:
    """Reorder shots on the Film Timeline and persist updated shot_number sequence."""
    repo = request.app.state.repository
    scene_db = repo.get_scene_database(project_id)
    if scene_db is None:
        raise HTTPException(status_code=404, detail=f"SceneDatabase '{project_id}' not found")

    updated_scenes = []
    found = False
    for sc in scene_db.scenes:
        if sc.scene_id == scene_id:
            found = True
            by_id = {sh.shot_id: sh for sh in sc.shots}
            if set(payload.shot_ids) != set(by_id.keys()) or len(payload.shot_ids) != len(sc.shots):
                raise HTTPException(
                    status_code=400,
                    detail="shot_ids must contain the exact set of shots belonging to this scene.",
                )
            reordered = [
                by_id[sid].model_copy(update={"shot_number": idx})
                for idx, sid in enumerate(payload.shot_ids, start=1)
            ]
            updated_scenes.append(sc.model_copy(update={"shots": reordered}))
        else:
            updated_scenes.append(sc)
    if not found:
        raise HTTPException(status_code=404, detail=f"Scene '{scene_id}' not found")

    updated_db = scene_db.model_copy(
        update={
            "scenes": updated_scenes,
            "manifest": scene_db.manifest.model_copy(update={"updated_at": utc_now()}),
        }
    )
    repo.save_scene_database(updated_db)
    return updated_db
