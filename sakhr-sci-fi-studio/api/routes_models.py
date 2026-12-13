"""Model registry inspection endpoints for sakhr-sci-fi-studio."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from core.contracts import Modality, ModelEntry

router = APIRouter(prefix="/api/v1/models", tags=["models"])


@router.get("", response_model=list[ModelEntry])
async def list_models(
    request: Request,
    modality: Modality | None = Query(default=None),
    enabled_only: bool = Query(default=False),
) -> list[ModelEntry]:
    """List registered AI models with explicit license and quota metadata."""
    registry = request.app.state.model_registry
    return registry.list_models(modality=modality, enabled_only=enabled_only)


@router.get("/{model_id}", response_model=ModelEntry)
async def get_model(model_id: str, request: Request) -> ModelEntry:
    """Return metadata for a single model entry."""
    registry = request.app.state.model_registry
    entry = registry.get(model_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")
    return entry
