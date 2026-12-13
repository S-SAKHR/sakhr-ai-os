"""Real public ResearchDiscovery routes (arXiv Atom API + RSS feeds)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from core.contracts import TargetFormat
from core.os_contracts import (
    ArxivDiscoverRequest,
    ResearchDiscoverResponse,
    ResearchItem,
    ResearchTagsUpdateRequest,
    ResearchToProjectRequest,
    RssDiscoverRequest,
)
from core.research_discovery import fetch_arxiv_discoveries, fetch_rss_discoveries

router = APIRouter(prefix="/api/v1/research", tags=["research"])


@router.get("/items", response_model=list[ResearchItem])
async def list_research_items(
    request: Request,
    source: str | None = Query(default=None, pattern="^(arxiv|rss)$"),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[ResearchItem]:
    """List persisted arXiv and RSS research discoveries."""
    repo = request.app.state.repository
    return repo.list_research_items(source=source, q=q, limit=limit)


@router.post("/discover/arxiv", response_model=ResearchDiscoverResponse)
async def discover_arxiv(
    payload: ArxivDiscoverRequest,
    request: Request,
) -> ResearchDiscoverResponse:
    """Fetch live scientific papers from export.arxiv.org and persist results."""
    repo = request.app.state.repository
    transport = getattr(request.app.state, "research_http_transport", None)
    items, err = await fetch_arxiv_discoveries(
        payload.query,
        max_results=payload.max_results,
        transport=transport,
    )
    if items:
        repo.save_research_items(items)
    return ResearchDiscoverResponse(
        source="arxiv",
        fetch_status="live" if err is None else "upstream_unavailable",
        fetched_count=len(items),
        items=items,
        error_detail=err,
    )


@router.post("/discover/rss", response_model=ResearchDiscoverResponse)
async def discover_rss(
    payload: RssDiscoverRequest,
    request: Request,
) -> ResearchDiscoverResponse:
    """Fetch a public RSS/Atom feed and persist discovered items."""
    repo = request.app.state.repository
    transport = getattr(request.app.state, "research_http_transport", None)
    try:
        items, err = await fetch_rss_discoveries(
            payload.feed_url,
            max_results=payload.max_results,
            transport=transport,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if items:
        repo.save_research_items(items)
    return ResearchDiscoverResponse(
        source="rss",
        fetch_status="live" if err is None else "upstream_unavailable",
        fetched_count=len(items),
        items=items,
        error_detail=err,
    )


@router.patch("/items/{item_id}/tags", response_model=ResearchItem)
async def update_research_tags(
    item_id: str,
    payload: ResearchTagsUpdateRequest,
    request: Request,
) -> ResearchItem:
    """Update saved tags on a persisted ResearchItem."""
    repo = request.app.state.repository
    item = repo.get_research_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"ResearchItem '{item_id}' not found.")
    updated = item.model_copy(update={"tags": [t.strip() for t in payload.tags if t.strip()]})
    repo.save_research_items([updated])
    return updated


@router.post("/items/{item_id}/to-project", status_code=201)
async def send_research_to_studio_project(
    item_id: str,
    payload: ResearchToProjectRequest,
    request: Request,
) -> dict[str, object]:
    """Convert a saved ResearchItem discovery into a Sci-Fi Studio SceneDatabase project."""
    repo = request.app.state.repository
    pipeline = request.app.state.creative_pipeline
    item = repo.get_research_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"ResearchItem '{item_id}' not found.")

    title = (payload.project_title or item.title)[:140]
    if len(title) < 2:
        title = "Research Discovery Project"
    prompt = f"Hard sci-fi film grounded in {item.source.upper()} discovery '{item.title}': {item.summary[:1200]}"
    if len(prompt) < 15:
        prompt = f"{prompt} — deep space orbital exploration."

    output = await pipeline.generate_scene_database(
        prompt=prompt,
        project_title=title,
        target_format=TargetFormat.SHORT_FILM,
        target_duration_seconds=payload.target_duration_seconds,
    )
    return {
        "source_item_id": item_id,
        "project_id": output.scene_database.manifest.project_id,
        "title": output.scene_database.manifest.title,
        "scenes": len(output.scene_database.scenes),
    }
